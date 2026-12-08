"""A fake ``bw`` (Bitwarden CLI) and a fake ``security`` for ``browser_credentials_unlock``, ``browser_credentials_lock``
and Bitwarden store tests.

``make_fake_bw`` writes an executable ``bw`` into a folder the test puts first on ``PATH``. It answers:

- ``bw status``: ``{"status": "unauthenticated" | "locked" | "unlocked"}`` from a state file in
  ``BITWARDENCLI_APPDATA_DIR`` (the test's temporary data folder), else in the fake's own folder;
- ``bw login --apikey``: success (state ``locked``) when ``BW_CLIENTID`` and ``BW_CLIENTSECRET`` in its environment
  are the expected values, else ``client_id or client_secret is incorrect.`` and exit code 1;
- ``bw unlock --raw --passwordenv NAME``: a session token when ``NAME`` holds the expected password, ``Invalid
  master password.`` and exit code 1 when it does not, ``You are not logged in.`` and exit code 1 while the state is
  ``unauthenticated``.

The item side (the ``bitwarden`` store of login requests) keeps its items in ``fake-bw-items.json`` in
``BITWARDENCLI_APPDATA_DIR``:

- ``bw status``: ``locked`` while a session set with :meth:`FakeBw.unlock_with` is not the caller's ``BW_SESSION``;
- ``bw sync``: exit code 0, or 1 after :meth:`FakeBw.set_sync_fail`;
- ``bw list items [--search <text>]``: exit code 1 when ``BW_SESSION`` is not that session, else the items whose
  name, address or username holds ``<text>``;
- ``bw get item|password|totp <id>``: the item, its password, ``123456`` (exit code 1 when not there or no key);
- ``bw create item``: base64 JSON on standard input only (an argument after ``item`` is refused, exit code 1); the
  new item gets the id ``browser-credentials-test-<n>``;
- ``bw edit item <id>``: base64 JSON on standard input replaces that item;
- ``bw lock``: state ``locked``, the session forgotten (``lock_rc`` changes the exit code and, when not 0, leaves
  the state alone; ``lock_sleep`` makes it slow; while ``unauthenticated`` the state stays).

The fake knows the expected values only by their SHA-256. Every call appends one JSON line to ``calls.jsonl`` with
its arguments, the names of its environment variables (never a value) and, for ``create`` and ``edit``, the length
of its standard input; tests read it with :meth:`FakeBw.calls`.

``make_fake_security`` writes a ``security`` that answers ``find-generic-password -s <service> -a <account> -w
<keychain path>`` from a JSON file ``{"<service>|<account>": value}`` (exit code 44 when the item is not there) and
logs its arguments the same way.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from pathlib import Path
from typing import Optional

_BW = r'''#!{python}
import base64, hashlib, json, os, sys, time
HERE = {here!r}
EXPECT = {expect!r}
def h(v):
    return hashlib.sha256(v.encode("utf-8")).hexdigest() if isinstance(v, str) else None
data = os.environ.get("BITWARDENCLI_APPDATA_DIR") or HERE
state_file = os.path.join(data, "fake-bw-state.json")
items_file = os.path.join(data, "fake-bw-items.json")
try:
    with open(state_file) as f:
        full = json.load(f)
    state = full["status"]
except (OSError, ValueError, KeyError, TypeError):
    full, state = {{}}, EXPECT["initial"]
argv = sys.argv[1:]
cmd = argv[0] if argv else ""
words = [a for a in argv if not a.startswith("--")]
stdin = b""
if cmd in ("create", "edit") and not sys.stdin.isatty():
    stdin = sys.stdin.buffer.read()
with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv, "env": sorted(os.environ), "appdata": os.environ.get("BITWARDENCLI_APPDATA_DIR"),
                        "state": state, "stdin_len": len(stdin) if cmd in ("create", "edit") else None}}) + "\n")
def save(s, **extra):
    os.makedirs(data, exist_ok=True)
    keep = {{k: v for k, v in full.items() if k not in ("status", "session_sha")}}
    keep.update(extra)
    with open(state_file, "w") as f:
        json.dump(dict(keep, status=s), f)
def items():
    try:
        with open(items_file) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []
def put(all_items):
    os.makedirs(data, exist_ok=True)
    with open(items_file, "w") as f:
        json.dump(all_items, f)
def session_ok():
    return full.get("session_sha") is not None and h(os.environ.get("BW_SESSION")) == full.get("session_sha")
def decoded():
    try:
        obj = json.loads(base64.b64decode(stdin, validate=True).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None
if cmd == "status":
    shown = state
    if state == "unlocked" and full.get("session_sha") is not None and not session_ok():
        shown = "locked"
    print(json.dumps({{"serverUrl": None, "status": shown}}))
    sys.exit(0)
if cmd == "login" and "--apikey" in argv:
    if state != "unauthenticated":
        sys.stderr.write("You are already logged in.\n"); sys.exit(1)
    if h(os.environ.get("BW_CLIENTID")) == EXPECT["client_id"] and \
            h(os.environ.get("BW_CLIENTSECRET")) == EXPECT["client_secret"]:
        save("locked"); print("You are logged in!"); sys.exit(0)
    sys.stderr.write("client_id or client_secret is incorrect. Try again.\n"); sys.exit(1)
if cmd == "unlock":
    if state == "unauthenticated":
        sys.stderr.write("You are not logged in.\n"); sys.exit(1)
    name = argv[argv.index("--passwordenv") + 1] if "--passwordenv" in argv else None
    if name and h(os.environ.get(name)) == EXPECT["password"]:
        save("unlocked"); print("FAKE-SESSION-TOKEN-" + os.urandom(8).hex()); sys.exit(0)
    sys.stderr.write("Invalid master password.\n"); sys.exit(1)
if cmd == "sync":
    if full.get("sync_fail"):
        sys.stderr.write("fake bw: sync failed\n"); sys.exit(1)
    print("Syncing complete."); sys.exit(0)
if cmd == "lock":
    time.sleep(EXPECT["lock_sleep"])
    if EXPECT["lock_rc"] != 0:
        sys.exit(EXPECT["lock_rc"])
    if state != "unauthenticated":
        save("locked")
    print("Your vault is locked."); sys.exit(0)
if words[:2] == ["list", "items"]:
    if not session_ok():
        sys.stderr.write("Vault is locked.\n"); sys.exit(1)
    text = argv[argv.index("--search") + 1].lower() if "--search" in argv else None
    def hit(i):
        login = i.get("login") or {{}}
        hay = [str(i.get("name") or ""), str(login.get("username") or "")]
        hay += [str(u.get("uri") or "") for u in login.get("uris") or []]
        return text is None or any(text in x.lower() for x in hay)
    print(json.dumps([i for i in items() if hit(i)])); sys.exit(0)
if words[:2] in (["get", "item"], ["get", "password"], ["get", "totp"]) and len(words) == 3:
    found = next((i for i in items() if i.get("id") == words[2]), None)
    if found is None:
        sys.stderr.write("Not found.\n"); sys.exit(1)
    login = found.get("login") or {{}}
    if words[1] == "item":
        print(json.dumps(found)); sys.exit(0)
    if words[1] == "password":
        print(login.get("password") or ""); sys.exit(0)
    if not login.get("totp"):
        sys.stderr.write("No TOTP available for this login.\n"); sys.exit(1)
    print("123456"); sys.exit(0)
if words[:2] == ["create", "item"]:
    item = decoded() if len(words) == 2 else None
    if item is None:
        sys.stderr.write("fake bw: create item reads base64 JSON from stdin only\n"); sys.exit(1)
    number = full.get("next_id", 1)
    item = dict(item, id="browser-credentials-test-%d" % number, object="item",
                creationDate="2026-01-01T00:00:00.000Z", revisionDate="2026-01-01T00:00:00.000Z")
    put(items() + [item])
    full["next_id"] = number + 1
    save(state, **{{k: v for k, v in full.items() if k == "session_sha"}})
    print(json.dumps(item)); sys.exit(0)
if words[:2] == ["edit", "item"]:
    item = decoded() if len(words) == 3 else None
    all_items = items()
    at = next((n for n, i in enumerate(all_items) if len(words) == 3 and i.get("id") == words[2]), None)
    if item is None or at is None:
        sys.stderr.write("fake bw: edit item needs a known id and base64 JSON on stdin\n"); sys.exit(1)
    all_items[at] = dict(item, id=words[2], object="item", revisionDate="2026-01-02T00:00:00.000Z")
    put(all_items)
    print(json.dumps(all_items[at])); sys.exit(0)
sys.stderr.write("fake bw: unsupported command\n"); sys.exit(2)
'''

_SECURITY = r'''#!{python}
import json, os, sys
HERE = {here!r}
argv = sys.argv[1:]
with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv}}) + "\n")
if not argv or argv[0] != "find-generic-password":
    sys.exit(2)
def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None
with open(os.path.join(HERE, "db.json")) as f:
    db = json.load(f)
value = db.get("%s|%s" % (opt("-s"), opt("-a")))
if value is None or "-w" not in argv:
    sys.stderr.write("security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain.\n")
    sys.exit(44)
print(value)
'''


def _sha(value: Optional[str]) -> Optional[str]:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if isinstance(value, str) else None


def _write_exe(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class FakeBw:
    def __init__(self, folder: Path, appdata: Path):
        self.folder = folder
        self.bin = folder / "bw"
        self.appdata = appdata

    def calls(self) -> list[dict]:
        path = self.folder / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def commands(self) -> list[str]:
        return [c["argv"][0] if c["argv"] else "" for c in self.calls()]

    def log_text(self) -> str:
        path = self.folder / "calls.jsonl"
        return path.read_text() if path.exists() else ""

    # -- the item side (``sync``, ``list items``, ``get``, ``create item``, ``edit item``, ``lock``) --------------
    def _state(self) -> dict:
        path = self.appdata / "fake-bw-state.json"
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_state(self, data: dict) -> None:
        (self.appdata / "fake-bw-state.json").write_text(json.dumps(data))

    def state(self) -> Optional[str]:
        """The ``status`` the fake last wrote (``None`` before any write)."""
        return self._state().get("status")

    def unlock_with(self, session: str) -> None:
        """State ``unlocked`` with ``session`` as the one valid ``BW_SESSION`` (kept as its SHA-256 only)."""
        data = self._state()
        data.update(status="unlocked", session_sha=_sha(session))
        self._write_state(data)

    def set_sync_fail(self, fail: bool = True) -> None:
        data = self._state()
        data.update(sync_fail=fail)
        data.setdefault("status", "locked")
        self._write_state(data)

    def items(self) -> list[dict]:
        path = self.appdata / "fake-bw-items.json"
        return json.loads(path.read_text()) if path.exists() else []

    def add_item(self, item: dict) -> str:
        """Put ``item`` in the fake vault as if it were there before the test; returns its id."""
        data = self._state()
        number = data.get("next_id", 1)
        item = dict(item, id=item.get("id") or f"browser-credentials-test-{number}", object="item")
        (self.appdata / "fake-bw-items.json").write_text(json.dumps(self.items() + [item]))
        data["next_id"] = number + 1
        data.setdefault("status", "locked")
        self._write_state(data)
        return item["id"]

    def item_commands(self) -> list[list[str]]:
        """The arguments of every call after the first word, for the item commands only."""
        return [c["argv"] for c in self.calls() if c["argv"] and c["argv"][0] in ("create", "edit", "get", "list")]


def login_item(name: str, origin: str, username: str, password: str, totp=None, **extra) -> dict:
    """A Bitwarden login item in the shape ``bw get item`` prints (``type`` 1)."""
    item = {"organizationId": None, "collectionIds": None, "folderId": None, "type": 1, "name": name,
            "notes": None, "favorite": False, "fields": [], "reprompt": 0,
            "login": {"uris": [{"match": None, "uri": origin}], "username": username, "password": password,
                      "totp": totp}}
    item.update(extra)
    return item


def make_fake_bw(folder: Path, appdata: Path, *, password: str = "", client_id: str = "",
                 client_secret: str = "", initial: str = "locked", lock_rc: int = 0,
                 lock_sleep: float = 0.0) -> FakeBw:
    folder.mkdir(parents=True, exist_ok=True)
    appdata.mkdir(parents=True, exist_ok=True)
    expect = {"password": _sha(password), "client_id": _sha(client_id), "client_secret": _sha(client_secret),
              "initial": initial, "lock_rc": int(lock_rc), "lock_sleep": float(lock_sleep)}
    _write_exe(folder / "bw", _BW.format(python=sys.executable, here=str(folder), expect=expect))
    return FakeBw(folder, appdata)


class FakeSecurity:
    def __init__(self, folder: Path):
        self.folder = folder
        self.bin = folder / "security"

    def put(self, service: str, account: str, value: str) -> None:
        db_path = self.folder / "db.json"
        db = json.loads(db_path.read_text())
        db[f"{service}|{account}"] = value
        db_path.write_text(json.dumps(db))

    def calls(self) -> list[dict]:
        path = self.folder / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def log_text(self) -> str:
        path = self.folder / "calls.jsonl"
        return path.read_text() if path.exists() else ""


def make_fake_security(folder: Path) -> FakeSecurity:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "db.json").write_text("{}")
    _write_exe(folder / "security", _SECURITY.format(python=sys.executable, here=str(folder)))
    os.chmod(folder, 0o700)
    return FakeSecurity(folder)
