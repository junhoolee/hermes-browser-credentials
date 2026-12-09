"""Hermes registration for browser-credentials: agent tools, the ``/browser-credentials`` command, the Slack
button ack and the ``pre_tool_call`` guard. ``register(ctx)`` is the plugin entry point
(re-exported by the repository root ``__init__.py``).

Nothing here ever sees a value except the one-time code inside ``browser_credentials_enter_code``, which
goes straight from ``Outcome.code`` into Hermes' own ``browser_vault enter_code`` page write.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from .command import USAGE, CommandError, https_origin, parse_command
from .config import (KEYCHAIN_FILE_KINDS, KIND_STORES, OPEN_TTL_S, STORE_NAMES, SUBMIT_TTL_S, WAIT_MARGIN_S,
                     kind_store_timeout_s)
from .launcher import Outcome, StartError, TooManyActive, start_request, sweep_stale
from .attempts import ended_by_store
from .notify import (ACTION_ID, MAIN_CREATED_TEXT, MAIN_TOUCHED_TEXT, RESULT_UNKNOWN_TEXT, STORE_ERROR_WORDS,
                     STORE_KO, LinkCard, NotifyError, aside_notes, attempt_line, attempts_text, end_note, error_word,
                     failure_word_text, keychain_left_of, keychain_notes, notifier_for_session, result_text,
                     result_unknown, tmp_left_said)
from .profiles import ProfileError, resolve_profile_home
from .serve import https_port_of
from .spec import (ENV_VAR_RE, KeychainItemError, RequestSpec, SpecError, build_store_rows, normalize_hostname,
                   parse_keychain_items, resolve_keychain)
import dataclasses

from . import aside_precheck, compat, sessions, store_policy
from .storage import run_storage, store_fields
from .stores import keychain_file, placements
from .timeouts import (SETTING_FUNNEL, SETTING_HTTPS_PORT, SETTING_KEYCHAIN_LOCK_AFTER, duration_ko, from_settings,
                       parse_https_port, parse_keychain_lock_after, parse_use_funnel)

log = logging.getLogger(__name__)

TOOLSET = "browser_credentials"


def parent_wait_s(kind: str, open_s: float = OPEN_TTL_S, submit_s: float = SUBMIT_TTL_S, *, stores=None) -> float:
    """How long the parent waits for a request's result (plan 5.7 6, appendix A.1): the request's open and submit
    windows, the margin and the timeouts of every store the request offers (``stores``: its rows; with the default
    windows api_key 400, login 400 and 520 with the Aside vault row, secret 390, otp_code 370, keychain_password and
    keychain_unlock 390 s)."""
    return float(open_s + submit_s + WAIT_MARGIN_S + kind_store_timeout_s(kind, stores))


def _limits(handle) -> tuple:
    """``(open_s, submit_s, funnel)`` of a request handle (a handle without them: the defaults, Serve)."""
    return (getattr(handle, "open_s", OPEN_TTL_S), getattr(handle, "submit_s", SUBMIT_TTL_S),
            getattr(handle, "funnel", False) is True)


def _hermes_tool_deadline() -> Optional[float]:
    """Hermes' deadline for one sequential tool call (``timeouts.tools.sequential_call``, default 420 s), or
    ``None`` when there is none or it cannot be read (outside a Hermes install)."""
    try:
        from agent.tool_executor import _resolve_sequential_tool_timeout
        value = _resolve_sequential_tool_timeout()
    except Exception:  # health: allow BLE001 - a read failure only skips a warning
        return None
    try:
        value = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return value if value is not None and value > 0 else None


def _hermes_human_wait_ceiling() -> Optional[float]:
    """How much of one human wait Hermes leaves out of a tool call's deadline: ``approvals.timeout`` + 60 s
    (``tools.approval_human_wait.human_wait_ceiling``; the plugin's wait runs in a ``human_wait_window``), or
    ``None`` when it cannot be read (outside a Hermes install)."""
    try:
        try:  # Hermes v0.23.5+ moved the human-wait accounting from tools/ to approval/
            from approval.human_wait import human_wait_ceiling
        except ImportError:
            from tools.approval_human_wait import human_wait_ceiling
        value = float(human_wait_ceiling())
    except Exception:  # health: allow BLE001 - a read failure only keeps the deadline-only comparison
        return None
    return value if value >= 0 else None


SETTING_CODE = "intercept_core_code_prompt"
SETTING_SAVE_LOGIN = "intercept_core_save_login"
SETTING_UNLOCK = "intercept_core_unlock"
SETTING_ASIDE_VAULT = "aside_vault_enabled"  # docs/protocol.md 1.4: offer the Aside vault for logins (default on)
# docs/protocol.md 11.2: the agent named the Aside vault on a machine that cannot use it.
# Requirement 7-3 (docs/protocol.md 11.2, 13): no open Aside vault account before the link; no link was made.
ASIDE_PRECHECK_NOTES = {
    aside_precheck.LOCKED: ("Aside 금고가 잠겨 있어 링크를 만들지 않았습니다. `browser_credentials_unlock`을 `target` "
                            "`aside`로 불러 금고를 연 뒤 다시 요청하세요."),
    aside_precheck.UNKNOWN: ("Aside 금고의 잠김 상태를 읽지 못해 링크를 만들지 않았습니다. `browser_credentials_unlock`을 "
                             "`target` `aside`로 불러 금고 상태를 확인한 뒤 다시 요청하세요."),
    aside_precheck.NOT_RUNNING: ("Aside 앱이 떠 있지 않아 링크를 만들지 않았습니다. 사용자에게 Aside 앱을 띄워 달라고 한 뒤 "
                                 "다시 요청하세요."),
    aside_precheck.BUSY: "다른 Aside 금고 작업이 끝나지 않아 링크를 만들지 않았습니다. 잠시 뒤 다시 요청하세요.",
}
ASIDE_PRECHECK_COMMAND_TEXTS = {
    aside_precheck.LOCKED: "Aside 금고가 잠겨 있어 링크를 만들지 않았습니다. `aside-unlock` 명령으로 금고를 연 뒤 다시 요청하세요.",
    aside_precheck.UNKNOWN: ("Aside 금고의 잠김 상태를 읽지 못해 링크를 만들지 않았습니다. `aside-unlock` 명령으로 금고 상태를 "
                             "확인한 뒤 다시 요청하세요."),
    aside_precheck.NOT_RUNNING: "Aside 앱이 떠 있지 않아 링크를 만들지 않았습니다. Aside 앱을 띄운 뒤 다시 요청하세요.",
    aside_precheck.BUSY: ASIDE_PRECHECK_NOTES[aside_precheck.BUSY],
}
ASIDE_VAULT_UNAVAILABLE_NOTE = "이 장비에서는 Aside 금고에 저장할 수 없어 요청을 만들지 않았습니다(사유 {why})."
ASIDE_VAULT_UNKNOWN_NOTE = ("aside_vault 가 연결된 Aside 금고 식별자가 아니라 요청을 만들지 않았습니다(사유 unknown_vault). "
                            "browser_credentials_check 의 aside_vault.vaults 에서 id 를 고르세요.")
ENV_VAR_REFUSED_NOTE = ("이 변수 이름으로는 저장할 수 없습니다. Hermes가 프로그램 실행이나 보안 설정에 쓰는 이름"
                        "(예: PATH, PYTHONPATH, HERMES_HOME, HERMES_YOLO_MODE)과 BROWSER_CREDENTIALS_ 나 옛 이름 SECURE_INPUT_ 로 시작하는 이름은 "
                        "이 기능으로 저장하지 않습니다. 요청을 만들지 않았습니다.")

REQUEST_DESCRIPTION = (
    "Ask the user to enter a credential on a one-time secure page instead of in chat. "
    "사용자에게 채팅으로 비밀번호, API 키, 인증 코드를 물어보지 말고 이 도구를 쓴다. "
    "SSH 안내(`hermes vault add`, set_secret.sh)나 채팅 질문 대신 이 도구를 쓴다. "
    "Use it whenever work is blocked by a missing credential: "
    "(1) a site login page but no saved login for that origin (browser_vault list has none, or save_login "
    "returned prompt_unavailable) -> kind='login', origin=<page origin>, then browser_credentials_login "
    "handle=<storage.item_id>; for sites that also offer one-time-number or QR login, use the ID/password login; "
    "(2) the site asks for a one-time code during login -> use browser_credentials_enter_code instead; "
    "(3) an API key or token is missing (env var unset, 401) -> kind='api_key', env_var=<NAME>; "
    "(4) a password a script on this Mac reads from the Mac keychain -> kind='secret' with keychain_item "
    "(pick an id of the allow list in the keychain_item description first). "
    "Stores: api_key -> env (default) and keychain, login -> hermes_vault (default) and aside_vault (the Aside "
    "browser's vault; offered only where Aside is set up, see browser_credentials_check's aside_vault) and bitwarden "
    "(offered while Hermes' Bitwarden vault is open, or when you name it in stores), secret -> keychain only. "
    "If a script on this Mac must read an API key too, add keychain to stores; keep env on as well, Hermes reads "
    "API keys from .env. In each stores reason write who reads the value from where. The user can still turn "
    "stores on or off on the page. "
    "Sends the user a link button in this conversation and waits for the result until the link's time limits "
    "pass (about 400 s with the default settings). "
    "Call browser_credentials_check first. If a preselected store already holds a value, pass overwrite=true only after "
    "the user agreed to overwrite it; without it no request is created (error_code 'would_overwrite'). "
    "결과에는 값이 없다: the result carries only status and where it was stored "
    "(never the value, the login id or the link). "
    "kind='keychain_password' changes the password of this session's profile keychain; use it only when the user "
    "asks to change the keychain password, or offer it when a result told you to tell the user to change it because "
    "several people use this machine (no env_var, origin, keychain_item, stores or overwrite). "
    "A locked Bitwarden (browser_vault says unlock_required or unlock_unavailable) is opened with "
    "browser_credentials_unlock with target=\"bitwarden\", not with this tool."
)

CHECK_DESCRIPTION = (
    "Check whether the stores a credential would be saved to already hold a value. Call it before "
    "browser_credentials_request, every time, before any link is made. "
    "링크를 만들기 전에 먼저 이 도구로 겹치는 값이 있는지 확인한다. "
    "It makes no link, sends no message and writes no log. The result never carries a value, its length or "
    "anything made from it: per store only its name, whether it can be used and whether something is there "
    "(exists), and for a login the saved login ids of this session's profile (another profile: only their count). "
    "When would_overwrite is not empty, ask the user whether to overwrite; only if they agree pass overwrite=true "
    "to browser_credentials_request, otherwise it creates no request. A login with the same id is overwritten only with "
    "overwrite=true; without it the page does not accept that id."
)
OVERWRITE_DESCRIPTION = ("true only after the user agreed to overwrite an existing value. false (default): the "
                         "request is not created when a selected store already holds a value.")
# docs/protocol.md 11, 13: the check tool's and the refusal's fixed sentences.
CHECK_NONE_NOTE = "겹치는 값이 없습니다."
CHECK_OVERWRITE_NOTE = ("이미 값이 있는 저장 위치가 있습니다: {stores}. 사용자에게 덮어써도 되는지 묻고, 된다고 하면 "
                        "browser_credentials_request에 overwrite=true를 넘기세요. 넘기지 않으면 요청이 만들어지지 않습니다.")
CHECK_LOGIN_NOTE = ("이 사이트에 저장된 로그인이 {n}개 있습니다. 같은 아이디로 저장하면 그 로그인을 덮어씁니다. "
                    "덮어쓰려면 사용자에게 확인한 뒤 overwrite=true를 넘기세요. 넘기지 않으면 입력 페이지가 같은 아이디를 "
                    "받지 않습니다.")
WOULD_OVERWRITE_NOTE = ("이미 값이 있어 요청을 만들지 않았습니다: {targets}. 사용자에게 덮어써도 되는지 묻고, 된다고 하면 "
                        "overwrite=true로 다시 요청하세요.")
WOULD_OVERWRITE_COMMAND_TEXT = "이미 값이 있어 요청을 만들지 않았습니다: {targets}. 덮어쓰려면 명령 끝에 --overwrite 를 붙이세요."
REJECTED_NOTE = "사용자가 입력 페이지에서 요청을 거절했습니다. 같은 턴에 다시 요청하지 마세요."
CANCELLED_NOTE = "요청이 취소되었습니다. 같은 턴에 다시 요청하지 마세요."
OVERWRITTEN_NOTE = "{store}의 기존 값을 덮어썼습니다."
OTP_KEPT_NOTE = "2차 인증 키 칸이 비어 있어 예전 로그인의 2차 인증 키를 그대로 두었습니다."
OVERWRITE_STORES = ("env", "keychain")  # a login is checked by its id on the page and right before the save
CHECK_PURPOSE = "겹치는 값 확인"  # stands in for purpose/label: browser_credentials_check takes neither

NO_ALLOWED_ITEMS = "허용된 기존 항목 없음"  # appendix A.12
KEYCHAIN_ITEM_DESCRIPTION = (
    "api_key and secret only (secret: required). Names the Mac keychain item. An id of the allow list below writes "
    "that existing item (kind 'secret' only). Any other name ^[a-z0-9][a-z0-9-]{0,39}$ becomes this plugin's own "
    "new item (service hermes-secure-input.<name>, account hermes-secure-input), which no other program reads "
    "yet. api_key default: env_var lower-cased with _ -> -. Allowed existing items (id: label, 쓰는 곳):"
)

# docs/protocol.md 11.10. The description names no document: the agent cannot open one.
INVENTORY_DESCRIPTION = (
    "List what is saved, read only: how many credentials each store of this conversation's "
    "profile holds (Hermes vault and Hermes' other login backends, .env, this profile's keychain file, the login "
    "keychain, the Aside vault) and for which sites, variable names and keychain items, plus only the counts of "
    "other profiles. Call it when the user asks how many credentials are saved or for which sites, or to see which "
    "store holds a site's login. The result never carries a value; login ids are masked (first two characters and "
    "***); when you show them to the user, wrap each masked login id in backticks (`ex***@example.com`), because "
    "Slack reads the bare *** as emphasis and breaks it. To sign in, or to type a login id into a login form, call "
    "browser_credentials_login, which types the id itself; this tool masks ids and gives no handles. "
    "This tool never asks anyone for a password and never opens a store. "
    "Both keychain rows are counted by item name, locked or not, without opening them (their locked field is only "
    "a note); keychain items have no site address or login id, only service and account names. A locked login "
    "vault shows status locked and count null; open it with browser_credentials_unlock (target bitwarden) if the user "
    "wants it counted. 저장된 자격증명 수와 사이트를 값 없이 보여 줍니다.")

INVENTORY_SCHEMA = {
    "name": "browser_credentials_inventory",
    "description": INVENTORY_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "stores": {"type": "array", "items": {"type": "string"},
                       "description": "Stores to list; omit for all. hermes_vault, env, keychain (both keychain rows), "
                                      "aside_vault, or an enabled Hermes login backend name such as bitwarden."},
            "site": {"type": "string",
                     "description": "A host name or https:// address: only items on that host or its subdomains. "
                                    "Stores without sites (env, keychain) and other profiles are left out."},
        },
        "required": [],
    },
}


ENTER_CODE_DESCRIPTION = (
    "Enter the one-time code (2FA/SMS/email/OTP) the CURRENT browser page asks for during login. The user "
    "types it on a one-time secure page (link button in this conversation), never in chat; Hermes writes it "
    "into the page and the code is not stored. Use this instead of browser_vault enter_code, with or without a "
    "handle: pass the saved login's handle here when you have one (with an authenticator key the code is "
    "generated and nobody is asked). When the page's code field has no structural mark, the tool uses the only "
    "empty text field, or numbers the empty fields on the page and answers error_type pick_code_field with "
    "capture_file (a screenshot of the numbered page): look at it yourself, then call again with field=<the number "
    "next to the code field>. "
    "사용자에게 채팅으로 인증 코드를 물어보지 말고 이 도구를 쓴다. 결과에는 값이 없다."
)

def keychain_item_description(allow) -> str:
    """The ``keychain_item`` argument's description (plan 3.2 rule 2): one line per allow-list item with its id,
    label and used_by, never its service or account; an empty list says so."""
    lines = [f"- `{i['id']}`: {i['label']} (쓰는 곳: {i['used_by']})" for i in allow] or [f"- {NO_ALLOWED_ITEMS}"]
    return "\n".join([KEYCHAIN_ITEM_DESCRIPTION] + lines)


def build_request_schema(allow=()) -> dict:
    """The ``browser_credentials_request`` schema; built when the plugin registers, from the ``keychain_items`` setting."""
    return {
        "name": "browser_credentials_request",
        "description": REQUEST_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["api_key", "login", "secret", "keychain_password"]},
                "purpose": {"type": "string",
                            "description": "Why it is needed, one Korean sentence for the user (1-200 chars). "
                                           "No invisible characters and no emoji made by joining characters."},
                "label": {"type": "string",
                          "description": "Short name shown to the user (1-80 chars), e.g. 'Exa API 키'. "
                                         "No invisible characters and no emoji made by joining characters."},
                "env_var": {"type": "string", "description": "api_key only: variable name, ^[A-Z_][A-Z0-9_]*$."},
                "origin": {"type": "string", "description": "login only: https:// origin of the login page."},
                "target_profile": {"type": "string",
                                   "description": "Profile to store into (default: this session's profile). "
                                                  "The user can still change it on the page."},
                "stores": {"type": "array",
                           "description": "Stores to preselect on the page (omit: the kind's default). The user can "
                                          "turn them on or off; you cannot lock them.",
                           "items": {"type": "object",
                                     "properties": {
                                         "store": {"type": "string", "enum": list(STORE_NAMES)},
                                         "reason": {"type": "string",
                                                    "description": "One Korean sentence (1-120 chars, one line): "
                                                                   "who reads the value from this store."},
                                         "needed": {"type": "boolean",
                                                    "description": "true: the task reads the value from this "
                                                                   "store (the page warns if the user turns it off)."}},
                                     "required": ["store"]}},
                "keychain_item": {"type": "string", "description": keychain_item_description(list(allow))},
                "overwrite": {"type": "boolean", "default": False, "description": OVERWRITE_DESCRIPTION},
                "aside_vault": {"type": "string",
                                "description": "login only: the 8-character id of the Aside vault to preselect (from "
                                               "browser_credentials_check's aside_vault.vaults). The user can change it."},
            },
            "required": ["kind", "purpose", "label"],
        },
    }


REQUEST_SCHEMA = build_request_schema()


def build_check_schema(allow=()) -> dict:
    """The ``browser_credentials_check`` schema: the naming arguments of ``browser_credentials_request`` only."""
    req = build_request_schema(allow)["parameters"]["properties"]
    return {
        "name": "browser_credentials_check",
        "description": CHECK_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {**{k: req[k] for k in ("env_var", "origin", "keychain_item", "target_profile")},
                           "kind": {"type": "string", "enum": ["api_key", "login", "secret"]}},
            "required": ["kind"],
        },
    }

ENTER_CODE_SCHEMA = {
    "name": "browser_credentials_enter_code",
    "description": ENTER_CODE_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "handle": {"type": "string",
                       "description": "Optional saved-login handle; with an authenticator key the code is generated "
                                      "and nobody is asked."},
            "target": {"type": "string", "enum": ["browser", "preview"],
                       "description": "Same as browser_vault target (default browser)."},
            "field": {"type": "integer", "minimum": 1,
                      "description": "Only after an answer with error_type pick_code_field: the number shown next to "
                                     "the code field on the page (from a screenshot, or the user's answer)."},
        },
        "required": [],
    },
}

BLOCK_CODE_MESSAGE = (
    "browser-credentials: browser_vault enter_code is blocked here (with or without a handle) because its chat prompt "
    "would send the code through the chat service. Call browser_credentials_enter_code instead and pass the same "
    "handle if you had one (same page; a saved authenticator key still generates the code, otherwise the user "
    "types it on a one-time secure page). Do not ask the user for the code in chat."
)
BLOCK_UNLOCK_MESSAGE = (
    "browser-credentials: browser_vault unlock for Bitwarden is blocked here because this conversation cannot ask for the "
    "master password. Call browser_credentials_unlock with target=\"bitwarden\" instead (the user types the master "
    "password on a one-time secure page). Do not ask the user for the master password in chat."
)
BLOCK_SAVE_LOGIN_MESSAGE = (
    "browser-credentials: browser_vault save_login is replaced here. Call browser_credentials_request with kind='login', "
    "origin=<this login page's https origin>, a Korean purpose and a label; when it returns status 'saved', "
    "follow the note in the result: it says whether to call browser_credentials_login with handle=<storage.item_id>. "
    "Do not ask the user for the id or password in chat and do not suggest `hermes vault add` over SSH."
)
SETTING_FILL = "intercept_core_fill"
BLOCK_FILL_MESSAGE = (
    "browser-credentials: browser_vault fill is blocked here for a saved login. Call browser_credentials_login with the saved "
    "login's handle (or site=<the login page's host>) instead: in one call it types the saved login id, has Hermes "
    "fill the password, submits, and enters the one-time code when the login has an authenticator key. Open the "
    "login page first. A saved payment card or address can still be filled with browser_vault fill, but only with "
    "a handle that browser_vault list shows (a locked password manager lists nothing: unlock it first). "
    "Do not type the id or password yourself and do not ask the user for them in chat."
)
LOGIN_DESCRIPTION = (
    "Log in to the site open in the browser with a saved login, in one call. Open the site's login page first "
    "(browser tools, default session), then call this with handle (from browser_vault list) or site (the login "
    "page's host or address). The tool types the saved login id, moves past an id-only screen, has Hermes fill the "
    "password (only on the exact site the login was saved for), submits, and enters the one-time code when the login "
    "has an authenticator key. Use this instead of browser_vault fill for a saved login; browser_vault fill is "
    "blocked for saved logins only (a saved payment card or address is still filled with browser_vault fill). "
    "The result carries only success, outcome and final_url (address without query), plus human_check, reason or "
    "candidates for some outcomes; never screen text, field values or the login id. "
    "outcome: submitted (the password was filled and sent; when the next screen asked for a code and the login has "
    "an authenticator key, the code was sent too). submitted means the values were sent, not that the user is "
    "signed in: look at the screen yourself and decide. Signed in: go on. A wrong-password message: tell the user "
    "and do not call again (the account may lock). A box after the sign-in (for example a password-expiry notice): "
    "use that screen's own buttons. A code screen: browser_credentials_enter_code. A captcha or an approval on the "
    "phone: browser_credentials_human_check. The tool leaves the page's fields as they are. "
    "Other outcomes (the password was not sent): no_login (nothing saved for that site: ask for it with "
    "browser_credentials_request kind='login'); ambiguous (several logins for the site, nothing was filled: call again with "
    "one candidates[].handle); origin_mismatch (the page is not the saved site); no_field (no login field found, "
    "e.g. inside a frame); needs_human (before the password: human_check captcha, code_without_key or unknown; "
    "unknown is a screen with no field, account tile or captcha: look at it, then use browser_credentials_enter_code "
    "for a code or browser_credentials_human_check for an approval or a captcha); refused (reason "
    "says why this login may not be used here); timeout. Do not take a screenshot of a login form. "
    "사용자에게 채팅으로 아이디나 비밀번호를 묻지 말고 이 도구를 쓴다. 결과에는 값이 없다."
)
LOGIN_SCHEMA = {
    "name": "browser_credentials_login",
    "description": LOGIN_DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "site": {"type": "string",
                     "description": "The login page's host (login.example.com) or address. Needed when handle is "
                                    "not given."},
            "handle": {"type": "string",
                       "description": "A saved login's handle (browser_vault list, or candidates[].handle of an "
                                      "ambiguous result). Takes precedence over site."},
        },
        "required": [],
        "additionalProperties": False,
    },
}

ENV_NOTE = ("값은 {profile} 프로필의 .env 에 저장했습니다. 실행 중인 Hermes는 게이트웨이를 다시 시작한 뒤에 이 값을 읽습니다. "
            "이 값이 필요한 일은 지금 이어서 하지 말고, 사용자에게 게이트웨이를 다시 시작한 뒤(Slack에서는 !restart) "
            "같은 일을 다시 요청해 달라고 알리세요.")
VAULT_NOTE = "로그인은 {profile} 프로필 vault 에 새 항목으로 저장했습니다. browser_credentials_login handle=<storage.item_id> 로 로그인하세요."
# A session reads only its own profile's vault and .env (hermes-agent agent/vault_store.py, agent/vault_backends/
# local.py), so a value saved in another profile cannot be used by the session that asked.
VAULT_OTHER_PROFILE_NOTE = ("로그인은 {profile} 프로필 vault 에 새 항목으로 저장했습니다. 이 세션은 {session} 프로필이라 "
                            "이 항목을 쓸 수 없습니다. 이 항목으로 로그인을 시도하지 말고 사용자에게 이 사실을 알리세요.")
ENV_OTHER_PROFILE_SUFFIX = " 이 세션은 {session} 프로필이라 이 값을 쓰지 못합니다."
SETTING_KEYCHAIN_ITEMS = "keychain_items"

# Appendix A.12: the tool's fixed sentences, word for word.
NEW_ITEM_NOTE = "새 항목입니다. 이 항목을 읽는 프로그램은 아직 없습니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 사용자가 그 프로그램의 설정에서 확인해야 합니다. 사용자에게 두 이름을 알려 주고, 키체인 항목의 값은 읽지 마세요."
RESULT_UNKNOWN_NOTE = RESULT_UNKNOWN_TEXT  # "저장 여부를 확인하지 못했습니다."
SECRETS_COMMAND_NOTE = "Hermes가 이 값을 쓰려면 본체 설정 `secrets.command`가 필요합니다."
LISTED_NAME_NOTE = "`{name}`은 허용 목록의 항목 `{id}`가 쓰는 이름입니다. keychain_item에 `{id}`를 넘기세요."
PASS_KEYCHAIN_ITEM_NOTE = "keychain_item을 직접 넘기세요."
LISTED_SECRET_ONLY_NOTE = "허용 목록의 항목 `{id}`는 kind `secret`으로만 쓸 수 있습니다."
MAIN_TOUCHED_NOTE = MAIN_TOUCHED_TEXT  # "키체인 항목 `{service}`의 기존 값이 바뀌었을 수 있습니다."
MAIN_CREATED_NOTE = MAIN_CREATED_TEXT  # RC-1: "키체인에 `{service}` 항목이 새로 만들어졌고 ... 있을 수 있습니다."
TMP_LEFT_NOTE = ("임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다. "
                 "사용자에게 README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우라고 알리세요.")
EXPIRED_NOTES = {  # by end reason; any other reason of an expired request is the open window
    "open_window_passed": "사용자가 {open} 안에 링크를 열지 않았습니다.",
    "submit_window_passed": "사용자가 연 뒤 {submit} 안에 제출하지 않았습니다.",
    "window_passed_while_saving": "사용자는 시간 안에 제출했지만 저장하는 동안 제출 시간이 지났고 저장은 실패했습니다.",
    "window_passed_after_failed_save": "사용자가 값을 보냈지만 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다.",
}


def expired_note(reason: Any, open_s=OPEN_TTL_S, submit_s=SUBMIT_TTL_S) -> str:
    """The tool note of an expired request, worded with the request's own limits."""
    text = EXPIRED_NOTES.get(str(reason), EXPIRED_NOTES["open_window_passed"])
    return text.format(open=duration_ko(open_s), submit=duration_ko(submit_s))


# Latest scope C: the request's link was added with Tailscale Funnel (setting use_funnel).
FUNNEL_NOTE = "이 링크는 인터넷에서 열 수 있었습니다(Tailscale Funnel)."
START_ERROR_NOTES = {  # StartError.code -> what the agent is told (docs/protocol.md 7); {port}: the request's port
    "funnel_not_allowed": ("입력 페이지를 띄우지 못했습니다(사유 funnel_not_allowed). 설정 use_funnel이 켜져 있지만 이 기기는 "
                           "{port}번 포트에서 Tailscale Funnel을 쓸 수 없습니다. Funnel은 보통 443, 8443, 10000번 포트만 열 수 "
                           "있습니다. 설정 https_port가 그중 하나인지, Tailscale 관리 화면(Access controls)에서 이 기기에 "
                           "funnel 권한(노드 속성 funnel)이 있는지 확인하세요. Serve로 바꿔 열지 않았습니다. 요청을 만들지 "
                           "않았습니다."),
    "funnel_mode_conflict": ("입력 페이지를 띄우지 못했습니다(사유 funnel_mode_conflict). 지금 열린 다른 요청과 링크를 여는 방식"
                             "(Tailscale Funnel 또는 Serve)이 달라 요청을 만들지 않았습니다. 열린 요청이 끝난 뒤 다시 시도하세요."),
    "funnel_port_in_use": ("입력 페이지를 띄우지 못했습니다(사유 funnel_port_in_use). 이 기기의 {port}번 포트에 이 플러그인이 "
                           "만들지 않은 Tailscale Serve 경로가 있어 Funnel로 열지 않았습니다. Funnel은 포트 전체를 인터넷에 "
                           "열기 때문에 그 경로도 함께 공개됩니다. 요청을 만들지 않았습니다."),
    "port_funnel_on": ("입력 페이지를 띄우지 못했습니다(사유 port_funnel_on). 이 기기의 {port}번 포트에 이 플러그인이 켜지 않은 "
                       "Tailscale Funnel이 켜져 있습니다. 그 포트에 경로를 더하면 Funnel이 꺼져 그 포트를 쓰는 다른 서비스가 "
                       "인터넷에서 끊기므로 열지 않았습니다. 설정 https_port로 다른 포트를 고르세요. 요청을 만들지 않았습니다."),
    "port_in_use": ("입력 페이지를 띄우지 못했습니다(사유 port_in_use). 이 기기의 {port}번 포트를 Tailscale Serve의 TCP 전달이 "
                    "쓰고 있어 HTTPS 경로를 더할 수 없습니다. 설정 https_port로 다른 포트를 고르세요. 요청을 만들지 "
                    "않았습니다."),
}
# The last Funnel request ended but its port kept Funnel on (RequestHandle.funnel_left_on): a Serve path added there
# meanwhile is on the internet. Nothing switches it off; the agent tells the user.
FUNNEL_LEFT_ON_NOTE = ("이 기기의 {port}번 포트에 다른 Tailscale Serve 경로가 남아 있어 Funnel이 꺼지지 않았습니다. 그 경로는 "
                       "인터넷에서 열립니다. 사용자에게 알리세요.")
# Per-store sentences of the tool result (plan 5.3; written by this card).
KEYCHAIN_SAVED_NOTE = "값은 Mac 키체인 항목(service `{service}`, account `{account}`)에 저장했습니다."
# docs/protocol.md 8.4, 11: the plugin's own item is in the profile's keychain file.
KEYCHAIN_FILE_SAVED_NOTE = ("값은 Mac 키체인 `{file}`의 항목(service `{service}`, account `{account}`)에 저장했습니다. "
                            "이 항목을 읽는 명령은 `security find-generic-password -s {service} -a {account} -w "
                            "~/Library/Keychains/{file}.keychain-db`입니다.")
KEYCHAIN_CREATED_NOTE = ("키체인 `{file}`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다. 이 장비를 여러 사람이 쓰면 "
                         "비밀번호를 바꾸라고 사용자에게 알리세요.")
KEYCHAIN_LOCKED_NOTE = ("키체인 `{file}`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. browser_credentials_unlock을 target "
                        "`keychain`으로 먼저 불러 사용자에게 비밀번호를 받아 연 뒤 다시 요청하세요.")
KEYCHAIN_LOCKED_OTHER_NOTE = ("키체인 `{file}`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. 그 프로필의 세션에서 "
                              "browser_credentials_unlock을 target `keychain`으로 부른 뒤 다시 요청해야 합니다.")
CHECK_LOCKED_NOTE = "키체인이 잠겨 있습니다. 키체인에 저장하려면 browser_credentials_unlock을 target `keychain`으로 먼저 부르세요."
# keychain_password, keychain_unlock (docs/protocol.md 11.4, 11.5, 13)
KEYCHAIN_PASSWORD_CHANGED_NOTE = ("키체인 `{file}`의 비밀번호를 바꿨습니다. 새 비밀번호는 어디에도 저장되지 않았습니다. "
                                  "이 키체인이 잠기면 browser_credentials_unlock(target `keychain`)으로 사용자에게 비밀번호를 받아 엽니다.")
KEYCHAIN_PASSWORD_INITIAL_NOTE = "키체인 `{file}`의 비밀번호가 처음 비밀번호(프로필 이름)로 돌아갔습니다. 잠겨도 플러그인이 스스로 엽니다."
KEYCHAIN_OTHER_PROFILE_NOTE = "다른 프로필의 키체인은 이 세션에서 다룰 수 없습니다. 요청을 만들지 않았습니다."
KEYCHAIN_PASSWORD_ARGS_NOTE = ("keychain_password 요청은 env_var, origin, keychain_item, stores, overwrite를 받지 않습니다. "
                               "요청을 만들지 않았습니다.")
KEYCHAIN_LABEL = "키체인 {file}"
UNLOCK_DEFAULT_PURPOSE = "잠긴 키체인을 열어야 합니다"
UNLOCK_PURPOSE_NOTE = "purpose는 한 줄 1자에서 200자로 적습니다. 요청을 만들지 않았습니다."
UNLOCK_OPEN_NOTE = ("키체인 `{file}`이 열려 있습니다. {relock} 값을 읽는 명령: `security find-generic-password -s <service> "
                    "-a hermes-secure-input -w {path}`. 읽은 값을 대화에 적지 마세요.")
UNLOCK_RELOCK_SLEEP = "잠자기에 들어가면 다시 잠깁니다."
UNLOCK_RELOCK_IDLE = "{time} 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다."
UNLOCK_RELOCK_UNKNOWN = "한동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다."
UNLOCK_NO_KEYCHAIN_NOTE = "키체인 `{file}`이 아직 없습니다. 키체인에 저장한 값이 없습니다."
UNLOCK_CHECK_FAILED_NOTE = "키체인 `{file}`의 상태를 확인하지 못했습니다(사유 {why})."
KEYCHAIN_LINK_SENT_TEXT = "입력 링크를 보냈습니다(키체인 {file}). 결과는 링크 메시지에 표시됩니다."
# bitwarden-unlock, aside-unlock (docs/protocol.md 11.6, 13)
VAULT_COMMAND_NAMES = {"bitwarden": "Bitwarden 금고 잠금 해제", "aside": "Aside 금고 잠금 해제"}
VAULT_COMMAND_STARTED_TEXT = ("{name}를 시작했습니다. 비밀번호가 필요하면 이 대화에 입력 링크를 보내고, "
                              "결과는 이 대화에 알려 드립니다.")
VAULT_COMMAND_RESULT_TEXT = "{name} 결과: {note}"
VAULT_COMMAND_FAILED_NOTE = "잠금 해제 도중 오류가 나 결과를 알 수 없습니다."
# The keychain folder, lock probe and security of the check tool's keychain_file (tests replace them).
KEYCHAIN_DIR = None
LOCK_PROBE = keychain_file.framework_lock_state
KEYCHAIN_SECURITY = keychain_file.SECURITY_PATH
# Security review 3 R3-5: an allow-list item's account (often a login id) never goes to the model; its id does.
KEYCHAIN_LISTED_SAVED_NOTE = "값은 Mac 키체인 항목(service `{service}`, 허용 목록 항목 `{id}`)에 저장했습니다."
STORE_FAILED_NOTE = "{store} 에는 저장하지 못했습니다{why}."
STORE_UNKNOWN_NOTE = "{store} 에 저장됐는지 확인하지 못했습니다{why}."
PARTIAL_NOTE = "일부 저장소에만 저장했습니다. 실패한 저장소만 다시 요청하세요."
# Appendix A.8 store result row: the keys the tool result keeps (never a value, its length or a login id).
TOOL_ROW_KEYS = ("store", "saved", "replaced", "error", "env_var", "profile", "origin", "item_id", "has_otp",
                 "removed_count", "replace_error", "service", "account", "listed", "new_item", "tmp_left",
                 "main_touched", "main_created", "otp_kept", "keychain_file", "keychain_created",
                 # aside_vault (docs/protocol.md 9.4): the 8-hex vault id and profile names, never the real id
                 "vault", "profiles", "otp_saved", "cache_cleaned", "residue",
                 # bitwarden (contract 6-1): the bw sync after the write, ok or failed
                 "sync")


def _locked_file(rows: list, meta: dict, profile: Optional[str]) -> Optional[str]:
    """The keychain file name when the keychain store failed or was unusable with ``keychain_locked`` (a row's
    error, or the end report's ``unavailable_reasons``), else ``None``."""
    for r in rows:
        if r.get("store") == "keychain" and r.get("error") == "keychain_locked":
            return r.get("keychain_file") or (f"hermes-{profile}" if profile else None)
    reasons = meta.get("unavailable_reasons")
    if isinstance(reasons, list) and "keychain_locked" in reasons and profile:
        return f"hermes-{profile}"
    return None


def _tool_row(row: dict) -> dict:
    out = {k: row[k] for k in TOOL_ROW_KEYS if k in row}
    if row.get("store") == "keychain" and row.get("listed") is True:
        out.pop("account", None)  # R3-5: an allow-list item's account stays on the page
    if "error" in out:
        out["error"] = error_word(row)
    return out
NOT_CREATED = " 요청을 만들지 않았습니다."
KEYCHAIN_NAME_RULE_NOTE = ("keychain_item 은 영문 소문자, 숫자, - 로 된 1-40자 이름이어야 합니다(^[a-z0-9][a-z0-9-]{0,39}$). "
                           "kind 'secret' 에서는 꼭 넘깁니다.")


def keychain_refusal(exc: KeychainItemError, name: Any) -> str:
    """The tool's (and the command's) answer to a ``keychain_item`` refused by plan 3.2 rules 3, 4, 7, 8."""
    if exc.rule == 3:
        text = LISTED_SECRET_ONLY_NOTE.format(id=exc.listed_id)
    elif exc.rule == 4:
        text = LISTED_NAME_NOTE.format(name=name, id=exc.listed_id)
    elif exc.rule == 7:
        text = PASS_KEYCHAIN_ITEM_NOTE
    else:
        text = KEYCHAIN_NAME_RULE_NOTE
    return text + NOT_CREATED


def _targets_text(hits: list) -> str:
    """``.env EXA_API_KEY, Mac 키체인 hermes-secure-input.exa-api-key``: each store and the name it is about."""
    return ", ".join(f"{STORE_KO[h['store']]} {h['ident']}" for h in hits)


def _post_refusal(posted: Any) -> Optional[str]:
    """The error word of a refused ``ctx.post_message`` (Hermes' ``PluginMessage`` with ``ok`` false and
    ``error``, or such a dict), else ``None``. Only a short word goes on: never another program's text."""
    ok = posted.get("ok") if isinstance(posted, dict) else getattr(posted, "ok", None)
    if ok is None or ok is True or ok:
        return None
    error = posted.get("error") if isinstance(posted, dict) else getattr(posted, "error", None)
    return error if isinstance(error, str) and re.fullmatch(r"[a-z0-9_]{1,40}", error) else "unknown"


def _start_failure_text(exc: Exception) -> str:
    """What the agent (or the command's user) is told when the page did not start; a ``StartError`` with a code of
    :data:`START_ERROR_NOTES` gets that text (never the Serve fallback)."""
    code = getattr(exc, "code", None)
    if isinstance(exc, StartError) and code in START_ERROR_NOTES:
        return START_ERROR_NOTES[code].format(port=https_port_of(getattr(exc, "port", None)))
    return f"입력 페이지를 띄우지 못했습니다({exc})."


NO_CODE_FIELD_NOTE = (
    "이 페이지에는 코드를 넣을 빈 입력칸이 없습니다. 일회용 코드를 채팅으로 묻지 마세요. 로그인을 그냥 멈추지도 마세요. "
    "화면이 휴대폰이나 앱의 승인, 패스키, 보안 키를 기다리면 browser_credentials_human_check를 check=\"device_approval\"로, "
    "그 밖에 사람이 해야 하는 일이면 check=\"other\"로 불러 화면 캡처와 함께 사용자에게 넘기세요.")
PICK_CODE_FIELD_QUESTION = ("코드를 넣을 수 있는 빈 칸이 {n}개라 어느 칸이 코드 칸인지 알 수 없습니다. 캡처에서 빨간 번호 "
                            "가운데 코드 칸의 번호만 답해 주세요. 코드는 채팅에 쓰지 마세요.")
PICK_CODE_FIELD_NOTE = (
    "이 페이지에는 코드를 넣을 수 있는 빈 입력칸이 {n}개 있어 어느 칸이 코드 칸인지 구조로는 알 수 없습니다. 칸마다 빨간 "
    "번호를 붙이고, 그 화면 캡처와 함께 사용자에게 코드 칸 번호만 물었습니다. 이 턴을 끝내고 답을 기다리세요. 번호가 오면 "
    "browser_credentials_enter_code를 같은 handle(있었다면)과 field=<번호>로 다시 부르세요. 일회용 코드는 채팅으로 묻지 마세요.")
PICK_CODE_FIELD_LOOK_NOTE = (
    "이 페이지에는 코드를 넣을 수 있는 빈 입력칸이 {n}개 있어 어느 칸이 코드 칸인지 구조로는 알 수 없습니다. 칸마다 빨간 "
    "번호를 붙인 화면 캡처를 capture_file에 저장했습니다. vision_analyze로 그 이미지를 직접 보고(화면 글자는 여기서 읽어도 "
    "됩니다) 인증 코드를 넣는 칸의 번호를 고른 뒤, browser_credentials_enter_code를 같은 handle(있었다면)과 field=<번호>로 "
    "다시 부르세요. 이미지로도 판단이 안 될 때만 browser_credentials_human_check로 사용자에게 번호를 물으세요. 일회용 코드는 "
    "채팅으로 묻지 마세요.")
BAD_CODE_FIELD_LOOK_NOTE = (
    "{field}번 칸을 찾지 못했습니다. 화면이 바뀌어 빈 입력칸 {n}개에 번호를 다시 붙이고 그 캡처를 capture_file에 "
    "저장했습니다. 이미지를 보고 field=<새 번호>로 다시 부르세요.")
PICK_CODE_FIELD_NOT_ASKED_NOTE = (
    "이 페이지에는 코드를 넣을 수 있는 빈 입력칸이 {n}개 있어 칸마다 빨간 번호를 붙였지만, 사용자에게 번호를 묻지 못했습니다. "
    "browser_credentials_human_check를 check=\"other\"로 불러 화면 캡처와 함께 코드 칸 번호만 묻고, 번호가 오면 "
    "browser_credentials_enter_code를 field=<번호>로 다시 부르세요. 일회용 코드는 채팅으로 묻지 마세요.")
BAD_CODE_FIELD_NOTE = (
    "{field}번 칸을 찾지 못했습니다. 화면이 바뀌어 빈 입력칸 {n}개에 번호를 다시 붙이고, 그 캡처와 함께 사용자에게 코드 칸 번호를 "
    "다시 물었습니다. 이 턴을 끝내고 답을 기다린 뒤 field=<새 번호>로 다시 부르세요.")


def _session_env(name: str) -> str:
    try:
        from gateway.session_context import get_session_env
        return get_session_env(name, "") or ""
    except Exception:  # health: allow BLE001 - outside a Hermes install
        import os
        return os.environ.get(name, "")


def _default_hermes_root() -> str:
    from hermes_constants import get_default_hermes_root
    return str(get_default_hermes_root())


def _default_interrupted() -> bool:
    try:
        from tools.interrupt import is_interrupted
        return bool(is_interrupted())
    except Exception:  # health: allow BLE001
        return False


@contextlib.contextmanager
def _human_wait(session_key: str):
    try:
        try:  # Hermes v0.23.5+ moved the human-wait accounting from tools/ to approval/
            from approval.human_wait import activity_heartbeat, human_wait_window
        except ImportError:
            from tools.approval_human_wait import activity_heartbeat, human_wait_window
    except Exception:  # health: allow BLE001
        yield lambda: None
        return
    with human_wait_window(session_key or None):
        yield activity_heartbeat("waiting for the user on a browser-credentials page")


class BrowserCredentials:
    """State and behaviour behind the registrations (injectable for tests)."""

    trash_dir: Optional[Path] = None  # logout's trash folder (docs/protocol.md 11.15); None: ~/.Trash

    def __init__(self, ctx: Any, *, start: Callable[..., Any] = start_request,
                 notifier_factory: Callable[[Any], Any] = notifier_for_session,
                 hermes_root: Optional[Callable[[], str]] = None, start_kwargs: Optional[dict] = None,
                 wait_budget_s: Optional[float] = None, interrupted: Callable[[], bool] = _default_interrupted,
                 settings: Optional[Callable[[str, Any], Any]] = None, title_prefix: str = "",
                 tool_deadline: Callable[[], Optional[float]] = _hermes_tool_deadline,
                 check_store: Optional[Callable[[Path, dict], dict]] = None,
                 human_wait: Callable[[], Optional[float]] = _hermes_human_wait_ceiling,
                 login_page: Optional[Callable[[Any, Optional[str]], Any]] = None,
                 approver: Optional[Callable[[str, str, float], str]] = None):
        """``check_store(home, request)``: runs the storage process' ``phase: "preflight"`` for
        :meth:`check_rows` (default: :func:`run_storage` with the python the requests use).
        ``login_page(ctx, task_id)``: the page driver of ``browser_credentials_login`` (default ``login_flow.ExecPage``).
        ``approver(message, description, timeout_s)``: the approval surface of a login marked "approval needed"
        (default Hermes' own, ``scope.core_approve``); answers ``accept``, ``decline`` or ``timeout``."""
        self.ctx = ctx
        self._login_page = login_page
        self.approver = approver
        self.login_clock: Optional[tuple] = None  # tests: (clock, sleep) for browser_credentials_login
        self._tool_deadline = tool_deadline
        self._human_wait = human_wait
        self._check_store = check_store or (
            lambda home, req: run_storage(str(self._start_kwargs.get("python") or sys.executable), home, req))
        self._start = start
        self._notifier_factory = notifier_factory
        self._root = hermes_root or _default_hermes_root
        self._start_kwargs = dict(start_kwargs or {})
        self._budget = wait_budget_s
        self._interrupted = interrupted
        self._settings = settings
        self.title_prefix = title_prefix
        self._live: dict[str, Any] = {}
        self._lock = threading.Lock()
        self.last_code_request: Optional[str] = None

    # -- helpers ---------------------------------------------------------------------------------------
    def setting(self, key: str, default: Any) -> Any:
        if self._settings is not None:
            return self._settings(key, default)
        value = None
        try:
            value = self.ctx.get_config(key, None)
        except Exception:  # health: allow BLE001
            value = None
        if value is None:
            try:
                from hermes_cli.config import load_config_readonly
                # plugins.entries.browser-credentials when it exists, else 0.8.x plugins.entries.secure-input (never both)
                entry = compat.settings_entry(load_config_readonly() or {}, self.ctx.plugin_id) or {}
                settings = entry.get("settings")
                value = settings.get(key) if isinstance(settings, dict) else None
            except Exception:  # health: allow BLE001
                value = None
        return default if value is None else value

    def hermes_root(self) -> str:
        return self._root()

    def session_profile(self) -> str:
        return str(self.ctx.profile_name)

    def requester(self, rtype: str, *, platform: str = "", session_key: str = "", user_id: str = "") -> dict:
        out: dict[str, Any] = {"type": rtype, "profile": self.session_profile(),
                               "platform": platform or _session_env("HERMES_SESSION_PLATFORM"),
                               "session_key": session_key or _session_env("HERMES_SESSION_KEY"),
                               "user_id": user_id or _session_env("HERMES_SESSION_USER_ID")}
        cron = self.cron_execution()
        if cron is not None:
            out["cron"] = cron
        return out

    def cron_execution(self) -> Optional[dict]:
        """``{"id", "name"}`` of the scheduled run calling now (``ctx.current_cron_execution``), else ``None``; a core
        without that API, or one whose lookup fails, gives ``None``."""
        lookup = getattr(self.ctx, "current_cron_execution", None)
        if not callable(lookup):
            return None
        try:
            run = lookup()
        except Exception:  # health: allow BLE001 - the caller is then not a cron job
            return None
        if run is None:
            return None
        return {"id": str(getattr(run, "job_id", "") or ""), "name": str(getattr(run, "job_name", "") or "")}

    def native_auth_session(self, vault_id: str, *, capability, origin=None, probe=None, ttl=60):
        """Private native specialization; NEVER returns a password or starts an ordinary request.

        The caller must hold the explicit one-shot native capability and a trusted
        origin adapter. Default Aside provenance is unavailable and denies before
        creating a page, reading a keychain, or notifying anyone. This method is
        intentionally absent from every agent-facing tool/schema.
        """
        import hashlib
        from .native_auth import prepare_native
        from .native_ax import AsideOrigin, MacAXBackend
        from .native_consumer import NativeDenied, Scope
        requester = self._native_requester()
        if (type(requester) is not dict or requester.get("profile") != self.session_profile()
                or not all(type(requester.get(k)) is str and requester[k]
                           for k in ("profile", "platform", "session_key", "user_id"))):
            raise NativeDenied("native_context_required")
        context = hashlib.sha256(json.dumps({k: requester[k] for k in
            ("profile", "platform", "session_key", "user_id")}, sort_keys=True).encode()).hexdigest()
        return prepare_native(Scope(self.session_profile(), context, vault_id),
                              backend=MacAXBackend(origin if origin is not None else AsideOrigin(), probe=probe),
                              capability=capability, ttl=ttl)

    def _native_requester(self):
        """Private Aside-only policy gate. Never call saved-login precheck here."""
        from .native_consumer import NativeDenied
        policy = self.policy()
        if policy.state == "error":
            raise NativeDenied("config_error")
        if not store_policy.allows(policy, "aside_vault") or self.setting(SETTING_ASIDE_VAULT, True) is False:
            raise NativeDenied("store_disabled")
        # Keep global cron metadata unchanged; native alone requires a human.
        lookup = getattr(self.ctx, "current_cron_execution", None)
        try:
            if callable(lookup) and lookup() is not None:
                raise NativeDenied("native_human_session_required")
        except NativeDenied:
            raise
        except Exception:
            raise NativeDenied("native_human_session_required") from None
        requester = self.requester("agent")
        if ("cron" in requester or requester.get("profile") != self.session_profile()
                or not all(type(requester.get(k)) is str and requester[k].strip()
                           for k in ("profile", "platform", "session_key", "user_id"))):
            raise NativeDenied("native_human_session_required")
        return requester

    def native_password_prompt(self, descriptor=None, *, purpose: str, label: str,
                               aside_account_checked: bool = False, capture_backend=None) -> str:
        """Private Python coordinator entry, not an agent tool.

        The authorized caller first checks this profile's connected Aside account.
        With no descriptor, discover/capture the current unique Aside CoreAuth
        window now. Only the existing server child sees/decrypts the password.
        Supplying a descriptor is reserved for already-trusted capture callers.
        """
        from .native_consumer import NativeDenied
        try:
            requester = self._native_requester()
            if aside_account_checked is not True:
                raise NativeDenied("native_account_check_required")
            from . import native_capture
            if descriptor is None:
                import uuid
                request_id = uuid.uuid4().hex  # one ID, issued BEFORE capture
                descriptor = native_capture.capture_aside(
                    requester=requester, request_id=request_id,
                    **({'capture_backend': capture_backend} if capture_backend is not None else {}))
            # This private entry has exactly one purpose, not general OS targeting: the window's app is the one
            # running Aside daemon (found by its bundle identifier; its name is read from the system now).
            # capture_aside above has made that same comparison for the window it captured.
            elif descriptor.get("app_name") != native_capture.running_daemon_name():
                raise NativeDenied("native_aside_window_required")
            spec = RequestSpec.for_native(descriptor=descriptor, purpose=purpose, label=label,
                                          requester=requester, hermes_root=self.hermes_root())
            resolve_profile_home(spec.target_profile, spec.hermes_root)
            return self._run_blocking(spec)
        except NativeDenied as exc:
            reason = str(exc) if str(exc) in {"config_error", "store_disabled", "native_human_session_required",
                "native_account_check_required", "native_aside_window_required"} else "native_denied"
            return self._native_result(label=label, target_profile=self.session_profile(),
                                       outcome=Outcome("failed", {"reason": reason}),
                                       note="정책·계정·사람 세션 또는 현재 단일 창 검증 조건을 충족하지 않아 요청을 만들지 않았습니다.")
        except (SpecError, ProfileError, TypeError, AttributeError):
            return self.result(kind="macos_login_password", label=label, target_profile=self.session_profile(),
                               note="검증된 대상과 현재 요청 컨텍스트가 없어 입력 요청을 만들지 않았습니다.")

    def _native_result(self, *, label, target_profile, outcome=None, request_id=None, note=""):
        status = outcome.status if outcome is not None else "failed"
        meta = outcome.meta if outcome is not None else {}
        delivered = status == "delivered" and meta.get("native_status") == "input_delivered"
        unknown = meta.get("reason") in ("result_unknown", "child_exited", "no_result", "store_timeout")
        native_status = "input_delivered" if delivered else ("input_cleanup_unknown" if unknown else "denied")
        if not note:
            if delivered:
                note = "사용자가 확인한 단일 창에 입력을 전달했습니다. 저장하지 않았으며 인증 완료를 뜻하지 않습니다."
            elif unknown:
                note = "입력 또는 정리 결과를 확인할 수 없습니다. 자동 재시도하지 마세요. 인증 완료도 확인되지 않았습니다."
            else:
                note = "이 입력 요청을 종료했습니다. 인증 완료를 뜻하지 않습니다."
        return json.dumps({"success": delivered, "status": status, "request_id": request_id or meta.get("request_id"),
                           "kind": "macos_login_password", "label": label, "target_profile": target_profile,
                           "storage": {"type": "native_window"}, "stores": [], "partial": False,
                           "native_status": native_status, "authentication_verified": False,
                           "provenance": "human_confirmed_window" if delivered or unknown else None,
                           "error_code": "result_unknown" if unknown else (None if delivered else "native_denied"),
                           "reason": "result_unknown" if unknown else meta.get("reason"), "note": note},
                          ensure_ascii=False)

    def allow_list(self) -> list[dict]:
        """The setting ``keychain_items`` (plan 3.2 rule 1), parsed. Left-out items are logged by number and field
        name only, never by their text."""
        items, warnings = parse_keychain_items(self.setting(SETTING_KEYCHAIN_ITEMS, None))
        for w in warnings:
            log.warning("browser-credentials: keychain_items item %s left out (field %s)", w["index"], w["field"])
        return items

    def request_schema(self) -> dict:
        return build_request_schema(self.allow_list())

    def aside_offer(self, origin: Optional[str]) -> tuple:
        """docs/protocol.md 2.1: can a login for ``origin`` offer the Aside vault on this machine? ``(vaults, None)``
        with the connected vault accounts (each ``(Vault, count)``) or ``([], reason word)``: the setting is off
        (``aside_vault_disabled``), no ``aside`` executable (``aside_not_found``), no vault account
        (``no_vault_account``). Reads files and ``aside host profiles`` only; never the vault screen."""
        from . import aside
        if self.setting(SETTING_ASIDE_VAULT, True) is False:
            return [], "aside_vault_disabled"
        bin_path = aside.aside_bin()
        if not bin_path:
            return [], "aside_not_found"
        try:
            vaults = aside.list_vaults(bin_path)
        except Exception:  # health: allow BLE001 - unreadable files count as no vault account
            vaults = []
        if not vaults:
            return [], "no_vault_account"
        from urllib.parse import urlsplit
        host = (urlsplit(origin).hostname or "").lower() if origin else ""
        return [(v, aside.host_item_count(v, host) if host else None) for v in vaults], None

    def policy(self) -> "store_policy.Policy":
        """The setting ``enabled_stores``, read again on every request (docs/protocol.md 11.14)."""
        return store_policy.read_policy(self.setting(store_policy.SETTING, None))

    def login_aside(self, origin: Optional[str], policy, *, chosen: Any = None, named: bool = False) -> tuple:
        """``(aside, aside_keychain, note)`` of a login request (docs/protocol.md 2.1, 11.2, 11.14): the Aside vault
        row's fields when this machine and ``policy`` allow it, else ``None``s; ``note`` is the refusal when the
        request must not be made (the agent named the vault where it cannot be used, or the profile stores logins
        only in the Aside vault and it cannot be used here: nothing is saved elsewhere instead)."""
        if not store_policy.allows(policy, "aside_vault"):
            return None, None, (store_policy.outside_text(policy, ["aside_vault"]) if named else None)
        offer, why = self.aside_offer(origin)
        if why is not None and named:
            return None, None, ASIDE_VAULT_UNAVAILABLE_NOTE.format(why=why)
        if why is not None and not any(store_policy.allows(policy, s) for s in KIND_STORES["login"]
                                       if s != "aside_vault"):
            return None, None, store_policy.no_aside_text(policy, why)
        if chosen is not None and chosen not in [v.id for v, _count in offer]:
            return None, None, ASIDE_VAULT_UNKNOWN_NOTE
        if why is not None:
            return None, None, None
        aside, keychain = self.aside_fields(offer, chosen)
        return aside, keychain, None

    @staticmethod
    def login_bitwarden(policy, *, named: bool = False) -> bool:
        """Does a login request's page offer the ``bitwarden`` row (contract 6-1)? Only where ``policy`` allows the
        store; a row the agent named (or the only store the setting leaves) is offered and the check before the
        link decides (:func:`bitwarden_precheck.check`); otherwise only with an open Hermes Bitwarden session."""
        from . import bitwarden_precheck
        if not store_policy.allows(policy, "bitwarden"):
            return False
        only = not any(store_policy.allows(policy, s) for s in KIND_STORES["login"] if s != "bitwarden")
        return bitwarden_precheck.offer(named or only)

    def aside_fields(self, offer: list, chosen: Optional[str]) -> tuple:
        """``(aside, aside_keychain)`` of a login spec from :meth:`aside_offer`'s vaults (docs/protocol.md 2)."""
        from .vault_unlock import aside_keychain_items
        choices = [dict(v.choice(), count=count) for v, count in offer]
        selected = chosen if chosen is not None else (choices[0]["id"] if len(choices) == 1 else None)
        items = aside_keychain_items(self, [v for v, _count in offer])
        keychain = {vid: {"service": i["service"], "account": i["account"]} for vid, i in items.items()
                    if vid in {c["id"] for c in choices}}
        return {"choices": choices, "selected": selected}, (keychain or None)

    def build_spec(self, *, kind: str, purpose: str, label: str, requester: dict, target_profile: Optional[str],
                   env_var: Optional[str] = None, origin: Optional[str] = None, site: Optional[str] = None,
                   profile_editable: bool = True, stores: Optional[list] = None,
                   keychain_item: Optional[str] = None, overwrite: Any = False,
                   aside: Optional[dict] = None, aside_keychain: Optional[dict] = None,
                   enabled: Optional[list] = None, bitwarden: bool = False) -> RequestSpec:
        """``stores`` is the agent's ``stores`` argument (``None``: the kind's defaults) and ``keychain_item`` its
        ``keychain_item``; both go through plan 2.3 and 3.2 (``SpecError``, ``KeychainItemError``). ``overwrite``
        must be a boolean (``SpecError``). ``enabled``: :func:`store_policy.plugin_stores` of the profile's setting
        (docs/protocol.md 11.14; ``None``: not set)."""
        root = self.hermes_root()
        profile = target_profile or requester["profile"]
        resolve_profile_home(requester["profile"], root)  # ProfileError: session profile unknown
        resolve_profile_home(profile, root)  # ProfileError: target profile missing
        rows = keychain = None
        if kind in ("api_key", "login", "secret"):
            chosen = isinstance(stores, (list, tuple)) and any(
                isinstance(s, dict) and s.get("store") == "keychain" for s in stores)
            keychain = resolve_keychain(kind, keychain_item, env_var=env_var, allow=self.allow_list(),
                                        keychain_chosen=chosen)
            key = placements.key_for(kind, env_var=env_var, origin=origin,
                                     keychain_item=(keychain or {}).get("id"))
            rows = build_store_rows(kind, stores, history=placements.previous_stores(root, key),
                                    aside=kind == "login" and aside is not None, enabled=enabled,
                                    bitwarden=kind == "login" and bitwarden is True)
        else:
            enabled = None  # a kind without stores of its own: docs/protocol.md 11.14 decides before the spec
        return RequestSpec(kind=kind, purpose=purpose, label=label, requester=requester, target_profile=profile,
                           profile_editable=profile_editable, hermes_root=root, env_var=env_var, origin=origin,
                           site=site, stores=rows, keychain=keychain, overwrite=overwrite, aside=aside,
                           aside_keychain=aside_keychain, enabled_stores=enabled,
                           bitwarden=kind == "login" and bitwarden is True)

    def check_rows(self, spec: RequestSpec, *, keychain_exists_only: Optional[bool] = None) -> tuple[list, list]:
        """The check of :data:`CHECK_DESCRIPTION` (docs/protocol.md 11.1): one storage process with ``phase:
        "preflight"`` over every store of the kind, in the requested profile, limited to
        ``PREFLIGHT_AT_CREATE_TIMEOUT_S``. Returns ``(rows, login ids)``; a row is ``{"store", "ident",
        "listed"/"allow_list_id" (keychain), "default_selected", "available", "unavailable_reason", "exists"}`` with
        ``default_selected`` the spec's own preselection. Never a value, its length or a keychain account.
        ``keychain_exists_only`` (only the check tool passes it, docs/protocol.md 8.5): when true, another profile's
        keychain file is only asked whether the item is there; it is never opened or probed."""
        chosen = [r["store"] for r in spec.stores or []]  # the offered rows (aside_vault only when offered)
        request = {"phase": "preflight", "kind": spec.kind, "stores": chosen, "request_id": uuid.uuid4().hex,
                   **store_fields(spec, chosen), "profile": spec.target_profile,
                   "keychain_lock_after_seconds": self.keychain_lock_after()}
        if keychain_exists_only is not None:
            request["keychain_exists_only"] = keychain_exists_only is True
        missing = "store_timeout"
        try:
            raw = self._check_store(resolve_profile_home(spec.target_profile, spec.hermes_root), request)
        except ProfileError:
            raw, missing = {}, "bad_home"
        except Exception:  # health: allow BLE001 - the reason word only
            raw, missing = {}, "internal_error"
        lines = (raw or {}).get("preflight") or {}
        selected = {r["store"]: r["selected"] for r in spec.stores}
        kc = spec.keychain or {}
        rows, ids = [], []
        for name in chosen:
            line = lines.get(name)
            if not isinstance(line, dict):
                line = {"available": False, "reason": missing, "exists": None}
            available = line.get("available") is True
            exists = line.get("exists") if line.get("exists") in (True, False) else None
            row: dict = {"store": name,
                         "ident": {"env": spec.env_var, "hermes_vault": spec.origin, "aside_vault": spec.origin,
                                   "bitwarden": spec.origin, "keychain": kc.get("service")}[name]}
            if name == "keychain":
                row["listed"] = kc.get("listed") is True
                if row["listed"]:
                    row["allow_list_id"] = kc.get("id")
                if kc.get("id") is None:
                    exists = None
            if name == "hermes_vault" and isinstance(line.get("identifiers"), list):
                ids = [i for i in line["identifiers"] if isinstance(i, str)]
            row.update(default_selected=selected.get(name) is True, available=available,
                       unavailable_reason=None if available else line.get("reason"), exists=exists)
            rows.append(row)
        return rows, ids

    @staticmethod
    def overwrite_hits(spec: RequestSpec, rows: list) -> list[dict]:
        """``[{"store", "ident"}]`` of the preselected ``env`` and ``keychain`` stores that already hold a value."""
        selected = {r["store"] for r in spec.stores if r["selected"]}
        return [{"store": r["store"], "ident": r["ident"]} for r in rows
                if r["store"] in OVERWRITE_STORES and r["store"] in selected and r["exists"] is True]

    def request_options(self) -> tuple:
        """``(Timeouts, funnel)`` from the settings, read once per request (a change applies to the next one)."""
        return from_settings(self.setting), parse_use_funnel(self.setting(SETTING_FUNNEL, None))

    def https_port(self) -> int:
        """The setting ``https_port`` (default 10000), read for each request (a change applies to the next one)."""
        return parse_https_port(self.setting(SETTING_HTTPS_PORT, None))

    def keychain_lock_after(self) -> int:
        """The setting ``keychain_lock_after_seconds``, read for each request (docs/protocol.md 1.4)."""
        return parse_keychain_lock_after(self.setting(SETTING_KEYCHAIN_LOCK_AFTER, None))

    def _card(self, spec: RequestSpec, url: str, handle=None, *, overwrite_stores: tuple = ()) -> LinkCard:
        """The link message for ``url``; the request's ``handle`` gives its limits and Funnel mode (none: the
        defaults, Serve). ``overwrite_stores``: the preselected stores an ``overwrite`` request overwrites."""
        open_s, submit_s, funnel = _limits(handle)
        return LinkCard(kind=spec.kind, label=spec.label, purpose=spec.purpose, target_profile=spec.target_profile,
                        url=url, env_var=spec.env_var, origin=spec.origin, site=spec.site,
                        profile_editable=spec.profile_editable, title_prefix=self.title_prefix,
                        stores=tuple(spec.stores or ()), keychain=spec.keychain, open_s=open_s, submit_s=submit_s,
                        funnel=funnel, overwrite_stores=tuple(overwrite_stores),
                        native_app=(spec.native_descriptor(spec.native_request_id()).get("app_name")
                                    if spec.kind == "macos_login_password" else None))

    def launch(self, spec: RequestSpec, overwrite_stores: tuple = (), aside_excluded: int = 0):
        """Start the request and show the link. Returns ``(handle, notifier, ref, card)``. ``aside_excluded``: the
        vault accounts the check before the link left out (7-4), said on the link message."""
        from . import bitwarden_precheck
        limits, funnel = self.request_options()
        handle = self._start(spec, **{"timeouts": limits, "funnel": funnel, "https_port": self.https_port(),
                                      "keychain_lock_after_s": self.keychain_lock_after(), **self._start_kwargs,
                                      **bitwarden_precheck.start_kwargs(spec)})  # contract 6-1: read once, here
        with self._lock:
            self._live[handle.request_id] = handle
        try:
            # A short captured lifetime can pass after ready but before card
            # construction. The already-owned child must still be cancelled.
            card = self._card(spec, handle.url, handle, overwrite_stores=overwrite_stores)
            if aside_excluded:
                card = dataclasses.replace(card, aside_excluded=aside_excluded)
            notifier = self._notifier_factory(self.ctx)
            ref = notifier.post_link(card)
        except Exception:
            handle.cancel()
            self._forget(handle)
            raise
        return handle, notifier, ref, card

    def _forget(self, handle) -> None:
        with self._lock:
            self._live.pop(handle.request_id, None)

    def budget(self, kind: str, handle=None) -> float:
        """The parent's wait for ``kind`` with the request's own limits (:func:`parent_wait_s`, the handle's
        ``open_s``/``submit_s``); ``wait_budget_s`` overrides it (tests)."""
        if self._budget is not None:
            return self._budget
        open_s, submit_s, _funnel = _limits(handle)
        rows = getattr(getattr(handle, "spec", None), "stores", None)
        names = tuple(r["store"] for r in rows) if isinstance(rows, list) and rows else None
        return parent_wait_s(kind, open_s, submit_s, stores=names)

    def warn_tool_deadline(self, handle) -> None:
        """Agent tool paths only: one log line when this request's wait is longer than the time Hermes cuts the
        tool call off. Hermes leaves the human wait out of the deadline, up to ``approvals.timeout`` + 60 s per wait
        (``agent/tool_executor.py`` ``_poll_sequential_future``), so the cut-off is deadline + that; when it cannot
        be read, the deadline alone. The plugin's limits are the user's choice, so nothing is cut short here."""
        try:
            deadline = self._tool_deadline()
        except Exception:  # health: allow BLE001 - a read failure only skips the warning
            return
        if deadline is None or not deadline > 0:
            return
        try:
            human = self._human_wait()
        except Exception:  # health: allow BLE001 - unreadable: the deadline alone
            human = None
        wait = self.budget(handle.spec.kind, handle)
        if human is None or not human >= 0:
            if wait > deadline:
                log.warning("browser-credentials: the wait for this request (%d s) is longer than Hermes's tool call "
                            "deadline (%d s); raise timeouts.tools.sequential_call or lower the plugin's timeouts",
                            wait, deadline)
            return
        if wait > deadline + human:
            log.warning("browser-credentials: the wait for this request (%d s) is longer than the time Hermes cuts a tool "
                        "call off (%d s: tool call deadline %d s + approvals.timeout + 60 s); raise "
                        "timeouts.tools.sequential_call or lower the plugin's timeouts", wait, deadline + human,
                        deadline)

    @staticmethod
    def _notice_attempts(handle, seen: int, on_attempt: Optional[Callable[[dict], None]]) -> int:
        """docs/protocol.md 11 (7-7): pass each new ``attempt_failed`` line of ``handle`` to ``on_attempt`` (the link
        message update). Returns how many lines have been seen."""
        got = list(getattr(handle, "attempts", None) or [])
        for ev in got[seen:]:
            if on_attempt is not None:
                try:
                    on_attempt(ev)
                except Exception:  # health: allow BLE001 - a failed update must not end the wait
                    log.warning("browser-credentials: link message update after a failed submit failed", exc_info=True)
        return max(seen, len(got))

    def link_updater(self, notifier, ref, card: LinkCard) -> Callable[[dict], None]:
        """The link message update for one ``attempt_failed`` line: the link stays, with the failure line."""
        return lambda ev: notifier.update_link(ref, card, attempt_line(ev))

    def wait(self, handle, *, session_key: str = "", on_attempt: Optional[Callable[[dict], None]] = None) -> Outcome:
        """Wait for the result; past the kind's budget or on an interrupted turn, cancel. ``handle.cancel()`` gets
        no ``grace``: the handle then waits the kind's cancel wait so a save in progress ends and is reported.
        ``on_attempt``: called with each ``attempt_failed`` line while the request stays open (within a second)."""
        deadline = time.monotonic() + self.budget(handle.spec.kind, handle)
        seen = [0]

        def notice() -> None:  # the handle wakes its wait when a failed submit comes in
            seen[0] = self._notice_attempts(handle, seen[0], on_attempt)

        with _human_wait(session_key) as heartbeat:
            while True:
                notice()
                try:
                    return handle.wait(timeout=1.0, heartbeat=notice)
                except TimeoutError:
                    pass
                if self._interrupted():
                    log.info("browser-credentials request %s cancelled: turn interrupted", handle.request_id)
                    return handle.cancel()
                if time.monotonic() >= deadline:
                    return handle.cancel()
                heartbeat()

    def finish(self, handle, notifier, ref, card: LinkCard, outcome: Outcome) -> None:
        try:
            if getattr(card, "kind", None) == "macos_login_password":
                text = json.loads(self._native_result(label=card.label, target_profile=card.target_profile,
                                  outcome=outcome, request_id=handle.request_id))["note"]
            else:
                text = result_text(card, outcome.status, outcome.meta)
            notifier.update(ref, text)
        finally:
            self._forget(handle)
            from . import scope  # docs/protocol.md 11.13: a new login's first place is the requesting user
            scope.on_saved(self, getattr(handle, "spec", None), outcome)

    def cancel_all(self) -> None:
        with self._lock:
            handles = list(self._live.values())
        for h in handles:
            try:
                h.cancel()  # the kind's cancel wait (appendix A.1)
            except Exception:  # health: allow BLE001
                log.warning("browser-credentials: cancel on unload failed", exc_info=True)

    # -- results ---------------------------------------------------------------------------------------
    @staticmethod
    def _storage(kind: str, env_var: Optional[str], origin: Optional[str], meta: Optional[dict],
                 keychain: Optional[dict] = None) -> dict:
        got = (meta or {}).get("storage") or {}
        if got.get("type") in ("keychain_file", "aside_vault", "bitwarden") or kind in KEYCHAIN_FILE_KINDS:
            return dict(got)
        if got.get("type") == "keychain" or (kind == "secret" and not got):
            kc = keychain or {}
            if kc.get("listed") is True:  # R3-5: the allow-list id and label instead of the account
                return {"type": "keychain", "service": got.get("service") or kc.get("service"), "listed": True,
                        "allow_list_id": kc.get("id"), "label": kc.get("label")}
            return {"type": "keychain", "service": got.get("service") or kc.get("service"),
                    "account": got.get("account") or kc.get("account")}
        if kind == "api_key":
            return {"type": got.get("type") or "env", "env_var": got.get("env_var") or env_var,
                    "item_id": got.get("item_id")}
        return {"type": got.get("type") or "vault", "origin": got.get("origin") or origin,
                "item_id": got.get("item_id"), "replaced": got.get("replaced") is True}

    def _saved_note(self, kind: str, rows: list, actual: str, other: bool, partial: bool,
                    keychain: Optional[dict] = None) -> str:
        """One sentence per store row (plan 5.3), then the keychain-only ``api_key`` sentence (4.3 (나)).
        ``keychain``: the request's ``RequestSpec.keychain`` (an allow-list item is named by its id, R3-5)."""
        session = self.session_profile()
        parts = []
        for r in rows:
            store, ok = r.get("store"), r.get("saved")
            if store == "aside_vault":  # docs/protocol.md 13: its own sentences
                parts.extend(aside_notes([r]))
                continue
            if ok is True and store == "env":
                parts.append(ENV_NOTE.format(profile=actual)
                             + (ENV_OTHER_PROFILE_SUFFIX.format(session=session) if other else ""))
            elif ok is True and store == "hermes_vault":
                parts.append(VAULT_OTHER_PROFILE_NOTE.format(profile=actual, session=session) if other
                             else VAULT_NOTE.format(profile=actual))
            elif ok is True and store == "bitwarden":  # contract 6-1: the handle browser_credentials_login takes
                from .bitwarden_precheck import SAVED_NOTE
                parts.append(SAVED_NOTE.format(handle=r.get("item_id")))
            elif ok is True and store == "keychain" and r.get("listed") is True:
                parts.append(KEYCHAIN_LISTED_SAVED_NOTE.format(service=r.get("service"),
                                                               id=(keychain or {}).get("id")))
            elif ok is True and store == "keychain":
                if isinstance(r.get("keychain_file"), str):
                    parts.append(KEYCHAIN_FILE_SAVED_NOTE.format(file=r["keychain_file"], service=r.get("service"),
                                                                 account=r.get("account")))
                    if r.get("keychain_created") is True:
                        parts.append(KEYCHAIN_CREATED_NOTE.format(file=r["keychain_file"]))
                else:
                    parts.append(KEYCHAIN_SAVED_NOTE.format(service=r.get("service"), account=r.get("account")))
                if r.get("new_item") is True:
                    parts.append(NEW_ITEM_NOTE)
            if ok is True and store in STORE_KO:
                if r.get("replaced") is True:  # docs/protocol.md 13: "덮어썼습니다"
                    parts.append(OVERWRITTEN_NOTE.format(store=STORE_KO[store]))
                if store == "hermes_vault" and r.get("otp_kept") is True:
                    parts.append(OTP_KEPT_NOTE)
            elif store in STORE_KO:
                word = r.get("error") if r.get("error") in STORE_ERROR_WORDS else None
                why = f"(사유 {failure_word_text(word)})" if word else ""
                parts.append((STORE_FAILED_NOTE if ok is False else STORE_UNKNOWN_NOTE).format(store=STORE_KO[store],
                                                                                              why=why))
        kc = next((r for r in rows if r.get("store") == "keychain" and r.get("saved") is True), None)
        if kind == "api_key" and kc is not None and not any(
                r.get("store") == "env" and r.get("saved") is True for r in rows):
            parts.append(f"{SECRETS_COMMAND_NOTE} service `{kc.get('service')}`, account `{kc.get('account')}`.")
        if partial:
            parts.append(PARTIAL_NOTE)
        return " ".join(parts)

    def result(self, *, kind: str, label: str, target_profile: Optional[str], env_var=None, origin=None,
               outcome: Optional[Outcome] = None, request_id: Optional[str] = None, note: str = "",
               spec: Optional[RequestSpec] = None, handle=None, error_code: Optional[str] = None,
               would_overwrite: Optional[list] = None) -> str:
        """``handle``: the request's handle once it started; its limits word the expiry sentences and its Funnel
        mode adds :data:`FUNNEL_NOTE`. ``error_code`` (``would_overwrite``: no request was made) and
        ``would_overwrite`` (``[{"store", "ident"}]``) are always in the result (``null``, ``[]``), and so is
        ``reason``, the end reason word (docs/protocol.md 11)."""
        if kind == "macos_login_password":
            return self._native_result(label=label, target_profile=target_profile, outcome=outcome,
                                       request_id=request_id, note=note)
        open_s, submit_s, funnel = _limits(handle)
        status = outcome.status if outcome is not None else "failed"
        meta = outcome.meta if outcome is not None else {}
        rows = [_tool_row(r) for r in meta.get("stores") or [] if isinstance(r, dict) and r.get("store") in STORE_KO]
        partial = meta.get("partial") is True
        saved = status == "saved"
        actual = meta.get("target_profile") or target_profile
        session = self.session_profile()
        other = saved and bool(actual) and actual != session  # saved where this session cannot read it
        if not note:
            if saved and kind == "keychain_password":
                state = ((meta.get("keychain_file") or {}).get("password_state"))
                file = keychain_file.name_for(str(actual))
                note = (KEYCHAIN_PASSWORD_INITIAL_NOTE if state == "initial" else KEYCHAIN_PASSWORD_CHANGED_NOTE
                        ).format(file=file)
            elif saved and rows:
                note = self._saved_note(kind, rows, actual, other, partial, spec.keychain if spec else None)
            elif saved and kind == "api_key":
                note = ENV_NOTE.format(profile=actual)
                if other:
                    note += ENV_OTHER_PROFILE_SUFFIX.format(session=session)
            elif saved:
                note = (VAULT_OTHER_PROFILE_NOTE.format(profile=actual, session=session) if other
                        else VAULT_NOTE.format(profile=actual))
            elif status == "expired":
                note = expired_note(meta.get("reason"), open_s, submit_s)
                note += " 다시 필요하면 사용자에게 알리고 새 요청을 만드세요."
            elif status == "cancelled":
                note = REJECTED_NOTE if meta.get("reason") == "user_cancelled" else CANCELLED_NOTE
            elif result_unknown(kind, status, meta):
                note = RESULT_UNKNOWN_NOTE
            elif status == "failed" and ended_by_store(meta.get("reason")):  # 7-8: the reason and what to do next
                vault = next((r.get("vault") for r in meta.get("stores") or []
                              if isinstance(r, dict) and r.get("store") == "aside_vault"), None)
                note = end_note(meta["reason"], vault)
            else:
                note = f"저장하지 못했습니다(사유 {meta.get('reason') or 'unknown'})."
            if not saved and not ended_by_store(meta.get("reason")):
                for sentence in aside_notes(rows):
                    note += " " + sentence
            tried = attempts_text(meta.get("attempts"))  # 7-9: every failed attempt, in order
            if tried:
                note += " " + tried
        locked = _locked_file(rows, meta, actual)
        locked_note = KEYCHAIN_LOCKED_NOTE if actual == session else KEYCHAIN_LOCKED_OTHER_NOTE
        if locked and locked_note.format(file=locked) not in note:
            note += " " + locked_note.format(file=locked)
        # A.13, RC-1: a keychain item may have changed, or been made, although the row says not saved; RC2-1: also
        # what an earlier attempt of the request left there (keychain_left), each sentence once.
        left = keychain_left_of(meta)
        for sentence in keychain_notes(rows, left, MAIN_TOUCHED_NOTE, MAIN_CREATED_NOTE):
            note += " " + sentence
        if tmp_left_said(rows, left):  # R3-3
            note += " " + TMP_LEFT_NOTE
        if saved and rows and spec is not None and spec.stores:
            before = {s["store"] for s in spec.stores if s["selected"]}
            after = {r["store"] for r in rows}
            for store in STORE_NAMES:
                if store in before - after:
                    note += f" 사용자가 페이지에서 {STORE_KO[store]} 저장을 껐습니다."
                elif store in after - before:
                    note += f" 사용자가 페이지에서 {STORE_KO[store]} 저장을 켰습니다."
        if saved and target_profile and actual != target_profile:
            note += f" 사용자가 페이지에서 프로필을 {target_profile} 에서 {actual} 로 바꿨습니다."
        if funnel:
            note += " " + FUNNEL_NOTE
        if funnel and getattr(handle, "funnel_left_on", False) is True:
            note += " " + FUNNEL_LEFT_ON_NOTE.format(port=https_port_of(getattr(handle, "https_port", None)))
        return json.dumps({"success": saved and not partial, "status": "partial" if saved and partial else status,
                           "request_id": request_id or meta.get("request_id"), "kind": kind, "label": label,
                           "target_profile": actual,
                           "storage": self._storage(kind, env_var, origin, meta, spec.keychain if spec else None),
                           "stores": rows, "partial": partial, "keychain_left": left,
                           "error_code": error_code, "would_overwrite": list(would_overwrite or []),
                           "reason": meta.get("reason") if isinstance(meta.get("reason"), str) else None,
                           "attempts": [a for a in meta.get("attempts") or [] if isinstance(a, dict)],
                           "note": note.strip()},
                          ensure_ascii=False)

    # -- agent tool: browser_credentials_request ----------------------------------------------------------------
    def _spec_from_args(self, args: dict, *, purpose: Any, label: Any, request: bool) -> tuple:
        """The agent's arguments as a ``RequestSpec``: ``(spec, None, info)`` or ``(None, note, info)`` with the
        sentence ``browser_credentials_request`` answers for that mistake. ``request`` false (``browser_credentials_check``):
        ``stores`` and ``overwrite`` are not read. ``info``: ``kind``, ``env_var``, ``origin``, ``target``."""
        kind = str(args.get("kind") or "")
        env_var = args.get("env_var") or None
        origin = args.get("origin") or None
        target = args.get("target_profile") or None
        keychain_item = args.get("keychain_item")
        stores_arg = args.get("stores") if request else None
        overwrite = args.get("overwrite") if request else False
        overwrite = False if overwrite is None else overwrite

        def fail(note: str) -> tuple:
            return None, note, dict(kind=kind, env_var=env_var, origin=origin, target=target)

        policy = self.policy()  # docs/protocol.md 11.14: a wrong setting or a kind this profile turned off
        refused = store_policy.refusal(policy, kind) if kind in KIND_STORES else None
        if refused is not None:
            return fail(refused)
        named = [s.get("store") for s in stores_arg if isinstance(s, dict)] \
            if isinstance(stores_arg, (list, tuple)) else []
        outside = [n for n in STORE_NAMES if n in named and not store_policy.allows(policy, n)]
        if outside:  # 6-3: the tool's store enum is fixed at registration, so the call is refused here
            return fail(store_policy.outside_text(policy, outside))
        if kind == "keychain_password" and request:
            return self._keychain_password_spec(args, purpose=purpose, label=label, fail=fail)
        if kind not in ("api_key", "login", "secret"):
            return fail("kind 는 api_key, login, secret 가운데 하나여야 합니다. "
                        "일회용 코드는 browser_credentials_enter_code 를 쓰세요.")
        if kind == "api_key":
            origin = None
            if not isinstance(env_var, str) or not ENV_VAR_RE.fullmatch(env_var):
                return fail("api_key 요청에는 env_var(^[A-Z_][A-Z0-9_]*$)가 필요합니다.")
        elif kind == "login":
            env_var = None
            norm = https_origin(origin) if isinstance(origin, str) else None
            if norm is None:
                return fail("login 요청에는 https:// origin 이 필요합니다.")
            origin = norm
        else:
            env_var = origin = None
        aside_field = aside_keychain = None
        if kind == "login":  # docs/protocol.md 2.1, 11.2, 11.14: the Aside vault row only where it can be used
            chosen = args.get("aside_vault") if request else None
            aside_field, aside_keychain, note = self.login_aside(
                origin, policy, chosen=chosen, named=chosen is not None or "aside_vault" in named)
            if note is not None:
                return fail(note)
        bitwarden = kind == "login" and self.login_bitwarden(policy, named="bitwarden" in named)  # contract 6-1
        try:
            spec = self.build_spec(kind=kind, purpose=purpose, label=label, target_profile=target,
                                   requester=self.requester("agent"), env_var=env_var, origin=origin,
                                   stores=stores_arg, keychain_item=keychain_item, overwrite=overwrite,
                                   aside=aside_field, aside_keychain=aside_keychain,
                                   enabled=store_policy.plugin_stores(policy), bitwarden=bitwarden)
        except ProfileError as exc:
            return fail(f"프로필을 찾지 못해 요청을 만들지 않았습니다({exc}).")
        except KeychainItemError as exc:
            return fail(keychain_refusal(exc, keychain_item))
        except SpecError as exc:
            if exc.field == "env_var":
                return fail(ENV_VAR_REFUSED_NOTE)
            return fail(f"요청 인자가 맞지 않아 요청을 만들지 않았습니다({exc.field}: {exc.reason}).")
        return spec, None, dict(kind=kind, env_var=env_var, origin=origin, target=target)

    def _keychain_password_spec(self, args: dict, *, purpose: Any, label: Any, fail: Callable) -> tuple:
        """docs/protocol.md 2, 11.4: ``keychain_password`` names no store and acts on this session's profile only."""
        if any(args.get(k) is not None for k in ("env_var", "origin", "keychain_item", "stores")) or \
                args.get("overwrite") not in (None, False):
            return fail(KEYCHAIN_PASSWORD_ARGS_NOTE)
        session = self.session_profile()
        target = args.get("target_profile") or None
        if target is not None and target != session:
            return fail(KEYCHAIN_OTHER_PROFILE_NOTE)
        spec, note = self.keychain_file_spec("keychain_password", purpose=purpose, label=label,
                                             requester=self.requester("agent"))
        if spec is None:
            return fail(note)
        return spec, None, dict(kind="keychain_password", env_var=None, origin=None, target=session)

    def keychain_file_spec(self, kind: str, *, purpose: Any, label: Any, requester: dict) -> tuple:
        """``(spec, None)`` or ``(None, note)``: a keychain-file request for the requester's own profile, the
        keychain's name as the default label (docs/protocol.md 2)."""
        profile = requester["profile"]
        file = keychain_file.name_for(profile)
        try:
            spec = self.build_spec(kind=kind, purpose=purpose, label=label or KEYCHAIN_LABEL.format(file=file),
                                   requester=requester, target_profile=profile, profile_editable=False, stores=[])
        except ProfileError as exc:
            return None, f"프로필을 찾지 못해 요청을 만들지 않았습니다({exc})."
        except SpecError as exc:
            return None, f"요청 인자가 맞지 않아 요청을 만들지 않았습니다({exc.field}: {exc.reason})."
        return spec, None

    def tool_request(self, args: dict, **_kw) -> str:
        label = args.get("label")
        spec, note, info = self._spec_from_args(args, purpose=args.get("purpose"), label=label, request=True)
        if spec is None:
            return self.result(kind=info["kind"], label=str(label or ""),
                               target_profile=info["target"] or self.session_profile(), env_var=info["env_var"],
                               origin=info["origin"], note=note)
        if spec.kind == "keychain_password":  # no store, nothing to overwrite
            return self._run_blocking(spec)
        hits = self.overwrite_hits(spec, self.check_rows(spec)[0])
        if hits and not spec.overwrite:  # docs/protocol.md 11.2: no server, no Serve path, no Slack message
            return self.result(kind=spec.kind, label=spec.label, target_profile=spec.target_profile,
                               env_var=spec.env_var, origin=spec.origin, spec=spec, error_code="would_overwrite",
                               would_overwrite=hits, note=WOULD_OVERWRITE_NOTE.format(targets=_targets_text(hits)))
        from . import bitwarden_precheck
        bw_code = bitwarden_precheck.check(spec)  # contract 6-1: before any server, like the Aside vault's check
        if bw_code is not None:
            return self.result(kind=spec.kind, label=spec.label, target_profile=spec.target_profile,
                               origin=spec.origin, spec=spec, error_code=bw_code, note=bitwarden_precheck.NOTES[bw_code])
        got = aside_precheck.check(spec, only=args.get("aside_vault"))  # 7-1 to 7-4, before any server
        if got.spec is None:  # 7-3: no server, no Serve path, no Slack message
            out = json.loads(self.result(kind=spec.kind, label=spec.label, target_profile=spec.target_profile,
                                         origin=spec.origin, spec=spec, error_code=got.code,
                                         note=ASIDE_PRECHECK_NOTES[str(got.code)]))
            out["aside_vaults"] = list(got.vaults)
            return json.dumps(out, ensure_ascii=False)
        raw = self._run_blocking(got.spec, overwrite_stores=tuple(h["store"] for h in hits),
                                 aside_excluded=got.excluded)
        if not got.excluded:
            return raw
        out = json.loads(raw)
        out["aside_excluded"] = got.excluded  # 7-4: how many accounts were left out of the page's choices
        return json.dumps(out, ensure_ascii=False)

    # -- agent tool: browser_credentials_check ------------------------------------------------------------------
    def tool_check(self, args: dict, **_kw) -> str:
        """docs/protocol.md 11.1: what is already in the stores of a credential, before any link is made."""
        spec, note, info = self._spec_from_args(args, purpose=CHECK_PURPOSE, label=CHECK_PURPOSE, request=False)
        if spec is None:
            return json.dumps({"success": False, "kind": info["kind"],
                               "target_profile": info["target"] or self.session_profile(), "stores": [],
                               "would_overwrite": [], "note": note}, ensure_ascii=False)
        own = spec.target_profile == self.session_profile()
        rows, ids = self.check_rows(spec, keychain_exists_only=not own)
        logins = None
        for r in rows:
            if r["store"] == "hermes_vault":
                if own:
                    r["identifiers"] = list(ids)
                else:  # a session reads only its own profile's vault ids (browser_vault list)
                    r["identifier_count"] = len(ids)
                if r["exists"] is True:
                    logins = len(ids)
        bw_line = None
        if spec.kind == "login" and store_policy.allows(self.policy(), "bitwarden"):  # contract 6-1: a count only
            from . import bitwarden_precheck
            rows, bw_line = bitwarden_precheck.check_rows(rows, spec)
        would = [r["store"] for r in rows if r["store"] in OVERWRITE_STORES and r["exists"] is True]
        if would:
            note = CHECK_OVERWRITE_NOTE.format(stores=", ".join(STORE_KO[s] for s in would))
        elif logins is not None:
            note = CHECK_LOGIN_NOTE.format(n=logins)
        else:
            note = CHECK_NONE_NOTE
        out = {"success": True, "kind": spec.kind, "target_profile": spec.target_profile, "stores": rows,
               "would_overwrite": would, "note": note}
        if spec.kind == "login":  # docs/protocol.md 11.1: the Aside vault accounts, ids and counts only
            out["aside_vault"] = self.aside_check(spec, rows)
        if bw_line is not None:
            out["bitwarden"] = bw_line
        if spec.kind in ("api_key", "secret"):
            kf = out["keychain_file"] = self.keychain_file_check(spec, own)
            if own and kf.get("password_state") == "changed" and kf.get("locked") is True:
                out["note"] = f"{note} {CHECK_LOCKED_NOTE}"
        return json.dumps(out, ensure_ascii=False)

    def aside_check(self, spec: RequestSpec, rows: list) -> dict:
        """``{"available", "reason", "vaults": [{"id", "profiles", "sync", "count"}]}``: never a vault account's
        e-mail, real id or a login id (docs/protocol.md 11.1)."""
        if spec.aside is None:
            _offer, why = self.aside_offer(spec.origin)
            return {"available": False, "reason": why or "no_vault_account", "vaults": []}
        line = next((r for r in rows if r["store"] == "aside_vault"), None) or {}
        vaults = [{k: c[k] for k in ("id", "profiles", "sync", "count")} for c in spec.aside["choices"]]
        states = self.aside_states(spec, line)  # 7-5: read only, never opened
        for v in vaults:
            v["state"] = states.get(v["id"])
        available = line.get("available") is True
        return {"available": available, "reason": None if available else line.get("unavailable_reason"),
                "vaults": vaults}

    @staticmethod
    def aside_states(spec: RequestSpec, line: dict) -> dict:
        """``{vault id: locked|unlocked|unknown}`` of each account, read from the vault screen without opening it
        (7-5). Read under the same condition as the check before a link (the Aside row starts on, 7-6); else
        ``{}`` (each ``state`` is ``null``). Aside not running or busy: ``unknown`` (no vault screen is opened)."""
        from . import aside
        if not aside_precheck.wanted(spec) or line.get("available") is False:
            return {}
        ids = [c["id"] for c in (spec.aside or {}).get("choices") or []]
        try:
            if not aside.app_running():
                return dict.fromkeys(ids, "unknown")
            known = {v.id: v for v in aside.list_vaults()}
        except Exception:  # health: allow BLE001 - unreadable: unknown
            return dict.fromkeys(ids, "unknown")
        out = {}
        for vid in ids:
            try:
                got = aside.check_state(known[vid], lock_path=aside_precheck.lock_path(spec))["state"] \
                    if vid in known else "unknown"
            except aside.AsideBusy:
                got = "unknown"
            out[vid] = got if got in ("locked", "unlocked") else "unknown"
        return out

    def keychain_file_check(self, spec: RequestSpec, own: bool) -> dict:
        """docs/protocol.md 11.1 ``keychain_file``: the session's own profile gets four fields; another profile only
        ``name`` and ``exists`` (its keychain file is never opened or probed)."""
        profile = spec.target_profile
        name = keychain_file.name_for(profile)
        path = keychain_file.path_for(profile, keychain_dir=KEYCHAIN_DIR)
        if not own:
            return {"name": name, "exists": path.is_file()}
        try:
            home = resolve_profile_home(profile, spec.hermes_root)
        except ProfileError:
            return {"name": name, "exists": path.is_file(), "password_state": None, "locked": None}
        got = keychain_file.status(profile, home, lock_after_seconds=self.keychain_lock_after(),
                                   security_path=KEYCHAIN_SECURITY, keychain_dir=KEYCHAIN_DIR, lock_probe=LOCK_PROBE)
        return {"name": name, "exists": got["exists"], "password_state": got["password_state"],
                "locked": got["locked"]}

    # -- agent tool: browser_credentials_unlock, target keychain ------------------------------------------------
    def unlock_inspect(self) -> dict:
        """Steps 1-4 of docs/protocol.md 11.5: one storage process (``phase: "inspect"``) in this session's
        profile; it opens a locked file whose password is still the first one. ``{"exists", "password_state",
        "locked", "opened", "error"}``; a process that does not answer gives ``error: "internal_error"``."""
        profile = self.session_profile()
        request = {"phase": "inspect", "kind": "keychain_unlock", "stores": [], "request_id": uuid.uuid4().hex,
                   "profile": profile, "keychain_lock_after_seconds": self.keychain_lock_after()}
        try:
            raw = self._check_store(resolve_profile_home(profile, self.hermes_root()), request)
        except ProfileError:
            return {"exists": False, "password_state": None, "locked": None, "opened": False, "error": "bad_home"}
        except Exception:  # health: allow BLE001 - the reason word only
            raw = {}
        line = (raw or {}).get("keychain_file")
        if not isinstance(line, dict):
            return {"exists": False, "password_state": None, "locked": None, "opened": False,
                    "error": "internal_error"}
        return line

    def unlock_result(self, status: str, *, password_state: Any, note: str = "", request_id: Optional[str] = None,
                      reason: Any = None, lock_after: Any = "setting") -> str:
        """The ``browser_credentials_unlock`` keychain result (docs/protocol.md 11.5). ``lock_after``: for an open file the
        auto-lock seconds the file really has (``None``: not known); the other endings say the setting."""
        profile = self.session_profile()
        file = keychain_file.name_for(profile)
        path = f"~/Library/Keychains/{file}.keychain-db"
        if lock_after == "setting":
            lock_after = self.keychain_lock_after()
        elif not isinstance(lock_after, int) or isinstance(lock_after, bool) or lock_after < 0:
            lock_after = None
        if status in ("unlocked", "already_unlocked") and not note:
            relock = (UNLOCK_RELOCK_UNKNOWN if lock_after is None else UNLOCK_RELOCK_SLEEP if lock_after == 0
                      else UNLOCK_RELOCK_IDLE.format(time=duration_ko(lock_after)))
            note = UNLOCK_OPEN_NOTE.format(file=file, relock=relock, path=path)
        return json.dumps({"success": status in ("unlocked", "already_unlocked"), "status": status,
                           "keychain_file": file, "keychain_path": path,
                           "password_state": password_state if password_state in ("initial", "changed") else None,
                           "lock_after_seconds": lock_after, "request_id": request_id,
                           "reason": reason if isinstance(reason, str) else None, "note": note.strip()},
                          ensure_ascii=False)

    def unlock_without_link(self, line: dict) -> Optional[str]:
        """The tool result of steps 2-4 and 7 of docs/protocol.md 11.5; ``None``: a link is needed (steps 5, 6)."""
        state = line.get("password_state")
        file = keychain_file.name_for(self.session_profile())
        error = line.get("error")
        if line.get("exists") is not True and error in (None, "keychain_missing"):
            return self.unlock_result("no_keychain", password_state=None,
                                      note=UNLOCK_NO_KEYCHAIN_NOTE.format(file=file))
        if error == "keychain_locked":
            return None
        if error is None and line.get("locked") is False:
            return self.unlock_result("unlocked" if line.get("opened") is True else "already_unlocked",
                                      password_state=state, lock_after=line.get("lock_after_seconds"))
        why = error if isinstance(error, str) else "unknown"
        return self.unlock_result("failed", password_state=state, reason=why,
                                  note=UNLOCK_CHECK_FAILED_NOTE.format(file=file, why=why))

    @staticmethod
    def unlock_purpose(value: Any) -> Optional[str]:
        """The tool's ``purpose``: absent -> the default sentence; one line of 1-200 characters; else ``None``."""
        if value is None:
            return UNLOCK_DEFAULT_PURPOSE
        if not isinstance(value, str) or not value.strip() or len(value) > 200 or any(
                c in value for c in "\r\n\u2028\u2029"):
            return None
        return value

    def tool_keychain_unlock(self, args: dict, **_kw) -> str:
        """docs/protocol.md 11.5. No profile argument: any ``target_profile`` passed is ignored."""
        purpose = self.unlock_purpose((args or {}).get("purpose"))
        if purpose is None:
            return self.unlock_result("failed", password_state=None, note=UNLOCK_PURPOSE_NOTE)
        refused = store_policy.refusal(self.policy(), "keychain_unlock", "키체인을 열지 않았습니다")
        if refused is not None:  # docs/protocol.md 11.14: before the keychain is looked at
            return self.unlock_result("failed", password_state=None, note=refused)
        line = self.unlock_inspect()
        done = self.unlock_without_link(line)
        if done is not None:
            return done
        spec, note = self.keychain_file_spec("keychain_unlock", purpose=purpose, label=None,
                                             requester=self.requester("agent"))
        if spec is None:
            return self.unlock_result("failed", password_state=line.get("password_state"), note=str(note))
        try:
            handle, notifier, ref, card = self.launch(spec)
        except TooManyActive:
            return self.unlock_result("failed", password_state="changed",
                                      note="이미 열린 요청이 3개라 새 요청을 만들지 않았습니다. 기존 요청이 끝난 뒤 다시 시도하세요.")
        except (StartError, ProfileError) as exc:
            return self.unlock_result("failed", password_state="changed", note=_start_failure_text(exc))
        except NotifyError:
            return self.unlock_result("failed", password_state="changed",
                                      note="이 대화에 링크를 보낼 수 없어 요청을 취소했습니다.")
        self.warn_tool_deadline(handle)
        outcome = self.wait(handle, session_key=spec.requester.get("session_key", ""),
                            on_attempt=self.link_updater(notifier, ref, card))
        self.finish(handle, notifier, ref, card, outcome)
        meta = outcome.meta or {}
        if outcome.status == "saved":
            file_meta = meta.get("keychain_file") or {}
            state = file_meta.get("password_state") or "changed"
            return self.unlock_result("unlocked", password_state=state, request_id=handle.request_id,
                                      lock_after=file_meta.get("lock_after_seconds"))
        # the other endings: the sentence of every kind (browser_credentials_request)
        other = json.loads(self.result(kind="keychain_unlock", label=spec.label, target_profile=spec.target_profile,
                                       outcome=outcome, request_id=handle.request_id, spec=spec, handle=handle))
        status = outcome.status if outcome.status in ("expired", "cancelled") else "failed"
        return self.unlock_result(status, password_state="changed", note=other["note"], request_id=handle.request_id,
                                  reason=meta.get("reason"))

    def _run_blocking(self, spec: RequestSpec, overwrite_stores: tuple = (), aside_excluded: int = 0) -> str:
        common: dict[str, Any] = dict(kind=spec.kind, label=spec.label, target_profile=spec.target_profile,
                                      env_var=spec.env_var, origin=spec.origin, spec=spec)
        try:
            handle, notifier, ref, card = self.launch(spec, overwrite_stores=overwrite_stores,
                                                      aside_excluded=aside_excluded)
        except TooManyActive:
            return self.result(**common, note="이미 열린 요청이 3개라 새 요청을 만들지 않았습니다. 기존 요청이 끝난 뒤 다시 시도하세요.")
        except (StartError, ProfileError) as exc:
            return self.result(**common, note=_start_failure_text(exc))
        except NotifyError:
            return self.result(**common, note="이 대화에 링크를 보낼 수 없어 요청을 취소했습니다.")
        self.warn_tool_deadline(handle)
        outcome = self.wait(handle, session_key=spec.requester.get("session_key", ""),
                            on_attempt=self.link_updater(notifier, ref, card))
        self.finish(handle, notifier, ref, card, outcome)
        return self.result(**common, outcome=outcome, request_id=handle.request_id, handle=handle)

    # -- one-time code prompt (used by otp_flow) ---------------------------------------------------------
    def code_prompt(self, site: str, hint: str = "") -> str:
        """``(site, hint) -> code`` for Hermes' vault code slot; ``""`` when expired/cancelled/failed."""
        host = str(site or "").split("/")[0].split(":")[0]  # core passes "<host>[:port]"
        try:
            host = normalize_hostname(host)  # look-alike non-ASCII host -> xn-- form (S-6)
            spec = self.build_spec(kind="otp_code", purpose=f"{host} 로그인 도중 사이트가 일회용 코드를 요구했습니다",
                                   label=f"{host} 일회용 코드"[:80], target_profile=None,
                                   requester=self.requester("agent"), site=host, profile_editable=False)
            from . import human_check  # contract 6-4: the page's screenshot goes out right before the link
            handle, notifier, ref, card = human_check.launch_code_link(self, spec)
        except Exception as exc:  # health: allow BLE001 - the core reports code_declined
            log.warning("browser-credentials: code request could not start (%s)", type(exc).__name__)
            self.last_code_request = None
            return ""
        self.last_code_request = handle.request_id
        self.warn_tool_deadline(handle)
        outcome = self.wait(handle, session_key=spec.requester.get("session_key", ""))
        self.finish(handle, notifier, ref, card, outcome)
        code = outcome.code if outcome.status == "delivered" else None
        outcome.code = None
        return code or ""

    # -- master-password prompt (used by vault_unlock) ---------------------------------------------------
    def unlock_prompt(self, backend_name: str, display_name: str, *, purpose: Optional[str] = None,
                      report: Optional[dict] = None, requester: Optional[dict] = None) -> str:
        """``(backend_name, display_name) -> master password`` for Hermes' unlock slot; ``""`` when the request
        expired, was refused or cancelled, failed, or could not start. ``report`` (filled in) gets the request's
        ``request_id``, end ``status`` (``start_failed`` when it never started), ``reason`` and limits; never the
        password."""
        report = report if report is not None else {}
        report.update(request_id=None, status=None, reason=None)
        try:
            if backend_name != "bitwarden":
                raise ValueError("only bitwarden has a request kind")
            from .vault_unlock import DEFAULT_PURPOSE
            spec = self.build_spec(kind="bitwarden_unlock", purpose=purpose or DEFAULT_PURPOSE,
                                   label=f"{display_name} 잠금 해제"[:80], target_profile=None,
                                   requester=requester or self.requester("agent"), profile_editable=False)
            handle, notifier, ref, card = self.launch(spec)
        except Exception as exc:  # health: allow BLE001 - the core reports unlock_cancelled
            log.warning("browser-credentials: Bitwarden unlock request could not start (%s)", type(exc).__name__)
            report["status"] = "start_failed"
            return ""
        report["request_id"] = handle.request_id
        report["open_s"], report["submit_s"], _funnel = _limits(handle)
        self.warn_tool_deadline(handle)
        outcome = self.wait(handle, session_key=spec.requester.get("session_key", ""))
        self.finish(handle, notifier, ref, card, outcome)
        report["status"] = outcome.status
        reason = (outcome.meta or {}).get("reason")
        report["reason"] = reason if isinstance(reason, str) else None
        password = outcome.code if outcome.status == "delivered" else None
        outcome.code = None
        return password or ""

    def aside_unlock_prompt(self, choices: list, *, purpose: str, report: Optional[dict] = None,
                            requester: Optional[dict] = None) -> tuple:
        """One ``aside_unlock`` link for the locked vault accounts ``choices`` (``Vault.choice()`` dicts):
        ``(password, vault id)``, or ``("", None)`` when the request expired, was refused or cancelled, failed, or
        could not start. ``report`` as :meth:`unlock_prompt` (never the password)."""
        report = report if report is not None else {}
        report.update(request_id=None, status=None, reason=None)
        try:
            ids = [c["id"] for c in choices]
            spec = self.build_spec(kind="aside_unlock", purpose=purpose, label="Aside 금고 잠금 해제",
                                   target_profile=None, requester=requester or self.requester("agent"),
                                   profile_editable=False,
                                   aside={"choices": [dict(c) for c in choices],
                                          "selected": ids[0] if len(ids) == 1 else None})
            handle, notifier, ref, card = self.launch(spec)
        except Exception as exc:  # health: allow BLE001 - the kind of error only
            log.warning("browser-credentials: Aside unlock request could not start (%s)", type(exc).__name__)
            report["status"] = "start_failed"
            return "", None
        report["request_id"] = handle.request_id
        report["open_s"], report["submit_s"], _funnel = _limits(handle)
        self.warn_tool_deadline(handle)
        outcome = self.wait(handle, session_key=spec.requester.get("session_key", ""))
        self.finish(handle, notifier, ref, card, outcome)
        report["status"] = outcome.status
        meta = outcome.meta or {}
        report["reason"] = meta.get("reason") if isinstance(meta.get("reason"), str) else None
        password = outcome.code if outcome.status == "delivered" else None
        outcome.code = None
        chosen = meta.get("aside_vault") if password and meta.get("aside_vault") in ids else None
        return (password or "", chosen) if chosen else ("", None)

    # -- user command ----------------------------------------------------------------------------------
    def inventory_deps(self):
        """What the inventory reads from outside (docs/protocol.md 11.10), from this plugin's own settings."""
        from . import inventory
        return inventory.Deps(profile=self.session_profile(), hermes_root=self.hermes_root(),
                              security_path=KEYCHAIN_SECURITY, keychain_dir=KEYCHAIN_DIR, lock_probe=LOCK_PROBE,
                              allow_list=self.allow_list(),
                              aside_enabled=self.setting(SETTING_ASIDE_VAULT, True) is not False,
                              check_store=self._check_store, enabled=self.policy().names,
                              session_files=sessions.parse_session_files(
                                  self.setting(sessions.SETTING_SESSION_FILES, None)),
                              browser_kept=lambda: sessions.hermes_browser_kept())  # docs/protocol.md 11.15

    def inventory(self, args: Any, requester: dict, entry: str) -> dict:
        """docs/protocol.md 11.10: the public result, and one ``inventory`` log line with the counts only.
        ``entry``: ``tool`` or ``command``."""
        from . import inventory
        args = args if isinstance(args, dict) else {}
        policy = self.policy()  # docs/protocol.md 11.14: a wrong setting reads nothing
        if policy.state == "error":
            result = inventory.refusal(self.session_profile(),
                                       store_policy.config_error_text(policy, "아무것도 조회하지 않았습니다"))
        elif set(args) - {"stores", "site"}:
            result = inventory.refusal(self.session_profile())
        else:
            result = inventory.build(self.inventory_deps(), stores=args.get("stores"), site=args.get("site"))
            from . import usage  # docs/protocol.md 11.12: each login's last use and uses of the last 30 days
            result = usage.annotate_inventory(result, usage.read_uses(self.hermes_root(), self.session_profile()))
        filtered = bool(args.get("stores")) or args.get("site") is not None or bool(set(args) - {"stores", "site"})
        self._inventory_audit(result, requester, entry, filtered)
        return result

    def _inventory_audit(self, result: dict, requester: dict, entry: str, filtered: bool) -> None:
        """The ``inventory`` line of docs/protocol.md 12: ``entry``, ``filtered`` (true/false only, never the
        ``site`` value), each row's ``store``/``status``/``count`` (Aside: its 8-hex ``vault``) and the other
        profiles' counts. No site, login id, variable name or keychain item name."""
        from . import audit

        def row(r: dict) -> dict:
            out = {"store": r.get("store"), "status": r.get("status"), "count": r.get("count")}
            if r.get("store") == "aside_vault":
                out["vault"] = r.get("vault")
            return out

        try:
            detail = {"entry": entry, "filtered": filtered, "stores": [row(r) for r in result["stores"]],
                      "other_profiles": [{"profile": p.get("profile"), "stores": [dict(s) for s in p.get("stores")]}
                                         for p in result["other_profiles"]]}
            if not audit.write_unbound(self.hermes_root(), self.session_profile(), "inventory", request_id=None,
                                       requester=requester, purpose=None, kind="inventory", label=None,
                                       storage={"type": "inventory"}, detail=detail):
                log.warning("browser-credentials: the inventory audit line could not be written")
        except Exception as exc:  # health: allow BLE001 - the audit line never changes the result
            log.warning("browser-credentials: the inventory audit line could not be written (%s)", type(exc).__name__)

    def tool_inventory(self, args: dict, **_kw) -> str:
        return json.dumps(self.inventory(args, self.requester("agent"), "tool"), ensure_ascii=False)

    def command(self, raw_args: str, source: Any = None, session_key: str = "", platform: str = "", **_kw) -> str:
        try:
            cmd = parse_command(raw_args or "")
        except CommandError as exc:
            return exc.usage_text()
        if cmd.action == "help":
            return USAGE
        requester = self.requester("user", platform=platform, session_key=session_key,
                                   user_id=str(getattr(source, "user_id", "") or ""))
        if cmd.action == "list":
            from . import inventory
            result = self.inventory({"stores": list(cmd.stores) or None, "site": cmd.site}, requester, "command")
            from . import scope  # docs/protocol.md 11.13: where each login may be used (the command's list only)
            result = scope.annotate_inventory(self, result)
            slack = (platform or _session_env("HERMES_SESSION_PLATFORM")) == "slack"
            return inventory.slack_text(result, prefix="!" if slack else "/")
        if cmd.action == "log":  # docs/protocol.md 11.12: the handler's own text, no model
            from . import usage
            slack = (platform or _session_env("HERMES_SESSION_PLATFORM")) == "slack"
            return usage.log_text(usage.read_log(self.hermes_root(), self.session_profile()), cmd.site,
                                  profile=self.session_profile(), prefix="!" if slack else "/")
        if cmd.action in ("scope", "approval"):  # docs/protocol.md 11.13: the only way to change them
            from . import scope
            slack = (platform or _session_env("HERMES_SESSION_PLATFORM")) == "slack"
            return scope.command(self, cmd, requester, prefix="!" if slack else "/")
        if cmd.action == "logout":  # docs/protocol.md 11.15; the owners limit of scope/approval (seam 4)
            from . import scope
            stopped = scope.owner_refusal(self, requester, scope.REMOVED_NOTHING)
            if stopped is not None:
                return stopped
            slack = (platform or _session_env("HERMES_SESSION_PLATFORM")) == "slack"
            return sessions.logout_command(self, cmd, requester, prefix="!" if slack else "/")
        if cmd.kind in KEYCHAIN_FILE_KINDS:
            return self._keychain_file_command(cmd, requester)
        if cmd.target is not None:
            return self._vault_unlock_command(cmd, requester)
        policy = self.policy()  # docs/protocol.md 11.14
        refused = store_policy.refusal(policy, cmd.kind)
        if refused is not None:
            return refused
        aside_field = aside_keychain = None
        if cmd.kind == "login":  # docs/protocol.md 2.1: the same Aside vault row as the agent's request
            aside_field, aside_keychain, note = self.login_aside(cmd.origin, policy)
            if note is not None:
                return note
        try:
            spec = self.build_spec(kind=cmd.kind, purpose=cmd.purpose, label=cmd.label, requester=requester,
                                   target_profile=cmd.profile, env_var=cmd.env_var, origin=cmd.origin,
                                   keychain_item=cmd.keychain_item, overwrite=cmd.overwrite,
                                   aside=aside_field, aside_keychain=aside_keychain,
                                   enabled=store_policy.plugin_stores(policy))
        except ProfileError:
            return f"프로필을 찾지 못해 요청을 만들지 않았습니다.\n\n{USAGE}"
        except KeychainItemError as exc:
            return keychain_refusal(exc, cmd.keychain_item)
        except SpecError as exc:
            if exc.field == "env_var":
                return ENV_VAR_REFUSED_NOTE
            return f"요청 인자가 맞지 않습니다({exc.field}: {exc.reason}).\n\n{USAGE}"
        hits = self.overwrite_hits(spec, self.check_rows(spec)[0])
        if hits and not spec.overwrite:
            return WOULD_OVERWRITE_COMMAND_TEXT.format(targets=_targets_text(hits))
        got = aside_precheck.check(spec)  # 7-1 to 7-4: the same check as the agent's request
        if got.spec is None:
            return ASIDE_PRECHECK_COMMAND_TEXTS[str(got.code)]
        spec = got.spec
        failed = self._launch_in_background(spec, overwrite_stores=tuple(h["store"] for h in hits),
                                            aside_excluded=got.excluded)
        if failed is not None:
            return failed
        target = {"api_key": f"변수 {spec.env_var}", "login": f"사이트 {spec.origin}",
                  "secret": f"Mac 키체인 항목 {(spec.keychain or {}).get('service')}"}[spec.kind]
        return (f"입력 링크를 보냈습니다({target}, 프로필 {spec.target_profile}). 결과는 링크 메시지에 표시됩니다.")

    def _keychain_file_command(self, cmd, requester: dict) -> str:
        """``keychain-password`` and ``keychain-unlock`` (docs/protocol.md 11.6): the user's own profile only.
        ``keychain-unlock`` answers at once when no link is needed (steps 2-4 of 11.5)."""
        refused = store_policy.refusal(self.policy(), cmd.kind)  # docs/protocol.md 11.14
        if refused is not None:
            return refused
        if cmd.kind == "keychain_unlock":
            done = self.unlock_without_link(self.unlock_inspect())
            if done is not None:
                return json.loads(done)["note"]
        purpose = cmd.purpose or (UNLOCK_DEFAULT_PURPOSE if cmd.kind == "keychain_unlock"
                                  else "키체인 비밀번호를 직접 바꿉니다")
        spec, note = self.keychain_file_spec(cmd.kind, purpose=purpose, label=None, requester=requester)
        if spec is None:
            return str(note)
        failed = self._launch_in_background(spec)
        if failed is not None:
            return failed
        return KEYCHAIN_LINK_SENT_TEXT.format(file=keychain_file.name_for(spec.target_profile))

    def _vault_unlock_command(self, cmd, requester: dict) -> str:
        """``bitwarden-unlock`` and ``aside-unlock`` (docs/protocol.md 11.6): the tool's steps with a ``user``
        requester, on a thread that carries this command's context (profile scope, session platform) and gateway
        session, so the unlock is stored for this profile and owned by this conversation. The tool's ``note`` is
        posted to the conversation when it ends; the answer here comes at once."""
        from . import vault_unlock
        refused = store_policy.refusal(self.policy(), vault_unlock.AUDIT_KINDS[cmd.target][0],
                                       "금고를 열지 않았습니다")  # docs/protocol.md 11.14: answered at once
        if refused is not None:
            return refused
        name = VAULT_COMMAND_NAMES[cmd.target]
        purpose = cmd.purpose or vault_unlock.DEFAULT_PURPOSES[cmd.target]
        try:
            from agent.vault_backends import unlock as core_unlock
            session_id = core_unlock.get_current_session_id()
        except Exception:  # health: allow BLE001 - outside a Hermes install
            core_unlock, session_id = None, None
        context = contextvars.copy_context()

        def _bg() -> None:
            if core_unlock is not None:
                core_unlock.set_current_session_id(session_id)
            try:
                raw = vault_unlock.tool_vault_unlock(self, {"target": cmd.target, "purpose": purpose},
                                                     requester=requester)
                note = json.loads(raw).get("note") or ""
            except Exception as exc:  # health: allow BLE001 - the kind of error only
                log.warning("browser-credentials: %s command failed (%s)", cmd.action, type(exc).__name__)
                note = VAULT_COMMAND_FAILED_NOTE
            try:
                posted = self.ctx.post_message(VAULT_COMMAND_RESULT_TEXT.format(name=name, note=note))
            except Exception as exc:  # health: allow BLE001
                log.warning("browser-credentials: %s result could not be posted (%s)", cmd.action, type(exc).__name__)
            else:
                refused = _post_refusal(posted)
                if refused is not None:  # not sent again: the user still has the link message (docs 11.6)
                    log.warning("browser-credentials: %s result could not be posted (%s)", cmd.action, refused)

        threading.Thread(target=lambda: context.run(_bg), name=f"browser-credentials-{cmd.action}", daemon=True).start()
        return VAULT_COMMAND_STARTED_TEXT.format(name=name)

    def _launch_in_background(self, spec: RequestSpec, overwrite_stores: tuple = (),
                              aside_excluded: int = 0) -> Optional[str]:
        """A command's request: start it, show the link, and report its end on the link message from a thread.
        Returns the refusal text, or ``None`` once the link was sent."""
        try:
            handle, notifier, ref, card = self.launch(spec, overwrite_stores=overwrite_stores,
                                                      aside_excluded=aside_excluded)
        except TooManyActive:
            return "이미 열린 요청이 3개라 새 요청을 만들지 않았습니다."
        except (StartError, ProfileError) as exc:
            return _start_failure_text(exc)
        except NotifyError:
            return "이 대화에 링크를 보낼 수 없어 요청을 취소했습니다."

        def _bg() -> None:
            update, seen = self.link_updater(notifier, ref, card), [0]

            def notice() -> None:  # 7-7: the handle wakes the wait when a failed submit comes in
                seen[0] = self._notice_attempts(handle, seen[0], update)

            try:
                outcome = handle.wait(timeout=self.budget(spec.kind, handle), heartbeat=notice)
            except TimeoutError:
                outcome = handle.cancel()
            self.finish(handle, notifier, ref, card, outcome)

        threading.Thread(target=_bg, name=f"browser-credentials-{handle.request_id[:8]}", daemon=True).start()
        return None

    # -- browser_credentials_login ------------------------------------------------------------------------------
    def tool_login(self, args: dict, task_id: Optional[str] = None, **_kw) -> str:
        from . import login_flow, scope, usage
        page = (self._login_page or login_flow.ExecPage)(self.ctx, task_id)
        vault = login_flow.HermesVault(self.ctx, task_id)
        timing = {"clock": self.login_clock[0], "sleep": self.login_clock[1]} if self.login_clock else {}
        return login_flow.LoginFlow(self, page=page, vault=vault, **timing, gate=scope.Gate(self),
                                    exit_hooks=(lambda rec: usage.record_login_exit(self, rec),
                                                lambda rec: scope.notify_refused(self, rec))
                                    ).run(args if isinstance(args, dict) else {})

    # -- hook ------------------------------------------------------------------------------------------
    def vault_kind(self, handle: Any, task_id: Optional[str] = None) -> Optional[str]:
        """The kind of a saved item (``login``, ``payment``, ``address``) from Hermes' own ``browser_vault list``,
        or None when there is no handle, it is not listed (a locked manager lists nothing), or the list cannot be
        read. The list carries no secret values."""
        return self._item_kind(self.vault_item(handle, task_id))

    def vault_item(self, handle: Any, task_id: Optional[str] = None) -> Optional[dict]:
        """The saved item ``handle`` names in Hermes' own ``browser_vault list`` (no values), or None."""
        from . import usage
        return usage.find_item(self, handle, task_id)

    @staticmethod
    def _item_kind(item: Optional[dict]) -> Optional[str]:
        kind = (item or {}).get("kind")
        return kind if isinstance(kind, str) else None

    def pre_tool_call(self, tool_name: str = "", args: Optional[dict] = None, **_kw):
        from .read_guard import guard_tool_call  # contract 6-3: calls whose result would hold a stored value
        if (guarded := guard_tool_call(self, tool_name, args, **_kw)) is not None:
            return guarded
        if tool_name != "browser_vault" or not isinstance(args, dict):
            return None
        from . import usage
        policy = self.policy()
        blocked = store_policy.core_vault_block(policy, args)  # docs/protocol.md 11.14: before any setting
        if blocked is not None:  # one login_use line for a saved login's fill or code (seam 2), none for the rest
            usage.record_blocked(self, args, task_id=_kw.get("task_id"),
                                 reason=store_policy.core_block_reason(policy))
            return blocked
        action = str(args.get("action") or "")
        # Every core enter_code: with a handle but no authenticator key Hermes falls back to the same chat
        # prompt as without one. browser_credentials_enter_code reaches Hermes through ctx.dispatch_tool, which
        # does not run pre_tool_call, so it is not blocked here.
        if action == "enter_code":
            if self.setting(SETTING_CODE, True) is not False:
                usage.record_blocked(self, args, task_id=_kw.get("task_id"))  # a saved login's code only
                return {"action": "block", "message": BLOCK_CODE_MESSAGE}
        if action == "save_login" and self.setting(SETTING_SAVE_LOGIN, True) is not False:
            return {"action": "block", "message": BLOCK_SAVE_LOGIN_MESSAGE}
        # browser_credentials_login fills through ctx.dispatch_tool, which does not run pre_tool_call either.
        if action == "fill" and self.setting(SETTING_FILL, True) is not False:
            item = self.vault_item(args.get("handle"), _kw.get("task_id"))
            if self._item_kind(item) not in ("payment", "address"):
                usage.record_blocked(self, args, task_id=_kw.get("task_id"), item=item)
                return {"action": "block", "message": BLOCK_FILL_MESSAGE}
        blocks_off = (action == "fill" and self.setting(SETTING_FILL, True) is False) or \
            (action == "enter_code" and args.get("handle") and self.setting(SETTING_CODE, True) is False)
        if blocks_off:  # the block is off: the login's places still apply (docs/protocol.md 11.13)
            from . import scope
            stopped = scope.check_direct_fill(self, args, task_id=_kw.get("task_id"))
            if stopped is not None:
                return stopped
        # browser_credentials_unlock reaches Hermes through ctx.dispatch_tool too, so it is not blocked here.
        if action == "unlock" and args.get("backend") == "bitwarden" \
                and self.setting(SETTING_UNLOCK, True) is not False:
            return {"action": "block", "message": BLOCK_UNLOCK_MESSAGE}
        return None

    def post_tool_call(self, tool_name: str = "", args: Optional[dict] = None, **kw) -> None:
        from . import usage
        usage.post_tool_call(self, tool_name, args, **kw)


async def _ack_open_click(ack, body=None, action=None, **_kw) -> None:
    """The button only opens the URL in the user's browser; Slack still posts the click: ack it."""
    await ack()


SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
# Skills shipped with the plugin: (name, description). The agent sees them as "browser-credentials:<name>".
BUNDLED_SKILLS = (
    ("human-check", "Use when a login needs a code, approval or captcha. Ask."),
    ("saved-credentials", "Use when asked what is saved and where. List without values."),
    ("credential-save", "Use when the user gives or changes a login or key. Link."),
    ("vault-open-lock", "Use when a vault is locked or must be locked. Open or lock."),
    ("secrets-in-commands", "Use when a command needs a stored secret. Pass, never print."),
)


def _register_skills(ctx: Any) -> None:
    """Register the bundled skills; a core without ``register_skill`` or a missing file only logs a warning."""
    register_skill = getattr(ctx, "register_skill", None)
    if register_skill is None:
        log.warning("browser-credentials: this Hermes cannot register plugin skills; skipped %s",
                    ", ".join(name for name, _ in BUNDLED_SKILLS))
        return
    for name, description in BUNDLED_SKILLS:
        try:
            register_skill(name, SKILLS_DIR / name / "SKILL.md", description=description)
        except Exception:  # health: allow BLE001 - a skill must never stop the tools from loading
            log.warning("browser-credentials: skill %s not registered", name, exc_info=True)


COMMAND_ARGS_HINT = ("key <ENV_VAR> | login <https://사이트> | secret <keychain_item> | keychain-password | "
                     "keychain-unlock | bitwarden-unlock | aside-unlock | list [--store <이름>] [--site <호스트>] | "
                     "log [<사이트>] | scope [apply] | scope <사이트> allow|deny user|job <이름> [--login <번호>] | "
                     "scope <사이트> clear | approval <사이트> on|off | logout <사이트> [--confirm] | help")


def register(ctx: Any) -> BrowserCredentials:
    from . import otp_flow, vault_tools

    svc = BrowserCredentials(ctx)
    try:
        sweep_stale(svc.hermes_root())
    except Exception:  # health: allow BLE001 - a sweep failure must not block loading
        log.warning("browser-credentials: sweep_stale at load failed", exc_info=True)
    ctx.register_tool(name="browser_credentials_check", toolset=TOOLSET, schema=build_check_schema(svc.allow_list()),
                      handler=lambda args, **kw: svc.tool_check(args, **kw),
                      description="자격증명 저장 위치에 이미 값이 있는지 링크를 만들기 전에 확인", emoji="🔍")
    ctx.register_tool(name="browser_credentials_request", toolset=TOOLSET, schema=svc.request_schema(),
                      handler=lambda args, **kw: svc.tool_request(args, **kw),
                      description="자격증명을 일회용 보안 페이지로 받기", emoji="🔑")
    ctx.register_tool(name="browser_credentials_enter_code", toolset=TOOLSET, schema=ENTER_CODE_SCHEMA,
                      handler=lambda args, task_id=None, **kw: otp_flow.enter_code(svc, args, task_id=task_id),
                      description="로그인 일회용 코드를 일회용 보안 페이지로 받아 입력", emoji="🔢")
    ctx.register_tool(name="browser_credentials_unlock", toolset=TOOLSET, schema=vault_tools.UNLOCK_SCHEMA,
                      handler=lambda args, task_id=None, **kw: vault_tools.tool_unlock(svc, args, task_id=task_id),
                      description="이 프로필의 키체인, Bitwarden 또는 Aside 금고를 열기(필요하면 일회용 보안 페이지로 비밀번호를 받음)",
                      emoji="🔓")
    ctx.register_tool(name="browser_credentials_lock", toolset=TOOLSET, schema=vault_tools.LOCK_SCHEMA,
                      handler=lambda args, task_id=None, **kw: vault_tools.tool_lock(svc, args, task_id=task_id),
                      description="이 프로필의 키체인 또는 Bitwarden 금고를 잠그기", emoji="🔒")
    ctx.register_tool(name="browser_credentials_inventory", toolset=TOOLSET, schema=INVENTORY_SCHEMA,
                      handler=lambda args, **kw: svc.tool_inventory(args, **kw),
                      description="저장된 자격증명의 건수와 사이트를 값 없이 조회", emoji="📋")
    ctx.register_tool(name="browser_credentials_login", toolset=TOOLSET, schema=LOGIN_SCHEMA,
                      handler=lambda args, task_id=None, **kw: svc.tool_login(args, task_id=task_id),
                      description="저장된 로그인으로 지금 열린 사이트에 한 번에 로그인", emoji="🔐")
    from . import human_check  # contract 6-4
    ctx.register_tool(name="browser_credentials_human_check", toolset=TOOLSET, schema=human_check.SCHEMA,
                      handler=lambda args, task_id=None, **kw: human_check.handle(svc, args, task_id=task_id),
                      description=human_check.SHORT_DESCRIPTION, emoji="🙋")
    ctx.on_unload(lambda: human_check.sweep_captures(svc))
    ctx.register_command("browser-credentials", svc.command, description="자격증명을 일회용 보안 페이지로 등록",
                         args_hint=COMMAND_ARGS_HINT)
    ctx.register_hook("pre_tool_call", svc.pre_tool_call)
    ctx.register_hook("post_tool_call", svc.post_tool_call)
    from .redaction import Hooks as _MaskHooks  # contract 6-3: known stored values masked in every tool result
    ctx.register_hook("transform_terminal_output", (_mask_hooks := _MaskHooks(svc)).terminal_output)
    ctx.register_hook("transform_tool_result", _mask_hooks.tool_result)
    _register_skills(ctx)
    try:
        ctx.register_slack_action_handler(ACTION_ID, _ack_open_click)
    except Exception:  # health: allow BLE001 - older cores without Slack action hooks
        log.warning("browser-credentials: Slack action handler not registered", exc_info=True)
    ctx.on_unload(svc.cancel_all)
    return svc
