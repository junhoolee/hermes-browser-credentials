"""Requirement 7-1 to 7-5 (docs/protocol.md 11.2): read the Aside vault accounts a login request may save to before
its link is made, and open a locked one once with the allow-list keychain value (the save's own step 1).

Runs in the plugin, before any server starts, outside the storage process's 10 s check limit; it waits for the
vault-screen file lock like every vault-screen job (``aside.exclusive``, ``aside.LOCK_WAIT_S``). The keychain value
goes only to ``aside repl``'s standard input (``aside.ensure_unlocked``) and is dropped at once.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, Optional

from . import aside
from .spec import RequestSpec

# The tool's ``error_code`` when no account is open (7-3).
LOCKED, UNKNOWN, NOT_RUNNING, BUSY = "aside_vault_locked", "aside_vault_state_unknown", "aside_not_running", "aside_busy"


@dataclasses.dataclass(frozen=True)
class Checked:
    """``spec``: the request to start (only the open accounts left), or ``None`` when no link is made.
    ``code``: the refusal word; ``vaults``: ``[{"id", "state"}]`` of the accounts read (8-hex ids only);
    ``excluded``: how many accounts were left out."""
    spec: Optional[RequestSpec]
    code: Optional[str] = None
    vaults: tuple = ()
    excluded: int = 0


def wanted(spec: Any) -> bool:
    """7-1, 7-6: a login whose Aside vault row starts turned on (the agent's choice, or fixed by the setting)."""
    if spec.kind != "login" or spec.aside is None:
        return False
    return any(r.get("store") == "aside_vault" and r.get("selected") is True for r in spec.stores or [])


def lock_path(spec) -> Path:
    """The same vault-screen lock file the save uses (storage.naming_fields)."""
    return Path(spec.hermes_root) / "secure-input" / "aside.lock"


def _reader(item: Optional[dict]):
    if not item:
        return None
    from .vault_unlock import _read_listed_item

    def read(_vault) -> Optional[str]:
        return _read_listed_item(item)
    return read


def check(spec, *, only: Optional[str] = None) -> Checked:
    """Read (and once try to open) the accounts of ``spec``: ``only`` (the account the agent named) or every
    account the page may offer. Nothing is checked when :func:`wanted` says no."""
    if not wanted(spec):
        return Checked(spec)
    choices = list(spec.aside.get("choices") or [])
    ids = [only] if only is not None else [c["id"] for c in choices]
    if not aside.app_running():  # no vault screen is opened without the app (it would start it)
        return Checked(None, NOT_RUNNING)
    try:
        known = {v.id: v for v in aside.list_vaults()}
    except Exception:  # health: allow BLE001 - unreadable files: no account can be read
        known = {}
    items = spec.aside_keychain or {}
    states = []
    for vid in ids:
        vault = known.get(vid)
        if vault is None:
            states.append({"id": vid, "state": "unknown"})
            continue
        try:
            state = aside.ensure_unlocked(vault, lock_path=lock_path(spec), keychain_value=_reader(items.get(vid)))
        except aside.AsideBusy:
            return Checked(None, BUSY, tuple(states))
        states.append({"id": vid, "state": state if state in ("locked", "unlocked") else "unknown"})
    open_ids = [s["id"] for s in states if s["state"] == "unlocked"]
    if not open_ids:
        code = LOCKED if any(s["state"] == "locked" for s in states) else UNKNOWN
        return Checked(None, code, tuple(states))
    if only is not None or len(open_ids) == len(choices):
        return Checked(spec, None, tuple(states))
    kept = [c for c in choices if c["id"] in open_ids]
    selected = spec.aside.get("selected")
    aside_field = {"choices": kept,
                   "selected": kept[0]["id"] if len(kept) == 1 else (selected if selected in open_ids else None)}
    keychain = {k: v for k, v in items.items() if k in open_ids} or None
    return Checked(dataclasses.replace(spec, aside=aside_field, aside_keychain=keychain), None, tuple(states),
                   len(choices) - len(kept))
