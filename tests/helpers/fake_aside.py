"""A fake ``aside`` (Aside browser CLI) and fake Aside folders for the Aside vault tests.

``make_fake_aside(folder)`` writes an executable ``aside`` and three folders (the ``~/.aside``,
``~/Library/Caches/Aside`` and ``~/Library/Application Support/Aside`` stand-ins). :meth:`FakeAside.env` gives the
``SECURE_INPUT_ASIDE_*`` variables that point the plugin at them. The fake answers:

- ``aside --account uN host profiles --json``: ``{"host": "local", "profiles": [{"profileId", "label",
  "connected"}]}`` for the app account's first profile (``connected`` false while the app is "not running");
  ``Error: Account not found: uN`` and exit code 1 for an unknown account.
- ``aside --account uN repl``: reads standard input to its end, takes the first line (one statement) and reads its
  head ``/*hsi:{"op": ...}*/`` (``secure_input.aside.build_statement``). It acts on the vault account connected to
  ``uN`` through an operation table (:data:`_OPS`; a later card adds ``add``/``edit``/``list`` rows):

  - ``state``: ``M_STATE:locked|unlocked``;
  - ``unlock``: reads the value from ``const __v = "<json string>";``, unlocks when its SHA-256 is the vault's,
    prints ``M_STATE`` after the try.

  Every statement that opens the vault screen writes one new cache file into the profile's
  ``Cache/Cache_Data`` whose cache key is ``http://127.0.0.1:21420/trpc/passwordManager.vault.getItem``; ``unlock``
  also writes one ``...search.checkPasswordExposure?input=<percent-encoded value>`` file (what the real extension
  does, docs/protocol.md 11.9). A per-account ``mode`` makes the statement fail (``error``: ``M_ERR`` only),
  answer nothing readable (``unknown``) or run past the plugin's limit (``hang``).

The fake knows passwords only by their SHA-256. Every call appends one JSON line to ``calls.jsonl``: its arguments,
the names of its environment variables, the op and, for ``unlock``, whether the value matched (never the value).
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from pathlib import Path
from typing import Optional

_ASIDE = r'''#!{python}
import hashlib, json, os, re, sys, time, urllib.parse
HERE = {here!r}
HOME = os.path.join(HERE, "dot-aside")
SUPPORT = os.path.join(HERE, "AppSupport-Aside")
def load():
    with open(os.path.join(HERE, "state.json")) as f:
        return json.load(f)
def save(st):
    with open(os.path.join(HERE, "state.json"), "w") as f:
        json.dump(st, f)
def log(entry):
    with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
        f.write(json.dumps(entry) + "\n")
argv = sys.argv[1:]
st = load()
account = (argv[argv.index("--account") + 1] if "--account" in argv else "u0").split(":")[0]  # uN[:<profile id>]
rest = [a for i, a in enumerate(argv) if a != "--account" and (i == 0 or argv[i - 1] != "--account")]
entry = {{"argv": argv, "env": sorted(os.environ), "account": account}}
acct = st["accounts"].get(account)
if rest[:2] == ["host", "profiles"]:
    log(dict(entry, op="host_profiles"))
    if acct is None:
        sys.stderr.write("Error: Account not found: %s\n" % account); sys.exit(1)
    profiles = [{{"profileId": acct["profile_id"], "label": acct["label"], "connected": bool(st["app_running"])}}]
    print(json.dumps({{"host": "local", "profiles": profiles}})); sys.exit(0)
if rest[:1] != ["repl"]:
    log(dict(entry, op="other")); sys.stderr.write("fake aside: unsupported\n"); sys.exit(2)
data = sys.stdin.read()
line = data.split("\n", 1)[0]
m = re.match(r"^/\*hsi:(\{{.*?\}})\*/", line)
head = json.loads(m.group(1)) if m else {{}}
op = head.get("op")
if acct is None:
    log(dict(entry, op=op)); sys.stderr.write("Error: Account not found: %s\n" % account); sys.exit(1)
vault = st["vaults"].get(acct["vault"]) or {{}}  # a browser profile without a vault account: cookie ops only
mode = acct.get("mode", "ok")
entry.update(op=op, exit_line="exit" in data.split("\n")[1:2], stdin_lines=len([x for x in data.split("\n") if x]))
def cache_file(url, extra=b""):
    d = acct["cache_dir"]
    os.makedirs(d, exist_ok=True)
    name = "%016x_0" % int.from_bytes(os.urandom(8), "big")
    with open(os.path.join(d, name), "wb") as f:
        f.write(b"\x30\x5c\x72\xa8\x01\x00\x00\x00" + b"1/0/_dk_chrome-extension://fake chrome-extension://fake " + url.encode() + b"\x00" + extra)
    return name
if mode == "hang":
    log(dict(entry, mode=mode)); time.sleep(float(acct.get("hang_s", 30))); sys.exit(0)
if st.get("leftover_tabs"):
    print("M_CLOSED:%d" % st["leftover_tabs"]); st["leftover_tabs"] = 0; save(st)
else:
    print("M_CLOSED:0")
def op_state():
    cache_file("http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=%7B%22id%22%3A1%7D")
    return {{}}, "locked" if vault["locked"] else "unlocked"
def op_unlock():
    mv = re.search(r'const __v = ("(?:[^"\\]|\\.)*");', line)
    value = json.loads(mv.group(1)) if mv else None
    cache_file("http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=%7B%22id%22%3A1%7D")
    matched = isinstance(value, str) and hashlib.sha256(value.encode()).hexdigest() == vault["password_sha"]
    if value is not None:
        cache_file("http://127.0.0.1:21420/trpc/passwordManager.search.checkPasswordExposure?input="
                   + urllib.parse.quote(value, safe=""), extra=value.encode("utf-16-le"))
    if vault["locked"] and matched:
        vault["locked"] = False; save(st)
    return {{"matched": matched}}, "locked" if vault["locked"] else "unlocked"
def _acct_dir(pwm):
    return os.path.join(HOME, "password-manager", "accounts", pwm)
def _db(pwm):
    import sqlite3
    os.makedirs(_acct_dir(pwm), exist_ok=True)
    con = sqlite3.connect(os.path.join(_acct_dir(pwm), "vault.encrypted.db"))
    con.execute("create table if not exists items (id text primary key, encrypted_data text)")
    con.execute("create table if not exists url_index (id integer primary key, item_id text, domain text, full_url text)")
    return con
def _audit(pwm, typ, title, item_id, day_offset=0):
    ts = int(time.time() * 1000)
    day = time.strftime("%Y-%m-%d", time.localtime(ts / 1000 + 86400 * day_offset))
    d = os.path.join(_acct_dir(pwm), "audit-logs")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, day + ".log"), "a") as f:
        f.write(json.dumps({{"type": typ, "itemTitle": title, "itemId": item_id, "ts": ts, "actor": "user",
                             "accountId": pwm, "domain": None}}) + "\n")
def _write(pwm, a, action, target, sm):
    st2 = load()
    items = st2["vaults"][pwm].setdefault("items", [])
    log_pwm = pwm
    if sm.get("save_mode") == "wrong_vault":
        log_pwm = next(k for k in st2["vaults"] if k != pwm)
    day = 1 if sm.get("save_mode") == "midnight" else 0
    if action == "add":
        iid = "item-%s" % os.urandom(6).hex()
        items.append({{"id": iid, "title": a["label"], "user": a["identifier"], "pw": a["password"],
                       "host": a["host"], "url": a["origin"], "otp": a.get("otp") or ""}})
        con = _db(pwm); con.execute("insert into items values (?, ?)", (iid, "{{}}"))
        con.execute("insert into url_index (item_id, domain, full_url) values (?, ?, ?)", (iid, a["host"], a["origin"]))
        con.commit(); con.close()
        save(st2); _audit(log_pwm, "item_created", a["label"], iid, day)
    else:
        for it in items:
            if it["id"] == target:
                it["pw"] = a["password"]
                title = it["title"]
        save(st2); _audit(log_pwm, "item_updated", title, target, day)
def op_save():
    ma = re.search(r'const __a = JSON\.parse\(("(?:[^"\\]|\\.)*")\);', line)
    a = json.loads(json.loads(ma.group(1)))
    sm = acct
    cache_file("http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=%7B%22id%22%3A2%7D")
    info = {{"search": a["host"] if head.get("search") else None, "overwrite": bool(head.get("overwrite")),
             "deadline_ms": head.get("deadline_ms"), "otp_typed": bool(a.get("otp"))}}
    if vault["locked"]:
        print("M_STATE:locked"); print("M_STOP:not_unlocked"); return dict(info, action="none"), None
    print("M_STATE:unlocked")
    items = vault.get("items", [])
    q = a["host"].lower()
    # Aside's own list filter (AsidePasswordManager popup): the query is a substring of the title, the user name
    # or any website address. So other sites' items are listed too.
    rows = [it for it in items if q in it["title"].lower() or q in it["user"].lower() or q in it["url"].lower()]
    cand = [it for it in rows if it["user"] == a["identifier"]] if head.get("search") else []
    for it in rows:  # opening the list leaves each listed item's password in the cache (measured)
        cache_file("http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=%7B%7D", extra=it["pw"].encode())
    if head.get("search"):
        print("M_ROWS:%d" % len(rows))
    info["opened"] = 0
    if head.get("search") and "__hostsOnScreen" in line:
        # The statement opens each candidate's item screen and keeps only those with a website whose host is the
        # request's host (more than MAX_CANDIDATES, or an address it cannot read: it stops, writes nothing).
        mc = re.search(r"const __MAXC = (\d+);", line)
        print("M_CAND:%d" % len(cand))
        if len(cand) > int(mc.group(1)) or any(not it.get("url_readable", True) for it in cand):
            info["opened"] = len(cand) if len(cand) <= int(mc.group(1)) else 0
            print("M_STOP:unverified"); return dict(info, action="none"), None
        for it in cand:  # an opened item screen caches that item's answer (its password) too
            cache_file("http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=%7B%7D", extra=it["pw"].encode())
        info["opened"] = len(cand)
        same = [it for it in cand if urllib.parse.urlsplit(it["url"]).hostname == q]
    else:
        same = cand
    if head.get("search"):
        print("M_SAME:%d" % len(same))
    if len(same) >= 2:
        print("M_STOP:ambiguous"); return dict(info, action="none"), None
    if len(same) == 1 and not head.get("overwrite"):
        print("M_STOP:exists"); return dict(info, action="none"), None
    action, target = ("edit", same[0]["id"]) if same else ("add", None)
    print("M_ACTION:" + action)
    if action == "edit" and "getByRole('link'" in line:
        # Measured on the real vault screen: a pattern of the whole row text anchored with ^ or $ finds no row;
        # unanchored it does not find exactly one (the statement then stops). Only the row's snapshot ref works.
        if re.search(r"new RegExp\('\^'|\+ '\$'\)", line):
            print("M_ERR:Role selector not found: role:link[name-regex=^<row>$]")
            return dict(info, action=action), None
        print("M_STOP:ambiguous")
        return dict(info, action="none"), None
    mode = sm.get("save_mode", "ok")
    if mode == "deadline":
        print("M_STOP:deadline"); return dict(info, action=action), None
    cache_file("http://127.0.0.1:21420/trpc/passwordManager.search.checkPasswordExposure?input="
               + urllib.parse.quote(a["password"], safe=""), extra=a["password"].encode("utf-16-le"))
    cache_file("http://example.invalid/other-cache-entry", extra=a["password"].encode())
    cache_file("http://example.invalid/unrelated-cache-entry")
    if mode == "session_residue":
        sd = os.path.join(SUPPORT, sm["profile_path"], "Sessions"); os.makedirs(sd, exist_ok=True)
        with open(os.path.join(sd, "Session_1"), "ab") as f:
            f.write(a["password"].encode("utf-16-le"))
    if mode in ("late", "nosave"):
        if mode == "late" and os.fork() == 0:
            os.setsid(); _n = os.open(os.devnull, os.O_RDWR); os.dup2(_n, 1); os.dup2(_n, 2); time.sleep(float(sm.get("late_s", 1.0))); _write(acct["vault"], a, action, target, sm); os._exit(0)
        return dict(info, action=action, hang=True), None
    _write(acct["vault"], a, action, target, sm)
    if a.get("otp") and action == "add":
        print("M_OTP:" + ("none" if mode == "no_otp_field" else "saved"))
    print("M_CLICKED:save")
    return dict(info, action=action), None
def op_cookies_delete():
    # The browser side of secure_input.sessions.logout_statement: remove the live rows of this profile's Cookies
    # file whose host_key matches the head's host by the plugin's own rule (the statement's JavaScript copy of that
    # rule is checked against the same table in tests/test_sessions_logout.py).
    import sqlite3
    sys.path.insert(0, {repo!r})
    from secure_input.sessions import cookie_matches, parent_domains, parent_of
    host = head.get("host")
    db = os.path.join(SUPPORT, acct["profile_path"], "Cookies")
    deleted = 0
    parents = parent_domains(host)
    per_parent = [0] * len(parents)
    if os.path.exists(db):
        now = int((time.time() + 11644473600) * 1000000)
        con = sqlite3.connect(db)
        rows = con.execute("select rowid, host_key, expires_utc from cookies").fetchall()
        gone = [r for r in rows if cookie_matches(r[1], host) and (r[2] == 0 or r[2] > now)]
        for r in gone:
            con.execute("delete from cookies where rowid = ?", (r[0],))
            p = parent_of(r[1], host)
            if p:
                per_parent[parents.index(p)] += 1
        con.commit(); con.close()
        deleted = len(gone)
    print("M_MATCHED:%d" % deleted); print("M_DELETED:%d" % deleted)
    for i, n in enumerate(per_parent):
        print("M_PARENT:%d_%d" % (i, n))
    print("M_LEFT:0")
    return {{"host": host, "deleted": deleted}}, None
OPS = {{"state": op_state, "unlock": op_unlock, "save": op_save, "cookies_delete": op_cookies_delete}}
if op not in OPS:
    log(entry); print("M_ERR:unknown op"); sys.exit(0)
if mode == "error":
    cache_file("http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=%7B%7D")
    log(dict(entry, mode=mode)); print("M_ERR:Timed out waiting for interactive page <v>"); sys.exit(0)
extra, state = OPS[op]()
entry.update(extra)
log(entry)
sys.stdout.flush()
if extra.get("hang"):
    time.sleep(float(acct.get("hang_s", 30))); sys.exit(0)
if mode == "unknown":
    print("M_DONE:ok"); sys.exit(0)
print("some aside chatter")
if state is not None:
    print("M_STATE:" + state)
print("M_DONE:ok")
'''


def _sha(value: Optional[str]) -> Optional[str]:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if isinstance(value, str) else None


class FakeAside:
    """One test's Aside world. ``add_profile`` connects app account ``uN`` (one browser profile) to a vault
    account; several app accounts may share one vault account."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.bin = folder / "aside"
        self.home = folder / "dot-aside"
        self.caches = folder / "Caches-Aside"
        self.support = folder / "AppSupport-Aside"
        for d in (self.home / "password-manager", self.caches, self.support):
            d.mkdir(parents=True, exist_ok=True)
        self._app = {"accounts": [], "currentAccountId": 0, "profileAccountBindings": {}, "version": 1}
        self._pm = {"accounts": [], "connections": [], "selections": {}, "version": 1}
        self._state = {"accounts": {}, "vaults": {}, "app_running": True, "leftover_tabs": 0}
        self._flush()

    # -- set-up -------------------------------------------------------------------------------------------
    def add_profile(self, n: int, *, profile_id: str, profile_path: str, label: str, vault: Optional[str],
                    email: Optional[str] = None, name: Optional[str] = None, sync: bool = True,
                    locked: bool = False, password: str = "") -> None:
        self._reload()
        self._app["accounts"].append({"id": n, "authStatus": "signed_in", "mode": "default"})
        self._app["profileAccountBindings"][profile_id] = {
            "profileId": profile_id, "accountId": n, "profileIndex": n,
            "profilePath": str(self.support / profile_path), "updatedAt": 1}
        cache_dir = self.caches / profile_path / "Cache" / "Cache_Data"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (self.support / profile_path).mkdir(parents=True, exist_ok=True)
        self._state["accounts"][f"u{n}"] = {"profile_id": profile_id, "label": label, "vault": vault or "",
                                            "cache_dir": str(cache_dir), "mode": "ok", "profile_path": profile_path}
        if vault is not None:
            self._pm["connections"].append({"profileId": f"app-account:{n}", "pwmAccountId": vault,
                                            "appAccountCreatedAt": 1})
            if not any(a["id"] == vault for a in self._pm["accounts"]):
                acc = {"id": vault, "syncEnabled": sync, "importedAt": 1, "organizations": [], "owner": True,
                       "profileUrl": None, "storage": "local"}
                if email is not None:
                    acc["email"] = email
                if name is not None:
                    acc["name"] = name
                self._pm["accounts"].append(acc)
                self._state["vaults"][vault] = {"locked": locked, "password_sha": _sha(password)}
                self._db(vault).close()
        self._flush()

    def _db(self, vault: str):
        """The vault account's ``vault.encrypted.db`` with the two tables the plugin reads (``items``, the plain
        ``url_index``)."""
        import sqlite3
        d = self.home / "password-manager" / "accounts" / vault
        d.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(d / "vault.encrypted.db"))
        con.execute("create table if not exists items (id text primary key, encrypted_data text)")
        con.execute("create table if not exists url_index (id integer primary key, item_id text, domain text, "
                    "full_url text)")
        con.commit()
        return con

    def set_locked(self, vault: str, locked: bool) -> None:
        self._reload()
        self._state["vaults"][vault]["locked"] = locked
        self._flush_state()

    def set_password(self, vault: str, password: str) -> None:
        self._reload()
        self._state["vaults"][vault]["password_sha"] = _sha(password)
        self._flush_state()

    def set_mode(self, n: int, mode: str, hang_s: float = 30.0) -> None:
        self._reload()
        self._state["accounts"][f"u{n}"].update(mode=mode, hang_s=hang_s)
        self._flush_state()

    def set_save_mode(self, n: int, save_mode: str, *, late_s: float = 1.0, hang_s: Optional[float] = None) -> None:
        """How the ``save`` op of app account ``uN`` ends: ``ok``, ``deadline`` (stops before Save), ``late`` (the
        CLI hangs, a detached child saves ``late_s`` later), ``nosave`` (hangs, never saves), ``wrong_vault`` (the
        audit line goes to another vault account's folder), ``midnight`` (the audit line goes to tomorrow's file),
        ``session_residue`` (the new password also lands in the profile's ``Sessions`` folder), ``no_otp_field``."""
        self._reload()
        a = self._state["accounts"][f"u{n}"]
        a.update(save_mode=save_mode, late_s=late_s)
        if hang_s is not None:
            a["hang_s"] = hang_s
        self._flush_state()

    def add_item(self, vault: str, *, title: str, user: str, password: str, host: str, otp: str = "",
                 url: Optional[str] = None, url_readable: bool = True) -> str:
        """A login item already in ``vault`` (with its ``url_index`` row); returns its id. ``url`` defaults to
        ``https://<host>``; ``url_readable=False`` makes its item screen show no address the statement can read."""
        self._reload()
        iid = "item-" + os.urandom(6).hex()
        url = url or f"https://{host}"
        self._state["vaults"][vault].setdefault("items", []).append(
            {"id": iid, "title": title, "user": user, "pw": password, "host": host, "url": url, "otp": otp,
             "url_readable": url_readable})
        self._flush_state()
        con = self._db(vault)
        con.execute("insert into items values (?, ?)", (iid, "{}"))
        con.execute("insert into url_index (item_id, domain, full_url) values (?, ?, ?)", (iid, host, url))
        con.commit()
        con.close()
        return iid

    def items(self, vault: str) -> list[dict]:
        return json.loads((self.folder / "state.json").read_text())["vaults"][vault].get("items", [])

    def audit_lines(self, vault: Optional[str] = None) -> list[dict]:
        root = self.home / "password-manager" / "accounts"
        out = []
        for p in sorted(root.glob(f"{vault or '*'}/audit-logs/*.log")):
            out.extend(json.loads(x) for x in p.read_text().splitlines() if x.strip())
        return out

    # -- browser cookies (docs/protocol.md 11.15) -------------------------------------------------------------
    COOKIE_COLUMNS = ("creation_utc integer not null, host_key text not null, top_frame_site_key text not null "
                      "default '', name text not null, value text not null default '', encrypted_value blob not null "
                      "default x'', path text not null default '/', expires_utc integer not null default 0, "
                      "is_secure integer not null default 0, is_httponly integer not null default 0, "
                      "last_access_utc integer not null default 0, has_expires integer not null default 1, "
                      "is_persistent integer not null default 1")

    def cookie_db(self, profile_path: str) -> Path:
        return self.support / profile_path / "Cookies"

    def add_cookie(self, profile_path: str, host_key: str, *, name: str = "example-c", expires_utc: int = 0,
                   value: str = "", path: str = "/") -> None:
        """One row of the profile's Chromium ``Cookies`` file (``expires_utc``: microseconds since 1601, 0 = a
        session cookie). ``value`` lets a test put a canary in the value columns the plugin must never read."""
        import sqlite3
        db = self.cookie_db(profile_path)
        db.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(db))
        try:
            con.execute(f"create table if not exists cookies ({self.COOKIE_COLUMNS})")
            con.execute("insert into cookies (creation_utc, host_key, name, value, encrypted_value, path, expires_utc) "
                        "values (?, ?, ?, ?, ?, ?, ?)", (1, host_key, name, value, value.encode(), path, expires_utc))
            con.commit()
        finally:
            con.close()

    def cookie_hosts(self, profile_path: str) -> list:
        """The ``host_key`` of every row (sorted), for before/after comparisons in tests."""
        import sqlite3
        db = self.cookie_db(profile_path)
        if not db.exists():
            return []
        con = sqlite3.connect(str(db))
        try:
            return sorted(r[0] for r in con.execute("select host_key from cookies"))
        finally:
            con.close()

    def set_running(self, running: bool) -> None:
        self._reload()
        self._state["app_running"] = running
        self._flush_state()

    def set_leftover_tabs(self, n: int) -> None:
        self._reload()
        self._state["leftover_tabs"] = n
        self._flush_state()

    def locked(self, vault: str) -> bool:
        return json.loads((self.folder / "state.json").read_text())["vaults"][vault]["locked"]

    def remove_files(self) -> None:
        (self.home / "accounts.json").unlink(missing_ok=True)
        (self.home / "password-manager" / "accounts.json").unlink(missing_ok=True)

    def _flush(self) -> None:
        (self.home / "accounts.json").write_text(json.dumps(self._app))
        (self.home / "password-manager" / "accounts.json").write_text(json.dumps(self._pm))
        self._flush_state()

    def _flush_state(self) -> None:
        (self.folder / "state.json").write_text(json.dumps(self._state))

    def _reload(self) -> None:
        """The fake changes ``state.json`` itself (a vault it unlocked); every setter starts from the disk copy."""
        path = self.folder / "state.json"
        if path.exists():
            self._state = json.loads(path.read_text())

    # -- reading ------------------------------------------------------------------------------------------
    def env(self) -> dict:
        return {"SECURE_INPUT_ASIDE_BIN": str(self.bin), "SECURE_INPUT_ASIDE_HOME": str(self.home),
                "SECURE_INPUT_ASIDE_CACHE_DIR": str(self.caches), "SECURE_INPUT_ASIDE_SUPPORT_DIR": str(self.support)}

    def calls(self) -> list[dict]:
        path = self.folder / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def repl_calls(self) -> list[dict]:
        return [c for c in self.calls() if c.get("op") not in ("host_profiles", "other")]

    def log_text(self) -> str:
        path = self.folder / "calls.jsonl"
        return path.read_text() if path.exists() else ""

    def cache_files(self, profile_path: Optional[str] = None) -> list[Path]:
        root = self.caches / profile_path if profile_path else self.caches
        return sorted(p for p in root.rglob("*") if p.is_file())


def make_fake_aside(folder: Path) -> FakeAside:
    folder.mkdir(parents=True, exist_ok=True)
    fake = FakeAside(folder)
    repo = str(Path(__file__).resolve().parent.parent.parent)
    fake.bin.write_text(_ASIDE.format(python=sys.executable, here=str(folder), repo=repo))
    fake.bin.chmod(fake.bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    os.chmod(folder, 0o700)
    return fake
