"""The profile keychain file with the real ``/usr/bin/security`` (card t_1646e362 section 10, tests 10 to 15).

macOS only. Every keychain file is in ``tmp_path`` and named ``hermes-secure-input-test-*.keychain-db`` (the profile
names below start with ``secure-input-test-``); each is deleted with ``security delete-keychain`` at the end of its
test. Passwords and values are fake. No test touches a locked file without its password (that shows a dialog).
"""

from __future__ import annotations

import os
import pwd
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from browser_credentials.stores import keychain
from browser_credentials.stores import keychain_file as kf

SECURITY = "/usr/bin/security"
pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                                reason="the real macOS security tool only")
SVC = "hermes-secure-input.test-real"
ACCT = "hermes-secure-input"
_SEARCH_LIST: dict = {}


def _sec(*argv, stdin=None):
    return subprocess.run([SECURITY, *argv], input=stdin, capture_output=True, timeout=5)


def _search_list() -> bytes:
    """The user's search list (``security`` reads it under ``$HOME``, which conftest points at a temporary folder:
    the real home here)."""
    env = dict(os.environ, HOME=pwd.getpwuid(os.getuid()).pw_dir)
    out = subprocess.run([SECURITY, "list-keychains", "-d", "user"], capture_output=True, timeout=5, env=env).stdout
    assert out.strip()
    return out


@pytest.fixture(scope="module", autouse=True)
def _search_list_unchanged():
    """Test 15: the user's keychain search list is the same after the tests."""
    _SEARCH_LIST["before"] = _search_list()
    yield
    assert _search_list() == _SEARCH_LIST["before"]


@pytest.fixture
def kc(tmp_path, monkeypatch):
    """``(new_profile(), kw, home)``: profile names whose files are made in ``tmp_path``; all deleted after."""
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)  # security as measured (docs/protocol.md 14)
    kc_dir = tmp_path / "Keychains"
    kc_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    made = []

    def new_profile() -> str:
        p = f"secure-input-test-{uuid.uuid4().hex[:8]}"
        assert kf.name_for(p).startswith("hermes-secure-input-test-")
        made.append(p)
        return p

    kw = {"security_path": SECURITY, "keychain_dir": str(kc_dir)}
    yield new_profile, kw, home
    for p in made:
        path = kf.path_for(p, keychain_dir=str(kc_dir))
        if path.exists():
            _sec("delete-keychain", str(path))
        assert not path.exists()
    assert not [f for f in kc_dir.iterdir() if f.name.endswith(".keychain-db")]


def _req(profile, home, value=None, *, lock_after=300, overwrite=True):
    r = {"service": SVC, "account": ACCT, "listed": False, "request_id": uuid.uuid4().hex, "profile": profile,
         "home": str(home), "lock_after_seconds": lock_after}
    if value is not None:
        r.update(value=value, overwrite=overwrite)
    return r


def _read(path: Path) -> str:
    out = _sec("find-generic-password", "-s", SVC, "-a", ACCT, "-w", str(path))
    assert out.returncode == 0, out.stderr
    return out.stdout.decode().strip()


def _save(profile, home, value, kw):
    req = _req(profile, home, value)
    assert keychain.preflight(req, **kw)["available"] is True
    return keychain.save(req, **kw)


def test_make_write_read_exists_overwrite_and_delete(kc):
    new_profile, kw, home = kc
    p = new_profile()
    path = kf.path_for(p, keychain_dir=kw["keychain_dir"])
    assert keychain.preflight(_req(p, home), **kw) == {"available": True, "reason": None, "exists": False}
    assert not path.exists()  # the check makes nothing
    first = _save(p, home, "fake-value-one", kw)
    assert first["saved"] is True and first["keychain_created"] is True and first["keychain_file"] == kf.name_for(p)
    assert _read(path) == "fake-value-one"
    assert kf.read_state(home, p) == "initial"
    assert keychain.preflight(_req(p, home), **kw)["exists"] is True
    second = _save(p, home, "fake-value-two", kw)
    assert second["saved"] is True and second["replaced"] is True and second["keychain_created"] is False
    assert second["tmp_left"] is False
    assert _read(path) == "fake-value-two"
    assert _sec("delete-generic-password", "-s", SVC, "-a", ACCT, str(path)).returncode == 0
    assert keychain.preflight(_req(p, home), **kw)["exists"] is False


def test_a_locked_file_with_the_first_password_is_opened_and_written(kc):
    new_profile, kw, home = kc
    p = new_profile()
    assert _save(p, home, "fake-before-lock", kw)["saved"] is True
    assert kf.lock(p, **kw)["ok"] is True
    assert kf.framework_lock_state(str(kf.path_for(p, keychain_dir=kw["keychain_dir"]))) == "locked"
    res = _save(p, home, "fake-after-lock", kw)
    assert res["saved"] is True
    assert _read(kf.path_for(p, keychain_dir=kw["keychain_dir"])) == "fake-after-lock"


def test_after_set_password_only_the_new_password_opens(kc):
    new_profile, kw, home = kc
    p = new_profile()
    assert _save(p, home, "fake-value", kw)["saved"] is True
    assert kf.set_password(p, home, p, "fake-new-pass-1", **kw)["ok"] is True
    assert kf.read_state(home, p) == "changed"
    assert kf.lock(p, **kw)["ok"] is True
    assert kf.unlock(p, home, p, **kw)["error"] == "wrong_password"
    assert kf.unlock(p, home, "fake-new-pass-1", **kw)["ok"] is True
    # locked with a changed password: the save is refused and writes nothing
    assert kf.lock(p, **kw)["ok"] is True
    got = keychain.preflight(_req(p, home, "fake-other"), **kw)
    assert got == {"available": False, "reason": "keychain_locked", "exists": True}
    assert kf.unlock(p, home, "fake-new-pass-1", **kw)["ok"] is True
    assert _read(kf.path_for(p, keychain_dir=kw["keychain_dir"])) == "fake-value"


@pytest.mark.parametrize("seconds", [300, 0, 60])
def test_lock_setting_shows_in_show_keychain_info(kc, seconds):
    new_profile, kw, home = kc
    p = new_profile()
    got = kf.ensure(p, home, seconds, **kw)
    assert got["created"] is True
    assert kf.status(p, home, **kw)["lock_after_seconds"] == seconds
    info = _sec("show-keychain-info", str(kf.path_for(p, keychain_dir=kw["keychain_dir"])))
    text = (info.stdout + info.stderr).decode()
    assert "lock-on-sleep" in text
    assert (f"timeout={seconds}s" in text) if seconds else ("no-timeout" in text)


def test_an_open_file_stays_open_after_the_first_password_is_refused(kc):
    """Review 1 fix 3 (docs/protocol.md 14.3 item 7): an open file whose password is no longer the first one, with
    no state file. ``ensure`` tries the first password once (rc 51), marks ``changed`` and asks the lock state again.
    Measured: the refused try leaves the file open, so the save goes on. Nothing reads or writes a locked file."""
    new_profile, kw, home = kc
    p = new_profile()
    path = kf.path_for(p, keychain_dir=kw["keychain_dir"])
    assert _save(p, home, "fake-before", kw)["saved"] is True
    assert kf.set_password(p, home, p, "fake-new-pass-2", **kw)["ok"] is True
    assert kf.framework_lock_state(str(path)) == "unlocked"
    (home / kf.STATE_DIR / kf.STATE_FILE).unlink()
    assert kf.read_state(home, p) is None
    out = kf.ensure(p, home, 300, create=False, **kw)
    state = kf.framework_lock_state(str(path))
    assert state == "unlocked"
    assert out["ok"] is True and out["locked"] is False and out["password_state"] == "changed"
    assert kf.read_state(home, p) == "changed"
    res = _save(p, home, "fake-after", kw)
    assert res["saved"] is True and res["replaced"] is True
    assert _read(path) == "fake-after"


def test_two_profiles_keep_their_own_values_under_one_item_name(kc):
    new_profile, kw, home = kc
    a, b = new_profile(), new_profile()
    assert _save(a, home, "fake-value-a", kw)["saved"] is True
    assert _save(b, home, "fake-value-b", kw)["saved"] is True
    assert _read(kf.path_for(a, keychain_dir=kw["keychain_dir"])) == "fake-value-a"
    assert _read(kf.path_for(b, keychain_dir=kw["keychain_dir"])) == "fake-value-b"


def test_the_search_list_did_not_change_so_far():
    assert _search_list() == _SEARCH_LIST["before"]
