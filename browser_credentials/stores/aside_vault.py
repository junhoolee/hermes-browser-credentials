"""Store module ``aside_vault`` (docs/protocol.md 9.4): a login added to, or edited in, one Aside vault account.

The work happens on Aside's vault screen through ``aside repl`` (:mod:`browser_credentials.aside`): the vault is checked
and, when locked, opened once with the keychain value of the setting ``aside_password_keychain_item`` (no link from
here); one ``save`` statement opens, by address, the edit form of each of the host's items (their ids come from the
vault account's index file, not from the screen) to look for the same login id, then adds the login or edits its
password. A vault screen whose structure is not the expected one ends the save with ``screen_changed`` before
anything is typed. Whether it was saved is read from the vault account's audit log only, because Aside
may still finish a statement after the CLI was ended. Every file the operation left in the browser cache under the
``127.0.0.1`` ``/trpc/passwordManager.*`` address, or holding a new value, is removed afterwards.

``request`` keys: ``origin``, ``label``, ``aside_vault`` (the 8-hex vault id), ``lock_path``, ``aside_keychain``
(``{"service", "account"}`` of the allow-list item, or ``None``) and, for a save, ``identifier``, ``password``,
``otp_secret`` and ``overwrite`` (the server allows an edit of the same id).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from .. import aside
from .base import preflight_result

log = logging.getLogger("browser_credentials")

AUDIT_WAIT_S = 30.0  # after the statement ends (or passes its limit): how long the audit log is read again
RECOVER_WAIT_S = 3.0  # the floor of the server's late read when the storage process gave no row (docs/protocol.md 6.3)
POLL_S = 0.25
DEADLINE_MARGIN_S = 5.0  # the statement checks its own deadline before Save, this much before its limit
STOP_WORDS = {"exists": "exists", "ambiguous": "ambiguous", "not_unlocked": "vault_locked", "deadline": "deadline",
              "screen_changed": "screen_changed"}


def keychain_value(item: dict) -> Optional[str]:
    """The Aside password from the allow-list keychain item (docs/protocol.md 1.4); ``None`` when not readable."""
    from ..vault_unlock import _read_listed_item
    return _read_listed_item(item)


def _host(origin) -> str:
    try:
        return (urlsplit(str(origin or "")).hostname or "").lower()
    except ValueError:
        return ""


def _vault(vault_id) -> tuple:
    """``(Vault | None, reason)`` for ``vault_id`` among the connected vault accounts. Opens no vault screen."""
    bin_path = aside.aside_bin()
    if not bin_path:
        return None, "aside_not_found"
    vaults = aside.list_vaults(bin_path)
    if not vaults:
        return None, "no_vault_account"
    if vault_id is not None:
        found = next((v for v in vaults if v.id == vault_id), None)
        if found is None:
            return None, "unknown_vault"
        return found, None
    return vaults[0], None


def preflight(request: dict) -> dict:
    """The Aside executable, a connected vault account (the chosen one, when ``aside_vault`` is set) and a running
    Aside app. Writes nothing and opens no vault screen; ``exists`` is never known here."""
    vault, why = _vault(request.get("aside_vault"))
    if vault is None:
        return preflight_result(False, why)
    if not aside.app_running():
        return preflight_result(False, "aside_not_running")
    return preflight_result(True)


def _row(vault, **extra) -> dict:
    out = {"vault": vault.id if vault is not None else None,
           "profiles": list(vault.profiles) if vault is not None else None,
           "otp_saved": None, "cache_cleaned": None, "residue": None, "unlocked_via": None}
    out.update(extra)
    return out


def _all_vaults():
    try:
        return aside.list_vaults()
    except Exception:  # health: allow BLE001 - only the wrong-vault check
        return []


def _match(events: list, *, label: str, host_ids: Optional[set]) -> Optional[str]:
    """``add`` / ``edit`` when ``events`` hold this save; ``ambiguous`` when edits of several host items."""
    if any(e["type"] == "item_created" and e["itemTitle"] == label for e in events):
        return "add"
    updated = {e["itemId"] for e in events if e["type"] == "item_updated" and host_ids and e["itemId"] in host_ids}
    if len(updated) == 1:
        return "edit"
    return "ambiguous" if updated else None


def _find(vault, since_ms: int, label: str, host: str, host_ids: Optional[set]) -> tuple:
    """``(where, action)``: ``where`` is ``"vault"``, ``"other"`` (another vault account's log) or ``None``."""
    got = _match(aside.audit_events(vault, since_ms), label=label, host_ids=host_ids)
    if got is not None:
        return "vault", got
    for other in _all_vaults():
        if other.id == vault.id:
            continue
        if _match(aside.audit_events(other, since_ms), label=label, host_ids=aside.host_item_ids(other, host)):
            return "other", None
    return None, None


def _wait_for_log(vault, since_ms: int, label: str, host: str, host_ids: Optional[set], wait_s: float) -> tuple:
    deadline = time.monotonic() + wait_s
    while True:
        where, action = _find(vault, since_ms, label, host, host_ids)
        if where is not None or time.monotonic() >= deadline:
            return where, action
        time.sleep(POLL_S)


def _decide(where, action) -> dict:
    if where == "other":
        return {"saved": None, "error": "wrong_vault"}
    if where == "vault" and action in ("add", "edit"):
        return {"saved": True, "replaced": action == "edit", "error": None}
    return {"saved": None, "error": "unknown"}


def _finish(vault, start: float, values: tuple, out: dict) -> dict:
    cleaned = aside.clean_cache(vault.profile_paths, start, values=values)
    out["cache_cleaned"] = cleaned["cache_cleaned"]
    out["residue"] = aside.session_residue(vault.profile_paths, start, values)
    return out


def save(request: dict) -> dict:
    start = time.time()
    start_ms = int(start * 1000)
    label, origin = request.get("label"), request.get("origin")
    host = _host(origin)
    password, otp = request.get("password") or "", request.get("otp_secret") or ""
    identifier = (request.get("identifier") or "").strip()
    values = tuple(x for x in (password, otp) if x)
    vault, why = _vault(request.get("aside_vault"))
    if vault is None:
        return _row(None, saved=False, error=why)
    if not all(isinstance(x, str) and x for x in (label, origin, host, identifier, password)):
        return _row(vault, saved=False, error="internal_error")
    lock = Path(request.get("lock_path") or (Path.home() / ".hermes" / "secure-input" / "aside.lock"))
    item = request.get("aside_keychain") if isinstance(request.get("aside_keychain"), dict) else None
    via = None  # "keychain" once step 1 opened the vault with the keychain value (the save's audit line)
    try:
        with aside.exclusive(lock):
            state = aside._operation(vault, "state")["state"]
            if state == "locked" and item is not None:
                value = keychain_value(item)
                if value:
                    try:
                        state = aside._operation(vault, "unlock", value)["state"]
                    finally:
                        value = None
                    if state == "unlocked":
                        via = "keychain"
            if state == "locked":
                return _row(vault, saved=False, error="vault_locked")
            if state != "unlocked":
                return _row(vault, saved=False, error="vault_state_unknown")
            host_ids = aside.host_item_ids(vault, host)
            line = aside.build_statement(
                "save", args={"label": label, "origin": origin, "host": host, "identifier": identifier,
                              "password": password, "otp": otp},
                candidates=None if host_ids is None else aside.route_ids(vault, sorted(host_ids)),
                overwrite=request.get("overwrite") is True,
                deadline_ms=int((aside.STATEMENT_TIMEOUT_S - DEADLINE_MARGIN_S) * 1000))
            try:
                got = aside.run_statement(vault.cli_account, line)
            finally:
                line = ""
                # The statement's cache files (the new value, and on an edit the item's old password) go now, not
                # after the audit-log wait; _finish sweeps once more for late service-worker writes.
                aside.clean_cache(vault.profile_paths, start, values=values)
            marks = got["marks"]
            stop = (marks.get("STOP") or [None])[-1]
            otp_mark = (marks.get("OTP") or [None])[-1]
            where, action = _wait_for_log(vault, start_ms, label, host, host_ids, 0.0 if stop else AUDIT_WAIT_S)
            if where is None and stop is not None:
                out = _row(vault, saved=False, error=STOP_WORDS.get(stop, "internal_error"), unlocked_via=via)
            else:
                out = _row(vault, unlocked_via=via, **_decide(where, action))
                if action == "edit":
                    out["otp_saved"] = False if otp else None
                elif otp:
                    out["otp_saved"] = otp_mark == "saved"
            return _finish(vault, start, values, out)
    except aside.AsideBusy:
        return _row(vault, saved=False, error="busy")
    finally:
        password = otp = identifier = ""
        values = ()


def recover_wait_s(since: float) -> float:
    """How long the server's late read waits: until the statement limit plus ``AUDIT_WAIT_S`` after ``since``
    (Aside may still save after ``aside repl`` was stopped), at most ``AUDIT_WAIT_S`` and at least
    ``RECOVER_WAIT_S``. A storage process that died early waits the full audit wait; one that ran into its own
    limit (long after the statement limit) only the floor, which keeps the parent's margin."""
    left = since + aside.STATEMENT_TIMEOUT_S + AUDIT_WAIT_S - time.time()
    return max(RECOVER_WAIT_S, min(AUDIT_WAIT_S, left))


def recover(request: dict, since: float) -> dict:
    """The server's own verdict when the storage process gave no ``aside_vault`` row (docs/protocol.md 6.3): the
    audit-log rule for ``recover_wait_s(since)`` more, then the cache clean-up. ``since``: when the save started."""
    since_ms = int(since * 1000)
    host = _host(request.get("origin"))
    values = tuple(x for x in (request.get("password") or "", request.get("otp_secret") or "") if x)
    vault, why = _vault(request.get("aside_vault"))
    if vault is None:
        return _row(None, saved=None, error="unknown")
    try:
        where, action = _wait_for_log(vault, since_ms, request.get("label"), host, aside.host_item_ids(vault, host),
                                      recover_wait_s(since))
        out = _row(vault, **_decide(where, action))
        return _finish(vault, since, values, out)
    finally:
        values = ()
