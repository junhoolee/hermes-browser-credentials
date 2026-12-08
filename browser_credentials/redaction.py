"""Mask stored values the plugin knows in every tool result (contract 6-3, the second layer).

Two hooks, :meth:`Hooks.terminal_output` (``transform_terminal_output``) and :meth:`Hooks.tool_result`
(``transform_tool_result``), replace every known value in the text Hermes is about to hand the model with
:data:`MASK`. Both return ``None`` when they changed nothing: Hermes keeps only the first string a plugin returns, so
a string from this plugin when nothing changed could hide another plugin's change.

Where the values come from (contract 6-3 "가릴 값을 아는 곳"):

1. A keychain read the read guard let through, with literal arguments only, is repeated once by the first hook its
   command's result passes: ``/usr/bin/security`` with the same arguments (``-g`` becomes ``-w``), no shell, no
   standard input, at most :data:`REREAD_TIMEOUT_S` seconds. The value is the output without its last line break; a
   JSON value also gives its string leaves of 8 or more characters (at most :data:`MAX_JSON_LEAVES`). The argument
   lists wait at most :data:`PENDING_TTL_S` seconds for their command's result.
2. ``bw get password <id>`` the same way, only while Hermes holds a Bitwarden session token.
3. ``.env`` of the profile home and of the Hermes root: values of 8 or more characters on lines whose name holds
   ``KEY``, ``TOKEN``, ``SECRET``, ``PASSWORD``, ``PASSWD`` or ``CREDENTIAL``, read again when the file changes.
4. Values from 1 and 2 also go to Hermes' own registry (``agent.redact_vault_values``), at most
   :data:`CORE_MAX_PER_ITEM` per item and never the same value twice.

Values live in this process's memory only: never in a file, a log line or the usage log. There is one registry per
profile home, holding at most :data:`MAX_VALUES` values; the least recently used goes first.

Length rule: values of 5 characters or fewer are not kept; 6 and 7 are masked only when the characters around them
are not letters, digits or ``_``; 8 or more are masked anywhere. Each value is looked for as written, without line
breaks, and in its JSON-escaped form; longer values are replaced first.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional

from .read_guard import SETTING_REDACT, command_key

log = logging.getLogger(__name__)

MASK = "«redacted:browser-credentials»"
SECURITY_BIN = "/usr/bin/security"
REREAD_TIMEOUT_S = 5.0
PENDING_TTL_S = 600.0
MAX_VALUES = 256
MAX_JSON_LEAVES = 32
CORE_MAX_PER_ITEM = 8
MIN_LEN = 6
ANYWHERE_LEN = 8
MAX_PENDING = 512
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.I)
_WORD = "A-Za-z0-9_"

_lock = threading.RLock()
_registry: dict[str, "OrderedDict[str, None]"] = {}
_plans: dict[str, tuple[int, list]] = {}
_version: dict[str, int] = {}
_pending: dict[str, tuple[float, list]] = {}
_env_seen: dict[str, tuple] = {}
_core_values: set = set()
_core_items: dict[tuple, int] = {}


def _now() -> float:
    return time.monotonic()


def _home() -> str:
    try:
        from hermes_constants import get_hermes_home
        return str(get_hermes_home())
    except Exception:  # health: allow BLE001 - Hermes not importable
        return ""


def reset() -> None:
    """Forget everything this process learned (what a restart does)."""
    with _lock:
        _registry.clear()
        _plans.clear()
        _version.clear()
        _pending.clear()
        _env_seen.clear()
        _core_values.clear()
        _core_items.clear()


# ---- the registry -------------------------------------------------------------------------------------------

def register_value(value: Any, home: Optional[str] = None) -> bool:
    """Keep ``value`` for masking in ``home``'s registry (the current profile home by default)."""
    if not isinstance(value, str) or len(value) < MIN_LEN:
        return False
    key = _home() if home is None else home
    with _lock:
        bucket = _registry.setdefault(key, OrderedDict())
        if value in bucket:
            bucket.move_to_end(value)
            return True
        bucket[value] = None
        while len(bucket) > MAX_VALUES:
            bucket.popitem(last=False)
        _version[key] = _version.get(key, 0) + 1
    return True


def known_values(home: Optional[str] = None) -> list[str]:
    key = _home() if home is None else home
    with _lock:
        return list(_registry.get(key, ()))


def _forms(value: str) -> set[str]:
    flat = value.replace("\r", "").replace("\n", "")
    out = {value, flat}
    for v in (value, flat):
        out.add(json.dumps(v, ensure_ascii=False)[1:-1])
        out.add(json.dumps(v)[1:-1])
    return {f for f in out if len(f) >= MIN_LEN}


def _plan(key: str) -> list:
    """``[(form, value, word_bounded), ...]`` longest first, cached until the registry changes."""
    with _lock:
        version = _version.get(key, 0)
        cached = _plans.get(key)
        if cached and cached[0] == version:
            return cached[1]
        rows = {}
        for value in _registry.get(key, ()):
            for form in _forms(value):
                bounded = len(value) < ANYWHERE_LEN
                if form not in rows or rows[form][1] and not bounded:
                    rows[form] = (value, bounded)
        plan = sorted(((f, v, b) for f, (v, b) in rows.items()), key=lambda r: len(r[0]), reverse=True)
        _plans[key] = (version, plan)
        return plan


def mask_text(text: str, home: Optional[str] = None) -> str:
    """``text`` with every known value replaced by :data:`MASK`."""
    if not isinstance(text, str) or not text:
        return text
    key = _home() if home is None else home
    used = []
    for form, value, bounded in _plan(key):
        if form not in text:
            continue
        if bounded:
            new = re.sub(rf"(?<![{_WORD}]){re.escape(form)}(?![{_WORD}])", lambda _m: MASK, text)
        else:
            new = text.replace(form, MASK)
        if new != text:
            used.append(value)
            text = new
    if used:
        with _lock:
            bucket = _registry.get(key)
            for v in used:
                if bucket is not None and v in bucket:
                    bucket.move_to_end(v)
    return text


# ---- learning values -----------------------------------------------------------------------------------------

def remember(command: str, reads: list) -> None:
    """Keep the read guard's argument lists for ``command`` until its result passes a hook (or for 10 minutes)."""
    if not command or not reads:
        return
    now = _now()
    with _lock:
        for k in [k for k, (deadline, _r) in _pending.items() if deadline < now]:
            del _pending[k]
        while len(_pending) >= MAX_PENDING:
            del _pending[next(iter(_pending))]
        _pending[command_key(command)] = (now + PENDING_TTL_S, [list(r) for r in reads])


def _take(command: str) -> list:
    if not command:
        return []
    with _lock:
        got = _pending.pop(command_key(command), None)
    if got is None or got[0] < _now():
        return []
    return got[1]


def _json_leaves(value: str) -> list[str]:
    try:
        data = json.loads(value)
    except (ValueError, TypeError):
        return []
    out: list[str] = []

    def walk(x):
        if len(out) >= MAX_JSON_LEAVES:
            return
        if isinstance(x, str):
            if len(x) >= ANYWHERE_LEN and x not in out:
                out.append(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return out[:MAX_JSON_LEAVES]


def _run(argv: list, env: Optional[dict] = None) -> Optional[str]:
    """The program's output without its last line break, or ``None`` (failed, or past the limit)."""
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=REREAD_TIMEOUT_S,
                              env=env, close_fds=True)
    except subprocess.TimeoutExpired:
        raise
    except (OSError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    out = proc.stdout.decode("utf-8", "replace")
    return out[:-1] if out.endswith("\n") else out


def _core_session_token() -> Optional[str]:
    try:
        from agent.vault_backends.unlock import get_session_token
        return get_session_token("bitwarden")
    except Exception:  # health: allow BLE001 - Hermes without its vault: nothing to learn
        return None


def _reread(argv: list) -> Optional[str]:
    name = os.path.basename(argv[0])
    if name == "security":
        args = ["-w" if a == "-g" else a for a in argv[1:]]
        # a bundle such as -gs prints to standard error: the same bundle with w prints the value alone (-ws)
        args = [a.replace("g", "w") if a.startswith("-") and not a.startswith("--") else a for a in args]
        while args.count("-w") > 1:
            args.remove("-w")
        return _run([SECURITY_BIN, *args])
    if name == "bw":
        token = _core_session_token()
        if not token:
            return None
        from . import vault_unlock
        backend = vault_unlock._core_bitwarden()
        bw = vault_unlock.bw_path(backend)
        if not bw:
            return None
        env = vault_unlock.bw_env(backend)
        env["BW_SESSION"] = token
        words = [a for a in argv[1:] if not a.startswith("-")]
        return _run([bw, "get", "password", words[2], "--nointeraction"], env=env)
    return None


def _push_core(item: tuple, values: list) -> None:
    try:
        from agent import redact_vault_values as core
    except Exception:  # health: allow BLE001 - Hermes not importable
        return
    for v in values:
        with _lock:
            if _core_items.get(item, 0) >= CORE_MAX_PER_ITEM:
                return
            if v in _core_values:
                continue
            _core_values.add(v)
            _core_items[item] = _core_items.get(item, 0) + 1
        core.register_vault_redaction_value(v)


def _learn(command: str) -> None:
    for argv in _take(command):
        try:
            value = _reread(argv)
        except subprocess.TimeoutExpired:
            log.info("browser-credentials: re-reading a stored value took over %ss; skipped", REREAD_TIMEOUT_S)
            return  # the store is waiting on something: the other reads would wait as well
        except Exception:  # health: allow BLE001 - learning never stops the result
            log.debug("browser-credentials: re-reading a stored value failed", exc_info=False)
            continue
        if not value or len(value) < MIN_LEN:
            continue
        values = [value] + [v for v in _json_leaves(value) if v != value]
        kept = [v for v in values if register_value(v)]
        _push_core((_home(),) + tuple(argv), kept)


def _env_paths(svc: Any) -> list[Path]:
    paths = []
    home = _home()
    if home:
        paths.append(Path(home) / ".env")
    try:
        paths.append(Path(svc.hermes_root()) / ".env")
    except Exception:  # health: allow BLE001
        pass
    out = []
    for p in paths:
        if p not in out:
            out.append(p)
    return out


def _env_values(text: str) -> list[str]:
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if SECRET_NAME.search(name) and len(value) >= ANYWHERE_LEN:
            out.append(value)
    return out


def _refresh_env(svc: Any) -> None:
    home = _home()
    for path in _env_paths(svc):
        try:
            st = path.stat()
        except OSError:
            continue
        mark = (st.st_mtime_ns, st.st_size, st.st_ino)
        key = f"{home}\0{path}"
        with _lock:
            if _env_seen.get(key) == mark:
                continue
            _env_seen[key] = mark
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for v in _env_values(text):
            register_value(v)


# ---- the hooks ------------------------------------------------------------------------------------------------

class Hooks:
    """The two ``transform_*`` hooks of one plugin instance (``register`` binds them)."""

    def __init__(self, svc: Any):
        self.svc = svc

    def _on(self) -> bool:
        return self.svc.setting(SETTING_REDACT, True) is not False

    def _prepare(self, command: Optional[str]) -> None:
        try:
            if command:
                _learn(command)
        except Exception:  # health: allow BLE001 - learning never stops the result
            log.debug("browser-credentials: learning failed", exc_info=False)
        try:
            _refresh_env(self.svc)
        except Exception:  # health: allow BLE001
            log.debug("browser-credentials: reading .env failed", exc_info=False)

    def terminal_output(self, command: str = "", output: Any = None, **_kw) -> Optional[str]:
        if not self._on():
            return None
        self._prepare(command if isinstance(command, str) else None)
        if not isinstance(output, str) or not output:
            return None
        masked = mask_text(output)
        return masked if masked != output else None

    def tool_result(self, tool_name: str = "", args: Any = None, result: Any = None, **_kw) -> Optional[str]:
        if not self._on():
            return None
        args = args if isinstance(args, dict) else {}
        command = None
        if tool_name == "terminal":
            command = args.get("command")
        elif tool_name in ("process_manage", "process") and args.get("action") in ("write", "submit"):
            command = args.get("data")
        self._prepare(command if isinstance(command, str) else None)
        if result is None:
            return None
        if isinstance(result, str):
            text = result
        else:
            try:
                text = json.dumps(result, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                return None
        masked = mask_text(text)
        return masked if masked != text else None
