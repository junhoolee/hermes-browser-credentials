"""Append-only audit log (docs/protocol.md 10.4).

``<target profile home>/logs/secure-input.jsonl``, mode 0600, one JSON object per line.
Never written: credential values or their length, login identifiers, the path token, sid,
keys, ciphertext.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .config import KEYCHAIN_FILE_KINDS
from .profiles import ProfileError, resolve_profile_home
from .spec import RequestSpec
from .stores.keychain_file import name_for as keychain_file_name

EVENTS = ("created", "opened", "submitted", "saving", "saved", "delivered", "expired", "cancelled",
          "failed", "cleanup", "vault_unlock", "inventory", "login_use", "scope_change",
          "session_logout")
AUDIT_FIELDS = ("ts", "event", "request_id", "path_fp", "requester", "purpose", "kind", "label",
                "target_profile", "storage", "stores", "detail")


def path_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:8]


def storage_descriptor(spec: RequestSpec) -> dict:
    if spec.kind == "macos_login_password":
        return {"type": "native_window"}
    if spec.kind == "api_key":
        return {"type": "env", "env_var": spec.env_var}
    if spec.kind == "login":
        return {"type": "vault", "origin": spec.origin}
    if spec.kind == "secret":
        kc = spec.keychain or {}
        return {"type": "keychain", "service": kc.get("service"), "account": kc.get("account")}
    if spec.kind in KEYCHAIN_FILE_KINDS:  # docs/protocol.md 12: the profile's keychain file, never a password
        return {"type": "keychain_file", "keychain_file": keychain_file_name(spec.target_profile)}
    if spec.kind == "bitwarden_unlock":  # docs/protocol.md 12: never the password
        return {"type": "bitwarden"}
    if spec.kind == "aside_unlock":  # docs/protocol.md 12: never the password or the vault account's e-mail
        return {"type": "aside"}
    return {"type": "browser_page", "site": spec.site}


def stores_descriptor(spec: RequestSpec) -> list[dict]:
    """Plan 5.6: the stores the request preselected (with the agent's reason) and each store's naming field:
    the variable name, the site address, or the keychain service and account. Never a value."""
    out = []
    kc = spec.keychain or {}
    for row in spec.stores or []:
        d = {k: row[k] for k in ("store", "selected", "by", "reason", "needed")}
        if row["store"] == "env":
            d["env_var"] = spec.env_var
        elif row["store"] == "hermes_vault":
            d["origin"] = spec.origin
        else:
            d.update(service=kc.get("service"), account=kc.get("account"))
        out.append(d)
    return out


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    finally:
        os.close(fd)


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def write_unbound(hermes_root: str, profile: str, event: str, *, request_id: Optional[str], requester: dict,
                  purpose: Optional[str], kind: str, label: Optional[str], storage: dict, detail: dict,
                  now: Optional[Callable[[], datetime]] = None) -> bool:
    """One line that belongs to no request of this server (docs/protocol.md 12, ``vault_unlock``): the same
    :data:`AUDIT_FIELDS`, ``path_fp`` null and ``stores`` empty, in ``profile``'s log. ``request_id`` is the link's
    request when there was one. Returns False on I/O failure; never raises."""
    assert event in EVENTS, event
    record = {
        "ts": (now or _now)().isoformat(),
        "event": event,
        "request_id": request_id,
        "path_fp": None,
        "requester": dict(requester or {}),
        "purpose": purpose,
        "kind": kind,
        "label": label,
        "target_profile": profile,
        "storage": dict(storage),
        "stores": [],
        "detail": dict(detail),
    }
    try:
        append_jsonl(resolve_profile_home(profile, hermes_root) / "logs" / "secure-input.jsonl", record)
    except (OSError, ProfileError):
        return False
    return True


class AuditLog:
    def __init__(self, spec: RequestSpec, token: str, request_id: str,
                 now: Optional[Callable[[], datetime]] = None):
        self.spec = spec
        self.request_id = request_id
        self._fp = path_fingerprint(token)
        self._now = now or _now

    def _path(self, profile: str) -> Path:
        return resolve_profile_home(profile, self.spec.hermes_root) / "logs" / "secure-input.jsonl"

    def write(self, event: str, *, detail: Optional[dict] = None, profile: Optional[str] = None) -> bool:
        """Write one event. ``profile`` = the profile actually used when it differs from the
        requested one; the line then goes to both profiles' logs. Returns False on I/O failure."""
        assert event in EVENTS, event
        spec = self.spec
        used = profile or spec.target_profile
        det = dict(detail or {})
        if used != spec.target_profile:
            det["requested_profile"] = spec.target_profile
        record = {
            "ts": self._now().isoformat(),
            "event": event,
            "request_id": self.request_id,
            "path_fp": self._fp,
            "requester": dict(spec.requester),
            "purpose": spec.purpose,
            "kind": spec.kind,
            "label": spec.label,
            "target_profile": used,
            "storage": storage_descriptor(spec),
            "stores": stores_descriptor(spec),
            "detail": det,
        }
        ok = True
        targets = [spec.target_profile] + ([used] if used != spec.target_profile else [])
        for prof in targets:
            try:
                append_jsonl(self._path(prof), record)
            except (OSError, ProfileError):
                ok = False
        return ok
