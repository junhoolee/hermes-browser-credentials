"""Where each saved login may be used, and which logins need a person's approval (docs/protocol.md 11.13).

The scope file ``<profile home>/secure-input/login-scopes.json`` (0600, folder 0700) holds, per saved login, the
places it may be used (users of a chat platform, scheduled jobs) and the "approval needed" mark. It never holds a
value or an unmasked login id. The key of a login is made from its store, its site and a one-way digest of its login
id, so overwriting the same login (which gives Hermes a new handle) keeps its scope.

A broken file never falls back to "everything allowed": every scoped decision is then ``config_error``.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from .inventory import mask_identifier
from .profiles import resolve_profile_home

log = logging.getLogger(__name__)

FILE_NAME = "login-scopes.json"
VERSION = 1
SETTING_DEFAULT = "login_scope_default"
SETTING_OWNERS = "owners"
MODES = ("open", "closed")
KEY_PREFIX = "login-"
_KEY_SALT = "hermes-secure-input/login-scope/v1"


class ScopeFileError(Exception):
    """The scope file cannot be read or does not have the shape of docs/protocol.md 11.13."""


# -- the key ----------------------------------------------------------------------------------------------------------
def store_of(login: dict) -> Optional[str]:
    backend = login.get("backend")
    if not isinstance(backend, str) or not backend:
        return None
    return "hermes_vault" if backend == "local" else backend


def login_key(login: dict) -> str:
    """``login-`` and 32 hex characters: a digest of the store, the site (origin) and the login id."""
    parts = [_KEY_SALT, store_of(login) or "", str(login.get("origin") or "").strip().lower(),
             str(login.get("identifier") or "").strip()]
    return KEY_PREFIX + hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:32]


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_entry(login: dict) -> dict:
    """A login's entry with no places written (``allow`` null: the setting ``login_scope_default`` decides)."""
    return {"site": str(login.get("origin") or "").lower() or None, "store": store_of(login),
            "identifier_masked": mask_identifier(login.get("identifier")), "allow": None,
            "approval_required": False, "updated_at": _now()}


# -- the file ---------------------------------------------------------------------------------------------------------
def path(hermes_root: str, profile: str) -> Path:
    return resolve_profile_home(profile, hermes_root) / "secure-input" / FILE_NAME


def _check_place(place: Any) -> None:
    if not isinstance(place, dict):
        raise ScopeFileError("place")
    if place.get("type") == "user":
        if not all(isinstance(place.get(k), str) and place.get(k) for k in ("platform", "user_id")):
            raise ScopeFileError("user")
    elif place.get("type") == "cron":
        name, job_id = place.get("name"), place.get("id")
        if not any(isinstance(v, str) and v for v in (name, job_id)):
            raise ScopeFileError("cron")
        if any(v is not None and not isinstance(v, str) for v in (name, job_id)):
            raise ScopeFileError("cron")
    else:
        raise ScopeFileError("type")


def _check(data: Any) -> dict:
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("logins"), dict):
        raise ScopeFileError("shape")
    for key, entry in data["logins"].items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            raise ScopeFileError("entry")
        allow = entry.get("allow")
        if allow is not None:
            if not isinstance(allow, list):
                raise ScopeFileError("allow")
            for place in allow:
                _check_place(place)
        if not isinstance(entry.get("approval_required", False), bool):
            raise ScopeFileError("approval_required")
    return data


def load(hermes_root: str, profile: str) -> dict:
    """The profile's scope file; ``{"version": 1, "logins": {}}`` when there is none. Raises :class:`ScopeFileError`
    when it cannot be read or has another shape."""
    try:
        file = path(hermes_root, profile)
    except Exception as exc:  # health: allow BLE001 - a profile that does not resolve is a config error
        raise ScopeFileError("profile") from exc
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": VERSION, "logins": {}}
    except OSError as exc:
        raise ScopeFileError("read") from exc
    try:
        return _check(json.loads(text))
    except ValueError as exc:
        raise ScopeFileError("json") from exc


def save(hermes_root: str, profile: str, data: dict) -> None:
    """Write the whole file: a temp file in the same folder (0600), then a rename."""
    _check(data)
    file = path(hermes_root, profile)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(file.parent, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".login-scopes.", suffix=".tmp", dir=str(file.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, file)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# -- the decision -----------------------------------------------------------------------------------------------------
def default_mode(value: Any) -> str:
    """``login_scope_default``: ``open`` (default) or ``closed``; any other value is ``closed`` (logged by name)."""
    if value is None:
        return "open"
    if value in MODES:
        return value
    log.warning("browser-credentials: setting %s is not open or closed; treated as closed", SETTING_DEFAULT)
    return "closed"


def _place_matches(place: dict, requester: dict) -> bool:
    cron = requester.get("cron") if isinstance(requester.get("cron"), dict) else None
    if cron is not None:
        if place.get("type") != "cron":
            return False
        if place.get("id"):
            return place["id"] == cron.get("id")
        return bool(place.get("name")) and place["name"] == cron.get("name")
    if place.get("type") != "user":
        return False
    user_id = str(requester.get("user_id") or "")
    return bool(user_id) and place.get("user_id") == user_id and place.get("platform") == requester.get("platform")


def decide(entry: Optional[dict], requester: dict, *, profile: str, default: str) -> Optional[str]:
    """``None`` when ``requester`` may use the login whose entry this is, else ``"scope"``. ``profile``: the profile
    the login belongs to; ``default``: :func:`default_mode` of the setting."""
    requester = requester if isinstance(requester, dict) else {}
    if requester.get("profile") != profile:
        return "scope"
    allow = (entry or {}).get("allow")
    if allow is None:
        return None if default == "open" else "scope"
    return None if any(_place_matches(p, requester) for p in allow) else "scope"


def vault_profile(svc: Any) -> str:
    """The profile whose Hermes vault the tools see: the one whose home is this process' Hermes home. Falls back to
    the session's profile when the home is not under the root (a test harness, an older core)."""
    try:
        from hermes_constants import get_hermes_home
        home = Path(get_hermes_home()).resolve()
        root = Path(svc.hermes_root()).resolve()
        if home == root:
            return "default"
        if home.parent == root / "profiles":
            return home.name
    except Exception:  # health: allow BLE001 - outside a Hermes install
        pass
    return str(svc.session_profile())


class Gate:
    """The check every saved login passes before a value is released (``browser_credentials_login``,
    ``browser_credentials_enter_code`` with a handle, Hermes' own fill when it is not blocked). Reads the scope file and
    the settings on every call, so a change applies to the next call."""

    def __init__(self, svc: Any):
        self.svc = svc

    def _state(self) -> tuple:
        """``(profile, logins, default mode)``; raises :class:`ScopeFileError`."""
        profile = vault_profile(self.svc)
        data = load(self.svc.hermes_root(), profile)
        return profile, data["logins"], default_mode(self.svc.setting(SETTING_DEFAULT, None))

    def store_refusal(self, login: dict) -> Optional[str]:
        """The setting ``enabled_stores`` before the places (docs/protocol.md 11.14): ``config_error`` when it is
        wrong, ``store_disabled`` when the login's store is not in it, ``None`` when unset or allowed."""
        from . import store_policy
        policy_of = getattr(self.svc, "policy", None)
        policy = policy_of() if callable(policy_of) else store_policy.read_policy(None)
        if policy.state == "error":
            return "config_error"
        if policy.state == "unset":
            return None
        store = store_of(login)
        return None if store is not None and store_policy.allows(policy, store) else "store_disabled"

    def usable(self, logins: list, requester: dict) -> tuple:
        """``(the logins requester may use, None)``, or ``([], refusal)`` when it may use none of them. Logins in a
        store the profile does not use are dropped first (``store_disabled`` when none is left)."""
        refusals = [self.store_refusal(i) for i in logins]
        if "config_error" in refusals:
            return [], "config_error"
        logins = [i for i, r in zip(logins, refusals) if r is None]
        if not logins:
            return [], "store_disabled"
        try:
            profile, entries, mode = self._state()
        except ScopeFileError as exc:
            log.warning("browser-credentials: the login scope file cannot be read (%s); refused", exc)
            return [], "config_error"
        kept = [i for i in logins
                if decide(entries.get(login_key(i)), requester, profile=profile, default=mode) is None]
        return (kept, None) if kept else ([], "scope")

    def authorize(self, login: dict, requester: dict) -> Optional[str]:
        """``None`` allows; ``scope``, ``config_error``, ``approval_denied`` or ``approval_timeout`` refuses. A login
        marked "approval needed" asks a person after the place check and before any value; one answer covers this
        one call. A scheduled job written in the login's places passes without asking. The store check
        (:meth:`store_refusal`) comes first and may also refuse ``store_disabled``."""
        stopped = self.store_refusal(login)
        if stopped is not None:
            return stopped
        try:
            profile, entries, mode = self._state()
        except ScopeFileError as exc:
            log.warning("browser-credentials: the login scope file cannot be read (%s); refused", exc)
            return "config_error"
        entry = entries.get(login_key(login))
        refusal = decide(entry, requester, profile=profile, default=mode)
        if refusal is not None or not (entry or {}).get("approval_required"):
            return refusal
        if requester.get("cron"):
            listed = any(_place_matches(p, requester) for p in (entry.get("allow") or []))
            return None if listed else "approval_denied"  # a scheduled run has nobody to ask
        return self._ask(login, requester)

    def _ask(self, login: dict, requester: dict) -> Optional[str]:
        owners, ok = parse_owners(self.svc.setting(SETTING_OWNERS, None))
        if not ok:
            log.warning("browser-credentials: setting %s is not a list of platform:user_id; nobody can approve",
                        SETTING_OWNERS)
            return "approval_denied"
        if owners is not None and f"{requester.get('platform')}:{requester.get('user_id')}" not in owners:
            return "approval_denied"
        message = APPROVAL_MESSAGE.format(site=_code(_host(login.get("origin"))),
                                          login=_code(mask_identifier(login.get("identifier"))))
        approver = getattr(self.svc, "approver", None) or core_approve
        try:
            answer = approver(message, APPROVAL_DESCRIPTION, APPROVAL_TIMEOUT_S)
        except Exception as exc:  # health: allow BLE001 - a broken surface is no approval
            log.warning("browser-credentials: the approval could not be asked (%s)", type(exc).__name__)
            return "approval_denied"
        if answer == "accept":
            return None
        return "approval_timeout" if answer == "timeout" else "approval_denied"


# -- approval (criterion 4-3) -----------------------------------------------------------------------------------------
APPROVAL_TIMEOUT_S = 180
APPROVAL_MESSAGE = "저장된 로그인 사용 승인: {site} 아이디 {login}"
APPROVAL_DESCRIPTION = ("에이전트가 이 사이트에 저장된 로그인으로 로그인하려 합니다. 비밀번호와 일회용 코드는 대화에 들어가지 않습니다. "
                        "직접 시킨 로그인일 때만 승인하세요. 3분 안에 누르지 않으면 거절됩니다.")
_OWNER_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}:[^\s:]{1,128}$")


def parse_owners(value: Any) -> tuple:
    """``owners``: ``(None, True)`` when unset (anyone who can talk to the profile), ``([...], True)`` for a list
    of ``"<platform>:<user id>"``, ``(None, False)`` for anything else (nobody may approve or change)."""
    if value is None:
        return None, True
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and _OWNER_RE.fullmatch(v)
                                                           for v in value):
        return None, False
    return list(value), True


def _answer_word(value: Any) -> str:
    if value == "accept":
        return "accept"
    return "timeout" if value in ("cancel", "timeout") else "decline"


def wait_answer(ask: Callable[[], Any], timeout_s: float, *, clock: Callable[[], float] = time.monotonic,
                sleep: Optional[Callable[[float], None]] = None, withdraw: Callable[[], None] = lambda: None) -> str:
    """Run ``ask`` (a blocking approval prompt) on a thread that carries this context and wait at most
    ``timeout_s``: ``accept``, ``decline`` or ``timeout``. On the time limit ``withdraw`` takes the prompt back and a
    later answer is not used. ``sleep``: tests pass a fake clock's sleep (time then moves only through it)."""
    result: dict = {}
    done = threading.Event()
    context = contextvars.copy_context()

    def run() -> None:
        try:
            result["answer"] = ask()
        except Exception as exc:  # health: allow BLE001 - the kind of error only
            log.warning("browser-credentials: the approval prompt failed (%s)", type(exc).__name__)
            result["answer"] = "decline"
        finally:
            done.set()

    threading.Thread(target=lambda: context.run(run), name="browser-credentials-approval", daemon=True).start()
    deadline = clock() + timeout_s
    while not done.is_set():
        left = deadline - clock()
        if left <= 0:
            try:
                withdraw()
            except Exception as exc:  # health: allow BLE001
                log.warning("browser-credentials: the approval prompt could not be withdrawn (%s)", type(exc).__name__)
            return "timeout"
        if sleep is None:
            done.wait(left)
        elif not done.wait(0.005):
            sleep(min(1.0, left))
    return _answer_word(result.get("answer"))


def _withdraw_core(message: str) -> None:
    """Take back Hermes' pending approval with this text in the calling session (its own timeout is
    ``approvals.timeout``, which a plugin cannot set per call)."""
    from tools import approval as core
    from tools.approval_context import get_current_session_key
    session_key = get_current_session_key()
    for data in core.list_gateway_approvals(session_key):
        if data.get("command") == message and data.get("request_id"):
            core.withdraw_gateway_approval(session_key, data["request_id"], "browser-credentials: no answer in 3 minutes")


def core_approve(message: str, description: str, timeout_s: float) -> str:
    """Hermes' own approval surface (``tools.approval_prompt.request_elicitation_consent``): a button in a gateway
    conversation, the panel in the CLI, and ``decline`` where nobody can answer (a scheduled run, ``-q``)."""
    from tools.approval_prompt import request_elicitation_consent

    return wait_answer(lambda: request_elicitation_consent(message, description, timeout_seconds=int(timeout_s),
                                                           surface="browser-credentials-login",
                                                           title="저장된 로그인을 쓸까요?"),
                       timeout_s, withdraw=lambda: _withdraw_core(message))


def check_code(svc: Any, handle: str, *, task_id: Optional[str] = None) -> Optional[str]:
    """``browser_credentials_enter_code`` with a saved login's handle: ``None`` lets Hermes enter the code; else the tool's
    refusal (JSON) after one ``login_use`` line and the conversation's notice. A handle Hermes does not list is left
    to Hermes (it finds no login either)."""
    from . import usage
    item = usage.find_item(svc, handle, task_id)
    if item is None or item.get("kind", "login") != "login":
        return None
    requester = svc.requester("agent")
    refusal = Gate(svc).authorize(item, requester)
    if refusal is None:
        return None
    usage.record(svc, item=item, outcome="refused", via="enter_code_tool", requester=requester, reason=refusal)
    notify_refused(svc, {"outcome": "refused", "reason": refusal, "site": item.get("origin"),
                         "requester": requester})
    return json.dumps({"success": False, "error_type": "refused", "reason": refusal}, ensure_ascii=False)


BLOCK_DIRECT_FILL_MESSAGE = ("browser-credentials: this saved login may not be filled from here by browser_vault (where it "
                             "may be used, or it needs a person's approval). Use browser_credentials_login; do not retry "
                             "browser_vault fill.")


def _direct_place_refusal(gate: Gate, item: dict, requester: dict) -> Optional[str]:
    """The places and the approval mark for Hermes' own fill, which cannot ask a person."""
    try:
        profile, entries, mode = gate._state()
    except ScopeFileError:
        return "config_error"
    entry = entries.get(login_key(item))
    refusal = decide(entry, requester, profile=profile, default=mode)
    if refusal is None and (entry or {}).get("approval_required"):
        listed = requester.get("cron") and any(_place_matches(p, requester) for p in entry.get("allow") or [])
        refusal = None if listed else "approval_denied"
    return refusal


def check_direct_fill(svc: Any, args: dict, *, task_id: Optional[str] = None) -> Optional[dict]:
    """Hermes' own ``browser_vault fill`` when the fill block is off: a saved login used from a place it is not
    written for, or one that needs an approval (Hermes' fill cannot ask for it), is blocked with one ``login_use``
    line. Anything else (a card, an address, a handle Hermes does not list) is left to Hermes."""
    from . import usage
    item = usage.find_item(svc, args.get("handle"), task_id)
    if item is None or item.get("kind", "login") != "login":
        return None
    requester = svc.requester("agent")
    gate = Gate(svc)
    refusal = gate.store_refusal(item) or _direct_place_refusal(gate, item, requester)
    if refusal is None:
        return None
    usage.record_blocked(svc, args, task_id=task_id, reason=refusal, item=item)
    return {"action": "block", "message": BLOCK_DIRECT_FILL_MESSAGE}


NOTICE = {
    "scope": "{site} 저장된 로그인을 쓰려는 요청을 막았습니다. 이 대화는 이 로그인을 쓸 수 있는 곳이 아니어서 값을 풀지 않았습니다. "
             "쓸 수 있는 곳은 {prefix}browser-credentials scope 로 봅니다.",
    "config_error": "{site} 저장된 로그인을 쓰려는 요청을 막았습니다. 쓸 수 있는 곳을 적은 파일이나 설정 `enabled_stores`를 읽지 "
                    "못해(설정 오류) 값을 풀지 않았습니다.",
    "store_disabled": "{site} 저장된 로그인을 쓰려는 요청을 막았습니다. 그 로그인이 있는 저장 위치를 이 프로필이 쓰지 않아(설정 "
                      "`enabled_stores`) 값을 풀지 않았습니다.",
    "approval_denied": "{site} 저장된 로그인을 쓰려는 요청을 막았습니다. 승인을 받지 못해 값을 풀지 않았습니다.",
    "approval_timeout": "{site} 저장된 로그인을 쓰려는 요청을 막았습니다. 3분 안에 승인이 없어 값을 풀지 않았습니다.",
}


def _code(value: Any) -> str:
    inner = str(value if value is not None else "").replace("`", "")
    return f"`{inner}`" if inner else "``"


def _host(site: Any) -> str:
    from .usage import host_of
    return host_of(site) or "사이트 모름"


def notify_refused(svc: Any, rec: dict) -> None:
    """One line in the conversation bound to a refused call (criterion 4-2): the site only, never the login id.
    A scheduled job or a call with no conversation gets none (its line in the log is what remains). A failed post
    changes nothing."""
    try:
        if rec.get("outcome") != "refused" or rec.get("reason") not in NOTICE:
            return
        requester = rec.get("requester") if isinstance(rec.get("requester"), dict) else {}
        if requester.get("cron") or not requester.get("session_key"):
            return
        prefix = "!" if requester.get("platform") == "slack" else "/"
        text = "browser-credentials: " + NOTICE[rec["reason"]].format(site=_code(_host(rec.get("site"))), prefix=prefix)
        posted = svc.ctx.post_message(text)
        ok = posted.get("ok") if isinstance(posted, dict) else getattr(posted, "ok", True)
        if ok is False:
            log.warning("browser-credentials: the refusal notice could not be posted")
    except Exception as exc:  # health: allow BLE001 - the notice never changes the refusal
        log.warning("browser-credentials: the refusal notice could not be posted (%s)", type(exc).__name__)


# -- the commands (criteria 4-1, 4-4): /browser-credentials scope, /browser-credentials approval ------------------------------------
CHANGE_EVENT = "scope_change"
FILE_ERROR_TEXT = ("쓸 수 있는 곳을 적은 파일(secure-input/login-scopes.json)을 읽지 못했습니다(설정 오류). 파일은 그대로 두었고 "
                   "아무것도 바꾸지 않았습니다. 이 파일이 고쳐질 때까지 범위를 적은 로그인은 모두 거절됩니다.")
OWNERS_ERROR_TEXT = "설정 owners 가 \"<플랫폼>:<사용자 id>\" 목록이 아니어서(설정 오류) 아무도 바꿀 수 없습니다. 아무것도 바꾸지 않았습니다."
NOT_OWNER_TEXT = "이 명령으로 바꾸는 일은 설정 owners 에 적힌 사용자만 할 수 있습니다. 아무것도 바꾸지 않았습니다."
PLATFORM_KO = {"slack": "Slack", "discord": "Discord", "telegram": "Telegram"}
CHANGED_NOTHING = "아무것도 바꾸지 않았습니다."
REMOVED_NOTHING = "아무것도 지우지 않았습니다."


def owner_refusal(svc: Any, requester: dict, nothing: str = CHANGED_NOTHING) -> Optional[str]:
    """The setting ``owners`` before a command that changes or removes something (``scope`` and ``approval`` that
    change, ``logout``; docs/protocol.md 11.13 command table): ``None`` lets the requester go on, else the answer.
    ``nothing``: the answer's last sentence (what was left as it was)."""
    removes = nothing == REMOVED_NOTHING

    def worded(text: str) -> str:
        if not removes:
            return text
        return text.replace(CHANGED_NOTHING, nothing).replace("바꾸는 일", "지우는 일").replace("바꿀 수", "지울 수")

    owners, ok = parse_owners(svc.setting(SETTING_OWNERS, None))
    if not ok:
        return worded(OWNERS_ERROR_TEXT)
    if owners is not None and f"{requester.get('platform')}:{requester.get('user_id')}" not in owners:
        return worded(NOT_OWNER_TEXT)
    return None


def list_logins(svc: Any, task_id: Optional[str] = None) -> list:
    """The saved logins Hermes' ``browser_vault list`` shows (no values), in its order."""
    try:
        raw = svc.ctx.dispatch_tool("browser_vault", {"action": "list"}, task_id=task_id)
        items = (json.loads(raw) if isinstance(raw, str) else dict(raw)).get("items")
    except Exception as exc:  # health: allow BLE001
        log.warning("browser-credentials: browser_vault list not readable for the scope command (%s)", type(exc).__name__)
        return []
    return [dict(i) for i in items if isinstance(i, dict) and i.get("kind", "login") == "login"] \
        if isinstance(items, list) else []


def place_text(place: dict) -> str:
    if place.get("type") == "cron":
        return f"예약 작업 {_code(place.get('name') or place.get('id'))}"
    platform = str(place.get("platform") or "")
    return f"{PLATFORM_KO.get(platform, platform)} 사용자 {_code(place.get('user_id'))}"


def _login_text(login: dict) -> str:
    return f"{_code(_host(login.get('origin')))} 아이디 {_code(mask_identifier(login.get('identifier')))}"


def _places_text(entry: Optional[dict], mode: str) -> str:
    allow = (entry or {}).get("allow")
    if allow is None:
        return "쓸 수 있는 곳 없음(" + ("제한 없음" if mode == "open" else "막힘") + ")"
    if not allow:
        return "쓸 수 있는 곳 없음(막힘)"
    return "쓸 수 있는 곳 " + ", ".join(place_text(p) for p in allow)


def _me(requester: dict) -> Optional[dict]:
    user_id, platform = str(requester.get("user_id") or ""), str(requester.get("platform") or "")
    if not user_id or not platform:
        return None
    return {"type": "user", "platform": platform, "user_id": user_id}


def _look(login: dict) -> tuple:
    """What a log line and a list row can tell of a login without its handle: store, site, masked id."""
    return store_of(login), str(login.get("origin") or "").lower(), mask_identifier(login.get("identifier"))


def _line_is_of(line: dict, login: dict, look_alike: bool, handles: frozenset) -> bool:
    """A line belongs to ``login`` by its handle when that handle is a saved login now; a line with no handle, or the
    handle of a login since overwritten, only by store, site and masked id, and only when no other login looks the
    same (``look_alike`` false)."""
    from . import usage
    handle = line["detail"].get("handle")
    if handle and handle in handles:
        return handle == login.get("handle")
    store, site, masked = usage.login_key(line)
    return not look_alike and (store, str(site or "").lower(), masked) == _look(login)


def suggest(login: dict, requester: dict, uses: list, logins: Optional[list] = None) -> list:
    """4-1: the commanding user's conversation and every scheduled job the log saw really using this login (a refused
    attempt is no use: it would turn a tricked agent's try into a permission). ``logins``: all saved logins, to tell
    two logins whose masked ids look the same apart."""
    out: list = []
    me = _me(requester)
    if me:
        out.append(me)
    look_alike = sum(1 for i in logins or [] if _look(i) == _look(login)) > 1
    handles = frozenset(i.get("handle") for i in (logins or [login]) if i.get("handle"))
    for line in uses:
        if line["detail"].get("outcome") == "refused" or not _line_is_of(line, login, look_alike, handles):
            continue
        cron = (line.get("requester") or {}).get("cron") if isinstance(line.get("requester"), dict) else None
        if not isinstance(cron, dict) or not (cron.get("id") or cron.get("name")):
            continue
        place = {"type": "cron", **{k: str(cron[k]) for k in ("name", "id") if cron.get(k)}}
        if not any(p.get("type") == "cron" and (p.get("id") or p.get("name")) == (place.get("id") or place.get("name"))
                   for p in out):
            out.append(place)
    return out


def _write_change(svc: Any, profile: str, requester: dict, login: Optional[dict], detail: dict) -> None:
    from . import audit
    if login is not None:
        detail = {"identifier_masked": mask_identifier(login.get("identifier")), "store": store_of(login), **detail}
    try:
        ok = audit.write_unbound(svc.hermes_root(), profile, CHANGE_EVENT, request_id=None, requester=requester,
                                 purpose=None, kind="login", label=None,
                                 storage={"type": "vault", "origin": (login or {}).get("origin")}, detail=detail)
    except Exception as exc:  # health: allow BLE001
        log.warning("browser-credentials: the scope change line could not be written (%s)", type(exc).__name__)
        return
    if not ok:
        log.warning("browser-credentials: the scope change line could not be written")


def show_text(logins: list, entries: dict, mode: str, requester: dict, uses: list, *, profile: str,
              prefix: str) -> str:
    if not logins:
        return f"저장된 로그인이 없습니다(프로필 {profile}, Hermes가 보여 주는 로그인 0개)."
    lines = [f"저장된 로그인마다 쓸 수 있는 곳(프로필 {profile}, 로그인 {len(logins)}개)"]
    suggested = 0
    for login in logins:
        entry = entries.get(login_key(login))
        from .login_flow import site_matches
        same = [i for i in logins if site_matches(_host(login.get("origin")), i)]  # the numbers --login takes
        number = f" --login {same.index(login) + 1}" if len(same) > 1 and login in same else ""
        text = f"- {_code(_host(login.get('origin')))}{number} 아이디 {_code(mask_identifier(login.get('identifier')))}" \
               f": {_places_text(entry, mode)}"
        if (entry or {}).get("approval_required"):
            text += ", 승인 필요"
        if (entry or {}).get("allow") is None:
            places = suggest(login, requester, uses, logins)
            if places:
                suggested += 1
                text += ". 제안: " + ", ".join(place_text(p) for p in places)
        lines.append(text)
    if suggested:
        lines.append(f"제안 {suggested}개를 한 번에 확정하려면 {prefix}browser-credentials scope apply 를 칩니다. "
                     f"이미 쓸 수 있는 곳을 정한 로그인은 바뀌지 않습니다.")
    lines.append("쓸 수 있는 곳이 정해진 로그인은 그곳이 아닌 대화나 예약 작업에서 쓰면 값을 풀기 전에 거절됩니다.")
    return "\n".join(lines)


def _pick(logins: list, site: str, number: Optional[int]) -> tuple:
    """``(login, None)`` or ``(None, answer text)``."""
    from .login_flow import site_matches
    from .usage import host_of
    found = [i for i in logins if site_matches(site, i)]
    host = _code(host_of(site) or site)
    if not found:
        return None, f"{host}에 저장된 로그인이 없습니다. 아무것도 바꾸지 않았습니다."
    if number is not None:
        if number > len(found):
            return None, f"{host}에는 번호 {number}에 해당하는 로그인이 없습니다(1-{len(found)}). 아무것도 바꾸지 않았습니다."
        return found[number - 1], None
    if len(found) > 1:
        rows = "\n".join(f"{n}. {_code(mask_identifier(i.get('identifier')))}" for n, i in enumerate(found, start=1))
        return None, (f"{host}에 저장된 로그인이 {len(found)}개라 아무것도 바꾸지 않았습니다. "
                      f"--login <번호> 를 붙여 다시 칩니다.\n{rows}")
    return found[0], None


def command(svc: Any, cmd: Any, requester: dict, *, prefix: str = "!") -> str:
    """The answer of ``scope`` and ``approval`` (the handler's own text, no model)."""
    from . import usage
    profile = vault_profile(svc)
    try:
        data = load(svc.hermes_root(), profile)
    except ScopeFileError:
        return FILE_ERROR_TEXT
    mode = default_mode(svc.setting(SETTING_DEFAULT, None))
    logins = list_logins(svc)
    if cmd.action == "scope" and cmd.scope_op == "show":
        return show_text(logins, data["logins"], mode, requester, usage.read_uses(svc.hermes_root(), profile),
                         profile=profile, prefix=prefix)
    stopped = owner_refusal(svc, requester)
    if stopped is not None:
        return stopped
    if cmd.action == "scope" and cmd.scope_op == "apply":
        return _apply(svc, profile, data, logins, requester, usage.read_uses(svc.hermes_root(), profile))
    login, answer = _pick(logins, cmd.site, cmd.login_no)
    if login is None:
        return answer
    key = login_key(login)
    entry = dict(data["logins"].get(key) or new_entry(login))
    if cmd.action == "approval":
        if bool(entry.get("approval_required")) == cmd.approval:
            return f"{_login_text(login)}: 이미 승인 필요가 {'켜져' if cmd.approval else '꺼져'} 있습니다. 바꾸지 않았습니다."
        entry["approval_required"] = cmd.approval
        change, said = ("approval_on", "승인 필요를 켰습니다. 대화에서 쓰기 전에 승인 버튼이 뜹니다") if cmd.approval else \
            ("approval_off", "승인 필요를 껐습니다")
        place = None
    elif cmd.scope_op == "clear":
        if entry.get("allow") is None:
            return f"{_login_text(login)}: 이미 쓸 수 있는 곳이 정해지지 않았습니다. 바꾸지 않았습니다."
        entry["allow"], change, said, place = None, "clear", "쓸 수 있는 곳을 지웠습니다", None
    else:
        if cmd.place_type == "user":
            place = _me(requester) if cmd.place == "me" else {
                "type": "user", "platform": cmd.place.split(":", 1)[0], "user_id": cmd.place.split(":", 1)[1]}
            if place is None:
                return "me 는 사용자 id가 있는 대화에서만 쓸 수 있습니다. 플랫폼:사용자 id 로 적어 주세요. 아무것도 바꾸지 않았습니다."
        else:
            place = {"type": "cron", "name": cmd.place}
        allow = list(entry.get("allow") or [])
        same = [p for p in allow if p.get("type") == place["type"] and (
            (p.get("user_id"), p.get("platform")) == (place.get("user_id"), place.get("platform"))
            if place["type"] == "user" else cmd.place in (p.get("name"), p.get("id")))]
        if cmd.scope_op == "allow":
            if same:
                return f"{_login_text(login)}: 이미 {place_text(place)}에서 쓸 수 있습니다. 바꾸지 않았습니다."
            entry["allow"], change, said = allow + [place], f"allow_{cmd.place_type}", \
                f"쓸 수 있는 곳에 {place_text(place)}을(를) 더했습니다"
        else:
            if not same:
                return f"{_login_text(login)}: {place_text(place)}은(는) 쓸 수 있는 곳에 없습니다. 바꾸지 않았습니다."
            entry["allow"], change, said = [p for p in allow if p not in same], f"deny_{cmd.place_type}", \
                f"쓸 수 있는 곳에서 {place_text(place)}을(를) 뺐습니다"
    entry["updated_at"] = _now()
    data["logins"][key] = entry
    save(svc.hermes_root(), profile, data)
    _write_change(svc, profile, requester, login, {
        "change": change, "place": place, "allow": entry.get("allow"),
        "approval_required": bool(entry.get("approval_required"))})
    tail = _places_text(entry, mode) + (", 승인 필요" if entry.get("approval_required") else "")
    return f"{_login_text(login)}: {said}. 지금: {tail}."


def _apply(svc: Any, profile: str, data: dict, logins: list, requester: dict, uses: list) -> str:
    applied = []
    for login in logins:
        key = login_key(login)
        entry = dict(data["logins"].get(key) or new_entry(login))
        if entry.get("allow") is not None:
            continue
        places = suggest(login, requester, uses, logins)
        if not places:
            continue
        entry["allow"], entry["updated_at"] = places, _now()
        data["logins"][key] = entry
        applied.append((login, places))
    if not applied:
        return "확정할 제안이 없습니다. 아무것도 바꾸지 않았습니다."
    save(svc.hermes_root(), profile, data)
    _write_change(svc, profile, requester, None, {"change": "apply", "logins": [
        {"site": i.get("origin"), "identifier_masked": mask_identifier(i.get("identifier")), "store": store_of(i),
         "allow": places} for i, places in applied]})
    rows = "\n".join(f"- {_login_text(i)}: 쓸 수 있는 곳 " + ", ".join(place_text(p) for p in places)
                     for i, places in applied)
    return f"제안을 확정했습니다(로그인 {len(applied)}개).\n{rows}"


def on_saved(svc: Any, spec: Any, outcome: Any) -> None:
    """A login newly saved in Hermes' vault through the page: its first place is the user of the conversation that
    asked for it (when the request carries a user id). An overwrite, a login that already has an entry, another
    profile's vault (its login id cannot be looked up here) and a broken scope file are left alone. Never raises."""
    try:
        if getattr(spec, "kind", None) != "login" or getattr(outcome, "status", None) != "saved":
            return
        meta = outcome.meta if isinstance(outcome.meta, dict) else {}
        row = next((r for r in meta.get("stores") or [] if isinstance(r, dict) and r.get("store") == "hermes_vault"
                    and r.get("saved") is True), None)
        if row is None or row.get("replaced") is True:
            return
        profile = vault_profile(svc)
        if (meta.get("target_profile") or getattr(spec, "target_profile", None)) != profile:
            return
        requester = dict(getattr(spec, "requester", None) or {})
        me = _me(requester)
        if me is None:
            return
        from . import usage
        item = usage.find_item(svc, row.get("item_id") or (meta.get("storage") or {}).get("item_id"))
        if item is None:
            return
        data = load(svc.hermes_root(), profile)
        key = login_key(item)
        if key in data["logins"]:
            return
        data["logins"][key] = dict(new_entry(item), allow=[me])
        save(svc.hermes_root(), profile, data)
        _write_change(svc, profile, requester, item, {"change": "initial", "place": me, "allow": [me],
                                                      "approval_required": False})
    except Exception as exc:  # health: allow BLE001 - the save itself is done; this only adds its first place
        log.warning("browser-credentials: the new login's first place was not written (%s)", type(exc).__name__)


def annotate_inventory(svc: Any, result: dict) -> dict:
    """The command's list with ``usable`` on every login item (Hermes' vault and its login backends): where it may
    be used, "approval needed", or that no place is written. Matched by store, site and masked id (the list shows
    no handle). A broken scope file marks every login line so. Never raises."""
    from . import inventory
    from .usage import NOT_LOGIN_ROWS
    try:
        if not isinstance(result, dict) or result.get("success") is not True:
            return result
        mode = default_mode(svc.setting(SETTING_DEFAULT, None))
        try:
            entries = load(svc.hermes_root(), vault_profile(svc))["logins"]
            broken = False
        except ScopeFileError:
            entries, broken = {}, True
        by_row = {(e.get("store"), str(e.get("site") or "").lower(), e.get("identifier_masked")): e
                  for e in entries.values()}
        out = json.loads(json.dumps(result))
        seen: dict = {}
        for row in out.get("stores") or []:
            for item in row.get("items") or [] if row.get("store") not in NOT_LOGIN_ROWS else []:
                k = (row.get("store"), str(item.get("site") or "").lower(), item.get("identifier"))
                seen[k] = seen.get(k, 0) + 1
        prefix = "!" if (svc.requester("user").get("platform") == "slack") else "/"
        for row in out.get("stores") or []:
            if row.get("store") in NOT_LOGIN_ROWS:
                continue
            for item in row.get("items") or []:
                if broken:
                    item["usable"] = "쓸 수 있는 곳을 읽지 못함(설정 오류)"
                    continue
                key = (row.get("store"), str(item.get("site") or "").lower(), item.get("identifier"))
                if seen.get(key, 0) > 1:  # two logins look the same here: do not guess which entry is whose
                    item["usable"] = f"쓸 수 있는 곳은 {prefix}browser-credentials scope 로 봅니다(가린 아이디가 같은 로그인이 여럿)"
                    continue
                entry = by_row.get(key)
                item["usable"] = _places_text(entry, mode) + (", 승인 필요" if (entry or {}).get("approval_required")
                                                              else "")
        return inventory.public(out)
    except Exception as exc:  # health: allow BLE001 - the list still answers without the places
        log.warning("browser-credentials: the list could not show where logins may be used (%s)", type(exc).__name__)
        return result
