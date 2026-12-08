"""The Bitwarden row of a login request before its link is made (contract 6-1 card 3).

- :func:`offer`: whether the page offers the ``bitwarden`` row. Hermes' Bitwarden backend must be on (setting
  ``vault.bitwarden.enabled`` not false) and ``bw`` there; then the row is offered while Hermes holds a Bitwarden
  session key for this profile, or when the agent named the store (the check below then decides).
- :func:`check`: runs where the Aside vault's check runs, before any server. A login whose Bitwarden row starts on
  (the agent named it, or the setting ``enabled_stores`` leaves only that store) is refused with
  ``bitwarden_backend_off``, ``bw_not_found`` or ``bitwarden_locked`` (no session key) and a ``note`` sentence.
- :func:`start_kwargs`: the session key read once when the request is made, for the server's config line only.
- :func:`check_row`: the check tool's ``bitwarden`` row: how many logins Hermes' Bitwarden backend lists for the
  site, never a login id or an item id.

No ``bw`` is called without a session key.
"""

from __future__ import annotations

from typing import Any, Optional

LOCKED, NOT_FOUND, BACKEND_OFF = "bitwarden_locked", "bw_not_found", "bitwarden_backend_off"
NOTES = {
    LOCKED: ("Bitwarden 금고가 잠겨 있어 링크를 만들지 않았습니다. `browser_credentials_unlock`을 `target` "
             "`bitwarden`으로 불러 금고를 연 뒤 다시 요청하세요."),
    NOT_FOUND: ("이 장비에서 Bitwarden 명령(bw)을 찾지 못해 링크를 만들지 않았습니다. stores에서 bitwarden을 빼고 "
                "다시 요청하거나, 사용자에게 bw 설치를 부탁하세요."),
    BACKEND_OFF: ("Hermes 설정에서 Bitwarden이 꺼져 있어(vault.bitwarden.enabled) 링크를 만들지 않았습니다. stores에서 "
                  "bitwarden을 빼고 다시 요청하세요."),
}


# The tool note of a login saved to Bitwarden: the handle Hermes' Bitwarden backend lists it under.
SAVED_NOTE = ("Bitwarden 금고에 로그인 항목으로 저장했습니다. 로그인할 때는 browser_credentials_login handle={handle} 를 "
              "쓰세요(Bitwarden 금고가 열려 있어야 합니다).")


def backend_off() -> bool:
    """Hermes' setting ``vault.bitwarden.enabled`` is false, or Hermes cannot be read."""
    try:
        from hermes_cli.config import load_config_readonly
        section = ((load_config_readonly() or {}).get("vault") or {}).get("bitwarden") or {}
    except Exception:  # health: allow BLE001 - outside a Hermes install
        return True
    return isinstance(section, dict) and section.get("enabled") is False


def _bw() -> Optional[str]:
    from . import vault_unlock
    return vault_unlock.bw_path(vault_unlock._core_bitwarden())


def session_token() -> Optional[str]:
    """Hermes' Bitwarden session key of this profile (``None``: locked). Refreshes Hermes' idle timer."""
    try:
        from agent.vault_backends.unlock import get_session_token
        token = get_session_token("bitwarden")
    except Exception:  # health: allow BLE001 - outside a Hermes install
        return None
    return token if isinstance(token, str) and token else None


def refusal() -> Optional[str]:
    """The refusal word for a login that starts with the Bitwarden row on, or ``None`` when it can go ahead."""
    if backend_off():
        return BACKEND_OFF
    if not _bw():
        return NOT_FOUND
    if session_token() is None:
        return LOCKED
    return None


def offer(named: bool) -> bool:
    """Does the page offer the ``bitwarden`` row (the profile's setting allows the store)? ``named``: the agent put
    it in ``stores`` or the setting leaves only that store; such a row is offered and :func:`check` decides."""
    if named:
        return True
    return refusal() is None


def wanted(spec: Any) -> bool:
    """A login whose Bitwarden row starts turned on."""
    return spec.kind == "login" and any(r.get("store") == "bitwarden" and r.get("selected") is True
                                        for r in spec.stores or [])


def check(spec: Any) -> Optional[str]:
    """The refusal word before the link (``None``: go ahead)."""
    return refusal() if wanted(spec) else None


def start_kwargs(spec: Any) -> dict:
    """``{"bitwarden_session": <key>}`` for a request whose page offers the Bitwarden row, else ``{}``."""
    if getattr(spec, "kind", None) != "login" or getattr(spec, "bitwarden", False) is not True:
        return {}
    token = session_token()
    return {"bitwarden_session": token} if token else {}


def check_row(origin: Optional[str]) -> dict:
    """The check tool's row: ``{"store": "bitwarden", "available", "reason", "exists", "count"}``. ``count``: the
    logins Hermes' Bitwarden backend lists whose site is ``origin`` (``None`` when not known)."""
    out = {"store": "bitwarden", "available": False, "reason": None, "exists": None, "count": None}
    why = refusal()
    if why is not None:
        return dict(out, reason=why)
    try:
        from agent.vault_backends.bitwarden import BitwardenLoginBackend
        from . import vault_unlock
        backend = vault_unlock._core_bitwarden() or BitwardenLoginBackend()
        items = backend.list_items()
        count = sum(1 for m in items if origin in (getattr(m, "allowed_origins", None) or (m.origin,)))
    except Exception:  # health: allow BLE001 - the reason word only
        return dict(out, reason="bitwarden_unreachable")
    return dict(out, available=True, exists=count > 0, count=count)


def check_rows(rows: list, spec: Any) -> tuple:
    """``(rows, line)`` for the check tool: ``line`` is :func:`check_row` (the tool's ``bitwarden`` line, also when
    the page would not offer the row: locked, no ``bw``); the offered ``bitwarden`` row of ``rows`` gets its fields."""
    line = check_row(spec.origin)
    out = [dict(r, **line, unavailable_reason=line["reason"]) if r.get("store") == "bitwarden" else r for r in rows]
    return out, line
