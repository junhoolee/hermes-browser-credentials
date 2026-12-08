"""The storage process (plan 5.1-5.2, appendix A.9).

The server process calls :func:`run_storage`, which starts ``python -m browser_credentials.storage`` in a new process
group with ``HERMES_HOME=<target profile home>`` and passes the request on stdin only (never argv or
environment). The grandchild answers with JSON lines on stdout, none of them with a value or a value's length; only
the create-time check line of ``hermes_vault`` carries login ids (``identifiers``, docs/protocol.md 8.3):

- one ``{"event": "preflight", "store", "available", "reason", "exists"}`` line per store (``preflight``:
  writes nothing; ``hermes_vault`` with an origin adds ``identifiers``),
- for ``phase: "save"`` when every store is usable: one ``{"event": "store", <store result row>}`` line per
  store, written in ``STORE_NAMES`` order and flushed at once,
- a last ``{"event": "done", "ok", "error"?}`` line. Exit code 0 (done), 2 (``masked_value`` or
  ``store_unavailable``: nothing written), 3 (``internal_error``).

The store modules live in :mod:`browser_credentials.stores` (A.10). The keychain module gets exactly the keys
``service``, ``account``, ``listed``, ``request_id``, ``profile``, ``home``, ``lock_after_seconds``, ``exists_only``
(true only when the request's ``keychain_exists_only`` is ``True``: the check tool on another profile,
docs/protocol.md 8.5) and, for ``phase: "save"`` only, ``value`` and ``overwrite``.
A save request carries the server's permission ``"overwrite": {"env", "keychain", "login_identifiers"}``
(docs/protocol.md 6); each store module gets only its own part.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from . import compat
from . import stores as store_modules
from .config import (KEYCHAIN_FILE_KINDS, KIND_STORES, PREFLIGHT_AT_CREATE_TIMEOUT_S, STORE_NAMES, STORE_TIMEOUT_S,
                     kind_store_timeout_s)
from .stores import keychain_file
from .stores.base import make_row, profile_home

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SAVE_KINDS = ("api_key", "login", "secret")
KILL_GRACE_S = 1.0  # appendix A.9: SIGTERM to the group, SIGKILL one second later
# Tests only (docs/protocol.md 8.2, 8.4): the keychain folder every server and storage process started from this
# process gets instead of ~/Library/Keychains. Nothing in the plugin sets it; tests/conftest.py does.
KEYCHAIN_DIR = None


def child_keychain_dir(keychain_dir=None) -> Optional[str]:
    """The keychain folder to send to a server or storage process: ``keychain_dir``, else :data:`KEYCHAIN_DIR`, when
    :func:`keychain_file.usable_keychain_dir` accepts it; ``None`` (send nothing: the child uses
    ``~/Library/Keychains``) otherwise."""
    value = keychain_dir if keychain_dir is not None else KEYCHAIN_DIR
    return keychain_file.usable_keychain_dir(value) if value is not None else None


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _masked_value_check():
    """Hermes' ``refuse_redacted_env_value`` (raises ``ValueError`` for a masked-looking credential value),
    or ``None`` when it cannot be imported."""
    with contextlib.redirect_stdout(sys.stderr):
        try:
            from hermes_cli.config import refuse_redacted_env_value
        except Exception:  # health: allow BLE001
            try:
                from hermes_cli.config_credential_values import refuse_redacted_env_value
            except Exception:  # health: allow BLE001
                return None
    return refuse_redacted_env_value


def hermes_agent_dir() -> Optional[Path]:
    """Folder containing Hermes' ``agent/vault_store.py`` (needed on the grandchild's path)."""
    env = compat.env_value("HERMES_AGENT_DIR")
    if env:
        return Path(env)
    try:
        spec = importlib.util.find_spec("agent")
    except (ImportError, ValueError):
        spec = None
    for loc in (spec.submodule_search_locations or []) if spec else []:
        cand = Path(loc).parent
        if (cand / "agent" / "vault_store.py").exists():
            return cand
    return None


# --- grandchild side ------------------------------------------------------------------------------------------

def _permission(req: dict) -> dict:
    """The server's overwrite permission of a save (docs/protocol.md 6): ``{"env": bool, "keychain": bool,
    "login_identifiers": [str]}``. Missing or malformed: nothing is permitted."""
    raw = req.get("overwrite") if isinstance(req.get("overwrite"), dict) else {}
    ids = raw.get("login_identifiers")
    return {"env": raw.get("env") is True, "keychain": raw.get("keychain") is True,
            "login_identifiers": [s for s in ids if isinstance(s, str)] if isinstance(ids, list) else [],
            "aside_vault": raw.get("aside_vault") is True, "bitwarden": raw.get("bitwarden") is True}


def store_request(store: str, req: dict) -> dict:
    """The dict one store module sees (A.10): only that store's fields, the value and that store's overwrite
    permission only for ``phase: "save"``."""
    save = req.get("phase") == "save"
    allow = _permission(req)
    if store == "env":
        out = {"env_var": req.get("env_var")}
        if save:
            out.update(value=req.get("value"), overwrite=allow["env"])
        return out
    if store == "hermes_vault":
        out = {"label": req.get("label"), "origin": req.get("origin")}
        if save:
            out.update({k: req.get(k, "") for k in ("identifier_type", "identifier", "password", "otp_secret")})
            out["overwrite_identifiers"] = allow["login_identifiers"]
        return out
    if store == "aside_vault":  # docs/protocol.md 9.4: the chosen vault id, the lock file, the keychain item's name
        item = req.get("aside_keychain")
        out = {"label": req.get("label"), "origin": req.get("origin"), "aside_vault": req.get("aside_vault"),
               "lock_path": req.get("aside_lock"),
               "aside_keychain": ({"service": item.get("service"), "account": item.get("account")}
                                  if isinstance(item, dict) else None)}
        if save:
            out.update({k: req.get(k, "") for k in ("identifier_type", "identifier", "password", "otp_secret")})
            out["overwrite"] = allow["aside_vault"]
        return out
    if store == "bitwarden":  # contract 6-1: the session key and the values only for a save
        out = {"label": req.get("label"), "origin": req.get("origin")}
        if save:
            out.update({k: req.get(k, "") for k in ("identifier_type", "identifier", "password", "otp_secret")})
            out.update(overwrite=allow["bitwarden"], session=req.get("bitwarden_session"),
                       deadline=time.monotonic() + STORE_TIMEOUT_S["bitwarden"])
        return out
    kc = req.get("keychain") if isinstance(req.get("keychain"), dict) else {}
    home = profile_home()  # this process' own HERMES_HOME: the state file of the profile's keychain file (8.4)
    out = {"service": kc.get("service"), "account": kc.get("account"), "listed": kc.get("listed") is True,
           "request_id": req.get("request_id"), "profile": req.get("profile"),
           "home": str(home) if home is not None else None,
           "lock_after_seconds": req.get("keychain_lock_after_seconds"),
           "exists_only": req.get("keychain_exists_only") is True}  # another profile's check (8.5)
    if save:
        out.update(value=req.get("value"), overwrite=allow["keychain"])
    return out


def store_ident(store: str, req: dict) -> dict:
    """The naming fields of a store's result row, known before the store answers (A.8)."""
    if store == "env":
        return {"env_var": req.get("env_var")}
    if store in ("hermes_vault", "aside_vault", "bitwarden"):
        return {"origin": req.get("origin")}
    kc = req.get("keychain") if isinstance(req.get("keychain"), dict) else {}
    return keychain_ident(kc, req.get("profile"))


def keychain_ident(kc: dict, profile) -> dict:
    """The naming fields of a keychain row: the item, and the profile's keychain file for the plugin's own item
    (``keychain_created`` false until the store says otherwise)."""
    listed = kc.get("listed") is True
    own_file = None if listed or not isinstance(profile, str) or not profile else f"hermes-{profile}"
    return {"service": kc.get("service"), "account": kc.get("account"), "listed": listed,
            "keychain_file": own_file, "keychain_created": False, "default_keychain": None}


def _keychain_name(raw) -> Optional[str]:
    """The default keychain's name of an allow-list item's check line (docs/protocol.md 3.1): a non-empty string,
    else ``None``."""
    return raw if isinstance(raw, str) and raw else None


def _identifiers(raw) -> Optional[list]:
    """The login ids of the create-time check (``hermes_vault`` only): a list of strings, at most 50."""
    if not isinstance(raw, list) or not all(isinstance(s, str) for s in raw):
        return None
    return raw[:50]


def _preflight_line(mod, request: dict, store: str = "") -> dict:
    try:
        res = mod.preflight(request)
    except Exception:  # health: allow BLE001 - the reason word only (A.4 internal_error)
        res = None
    if not isinstance(res, dict):
        return {"available": False, "reason": "internal_error", "exists": None}
    available = res.get("available") is True
    reason = None if available else (res.get("reason") if isinstance(res.get("reason"), str) else "internal_error")
    exists = res.get("exists") if res.get("exists") in (True, False) else None
    line = {"available": available, "reason": reason, "exists": exists}
    if store == "hermes_vault" and _identifiers(res.get("identifiers")) is not None:
        line["identifiers"] = _identifiers(res.get("identifiers"))
    if store == "keychain" and _keychain_name(res.get("default_keychain")) is not None:
        line["default_keychain"] = res["default_keychain"]
    return line


KEYCHAIN_FILE_LINE_KEYS = {"inspect": ("exists", "password_state", "locked", "opened", "error",
                                       "lock_after_seconds"),
                           "save": ("ok", "error", "action", "password_state")}
# keychain_unlock's save line also says the auto-lock time the file has after opening (docs/protocol.md 11.5)
UNLOCK_SAVE_LINE_KEYS = KEYCHAIN_FILE_LINE_KEYS["save"] + ("lock_after_seconds",)


def _run_keychain_file(req: dict) -> int:
    """``keychain_password`` and ``keychain_unlock`` (docs/protocol.md 8.6): one ``keychain_ops`` call in this
    process' profile (``HERMES_HOME``), one ``{"event": "keychain_file", ...}`` line, then ``done``. The passwords
    go to ``keychain_ops`` only; the line carries words and booleans."""
    from .stores import keychain_ops

    phase, kind = req.get("phase"), req.get("kind")
    if phase not in KEYCHAIN_FILE_LINE_KEYS:
        raise ValueError("malformed storage request")
    home = profile_home()
    base = {"profile": req.get("profile"), "home": str(home) if home is not None else None,
            "lock_after_seconds": req.get("keychain_lock_after_seconds")}
    if phase == "inspect":
        res = keychain_ops.inspect(dict(base, report_lock_after=kind == "keychain_unlock"))
    elif kind == "keychain_password":
        res = keychain_ops.change_password(dict(base, new_password=req.get("new_password"),
                                                current_password=req.get("current_password"),
                                                expected=req.get("expected")))
    else:
        res = keychain_ops.unlock(dict(base, password=req.get("password")))
    req.clear()
    res = res if isinstance(res, dict) else {"error": "internal_error"}
    keys = UNLOCK_SAVE_LINE_KEYS if (phase, kind) == ("save", "keychain_unlock") else KEYCHAIN_FILE_LINE_KEYS[phase]
    _emit({"event": "keychain_file", **{k: res.get(k) for k in keys}})
    _emit({"event": "done", "ok": True})
    return 0


def _run_count(req: dict) -> int:
    """``phase: "count"`` (docs/protocol.md 8.2, 11.10): how many logins this process' profile (``HERMES_HOME``) has
    in its Hermes vault. One ``{"event": "count", "store": "hermes_vault", "available", "reason", "count"}`` line,
    then ``done``. Nothing else of an item (no site, no login id) leaves this process; nothing is written."""
    home = profile_home()
    line: dict = {"available": False, "reason": "bad_home", "count": None}
    if home is not None:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                items = []
                if (home / "vault" / "vault.json.enc").exists():
                    from agent.vault_store import VaultStore
                    items = VaultStore().list_items()
                line = {"available": True, "reason": None,
                        "count": sum(1 for i in items if getattr(i, "kind", None) == "login")}
        except Exception:  # health: allow BLE001 - the reason word only
            line = {"available": False, "reason": "vault_rejected", "count": None}
    _emit({"event": "count", "store": "hermes_vault", **line})
    _emit({"event": "done", "ok": True})
    return 0


def _run(req: dict) -> int:
    # docs/protocol.md 8.2: a test's temporary keychain folder, used instead of ~/Library/Keychains while this
    # request runs; any other value (none, the real folder, a folder outside the temporary folder) is no folder.
    with keychain_file.sent_folder(req.get("keychain_dir")):
        return _run_request(req)


def _run_request(req: dict) -> int:
    if req.get("phase") == "count":
        return _run_count(req)
    if req.get("kind") in KEYCHAIN_FILE_KINDS:
        return _run_keychain_file(req)
    phase, kind, chosen = req.get("phase"), req.get("kind"), req.get("stores")
    if (phase not in ("preflight", "save") or not isinstance(chosen, list) or not chosen
            or any(s not in STORE_NAMES for s in chosen) or len(set(chosen)) != len(chosen)):
        raise ValueError("malformed storage request")
    order = [s for s in STORE_NAMES if s in chosen]
    if kind not in SAVE_KINDS or any(s not in KIND_STORES[kind] for s in order):
        for s in order:
            _emit({"event": "preflight", "store": s, "available": False, "reason": "unsupported_kind", "exists": None})
        _emit({"event": "done", "ok": False, "error": "store_unavailable"})
        return 2
    if phase == "save" and kind == "api_key" and req.get("masked_check") is not True:
        refuse = _masked_value_check()
        if refuse is not None:
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    refuse(req.get("env_var"), req.get("value"))
            except ValueError:
                _emit({"event": "done", "ok": False, "error": "masked_value"})
                return 2
            except Exception:  # health: allow BLE001 - pre-check only; Hermes' writer checks again
                pass
    start_ppid = os.getppid()
    modules: dict = {}
    usable = True
    for s in order:
        try:
            modules[s] = store_modules.load(s)
        except Exception:  # health: allow BLE001 - e.g. the keychain module is not installed
            line = {"available": False, "reason": "internal_error", "exists": None}
        else:
            line = _preflight_line(modules[s], store_request(s, req), s)
        _emit({"event": "preflight", "store": s, **line})
        usable = usable and line["available"]
    if phase == "preflight":
        _emit({"event": "done", "ok": True})
        return 0
    if not usable:
        _emit({"event": "done", "ok": False, "error": "store_unavailable"})
        return 2
    for s in order:
        if os.getppid() != start_ppid:  # the server is gone: write nothing more (A.9)
            break
        try:
            res = modules[s].save(store_request(s, req))
        except Exception:  # health: allow BLE001 - W-7: unknown whether the write started
            res = None
        if not isinstance(res, dict):
            res = {"saved": None, "error": "internal_error"}
        row = make_row(s, res, **store_ident(s, req))
        row.pop("profile", None)  # the server knows the profile
        _emit({"event": "store", **row})
    _emit({"event": "done", "ok": True})
    return 0


def main() -> int:
    req = None
    try:
        req = json.loads(sys.stdin.read())
        if not isinstance(req, dict):
            raise ValueError("not an object")
        return _run(req)
    except Exception:  # health: allow BLE001 - never a traceback with a value in it
        _emit({"event": "done", "ok": False, "error": "internal_error"})
        return 3
    finally:
        req = None


# --- caller side (server process, and the plugin's browser_credentials_check) ----------------------------------------

def store_fields(spec, chosen) -> dict:
    """The naming fields of the chosen stores of ``spec`` (a ``RequestSpec``) for the storage process (A.9).
    Never a value."""
    out: dict = {}
    if "env" in chosen:
        out["env_var"] = spec.env_var
    if "hermes_vault" in chosen or "aside_vault" in chosen or "bitwarden" in chosen:
        out.update(label=spec.label, origin=spec.origin)
    if "aside_vault" in chosen:  # the vault id is the page's choice: the server adds it to a save (9.4)
        out.update(aside_vault=(spec.aside or {}).get("selected"),
                   aside_lock=str(Path(spec.hermes_root) / "secure-input" / "aside.lock"))
    if "keychain" in chosen:
        kc = spec.keychain or {}
        out["keychain"] = (None if kc.get("id") is None
                           else {"service": kc["service"], "account": kc["account"], "listed": kc["listed"]})
    return out


def save_timeout(chosen) -> float:
    """The storage process' time limit for a save: the sum of the chosen stores' ``STORE_TIMEOUT_S`` (A.9)."""
    return float(sum(STORE_TIMEOUT_S[s] for s in chosen))


def request_timeout(request: dict) -> float:
    """The storage process' time limit for ``request`` (docs/protocol.md 8.1): ``PREFLIGHT_AT_CREATE_TIMEOUT_S`` for a
    check (``preflight``, ``inspect``); a save: the chosen stores' sum, the keychain-file kinds the keychain store's
    limit."""
    if request.get("phase") in ("preflight", "inspect", "count"):
        return PREFLIGHT_AT_CREATE_TIMEOUT_S
    if request.get("kind") in KEYCHAIN_FILE_KINDS:
        return kind_store_timeout_s(request["kind"])
    return save_timeout(list(request.get("stores") or []))


def _child_env(home: Path) -> dict:
    env = dict(os.environ)
    env["HERMES_HOME"] = str(home)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    paths = [str(PLUGIN_ROOT)]
    agent_dir = hermes_agent_dir()
    if agent_dir:
        paths.append(str(agent_dir))
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _end_group(proc: subprocess.Popen) -> None:
    """SIGTERM to the storage process' group, SIGKILL to what is left one second later (A.9, W-6)."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=KILL_GRACE_S)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def _take_line(result: dict, raw: bytes, chosen) -> None:
    try:
        ev = json.loads(raw)
    except ValueError:
        return
    if not isinstance(ev, dict):
        return
    kind = ev.get("event")
    if kind == "preflight" and ev.get("store") in chosen:
        line = {"available": ev.get("available") is True, "reason": ev.get("reason"), "exists": ev.get("exists")}
        if ev["store"] == "hermes_vault" and _identifiers(ev.get("identifiers")) is not None:
            line["identifiers"] = _identifiers(ev.get("identifiers"))
        if ev["store"] == "keychain" and _keychain_name(ev.get("default_keychain")) is not None:
            line["default_keychain"] = ev["default_keychain"]
        result["preflight"][ev["store"]] = line
    elif kind == "store" and ev.get("store") in chosen:
        result["stores"][ev["store"]] = {k: v for k, v in ev.items() if k not in ("event", "store")}
    elif kind == "count" and ev.get("store") == "hermes_vault":  # docs/protocol.md 11.10: a number, nothing else
        count = ev.get("count")
        result.setdefault("count", {})["hermes_vault"] = {
            "available": ev.get("available") is True, "reason": ev.get("reason") if isinstance(ev.get("reason"), str)
            else None, "count": count if isinstance(count, int) and not isinstance(count, bool) else None}
    elif kind == "keychain_file":
        keys = KEYCHAIN_FILE_LINE_KEYS["save" if "ok" in ev else "inspect"]
        if "ok" in ev and "lock_after_seconds" in ev:
            keys = UNLOCK_SAVE_LINE_KEYS
        result["keychain_file"] = {k: ev.get(k) for k in keys}
    elif kind == "done":
        result["done"] = ev


def run_storage(python: str, home: Path, request: dict, timeout: Optional[float] = None, *,
                keychain_dir=None) -> dict:
    """Run one storage process and collect what it said: ``{"preflight": {store: line}, "stores": {store: row},
    "done": <done line> | None, "timed_out": bool, "returncode": int}``. Never raises for the process' own
    failures. ``timeout`` defaults to A.9's limit for the request's phase; when it passes, the whole process
    group is ended and the lines received so far are kept. ``keychain_dir`` (tests only, docs/protocol.md 8.2): see
    :func:`child_keychain_dir`; it goes in the request's ``keychain_dir``."""
    chosen = list(request.get("stores") or [])
    request.pop("keychain_dir", None)
    folder = child_keychain_dir(keychain_dir)
    if folder is not None:
        request["keychain_dir"] = folder
    if timeout is None:
        timeout = request_timeout(request)
    result: dict = {"preflight": {}, "stores": {}, "done": None, "timed_out": False, "returncode": None}
    # -P and cwd=PLUGIN_ROOT: never put the profile home (scripts, skills) on sys.path of a process that
    # receives secrets. .env and vault paths come from HERMES_HOME, not cwd. A new session = a new process group,
    # so a time-out ends the storage process and the `security` calls it started together (A.9, A.11).
    proc = subprocess.Popen([python, "-P", "-m", "browser_credentials.storage"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_child_env(home),
                            cwd=str(PLUGIN_ROOT), start_new_session=True)

    def read() -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            _take_line(result, raw, chosen)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    try:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(request).encode("utf-8"))
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    try:
        proc.wait(timeout=max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        result["timed_out"] = True
        _end_group(proc)
    reader.join(timeout=KILL_GRACE_S)
    if reader.is_alive():  # something of the group still holds stdout: end it
        _end_group(proc)
        reader.join(timeout=KILL_GRACE_S)
    with contextlib.suppress(OSError):
        if proc.stdout:
            proc.stdout.close()
    result["returncode"] = proc.returncode
    return result


def result_rows(chosen, raw: dict, ident: Optional[dict] = None) -> dict:
    """Complete store result rows for the chosen stores (A.9 item 7): a store without a ``store`` line is
    ``saved: null`` with ``store_timeout`` (the process was ended at its time limit) or ``no_result``."""
    ident = ident or {}
    rows = {}
    for s in STORE_NAMES:
        if s not in chosen:
            continue
        got = raw["stores"].get(s)
        if got is None:
            got = {"saved": None, "error": "store_timeout" if raw["timed_out"] else "no_result"}
        rows[s] = make_row(s, got, **ident.get(s, {}))
    return rows


def save_outcome(chosen, raw: dict, ident: Optional[dict] = None) -> dict:
    """Which row of the A.2 table "storage process ended" a save is:

    ``{"category", "rows", "partial", "unavailable", "wrote", "detail"}`` with ``category`` one of
    ``masked`` (the storage process found a masked value), ``unavailable`` (a pre-write check failed; nothing
    written), ``saved`` (one store or more saved; ``partial`` when not all), ``none_saved`` (every store answered
    ``saved: false``) and ``unknown`` (no store saved and one or more unknown; ``detail`` is ``store_timeout`` or
    ``no_result``). ``wrote`` is true once every pre-write check passed (A.13)."""
    order = [s for s in STORE_NAMES if s in chosen]
    done = raw.get("done") or {}
    pre = raw.get("preflight") or {}
    base = {"rows": [], "partial": False, "unavailable": [], "wrote": False, "detail": None}
    if done.get("ok") is False and done.get("error") == "masked_value" and not raw["stores"]:
        return dict(base, category="masked")
    unavailable = [{"store": s, "reason": pre[s]["reason"]} for s in order if s in pre and not pre[s]["available"]]
    if unavailable and not raw["stores"]:
        return dict(base, category="unavailable", unavailable=unavailable)
    wrote = bool(raw["stores"]) or all(s in pre and pre[s]["available"] for s in order)
    rows = list(result_rows(order, raw, ident).values())
    saved = [r for r in rows if r["saved"] is True]
    if saved:
        return dict(base, category="saved", rows=rows, partial=len(saved) != len(rows), wrote=wrote)
    if all(r["saved"] is False for r in rows):
        return dict(base, category="none_saved", rows=rows, wrote=wrote)
    return dict(base, category="unknown", rows=rows, wrote=wrote,
                detail="store_timeout" if raw["timed_out"] else "no_result")


if __name__ == "__main__":
    sys.exit(main())
