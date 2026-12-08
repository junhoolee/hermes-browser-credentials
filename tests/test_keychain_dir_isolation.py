"""A test never opens the real ``~/Library/Keychains`` (docs/protocol.md 8.2, 8.4).

The server and the storage processes a test starts are other processes: a ``monkeypatch`` in pytest does not reach
them. conftest puts a temporary keychain folder in ``storage.KEYCHAIN_DIR``; ``start_request`` and ``run_storage``
send it to their child, and the storage process uses it instead of ``~/Library/Keychains``.

The structural tests make ``hermes-default.keychain-db`` in that temporary folder with the real ``security`` (first
password: the profile name, as the plugin makes it), lock it, start the real server for profile ``default``, and look
at the temporary file: the create-time check opens a locked file whose password is still the first one, so an open
temporary file proves the child used the temporary folder. macOS only. Values are fake.
"""

from __future__ import annotations

import os
import pwd
import subprocess
import sys
from pathlib import Path

import pytest

from helpers.browser_client import BrowserClient
from browser_credentials.stores import keychain_file as kf
from test_server_stores import KC_SERVICE, spec_of

SECURITY = "/usr/bin/security"
real_security = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                                   reason="the real macOS security tool only")


@pytest.fixture
def locked_default_file(child_keychain_dir, tmp_path):
    """``hermes-default.keychain-db`` with its first password in the temporary keychain folder, locked; deleted after."""
    state_home = tmp_path / "kc-state"
    state_home.mkdir()
    made = kf.ensure("default", state_home, 300, create=True, security_path=SECURITY,
                     keychain_dir=str(child_keychain_dir))
    path = kf.path_for("default", keychain_dir=str(child_keychain_dir))
    try:
        assert made["ok"] is True and made["created"] is True, made
        assert kf.lock("default", security_path=SECURITY, keychain_dir=str(child_keychain_dir))["ok"] is True
        assert kf.framework_lock_state(str(path)) == "locked"
        yield path
    finally:
        if path.exists():
            subprocess.run([SECURITY, "delete-keychain", str(path)], capture_output=True, timeout=5)
        assert not path.exists()


def _start(spec_dict, static_dir, fake_tailscale):
    from browser_credentials.launcher import start_request
    from browser_credentials.serve import ServeManager

    return start_request(spec_of(spec_dict), static_dir=static_dir, serve=ServeManager(bin=str(fake_tailscale.bin)))


@real_security
def test_the_create_time_check_of_a_real_server_opens_the_temporary_file(locked_default_file, spec_dict, static_dir,
                                                                         fake_tailscale):
    h = _start(spec_dict, static_dir, fake_tailscale)
    try:
        # the create-time check runs before the server says it is ready (A.6)
        assert kf.framework_lock_state(str(locked_default_file)) == "unlocked"
    finally:
        h.cancel()


def _real_hermes_files() -> list:
    return sorted(p.name for p in kf.default_keychain_dir().glob("hermes-*.keychain-db"))


@real_security
def test_a_save_through_a_real_server_makes_the_file_in_the_temporary_folder(child_keychain_dir, spec_dict,
                                                                             static_dir, fake_tailscale):
    path = kf.path_for("default", keychain_dir=str(child_keychain_dir))
    real_before = _real_hermes_files()
    h = _start(spec_dict, static_dir, fake_tailscale)
    try:
        c = BrowserClient(h.local_url)
        assert c.open().status_code == 200
        r = c.submit({"kind": "api_key", "target_profile": "default", "value": "example-fake-value-0001"})
        assert r.status_code == 200, r.text
        outcome = h.wait(timeout=30)
        assert outcome.status == "saved", outcome
        assert path.is_file()                       # the save made the profile file in the temporary folder
        got = subprocess.run([SECURITY, "find-generic-password", "-s", KC_SERVICE, "-a", "hermes-secure-input",
                              str(path)], capture_output=True, timeout=5)
        assert got.returncode == 0                  # the item is there (attributes only, no value read)
    finally:
        h.cancel()
        if path.exists():
            subprocess.run([SECURITY, "delete-keychain", str(path)], capture_output=True, timeout=5)
    assert not path.exists()
    assert _real_hermes_files() == real_before


# ---- which folder a child may be given (docs/protocol.md 8.4) ---------------------------------------------------

def test_no_folder_is_the_users_keychains_folder():
    real = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Keychains"
    assert kf.usable_keychain_dir(None) is None
    assert kf.path_for("default") == real / "hermes-default.keychain-db"
    assert kf.path_for("example-profile", keychain_dir=kf.usable_keychain_dir(None)) == \
        real / "hermes-example-profile.keychain-db"


def test_the_real_keychains_folder_or_one_under_it_counts_as_no_folder():
    real = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Keychains"
    assert kf.usable_keychain_dir(str(real)) is None
    assert kf.usable_keychain_dir(str(real) + "/") is None
    assert kf.usable_keychain_dir(real / "example-sub") is None


def test_only_an_existing_folder_under_the_temporary_folder_is_used(child_keychain_dir, tmp_path):
    assert kf.usable_keychain_dir(str(child_keychain_dir)) == os.path.realpath(child_keychain_dir)
    assert kf.usable_keychain_dir(child_keychain_dir) == os.path.realpath(child_keychain_dir)
    assert kf.usable_keychain_dir(str(tmp_path / "example-missing")) is None      # not there
    (tmp_path / "example-file").write_text("x")
    assert kf.usable_keychain_dir(str(tmp_path / "example-file")) is None         # not a folder
    assert kf.usable_keychain_dir("keychains") is None                             # not absolute
    assert kf.usable_keychain_dir("/usr") is None                                  # not under the temporary folder (the checkout itself may be under /tmp)
    assert kf.usable_keychain_dir("") is None
    assert kf.usable_keychain_dir(123) is None


# ---- the storage process passes a usable folder on to the keychain code (docs/protocol.md 8.2) ------------------

def _real_keychains() -> str:
    return str(Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Keychains")


@pytest.fixture
def seen(monkeypatch, hermes_root):
    """Runs the storage process' ``_run`` in this process with the keychain code replaced by recorders that say
    which folder the profile's keychain file is in while they run."""
    from browser_credentials import storage
    from browser_credentials.stores import keychain, keychain_ops

    monkeypatch.setenv("HERMES_HOME", str(hermes_root))
    got: list = []

    def rec(name, answer):
        def f(request, **kw):
            got.append((name, str(kf.path_for("default", keychain_dir=kw.get("keychain_dir")).parent)))
            return answer
        return f

    monkeypatch.setattr(keychain, "preflight", rec("preflight", {"available": True, "reason": None, "exists": False}))
    monkeypatch.setattr(keychain, "save", rec("save", {"saved": True, "replaced": False, "error": None}))
    for name in ("inspect", "change_password", "unlock"):
        monkeypatch.setattr(keychain_ops, name, rec(name, {"ok": True, "error": None}))
    def run(**request):
        storage._run(request)
        return list(got)
    return run


KC_REQ = {"keychain": {"id": None, "service": KC_SERVICE, "account": "hermes-secure-input", "listed": False}}


@pytest.mark.parametrize("phase", ["preflight", "save"])
def test_the_keychain_store_gets_the_sent_folder(seen, child_keychain_dir, phase):
    extra = {"value": "example-fake-value", "masked_check": True} if phase == "save" else {}
    got = seen(phase=phase, kind="api_key", stores=["keychain"], request_id="0" * 32, profile="default",
               keychain_dir=str(child_keychain_dir), **KC_REQ, **extra)
    assert got and all(kd == os.path.realpath(child_keychain_dir) for _, kd in got)
    assert kf.path_for("default").parent == kf.default_keychain_dir()  # only while the request ran


@pytest.mark.parametrize("kind,phase,op", [("keychain_unlock", "inspect", "inspect"),
                                           ("keychain_password", "save", "change_password"),
                                           ("keychain_unlock", "save", "unlock")])
def test_the_keychain_file_requests_get_the_sent_folder(seen, child_keychain_dir, kind, phase, op):
    got = seen(phase=phase, kind=kind, stores=[], request_id="0" * 32, profile="default",
               keychain_dir=str(child_keychain_dir))
    assert got == [(op, os.path.realpath(child_keychain_dir))]


@pytest.mark.parametrize("bad", [None, "", "relative", "/nonexistent-example", "REAL"])
def test_a_missing_or_refused_folder_is_no_folder(seen, bad):
    req = {"phase": "inspect", "kind": "keychain_unlock", "stores": [], "request_id": "0" * 32, "profile": "default"}
    if bad is not None:
        req["keychain_dir"] = _real_keychains() if bad == "REAL" else bad
    assert seen(**req) == [("inspect", str(kf.default_keychain_dir()))]


# ---- the plugin itself never sends a folder ------------------------------------------------------------------------

def test_the_plugin_sends_no_folder_when_no_test_set_one(monkeypatch):
    from browser_credentials import launcher, plugin, storage
    from test_plugin import FakeCtx

    monkeypatch.setattr(storage, "KEYCHAIN_DIR", None)   # as in the gateway: nothing sets it
    svc = plugin.BrowserCredentials(FakeCtx())                    # as register() makes it
    assert svc._start is launcher.start_request
    assert "keychain_dir" not in svc._start_kwargs
    assert storage.child_keychain_dir() is None            # start_request and run_storage then send no folder


# ---- the guard: a child started without the temporary folder fails the test (conftest) ---------------------------

def test_the_guard_sees_a_storage_process_started_without_the_folder(hermes_root):
    import json as _json
    from browser_credentials import storage

    request = {"phase": "count", "kind": "inventory", "stores": [], "request_id": "0" * 32, "profile": "default"}
    subprocess.run([sys.executable, "-P", "-m", "browser_credentials.storage"], input=_json.dumps(request).encode(),
                   capture_output=True, env=storage._child_env(Path(hermes_root)), cwd=str(storage.PLUGIN_ROOT),
                   timeout=60)
    import conftest
    assert conftest.take_unguarded_spawns() == ["browser_credentials.storage"]


def test_the_guard_lets_a_spawn_through_after_the_folder_was_taken(hermes_root):
    import json as _json
    from browser_credentials import storage

    request = {"phase": "count", "kind": "inventory", "stores": [], "request_id": "0" * 32, "profile": "default",
               "keychain_dir": storage.child_keychain_dir()}
    subprocess.run([sys.executable, "-P", "-m", "browser_credentials.storage"], input=_json.dumps(request).encode(),
                   capture_output=True, env=storage._child_env(Path(hermes_root)), cwd=str(storage.PLUGIN_ROOT),
                   timeout=60)
    import conftest
    assert conftest.take_unguarded_spawns() == []
