"""keychain_password and keychain_unlock with the real ``/usr/bin/security`` (card t_b2b7eeb8 section 9, tests 14 to
16, and test 8 for the real run).

macOS only. The server runs in this process (``Harness``); each save goes through a real storage process
(``run_storage``) whose ``keychain_ops`` and ``keychain`` calls are bound to the real ``security`` and to a keychain
folder in ``tmp_path``. Every keychain file is named ``hermes-secure-input-test-*.keychain-db`` and deleted with
``security delete-keychain`` at the end. Passwords and values are fake. No call meets a locked file without its
password (that would show a dialog): a changed-password file is only probed (``framework_lock_state``) while locked.
"""

from __future__ import annotations

import json
import os
import pwd
import stat
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from browser_credentials.spec import RequestSpec
from browser_credentials.storage import run_storage
from browser_credentials.stores import keychain
from browser_credentials.stores import keychain_file as kf
from test_server_app import Harness
from test_server_stores import audit

SECURITY = "/usr/bin/security"
pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                                reason="the real macOS security tool only")
SVC = "hermes-secure-input.test-kcreq"
ACCT = "hermes-secure-input"
NEW = "real-New-pass-7f3a"
CURRENT_WRONG = "real-Wrong-pass-9c1d"
_SEARCH: dict = {}

BOOT = r"""
import functools, sys
from browser_credentials.stores import keychain, keychain_ops
kw = dict(security_path={sec!r}, keychain_dir={kc_dir!r})
for mod, names in ((keychain_ops, ("inspect", "change_password", "unlock")), (keychain, ("preflight", "save"))):
    for n in names:
        setattr(mod, n, functools.partial(getattr(mod, n), **kw))
from browser_credentials import storage
sys.exit(storage.main())
"""


def _sec(*argv, stdin=None):
    return subprocess.run([SECURITY, *argv], input=stdin, capture_output=True, timeout=5)


def _search_list() -> bytes:
    env = dict(os.environ, HOME=pwd.getpwuid(os.getuid()).pw_dir)
    out = subprocess.run([SECURITY, "list-keychains", "-d", "user"], capture_output=True, timeout=5, env=env).stdout
    assert out.strip()
    return out


@pytest.fixture(scope="module", autouse=True)
def _search_list_unchanged():
    """Test 16: the user's keychain search list is the same after the tests."""
    _SEARCH["before"] = _search_list()
    yield
    assert _search_list() == _SEARCH["before"]


@pytest.fixture
def real(tmp_path, hermes_root, static_dir, monkeypatch):
    """``(make_harness(kind), profile, home, kw, python)`` for one ``secure-input-test-*`` profile."""
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)  # security as measured (docs/protocol.md 14)
    kc_dir = tmp_path / "Keychains"
    kc_dir.mkdir()
    profile = f"secure-input-test-{uuid.uuid4().hex[:8]}"
    assert kf.name_for(profile).startswith("hermes-secure-input-test-")
    home = hermes_root / "profiles" / profile
    home.mkdir(parents=True)
    kw = {"security_path": SECURITY, "keychain_dir": str(kc_dir)}
    folder = tmp_path / "py"
    folder.mkdir()
    boot = folder / "boot.py"
    boot.write_text(BOOT.format(sec=SECURITY, kc_dir=str(kc_dir)))
    python = folder / "python-wrapper"
    python.write_text(f"#!/bin/sh\nexec '{sys.executable}' -P '{boot}'\n")
    python.chmod(python.stat().st_mode | stat.S_IXUSR)
    seen: list[dict] = []

    def store(h, request):
        raw = run_storage(str(python), h, request)
        seen.append(raw)
        return raw

    def make_harness(kind):
        d = {"kind": kind, "purpose": "시험용 키체인", "label": f"키체인 {kf.name_for(profile)}",
             "requester": {"type": "agent", "profile": profile, "platform": "slack", "session_key": "s",
                           "user_id": "U1"},
             "target_profile": profile, "profile_editable": False, "env_var": None, "origin": None, "site": None,
             "hermes_root": str(hermes_root)}
        h = Harness(RequestSpec.from_dict(d), static_dir, store=store)
        h.ctx.profiles = ["default", profile]
        h.ctx.run_create_preflight()
        return h

    yield make_harness, profile, home, kw, seen
    path = kf.path_for(profile, keychain_dir=str(kc_dir))
    if path.exists():
        _sec("delete-keychain", str(path))
    assert not path.exists()
    assert not [f for f in kc_dir.iterdir() if f.name.endswith(".keychain-db")]


def _item_req(profile, home, value=None):
    r = {"service": SVC, "account": ACCT, "listed": False, "request_id": uuid.uuid4().hex, "profile": profile,
         "home": str(home), "lock_after_seconds": 300}
    if value is not None:
        r.update(value=value, overwrite=True)
    return r


def _read(path: Path) -> str:
    out = _sec("find-generic-password", "-s", SVC, "-a", ACCT, "-w", str(path))
    assert out.returncode == 0, out.stderr
    return out.stdout.decode().strip()


def test_change_lock_unlock_then_save_end_to_end(real, hermes_root):
    """Test 14, with test 8's checks on what the run left behind."""
    make_harness, p, home, kw, seen = real
    path = kf.path_for(p, keychain_dir=kw["keychain_dir"])
    assert kf.ensure(p, home, 300, create=True, **kw)["ok"] is True and kf.read_state(home, p) == "initial"

    h = make_harness("keychain_password")
    assert h.client.open().json()["target"]["keychain_file"] == {"name": kf.name_for(p), "exists": True,
                                                                  "needs_current": False}
    r = h.client.submit({"kind": "keychain_password", "target_profile": p, "new_password": NEW})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["storage"]["action"] == "password_changed"
    assert kf.read_state(home, p) == "changed"
    assert kf.framework_lock_state(str(path)) == "unlocked"  # left open

    assert kf.lock(p, **kw)["ok"] is True
    assert kf.unlock(p, home, p, **kw)["error"] == "wrong_password"  # the old (first) password no longer opens it
    assert kf.framework_lock_state(str(path)) == "locked"

    u = make_harness("keychain_unlock")
    u.client.open()
    bad = u.client.submit({"kind": "keychain_unlock", "target_profile": p, "password": CURRENT_WRONG})
    assert bad.status_code == 422 and bad.json()["error_code"] == "wrong_password"
    assert u.ctx.lc.failures == 1 and kf.framework_lock_state(str(path)) == "locked"
    good = u.client.submit({"kind": "keychain_unlock", "target_profile": p, "password": NEW})
    assert good.status_code == 200 and good.json()["result"]["storage"]["action"] == "unlocked"
    assert kf.framework_lock_state(str(path)) == "unlocked"

    req = _item_req(p, home, "fake-value-after-unlock")
    assert keychain.preflight(req, **kw)["available"] is True
    assert keychain.save(req, **kw)["saved"] is True
    assert _read(path) == "fake-value-after-unlock"

    blob = (json.dumps(seen, ensure_ascii=False) + json.dumps(audit(hermes_root), ensure_ascii=False)
            + json.dumps(h.terminal + u.terminal, ensure_ascii=False) + r.text + bad.text + good.text
            + (home / kf.STATE_DIR / kf.STATE_FILE).read_text())
    for secret in (NEW, CURRENT_WRONG):
        assert secret not in blob
    assert f"\"length\": {len(NEW)}" not in blob


def test_a_secret_save_into_a_changed_and_locked_file_is_refused(real):
    """Test 15: the save is ``keychain_locked`` and the item is not written; only the lock probe meets the locked
    file."""
    make_harness, p, home, kw, _seen = real
    path = kf.path_for(p, keychain_dir=kw["keychain_dir"])
    assert kf.ensure(p, home, 300, create=True, **kw)["ok"] is True
    first = _item_req(p, home, "fake-value-before")
    assert keychain.preflight(first, **kw)["available"] is True and keychain.save(first, **kw)["saved"] is True

    h = make_harness("keychain_password")
    h.client.open()
    assert h.client.submit({"kind": "keychain_password", "target_profile": p, "new_password": NEW}).status_code == 200
    assert kf.lock(p, **kw)["ok"] is True

    later = _item_req(p, home, "fake-value-refused")
    assert keychain.preflight(later, **kw) == {"available": False, "reason": "keychain_locked", "exists": True}
    got = keychain.save(later, **kw)
    assert got["saved"] is False and got["error"] == "keychain_locked"
    assert kf.unlock(p, home, NEW, **kw)["ok"] is True
    assert _read(path) == "fake-value-before"


def test_back_to_the_profile_name_is_initial_again(real):
    """Test 2 with the real tool: a new password equal to the profile name writes ``initial``; a locked file opens
    by itself again."""
    make_harness, p, home, kw, _seen = real
    assert kf.ensure(p, home, 300, create=True, **kw)["ok"] is True
    h = make_harness("keychain_password")
    h.client.open()
    assert h.client.submit({"kind": "keychain_password", "target_profile": p, "new_password": NEW}).status_code == 200
    back = make_harness("keychain_password")
    assert back.client.open().json()["target"]["keychain_file"]["needs_current"] is True
    r = back.client.submit({"kind": "keychain_password", "target_profile": p, "new_password": p,
                            "current_password": NEW})
    assert r.status_code == 200, r.text
    assert kf.read_state(home, p) == "initial"
    assert kf.lock(p, **kw)["ok"] is True
    assert kf.ensure(p, home, 300, create=False, **kw)["opened"] is True


def test_an_unlock_submit_into_an_open_file_still_checks_the_password(real):
    """Card 6.3: the file is open when the submit arrives; the same ``unlock`` call refuses a wrong password
    (``wrong_password``) and takes the right one (``saved``), and the file stays open."""
    make_harness, p, home, kw, _seen = real
    path = kf.path_for(p, keychain_dir=kw["keychain_dir"])
    assert kf.ensure(p, home, 300, create=True, **kw)["ok"] is True
    assert kf.set_password(p, home, p, NEW, **kw)["ok"] is True
    assert kf.framework_lock_state(str(path)) == "unlocked"
    u = make_harness("keychain_unlock")
    u.client.open()
    bad = u.client.submit({"kind": "keychain_unlock", "target_profile": p, "password": CURRENT_WRONG})
    assert bad.status_code == 422 and bad.json()["error_code"] == "wrong_password"
    assert kf.framework_lock_state(str(path)) == "unlocked"
    good = u.client.submit({"kind": "keychain_unlock", "target_profile": p, "password": NEW})
    assert good.status_code == 200 and good.json()["result"]["storage"]["action"] == "unlocked"
    assert kf.framework_lock_state(str(path)) == "unlocked"


def test_a_missing_file_is_made_with_the_new_password(real):
    """Test 3 with the real tool."""
    make_harness, p, home, kw, _seen = real
    path = kf.path_for(p, keychain_dir=kw["keychain_dir"])
    h = make_harness("keychain_password")
    assert h.client.open().json()["target"]["keychain_file"]["exists"] is False
    r = h.client.submit({"kind": "keychain_password", "target_profile": p, "new_password": NEW})
    assert r.status_code == 200, r.text
    assert path.exists() and kf.read_state(home, p) == "changed"
    assert kf.lock(p, **kw)["ok"] is True
    assert kf.unlock(p, home, p, **kw)["error"] == "wrong_password"
    assert kf.unlock(p, home, NEW, **kw)["ok"] is True
