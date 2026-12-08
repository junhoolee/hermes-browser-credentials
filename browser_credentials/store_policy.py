"""The setting ``enabled_stores``: which stores this profile uses (docs/protocol.md 1.4, 11.14).

One function judges the setting (:func:`read_policy`); every entry point of the plugin reads it again on every
request, so an edited setting counts from the next request without a restart. A wrong setting is closed: it allows
nothing (unlike the other settings, which fall back to their default).
"""

from __future__ import annotations

from typing import Any, NamedTuple, Optional

from .config import STORE_NAMES

SETTING = "enabled_stores"
# The core's password-manager login sources when the core cannot be imported (docs/protocol.md 11.14).
KNOWN_APPS = ("onepassword", "bitwarden", "browser")


class Policy(NamedTuple):
    """``state``: ``unset`` (no setting: everything as before), ``ok`` (``names`` is the set of stores) or
    ``error`` (``reason`` is ``not_a_list``, ``empty`` or ``unknown_name``; nothing is allowed)."""
    state: str
    names: Optional[frozenset]
    reason: Optional[str]


def app_names() -> tuple:
    """The password-manager names the core knows: its external login sources (``external_backend_classes``), its
    real-browser source ``browser``, and the login sources other plugins registered. :data:`KNOWN_APPS` when the
    core cannot be imported."""
    try:
        from agent.vault_backends.base import external_backend_classes
        names = [str(cls.name) for cls in external_backend_classes()] + ["browser"]
    except Exception:  # health: allow BLE001 - outside a Hermes install
        return KNOWN_APPS
    try:
        from agent import vault_backend_registry
        names += [str(n) for n in vault_backend_registry._registry.merged()]
    except Exception:  # health: allow BLE001 - a core without plugin login sources
        pass
    return tuple(dict.fromkeys(names))


def read_policy(raw: Any) -> Policy:
    """The setting's value as a :class:`Policy` (``None``: not set)."""
    if raw is None:
        return Policy("unset", None, None)
    if not isinstance(raw, (list, tuple)):
        return Policy("error", None, "not_a_list")
    if not raw:
        return Policy("error", None, "empty")
    known = set(STORE_NAMES) | set(app_names())
    if not all(isinstance(n, str) and n in known for n in raw):
        return Policy("error", None, "unknown_name")
    return Policy("ok", frozenset(raw), None)


def allows(policy: Policy, name: str) -> bool:
    """May this profile use the store ``name``?"""
    if policy.state == "unset":
        return True
    return policy.state == "ok" and name in policy.names


def plugin_stores(policy: Policy) -> Optional[list]:
    """The setting cut to this plugin's stores in page order (``RequestSpec.enabled_stores``); ``None`` when
    unset, ``[]`` when wrong."""
    if policy.state == "unset":
        return None
    return [s for s in STORE_NAMES if allows(policy, s)]


def core_login_enabled(policy: Policy) -> bool:
    """Does this profile use a store of the core's logins: ``hermes_vault`` or a password-manager app?"""
    if policy.state == "unset":
        return True
    return policy.state == "ok" and ("hermes_vault" in policy.names or bool(policy.names & set(app_names())))


# The stores a kind without stores of its own works on (docs/protocol.md 11.14); otp_code: the core's logins.
KIND_NEEDS = {"keychain_password": ("keychain",), "keychain_unlock": ("keychain",),
              "bitwarden_unlock": ("bitwarden",), "aside_unlock": ("aside_vault",)}


def kind_enabled(policy: Policy, kind: str) -> bool:
    """Is a request of ``kind`` on in this profile: one of its stores (or, for a kind without stores, one of the
    stores it works on, :data:`KIND_NEEDS`) is in the setting."""
    from .config import KIND_STORES
    if policy.state == "unset":
        return True
    if policy.state != "ok":
        return False
    if KIND_STORES.get(kind):
        return any(allows(policy, s) for s in KIND_STORES[kind])
    if kind == "otp_code":
        return core_login_enabled(policy)
    return any(allows(policy, s) for s in KIND_NEEDS.get(kind, ()))


# --- the sentences (Slack and the agent read them; names in backticks, docs/protocol.md 11.14) -------------------

REASONS_KO = {"not_a_list": "목록이 아님", "empty": "빈 목록", "unknown_name": "모르는 이름이 있음"}
KIND_KO = {"api_key": "API 키", "login": "로그인", "secret": "키체인 비밀", "otp_code": "일회용 코드",
           "keychain_password": "키체인 비밀번호 바꾸기", "keychain_unlock": "키체인 열기",
           "bitwarden_unlock": "Bitwarden 열기", "aside_unlock": "Aside 금고 열기", "inventory": "목록 조회"}
CONFIG_ERROR_TEXT = ("설정 오류: 이 프로필의 플러그인 설정 `enabled_stores`가 맞지 않아({reason}) {action}. 이 설정은 "
                     "틀리면 모두 허용하지 않고 모두 막습니다. 쓸 수 있는 값은 `hermes_vault`, `aside_vault`, `env`, "
                     "`keychain`과 본체에 연결한 비밀번호 관리 앱 이름(예: `bitwarden`)의 목록입니다.")
DISABLED_TEXT = ("{what} 요청은 이 프로필에서 꺼져 있습니다. 쓰는 저장 위치가 이 프로필의 설정 `enabled_stores`에 없어 "
                 "{action}. 이 프로필이 쓰는 저장 위치: {stores}.")
OUTSIDE_TEXT = ("요청이 지정한 저장 위치 {named}는 이 프로필에서 쓰지 않아 요청을 만들지 않았습니다. "
                "이 프로필이 쓰는 저장 위치: {stores}(설정 `enabled_stores`).")
NO_ASIDE_TEXT = ("이 프로필은 로그인을 Aside 금고에만 저장하는데 이 장비에서 Aside 금고를 쓸 수 없어(사유 `{why}`) "
                 "요청을 만들지 않았습니다. 다른 저장 위치에 대신 저장하지 않습니다. 이 프로필이 쓰는 저장 위치: {stores}.")
NOT_MADE = "요청을 만들지 않았습니다"


def stores_text(policy: Policy) -> str:
    """This profile's stores, each in backticks, the plugin's first in page order."""
    if policy.state != "ok":
        return "없음"
    names = [s for s in STORE_NAMES if s in policy.names] + sorted(n for n in policy.names if n not in STORE_NAMES)
    return ", ".join(f"`{n}`" for n in names)


def names_text(names) -> str:
    return ", ".join(f"`{n}`" for n in names)


def config_error_text(policy: Policy, action: str = NOT_MADE) -> str:
    return CONFIG_ERROR_TEXT.format(reason=REASONS_KO.get(policy.reason or "", "알 수 없음"), action=action)


def refusal(policy: Policy, kind: str, action: str = NOT_MADE) -> Optional[str]:
    """The answer when a request of ``kind`` may not run in this profile (a wrong setting, or the kind is off);
    ``None`` when it may."""
    if policy.state == "error":
        return config_error_text(policy, action)
    if kind_enabled(policy, kind):
        return None
    return DISABLED_TEXT.format(what=KIND_KO.get(kind, kind), action=action, stores=stores_text(policy))


def outside_text(policy: Policy, named) -> str:
    return OUTSIDE_TEXT.format(named=names_text(named), stores=stores_text(policy))


def no_aside_text(policy: Policy, why: str) -> str:
    return NO_ASIDE_TEXT.format(why=why, stores=stores_text(policy))


# --- the core's browser_vault (pre_tool_call, docs/protocol.md 11.14) --------------------------------------------------

CORE_LOGIN_ACTIONS = ("list", "fill", "save_login", "enter_code")
# Every block message starts with "browser-credentials:": the usage log's post_tool_call skips this plugin's own blocks.
BLOCK_PREFIX = "browser-credentials: "
CORE_BLOCK_TEXT = ("이 프로필은 Hermes가 저장한 로그인을 쓰지 않습니다(설정 `enabled_stores`: {stores}). "
                   "`browser_vault`의 `{action}` 동작은 막혀 있습니다. 로그인이 필요하면 Aside 브라우저로 "
                   "로그인하세요. Aside 금고에 저장된 로그인은 Aside 브라우저가 채웁니다.")
APP_LEFT_TEXT = ("이 프로필은 Hermes vault를 쓰지 않습니다(설정 `enabled_stores`: {stores}). `browser_vault`의 "
                 "`{action}` 동작은 막혀 있습니다. 저장된 로그인으로 로그인하려면 `browser_credentials_login`(사이트만 줘도 "
                 "됩니다)을, 일회용 코드는 `browser_credentials_enter_code`를 부르세요. 무엇이 저장돼 있는지는 "
                 "`browser_credentials_inventory`로 봅니다.")


def core_vault_block(policy: Policy, args: Any) -> Optional[dict]:
    """``pre_tool_call``'s answer to the agent's ``browser_vault`` call ``args``: block ``list``, ``fill``,
    ``save_login`` and ``enter_code`` when ``hermes_vault`` is not in the setting (a password-manager app may
    remain: the plugin's hook cannot tell which store the core would use), or when the setting is wrong; ``None``
    otherwise. Runs whatever the ``intercept_core_*`` settings say (docs/protocol.md 11.14)."""
    action = str((args or {}).get("action") or "") if isinstance(args, dict) else ""
    if action not in CORE_LOGIN_ACTIONS:
        return None
    if policy.state == "error":
        return {"action": "block", "message": BLOCK_PREFIX + config_error_text(
            policy, f"`browser_vault`의 `{action}` 동작을 막았습니다")}
    if allows(policy, "hermes_vault"):
        return None
    text = APP_LEFT_TEXT if core_login_enabled(policy) else CORE_BLOCK_TEXT
    return {"action": "block", "message": BLOCK_PREFIX + text.format(stores=stores_text(policy), action=action)}


def core_block_reason(policy: Policy) -> str:
    """The ``login_use`` reason of a call :func:`core_vault_block` blocked."""
    return "config_error" if policy.state == "error" else "store_disabled"
