"""browser_credentials_unlock (target keychain) tells the auto-lock time the keychain file really has (docs/protocol.md 8.5, 11.5).

An already open file gets the current setting applied at the inspect step; the note and ``lock_after_seconds``
come from ``show-keychain-info`` read afterwards, never from the setting alone. The real storage process runs with
the fake ``security`` (tests/test_store_keychain.Fake) through the wrapper of test_keychain_requests_storage.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import storage
from browser_credentials.launcher import Outcome
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.stores import keychain_file as kf
from test_keychain_requests_storage import ops_python
from test_store_keychain import Fake

PROFILE = "default"  # its folder is hermes_root
NO_TIME = "한동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다."


class Ctx:
    plugin_id = "browser-credentials"
    profile_name = PROFILE

    def get_config(self, key, default=None):
        return default


@pytest.fixture
def fake(tmp_path):
    (tmp_path / "sec").mkdir()
    return Fake(tmp_path / "sec")


@pytest.fixture
def python(tmp_path, fake):
    return ops_python(tmp_path / "py", fake)


def service(hermes_root, python, lock_after, outcome=None):
    def start(spec, **kw):
        raise AssertionError("no link is needed for an open file")

    return BrowserCredentials(Ctx(), start=start, hermes_root=lambda: str(hermes_root), interrupted=lambda: False,
                       settings=lambda k, d: {"keychain_lock_after_seconds": lock_after}.get(k, d),
                       tool_deadline=lambda: None,
                       check_store=lambda home, req: storage.run_storage(str(python), home, req))


def settings_calls(fake):
    return [c["argv"] for c in fake.calls() if c["argv"][:1] == ["set-keychain-settings"]]


def info_calls(fake):
    return [c["argv"] for c in fake.calls() if c["argv"][:1] == ["show-keychain-info"]]


def test_an_open_file_gets_the_current_setting_and_the_note_says_it(fake, python, hermes_root):
    p = fake.make_keychain(PROFILE, locked=False, settings="lock-on-sleep timeout=300s")
    kf.write_state(hermes_root, PROFILE, kf.INITIAL)
    res = json.loads(service(hermes_root, python, 30).tool_keychain_unlock({}))
    assert res["status"] == "already_unlocked" and res["success"] is True
    assert "30초 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다." in res["note"]
    assert res["lock_after_seconds"] == 30
    assert settings_calls(fake) == [["set-keychain-settings", "-l", "-u", "-t", "30", p]]
    assert fake.file(p)["settings"] == "lock-on-sleep timeout=30s"


def test_when_applying_fails_the_note_says_the_time_the_file_has(fake, python, hermes_root):
    fake.make_keychain(PROFILE, locked=False, settings="lock-on-sleep timeout=300s")
    kf.write_state(hermes_root, PROFILE, kf.INITIAL)
    fake.set(settings_rc=1)
    res = json.loads(service(hermes_root, python, 30).tool_keychain_unlock({}))
    assert res["status"] == "already_unlocked"
    assert "5분 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다." in res["note"] and "30초" not in res["note"]
    assert res["lock_after_seconds"] == 300


def test_when_the_time_cannot_be_read_the_note_names_no_time(fake, python, hermes_root):
    fake.make_keychain(PROFILE, locked=False, settings="unreadable")
    kf.write_state(hermes_root, PROFILE, kf.INITIAL)
    fake.set(settings_rc=1)
    res = json.loads(service(hermes_root, python, 30).tool_keychain_unlock({}))
    assert res["status"] == "already_unlocked"
    assert f"열려 있습니다. {NO_TIME} 값을 읽는 명령" in res["note"]
    assert res["lock_after_seconds"] is None


def test_a_file_the_plugin_opened_reports_the_applied_time_once(fake, python, hermes_root):
    p = fake.make_keychain(PROFILE, locked=True, settings="lock-on-sleep timeout=300s")
    kf.write_state(hermes_root, PROFILE, kf.INITIAL)
    res = json.loads(service(hermes_root, python, 45).tool_keychain_unlock({}))
    assert res["status"] == "unlocked" and res["lock_after_seconds"] == 45 and "45초 동안" in res["note"]
    assert settings_calls(fake) == [["set-keychain-settings", "-l", "-u", "-t", "45", p]]


def test_a_locked_file_is_never_asked_for_its_settings(fake, python, hermes_root):
    fake.make_keychain(PROFILE, password="changed-pass-1", locked=True)
    kf.write_state(hermes_root, PROFILE, kf.CHANGED)
    raw = storage.run_storage(str(python), hermes_root, {
        "phase": "inspect", "kind": "keychain_unlock", "stores": [], "request_id": "0" * 32, "profile": PROFILE,
        "keychain_lock_after_seconds": 30})
    assert raw["keychain_file"]["error"] == "keychain_locked" and raw["keychain_file"]["lock_after_seconds"] is None
    assert info_calls(fake) == [] and settings_calls(fake) == []


def test_the_link_unlock_line_carries_the_time_the_file_has(fake, python, hermes_root):
    fake.make_keychain(PROFILE, password="changed-pass-1", locked=True, settings="lock-on-sleep timeout=300s")
    kf.write_state(hermes_root, PROFILE, kf.CHANGED)
    raw = storage.run_storage(str(python), hermes_root, {
        "phase": "save", "kind": "keychain_unlock", "stores": [], "request_id": "0" * 32, "profile": PROFILE,
        "keychain_lock_after_seconds": 120, "password": "changed-pass-1"})
    assert raw["keychain_file"]["ok"] is True and raw["keychain_file"]["lock_after_seconds"] == 120


def _linked(hermes_root, meta_lock_after, setting):
    outcome = Outcome(status="saved", meta={
        "request_id": "f" * 32, "kind": "keychain_unlock", "target_profile": PROFILE, "partial": False, "stores": [],
        "storage": {"type": "keychain_file", "keychain_file": "hermes-default", "action": "unlocked",
                    "profile": PROFILE},
        "keychain_file": {"name": "hermes-default", "password_state": "changed",
                          "lock_after_seconds": meta_lock_after}})

    class Handle:
        open_s, submit_s, funnel, request_id, url = 60, 300, False, "f" * 32, "https://example.invalid/t/"

        def __init__(self, spec, kw):
            self.spec, self.kw = spec, kw

        def wait(self, timeout=None, heartbeat=None):
            return outcome

        def cancel(self, *a, **kw):
            return outcome

    class Notes:
        def post_link(self, card):
            return "ref"

        def update(self, ref, text):
            pass

    locked_line = {"preflight": {}, "stores": {}, "done": {"event": "done", "ok": True}, "timed_out": False,
                   "keychain_file": {"exists": True, "password_state": "changed", "locked": True, "opened": False,
                                     "error": "keychain_locked", "lock_after_seconds": None}}
    svc = BrowserCredentials(Ctx(), start=lambda spec, **kw: Handle(spec, kw), notifier_factory=lambda c: Notes(),
                      hermes_root=lambda: str(hermes_root), interrupted=lambda: False,
                      settings=lambda k, d: {"keychain_lock_after_seconds": setting}.get(k, d),
                      tool_deadline=lambda: None, check_store=lambda home, req: locked_line)
    return json.loads(svc.tool_keychain_unlock({}))


def test_the_link_unlock_note_uses_the_time_the_file_has(hermes_root, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")
    res = _linked(hermes_root, 45, 300)
    assert res["status"] == "unlocked" and res["lock_after_seconds"] == 45 and "45초 동안" in res["note"]
    res = _linked(hermes_root, None, 300)
    assert res["lock_after_seconds"] is None and NO_TIME in res["note"]
