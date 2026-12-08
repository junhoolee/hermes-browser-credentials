"""``RequestSpec``: what the parent asks the user to enter (docs/protocol.md 2)."""

from __future__ import annotations

import re
import json
import math
import threading
import time
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from .config import (KEYCHAIN_FILE_KINDS, KEYCHAIN_ID_RE, KEYCHAIN_NAME_RE, KIND_DEFAULT_STORES, KIND_STORES, KINDS,
                     MAX_KEYCHAIN_ITEMS, OPTIONAL_STORES, STORE_NAMES)
from .profiles import PROFILE_NAME_RE
from .validation import ENV_VAR_RE, check_env_var_name, has_format_char, is_clean_single_line, is_reason_text
HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
REQUESTER_KEYS = ("type", "profile", "platform", "session_key", "user_id")

# Plan 3.2 rule 5 and appendix A.1 (``SERVICE_PREFIX``, ``FIXED_ACCOUNT``; keychain.py keeps its own copy).
KEYCHAIN_SERVICE_PREFIX = "hermes-secure-input."
KEYCHAIN_FIXED_ACCOUNT = "hermes-secure-input"
STORE_ROW_KEYS = ("store", "selected", "fixed", "by", "reason", "needed")  # appendix A.5
KEYCHAIN_KEYS = ("id", "service", "account", "listed", "label", "used_by")  # appendix A.5
ALLOW_ITEM_KEYS = ("id", "service", "account", "label", "used_by")  # plan 3.2 rule 1
AGENT_STORE_KEYS = ("store", "reason", "needed")  # plan 2.2
BY_VALUES = ("agent", "history", "default", None)  # appendix A.6


class SpecError(ValueError):
    """Validation failure. Carries the field name and a reason, never the offending value."""

    def __init__(self, field: str, reason: str):
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


class KeychainItemError(SpecError):
    """``keychain_item`` refused by plan 3.2. ``rule`` is the rule number there (3, 4, 7 or 8); ``listed_id`` is
    the allow-list id the agent should pass instead (rules 3 and 4)."""

    def __init__(self, rule: int, reason: str, listed_id: Optional[str] = None):
        super().__init__("keychain_item", reason)
        self.rule = rule
        self.listed_id = listed_id


# --- store rows (plan 2.3, appendix A.5, A.6) -----------------------------------------------------------------

def offered_stores(kind: str, *, aside: bool = False, enabled=None, bitwarden: bool = False) -> tuple:
    """The stores a request of ``kind`` offers: the kind's stores, the optional ones (``OPTIONAL_STORES``) only when
    this machine can use them: the login's ``aside_vault`` when ``aside`` (docs/protocol.md 2.1), its ``bitwarden``
    when ``bitwarden`` (contract 6-1); and only those in ``enabled`` (the profile's setting ``enabled_stores``,
    docs/protocol.md 11.14; ``None``: all)."""
    optional = {"aside_vault": aside, "bitwarden": bitwarden}
    return tuple(s for s in KIND_STORES[kind] if (s not in OPTIONAL_STORES or optional.get(s, False))
                 and (enabled is None or s in enabled))


def build_store_rows(kind: str, stores: Optional[list] = None, *, history=(), aside: bool = False,
                     enabled=None, bitwarden: bool = False) -> list[dict]:
    """The ``RequestSpec.stores`` rows of ``kind`` from the agent's ``stores`` argument (``None`` = omitted).

    Refused (``SpecError("stores", ...)``): a non-list, an empty list, an unknown store name, a store the kind
    cannot use, a store named twice, an item with other keys than ``store``, ``reason``, ``needed``, a ``reason``
    that is not one clean line of 1-120 characters, a non-boolean ``needed``. ``history`` lists the stores this
    credential was saved to before (``placements``); it preselects rows for ``api_key`` only. ``aside``: the login's
    ``aside_vault`` row is offered (:func:`offered_stores`); without it naming ``aside_vault`` is refused.
    ``enabled``: the profile's stores (docs/protocol.md 11.14); a store outside it is refused, and a single row left
    is preselected even when it is not the kind's default."""
    if kind not in KIND_STORES:
        raise SpecError("kind", "must be api_key, login, secret or otp_code")
    allowed = offered_stores(kind, aside=aside, enabled=enabled, bitwarden=bitwarden)
    if KIND_STORES[kind] and not allowed:
        raise SpecError("stores", "this profile uses no store of this kind")
    agent: dict[str, tuple] = {}
    if stores is not None:
        if not isinstance(stores, (list, tuple)):
            raise SpecError("stores", "must be a list")
        if not stores:
            raise SpecError("stores", "must not be empty")
        for item in stores:
            if not isinstance(item, dict) or "store" not in item or not set(item) <= set(AGENT_STORE_KEYS):
                raise SpecError("stores", "each item is {store, reason, needed}")
            name = item["store"]
            if not isinstance(name, str) or name not in STORE_NAMES:
                raise SpecError("stores", "unknown store")
            if name not in KIND_STORES[kind]:
                raise SpecError("stores", "this kind cannot use that store")
            if enabled is not None and name not in enabled:
                raise SpecError("stores", "this profile does not use that store")
            if name not in allowed:
                raise SpecError("stores", "this machine cannot use that store")
            if name in agent:
                raise SpecError("stores", "a store is named twice")
            reason, needed = item.get("reason"), item.get("needed", False)
            if reason is not None and not is_reason_text(reason):
                raise SpecError("stores", "reason must be one line of 1-120 characters")
            if not isinstance(needed, bool):
                raise SpecError("stores", "needed must be true or false")
            agent[name] = (reason, needed)
    hist = set(history or ()) if kind == "api_key" else set()
    rows = []
    for name in STORE_NAMES:
        if name not in allowed:
            continue
        if name in agent:
            by = "agent"
        elif name in hist:
            by = "history"
        elif stores is None and (name in KIND_DEFAULT_STORES[kind] or len(allowed) == 1):
            by = "default"
        else:
            by = None
        reason, needed = agent.get(name, (None, False))
        rows.append({"store": name, "selected": by is not None, "fixed": len(allowed) == 1, "by": by,
                     "reason": reason, "needed": needed})
    return rows


def _check_store_rows(kind: str, rows, *, aside: bool = False, enabled=None, bitwarden: bool = False) -> None:
    allowed = offered_stores(kind, aside=aside, enabled=enabled, bitwarden=bitwarden)
    if KIND_STORES[kind] and not allowed:
        raise SpecError("stores", "this profile uses no store of this kind")
    if not isinstance(rows, list) or len(rows) != len(allowed):
        raise SpecError("stores", "must list every store of the kind")
    for name, row in zip(allowed, rows):
        if not isinstance(row, dict) or set(row) != set(STORE_ROW_KEYS) or row["store"] != name:
            raise SpecError("stores", "row shape")
        sel, fixed, by = row["selected"], row["fixed"], row["by"]
        if not isinstance(sel, bool) or fixed is not (len(allowed) == 1) or (fixed and not sel):
            raise SpecError("stores", "selected/fixed")
        if by not in BY_VALUES or (by is None) == sel or (by == "history" and kind != "api_key"):
            raise SpecError("stores", "by")
        if row["reason"] is not None and not is_reason_text(row["reason"]):
            raise SpecError("stores", "reason must be one line of 1-120 characters")
        if not isinstance(row["needed"], bool):
            raise SpecError("stores", "needed must be true or false")
    if allowed and not any(r["selected"] for r in rows):
        raise SpecError("stores", "at least one store must be selected")


# --- keychain names (plan 3.2) ----------------------------------------------------------------------------------

def parse_keychain_items(raw) -> tuple[list[dict], list[dict]]:
    """The plugin setting ``keychain_items`` (plan 3.2 rule 1) as ``(items, warnings)``. Items that break a rule,
    items whose ``service`` starts with ``hermes-secure-input.`` and later items repeating an ``id`` are left out;
    each one gives a warning ``{"index", "field"}`` (never the field's value). Only the first
    ``MAX_KEYCHAIN_ITEMS`` items that keep the rules are used; the rest are left out with one warning
    ``{"index": <first one left out>, "field": "limit"}`` (security review 3 N-4)."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [{"index": None, "field": "keychain_items"}]
    items: list[dict] = []
    warnings: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        bad = None
        if not isinstance(item, dict) or set(item) != set(ALLOW_ITEM_KEYS):
            bad = "item"
        elif not isinstance(item["id"], str) or not KEYCHAIN_ID_RE.fullmatch(item["id"]):
            bad = "id"
        elif not isinstance(item["service"], str) or not KEYCHAIN_NAME_RE.fullmatch(item["service"]) \
                or item["service"].startswith(KEYCHAIN_SERVICE_PREFIX):
            bad = "service"
        elif not isinstance(item["account"], str) or not KEYCHAIN_NAME_RE.fullmatch(item["account"]):
            bad = "account"
        elif not is_reason_text(item["label"]):
            bad = "label"
        elif not is_reason_text(item["used_by"]):
            bad = "used_by"
        elif item["id"] in seen:
            bad = "id"
        if bad is not None:
            warnings.append({"index": index, "field": bad})
            continue
        if len(items) == MAX_KEYCHAIN_ITEMS:  # N-4: this and every later item is left out, one warning
            warnings.append({"index": index, "field": "limit"})
            break
        seen.add(item["id"])
        items.append({k: item[k] for k in ALLOW_ITEM_KEYS})
    return items, warnings


def _new_item(name: str) -> dict:
    return {"id": name, "service": KEYCHAIN_SERVICE_PREFIX + name, "account": KEYCHAIN_FIXED_ACCOUNT,
            "listed": False, "label": None, "used_by": None}


_NO_NAME = {"id": None, "service": None, "account": None, "listed": False, "label": None, "used_by": None}


def _clashing_item(name: str, allow) -> Optional[dict]:
    low = name.lower()
    return next((i for i in allow if low in (i["service"].lower(), i["account"].lower())), None)


def resolve_keychain(kind: str, keychain_item, *, env_var: Optional[str] = None, allow=(),
                     keychain_chosen: bool = False) -> Optional[dict]:
    """The ``RequestSpec.keychain`` value for ``kind`` (plan 3.2 rules 3-8). ``allow`` is the parsed allow list
    (:func:`parse_keychain_items`). ``keychain_chosen``: the agent put ``keychain`` in ``stores`` (rule 7).

    Returns ``None`` for kinds without the keychain store. Raises :class:`KeychainItemError` for rules 3, 4, 7
    and 8 and ``SpecError`` when ``login`` or ``otp_code`` gets a ``keychain_item``."""
    if "keychain" not in KIND_STORES.get(kind, ()):
        if keychain_item is not None:
            raise SpecError("keychain_item", "only for api_key and secret")
        return None
    allow = list(allow or ())
    if keychain_item is None and kind == "api_key":
        name = env_var.lower().replace("_", "-") if isinstance(env_var, str) else None
        usable = (name is not None and KEYCHAIN_ID_RE.fullmatch(name) is not None
                  and not any(i["id"] == name for i in allow) and _clashing_item(name, allow) is None)
        if usable:
            return _new_item(name)
        if keychain_chosen:
            raise KeychainItemError(7, "the default keychain name cannot be used; pass keychain_item")
        return dict(_NO_NAME)
    if not isinstance(keychain_item, str):
        raise KeychainItemError(8, "required: a name matching ^[a-z0-9][a-z0-9-]{0,39}$")
    listed = next((i for i in allow if i["id"] == keychain_item), None)
    if listed is not None:
        if kind != "secret":
            raise KeychainItemError(3, "an allow-list item is only for kind secret", listed_id=listed["id"])
        return dict(listed, listed=True)
    clash = _clashing_item(keychain_item, allow)
    if clash is not None:
        raise KeychainItemError(4, "this name belongs to an allow-list item", listed_id=clash["id"])
    if KEYCHAIN_ID_RE.fullmatch(keychain_item):
        return _new_item(keychain_item)
    raise KeychainItemError(8, "must match ^[a-z0-9][a-z0-9-]{0,39}$")


def _check_keychain(kind: str, kc) -> None:
    if not isinstance(kc, dict) or set(kc) != set(KEYCHAIN_KEYS) or not isinstance(kc["listed"], bool):
        raise SpecError("keychain", "shape")
    if kc["listed"]:
        ok = (kind == "secret" and isinstance(kc["id"], str) and KEYCHAIN_ID_RE.fullmatch(kc["id"])
              and isinstance(kc["service"], str) and KEYCHAIN_NAME_RE.fullmatch(kc["service"])
              and not kc["service"].startswith(KEYCHAIN_SERVICE_PREFIX)
              and isinstance(kc["account"], str) and KEYCHAIN_NAME_RE.fullmatch(kc["account"])
              and is_reason_text(kc["label"]) and is_reason_text(kc["used_by"]))
    elif kc["id"] is None:
        ok = kind == "api_key" and kc == _NO_NAME
    else:
        ok = (isinstance(kc["id"], str) and KEYCHAIN_ID_RE.fullmatch(kc["id"]) is not None
              and kc == _new_item(kc["id"]))
    if not ok:
        raise SpecError("keychain", "not a name plan 3.2 allows")


# --- the Aside vault field (docs/protocol.md 2) ---------------------------------------------------------------

ASIDE_FIELD_KINDS = ("aside_unlock", "login")  # kinds whose spec carries ``aside`` (login: with its aside_vault row)
ASIDE_CHOICE_KEYS = ("id", "profiles", "account", "sync")
# login: each choice also says how many items of that vault account are for the site's host (``count``, or null).
ASIDE_LOGIN_CHOICE_KEYS = ASIDE_CHOICE_KEYS + ("count",)
ASIDE_ID_RE = re.compile(r"^[0-9a-f]{8}$")
ASIDE_MAX_CHOICES = 20
ASIDE_MAX_PROFILES = 20


def _check_aside(value, kind: str = "aside_unlock") -> None:
    """``{"choices": [{"id", "profiles", "account", "sync"}...], "selected": <id or null>}``: 1-20 choices with
    distinct 8-hex ids, profile labels and the account as clean single lines, ``sync`` a boolean; ``selected`` one
    of the ids or null, and the only id when there is one choice. A ``login`` choice also has ``count`` (an integer
    from 0, or null). Never echoes a value in the error."""
    if not isinstance(value, dict) or set(value) != {"choices", "selected"}:
        raise SpecError("aside", "must be {choices, selected}")
    keys = ASIDE_LOGIN_CHOICE_KEYS if kind == "login" else ASIDE_CHOICE_KEYS
    choices, selected = value["choices"], value["selected"]
    if not isinstance(choices, list) or not 1 <= len(choices) <= ASIDE_MAX_CHOICES:
        raise SpecError("aside", f"choices must list 1-{ASIDE_MAX_CHOICES} vault accounts")
    ids = []
    for c in choices:
        if not isinstance(c, dict) or set(c) != set(keys):
            raise SpecError("aside", "each choice is {" + ", ".join(keys) + "}")
        if kind == "login" and c["count"] is not None and (
                not isinstance(c["count"], int) or isinstance(c["count"], bool) or c["count"] < 0):
            raise SpecError("aside", "count must be an integer from 0 or null")
        if not isinstance(c["id"], str) or not ASIDE_ID_RE.fullmatch(c["id"]) or c["id"] in ids:
            raise SpecError("aside", "choice ids are distinct 8 hex digits")
        profiles = c["profiles"]
        if not isinstance(profiles, list) or len(profiles) > ASIDE_MAX_PROFILES or not all(
                isinstance(p, str) and p.strip() and len(p) <= 100 and is_clean_single_line(p) for p in profiles):
            raise SpecError("aside", "profiles must be a list of one-line labels")
        account = c["account"]
        if not isinstance(account, str) or len(account) > 320 or (account and not is_clean_single_line(account)):
            raise SpecError("aside", "account must be one line")
        if not isinstance(c["sync"], bool):
            raise SpecError("aside", "sync must be true or false")
        ids.append(c["id"])
    if selected is not None and selected not in ids:
        raise SpecError("aside", "selected must be one of the choices or null")
    if len(ids) == 1 and selected != ids[0]:
        raise SpecError("aside", "with one choice, selected is that choice")


def _is_https_origin(value: Any) -> bool:
    if not isinstance(value, str) or not value.startswith("https://"):
        return False
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and bool(parts.hostname) and parts.path in ("",)
            and not parts.query and not parts.fragment and not parts.username and not parts.password)


def normalize_origin(value: str) -> str:
    """``https://<punycode host>[:port]`` for an https URL (path, query and fragment dropped; port 443
    dropped). The host goes through ``host.encode("idna")`` so a look-alike non-ASCII host is shown and
    stored as its ``xn--`` form. Raises ``SpecError("origin", ...)`` when that is not possible."""
    if not isinstance(value, str) or not value.startswith("https://"):
        raise SpecError("origin", "must be an https:// address")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise SpecError("origin", "must be an https:// address") from None
    host = parts.hostname
    if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None:
        raise SpecError("origin", "must be an https:// address with a host")
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        raise SpecError("origin", "host cannot be converted to ASCII (punycode)") from None
    if ":" in ascii_host:  # IPv6 literal
        ascii_host = f"[{ascii_host}]"
    return f"https://{ascii_host}" + (f":{port}" if port and port != 443 else "")


def normalize_hostname(value: str) -> str:
    """A bare host name in its ASCII (punycode) form, lower-cased. Raises ``SpecError("site", ...)``."""
    if not isinstance(value, str) or not value:
        raise SpecError("site", "must be a host name")
    try:
        return value.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        raise SpecError("site", "host cannot be converted to ASCII (punycode)") from None


class _NativeCapability:
    """Trusted nonsecret capture, only on the inherited config pipe; never public JSON."""
    def __init__(self, descriptor, requester, *, expires_at=None, request_id=None):
        if type(descriptor) is not dict or not descriptor:
            raise SpecError("native_request", "trusted descriptor required")
        try:
            self._descriptor = json.dumps(descriptor, allow_nan=False, ensure_ascii=True, sort_keys=True)
            self._requester = json.dumps(requester, allow_nan=False, sort_keys=True)
        except (TypeError, ValueError, RecursionError):
            raise SpecError("native_request", "JSON descriptor required") from None
        if len(self._descriptor) > 12 * 1024 * 1024:
            raise SpecError("native_request", "descriptor too large")
        self.expires_at = time.monotonic() + 60 if expires_at is None else expires_at
        # Issued before capture by the trusted producer; never mint a second ID
        # or rewrite the captured descriptor at the launcher boundary.
        bound_id = descriptor.get("request_id")
        if (type(bound_id) is not str or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", bound_id)
                or (request_id is not None and request_id != bound_id)):
            raise SpecError("native_request", "capture request ID mismatch")
        self.request_id = bound_id
        self._claimed = request_id is not None
        self._lock = threading.Lock()

    def validate(self, requester, request_id=None):
        if (json.dumps(requester, sort_keys=True) != self._requester
                or type(self.expires_at) not in (int, float) or not math.isfinite(self.expires_at)
                or not 0 < self.expires_at - time.monotonic() <= 60
                or (request_id is not None and request_id != self.request_id)):
            raise SpecError("native_request", "scope or lifetime mismatch")

    def claim(self, requester, request_id):
        with self._lock:
            self.validate(requester, request_id)
            if self._claimed or type(request_id) is not str or not request_id:
                raise SpecError("native_request", "capability already used or invalid")
            self._claimed = True
            return {"request_id": request_id, "requester": json.loads(self._requester),
                    "expires_at": self.expires_at, "descriptor": json.loads(self._descriptor)}


@dataclass(frozen=True)
class RequestSpec:
    kind: str
    purpose: str
    label: str
    requester: dict = field(hash=False)
    target_profile: str
    profile_editable: bool
    hermes_root: str
    env_var: Optional[str] = None
    origin: Optional[str] = None
    site: Optional[str] = None
    # Appendix A.5. ``None`` at construction means "the kind's defaults": the rows of build_store_rows(kind) and,
    # for api_key, the default keychain name with an empty allow list (secret must pass ``keychain``).
    stores: Optional[list] = field(default=None, hash=False)
    keychain: Optional[dict] = field(default=None, hash=False)
    # The requester agreed to overwrite a value that is already there (docs/protocol.md 2). otp_code: always false.
    overwrite: bool = False
    # aside_unlock (docs/protocol.md 2): {"choices": [{"id", "profiles", "account", "sync"}...], "selected"}. The
    # account (an e-mail) is only for the page's open answer, so the field is kept out of repr().
    aside: Optional[dict] = field(default=None, hash=False, repr=False)
    # login with the aside_vault row: {vault id: {"service", "account"}} of the allow-list keychain item that holds
    # that vault account's Aside password (setting aside_password_keychain_item). Never a value; never on the page.
    aside_keychain: Optional[dict] = field(default=None, hash=False, repr=False)
    # The profile's setting enabled_stores cut to this plugin's stores (docs/protocol.md 11.14): the rows are the
    # kind's stores in it. ``None``: no setting (every store of the kind).
    enabled_stores: Optional[list] = field(default=None, hash=False)
    # login: the page offers the ``bitwarden`` row (contract 6-1: an open Hermes Bitwarden session, or the agent
    # named it and the check before the link decides). Never the session key itself.
    bitwarden: bool = False

    _native: Optional[_NativeCapability] = field(default=None, hash=False, repr=False, compare=False)

    def __post_init__(self):
        if self.kind in KIND_STORES:
            if self.stores is None and self._enabled_ok():
                object.__setattr__(self, "stores", build_store_rows(self.kind, None, aside=self._offers_aside(),
                                                                    enabled=self.enabled_stores,
                                                                    bitwarden=self._offers_bitwarden()))
            if self.keychain is None and self.kind == "api_key":
                object.__setattr__(self, "keychain", resolve_keychain("api_key", None, env_var=self.env_var))
        self._validate()

    # -- construction -------------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict) -> "RequestSpec":
        if not isinstance(data, dict):
            raise SpecError("spec", "must be an object")
        known = {"kind", "purpose", "label", "requester", "target_profile", "profile_editable",
                 "hermes_root", "env_var", "origin", "site", "stores", "keychain", "overwrite", "aside",
                 "aside_keychain", "enabled_stores", "bitwarden"}
        unknown = set(data) - known
        if unknown:
            raise SpecError(sorted(unknown)[0], "unknown field")
        for req in ("kind", "purpose", "label", "requester", "target_profile", "profile_editable", "hermes_root"):
            if req not in data:
                raise SpecError(req, "required")
        return cls(**{k: data.get(k) for k in known if k not in ("overwrite", "bitwarden") or k in data})

    def _enabled_ok(self) -> bool:
        e = self.enabled_stores
        return e is None or (isinstance(e, list) and all(isinstance(n, str) and n in STORE_NAMES for n in e)
                             and len(set(e)) == len(e))

    def _offers_aside(self) -> bool:
        """A login with the ``aside`` field offers the ``aside_vault`` store (docs/protocol.md 2.1)."""
        return self.kind == "login" and self.aside is not None

    def _offers_bitwarden(self) -> bool:
        """A login with ``bitwarden`` true offers the ``bitwarden`` store (contract 6-1)."""
        return self.kind == "login" and self.bitwarden is True

    def aside_ids(self) -> list[str]:
        """The vault ids the page may send back (``aside.choices[].id``); ``[]`` without the field."""
        return [c["id"] for c in (self.aside or {}).get("choices") or []]

    @classmethod
    def for_native(cls, *, descriptor, purpose, label, requester, hermes_root):
        """Private Python API. A trusted captured descriptor is NOT a tool argument."""
        requester = json.loads(json.dumps(requester))
        return cls(kind="macos_login_password", purpose=purpose, label=label, requester=requester,
                   target_profile=requester.get("profile"), profile_editable=False, hermes_root=hermes_root,
                   _native=_NativeCapability(descriptor, requester))

    def to_dict(self) -> dict:
        # Deliberately exclude the native capability from ordinary exported spec fields.
        return json.loads(json.dumps({f.name: getattr(self, f.name) for f in fields(self) if f.name != "_native"}))

    def to_server_config(self, request_id: str) -> dict:
        out = {"spec": self.to_dict()}
        if self.kind == "macos_login_password":
            assert self._native is not None  # checked by the immutable spec constructor
            out["native_request"] = self._native.claim(self.requester, request_id)
        return out

    @classmethod
    def from_server_config(cls, cfg: dict, *, request_id: str):
        """Private inherited-stdin parser. Public from_dict never accepts the capability."""
        data = cfg["spec"]
        if data.get("kind") != "macos_login_password":
            if "native_request" in cfg:
                raise SpecError("native_request", "only for native mode")
            return cls.from_dict(data)
        raw = cfg.get("native_request")
        if (type(raw) is not dict or set(raw) != {"request_id", "requester", "expires_at", "descriptor"}
                or raw["request_id"] != request_id or raw["requester"] != data.get("requester")):
            raise SpecError("native_request", "scope mismatch")
        # Validate all public fields using the same constructor, adding only the private capability.
        if set(data) != {f.name for f in fields(cls) if f.name != "_native"}:
            raise SpecError("spec", "unexpected fields")
        cap = _NativeCapability(raw["descriptor"], raw["requester"], expires_at=raw["expires_at"], request_id=request_id)
        cap.validate(data["requester"], request_id)
        return cls(**data, _native=cap)

    def native_request_id(self) -> str:
        """Private immutable producer ID; ordinary requests still use launcher UUIDs."""
        if self._native is None:
            raise SpecError("native_request", "private captured capability required")
        self._native.validate(self.requester)
        return self._native.request_id

    def native_remaining_s(self, *, clock=None) -> float:
        """Minimum of the original wrapper and pre-input capture deadlines.

        The optional clock is the server's existing injected monotonic OS seam;
        production launcher, server and capture all use time.monotonic.
        """
        if self._native is None:
            return 0.0
        capture = json.loads(self._native._descriptor).get("expires_at")
        if type(capture) not in (int, float) or not math.isfinite(capture):
            return 0.0
        return max(0.0, min(self._native.expires_at - time.monotonic(),
                            capture - (clock or time.monotonic)()))

    def native_descriptor(self, request_id: str) -> dict:
        if self._native is None:
            raise SpecError("native_request", "private captured capability required")
        self._native.validate(self.requester, request_id)
        return json.loads(self._native._descriptor)

    # -- validation ---------------------------------------------------------
    def _validate(self) -> None:
        if self.kind not in KINDS:
            raise SpecError("kind", "must be api_key, login, secret or otp_code")
        for name, limit in (("purpose", 200), ("label", 80)):
            v = getattr(self, name)
            if not isinstance(v, str) or not v.strip() or len(v) > limit:
                raise SpecError(name, f"must be 1-{limit} characters")
            if not is_clean_single_line(v):
                raise SpecError(name, "must be one line without control characters")
            if has_format_char(v):  # review N-2: same rule as a store reason
                raise SpecError(name, "must not contain invisible format characters (Unicode Cf)")
        r = self.requester
        if not isinstance(r, dict) or set(r) != set(REQUESTER_KEYS):
            raise SpecError("requester", "must have exactly type, profile, platform, session_key, user_id")
        if r["type"] not in ("agent", "user"):
            raise SpecError("requester", "type must be agent or user")
        if not all(isinstance(r[k], str) for k in REQUESTER_KEYS):
            raise SpecError("requester", "all fields must be strings")
        if not PROFILE_NAME_RE.fullmatch(r["profile"]) and r["profile"] != "default":
            raise SpecError("requester", "invalid profile name")
        if not isinstance(self.target_profile, str) or not (
                self.target_profile == "default" or PROFILE_NAME_RE.fullmatch(self.target_profile)):
            raise SpecError("target_profile", "invalid profile name")
        if not isinstance(self.profile_editable, bool):
            raise SpecError("profile_editable", "must be a boolean")
        if not isinstance(self.overwrite, bool):
            raise SpecError("overwrite", "must be true or false")
        if self.kind == "otp_code" and self.overwrite:
            raise SpecError("overwrite", "must be false for otp_code")
        if not isinstance(self.hermes_root, str) or not Path(self.hermes_root).is_absolute():
            raise SpecError("hermes_root", "must be an absolute path")

        if self.kind == "api_key":
            if not isinstance(self.env_var, str) or not ENV_VAR_RE.fullmatch(self.env_var):
                raise SpecError("env_var", "must match ^[A-Z_][A-Z0-9_]*$")
            try:
                check_env_var_name(self.env_var)
            except ValueError:
                raise SpecError("env_var", "refused: this name cannot be written to .env") from None
        elif self.env_var is not None:
            raise SpecError("env_var", "only allowed for api_key")

        if self.kind == "login":
            if not _is_https_origin(self.origin):
                raise SpecError("origin", "must be an https:// origin without path")
            if not self.origin.isascii() or normalize_origin(self.origin) != self.origin:
                raise SpecError("origin", "must be the normalized ASCII (punycode) origin")
        elif self.origin is not None:
            raise SpecError("origin", "only allowed for login")

        if self.kind == "otp_code":
            if self.profile_editable:
                raise SpecError("profile_editable", "must be false for otp_code")
            if not isinstance(self.site, str) or not self.site.isascii() or not HOSTNAME_RE.fullmatch(self.site):
                raise SpecError("site", "must be a host name")
        elif self.site is not None:
            raise SpecError("site", "only allowed for otp_code")

        if self.kind == "macos_login_password":
            if type(self._native) is not _NativeCapability:
                raise SpecError("native_request", "private captured capability required")
            self._native.validate(r)
            if not all(r[k] for k in ("profile", "platform", "session_key", "user_id")):
                raise SpecError("requester", "native session context required")
        elif self._native is not None:
            raise SpecError("native_request", "only for native mode")
        if self.kind in ("bitwarden_unlock", "aside_unlock", "macos_login_password"):  # docs/protocol.md 2: the requester's session only
            if self.profile_editable:
                raise SpecError("profile_editable", f"must be false for {self.kind}")
            if self.target_profile != r["profile"]:
                raise SpecError("target_profile", "must be the requesting profile")
            if self.overwrite:
                raise SpecError("overwrite", f"must be false for {self.kind}")
        if self.kind == "aside_unlock":
            _check_aside(self.aside)
        elif self.kind == "login":
            if self.aside is not None:
                _check_aside(self.aside, "login")
            if (self.aside is not None) != any(isinstance(r, dict) and r.get("store") == "aside_vault"
                                               for r in (self.stores or [])):
                raise SpecError("aside", "a login has the aside field exactly when it has the aside_vault row")
        elif self.aside is not None:
            raise SpecError("aside", "only allowed for aside_unlock and login")
        if self.aside_keychain is not None:
            ak, ids = self.aside_keychain, self.aside_ids()
            if self.kind != "login" or self.aside is None or not isinstance(ak, dict) or any(
                    k not in ids or not isinstance(v, dict) or set(v) != {"service", "account"}
                    or not all(isinstance(v[x], str) and v[x] and is_clean_single_line(v[x])
                               for x in ("service", "account")) for k, v in ak.items()):
                raise SpecError("aside_keychain", "must be {vault id: {service, account}} of a login's choices")

        if self.kind in KEYCHAIN_FILE_KINDS:  # docs/protocol.md 2: only the requesting profile's keychain file
            if self.profile_editable:
                raise SpecError("profile_editable", "must be false for keychain_password and keychain_unlock")
            if self.target_profile != r["profile"]:
                raise SpecError("target_profile", "must be the requesting profile")
            if self.overwrite:
                raise SpecError("overwrite", "must be false for keychain_password and keychain_unlock")

        if not isinstance(self.bitwarden, bool) or (self.bitwarden and self.kind != "login"):
            raise SpecError("bitwarden", "true or false, and true only for login")
        if not self._enabled_ok():
            raise SpecError("enabled_stores", "must be a list of store names without repeats")
        _check_store_rows(self.kind, self.stores, aside=self._offers_aside(), enabled=self.enabled_stores,
                          bitwarden=self._offers_bitwarden())
        if "keychain" in KIND_STORES[self.kind]:
            _check_keychain(self.kind, self.keychain)
        elif self.keychain is not None:
            raise SpecError("keychain", "only allowed for api_key and secret")
