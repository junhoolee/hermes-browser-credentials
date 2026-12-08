"""The storage process for keychain_password and keychain_unlock (card t_b2b7eeb8 6.1; docs/protocol.md 8.6).

The real ``python -m browser_credentials.storage`` runs through a wrapper that binds ``keychain_ops`` (and the keychain
store module) to the fake ``security`` (tests/test_store_keychain.Fake), its keychain folder and lock state.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from browser_credentials import config, storage
from browser_credentials.stores import keychain_file as kf
from test_store_keychain import Fake

NEW = "storage-New-pass1"
CURRENT = "storage-Current-2"

BOOT = r"""
import functools, json, sys
from browser_credentials.stores import keychain, keychain_ops
SEC = {sec!r}
KC_DIR = {kc_dir!r}
STATE = {state!r}

def lock_probe(path):
    f = json.load(open(STATE)).get("files", {{}}).get(str(path))
    return "missing" if f is None else ("locked" if f["locked"] else "unlocked")

kw = dict(security_path=SEC, keychain_dir=KC_DIR, lock_probe=lock_probe)
for mod, names in ((keychain, ("preflight", "save")), (keychain_ops, ("inspect", "change_password", "unlock"))):
    for n in names:
        setattr(mod, n, functools.partial(getattr(mod, n), **kw))
from browser_credentials import storage
sys.exit(storage.main())
"""


def ops_python(folder: Path, fake: Fake) -> Path:
    """A ``python`` stand-in whose storage grandchild runs with the fake ``security``; anything else unchanged."""
    folder.mkdir(parents=True, exist_ok=True)
    boot = folder / "boot.py"
    boot.write_text(BOOT.format(sec=str(fake.path), kc_dir=str(fake.kc_dir), state=str(fake.state_path)))
    wrapper = folder / "python-wrapper"
    wrapper.write_text("#!/bin/sh\n"
                       "case \"$*\" in\n"
                       f"  *browser_credentials.storage*) exec '{sys.executable}' -P '{boot}' ;;\n"
                       "esac\n"
                       f"exec '{sys.executable}' \"$@\"\n")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    return wrapper


@pytest.fixture
def fake(tmp_path):
    (tmp_path / "sec").mkdir()
    return Fake(tmp_path / "sec")


@pytest.fixture
def python(tmp_path, fake):
    return ops_python(tmp_path / "py", fake)


PROFILE = "default"  # its folder is hermes_root


def req(phase="save", kind="keychain_password", **extra):
    return {"phase": phase, "kind": kind, "stores": [], "request_id": "0" * 32, "profile": PROFILE,
            "keychain_lock_after_seconds": 120, **extra}


def run_raw(python, home, request):
    """Run the storage process like ``run_storage`` does, but keep stdout and stderr (to look for passwords)."""
    env = storage._child_env(Path(home))
    request = dict(request, keychain_dir=storage.child_keychain_dir())  # never ~/Library/Keychains (conftest)
    p = subprocess.run([str(python), "-P", "-m", "browser_credentials.storage"], input=json.dumps(request).encode(),
                       capture_output=True, env=env, cwd=str(storage.PLUGIN_ROOT), timeout=30)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def lines(out):
    return [json.loads(x) for x in out.splitlines() if x.strip()]


def test_inspect_says_what_the_file_is(python, fake, hermes_root):
    fake.make_keychain(PROFILE, locked=True)
    kf.write_state(hermes_root, PROFILE, kf.INITIAL)
    rc, out, err = run_raw(python, hermes_root, req("inspect"))
    assert rc == 0 and err == ""
    # keychain_password's inspect: the auto-lock time is only read for the unlock tool (docs/protocol.md 11.5)
    assert lines(out) == [{"event": "keychain_file", "exists": True, "password_state": "initial", "locked": False,
                           "opened": True, "error": None, "lock_after_seconds": None}, {"event": "done", "ok": True}]


def test_keychain_password_save_answers_one_line_and_never_a_password(python, fake, hermes_root):
    fake.make_keychain(PROFILE, password=CURRENT, locked=True)
    kf.write_state(hermes_root, PROFILE, kf.CHANGED)
    rc, out, err = run_raw(python, hermes_root, req(new_password=NEW, current_password=CURRENT,
                                                    expected={"exists": True, "needs_current": True}))
    assert rc == 0
    assert lines(out) == [{"event": "keychain_file", "ok": True, "error": None, "action": "password_changed",
                           "password_state": "changed"}, {"event": "done", "ok": True}]
    assert fake.file(fake.kc_path(PROFILE))["password"] == NEW
    for p in (NEW, CURRENT):
        assert p not in out and p not in err


def test_a_wrong_password_is_one_word(python, fake, hermes_root):
    fake.make_keychain(PROFILE, password=CURRENT, locked=True)
    kf.write_state(hermes_root, PROFILE, kf.CHANGED)
    rc, out, err = run_raw(python, hermes_root, req(kind="keychain_unlock", password="wrong-one"))
    assert lines(out)[0] == {"event": "keychain_file", "ok": False, "error": "wrong_password", "action": None,
                             "password_state": None, "lock_after_seconds": None}
    assert rc == 0 and "wrong-one" not in out + err


def test_the_home_is_the_processes_own_never_a_request_field(python, fake, hermes_root, tmp_path):
    fake.make_keychain(PROFILE, password=CURRENT, locked=True)
    kf.write_state(hermes_root, PROFILE, kf.CHANGED)
    other = tmp_path / "other-home"
    other.mkdir()
    rc, out, _ = run_raw(python, hermes_root, req(kind="keychain_unlock", password=CURRENT, home=str(other)))
    assert lines(out)[0]["ok"] is True
    assert kf.read_state(hermes_root, PROFILE) == "changed" and not (other / "secure-input").exists()


@pytest.mark.parametrize("bad", [{"phase": "preflight"}, {"phase": "nope"}, {"phase": None}])
def test_other_phases_are_refused(python, fake, hermes_root, bad):
    rc, out, _ = run_raw(python, hermes_root, dict(req(), **bad))
    assert lines(out) == [{"event": "done", "ok": False, "error": "internal_error"}] and rc == 3


def test_run_storage_collects_the_line(python, fake, hermes_root):
    fake.make_keychain(PROFILE, password=CURRENT)
    kf.write_state(hermes_root, PROFILE, kf.CHANGED)
    raw = storage.run_storage(str(python), hermes_root, req(kind="keychain_unlock", password=CURRENT))
    assert raw["keychain_file"] == {"ok": True, "error": None, "action": "unlocked", "password_state": "changed",
                                    "lock_after_seconds": 120}
    assert raw["done"] == {"event": "done", "ok": True} and raw["timed_out"] is False


@pytest.mark.parametrize("kind", config.KEYCHAIN_FILE_KINDS)
def test_the_time_limit_is_the_keychain_store_limit(kind):
    assert storage.request_timeout(req(kind=kind)) == config.STORE_TIMEOUT_S["keychain"] == 20.0
    assert storage.request_timeout(req("inspect", kind=kind)) == config.PREFLIGHT_AT_CREATE_TIMEOUT_S


def test_the_time_limits_of_the_other_kinds_did_not_change():
    assert storage.request_timeout({"phase": "save", "kind": "api_key", "stores": ["env", "keychain"]}) == 30.0
    assert storage.request_timeout({"phase": "preflight", "kind": "secret", "stores": ["keychain"]}) == 10.0


def test_the_line_keeps_only_known_fields():
    got = {"preflight": {}, "stores": {}, "done": None, "timed_out": False, "returncode": None}
    storage._take_line(got, json.dumps({"event": "keychain_file", "ok": True, "error": None, "action": "unlocked",
                                        "password_state": "changed", "password": "x"}).encode(), [])
    assert got["keychain_file"] == {"ok": True, "error": None, "action": "unlocked", "password_state": "changed"}
