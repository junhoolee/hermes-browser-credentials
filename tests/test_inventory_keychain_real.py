"""The inventory's two keychain rows with the real ``/usr/bin/security`` (docs/protocol.md 11.10).

macOS only. Every keychain file is in ``tmp_path`` and named ``hermes-secure-input-test-*.keychain-db``; each is
deleted with ``security delete-keychain`` at the end of its test. Items and passwords are fake. The inventory calls
``security`` through a small wrapper that writes down each call's verb and then runs the real tool, so the tests can
show that listing never unlocks a keychain. The wrapper answers ``default-keychain`` with the test file, so the
default keychain row reads the test file too: the real login keychain is never read.
"""

from __future__ import annotations

import json
import os
import pwd
import stat
import subprocess
import sys
import uuid

import pytest

from browser_credentials import inventory
from browser_credentials.stores import keychain_file as kf

SECURITY = "/usr/bin/security"
pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                                reason="the real macOS security tool only")
PLUGIN_SVC = ("hermes-secure-input.example-one", "hermes-secure-input.example-two")
OTHER_SVC = "example-other-program-service"
WRAPPER = r'''#!{python}
import json, os, sys
argv = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(json.dumps(argv[:1] + [a for a in argv[1:] if a.startswith("/")]) + "\n")
if argv[:1] == ["default-keychain"]:
    print('    "%s"' % {default!r})
    sys.exit(0)
os.execv({security!r}, [{security!r}] + argv)
'''


def _sec(*argv):
    return subprocess.run([SECURITY, *argv], capture_output=True, timeout=10)


def _search_list() -> bytes:
    return subprocess.run([SECURITY, "list-keychains", "-d", "user"], capture_output=True, timeout=5).stdout


@pytest.fixture
def real(tmp_path, monkeypatch):
    """``(deps, path, home, calls)``: one test keychain file with two plugin items and one other item."""
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)  # security as measured (docs/protocol.md 14)
    before = _search_list()
    kc_dir = tmp_path / "Keychains"
    kc_dir.mkdir()
    profile = f"secure-input-test-{uuid.uuid4().hex[:8]}"
    root = tmp_path / "hermes-root"
    home = root / "profiles" / profile  # the profile's home, where its keychain state file lives
    home.mkdir(parents=True)
    path = kf.path_for(profile, keychain_dir=str(kc_dir))
    assert path.name.startswith("hermes-secure-input-test-")
    try:
        made = kf.ensure(profile, home, 300, security_path=SECURITY, keychain_dir=str(kc_dir))
        assert made["created"] is True and made["locked"] is False
        for svc in PLUGIN_SVC + (OTHER_SVC,):
            r = _sec("add-generic-password", "-s", svc, "-a", "hermes-secure-input", "-w", "fake-value", str(path))
            assert r.returncode == 0, r.stderr
        log = tmp_path / "calls.jsonl"
        wrapper = tmp_path / "security-wrapper"
        wrapper.write_text(WRAPPER.format(python=sys.executable, log=str(log), default=str(path), security=SECURITY))
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        deps = inventory.Deps(profile=profile, hermes_root=str(root), security_path=str(wrapper),
                              keychain_dir=str(kc_dir), lock_probe=kf.framework_lock_state)

        def calls():
            return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []

        yield deps, path, home, calls
    finally:
        if path.exists():
            _sec("delete-keychain", str(path))
        assert not path.exists()
        assert _search_list() == before


def _lock(path):
    assert _sec("lock-keychain", str(path)).returncode == 0
    assert kf.framework_lock_state(str(path)) == "locked"


def _state(home):
    p = home / "secure-input" / "keychain-state.json"
    return p.read_bytes() if p.exists() else None


def test_a_locked_profile_keychain_file_gives_the_same_names_and_count_as_an_open_one(real):
    deps, path, home, calls = real
    opened = inventory.collect_keychain_file(deps)
    assert opened["status"] == "ok" and opened["locked"] is False and opened["count"] == 3
    _lock(path)
    state = _state(home)
    locked = inventory.collect_keychain_file(deps)
    assert locked["status"] == "ok" and locked["locked"] is True and locked["count"] == 3
    assert locked["items"] == opened["items"]
    assert sorted(i["service"] for i in locked["items"]) == sorted(PLUGIN_SVC + (OTHER_SVC,))
    assert kf.framework_lock_state(str(path)) == "locked"  # still locked: the list did not open it
    assert _state(home) == state  # and wrote no keychain state
    verbs = [c[0] for c in calls()]
    assert verbs == ["dump-keychain", "dump-keychain"], verbs  # never unlock-keychain, -i or show-keychain-info


def test_a_locked_profile_keychain_file_whose_password_is_unknown_is_not_tried(real):
    """No state file (the password is not known): 0.5.0 tried the first password here; the list now never does."""
    deps, path, home, calls = real
    (home / "secure-input" / "keychain-state.json").unlink()
    _lock(path)
    row = inventory.collect_keychain_file(deps)
    assert [c[0] for c in calls()] == ["dump-keychain"]
    assert _state(home) is None and kf.framework_lock_state(str(path)) == "locked"
    assert row["status"] == "ok" and row["count"] == 3 and row["locked"] is True


def test_a_locked_default_keychain_gives_the_same_names_and_count_as_an_open_one(real):
    deps, path, _home, calls = real
    opened = inventory.collect_keychain_default(deps)
    assert opened["status"] == "ok" and opened["locked"] is False
    assert opened["count"] == 2 and opened["other_items_count"] == 1
    _lock(path)
    locked = inventory.collect_keychain_default(deps)
    assert locked["status"] == "ok" and locked["locked"] is True
    assert locked["count"] == 2 and locked["other_items_count"] == 1 and locked["items"] == opened["items"]
    assert OTHER_SVC not in str(locked)
    assert kf.framework_lock_state(str(path)) == "locked"
    assert [c[0] for c in calls()] == ["default-keychain", "dump-keychain"] * 2
