"""A fake ``bw`` (Bitwarden CLI) and a fake ``security`` for ``secure_input_vault_unlock`` tests.

``make_fake_bw`` writes an executable ``bw`` into a folder the test puts first on ``PATH``. It answers:

- ``bw status``: ``{"status": "unauthenticated" | "locked" | "unlocked"}`` from a state file in
  ``BITWARDENCLI_APPDATA_DIR`` (the test's temporary data folder), else in the fake's own folder;
- ``bw login --apikey``: success (state ``locked``) when ``BW_CLIENTID`` and ``BW_CLIENTSECRET`` in its environment
  are the expected values, else ``client_id or client_secret is incorrect.`` and exit code 1;
- ``bw unlock --raw --passwordenv NAME``: a session token when ``NAME`` holds the expected password, ``Invalid
  master password.`` and exit code 1 when it does not, ``You are not logged in.`` and exit code 1 while the state is
  ``unauthenticated``.

The fake knows the expected values only by their SHA-256. Every call appends one JSON line to ``calls.jsonl`` with
its arguments and the names of its environment variables (never a value); tests read it with :meth:`FakeBw.calls`.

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
import hashlib, json, os, sys
HERE = {here!r}
EXPECT = {expect!r}
def h(v):
    return hashlib.sha256(v.encode("utf-8")).hexdigest() if isinstance(v, str) else None
data = os.environ.get("BITWARDENCLI_APPDATA_DIR") or HERE
state_file = os.path.join(data, "fake-bw-state.json")
try:
    with open(state_file) as f:
        state = json.load(f)["status"]
except (OSError, ValueError, KeyError):
    state = EXPECT["initial"]
argv = sys.argv[1:]
with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv, "env": sorted(os.environ), "appdata": os.environ.get("BITWARDENCLI_APPDATA_DIR"),
                        "state": state}}) + "\n")
def save(s):
    os.makedirs(data, exist_ok=True)
    with open(state_file, "w") as f:
        json.dump({{"status": s}}, f)
cmd = argv[0] if argv else ""
if cmd == "status":
    print(json.dumps({{"serverUrl": None, "status": state}}))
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


def make_fake_bw(folder: Path, appdata: Path, *, password: str, client_id: str = "",
                 client_secret: str = "", initial: str = "locked") -> FakeBw:
    folder.mkdir(parents=True, exist_ok=True)
    appdata.mkdir(parents=True, exist_ok=True)
    expect = {"password": _sha(password), "client_id": _sha(client_id), "client_secret": _sha(client_secret),
              "initial": initial}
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
