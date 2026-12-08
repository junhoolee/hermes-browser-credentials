"""Failed submits that leave a request open, and the ones that end it (docs/protocol.md 6.3, 11).

The server keeps one entry per failed submit (``attempt_entry``) for the end result, and tells the parent about
each failure that leaves the request open with one ``attempt_failed`` stdout line (``attempt_event``). A failure the
page cannot fix (``ends_request``) ends the request at once instead. No entry or line holds a value, its length, a
login id or a keychain account name: only reason words, store names and counts.
"""

from __future__ import annotations

from typing import Iterable, Optional

from .config import MAX_SUBMIT_ATTEMPTS, STORE_NAMES

# Store-side failure words (docs/protocol.md 10): the store cannot take the value right now and nothing on the page
# changes that. With no other usable store left, the request ends at once with the word as its end reason.
STORE_SIDE_WORDS = frozenset((
    "vault_locked", "vault_state_unknown", "aside_not_running", "aside_not_found", "no_vault_account",
    "unknown_vault", "aside_vault_disabled", "keychain_locked", "keychain_unavailable", "keychain_acl_denied",
    "keychain_create_failed", "bad_home", "env_not_writable", "bitwarden_locked", "bw_not_found"))
# The store-side words that say a store was locked after the link was made. A submit that met one ends the request
# even when another row of the request is usable: the user has to open the store first, then make a new request.
LOCK_WORDS = frozenset(("bitwarden_locked", "keychain_locked", "vault_locked"))
# keychain_password, keychain_unlock (docs/protocol.md 8.6): the keychain file changed since the link opened or is
# gone. The page already stops offering to send again; the request ends.
KEYCHAIN_FILE_END_WORDS = frozenset(("keychain_missing", "keychain_state_changed"))
ENDED_CODE = "store_failed"  # the page's answer when a submit ended the request this way (docs/protocol.md 3.4)


def ended_by_store(reason) -> bool:
    """Is ``reason`` the end reason of a request a store-side failure ended (docs/protocol.md 6.3)?"""
    return reason in STORE_SIDE_WORDS or reason in KEYCHAIN_FILE_END_WORDS


def store_words(failed: Iterable[dict], key: str) -> list[dict]:
    """``[{"store", "error"}]`` in store order from rows or unavailable entries (``key``: their word field)."""
    by = {}
    for r in failed:
        if isinstance(r, dict) and r.get("store") in STORE_NAMES and r["store"] not in by:
            word = r.get(key)
            by[r["store"]] = word if isinstance(word, str) else None
    return [{"store": s, "error": by[s]} for s in STORE_NAMES if s in by]


def ends_request(failed: list[dict], spec_rows: list, usable: dict) -> Optional[str]:
    """The end reason when this submit cannot be fixed on the page, else ``None``. ``failed``: ``[{"store",
    "error"}]`` of every store the submit turned on; ``spec_rows``: the request's rows; ``usable``: store name ->
    whether the create-time check found it usable. Ends when every turned-on store failed with a store-side word
    and either one of the words is a lock word (``LOCK_WORDS``; the end reason is the first lock word) or no other
    row of the request was usable (nothing to switch to)."""
    if not failed or not all(f.get("error") in STORE_SIDE_WORDS for f in failed):
        return None
    locked = next((f["error"] for f in failed if f["error"] in LOCK_WORDS), None)
    if locked is not None:
        return locked
    names = {f["store"] for f in failed}
    if any(r.get("store") not in names and usable.get(r.get("store")) is True for r in spec_rows or []):
        return None
    return failed[0]["error"]


def attempt_entry(n: int, code: str, stores: list[dict]) -> dict:
    """One entry of the end result's ``attempts``."""
    return {"attempt": n, "error_code": code, "stores": [dict(s) for s in stores]}


def attempt_event(entry: dict, failures: int) -> dict:
    """The ``attempt_failed`` line for the parent (docs/protocol.md 11): sent only while the request stays open."""
    return {"event": "attempt_failed", "attempt": entry["attempt"], "error_code": entry["error_code"],
            "stores": [dict(s) for s in entry["stores"]], "failures": failures,
            "left": max(0, MAX_SUBMIT_ATTEMPTS - failures), "retryable": True}
