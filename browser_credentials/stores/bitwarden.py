"""Store module ``bitwarden`` (contract 6-1 card 3): a login added to, or edited in, the Bitwarden vault Hermes uses.

Every step is one ``bw`` child (the ``bw`` and environment Hermes' own Bitwarden backend uses,
:func:`browser_credentials.vault_unlock.bw_path` and ``bw_env``) with the request's session key in that child's
``BW_SESSION`` only. The item goes to ``bw create item`` / ``bw edit item <id>`` as base64 JSON on standard input;
no value is ever an argument, and ``bw``'s own text is never copied (only its exit code and its JSON answer).

``save`` in order: ``bw status`` must say ``unlocked`` (its JSON ``status`` field only); ``bw sync``; ``bw list items
--search <host>``; the same login (a ``type`` 1 item whose trimmed username is the login id and one of whose
addresses, ``match`` not 5, normalizes to the origin) decides add (none), edit (one, when the server allowed an
overwrite), ``exists`` (one, not allowed) or ``ambiguous`` (two or more); less than ``WRITE_MARGIN_S`` before the
deadline stops with ``deadline``; the write; one more ``bw sync`` whose failure is only ``sync: "failed"``.

``request`` keys: ``origin``, ``label`` and, for a save, ``identifier_type``, ``identifier``, ``password``,
``otp_secret``, ``overwrite`` (the server's permission), ``session`` (the Bitwarden session key) and ``deadline``
(``time.monotonic()`` by which this store must be done).
"""

from __future__ import annotations

import base64
import json
import subprocess
import time
from typing import Any, Optional
from urllib.parse import urlsplit

from ..config import STORE_TIMEOUT_S
from .base import preflight_result

BW_CALL_TIMEOUT_S = 30.0  # each bw child
WRITE_MARGIN_S = 35.0  # the write (30 s) and 5 s to spare: less left before the deadline stops before writing
NEVER_MATCH = 5  # Bitwarden's URI match "Never": not a fill target (Hermes' backend skips it too)


def _bw() -> tuple:
    """``(bw path, environment)`` Hermes' Bitwarden backend uses, or ``(None, None)`` without ``bw``."""
    from .. import vault_unlock
    backend = vault_unlock._core_bitwarden()
    path = vault_unlock.bw_path(backend)
    if not path:
        return None, None
    return path, vault_unlock.bw_env(backend)


def _bw_call(bw_bin: str, args: list, env: dict, *, stdin: Optional[bytes] = None, timeout: float) -> tuple:
    """``(exit code, standard output)`` of one ``bw`` child. Its error text is dropped. Raises
    ``subprocess.TimeoutExpired`` past ``timeout``."""
    proc = subprocess.run([bw_bin, *args], env=env, input=stdin, stdin=None if stdin is not None else
                          subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False)
    return proc.returncode, proc.stdout or b""


def _host(origin) -> str:
    try:
        return (urlsplit(str(origin or "")).hostname or "").lower()
    except ValueError:
        return ""


def _same_login(item: Any, origin: str, identifier: str) -> bool:
    from agent.vault_store import normalize_origin
    if not isinstance(item, dict) or item.get("type") != 1 or not isinstance(item.get("login"), dict):
        return False
    login = item["login"]
    if str(login.get("username") or "").strip() != identifier:
        return False
    for uri in login.get("uris") or []:
        if not isinstance(uri, dict) or uri.get("match") == NEVER_MATCH:
            continue
        try:
            if normalize_origin(str(uri.get("uri") or "")) == origin:
                return True
        except Exception:  # health: allow BLE001 - an address Hermes cannot read is no match
            continue
    return False


def new_item(label: str, origin: str, identifier: str, password: str, otp: str) -> dict:
    """The item JSON of a new login (contract 6-1)."""
    return {"organizationId": None, "collectionIds": None, "folderId": None, "type": 1, "name": label,
            "notes": None, "favorite": False, "fields": [], "reprompt": 0,
            "login": {"uris": [{"match": None, "uri": origin}], "username": identifier, "password": password,
                      "totp": otp or None}}


def _encoded(item: dict) -> bytes:
    return base64.b64encode(json.dumps(item).encode("utf-8"))


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def preflight(request: dict) -> dict:
    """``bw`` is there. Calls nothing and writes nothing; the lock state is read by the save's first step (and by
    the check before the link), ``exists`` is never known here."""
    path, _env = _bw()
    return preflight_result(True) if path else preflight_result(False, "bw_not_found")


def _row(origin, **extra) -> dict:
    out = {"origin": origin, "item_id": None, "has_otp": None, "otp_kept": None, "sync": None}
    out.update(extra)
    return out


def save(request: dict) -> dict:
    origin, label = request.get("origin"), request.get("label")
    identifier = (request.get("identifier") or "").strip() if isinstance(request.get("identifier"), str) else ""
    password = request.get("password") if isinstance(request.get("password"), str) else ""
    otp = request.get("otp_secret") if isinstance(request.get("otp_secret"), str) else ""
    session = request.get("session") if isinstance(request.get("session"), str) else ""
    deadline = request.get("deadline")
    if not isinstance(deadline, (int, float)) or isinstance(deadline, bool):
        deadline = time.monotonic() + STORE_TIMEOUT_S["bitwarden"]
    host = _host(origin)
    env: dict = {}
    writing = False
    try:
        if not session:
            return _row(origin, saved=False, error="bitwarden_locked")
        bw_bin, base_env = _bw()
        if not bw_bin:
            return _row(origin, saved=False, error="bw_not_found")
        if not all(isinstance(x, str) and x for x in (label, origin, host, identifier, password)):
            return _row(origin, saved=False, error="internal_error")
        env = dict(base_env, BW_SESSION=session)

        def call(args, stdin=None):
            left = deadline - time.monotonic()
            return _bw_call(bw_bin, list(args) + ["--nointeraction"], env, stdin=stdin,
                            timeout=max(1.0, min(BW_CALL_TIMEOUT_S, left)))

        from .. import vault_unlock
        if vault_unlock.bw_status(bw_bin, env) != "unlocked":  # 1: the JSON status field only
            return _row(origin, saved=False, error="bitwarden_locked")
        if call(["sync"])[0] != 0:  # 2
            return _row(origin, saved=False, error="bitwarden_unreachable")
        rc, out = call(["list", "items", "--search", host])  # 3
        if rc != 0:
            return _row(origin, saved=False, error="bw_failed")
        listed = _json(out)
        if not isinstance(listed, list):
            return _row(origin, saved=False, error="unreadable_result")
        same = [i for i in listed if _same_login(i, origin, identifier)]
        if len(same) > 1:  # 4
            return _row(origin, saved=False, error="ambiguous")
        if same and request.get("overwrite") is not True:
            return _row(origin, saved=False, error="exists")
        if deadline - time.monotonic() < WRITE_MARGIN_S:  # 5
            return _row(origin, saved=False, error="deadline")
        otp_kept = False
        if same:  # 6: only the password, and the key when one was given
            old_id = str(same[0].get("id") or "")
            rc, out = call(["get", "item", old_id])
            item = _json(out) if rc == 0 else None
            if rc != 0:
                return _row(origin, saved=False, error="bw_failed")
            if not isinstance(item, dict) or not isinstance(item.get("login"), dict):
                return _row(origin, saved=False, error="unreadable_result")
            item["login"]["password"] = password
            if otp:
                item["login"]["totp"] = otp
            else:
                otp_kept = bool(item["login"].get("totp"))
            args = ["edit", "item", old_id]
        else:
            item = new_item(label, origin, identifier, password, otp)
            args = ["create", "item"]
        has_otp = bool(item["login"].get("totp"))
        data = _encoded(item)
        item = None
        writing = True
        rc, out = call(args, stdin=data)
        data = b""
        if rc != 0:
            return _row(origin, saved=False, error="bw_failed")
        answer = _json(out)
        new_id = answer.get("id") if isinstance(answer, dict) else None
        if not isinstance(new_id, str) or not new_id:
            return _row(origin, saved=None, error="unreadable_result")
        writing = False
        try:  # 7: a failed second sync is not a failed save
            synced = call(["sync"])[0] == 0
        except subprocess.TimeoutExpired:
            synced = False
        return _row(origin, saved=True, replaced=bool(same), error=None, item_id=f"bw:{new_id}", has_otp=has_otp,
                    otp_kept=otp_kept, sync="ok" if synced else "failed")
    except subprocess.TimeoutExpired:
        return _row(origin, saved=None if writing else False, error="bw_timeout")
    except Exception:  # health: allow BLE001 - the reason word only; whether a write started is not known
        return _row(origin, saved=None, error="internal_error")
    finally:
        password = otp = session = identifier = ""
        env.clear()
