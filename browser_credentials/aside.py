"""The shared Aside part (docs/protocol.md 11.9): find ``aside``, read the vault accounts, run one vault-screen
statement through ``aside repl`` and clean the cache files the vault extension leaves.

Aside is a browser with a password manager ("Aside Vault"). Its CLI has no vault command: the only way in is
``aside --account uN repl`` opening the vault extension's page (:data:`POPUP_URL`) in an Aside tab and working it by
accessibility names. Facts this module is built on (measured with ``aside`` CLI 1.26.x):

- ``repl`` run with a pipe runs nothing before its standard input ends; one line is one statement. A value (a
  password) goes in that line on standard input only, never in the arguments or the environment.
- Opening the vault page makes the extension's service worker cache item answers (passwords in clear) under
  ``<cache root>/<profile folder>/Cache/Cache_Data/``, keyed ``http://127.0.0.1:<port>/trpc/passwordManager.*``. A
  tab cannot stop it, so every operation here that opened the page removes, afterwards, the cache files changed since
  it started whose key is such an address (:func:`clean_cache`); files older than the operation are never touched.
- Profiles and vault accounts: ``<aside home>/accounts.json`` ``profileAccountBindings[<profile uuid>]`` holds the
  app account (``accountId`` N, CLI ``--account uN``) and ``profilePath``; ``<aside home>/password-manager/
  accounts.json`` ``connections[]`` ties an app account (``profileId: "app-account:N"``) to a vault account
  (``pwmAccountId``); ``accounts[]`` has ``syncEnabled``, ``email``, ``name``. A profile's readable name is the
  ``label`` of ``aside --account uN host profiles --json``.

Nothing outside this module sees a real vault account id, app account id or profile uuid: a vault is known by
:attr:`Vault.id` (the first 8 hex digits of the SHA-256 of its vault account id) and its profile labels. The vault
account's e-mail (:attr:`Vault.account`) only goes to the one-time page's open answer.

Tests replace the executable and the three folders with ``BROWSER_CREDENTIALS_ASIDE_BIN``, ``BROWSER_CREDENTIALS_ASIDE_HOME``,
``BROWSER_CREDENTIALS_ASIDE_CACHE_DIR`` and ``BROWSER_CREDENTIALS_ASIDE_SUPPORT_DIR``.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import quote, quote_plus

from . import compat

log = logging.getLogger(__name__)

POPUP_URL = "chrome-extension://clcdgiameigmljcbkkcbjiljinmfkncl/popup.html"
STATEMENT_TIMEOUT_S = 45.0  # one statement (measured: longest normal run 14.1 s, Aside's own page wait 30 s)
LOCK_WAIT_S = 30.0  # one vault-screen operation at a time; past this the caller answers busy
HOST_PROFILES_TIMEOUT_S = 15.0
CACHE_SETTLE_S = 1.0  # after the first removal, wait this long and sweep once more (late service-worker writes)
UNLOCK_WAIT_MS = 6000  # after Enter on the lock screen, as the measured unlock script did
CACHE_HEAD_BYTES = 4096
MAX_VALUE_SCAN_BYTES = 64 * 1024 * 1024
# The cache key of an item answer: http://127.0.0.1[:port]/trpc/passwordManager.<procedure>
CACHE_KEY_RE = re.compile(rb"https?://127\.0\.0\.1(?::\d+)?/trpc/passwordManager\.")
_MARK_RE = re.compile(r"^.*?M_([A-Z_]+):(.*)$")
_WORD_RE = re.compile(r"[a-z0-9_]{1,40}")
LOCK_STATES = ("locked", "unlocked", "native_auth_required", "unknown")


class AsideBusy(Exception):
    """Another Aside vault-screen operation of this plugin holds the lock past :data:`LOCK_WAIT_S`."""


# --- places ------------------------------------------------------------------------------------------------

def _env_path(name: str, default: Path) -> Path:
    """``BROWSER_CREDENTIALS_<name>`` (else the 0.8.x ``SECURE_INPUT_<name>``) when set, else ``default``."""
    value = compat.env_value(name)
    return Path(value) if value else default


def aside_home() -> Path:
    return _env_path("ASIDE_HOME", Path.home() / ".aside")


def caches_root() -> Path:
    return _env_path("ASIDE_CACHE_DIR", Path.home() / "Library" / "Caches" / "Aside")


def support_root() -> Path:
    return _env_path("ASIDE_SUPPORT_DIR", Path.home() / "Library" / "Application Support" / "Aside")


def aside_bin() -> Optional[str]:
    """``BROWSER_CREDENTIALS_ASIDE_BIN`` when set (``None`` if no file is there), else ``aside`` on ``PATH``."""
    explicit = compat.env_value("ASIDE_BIN")
    if explicit:
        return explicit if os.path.isfile(explicit) and os.access(explicit, os.X_OK) else None
    return shutil.which("aside")


# --- vault accounts ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Vault:
    """One Aside vault account and the browser profiles connected to it."""
    id: str
    profiles: tuple
    account: str = field(repr=False)  # e-mail, else name: only for the page's open answer
    cli_account: str = ""  # "uN" of the lowest connected app account: the one statements run in
    cli_accounts: tuple = ()
    profile_paths: tuple = ()
    sync: bool = False
    # The vault account's own folder (``password-manager/accounts/<real id>``): its audit log and item index. It
    # holds the real id, so it is kept out of repr(), public() and choice().
    folder: str = field(default="", repr=False)

    def public(self) -> dict:
        """What a tool result, a log line or the audit log may carry."""
        return {"id": self.id, "profiles": list(self.profiles)}

    def choice(self) -> dict:
        """One ``aside.choices`` entry of a request spec (docs/protocol.md 2)."""
        return {"id": self.id, "profiles": list(self.profiles), "account": self.account, "sync": self.sync}


def vault_id(pwm_account_id: str) -> str:
    return hashlib.sha256(pwm_account_id.encode("utf-8")).hexdigest()[:8]


def _read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _app_number(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        m = re.fullmatch(r"(?:app-account:)?(\d{1,6})", value)
        return int(m.group(1)) if m else None
    return None


def host_profiles(bin_path: Optional[str], n: Optional[int]) -> Optional[dict]:
    """``{"labels": [...], "connected": bool}`` from ``aside [--account uN] host profiles --json``; ``None`` when it
    gives no readable answer. Opens no vault screen."""
    if not bin_path:
        return None
    argv = [bin_path] + (["--account", f"u{n}"] if n is not None else []) + ["host", "profiles", "--json"]
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=HOST_PROFILES_TIMEOUT_S, check=False)
        data = json.loads(proc.stdout or "null") if proc.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    rows = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    labels = [r["label"] for r in rows if isinstance(r, dict) and isinstance(r.get("label"), str) and r["label"]]
    connected = any(isinstance(r, dict) and r.get("connected") is True for r in rows)
    return {"labels": labels, "connected": connected}


def _app_accounts() -> list[int]:
    app = _read_json(aside_home() / "accounts.json") or {}
    numbers = {_app_number(a.get("id")) for a in app.get("accounts") or [] if isinstance(a, dict)}
    for b in (app.get("profileAccountBindings") or {}).values():
        if isinstance(b, dict):
            numbers.add(_app_number(b.get("accountId")))
    return sorted(n for n in numbers if n is not None)


def app_running(bin_path: Optional[str] = None) -> bool:
    """Is the Aside app up with a browser window (some profile ``connected``)? Asked through ``host profiles``."""
    bin_path = bin_path or aside_bin()
    numbers = _app_accounts() or [None]
    for n in numbers:
        got = host_profiles(bin_path, n)
        if got is not None and got["connected"]:
            return True
    return False


def list_vaults(bin_path: Optional[str] = None) -> list[Vault]:
    """The vault accounts connected to some browser profile, in the order of their lowest app account; profiles
    without a vault are left out; missing or unreadable files give ``[]``. Opens no vault screen."""
    bin_path = bin_path or aside_bin()
    app = _read_json(aside_home() / "accounts.json")
    pm = _read_json(aside_home() / "password-manager" / "accounts.json")
    if app is None or pm is None:
        return []
    paths: dict[int, list] = {}

    def index(b: dict) -> int:
        i = b.get("profileIndex")
        return i if isinstance(i, int) else 0

    for b in sorted((b for b in (app.get("profileAccountBindings") or {}).values() if isinstance(b, dict)), key=index):
        n = _app_number(b.get("accountId"))
        path = b.get("profilePath")
        if n is not None and isinstance(path, str) and path:
            paths.setdefault(n, []).append(os.path.basename(path.rstrip("/")))
    accounts = {a.get("id"): a for a in pm.get("accounts") or [] if isinstance(a, dict) and isinstance(a.get("id"), str)}
    by_vault: dict[str, list] = {}
    for c in pm.get("connections") or []:
        if not isinstance(c, dict):
            continue
        n, pwm = _app_number(c.get("profileId")), c.get("pwmAccountId")
        if n is None or not isinstance(pwm, str) or not pwm:
            continue
        by_vault.setdefault(pwm, [])
        if n not in by_vault[pwm]:
            by_vault[pwm].append(n)
    out = []
    for pwm, numbers in sorted(by_vault.items(), key=lambda kv: min(kv[1])):
        numbers = sorted(numbers)
        labels, folders = [], []
        for n in numbers:
            got = host_profiles(bin_path, n)
            names = (got or {}).get("labels") or paths.get(n) or []
            labels.extend(x for x in names if x not in labels)
            folders.extend(x for x in paths.get(n, []) if x not in folders)
        acc = accounts.get(pwm) or {}
        who = acc.get("email") if isinstance(acc.get("email"), str) and acc.get("email") else acc.get("name")
        out.append(Vault(id=vault_id(pwm), profiles=tuple(labels), account=who if isinstance(who, str) else "",
                         cli_account=f"u{numbers[0]}", cli_accounts=tuple(f"u{n}" for n in numbers),
                         profile_paths=tuple(folders), sync=acc.get("syncEnabled") is True,
                         folder=str(aside_home() / "password-manager" / "accounts" / pwm)))
    return out


# --- the vault account's own files (no vault screen) -------------------------------------------------------

def host_item_ids(vault: Vault, host: str) -> Optional[set]:
    """The ids of the vault account's items whose ``url_index.domain`` is ``host`` (the item index is plain text in
    ``vault.encrypted.db``); ``None`` when it cannot be read. Opened ``mode=ro`` (not ``immutable``, which skips the
    write-ahead log and gives old answers)."""
    db = Path(vault.folder) / "vault.encrypted.db" if vault.folder else None
    if db is None or not db.is_file():
        return set() if db is not None and Path(vault.folder).is_dir() else None
    try:
        con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = con.execute("select distinct item_id from url_index where domain = ?", (host,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return {r[0] for r in rows if isinstance(r[0], str)}


def route_ids(vault: Vault, ids: Iterable[str]) -> list:
    """The vault screen's own ids of ``ids`` (index item ids): ``<vault account id>/<item id>``. The vault page's
    item and edit routes (``#/popup/vault?id=...``) look items up by this form; a bare item id opens an empty edit
    form (measured on the real screen)."""
    acc = Path(vault.folder).name if vault.folder else ""
    return [f"{acc}/{i}" if acc else str(i) for i in ids]


def host_item_count(vault: Vault, host: str) -> Optional[int]:
    """How many of the vault account's items are for ``host`` (``None``: not readable)."""
    ids = host_item_ids(vault, host)
    return None if ids is None else len(ids)


AUDIT_TYPES = ("item_created", "item_updated", "item_deleted")


def audit_events(vault: Vault, since_ms: int) -> list[dict]:
    """The vault account's audit-log lines of :data:`AUDIT_TYPES` at or after ``since_ms``: ``{"type",
    "itemTitle", "itemId", "ts"}`` only. The files are split by local date; the file of ``since_ms``'s date and of
    the next date are read (a request that crosses midnight)."""
    if not vault.folder:
        return []
    logs = Path(vault.folder) / "audit-logs"
    days = []
    for offset in (0, 1):
        day = time.strftime("%Y-%m-%d", time.localtime(since_ms / 1000 + 86400 * offset))
        if day not in days:
            days.append(day)
    out = []
    for day in days:
        try:
            text = (logs / f"{day}.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for raw in text.splitlines():
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(ev, dict) or ev.get("type") not in AUDIT_TYPES:
                continue
            ts = ev.get("ts")
            if not isinstance(ts, int) or isinstance(ts, bool) or ts < since_ms:
                continue
            out.append({"type": ev["type"], "itemTitle": ev.get("itemTitle"), "itemId": ev.get("itemId"), "ts": ts})
    return out


# --- statements --------------------------------------------------------------------------------------------

_J = json.dumps
# Read only structural state from the known extension document, never translated text.
# Probe the protected route so the extension's beforeLoad guard chooses auth/setup/vault.
_GUARDED_URL = POPUP_URL + "#/popup/vault"
_LOCK_PROBE = " ".join("""(() => {
    const u = new URL(location.href), expected = new URL(__POPUP__);
    if (u.protocol !== expected.protocol || u.hostname !== expected.hostname
        || u.pathname !== expected.pathname || u.search || u.username || u.password || u.port
        || document.readyState !== 'complete' || !document.body) return 'unknown';
    const visible = (e) => {
        if (!e || !e.isConnected || !e.getClientRects().length) return false;
        for (let n = e; n; n = n.parentElement) {
            const s = getComputedStyle(n);
            if (n.hidden || n.hasAttribute('inert') || n.getAttribute('aria-hidden') === 'true'
                || s.display === 'none' || s.visibility !== 'visible' || Number(s.opacity) === 0) return false;
        }
        const r = e.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    };
    if (!visible(document.body) || !document.body.children.length
        || [...document.querySelectorAll('[aria-busy=true],[role=progressbar],[role=alert],[role=dialog]')]
            .some(visible)) return 'unknown';
    /* Find positive CURRENT mode evidence independently of button selectors or
       the selected button's Fiber. Broken controls must not expose the ordinary
       password/search branches. Inspect only structural props, never hooks. */
    const nodes = [...document.querySelectorAll('*')];
    if (nodes.length > 2000) return 'unknown';
    const roots = new Set(), nativeModes = [];
    for (const e of nodes) {
        for (const k of Object.keys(e).filter(k => k.startsWith('__reactContainer$')
            || k.startsWith('__reactFiber$'))) {
            let top = e[k], depth = 0;
            while (top && top.return && depth++ < 128) top = top.return;
            if (top && !top.return && top.stateNode && top.stateNode.current)
                roots.add(top.stateNode.current);
        }
    }
    for (const root of roots) {
        const stack = [root], seen = new Set();
        while (stack.length) {
            const f = stack.pop();
            if (seen.has(f) || seen.size >= 2000) return 'unknown';
            seen.add(f);
            const p = f.memoizedProps;
            if (typeof f.type === 'function' && p && p.state && p.standalone === false
                && p.state.kind === 'keyless' && p.state.locked === true
                && typeof p.onUnlocked === 'function') nativeModes.push(f);
            if (f.sibling) stack.push(f.sibling);
            if (f.child) stack.push(f.child);
        }
    }
    const nativeContainer = (b) => {
        /* Shipped keyless props bind the mode to this button, not its label.
           Missing/uncommitted React internals fail closed. Follow the CURRENT
           root; React may leave a stale alternate on a reused DOM node.
           Read only kind/locked/standalone, never hooks/account data/values. */
        const keys = Object.keys(b).filter(k => k.startsWith('__reactFiber$'));
        if (keys.length !== 1) return null;
        let top = b[keys[0]], depth = 0;
        while (top && top.return && depth++ < 128) top = top.return;
        if (!top || top.return || !top.stateNode || !top.stateNode.current) return null;
        const stack = [top.stateNode.current]; let found = null, visited = 0;
        while (stack.length && visited++ < 2000) {
            const f = stack.pop();
            if (f.stateNode === b) { found = f; break; }
            if (f.sibling) stack.push(f.sibling);
            if (f.child) stack.push(f.child);
        }
        let mode = null; depth = 0;
        for (let f = found; f && depth++ < 128; f = f.return) {
            const p = f.memoizedProps;
            if (typeof f.type === 'function' && p && p.state && p.standalone === false
                && p.state.kind === 'keyless' && p.state.locked === true
                && typeof p.onUnlocked === 'function') {
                if (mode || p !== f.pendingProps) return null;
                mode = f;
            }
        }
        const container = mode && mode.child && mode.child.stateNode;
        return container && container === b.parentElement && container.ownerDocument === document ? container : null;
    };
    const buttons = [...document.querySelectorAll('button[data-slot="button"]')];
    const native = buttons.map(b => ({b, container: nativeContainer(b)})).filter(x => x.container);
    const fields = [...document.querySelectorAll('input[type=password]')];
    if (nativeModes.length || native.length) {
        /* Positive mode evidence blocks ordinary branches even if its controls
           are malformed. Native mode never authorizes password input/access. */
        if (nativeModes.length !== 1 || nativeModes[0].memoizedProps !== nativeModes[0].pendingProps
            || u.hash !== '#/popup/authentication' || native.length !== 1 || buttons.length !== 1
            || document.querySelectorAll('input,textarea,form').length) return 'unknown';
        const {b, container} = native[0], spinners = b.querySelectorAll('svg.animate-spin');
        if (visible(b) && visible(container) && container.querySelectorAll('button').length === 1
            && spinners.length <= 1 && b.disabled === (spinners.length === 1)
            && b.getAttribute('aria-disabled') !== 'true') return 'native_auth_required';
        return 'unknown';
    }
    if (u.hash === '#/popup/vault' && fields.length === 0) {
        /* Shipped vault search structure includes empty vaults; never label text.
           A nonempty React root at the requested route is not authenticated UI. */
        const search = [...document.querySelectorAll(
            '[data-slot="input-group"] input[data-slot="input-group-control"][aria-label]')];
        if (search.length === 1) {
            const p = search[0], group = p.closest('[data-slot="input-group"]');
            if (p.ownerDocument === document && p.type === 'text' && visible(p)
                && visible(group) && !p.disabled && !p.readOnly) return 'unlocked';
        }
    }
    if (u.hash === '#/popup/authentication' && fields.length === 1) {
        const p = fields[0], forms = [...document.querySelectorAll('form')];
        if (forms.length === 1 && p.form === forms[0] && p.ownerDocument === document
            && visible(p) && visible(p.form) && !p.disabled && !p.readOnly
            && p.getAttribute('autocomplete') !== 'new-password') return 'locked';
    }
    return 'unknown';
})()""".splitlines()).replace("__POPUP__", _J(POPUP_URL))
# At most 21 observations / 4 seconds of settling sleeps, inside the CLI's 45 s
# timeout. Three equal known observations (400 ms apart in total) avoid accepting
# the requested hash before the asynchronous route guard/form has rendered.
_HELPERS = (f"const __probe = async () => await v.evaluate({_J(_LOCK_PROBE)});"
            "const __lockState = async () => { let last = 'unknown', same = 0;"
            " for (let i = 0; i < 21; i++) { let state;"
            "  try { state = await __probe(); } catch (e) { return 'unknown'; }"
            "  same = state !== 'unknown' && state === last ? same + 1 : 1; last = state;"
            "  if ((state === 'locked' || state === 'unlocked' || state === 'native_auth_required') && same >= 3) return state;"
            "  if (i < 20) await sleep(200); } return 'unknown'; };")
# The extension's lock message (background.js: chrome.runtime.onMessage, command "lockVault"; the same handler its
# toolbar menu and lock shortcut use). Answers {success: true} once this profile's vault account is locked.
_LOCK_SEND = ("(async () => { try { const r = await chrome.runtime.sendMessage({command: 'lockVault'});"
              " return !!(r && r.success === true); } catch (e) { return false; } })()")
_ACOFF = ("await v.evaluate(\"(() => { for (const e of document.querySelectorAll('form,input,textarea')) "
          "e.setAttribute('autocomplete','off'); return 1; })()\");")



# --- the vault's edit screen, by structure ------------------------------------------------------------------------
# Every element of the vault screen is found by what the extension's code gives it (read from the Aside Vault
# extension bundle, the design's bundle scan; not yet measured on a real screen): the edit form's id, its inputs'
# name attributes, the Save button's type and form attributes, button order and the field menu's order. No label,
# button text or accessibility name is used, so the screen in any language works the same; when the structure is not
# there the statement stops (M_STOP:screen_changed) before it types anything. Edit screens are opened by address.
_NEW_LOGIN_URL = POPUP_URL + "#/popup/vault?mode=edit&draftCategory=001"  # 001: the extension's login category
_EDIT_URL_JS = "__P + '#/popup/vault?id=' + encodeURIComponent(__id) + '&mode=edit'"
_FORM = "form#edit-form"
_FIELDS = {"label": "title", "identifier": "loginPrimary.username", "password": "loginPrimary.password",
           "origin": "loginPrimary.urls.0.url"}
_SAVE_BUTTON = 'button[type="submit"][form="edit-form"]'
OTP_MENU_ITEMS = 8  # the field kinds' menu: string, concealed, email, url, phone, date, monthYear, totp (the last)


def _field(name: str) -> str:
    return f'{_FORM} input[name="{name}"]'


# The edit form is open: one form#edit-form holding each of the four login inputs once.
_FORM_OK = ("(() => { const f = document.querySelectorAll('form#edit-form'); return f.length === 1 && "
            + _J(list(_FIELDS.values())) + ".every((n) => f[0].querySelectorAll('input[name=\"' + n + '\"]')"
            ".length === 1); })()")
# An opened item's edit form, read inside the page: 'changed' (not the expected form), 'unreadable' (an address that
# does not parse, or none), 'hit' (the request's id and one address on exactly the request's host) or 'miss'. Only
# the word leaves the page.
_CHECK_FN = (
    "(host, ident) => { const f = document.querySelectorAll('form#edit-form');"
    " if (f.length !== 1 || !" + _J(list(_FIELDS.values())) + ".every((n) =>"
    " f[0].querySelectorAll('input[name=\"' + n + '\"]').length === 1)) return 'changed';"
    " const hs = []; for (const e of f[0].querySelectorAll('input[name^=\"loginPrimary.urls.\"][name$=\".url\"]')) {"
    "  const w = String(e.value || '').trim(); let u = null;"
    "  try { u = new URL(w); } catch (x) { try { u = new URL('https://' + w); } catch (y) {} }"
    "  if (!w || !u || !u.hostname) return 'unreadable'; hs.push(u.hostname.toLowerCase()); }"
    " if (!hs.length) return 'unreadable';"
    " return f[0].querySelector('input[name=\"loginPrimary.username\"]').value === ident && hs.includes(host)"
    " ? 'hit' : 'miss'; }")

# The authenticator key: the login form has no field of its own. The section button is the form's last
# button[type=button] (the extension draws credentials, websites, sections, then the add area); the field button is
# the last button[type=button] inside the section that click made; the field kind is the 8th menu item (totp), and
# only when the menu has exactly 8. The key goes into the one input that was not there before.
_CLEAR = "document.querySelectorAll('[data-hsi-click]').forEach((e) => e.removeAttribute('data-hsi-click'));"
_OTP_STEPS = (
    "(() => { " + _CLEAR + " const f = document.querySelectorAll('form#edit-form'); if (f.length !== 1) return false;"
    " const b = [...f[0].querySelectorAll('button[type=\"button\"]')]; if (!b.length) return false;"
    " for (const e of f[0].querySelectorAll('*')) e.setAttribute('data-hsi-old', '1');"
    " b[b.length - 1].setAttribute('data-hsi-click', '1'); return true; })()",
    "(() => { " + _CLEAR + " const f = document.querySelectorAll('form#edit-form'); if (f.length !== 1) return false;"
    " const roots = [...f[0].querySelectorAll('*')].filter((e) => !e.hasAttribute('data-hsi-old')"
    "  && (e.parentElement === f[0] || e.parentElement.hasAttribute('data-hsi-old')));"
    " if (roots.length !== 1) return false;"
    " const b = roots[0].matches && roots[0].matches('button[type=\"button\"]') ? [roots[0]]"
    "  : [...roots[0].querySelectorAll('button[type=\"button\"]')];"
    " if (!b.length) return false; b[b.length - 1].setAttribute('data-hsi-click', '1'); return true; })()",
    "(() => { " + _CLEAR + " const m = [...document.querySelectorAll('[role=\"menuitem\"]')];"
    f" if (m.length !== {OTP_MENU_ITEMS}) return false;"
    " for (const e of document.querySelectorAll('input,textarea')) e.setAttribute('data-hsi-old', '1');"
    f" m[{OTP_MENU_ITEMS - 1}].setAttribute('data-hsi-click', '1'); return true; }})()",
)
_FILL_OTP = (
    "const __fillOtp = async (k) => {"
    + "".join(f" if (!(await v.evaluate({_J(s)}))) return false;"
              " await v.locator('[data-hsi-click]').click(); await sleep(900);" for s in _OTP_STEPS)
    + " const n = await v.evaluate(\"(() => { const n = [...document.querySelectorAll('input,textarea')]"
    ".filter(e => !e.hasAttribute('data-hsi-old')); n.forEach(e => e.setAttribute('autocomplete','off'));"
    " if (n.length) n[n.length-1].setAttribute('data-hsi-otp','1'); return n.length; })()\");"
    " if (!n) return false; await v.locator('[data-hsi-otp]').fill(k); await sleep(400); return true; };")


MAX_SAME_ID_CANDIDATES = 3  # the host's items (from the vault account's index) whose edit form is opened and read

# The same-id check (docs/protocol.md 9.4 step 2). The candidates are the ids of the vault account's items for the
# host, from its index file (``host_item_ids``), not from the screen: no search box, no list row text. Each one's edit
# form is opened by address (every field marked autocomplete=off) and counts only when its user name is the request's
# id and one stored address has exactly the request's host. A candidate that is not edited is left without Save
# (measured: no audit line). The item to edit is checked last, so its password is typed into the very form whose host
# was read. More than MAX_SAME_ID_CANDIDATES, or an unreadable index: unverified, nothing opened.
_SAME_ID = (
    f"const __MAXC = {MAX_SAME_ID_CANDIDATES}; const __P = {_J(POPUP_URL)};"
    "const __check = async (__id) => { await v.goto(" + _EDIT_URL_JS + "); __form = true; await sleep(1200);"
    + _ACOFF + " return await v.evaluate('(' + " + _J(_CHECK_FN) + " + ')(' + JSON.stringify(__a.host) + ', '"
    " + JSON.stringify(__a.identifier) + ')'); };"
    "const __verdict = (r) => r === 'changed' ? 'screen_changed' : 'unverified';"
    "if (Array.isArray(__IDS)) console.log('M_CAND:' + __IDS.length);"
    "if (!Array.isArray(__IDS) || __IDS.length > __MAXC) __stop = 'unverified';"
    "const __hits = []; let __at = -1;"
    "for (let i = 0; !__stop && i < __IDS.length; i++) { const r = await __check(__IDS[i]); __at = i;"
    " if (r === 'hit') __hits.push(i); else if (r !== 'miss') __stop = __verdict(r); }"
    "if (!__stop) { console.log('M_SAME:' + __hits.length);"
    " if (__hits.length > 1) __stop = 'ambiguous';"
    " else if (__hits.length === 1 && !__OVERWRITE__) __stop = 'exists';"
    " else if (__hits.length === 1) {"
    "  if (__at !== __hits[0]) { const r = await __check(__IDS[__hits[0]]); if (r !== 'hit') __stop = __verdict(r); }"
    "  if (!__stop) __row = __IDS[__hits[0]]; } }")


def _save_body(overwrite: bool, deadline_ms: int) -> str:
    """The ``save`` op: the same-id check on the host's items from the index (each candidate's edit form read for its
    user name and host), then add (the new-login form by address) or edit, then a self-check of the deadline right
    before Save. Marks: ``M_STATE``, ``M_CAND``, ``M_SAME``, ``M_ACTION:add|edit``, ``M_OTP:saved|none``,
    ``M_STOP:<word>`` (stopped before Save; ``screen_changed`` when the edit form is not the expected structure, before
    anything is typed), ``M_CLICKED:save``."""
    same = _SAME_ID.replace("__OVERWRITE__", _J(bool(overwrite)))
    fill = "".join(f" await v.locator({_J(_field(_FIELDS[k]))}).fill(__a.{k});"
                   for k in ("label", "identifier", "password", "origin"))
    return (
        "let __stop = null; let __row = null; let __form = false;"
        "const __st = await __lockState(); console.log('M_STATE:' + __st);"
        "if (__st !== 'unlocked') __stop = 'not_unlocked';"
        "if (!__stop) {" + same + "}"
        "if (!__stop && __row === null) { console.log('M_ACTION:add');"
        f" await v.goto({_J(_NEW_LOGIN_URL)}); __form = true; await sleep(1200);" + _ACOFF +
        f" if (!(await v.evaluate({_J(_FORM_OK)}))) __stop = 'screen_changed'; else {{" + fill +
        " if (__a.otp) console.log('M_OTP:' + ((await __fillOtp(__a.otp)) ? 'saved' : 'none')); } }"
        "else if (!__stop) { console.log('M_ACTION:edit');"
        # The edit form of __row is open (autocomplete=off already) and its id and host were just read in it.
        f" await v.locator({_J(_field(_FIELDS['password']))}).fill(__a.password); }}"
        f"if (!__stop && Date.now() - __T0 > {int(deadline_ms)}) __stop = 'deadline';"
        # A stop after a form was opened goes to the vault page again before the tab is closed (measured on the
        # real screen: closing the tab right after an edit form, even after Cancel and with autocomplete=off, left
        # the form's user name in the profile's Sessions files; going to the vault page first left nothing).
        f"if (__stop) {{ if (__form) {{ try {{ await v.goto({_J(POPUP_URL)}); await sleep(1500); __form = false; }}"
        " catch (e) {} } console.log('M_STOP:' + __stop); }"
        f"else {{ await v.locator({_J(_SAVE_BUTTON)}).click(); console.log('M_CLICKED:save'); await sleep(2000); }}")


def build_statement(op: str, *, value: Optional[str] = None, args: Optional[dict] = None,
                    candidates: Optional[Iterable[str]] = None, overwrite: bool = False,
                    deadline_ms: int = 40000) -> str:
    """ONE line of JavaScript for ``aside repl``. Its head ``/*hsi:{"op": "<op>"}*/`` names the operation (the
    test fake reads it); a value is only ever in ``const __v = <JSON string>;`` and is replaced by ``<v>`` in any
    error text before it is printed. The statement first closes left-over vault-screen tabs from a fresh tab
    (``M_CLOSED:<n>``), opens the vault page in that tab, works it, prints ``M_<KEY>:<word>`` lines and closes every
    tab it opened in ``finally``. Ops: ``state`` (``M_STATE``), ``unlock`` (type the value on the lock screen with
    every field marked ``autocomplete=off``, press Enter, then ``M_STATE`` read from a fresh vault page), ``save``
    (``candidates``: the ids of the vault account's items for the host from its index, ``None`` when the index could
    not be read)."""
    if op == "state":
        body = "console.log('M_STATE:' + await __lockState());"
    elif op == "unlock":
        if not isinstance(value, str) or not value:
            raise ValueError("unlock needs a value")
        body = ("let __st = await __lockState();"
                "if (__st === 'locked') {" + _ACOFF +
                # Recheck the document/form immediately before sending a value, not just
                # before settling or disabling autocomplete. Never type on a stale decision.
                "try { __st = await __probe(); } catch (e) { __st = 'unknown'; }"
                "if (__st !== 'locked') { if (__st !== 'native_auth_required') __st = 'unknown'; } else {"
                "const __loc = v.locator('input[type=password]'); await __loc.fill(__v); await __loc.press('Enter');"
                f"await sleep({UNLOCK_WAIT_MS}); await v.close(); v = null;"
                f"v = await openTab({_J(_GUARDED_URL)}); await sleep(1500);"
                "__st = await __lockState(); } }"
                "console.log('M_STATE:' + __st);")
    elif op == "lock":
        # Only when the probe reads 'unlocked': send the extension's own lock message (the one its toolbar menu
        # sends; by message name, never a label), then read the state again from a fresh vault page. The message
        # reaches this browser profile's extension only, so another profile's vault is not touched.
        body = ("let __st = await __lockState();"
                "if (__st === 'unlocked') {"
                f" const __r = await v.evaluate({_J(_LOCK_SEND)});"
                " console.log('M_SENT:' + (__r === true ? 'ok' : 'no'));"
                " await sleep(1500); await v.close(); v = null;"
                f" v = await openTab({_J(_GUARDED_URL)}); await sleep(1500);"
                " __st = await __lockState(); }"
                "console.log('M_STATE:' + __st);")
    elif op == "save":
        need = ("label", "origin", "host", "identifier", "password")
        if not isinstance(args, dict) or any(not isinstance(args.get(k), str) or not args.get(k) for k in need):
            raise ValueError("save needs label, origin, host, identifier and password")
        body = _save_body(overwrite, deadline_ms)
    else:
        raise ValueError(op)
    head: dict = {"op": op}
    if op == "unlock":
        value_decl = f"const __v = {_J(value)};"
        scrub = ".split(__v).join('<v>')"
    elif op == "save":
        ids = None if candidates is None else [str(x) for x in candidates]
        head.update(candidates=None if ids is None else len(ids), overwrite=bool(overwrite),
                    deadline_ms=int(deadline_ms))
        fields = {k: args.get(k) or "" for k in ("label", "origin", "host", "identifier", "password", "otp")}
        value_decl = (f"const __a = JSON.parse({_J(_J(fields))}); const __IDS = {_J(ids)};" + _FILL_OTP +
                      "const __scr = (s) => { for (const x of [__a.password, __a.otp, __a.identifier]) "
                      "if (x) s = s.split(x).join('<v>'); return s; };")
        fields.clear()
        scrub = ""
    else:
        value_decl = scrub = ""
    err = ("__scr(String(e && e.message || e))" if op == "save" else "String(e && e.message || e)" + scrub)
    return ('/*hsi:' + _J(head) + '*/ ' + _HELPERS + "const __T0 = Date.now();" + value_decl + "let v = null;"
            "try { v = await openTab('about:blank'); await sleep(300); let __k = 0;"
            "for (const t of await listBrowserTabs()) { const u = String(t.url || '');"
            f" if (u.startsWith({_J(POPUP_URL)}) && t.targetId !== v.targetId) {{"
            " await v._sendToTarget('Target.closeTarget', {targetId: t.targetId}); __k++; } }"
            "console.log('M_CLOSED:' + __k);"
            f"await v.goto({_J(_GUARDED_URL)}); await sleep(1500);"
            + body + "console.log('M_DONE:ok'); }"
            " catch (e) { console.log('M_ERR:' + " + err + ".slice(0, 200)); }"
            " finally { try { if (v) await v.close(); } catch (e) {} }")


def _marks(text: str) -> dict:
    """Only the ``M_<KEY>:<word>`` lines; any other output (and an error's text) is dropped."""
    out: dict = {}
    for line in (text or "").splitlines():
        m = _MARK_RE.match(line)
        if not m:
            continue
        key, rest = m.group(1), m.group(2).strip()
        if key == "ERR":
            word = "err"
        else:
            word = rest if _WORD_RE.fullmatch(rest) else "?"
        out.setdefault(key, []).append(word)
    return out


def run_statement(cli_account: str, line: str, *, bin_path: Optional[str] = None) -> dict:
    """Run one statement: ``aside --account uN repl`` with one JavaScript line on standard input, then EOF (no exit expression).
    ``{"marks", "timed_out", "rc"}``; past :data:`STATEMENT_TIMEOUT_S` the CLI is killed (Aside may still finish
    the statement)."""
    bin_path = bin_path or aside_bin()
    argv = [str(bin_path), "--account", cli_account, "repl"]
    try:
        proc = subprocess.run(argv, input=line + "\n", capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=STATEMENT_TIMEOUT_S, check=False)
        marks, rc, timed_out = _marks(proc.stdout), proc.returncode, False
        proc = None
    except subprocess.TimeoutExpired:
        marks, rc, timed_out = {}, None, True
    except OSError:
        marks, rc, timed_out = {}, None, False
    line = ""
    return {"marks": marks, "timed_out": timed_out, "rc": rc}


# --- cache clean-up ----------------------------------------------------------------------------------------

def _value_needles(values: Iterable[str]) -> list[bytes]:
    needles: list[bytes] = []
    for v in values:
        if not isinstance(v, str) or not v:
            continue
        raw = v.encode("utf-8")
        pct = quote(v, safe="")
        for nd in (raw, pct.encode(), re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), pct).encode(),
                   quote_plus(v, safe="").encode(), v.encode("utf-16-le")):
            if nd not in needles:
                needles.append(nd)
    return needles


def _cache_dirs(profile_paths: Iterable[str]) -> list[Path]:
    root = caches_root()
    out = []
    for p in profile_paths:
        if isinstance(p, str) and p and "/" not in p and p not in (".", ".."):
            d = root / p / "Cache" / "Cache_Data"
            if d.is_dir():
                out.append(d)
    return out


def _should_remove(path: Path, needles: list) -> bool:
    with open(path, "rb") as f:
        head = f.read(CACHE_HEAD_BYTES)
        if CACHE_KEY_RE.search(head):
            return True
        if not needles:
            return False
        data = head + f.read(MAX_VALUE_SCAN_BYTES)
    hit = any(nd in data for nd in needles)
    data = b""
    return hit


def _sweep(dirs: list, since_ns: int, needles: list, *, remove: bool) -> tuple[int, int]:
    """``(removed, left)`` among the files changed at or after ``since_ns``."""
    removed = left = 0
    for d in dirs:
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_symlink() or not e.is_file(follow_symlinks=False):
                    continue
                if e.stat(follow_symlinks=False).st_mtime_ns < since_ns:
                    continue
                if not _should_remove(Path(e.path), needles):
                    continue
                if remove:
                    os.remove(e.path)
                    removed += 1
                else:
                    left += 1
            except FileNotFoundError:
                continue
            except OSError:
                left += 1
    return removed, left


def session_residue(profile_paths: Iterable[str], since: float, values: Iterable[str]) -> bool:
    """Does a file of the profiles' ``Sessions`` folder changed at or after ``since`` hold one of ``values`` (as
    typed, percent-encoded, UTF-16LE)? Only read, never removed (the browser's own session state)."""
    needles = _value_needles(values)
    if not needles:
        return False
    since_ns = int(since * 1_000_000_000)
    hit = False
    for p in profile_paths:
        if not (isinstance(p, str) and p and "/" not in p and p not in (".", "..")):
            continue
        d = support_root() / p / "Sessions"
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_symlink() or not e.is_file(follow_symlinks=False) or \
                        e.stat(follow_symlinks=False).st_mtime_ns < since_ns:
                    continue
                with open(e.path, "rb") as f:
                    data = f.read(MAX_VALUE_SCAN_BYTES)
                hit = hit or any(nd in data for nd in needles)
                data = b""
            except OSError:
                continue
    needles.clear()
    return hit


def clean_cache(profile_paths: Iterable[str], since: float, values: Iterable[str] = ()) -> dict:
    """Remove, from the vault account's profiles' ``Cache/Cache_Data``, every file changed at or after ``since``
    (a ``time.time()``) whose cache key is ``127.0.0.1`` ``/trpc/passwordManager.*``, or that holds one of
    ``values`` (as typed, percent-encoded, UTF-16LE). Sweeps, waits :data:`CACHE_SETTLE_S`, sweeps again, then
    checks that none is left. ``{"cache_cleaned": bool, "removed": n}``; never a file name or content."""
    dirs = _cache_dirs(list(profile_paths))
    since_ns = int(since * 1_000_000_000)
    needles = _value_needles(values)
    removed = _sweep(dirs, since_ns, needles, remove=True)[0]
    if CACHE_SETTLE_S > 0:
        time.sleep(CACHE_SETTLE_S)
    removed += _sweep(dirs, since_ns, needles, remove=True)[0]
    left = _sweep(dirs, since_ns, needles, remove=False)[1]
    needles.clear()
    if left:
        log.warning("browser-credentials: Aside cache clean-up left %d file(s)", left)
    return {"cache_cleaned": left == 0, "removed": removed}


# --- operations --------------------------------------------------------------------------------------------

@contextlib.contextmanager
def exclusive(lock_path: Path, wait_s: Optional[float] = None):
    """One plugin vault-screen operation at a time (a file lock); :class:`AsideBusy` past ``wait_s``."""
    wait_s = LOCK_WAIT_S if wait_s is None else wait_s
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise AsideBusy() from None
                time.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _operation(vault: Vault, op: str, value: Optional[str] = None) -> dict:
    start = time.time()
    try:
        got = run_statement(vault.cli_account, build_statement(op, value=value))
    finally:
        cleaned = clean_cache(vault.profile_paths, start, values=(value,) if value else ())
        value = None
    marks = got["marks"]
    states = marks.get("STATE") or []
    complete = (got["rc"] == 0 and not got["timed_out"] and not marks.get("ERR")
                and marks.get("DONE") == ["ok"] and len(states) == 1)
    state = states[0] if complete and states[0] in LOCK_STATES else "unknown"
    closed = (marks.get("CLOSED") or ["0"])[0]
    return {"state": state, "cache_cleaned": cleaned["cache_cleaned"], "removed": cleaned["removed"],
            "closed_tabs": int(closed) if closed.isdigit() else 0}


def check_state(vault: Vault, *, lock_path: Path) -> dict:
    """``{"state": locked|unlocked|native_auth_required|unknown, ...}`` from the vault screen.

    ``native_auth_required`` is mode evidence only, NOT proof of an OS prompt,
    its identity, input capability, or successful authentication.
    """
    with exclusive(lock_path):
        return _operation(vault, "state")


def try_unlock(vault: Vault, value: str, *, lock_path: Path) -> dict:
    """Type ``value`` once ONLY on an ordinary DOM password lock screen, then recheck a fresh page.

    Native-auth mode never types the value or clicks its native trigger. Same
    result shape as :func:`check_state`. The caller drops ``value`` afterwards.
    """
    with exclusive(lock_path):
        return _operation(vault, "unlock", value)


def try_lock(vault: Vault, *, lock_path: Path) -> dict:
    """Lock this one vault when its screen reads ``unlocked``, then recheck a fresh page. Same result shape as
    :func:`check_state` plus ``sent`` (the extension answered the lock message). No value is involved."""
    with exclusive(lock_path):
        start = time.time()
        got = run_statement(vault.cli_account, build_statement("lock"))
        clean_cache(vault.profile_paths, start)
    marks = got["marks"]
    states = marks.get("STATE") or []
    complete = (got["rc"] == 0 and not got["timed_out"] and not marks.get("ERR")
                and marks.get("DONE") == ["ok"] and len(states) == 1)
    state = states[0] if complete and states[0] in LOCK_STATES else "unknown"
    return {"state": state, "sent": (marks.get("SENT") or [None])[0] == "ok"}


def ensure_unlocked(vault: Vault, *, lock_path: Path,
                    keychain_value: Optional[Callable[[Vault], Optional[str]]] = None) -> str:
    """Return a :data:`LOCK_STATES` value; try a saved master password only for ordinary ``locked``.

    Native-auth mode returns unchanged without reading ``keychain_value``. No
    link: a later card's save calls this before it writes.
    """
    with exclusive(lock_path):
        state = _operation(vault, "state")["state"]
        if state != "locked" or keychain_value is None:
            return state
        value = keychain_value(vault)
        if not value:
            return state
        try:
            return _operation(vault, "unlock", value)["state"]
        finally:
            value = None
