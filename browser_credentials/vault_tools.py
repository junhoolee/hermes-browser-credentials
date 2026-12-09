"""``browser_credentials_unlock`` and ``browser_credentials_lock``: open or lock one credential store for this session.

``tool_unlock`` only routes by ``target``: the profile keychain goes to ``BrowserCredentials.tool_keychain_unlock``
and Bitwarden or Aside go to ``vault_unlock.tool_vault_unlock``, the code that opened them before.

``tool_lock`` locks this session's profile keychain file (``security lock-keychain``) or Hermes' Bitwarden session
(the core's ``agent.vault_backends.unlock.lock`` drops the token, then ``bw lock``). After locking it reads the
state again: the keychain file through the read-only lock probe (it never opens a file or shows a dialog), Bitwarden
through the core's ``is_unlocked`` and ``bw status``'s ``status`` field. One Aside vault is locked through its
extension's own lock message (``aside.try_lock``) and read again from a fresh vault page.

Nothing here logs or returns a value, a password or a session token. Each lock writes one audit line.
"""

from __future__ import annotations

import json
import logging
import subprocess
from typing import Any, Optional

from . import store_policy, vault_unlock
from .stores import keychain_file

log = logging.getLogger(__name__)

UNLOCK_TARGETS = ("keychain", "bitwarden", "aside")
LOCK_TARGETS = ("keychain", "bitwarden", "aside")
BW_LOCK_TIMEOUT_S = 30.0

UNLOCK_DESCRIPTION = (
    "Open (unlock) one credential store for this session: target \"keychain\" (this session's profile keychain "
    "hermes-<profile>, before a command reads a value from it with security find-generic-password ... -w), "
    "\"bitwarden\" (when browser_vault or browser_credentials_request says Bitwarden is locked), or \"aside\" (when "
    "the Aside vault is locked). When a password is needed the user types it on a one-time page (link in this "
    "conversation); it is never asked in chat and never stored. One link is one try. Bitwarden locks again 30 "
    "minutes after its last use. The Aside native-authentication mode is not supported: the result says "
    "unavailable/native_input_unsupported. The result never carries a password, a value or a session token. "
    "채팅으로 비밀번호를 묻지 말고 이 도구를 쓴다. 결과에는 값이 없다."
)
UNLOCK_SCHEMA = {
    "name": "browser_credentials_unlock",
    "description": UNLOCK_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": list(UNLOCK_TARGETS),
                       "description": "What to open: this session's profile keychain, the Bitwarden vault, or the "
                                      "Aside vault."},
            "purpose": {"type": "string",
                        "description": "Why it must be opened, one Korean line for the user (1-200 chars). Optional."},
            "aside_vault": {"type": "string",
                            "description": "target=\"aside\" only: the 8-character id of one Aside vault (from an "
                                           "earlier result's vaults[].id). Omit to check every Aside vault."},
        },
        "required": ["target"],
    },
}

LOCK_DESCRIPTION = (
    "Lock one credential store: target \"keychain\" locks this session's profile keychain hermes-<profile>; target "
    "\"bitwarden\" drops Hermes' Bitwarden session and runs bw lock. Call it only when the user asks to lock. After "
    "locking, commands and logins that read from that store fail until browser_credentials_unlock is called again. "
    "The result reads the state again after locking (state_after) and never carries a value. target \"aside\" "
    "locks ONE Aside vault (aside_vault: its 8-character id from browser_credentials_inventory or an unlock "
    "result; required when this Mac has more than one) through the extension's own lock message, never Lock-all; "
    "a locked Aside vault stops scheduled jobs that use its autofill until it is opened again. "
    "사용자가 잠그라고 할 때만 쓴다. 결과에는 값이 없다."
)
LOCK_SCHEMA = {
    "name": "browser_credentials_lock",
    "description": LOCK_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": list(LOCK_TARGETS),
                       "description": "What to lock: this session's profile keychain, the Bitwarden vault, or one "
                                      "Aside vault."},
            "aside_vault": {"type": "string",
                            "description": "target=\"aside\" only: the 8-character id of the one Aside vault to "
                                           "lock."},
        },
        "required": ["target"],
    },
}

# The tools' fixed sentences.
UNLOCK_UNKNOWN_TARGET_NOTE = "target은 keychain, bitwarden, aside 가운데 하나여야 합니다. 요청을 만들지 않았습니다."
LOCK_UNKNOWN_TARGET_NOTE = "target은 keychain, bitwarden, aside 가운데 하나여야 합니다. 아무것도 잠그지 않았습니다."
ASIDE_LOCKED_NOTE = ("Aside 금고 {vault}({profiles})를 잠갔습니다. 이 금고의 자동 채우기와 이 금고를 쓰는 예약 작업은 다시 "
                     "열 때까지 멈춥니다. 다른 Aside 금고는 건드리지 않았습니다. " + "다시 쓰려면 browser_credentials_unlock을 부르세요.")
ASIDE_ALREADY_LOCKED_NOTE = "Aside 금고 {vault}({profiles})는 이미 잠겨 있어 그대로 두었습니다."
ASIDE_PICK_VAULT_NOTE = ("이 Mac에 Aside 금고가 여럿이라 aside_vault로 잠글 금고 하나를 정해야 합니다. vaults의 id 가운데 "
                         "사용자가 말한 금고를 골라 다시 부르세요. 아무것도 잠그지 않았습니다.")
ASIDE_LOCK_FAILED_NOTE = "Aside 금고 {vault}({profiles})를 잠그지 못했습니다. 잠근 뒤 다시 읽은 상태가 {state}입니다."
ASIDE_NATIVE_LOCK_NOTE = "Aside 금고 {vault}({profiles})는 기기 인증 방식이라 상태를 확인할 수 없어 잠그지 않았습니다."
REOPEN_SENTENCE = "다시 쓰려면 browser_credentials_unlock을 부르세요."
KEYCHAIN_LOCKED_NOTE = "키체인 `{file}`을 잠갔습니다. 이 키체인의 값을 읽는 명령은 다시 열 때까지 실패합니다. " + REOPEN_SENTENCE
KEYCHAIN_ALREADY_LOCKED_NOTE = "키체인 `{file}`은 이미 잠겨 있어 그대로 두었습니다. " + REOPEN_SENTENCE
KEYCHAIN_NONE_NOTE = "이 프로필의 키체인 `{file}`이 없어 잠글 것이 없습니다."
KEYCHAIN_LOCK_FAILED_NOTE = "키체인 `{file}`을 잠그지 못했습니다(사유 {why})."
KEYCHAIN_STATE_UNKNOWN_NOTE = "키체인 `{file}`의 잠김 상태를 읽지 못해 잠그지 않았습니다."
BITWARDEN_LOCKED_NOTE = ("Bitwarden 금고를 잠갔습니다. browser_vault list와 fill, Bitwarden을 쓰는 로그인은 다시 열 때까지 "
                         "실패합니다. " + REOPEN_SENTENCE)
BITWARDEN_ALREADY_LOCKED_NOTE = "Hermes의 Bitwarden 금고는 이미 잠겨 있어 그대로 두었습니다. " + REOPEN_SENTENCE
BITWARDEN_BW_NOT_FOUND_NOTE = (" 이 장비에서 Bitwarden CLI(bw)를 찾지 못해 bw lock은 부르지 않았습니다. Hermes가 쥔 "
                               "세션은 지웠습니다.")
BITWARDEN_BW_FAILED_NOTE = " bw lock이 실패했습니다. Hermes가 쥔 세션은 지웠습니다."
BITWARDEN_BW_TIMEOUT_NOTE = " bw lock이 30초 안에 끝나지 않았습니다. Hermes가 쥔 세션은 지웠습니다."
BITWARDEN_STILL_UNLOCKED_NOTE = "Bitwarden 금고를 잠근 뒤에도 Hermes의 Bitwarden 세션이 남아 있습니다."
BITWARDEN_NO_CORE_NOTE = "이 Hermes에서는 Bitwarden 금고 상태를 읽을 수 없어 잠그지 않았습니다."
BW_REASON_NOTES = {"bw_not_found": BITWARDEN_BW_NOT_FOUND_NOTE, "bw_failed": BITWARDEN_BW_FAILED_NOTE,
                   "bw_timeout": BITWARDEN_BW_TIMEOUT_NOTE}

# The audit line: the same ``vault_unlock`` event as an unlock, with a lock kind (docs/protocol.md 12).
LOCK_AUDIT = {"keychain": ("keychain_lock", "키체인 잠그기", "keychain"),
              "bitwarden": ("bitwarden_lock", "Bitwarden 잠그기", "bitwarden"),
              "aside": ("aside_lock", "Aside 금고 잠그기", "aside")}
POLICY_KINDS = {"keychain": "keychain_unlock", "bitwarden": "bitwarden_unlock", "aside": "aside_unlock"}


# --- unlock ------------------------------------------------------------------------------------------------

def tool_unlock(svc: Any, args: dict, *, task_id: Optional[str] = None) -> str:
    """``browser_credentials_unlock``: route ``target`` to the code that opens that store."""
    args = dict(args or {})
    target = args.get("target")
    if target not in UNLOCK_TARGETS:
        return vault_unlock._result(target if isinstance(target, str) else None, "failed", reason="unknown_target",
                                    note=UNLOCK_UNKNOWN_TARGET_NOTE)
    if target != "keychain":
        return vault_unlock.tool_vault_unlock(svc, args, task_id=task_id)
    if args.get("aside_vault") is not None:
        out = json.loads(svc.unlock_result("failed", password_state=None, reason="aside_vault_not_for_target",
                                           note=vault_unlock.ASIDE_VAULT_ARG_NOTE))
    else:
        out = json.loads(svc.tool_keychain_unlock({k: args[k] for k in ("purpose",) if k in args}))
    return json.dumps({"success": out.pop("success", False), "target": "keychain", **out}, ensure_ascii=False)


# --- lock --------------------------------------------------------------------------------------------------

def _lock_result(target: Any, status: str, *, state_after: str, note: str, reason: Optional[str] = None,
                 **extra: Any) -> dict:
    out: dict = {"success": state_after == "locked", "target": target, "status": status, "reason": reason,
                 "state_after": state_after}
    out.update(extra)
    out["note"] = note
    out["browser_credentials"] = {"request_id": None}
    return out


def tool_lock(svc: Any, args: dict, *, task_id: Optional[str] = None) -> str:
    """``browser_credentials_lock``. ``task_id`` is unused: locking needs no page and no core tool."""
    args = args or {}
    target = args.get("target")
    if target not in LOCK_TARGETS:
        out = _lock_result(target if isinstance(target, str) else None, "failed", state_after="unknown",
                           reason="unknown_target", note=LOCK_UNKNOWN_TARGET_NOTE)
        return json.dumps(out, ensure_ascii=False)  # no target, no audit line (as an unlock)
    policy = svc.policy()
    refused = store_policy.refusal(policy, POLICY_KINDS[target], "잠그지 않았습니다")
    if refused is not None:
        extra = {"keychain_file": keychain_file.name_for(svc.session_profile())} if target == "keychain" \
            else {"cli_status": None}
        out = _lock_result(target, "failed", state_after="unknown", note=refused,
                           reason="config_error" if policy.state == "error" else "store_disabled", **extra)
    elif target == "keychain":
        out = _lock_keychain(svc)
    elif target == "aside":
        out = _lock_aside(svc, args.get("aside_vault"))
    else:
        out = _lock_bitwarden()
    _audit_lock(svc, target, out)
    return json.dumps(out, ensure_ascii=False)


def _probe(plugin: Any, path: Any) -> str:
    """``locked``, ``unlocked``, ``missing`` or ``unknown`` from the read-only lock probe (never opens the file)."""
    try:
        got = plugin.LOCK_PROBE(str(path))
    except Exception:  # health: allow BLE001 - an unknown state
        got = None
    return got if got in ("locked", "unlocked", "missing") else "unknown"


def _lock_keychain(svc: Any) -> dict:
    """This session's profile keychain file only (no profile argument)."""
    from . import plugin

    profile = svc.session_profile()
    file = keychain_file.name_for(profile)

    def done(status: str, state_after: str, note: str, reason: Optional[str] = None) -> dict:
        return _lock_result("keychain", status, state_after=state_after, note=note, reason=reason,
                            keychain_file=file)

    if not keychain_file.valid_profile(profile):
        return done("unavailable", "unknown", KEYCHAIN_LOCK_FAILED_NOTE.format(file=file, why="keychain_unavailable"),
                    reason="keychain_unavailable")
    path = keychain_file.path_for(profile, keychain_dir=plugin.KEYCHAIN_DIR)
    if not path.is_file():
        return done("no_keychain", "unknown", KEYCHAIN_NONE_NOTE.format(file=file))
    before = _probe(plugin, path)
    if before == "missing":
        return done("no_keychain", "unknown", KEYCHAIN_NONE_NOTE.format(file=file))
    if before == "locked":
        return done("already_locked", "locked", KEYCHAIN_ALREADY_LOCKED_NOTE.format(file=file))
    if before != "unlocked":
        return done("failed", "unknown", KEYCHAIN_STATE_UNKNOWN_NOTE.format(file=file), reason="keychain_unavailable")
    got = keychain_file.lock(profile, security_path=plugin.KEYCHAIN_SECURITY, keychain_dir=plugin.KEYCHAIN_DIR)
    after = _probe(plugin, path)
    state_after = after if after in ("locked", "unlocked") else "unknown"
    if state_after == "locked":
        return done("locked", "locked", KEYCHAIN_LOCKED_NOTE.format(file=file))
    if got.get("ok") is not True:
        why = "keychain_timeout" if got.get("error") == "keychain_timeout" else "keychain_unavailable"
        log.warning("browser-credentials: the profile keychain could not be locked (%s)", why)
        return done("failed", state_after, KEYCHAIN_LOCK_FAILED_NOTE.format(file=file, why=why), reason=why)
    why = "still_unlocked" if state_after == "unlocked" else "keychain_unavailable"
    return done("failed", state_after, KEYCHAIN_LOCK_FAILED_NOTE.format(file=file, why=why), reason=why)


def _run_bw_lock(bw: str, env: dict) -> Optional[str]:
    """``bw lock --nointeraction`` once; ``None`` on exit code 0, else ``bw_timeout`` or ``bw_failed``. Nothing
    ``bw`` prints is kept."""
    try:
        proc = subprocess.run([bw, "lock", "--nointeraction"], env=dict(env), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=BW_LOCK_TIMEOUT_S, check=False)
        rc = proc.returncode
        proc = None
    except subprocess.TimeoutExpired:
        return "bw_timeout"
    except (OSError, subprocess.SubprocessError):
        return "bw_failed"
    return None if rc == 0 else "bw_failed"


def _lock_bitwarden() -> dict:
    """Drop the core's session for this profile, then ``bw lock``; read the state again."""
    try:
        from agent.vault_backends import unlock
    except Exception:  # health: allow BLE001 - outside a Hermes install
        return _lock_result("bitwarden", "unavailable", state_after="unknown", note=BITWARDEN_NO_CORE_NOTE,
                            cli_status=None)
    if not unlock.is_unlocked("bitwarden"):
        return _lock_result("bitwarden", "already_locked", state_after="locked", note=BITWARDEN_ALREADY_LOCKED_NOTE,
                            cli_status=None)
    unlock.lock("bitwarden")
    backend = vault_unlock._core_bitwarden()
    bw = vault_unlock.bw_path(backend)
    cli_status = None
    if not bw:
        reason: Optional[str] = "bw_not_found"
    else:
        env = vault_unlock.bw_env(backend)
        reason = _run_bw_lock(bw, env)
        cli_status = vault_unlock.bw_status(bw, env)
        env.clear()
    state_after = "unlocked" if unlock.is_unlocked("bitwarden") else "locked"
    if state_after != "locked":
        return _lock_result("bitwarden", "failed", state_after=state_after, reason="still_unlocked",
                            note=BITWARDEN_STILL_UNLOCKED_NOTE, cli_status=cli_status)
    if reason is not None:
        log.warning("browser-credentials: bw lock did not finish (%s); the Hermes session was dropped", reason)
    return _lock_result("bitwarden", "locked", state_after="locked", reason=reason,
                        note=BITWARDEN_LOCKED_NOTE + BW_REASON_NOTES.get(reason or "", ""), cli_status=cli_status)


def _lock_aside(svc: Any, aside_vault: Any) -> dict:
    """One Aside vault: read its state, send the extension's lock message only when it reads ``unlocked``, read the
    state again from a fresh vault page. The vault id must be given when there is more than one vault."""
    import re
    from pathlib import Path

    from . import aside

    def done(status: str, state_after: str, note: str, reason: Optional[str] = None, vault: Any = None,
             shown: Optional[list] = None) -> dict:
        return _lock_result("aside", status, state_after=state_after, note=note, reason=reason,
                            vault=getattr(vault, "id", None), vaults=[v.public() for v in (shown or [])])

    bin_path = aside.aside_bin()
    if not bin_path:
        return done("unavailable", "unknown", vault_unlock.ASIDE_NOT_FOUND_NOTE, reason="aside_not_found")
    if aside_vault is not None and not (isinstance(aside_vault, str) and re.fullmatch(r"[0-9a-f]{8}", aside_vault)):
        return done("failed", "unknown", vault_unlock.UNKNOWN_VAULT_NOTE, reason="unknown_vault")
    if not aside.app_running(bin_path):
        return done("unavailable", "unknown", vault_unlock.ASIDE_NOT_RUNNING_NOTE, reason="aside_not_running")
    vaults = aside.list_vaults(bin_path)
    if not vaults:
        return done("unavailable", "unknown", vault_unlock.NO_VAULT_ACCOUNT_NOTE, reason="no_vault_account")
    if aside_vault is None and len(vaults) > 1:
        return done("failed", "unknown", ASIDE_PICK_VAULT_NOTE, reason="pick_vault", shown=vaults)
    targets = [v for v in vaults if aside_vault is None or v.id == aside_vault]
    if len(targets) != 1:
        return done("failed", "unknown", vault_unlock.UNKNOWN_VAULT_NOTE, reason="unknown_vault")
    v = targets[0]
    names = {"vault": v.id, "profiles": ", ".join(v.public().get("profiles") or [])}
    lock = Path(svc.hermes_root()) / "secure-input" / "aside.lock"
    try:
        before = aside.check_state(v, lock_path=lock)["state"]
        if before == "locked":
            return done("already_locked", "locked", ASIDE_ALREADY_LOCKED_NOTE.format(**names), vault=v)
        if before == "native_auth_required":
            return done("failed", "unknown", ASIDE_NATIVE_LOCK_NOTE.format(**names), reason="native_auth", vault=v)
        if before != "unlocked":
            return done("failed", "unknown", vault_unlock.ASIDE_STATE_UNKNOWN_NOTE, reason="aside_state_unknown",
                        vault=v)
        got = aside.try_lock(v, lock_path=lock)
    except aside.AsideBusy:
        return done("unavailable", "unknown", vault_unlock.ASIDE_BUSY_NOTE, reason="busy", vault=v)
    after = got["state"]
    if after == "locked":
        return done("locked", "locked", ASIDE_LOCKED_NOTE.format(**names), vault=v)
    log.warning("browser-credentials: the Aside vault did not read locked after the lock message (%s, sent %s)",
                after, got.get("sent"))
    return done("failed", after if after in ("unlocked", "locked") else "unknown",
                ASIDE_LOCK_FAILED_NOTE.format(state=after, **names),
                reason="still_unlocked" if after == "unlocked" else "aside_state_unknown", vault=v)


def _audit_lock(svc: Any, target: str, out: dict) -> None:
    """One ``vault_unlock`` line with kind ``keychain_lock`` or ``bitwarden_lock`` in the session profile's audit
    log: the target, the result word, the reason and ``state_after``. Never a value. A failure here changes nothing."""
    try:
        from . import audit
        kind, label, storage = LOCK_AUDIT[target]
        detail = {"target": target, "vault": out.get("vault"), "via": None, "result": out.get("status"),
                  "reason": out.get("reason"), "state_after": out.get("state_after")}
        if not audit.write_unbound(svc.hermes_root(), svc.session_profile(), "vault_unlock", request_id=None,
                                   requester=svc.requester("agent"), purpose=None, kind=kind, label=label,
                                   storage={"type": storage}, detail=detail):
            log.warning("browser-credentials: the lock audit line could not be written")
    except Exception as exc:  # health: allow BLE001 - the audit line never changes the tool result
        log.warning("browser-credentials: the lock audit line could not be written (%s)", type(exc).__name__)
