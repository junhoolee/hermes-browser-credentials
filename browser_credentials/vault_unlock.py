"""``browser_credentials_unlock`` (target bitwarden or aside): open an external password manager for this session through the one-time page.

Mechanism (docs/protocol.md 11.8), the same as ``otp_flow``: Hermes' ``browser_vault action=unlock`` asks the
per-thread unlock-prompt slot (``agent.vault_backends.unlock.get_unlock_prompt_callback``) for the master password.
A chat session installs no unlock prompt, so the core answers ``unlock_unavailable`` there. This tool runs on the
agent's tool thread, puts ``BrowserCredentials.unlock_prompt`` (our page, ``bitwarden_unlock`` kind) in that slot,
dispatches Hermes' own ``browser_vault`` handler on the SAME thread through ``ctx.dispatch_tool`` and puts the
previous callback back in ``finally``. Hermes runs ``bw unlock`` and keeps the session token; this module never
sees the token.

Before that, a Bitwarden CLI that was never logged in (``bw status`` says ``unauthenticated``) is logged in once
with the user's personal API key, read from this profile's keychain file (items ``bitwarden-client-id`` and
``bitwarden-client-secret``, saved earlier with ``browser_credentials_request kind="api_key"``). The two values exist only
in the ``bw login`` child's environment and in local variables that are dropped after the call.

Nothing here logs or returns the master password, the API key values, the session token or ``bw``'s own text.
Each target has one function (:data:`TARGETS`); a later target is a new function.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from functools import partial
from typing import Any, Callable, Optional

from . import store_policy
from .stores import keychain_file

log = logging.getLogger(__name__)

TARGET_NAMES = ("bitwarden", "aside")
DEFAULT_PURPOSE = "Bitwarden 금고를 열어야 합니다"
# The profile keychain file is read with the absolute path of ``security`` (tests replace it).
SECURITY_PATH = keychain_file.SECURITY_PATH
KEYCHAIN_SERVICE_PREFIX = "hermes-secure-input."
KEYCHAIN_ACCOUNT = "hermes-secure-input"
API_KEY_ITEMS = (("BW_CLIENTID", "bitwarden-client-id"), ("BW_CLIENTSECRET", "bitwarden-client-secret"))
BW_STATUS_TIMEOUT_S = 30.0
BW_LOGIN_TIMEOUT_S = 60.0
_RC_ITEM_NOT_FOUND = 44
# A copy of hermes-agent agent/vault_backends/bitwarden.py ``_ENV_KEEP`` (used when the core backend object cannot
# be had; a test compares the two). Every bw child keeps only these variables, so it sees the data folder the core's
# bw sees (BITWARDENCLI_APPDATA_DIR, HOME).
BW_ENV_KEEP = ("PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SystemRoot",
               "TMPDIR", "TMP", "TEMP", "XDG_CONFIG_HOME", "BITWARDENCLI_APPDATA_DIR")

# docs/protocol.md 13: the tool's fixed sentences, word for word.
RELOCK_SENTENCE = "마지막으로 쓴 뒤 30분이 지나면 다시 잠깁니다. 그때는 이 도구를 다시 부르세요."
UNLOCKED_NOTE = ("Bitwarden 금고를 열었습니다. browser_vault list와 fill로 로그인 항목을 쓸 수 있습니다. "
                 + RELOCK_SENTENCE)
ALREADY_UNLOCKED_NOTE = "Bitwarden 금고가 이미 열려 있어 링크를 만들지 않았습니다. " + RELOCK_SENTENCE
NEEDS_API_KEY_NOTE = (
    "Bitwarden CLI가 아직 로그인되어 있지 않고, 첫 로그인에 쓸 개인 API 키가 이 프로필의 키체인에 없습니다. "
    "개인 API 키는 Bitwarden 웹 금고의 계정 설정 > 보안 > 키에서 만들 수 있습니다. "
    "missing의 값마다 browser_credentials_request를 kind=\"api_key\", env_var=<missing의 env_var>, "
    "keychain_item=<missing의 keychain_item>, "
    "stores=[{\"store\": \"keychain\", \"reason\": \"Bitwarden CLI 첫 로그인에 씁니다\"}]로 부르고, "
    "purpose와 label은 한국어로 적으세요. 두 값이 저장된 뒤 이 도구를 다시 부르세요.")
KEYCHAIN_LOCKED_NOTE = ("첫 로그인에 쓸 API 키가 있는 이 프로필의 키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 "
                        "없습니다. browser_credentials_unlock을 target keychain으로 먼저 부른 뒤 이 도구를 다시 부르세요.")
KEYCHAIN_UNREADABLE_NOTE = "첫 로그인에 쓸 API 키를 이 프로필의 키체인에서 읽지 못했습니다."
LOGIN_FAILED_NOTE = "API 키로 로그인하지 못했습니다. 키 값이 맞는지, Bitwarden 서버 주소가 맞는지 확인이 필요합니다."
BW_REJECTED_NOTE = "Bitwarden이 잠금 해제를 받아들이지 않았습니다. 마스터 비밀번호가 맞는지 사용자에게 확인하세요."
NOT_LOGGED_IN_NOTE = ("Bitwarden CLI가 로그인되어 있지 않아 잠금을 풀지 못했습니다. 이 도구를 다시 부르면 API 키로 먼저 "
                      "로그인합니다.")
START_FAILED_NOTE = "입력 페이지를 띄우지 못해 링크를 보내지 못했습니다. 같은 턴에 다시 요청하지 마세요."
REQUEST_FAILED_NOTE = "입력 페이지 요청이 실패해 비밀번호를 받지 못했습니다. 같은 턴에 다시 요청하지 마세요."
EXPIRED_SUFFIX = " 다시 필요하면 사용자에게 알리고 이 도구를 다시 부르세요."
BW_NOT_FOUND_NOTE = ("이 장비에서 Bitwarden CLI(bw)를 찾지 못했습니다. bw를 설치하거나 본체 설정 "
                     "vault.bitwarden.binary_path를 정해야 합니다.")
BACKEND_OFF_NOTE = "본체 설정에서 Bitwarden 로그인 출처가 꺼져 있습니다(vault.bitwarden.enabled: false)."
NO_PROMPT_HERE_NOTE = "이 대화는 사람이 답할 수 없는 곳(cron 등)이라 마스터 비밀번호를 받을 수 없습니다."
STATUS_UNREADABLE_NOTE = "bw status의 결과를 읽지 못했습니다."
RESULT_UNREADABLE_NOTE = "Bitwarden 잠금 해제 결과를 읽지 못했습니다."
UNKNOWN_TARGET_NOTE = "target은 bitwarden 또는 aside여야 합니다. 요청을 만들지 않았습니다."
# target="aside" (docs/protocol.md 11.9, 13)
ASIDE_DEFAULT_PURPOSE = "Aside 금고를 열어야 합니다"
ASIDE_RELOCK_SENTENCE = "Aside 금고가 스스로 다시 잠기는 시간은 Aside 설정을 따릅니다."
ASIDE_UNLOCKED_NOTE = ("Aside 금고를 열었습니다. Aside 브라우저 자동화가 금고의 로그인을 자동 입력할 수 있습니다. "
                       + ASIDE_RELOCK_SENTENCE)
ASIDE_ALREADY_UNLOCKED_NOTE = "Aside 금고가 이미 열려 있어 링크를 만들지 않았습니다. " + ASIDE_RELOCK_SENTENCE
ASIDE_NOT_FOUND_NOTE = "이 장비에서 Aside CLI(aside)를 찾지 못했습니다."
ASIDE_NOT_RUNNING_NOTE = ("Aside 앱이 떠 있지 않아 금고를 확인하지 못했습니다. 플러그인은 Aside 앱을 띄우지 않습니다. "
                          "사용자에게 Aside 앱을 열어 달라고 알리세요.")
NO_VAULT_ACCOUNT_NOTE = "이 장비의 Aside에는 금고가 연결된 브라우저 프로필이 없습니다."
UNKNOWN_VAULT_NOTE = "aside_vault가 이 장비의 Aside 금고 식별자가 아닙니다. 요청을 만들지 않았습니다."
ASIDE_AMBIGUOUS_VAULT_NOTE = "선택된 Aside 금고 식별자가 중복되어 대상을 구분할 수 없습니다. 요청을 만들지 않았습니다."
ASIDE_VAULT_ARG_NOTE = "aside_vault는 target이 aside일 때만 받습니다. 요청을 만들지 않았습니다."
ASIDE_BUSY_NOTE = "다른 Aside 금고 작업이 30초 안에 끝나지 않아 멈췄습니다. 잠시 뒤 이 도구를 다시 부르세요."
ASIDE_REJECTED_NOTE = "Aside가 잠금 해제를 받아들이지 않았습니다. Aside 비밀번호가 맞는지 사용자에게 확인하세요."
ASIDE_STATE_UNKNOWN_NOTE = "Aside 금고 화면에서 잠김 여부를 읽지 못했습니다."
SETTING_ASIDE_KEYCHAIN = "aside_password_keychain_item"
DEFAULT_PURPOSES = {"bitwarden": DEFAULT_PURPOSE, "aside": ASIDE_DEFAULT_PURPOSE}


def _result(target: Any, status: str, *, reason: Optional[str] = None, note: str = "",
            request_id: Optional[str] = None, missing: Optional[list] = None, via: Any = "-",
            vaults: Optional[list] = None) -> str:
    """The tool result. ``target="aside"`` adds ``via`` (``keychain``, ``link`` or null) and ``vaults``
    (``[{"id", "profiles", "state"}]``, docs/protocol.md 11.9); pass ``via`` to get both."""
    out: dict = {"success": status in ("unlocked", "already_unlocked"), "target": target, "status": status,
                 "reason": reason}
    if missing is not None:
        out["missing"] = missing
    if via != "-":
        out["via"] = via
        out["vaults"] = list(vaults or [])
    out["note"] = note
    out["browser_credentials"] = {"request_id": request_id}
    return json.dumps(out, ensure_ascii=False)


def tool_vault_unlock(svc: Any, args: dict, *, task_id: Optional[str] = None,
                      requester: Optional[dict] = None) -> str:
    """The tool (and the two commands: ``requester`` is then the user's, docs/protocol.md 11.6)."""
    args = args or {}
    target = args.get("target")
    handler = TARGETS.get(target) if isinstance(target, str) else None
    if handler is None:  # no target, no line: the audit line names a target (docs/protocol.md 12)
        return _result(target if isinstance(target, str) else None, "failed", reason="unknown_target",
                       note=UNKNOWN_TARGET_NOTE)
    target = str(target)
    info: dict = {}
    extra: dict = {"audit": info} if target == "aside" else {}
    raw = args.get("purpose")
    purpose = None
    policy = svc.policy()  # docs/protocol.md 11.14: a wrong setting, or a vault this profile does not use
    refused = store_policy.refusal(policy, AUDIT_KINDS[target][0], "금고를 열지 않았습니다")
    if refused is not None:
        out = _result(target, "failed", reason="config_error" if policy.state == "error" else "store_disabled",
                      note=refused, **({"via": None} if target == "aside" else {}))
    elif "aside_vault" in args and args.get("aside_vault") is not None and target != "aside":
        out = _result(target, "failed", reason="aside_vault_not_for_target", note=ASIDE_VAULT_ARG_NOTE)
    else:
        if target == "aside" and args.get("aside_vault") is not None:
            extra["aside_vault"] = args["aside_vault"]
        purpose = DEFAULT_PURPOSES[target] if raw is None else svc.unlock_purpose(raw)
        if purpose is None:
            from .plugin import UNLOCK_PURPOSE_NOTE
            out = _result(target, "failed", reason="bad_purpose", note=UNLOCK_PURPOSE_NOTE,
                          **({"via": None} if target == "aside" else {}))
        else:
            out = handler(svc, purpose=purpose, task_id=task_id, requester=requester, **extra)
    _audit_unlock(svc, target, out, info, purpose=purpose, requester=requester)
    return out


AUDIT_KINDS = {"bitwarden": ("bitwarden_unlock", "Bitwarden 잠금 해제"),
               "aside": ("aside_unlock", "Aside 금고 잠금 해제")}


def _audit_unlock(svc: Any, target: str, out: str, info: dict, *, purpose: Optional[str],
                  requester: Optional[dict]) -> None:
    """One ``vault_unlock`` line in the session profile's audit log (docs/protocol.md 12): the target, the Aside
    vault id (8 hex, ``info["vault"]``), how it was opened, the result word and reason, the link's request. Never a
    value, an e-mail, a vault account's real id or a keychain item name. A failure here changes nothing."""
    try:
        from . import audit
        res = json.loads(out)
        request_id = (res.get("browser_credentials") or {}).get("request_id")
        if target == "aside":
            via = res.get("via")
        else:
            via = "link" if request_id else None
        vault = info.get("vault") if target == "aside" else None
        detail = {"target": target, "vault": vault if isinstance(vault, str) else None,
                  "via": via if via in ("keychain", "link") else None, "result": res.get("status"),
                  "reason": res.get("reason")}
        kind, label = AUDIT_KINDS[target]
        if not audit.write_unbound(svc.hermes_root(), svc.session_profile(), "vault_unlock", request_id=request_id,
                                   requester=requester or svc.requester("agent"), purpose=purpose, kind=kind,
                                   label=label, storage={"type": "bitwarden" if target == "bitwarden" else "aside"},
                                   detail=detail):
            log.warning("browser-credentials: the vault_unlock audit line could not be written")
    except Exception as exc:  # health: allow BLE001 - the audit line never changes the tool result
        log.warning("browser-credentials: the vault_unlock audit line could not be written (%s)", type(exc).__name__)


# --- bitwarden ---------------------------------------------------------------------------------------

def _core_bitwarden() -> Any:
    """Hermes' Bitwarden backend object (``None``: Hermes is not importable, or Bitwarden is off or not found)."""
    try:
        from agent.vault_backends.base import enabled_backends
        return next((b for b in enabled_backends() if b.name == "bitwarden"), None)
    except Exception:  # health: allow BLE001 - outside a Hermes install
        return None


def _configured_binary() -> str:
    try:
        from hermes_cli.config import load_config_readonly
        section = ((load_config_readonly() or {}).get("vault") or {}).get("bitwarden") or {}
        return str(section.get("binary_path") or "") if isinstance(section, dict) else ""
    except Exception:  # health: allow BLE001
        return ""


def bw_path(backend: Any) -> Optional[str]:
    """The ``bw`` Hermes runs: the backend's own rule (``vault.bitwarden.binary_path``, else PATH)."""
    if backend is not None:
        try:
            return str(backend._bw())
        except Exception:  # health: allow BLE001 - not found
            return None
    explicit = _configured_binary()
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    return shutil.which("bw")


def bw_env(backend: Any) -> dict:
    """The environment of every ``bw`` child: the core's (``_env(None)``), else the same rule from the copy."""
    if backend is not None:
        try:
            env = backend._env(None)
            if isinstance(env, dict):
                return dict(env)
        except Exception:  # health: allow BLE001 - fall back to the copy
            pass
    env = {k: os.environ[k] for k in BW_ENV_KEEP if k in os.environ}
    env["NO_COLOR"] = "1"
    return env


def bw_status(bw: str, env: dict) -> Optional[str]:
    """``unauthenticated``, ``locked``, ``unlocked`` or ``None`` (no answer)."""
    try:
        proc = subprocess.run([bw, "status", "--nointeraction"], env=dict(env), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=BW_STATUS_TIMEOUT_S, check=False)
        data = json.loads((proc.stdout or "").strip() or "null")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    state = data.get("status") if isinstance(data, dict) else None
    return state if state in ("unauthenticated", "locked", "unlocked") else None


class _KeychainReadError(Exception):
    pass


def _read_item(path: str, item: str) -> Optional[str]:
    """The value of the plugin's own item ``item`` in the keychain file ``path`` (``None``: not there). The value
    comes on ``security``'s standard output only; it is never in the arguments."""
    r = keychain_file._run(SECURITY_PATH, ["find-generic-password", "-s", KEYCHAIN_SERVICE_PREFIX + item,
                                           "-a", KEYCHAIN_ACCOUNT, "-w", path], capture=True)
    if r["timeout"]:
        raise _KeychainReadError("timeout")
    if r["rc"] == _RC_ITEM_NOT_FOUND:
        return None
    if r["rc"] != 0:
        raise _KeychainReadError(f"rc {r['rc']}")
    value = r["out"].decode("utf-8", "replace")
    r["out"] = b""
    if value.endswith("\n"):
        value = value[:-1]
    return value or None


def _first_login(svc: Any, bw: str, env: dict) -> Optional[str]:
    """docs/protocol.md 11.8 step 4. ``None`` once ``bw login --apikey`` succeeded, else the tool result."""
    line = svc.unlock_inspect()  # opens the profile keychain itself while its password is the first one
    error = line.get("error")
    if error == "keychain_locked":
        return _result("bitwarden", "keychain_locked", note=KEYCHAIN_LOCKED_NOTE)
    values: dict = {}
    if line.get("exists") is True and error is None and line.get("locked") is False:
        from . import plugin as _plugin
        path = str(keychain_file.path_for(svc.session_profile(), keychain_dir=_plugin.KEYCHAIN_DIR))
        try:
            for env_var, item in API_KEY_ITEMS:
                value = _read_item(path, item)
                if value is not None:
                    values[env_var] = value
        except _KeychainReadError as exc:
            values.clear()
            log.warning("browser-credentials: Bitwarden API key items could not be read (%s)", exc)
            return _result("bitwarden", "failed", reason="keychain_unreadable", note=KEYCHAIN_UNREADABLE_NOTE)
    elif not (line.get("exists") is not True and error in (None, "keychain_missing")):
        log.warning("browser-credentials: profile keychain check failed (%s)", error if isinstance(error, str) else "?")
        return _result("bitwarden", "failed", reason="keychain_unreadable", note=KEYCHAIN_UNREADABLE_NOTE)
    missing = [{"env_var": e, "keychain_item": i} for e, i in API_KEY_ITEMS if e not in values]
    if missing:
        values.clear()
        return _result("bitwarden", "needs_api_key", missing=missing, note=NEEDS_API_KEY_NOTE)
    child_env = dict(env)
    child_env.update(values)
    values.clear()
    try:
        proc = subprocess.run([bw, "login", "--apikey", "--nointeraction"], env=child_env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=BW_LOGIN_TIMEOUT_S, check=False)
        rc: Any = proc.returncode
        proc = None
    except (OSError, subprocess.SubprocessError) as exc:
        rc = type(exc).__name__
    finally:
        child_env.clear()
    if rc != 0:
        log.warning("browser-credentials: Bitwarden CLI first login failed (exit %s)", rc)
        return _result("bitwarden", "login_failed", reason="bw_login_failed", note=LOGIN_FAILED_NOTE)
    log.info("browser-credentials: Bitwarden CLI first login done")
    return None


def _declined(report: dict, target: str = "bitwarden", **aside_fields) -> str:
    """The ``declined`` result of a link that gave no password. ``aside_fields``: ``via``/``vaults`` (aside)."""
    from .plugin import CANCELLED_NOTE, REJECTED_NOTE, expired_note
    status, reason = report.get("status"), report.get("reason")
    request_id = report.get("request_id")
    if status == "expired":
        limits = {k: report[k] for k in ("open_s", "submit_s") if report.get(k) is not None}
        note = expired_note(reason, **limits) + EXPIRED_SUFFIX
        return _result(target, "declined", reason="expired", note=note, request_id=request_id, **aside_fields)
    if status == "cancelled":
        note = REJECTED_NOTE if reason == "user_cancelled" else CANCELLED_NOTE
        return _result(target, "declined", reason="cancelled", note=note, request_id=request_id, **aside_fields)
    if status == "start_failed":
        return _result(target, "declined", reason="start_failed", note=START_FAILED_NOTE, **aside_fields)
    return _result(target, "declined", reason="failed", note=REQUEST_FAILED_NOTE, request_id=request_id,
                   **aside_fields)


def unlock_bitwarden(svc: Any, *, purpose: str, task_id: Optional[str] = None,
                     requester: Optional[dict] = None) -> str:
    """docs/protocol.md 11.8, steps 1-7 for ``target="bitwarden"``."""
    backend = _core_bitwarden()
    bw = bw_path(backend)
    if not bw:
        return _result("bitwarden", "unavailable", reason="bw_not_found", note=BW_NOT_FOUND_NOTE)
    try:
        from agent.vault_backends import unlock
    except Exception:  # health: allow BLE001 - outside a Hermes install
        return _result("bitwarden", "unavailable", reason="backend_off", note=BACKEND_OFF_NOTE)
    if backend is None:
        return _result("bitwarden", "unavailable", reason="backend_off", note=BACKEND_OFF_NOTE)
    if unlock.is_unlocked("bitwarden"):
        return _result("bitwarden", "already_unlocked", note=ALREADY_UNLOCKED_NOTE)
    env = bw_env(backend)
    state = bw_status(bw, env)
    if state is None:
        return _result("bitwarden", "failed", reason="bw_status_unreadable", note=STATUS_UNREADABLE_NOTE)
    if state == "unauthenticated":
        done = _first_login(svc, bw, env)
        if done is not None:
            return done

    report: dict = {}
    prompt: Callable[[str, str], str] = partial(svc.unlock_prompt, purpose=purpose, report=report,
                                                    requester=requester)
    previous = unlock.get_unlock_prompt_callback()
    unlock.set_unlock_prompt_callback(prompt)
    try:
        raw = svc.ctx.dispatch_tool("browser_vault", {"action": "unlock", "backend": "bitwarden"}, task_id=task_id)
    except Exception as exc:  # health: allow BLE001 - the kind of error only
        log.warning("browser-credentials: browser_vault unlock raised (%s)", type(exc).__name__)
        raw = None
    finally:
        unlock.set_unlock_prompt_callback(previous)
    return _core_result(raw, report, lambda: bw_status(bw, env))


def _core_result(raw: Any, report: dict, status: Callable[[], Optional[str]] = lambda: None) -> str:
    """Hermes' ``browser_vault_unlock`` answer as the tool result (4.4). The core's ``error`` text is never copied
    and never read: why an unlock failed comes from ``bw status`` (``status``) asked again after the failure."""
    request_id = report.get("request_id")
    try:
        result = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        result = None
    if not isinstance(result, dict):
        return _result("bitwarden", "failed", reason="unreadable_result", note=RESULT_UNREADABLE_NOTE,
                       request_id=request_id)
    if result.get("success") is True:
        if result.get("already_unlocked") is True:
            return _result("bitwarden", "already_unlocked", note=ALREADY_UNLOCKED_NOTE)
        return _result("bitwarden", "unlocked", note=UNLOCKED_NOTE, request_id=request_id)
    kind = result.get("error_type")
    error = str(result.get("error") or "")
    if kind == "unlock_cancelled":
        return _declined(report)
    if kind == "unlock_failed":
        if status() == "unauthenticated":
            return _result("bitwarden", "unlock_failed", reason="not_logged_in", note=NOT_LOGGED_IN_NOTE,
                           request_id=request_id)
        return _result("bitwarden", "unlock_failed", reason="bw_rejected", note=BW_REJECTED_NOTE,
                       request_id=request_id)
    if kind == "unlock_unavailable":
        return _result("bitwarden", "unavailable", reason="no_prompt_here", note=NO_PROMPT_HERE_NOTE)
    if error.startswith("No unlockable vault backend"):
        return _result("bitwarden", "unavailable", reason="backend_off", note=BACKEND_OFF_NOTE)
    return _result("bitwarden", "failed", reason="unreadable_result", note=RESULT_UNREADABLE_NOTE,
                   request_id=request_id)


# --- aside -------------------------------------------------------------------------------------------

def _read_listed_item(item: dict) -> Optional[str]:
    """The value of an allow-list keychain item (docs/protocol.md 11.9): ``security find-generic-password -s
    <service> -a <account> -w`` in the user's keychain search list; the value only comes on standard output.
    ``None``: not there, not readable, or empty."""
    r = keychain_file._run(SECURITY_PATH, ["find-generic-password", "-s", item["service"], "-a", item["account"],
                                           "-w"], capture=True)
    if r["timeout"] or r["rc"] != 0:
        log.warning("browser-credentials: the Aside password keychain item could not be read (%s)",
                    "timeout" if r["timeout"] else f"rc {r['rc']}")
        return None
    value = r["out"].decode("utf-8", "replace")
    r["out"] = b""
    if value.endswith("\n"):
        value = value[:-1]
    return value or None


def aside_keychain_items(svc: Any, vaults: list) -> dict:
    """``{vault id: allow-list item}`` from the setting ``aside_password_keychain_item`` (docs/protocol.md 1.4):
    an allow-list id (the only vault account, or the one connected to app account ``u0``) or a table ``{vault id:
    allow-list id}``. An id outside ``keychain_items`` is not used (one warning line, no value)."""
    raw = svc.setting(SETTING_ASIDE_KEYCHAIN, None)
    if raw is None:
        return {}
    wanted: dict = {}
    if isinstance(raw, str):
        owner = vaults[0] if len(vaults) == 1 else next((v for v in vaults if "u0" in v.cli_accounts), None)
        if owner is not None:
            wanted[owner.id] = raw
    elif isinstance(raw, dict):
        wanted = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
    else:
        log.warning("browser-credentials: setting %s is neither an id nor a table; not used", SETTING_ASIDE_KEYCHAIN)
        return {}
    allow = {i["id"]: i for i in svc.allow_list()}
    out = {}
    for vid, item_id in wanted.items():
        if item_id in allow:
            out[vid] = allow[item_id]
        else:
            log.warning("browser-credentials: setting %s names an id that is not in keychain_items; not used",
                        SETTING_ASIDE_KEYCHAIN)
    return out


def unlock_aside(svc: Any, *, purpose: str, task_id: Optional[str] = None, aside_vault: Any = None,
                 requester: Optional[dict] = None, audit: Optional[dict] = None) -> str:
    """docs/protocol.md 11.9: check the Aside vaults on their vault screen, try the keychain value once per locked
    vault, then one link (``aside_unlock``) and one try with what the user typed. ``audit`` (filled in) gets
    ``vault``: the 8-hex id of the vault this call opened or tried (docs/protocol.md 12), else ``None``."""
    audit = audit if audit is not None else {}
    audit["vault"] = None
    from pathlib import Path

    from . import aside

    def done(status: str, *, reason: Optional[str] = None, note: str = "", via: Any = None,
             request_id: Optional[str] = None, vaults_shown: Optional[list] = None) -> str:
        shown = [dict(v.public(), state=states.get(v.id, "unknown")) for v in (vaults_shown or [])]
        return _result("aside", status, reason=reason, note=note, via=via, vaults=shown, request_id=request_id)

    states: dict = {}
    bin_path = aside.aside_bin()
    if not bin_path:
        return done("unavailable", reason="aside_not_found", note=ASIDE_NOT_FOUND_NOTE)
    if aside_vault is not None and not (isinstance(aside_vault, str) and re.fullmatch(r"[0-9a-f]{8}", aside_vault)):
        return done("failed", reason="unknown_vault", note=UNKNOWN_VAULT_NOTE)
    if not aside.app_running(bin_path):
        return done("unavailable", reason="aside_not_running", note=ASIDE_NOT_RUNNING_NOTE)
    vaults = aside.list_vaults(bin_path)
    if not vaults:
        return done("unavailable", reason="no_vault_account", note=NO_VAULT_ACCOUNT_NOTE)
    targets = [v for v in vaults if aside_vault is None or v.id == aside_vault]
    if not targets:
        return done("failed", reason="unknown_vault", note=UNKNOWN_VAULT_NOTE)
    # Public IDs are truncated hashes. Reject ambiguity before ID-keyed state
    # collection or any credential consumer can conflate distinct accounts.
    if len({v.id for v in targets}) != len(targets):
        return done("failed", reason="ambiguous_vault", note=ASIDE_AMBIGUOUS_VAULT_NOTE,
                    vaults_shown=targets)
    if len(targets) == 1:
        audit["vault"] = targets[0].id
    lock = Path(svc.hermes_root()) / "secure-input" / "aside.lock"
    via = None
    try:
        for v in targets:
            states[v.id] = _logged(aside.check_state(v, lock_path=lock), v, "state")
        from . import native_auth
        # Resolve every selected vault before any credential consumer, including
        # native authentication. Unknown is not permission to try another vault.
        if any(states[v.id] not in ("locked", "unlocked", native_auth.STATE) for v in targets):
            return done("failed", reason="aside_state_unknown", note=ASIDE_STATE_UNKNOWN_NOTE,
                        vaults_shown=targets)
        if any(states[v.id] == native_auth.STATE for v in targets):
            return done(**native_auth.denial(), vaults_shown=targets)
        if not any(states[v.id] == "locked" for v in targets):
            if all(states[v.id] == "unlocked" for v in targets):
                return done("already_unlocked", note=ASIDE_ALREADY_UNLOCKED_NOTE, vaults_shown=targets)
            return done("failed", reason="aside_state_unknown", note=ASIDE_STATE_UNKNOWN_NOTE, vaults_shown=targets)
        items = aside_keychain_items(svc, vaults)
        opened: list = []
        for v in targets:
            if states[v.id] != "locked" or v.id not in items:
                continue
            value = _read_listed_item(items[v.id])
            if not value:
                continue
            try:
                states[v.id] = _logged(aside.try_unlock(v, value, lock_path=lock), v, "keychain unlock")
            finally:
                value = None
            if states[v.id] == native_auth.STATE:
                return done(**native_auth.denial(), via=via, vaults_shown=targets)
            # An unresolved recheck invalidates the whole operation, not just
            # this vault: do not read or request another vault's password.
            if states[v.id] not in ("locked", "unlocked"):
                return done("failed", reason="aside_state_unknown", note=ASIDE_STATE_UNKNOWN_NOTE,
                            via=via, vaults_shown=targets)
            if states[v.id] == "unlocked":
                via = "keychain"
                opened.append(v.id)
        if len(opened) == 1:
            audit["vault"] = opened[0]
    except aside.AsideBusy:
        return done("unavailable", reason="busy", note=ASIDE_BUSY_NOTE, via=via, vaults_shown=targets)
    still = [v for v in targets if states[v.id] == "locked"]
    if not still:
        if all(states[v.id] == "unlocked" for v in targets):
            return done("unlocked", note=ASIDE_UNLOCKED_NOTE, via=via, vaults_shown=targets)
        return done("failed", reason="aside_state_unknown", note=ASIDE_STATE_UNKNOWN_NOTE, via=via,
                    vaults_shown=targets)

    report: dict = {}
    password, chosen = svc.aside_unlock_prompt([v.choice() for v in still], purpose=purpose, report=report,
                                               requester=requester)
    request_id = report.get("request_id")
    vault = next((v for v in still if v.id == chosen), None)
    if vault is not None:
        audit["vault"] = vault.id
    if not password or vault is None:
        password = None
        shown = [dict(v.public(), state=states.get(v.id, "unknown")) for v in targets]
        return _declined(report, "aside", via=via, vaults=shown)
    try:
        states[vault.id] = _logged(aside.try_unlock(vault, password, lock_path=lock), vault, "link unlock")
    except aside.AsideBusy:
        return done("unavailable", reason="busy", note=ASIDE_BUSY_NOTE, via=via, request_id=request_id,
                    vaults_shown=targets)
    finally:
        password = None
    if states[vault.id] == native_auth.STATE:
        return done(**native_auth.denial(), via="link", request_id=request_id, vaults_shown=targets)
    if states[vault.id] == "unlocked":
        return done("unlocked", note=ASIDE_UNLOCKED_NOTE, via="link", request_id=request_id, vaults_shown=targets)
    if states[vault.id] == "locked":
        return done("unlock_failed", reason="aside_rejected", note=ASIDE_REJECTED_NOTE, via="link",
                    request_id=request_id, vaults_shown=targets)
    return done("failed", reason="aside_state_unknown", note=ASIDE_STATE_UNKNOWN_NOTE, via="link",
                request_id=request_id, vaults_shown=targets)


def _logged(got: dict, vault: Any, what: str) -> str:
    """One log line per vault-screen operation: the vault id, the state and the clean-up counts (no file name)."""
    log.info("browser-credentials: Aside %s of vault %s: %s (cache_cleaned %s, removed %d)", what, vault.id, got["state"],
             got["cache_cleaned"], got["removed"])
    if not got["cache_cleaned"]:
        log.warning("browser-credentials: Aside cache clean-up after %s of vault %s left files", what, vault.id)
    return got["state"]


TARGETS: dict = {"bitwarden": unlock_bitwarden, "aside": unlock_aside}
