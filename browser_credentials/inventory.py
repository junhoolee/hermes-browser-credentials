"""The saved-credential inventory (docs/protocol.md 11.10): ``browser_credentials_inventory`` and ``/browser-credentials list``.

Read only. It never reads a value: it collects display facts (sites, masked login ids, variable names, keychain
item names), filters them through one function (:func:`public`) and makes the Slack text from the same data.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from . import sessions
from .profiles import ProfileError, resolve_profile_home
from .stores import keychain_file
from .stores.keychain import FIXED_ACCOUNT, SERVICE_PREFIX, TMP_PREFIX

MASK = "***"
# docs/protocol.md 11.10: the only fields an item may carry (never a value, its length, a label or a handle).
ITEM_FIELDS = ("site", "identifier", "identifier_type", "has_otp", "env_var", "saved_by_plugin", "service",
               "account", "listed", "saved_at", "last_used", "uses_30d", "usable")
# ``usable``: where a saved login may be used, as the command's text (docs/protocol.md 11.13); only the command's list
# carries it (browser_credentials.scope.annotate_inventory), never the agent's list tool.
# The fields of a store row, by store (any other store name: a Hermes login backend, the default shape).
ROW_FIELDS = {
    # locked: a note only (true, false, null); a keychain is read by name locked or not, never opened.
    "keychain_file": ("store", "name", "status", "reason", "count", "locked", "tmp_left", "items"),
    "keychain_default": ("store", "name", "status", "reason", "count", "locked", "other_items_count", "tmp_left",
                         "items"),
    "aside_vault": ("store", "vault", "profiles", "status", "reason", "count", "identifier_visible", "items"),
}
DEFAULT_ROW_FIELDS = ("store", "status", "reason", "count", "items")
OTHER_PROFILE_STORE_FIELDS = {"keychain_file": ("store", "exists", "count")}
DEFAULT_OTHER_PROFILE_STORE_FIELDS = ("store", "count")
RESULT_FIELDS = ("success", "profile", "filters", "stores", "other_profiles", "totals", "note", "usage",
                 "sessions")
USAGE_FIELDS = ("refused_30d", "since", "since_within_30d")  # docs/protocol.md 11.12 (browser_credentials.usage)


def _mask_part(part: str) -> str:
    # An already masked short part (just MASK) stays as it is: the Slack text runs public() again.
    return MASK if len(part) <= 2 or part == MASK else part[:2] + MASK


def mask_identifier(value: Any) -> Optional[str]:
    """The first two characters and ``***`` (always three stars, whatever the length). An e-mail keeps its
    ``@domain``; a part of two characters or fewer shows no character. An id that starts with ``@`` (nothing before
    it) is not an e-mail: the plain rule (``@handle`` shows as ``@h***``). Empty or not a string: ``None``."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if "@" in text and not text.startswith("@"):
        local, domain = text.rsplit("@", 1)
        return f"{_mask_part(local)}@{domain}"
    return _mask_part(text)


# --- the one way out ------------------------------------------------------------------------------------------

def _scalar(value: Any) -> Any:
    """A string, a number, a boolean or ``None``; anything else (a dict, a list, an object) becomes ``None``."""
    return value if value is None or isinstance(value, (str, int, float, bool)) else None


def _strings(value: Any) -> Optional[list]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, (list, tuple)) else None


def _site_without_user(site: Any) -> Any:
    """``https://user:pass@host/...`` without ``user:pass@``: Hermes' own backends drop it, a backend plugin may not."""
    if not isinstance(site, str) or "://" not in site:
        return site
    scheme, rest = site.split("://", 1)
    netloc, sep, tail = rest.partition("/")
    return f"{scheme}://{netloc.rsplit('@', 1)[1]}{sep}{tail}" if "@" in netloc else site


def _item(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = {k: _scalar(raw[k]) for k in ITEM_FIELDS if k in raw}
    if "site" in out:
        out["site"] = _site_without_user(out["site"])
    if "identifier" in out:
        out["identifier"] = mask_identifier(out["identifier"])
    if "account" in out and out["account"] != FIXED_ACCOUNT:
        out["account"] = mask_identifier(out["account"])
    return out


def _row(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    for k in ROW_FIELDS.get(raw.get("store"), DEFAULT_ROW_FIELDS):
        if k == "items":
            out[k] = [_item(i) for i in raw.get("items") or [] if isinstance(i, dict)]
        elif k == "profiles":
            out[k] = _strings(raw.get(k)) or []
        else:
            out[k] = _scalar(raw.get(k))
    return out


def _other_profile(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    stores = []
    for s in raw.get("stores") or []:
        if isinstance(s, dict):
            keys = OTHER_PROFILE_STORE_FIELDS.get(s.get("store"), DEFAULT_OTHER_PROFILE_STORE_FIELDS)
            stores.append({k: _scalar(s.get(k)) for k in keys})
    return {"profile": _scalar(raw.get("profile")), "stores": stores}


def public(raw: dict) -> dict:
    """The only function a result leaves through (tool result, Slack text, audit line): every field outside the
    allow lists is dropped, login ids and keychain accounts (other than the plugin's own) are masked."""
    raw = raw if isinstance(raw, dict) else {}
    filters = raw.get("filters") if isinstance(raw.get("filters"), dict) else {}
    totals = raw.get("totals") if isinstance(raw.get("totals"), dict) else {}
    return {
        "success": raw.get("success") is True,
        "profile": _scalar(raw.get("profile")),
        "filters": {"stores": _strings(filters.get("stores")), "site": _scalar(filters.get("site"))},
        "stores": [_row(r) for r in raw.get("stores") or [] if isinstance(r, dict)],
        "other_profiles": [_other_profile(p) for p in raw.get("other_profiles") or [] if isinstance(p, dict)],
        "totals": {"counted": _scalar(totals.get("counted")), "uncounted_stores": _strings(totals.get(
            "uncounted_stores")) or []},
        "note": _scalar(raw.get("note")),
        "usage": (dict({k: _scalar(raw["usage"].get(k)) for k in USAGE_FIELDS},
                       refused_by_reason=_reason_counts(raw["usage"].get("refused_by_reason")))
                  if isinstance(raw.get("usage"), dict) else None),
        "sessions": sessions.public_block(raw.get("sessions")),  # docs/protocol.md 11.15
    }


_REASON_WORD_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _reason_counts(value: Any) -> dict:
    """``{reason word: count}`` of the refused attempts (docs/protocol.md 11.12): other keys and values are dropped."""
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(k, str) and _REASON_WORD_RE.fullmatch(k)
            and isinstance(v, int) and not isinstance(v, bool) and v > 0}


# --- what the collectors use (tests replace it) -----------------------------------------------------------------

@dataclass
class Deps:
    """Everything a collector reads from outside: the session's profile, the Hermes root, the ``security``
    executable, the keychain folder and the lock probe (``keychain_file.framework_lock_state``, read only: the
    keychain rows' ``locked`` note)."""
    profile: str
    hermes_root: str
    security_path: str = keychain_file.SECURITY_PATH
    keychain_dir: Any = None
    lock_probe: Callable[[str], Optional[str]] = keychain_file.framework_lock_state
    allow_list: list = field(default_factory=list)
    backends: Callable[[], list] = field(default=lambda: core_backends())
    aside_enabled: bool = True  # the setting aside_vault_enabled
    # (profile home, storage request) -> run_storage's answer: the storage process in another profile (8.5)
    check_store: Optional[Callable[[Path, dict], dict]] = None
    site: Optional[str] = None  # the site filter's host, set by build()
    # The setting enabled_stores (docs/protocol.md 11.14): the stores this profile uses; ``None``: not set (every store)
    enabled: Optional[frozenset] = None
    # docs/protocol.md 11.15 (browser_credentials/sessions.py): the parsed session_files, whether the Hermes browser keeps
    # a fixed profile folder, and the clock of the cookie counts
    session_files: list = field(default_factory=list)
    browser_kept: Callable[[], Optional[bool]] = field(default=lambda: None)
    sessions_now: Optional[float] = None

    def home(self) -> Optional[Path]:
        try:
            return resolve_profile_home(self.profile, self.hermes_root)
        except ProfileError:
            return None


def _row_of(store: str, status: str, reason: Optional[str], count: Optional[int], **extra) -> dict:
    return {"store": store, **extra, "status": status, "reason": reason, "count": count, "items": []}


# --- keychains ----------------------------------------------------------------------------------------------

_ATTR_RE = re.compile(r'^\s*"(svce|acct|srvr)"<blob>=(?:"(.*)"|0x([0-9A-Fa-f]+)(?:\s+".*")?|<NULL>)\s*$')


PASSWORD_CLASSES = ("genp", "inet")  # password items; keys and certificates have a numeric class


def _dump_names(security_path: str, path: str, classes: Optional[tuple] = None) -> Optional[list]:
    """``security dump-keychain <file>`` (no option: item attributes only) as ``[(service, account)]`` per item;
    ``None`` when it fails or runs past ``keychain_file.CALL_TIMEOUT_S``. With ``classes``, only the records of those
    classes (``class: "genp"``) are kept."""
    r = keychain_file._run(security_path, ["dump-keychain", path], capture=True)
    if r["timeout"] or r["rc"] != 0:
        return None
    text = r["out"].decode("utf-8", "replace")
    r["out"] = b""
    items: list = []
    for line in text.splitlines():
        if line.startswith("keychain: "):
            items.append({})
            continue
        if line.startswith("class: ") and items:
            items[-1]["class"] = line[len("class: "):].strip().strip('"')
            continue
        m = _ATTR_RE.match(line)
        if m and items:
            word = m.group(2) if m.group(2) is not None else (
                bytes.fromhex(m.group(3)).decode("utf-8", "replace") if m.group(3) else None)
            items[-1].setdefault("svce" if m.group(1) == "srvr" else m.group(1), word)
    return [(i.get("svce"), i.get("acct")) for i in items if classes is None or i.get("class") in classes]


def _locked_note(lock_probe: Callable[[str], Optional[str]], path: str) -> Optional[bool]:
    """Whether the keychain is locked, as a note only (``None``: not known). It never decides what is read."""
    try:
        return {"locked": True, "unlocked": False}.get(lock_probe(path))
    except Exception:  # health: allow BLE001 - a note only
        return None


def collect_keychain_file(deps: Deps) -> dict:
    """This session's profile keychain file ``hermes-<profile>`` (docs/protocol.md 8.4, 11.10), never opened: a
    locked keychain dumps its item attributes like an open one (measured on macOS 26.6.2), so the file is dumped
    whatever its lock state and password, and ``locked`` is only a note. Keychain items carry no site or login id."""
    name = keychain_file.name_for(deps.profile)
    if not keychain_file.valid_profile(deps.profile):
        return _row_of("keychain_file", "unavailable", "keychain_unavailable", None, name=name, locked=None,
                       tmp_left=None)
    path = keychain_file.path_for(deps.profile, keychain_dir=deps.keychain_dir)
    if not path.is_file():
        return _row_of("keychain_file", "not_set_up", None, 0, name=name, locked=None, tmp_left=0)
    names = _dump_names(deps.security_path, str(path))
    if names is None:
        return _row_of("keychain_file", "unavailable", "keychain_unavailable", None, name=name, locked=None,
                       tmp_left=None)
    tmp = [n for n in names if isinstance(n[0], str) and n[0].startswith(TMP_PREFIX)]
    items = [{"service": s, "account": a, "listed": False} for s, a in names if (s, a) not in tmp]
    row = _row_of("keychain_file", "ok", None, len(items), name=name, locked=_locked_note(deps.lock_probe, str(path)),
                  tmp_left=len(tmp))
    row["items"] = items
    return row


def collect_keychain_default(deps: Deps) -> dict:
    """The default (login) keychain (docs/protocol.md 11.10): never opened by the plugin, dumped locked or not as the
    profile keychain file is. The plugin's own items (``hermes-secure-input.``) and the allow list's items by name,
    every other program's item only counted."""
    r = keychain_file._run(deps.security_path, ["default-keychain"], capture=True)
    path = r["out"].decode("utf-8", "replace").strip().strip('"') if not r["timeout"] and r["rc"] == 0 else ""
    if not path:
        return _row_of("keychain_default", "unavailable", "keychain_unavailable", None, name=None, locked=None,
                       other_items_count=None, tmp_left=None)
    from .stores.keychain import keychain_name
    name = keychain_name(path)
    names = _dump_names(deps.security_path, path, PASSWORD_CLASSES)
    if names is None:
        return _row_of("keychain_default", "unavailable", "keychain_unavailable", None, name=name, locked=None,
                       other_items_count=None, tmp_left=None)
    allowed = {(i.get("service"), i.get("account")) for i in deps.allow_list if isinstance(i, dict)}
    items, tmp, other = [], 0, 0
    for s, a in names:
        if isinstance(s, str) and s.startswith(TMP_PREFIX):
            tmp += 1
        elif isinstance(s, str) and s.startswith(SERVICE_PREFIX):
            items.append({"service": s, "account": a, "listed": False})
        elif (s, a) in allowed:
            items.append({"service": s, "account": a, "listed": True})
        else:
            other += 1
    row = _row_of("keychain_default", "ok", None, len(items), name=name, locked=_locked_note(deps.lock_probe, path),
                  other_items_count=other, tmp_left=tmp)
    row["items"] = items
    return row


# --- .env -------------------------------------------------------------------------------------------------------

_SECRET_SUFFIXES = ("_TOKEN", "_SECRET", "_KEY", "_PASSWORD", "_JSON")  # hermes_cli.config's, when not importable


def _core_secret_rules() -> tuple:
    """``(suffixes, password names)``: Hermes' ``PLATFORM_SECRET_ENV_SUFFIXES`` and the ``OPTIONAL_ENV_VARS``
    names marked ``password``."""
    try:
        from hermes_cli.config import PLATFORM_SECRET_ENV_SUFFIXES as suffixes
    except Exception:  # health: allow BLE001 - outside a Hermes install: the same list
        suffixes = _SECRET_SUFFIXES
    try:
        from hermes_cli.config_defaults import OPTIONAL_ENV_VARS
        names = {str(k).upper() for k, v in dict(OPTIONAL_ENV_VARS).items() if isinstance(v, dict) and v.get(
            "password")}
    except Exception:  # health: allow BLE001
        names = set()
    return tuple(suffixes), names


def _plugin_env_names(root: str, profile: str) -> set:
    """The variables this plugin saved to ``profile``'s ``.env`` (``placements.json``, names only)."""
    from .stores import placements
    out = set()
    for key, entry in placements.load(root).items():
        if not (isinstance(key, str) and key.startswith("api_key|") and isinstance(entry, dict)):
            continue
        if any(isinstance(p, dict) and p.get("profile") == profile for p in entry.get("env") or []):
            out.add(key.split("|", 1)[1])
    return out


def env_names(home: Optional[Path], root: str, profile: str) -> list:
    """``[(name, saved_by_plugin)]`` of the ``.env`` lines that have a value and whose name is a secret by Hermes'
    rules or was saved there by this plugin. Each line is looked at for its name and whether its value is empty, then
    dropped; nothing of a value is kept."""
    if home is None or not (home / ".env").is_file():
        return []
    suffixes, password_names = _core_secret_rules()
    mine = _plugin_env_names(root, profile)
    seen: dict = {}
    with open(home / ".env", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            text = line.strip()
            line = ""
            if text.startswith("export "):
                text = text[7:].lstrip()
            name, sep, rest = text.partition("=")
            filled = bool(rest.strip().strip("\"'").strip())
            text = rest = ""
            name = name.strip()
            if not sep or not filled or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                continue
            if name in mine or name.upper().endswith(suffixes) or name.upper() in password_names:
                seen[name] = name in mine
    return sorted(seen.items())


def core_backends() -> list:
    """Hermes' enabled login backends (``agent.vault_backends.enabled_backends``): its own vault first."""
    from agent.vault_backends import enabled_backends
    return list(enabled_backends())


def backend_store_name(backend: Any) -> str:
    """The row name of a Hermes login backend: its own vault (``local``) is ``hermes_vault``."""
    name = str(getattr(backend, "name", "") or "")
    return "hermes_vault" if name == "local" else name


def backend_row(backend: Any) -> dict:
    """One Hermes login backend (docs/protocol.md 11.10): a locked one (``needs_unlock`` and not unlocked in this
    profile) is ``locked`` and is never asked for items; an open one lists its logins' metadata (no value)."""
    store = backend_store_name(backend)
    try:
        if getattr(backend, "needs_unlock", False) and not backend.is_unlocked():
            return _row_of(store, "locked", "vault_locked", None)
        metas = [m for m in backend.list_items() if getattr(m, "kind", None) == "login"]
    except Exception:  # health: allow BLE001 - the reason word only, never the backend's text
        return _row_of(store, "unavailable", "internal_error", None)
    row = _row_of(store, "ok", None, len(metas))
    row["items"] = [{"site": getattr(m, "origin", None), "identifier": getattr(m, "identifier", None),
                     "identifier_type": getattr(m, "identifier_type", None),
                     "has_otp": bool(getattr(m, "has_otp", False)), "saved_at": getattr(m, "created_at", None)}
                    for m in metas]
    return row


def collect_backends(deps: Deps) -> list:
    return [backend_row(b) for b in deps.backends()]


# --- the Aside vault ----------------------------------------------------------------------------------------------

def _aside_row(status: str, reason: Optional[str], count: Optional[int], vault=None, profiles=()) -> dict:
    return _row_of("aside_vault", status, reason, count, vault=vault, profiles=list(profiles),
                   identifier_visible=False)


def aside_index(folder: str, host: Optional[str] = None) -> Optional[tuple]:
    """``(item count, [site])`` of one Aside vault account from its item index ``vault.encrypted.db``. With a
    ``-wal`` file beside it (the app has it open) it is opened ``mode=ro``, which reads the write-ahead log and makes
    no new file (the side files are already there). Without one (the app is not running, everything is in the main
    file) it is opened ``immutable=1``: the same rows, and SQLite makes no ``-wal``/``-shm`` file in the vault folder
    (``mode=ro`` would make both and leave them). Only the ``items`` ids and ``state`` and the
    plain ``url_index.domain`` are read; an item whose ``state`` is not ``active`` is not counted (measured on the
    real file: ``active``). ``host``: only items with an address on that host or under it. ``None``: not readable."""
    db = Path(folder) / "vault.encrypted.db" if folder else None
    if db is None or not db.is_file():
        return (0, []) if db is not None and Path(folder).is_dir() else None
    from urllib.parse import quote
    try:
        live = Path(str(db) + "-wal").exists()
        con = sqlite3.connect(f"file:{quote(str(db))}?{'mode=ro' if live else 'immutable=1'}", uri=True, timeout=2.0)
        try:
            columns = [r[1] for r in con.execute("pragma table_info(items)")]
            where = ["i.state = 'active'"] if "state" in columns else []
            params: tuple = ()
            if host is not None:
                where.append("(lower(u.domain) = ? or lower(u.domain) like ?)")
                params = (host, "%." + host)
            cond = ("where " + " and ".join(where)) if where else ""
            if host is None:
                count = con.execute(f"select count(i.id) from items i {cond}").fetchone()[0]
            else:
                count = con.execute(f"select count(distinct i.id) from items i join url_index u on i.id = u.item_id "
                                    f"{cond}", params).fetchone()[0]
            sites = [r[0] for r in con.execute(
                f"select distinct u.domain from url_index u join items i on i.id = u.item_id {cond} "
                "order by u.domain", params) if isinstance(r[0], str) and r[0]]
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return int(count), sites


def collect_aside(deps: Deps) -> list:
    """One row per Aside vault account (docs/protocol.md 11.10): its 8-hex id, its profile names, the item count
    and sites from the index file. No vault screen, no ``aside repl``, no unlock; login ids are not in the index."""
    from . import aside
    if not deps.aside_enabled:
        return [_aside_row("not_set_up", "aside_vault_disabled", 0)]  # switched off: 0, as aside_not_found
    bin_path = aside.aside_bin()
    if not bin_path:
        return [_aside_row("not_set_up", "aside_not_found", 0)]
    try:
        vaults = aside.list_vaults(bin_path)
    except Exception:  # health: allow BLE001 - unreadable files count as no vault account
        vaults = []
    if not vaults:
        return [_aside_row("not_set_up", "no_vault_account", 0)]
    rows = []
    for v in vaults:
        got = aside_index(v.folder, deps.site)
        if got is None:
            rows.append(_aside_row("unavailable", "internal_error", None, v.id, v.profiles))
            continue
        row = _aside_row("ok", None, got[0], v.id, v.profiles)
        row["items"] = [{"site": s} for s in got[1]]
        rows.append(row)
    return rows


# --- other profiles: counts only --------------------------------------------------------------------------------

def other_profile_names(deps: Deps) -> list:
    from .profiles import list_profiles
    try:
        return [p for p in list_profiles(deps.hermes_root) if p != deps.profile]
    except ProfileError:
        return []


def other_vault_count(deps: Deps, home: Path, profile: str) -> Optional[int]:
    """The login count of another profile's Hermes vault: the storage process (``phase: "count"``) in that profile's
    home, so this process never loads another profile's vault key. ``None``: not known."""
    import uuid
    if deps.check_store is None:
        return None
    request = {"phase": "count", "kind": "inventory", "stores": [], "request_id": uuid.uuid4().hex, "profile": profile}
    try:
        raw = deps.check_store(home, request) or {}
    except Exception:  # health: allow BLE001 - not known
        return None
    line = (raw.get("count") or {}).get("hermes_vault") or {}
    count = line.get("count")
    return count if line.get("available") is True and isinstance(count, int) and not isinstance(count, bool) else None


OTHER_PROFILE_STORES = ("hermes_vault", "env", "keychain")


def other_profile_row(deps: Deps, profile: str, which=OTHER_PROFILE_STORES) -> dict:
    """``{"profile", "stores": [hermes_vault count, env count, keychain_file exists]}`` (docs/protocol.md 8.5,
    11.10); ``which`` picks among the three. The keychain file is only looked for on disk: never opened, probed or
    dumped."""
    try:
        home = resolve_profile_home(profile, deps.hermes_root)
    except ProfileError:
        home = None
    stores = []
    if "hermes_vault" in which:
        stores.append({"store": "hermes_vault", "count": other_vault_count(deps, home, profile) if home else None})
    if "env" in which:
        stores.append({"store": "env", "count": len(env_names(home, deps.hermes_root, profile)) if home else None})
    if "keychain" in which:
        stores.append({"store": "keychain_file", "count": None,
                       "exists": keychain_file.path_for(profile, keychain_dir=deps.keychain_dir).is_file()})
    return {"profile": profile, "stores": stores}


def collect_other_profiles(deps: Deps) -> list:
    return [other_profile_row(deps, p) for p in other_profile_names(deps)]


def collect_env(deps: Deps) -> dict:
    """This session's profile ``.env`` (docs/protocol.md 11.10): names only."""
    names = env_names(deps.home(), deps.hermes_root, deps.profile)
    row = _row_of("env", "ok", None, len(names))
    row["items"] = [{"env_var": n, "saved_by_plugin": mine} for n, mine in names]
    return row


# --- arguments ----------------------------------------------------------------------------------------------------

STORE_ARGS = ("hermes_vault", "env", "keychain", "aside_vault")
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


class ArgsError(ValueError):
    """``stores`` or ``site`` is not one the tool takes; nothing is read."""


def parse_site(site: Any) -> Optional[str]:
    """The host of ``site`` (a host name or an ``https://`` address), lower-cased, in its ASCII form; ``None`` when
    not given. :class:`ArgsError` otherwise."""
    if site is None:
        return None
    if not isinstance(site, str) or not site.strip():
        raise ArgsError("site")
    text = site.strip()
    if "://" in text:
        from urllib.parse import urlsplit

        from .command import https_origin
        origin = https_origin(text)
        if origin is None:
            raise ArgsError("site")
        text = urlsplit(origin).hostname or ""
    from .spec import SpecError, normalize_hostname
    try:
        host = normalize_hostname(text.rstrip("."))
    except SpecError:
        raise ArgsError("site") from None
    if not _HOST_RE.fullmatch(host):
        raise ArgsError("site")
    return host


def parse_stores(stores: Any, backend_names) -> Optional[list]:
    """The ``stores`` argument: ``None`` (or empty) for every store, else names of :data:`STORE_ARGS` and of the
    enabled Hermes login backends (``bitwarden``, ...; Hermes' own vault is ``hermes_vault``)."""
    if stores is None or stores == []:
        return None
    if not isinstance(stores, (list, tuple)):
        raise ArgsError("stores")
    allowed = set(STORE_ARGS) | {n for n in backend_names if n != "local"}
    out: list = []
    for s in stores:
        if not isinstance(s, str) or s not in allowed:
            raise ArgsError("stores")
        if s not in out:
            out.append(s)
    return out


# --- the whole collection -----------------------------------------------------------------------------------------

STORE_TIMEOUT_S = 20.0  # each store (one thread each); past it the row is unavailable / store_timeout
TOTAL_TIMEOUT_S = 30.0  # the whole collection, other profiles included (they share OTHER_PROFILE_WORKERS)
OTHER_PROFILE_WORKERS = 2  # storage processes started at once for other profiles' vault counts

NOTE = "결과에는 값이 없고, 로그인 아이디는 앞 두 글자 뒤를 `***`로 가렸습니다(이메일은 @ 앞부분만)."
VAULT_LOCKED_NOTE = ("잠긴 로그인 금고는 열지 않아 건수를 모릅니다. Bitwarden은 browser_credentials_unlock으로 연 뒤 "
                     "다시 조회할 수 있습니다.")
KEYCHAIN_NOTE = ("키체인은 잠겨 있어도 열지 않고 항목 이름만 읽어 셉니다(locked는 참고용). 키체인 항목에는 service와 "
                 "account 이름만 있고 사이트 주소나 로그인 아이디는 없습니다(이 플러그인 항목의 account는 고정값 "
                 "hermes-secure-input).")
TMP_LEFT_NOTE = ("남은 임시 키체인 항목이 있습니다. 사용자에게 README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 "
                 "지우라고 알리세요.")
ARGS_NOTE = ("stores나 site가 맞지 않아 아무것도 조회하지 않았습니다. stores는 hermes_vault, env, keychain, aside_vault와 "
             "켜진 본체 로그인 백엔드 이름(예: bitwarden)만 받고, site는 호스트 이름이나 https:// 주소로 적습니다.")


def _site_host(site: Any) -> Optional[str]:
    if not isinstance(site, str) or not site:
        return None
    from urllib.parse import urlsplit
    text = site if "://" in site else "https://" + site
    try:
        host = urlsplit(text).hostname
    except ValueError:
        return None
    return host.rstrip(".").lower() if host else None


def site_matches(site: Any, host: str) -> bool:
    """Is ``site`` (an origin or a bare domain) on ``host`` or one of its subdomains?"""
    h = _site_host(site)
    return h is not None and (h == host or h.endswith("." + host))


def _run_parallel(tasks: list) -> list:
    """``tasks``: ``[(seconds, fn, fallback)]``. Each ``fn()`` runs on its own thread (with this thread's context:
    the profile scope) and returns its rows; one that is still running after its seconds gives
    ``fallback("store_timeout")``, one that raised ``fallback("internal_error")``. Never raises."""
    import contextvars
    import threading
    import time
    start = time.monotonic()
    slots = []
    for seconds, fn, fallback in tasks:
        slot: dict = {}

        def run(fn=fn, slot=slot) -> None:
            try:
                slot["rows"] = fn()
            except BaseException:  # health: allow BLE001 - the reason word only, never the exception text
                slot["error"] = True

        ctx = contextvars.copy_context()
        t = threading.Thread(target=lambda ctx=ctx, run=run: ctx.run(run), name="browser-credentials-inventory", daemon=True)
        t.start()
        slots.append((start + seconds, t, slot, fallback))
    out = []
    for deadline, t, slot, fallback in slots:
        t.join(max(0.0, deadline - time.monotonic()))
        if t.is_alive():
            out.append(fallback("store_timeout"))
        elif "error" in slot or "rows" not in slot:
            out.append(fallback("internal_error"))
        else:
            out.append(slot["rows"])
    return out


def _failed(store: str, **extra):
    return lambda why: [_row_of(store, "unavailable", why, None, **extra)]


def refusal(profile: str, note: str = ARGS_NOTE) -> dict:
    return public({"success": False, "profile": profile, "filters": {"stores": None, "site": None}, "stores": [],
                   "other_profiles": [], "totals": {"counted": 0, "uncounted_stores": []}, "note": note})


def build(deps: Deps, stores: Any = None, site: Any = None) -> dict:
    """docs/protocol.md 11.10: check the arguments (nothing is read when they are wrong), run every chosen store on
    its own thread with its time limit, keep only ``site``'s items, add the totals and the note, and hand the result
    through :func:`public`."""
    import threading
    import time
    try:
        host = parse_site(site)
        backends_err = False
        try:  # the backend objects only (their names): nothing of a backend is read before the arguments pass
            backends = list(deps.backends())
        except Exception:  # health: allow BLE001 - Hermes' backends could not be listed
            backends, backends_err = [], True
        chosen = parse_stores(stores, [backend_store_name(b) for b in backends])
    except ArgsError:
        return refusal(deps.profile)
    deps.site = host

    def want(name: str) -> bool:  # a store outside enabled_stores has no row and no total (docs/protocol.md 11.14)
        return (chosen is None or name in chosen) and (deps.enabled is None or name in deps.enabled)

    timeout = STORE_TIMEOUT_S
    tasks: list = []
    if backends_err and want("hermes_vault"):
        tasks.append((0.0, lambda: [_row_of("hermes_vault", "unavailable", "internal_error", None)],
                      _failed("hermes_vault")))
    for b in backends:
        if want(backend_store_name(b)):
            tasks.append((timeout, lambda b=b: [backend_row(b)], _failed(backend_store_name(b))))
    if host is None and want("env"):
        tasks.append((timeout, lambda: [collect_env(deps)], _failed("env")))
    if host is None and want("keychain"):
        tasks.append((timeout, lambda: [collect_keychain_file(deps)],
                      _failed("keychain_file", name=keychain_file.name_for(deps.profile), locked=None, tmp_left=None)))
        tasks.append((timeout, lambda: [collect_keychain_default(deps)],
                      _failed("keychain_default", name=None, locked=None, other_items_count=None, tmp_left=None)))
    if want("aside_vault"):
        tasks.append((timeout, lambda: collect_aside(deps),
                      _failed("aside_vault", vault=None, profiles=[], identifier_visible=False)))
    which = [s for s in OTHER_PROFILE_STORES if want(s)]
    others = other_profile_names(deps) if host is None and which else []
    gate = threading.BoundedSemaphore(OTHER_PROFILE_WORKERS)
    total_deadline = time.monotonic() + TOTAL_TIMEOUT_S

    def other(profile: str) -> list:
        if not gate.acquire(timeout=max(0.0, total_deadline - time.monotonic())):
            raise TimeoutError
        try:
            return [other_profile_row(deps, profile, which)]
        finally:
            gate.release()

    def other_failed(profile: str):
        unknown = {"hermes_vault": {"store": "hermes_vault", "count": None}, "env": {"store": "env", "count": None},
                   "keychain": {"store": "keychain_file", "exists": None, "count": None}}
        return lambda why: [{"profile": profile, "stores": [unknown[s] for s in which]}]

    n_store = len(tasks)
    for p in others:
        tasks.append((TOTAL_TIMEOUT_S, lambda p=p: other(p), other_failed(p)))
    results = _run_parallel(tasks)
    rows = [r for got in results[:n_store] for r in got]
    other_rows = [r for got in results[n_store:] for r in got]
    if host is not None:
        for r in rows:
            if r.get("store") != "aside_vault" and r.get("status") == "ok":
                r["items"] = [i for i in r["items"] if site_matches(i.get("site"), host)]
                r["count"] = len(r["items"])
    counted = sum(r["count"] for r in rows if isinstance(r.get("count"), int) and not isinstance(r["count"], bool))
    uncounted: list = []
    for r in rows:
        if r.get("count") is None and r.get("store") not in uncounted:
            uncounted.append(r.get("store"))
    note = [NOTE]
    if any(r.get("status") == "locked" and r.get("reason") == "vault_locked" for r in rows):
        note.append(VAULT_LOCKED_NOTE)
    if any(r.get("store") in ("keychain_file", "keychain_default") and r.get("status") == "ok" for r in rows):
        note.append(KEYCHAIN_NOTE)
    if any(isinstance(r.get("tmp_left"), int) and r["tmp_left"] > 0 for r in rows):
        note.append(TMP_LEFT_NOTE)
    blk = sessions.block(sessions.login_sites(rows, host), files=deps.session_files, browser_kept=deps.browser_kept(),
                         site=host, now=deps.sessions_now)  # docs/protocol.md 11.15
    return public({"success": True, "profile": deps.profile, "filters": {"stores": chosen, "site": host},
                   "stores": rows, "other_profiles": other_rows,
                   "totals": {"counted": counted, "uncounted_stores": uncounted}, "note": " ".join(note),
                   "sessions": blk})


# --- the Slack text (the command's answer) --------------------------------------------------------------------

# Hermes' Slack adapter: one message is at most MAX_MESSAGE_LENGTH characters (plugins/platforms/slack/adapter.py).
TEXT_LIMIT = 39000
FOLD_AFTER = 20  # items shown per store; the rest is "외 N개", or "외 N곳" for the Aside vault's sites
BACKEND_NAMES_KO = {"hermes_vault": "Hermes vault", "bitwarden": "Bitwarden", "onepassword": "1Password",
                    "browser": "브라우저 프로필"}
OPEN_COMMANDS = {"bitwarden": "bitwarden-unlock"}  # a keychain row is never locked: it is read without opening
KEYCHAIN_LOCKED_KO = "잠겨 있어 열지 않고 이름만 읽었습니다"
SITE_LEFT_OUT_KO = "--site를 쓰면 사이트가 없는 저장소(.env와 키체인)와 다른 프로필은 보지 않습니다."
NOT_SET_UP_KO = {"aside_vault_disabled": "설정에서 꺼져 있어 보지 않았습니다", "aside_not_found": "Aside가 없습니다",
                 "no_vault_account": "연결된 금고 계정이 없습니다"}
SITE_STORES = ("aside_vault",)  # and every Hermes login backend
REASONS_KO = {"store_timeout": f"{STORE_TIMEOUT_S:g}초 안에 답이 없음"}


def _store_ko(row: dict) -> str:
    store = row.get("store")
    if store == "env":
        return ".env"
    if store == "keychain_file":
        return f"프로필 키체인 {row.get('name')}"
    if store == "keychain_default":
        return f"기본 키체인 {row.get('name') or ''}".strip()
    if store == "aside_vault":
        profiles = ", ".join(row.get("profiles") or [])
        return "Aside 금고" + (f" {row['vault']}" if row.get("vault") else "") + (f"({profiles})" if profiles else "")
    return BACKEND_NAMES_KO.get(store, str(store))


def _code(value: Any) -> str:
    """One inline code span: Slack's formatter (format_message) leaves a `...` span alone, so the three stars of a
    masked id and the underscores of a name are not read as emphasis. A backtick inside would end the span early,
    so it is dropped."""
    inner = str(value if value is not None else "").replace("`", "")
    return f"`{inner}`" if inner else "``"


def _short_status_ko(row: dict) -> str:
    """The state in the summary line: a count, or one short word."""
    status = row.get("status")
    if status == "ok":
        return f"{row.get('count')}개"
    if status == "locked":
        return "잠김"
    if status == "not_set_up":
        return "없음"
    return "확인 못함"


def _status_ko(row: dict, prefix: str) -> str:
    status, reason = row.get("status"), row.get("reason")
    if status == "ok":
        return f"{row.get('count')}개"
    if status == "locked":
        cmd = OPEN_COMMANDS.get(row.get("store"))
        return "잠김, 건수 모름" + (f". {prefix}browser-credentials {cmd}으로 연 뒤 다시 조회하세요" if cmd else "")
    if status == "not_set_up":
        return NOT_SET_UP_KO.get(reason, "아직 없습니다(0개)")
    return (f"확인하지 못했습니다(사유 {reason}" + (f", {REASONS_KO[reason]})" if reason in REASONS_KO else ")")
            + ". 다시 조회해 보세요")


def _item_ko(row: dict, item: dict) -> str:
    store = row.get("store")
    if store == "env":
        return _code(item.get("env_var")) + (" (이 플러그인이 저장)" if item.get("saved_by_plugin") else "")
    if store in ("keychain_file", "keychain_default"):
        extra = [f"계정 {_code(item.get('account'))}"] + (["허용 목록 항목"] if item.get("listed") else [])
        return f"{_code(item.get('service'))} ({', '.join(extra)})"
    parts = [str(item.get("site") or "사이트 없음")]
    if item.get("identifier"):
        parts.append(_code(item["identifier"]))
    if item.get("has_otp"):
        parts.append("(2차 인증 키 있음)")
    from .usage import item_text
    return " ".join(parts) + item_text(item) + (f", {item['usable']}" if item.get("usable") else "")


def _store_block(row: dict, prefix: str, fold: int) -> list:
    head = f"[{_store_ko(row)}] {_status_ko(row, prefix)}"
    if row.get("store") in ("keychain_file", "keychain_default") and row.get("locked") is True:
        head += f", {KEYCHAIN_LOCKED_KO}"
    if row.get("store") == "keychain_default" and isinstance(row.get("other_items_count"), int):
        head += f", 다른 프로그램 항목 {row['other_items_count']}개는 이름을 보이지 않고 합계에 넣지 않습니다"
    if row.get("store") == "aside_vault" and row.get("status") == "ok":
        head += (f", 사이트 {len(row.get('items') or [])}곳(한 사이트에 항목이 여럿이거나 주소 없는 항목이 있으면 항목 수와 "
                 "다릅니다), 아이디는 보이지 않습니다")
    lines = [head]
    items = row.get("items") or []
    lines += [f"- {_item_ko(row, i)}" for i in items[:fold]]
    if len(items) > fold:
        unit = "곳" if row.get("store") == "aside_vault" else "개"  # only the Aside vault lists sites
        lines.append(f"- 외 {len(items) - fold}{unit}")
    if isinstance(row.get("tmp_left"), int) and row["tmp_left"] > 0:
        lines.append(f"남은 임시 키체인 항목 {row['tmp_left']}개(합계에 넣지 않음): browser-credentials README의 "
                     "'남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요.")
    return lines


def _other_ko(profile: dict) -> str:
    parts = []
    for s in profile.get("stores") or []:
        if s.get("store") == "keychain_file":
            parts.append("키체인 파일 " + ("있음(건수 모름)" if s.get("exists") else
                                         "없음" if s.get("exists") is False else "확인하지 못함"))
        else:
            name = BACKEND_NAMES_KO.get(s.get("store"), ".env" if s.get("store") == "env" else str(s.get("store")))
            parts.append(f"{name} " + (f"{s['count']}개" if isinstance(s.get("count"), int) else "건수 모름"))
    return f"{profile.get('profile')}: " + ", ".join(parts)


def _text(result: dict, prefix: str, fold: int) -> str:
    rows = result.get("stores") or []
    totals = result.get("totals") or {}
    head = f"저장된 자격증명 목록(프로필 {result.get('profile')})"
    if (result.get("filters") or {}).get("site"):
        head += f", 사이트 {result['filters']['site']}"
    uncounted = [_store_ko(r) for r in rows if r.get("count") is None]  # named as their rows are
    from .usage import list_head_lines
    lines = [head, *list_head_lines(result.get("usage"), prefix),
             f"합계 {totals.get('counted')}개(아래 저장소 줄의 개수를 더한 값)" + (
                 f". 건수를 모르는 저장소: {', '.join(uncounted)}" if uncounted else "")]
    lines.append(", ".join(f"{_store_ko(r)} {_short_status_ko(r)}" for r in rows))
    lines.append("")
    if not rows and (result.get("filters") or {}).get("site"):
        lines.append(SITE_LEFT_OUT_KO)  # every chosen store has no sites: say why nothing is listed
    for r in rows:
        lines += _store_block(r, prefix, fold)
    others = result.get("other_profiles") or []
    if others:
        lines.append("")
        lines.append("다른 프로필(건수만, 합계에 넣지 않음): " + "; ".join(_other_ko(p) for p in others))
    session_lines = sessions.text_lines(result.get("sessions"), prefix, fold)  # docs/protocol.md 11.15
    if session_lines:
        lines += [""] + session_lines
    lines.append("")
    lines.append(NOTE)  # the result's note speaks to the agent; the blocks above already say what to do
    return "\n".join(lines)


def slack_text(result: dict, prefix: str = "!") -> str:
    """The command's answer, made from the same (public) result: totals first, one block per store, other profiles'
    counts last. Long stores fold to :data:`FOLD_AFTER` items; the whole stays within :data:`TEXT_LIMIT`."""
    result = public(result)
    if not result["success"]:
        return str(result["note"])
    for fold in (FOLD_AFTER, 10, 5, 0):
        text = _text(result, prefix, fold)
        if len(text) <= TEXT_LIMIT:
            return text
    cut = "\n... 글이 길어 나머지를 줄였습니다."
    return text[:TEXT_LIMIT - len(cut)].rsplit("\n", 1)[0] + cut
