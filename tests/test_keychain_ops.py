"""The storage-process side of keychain_password and keychain_unlock (card t_b2b7eeb8 6.2, 6.3; section 9 tests 1-4,
7, 8): ``browser_credentials.stores.keychain_ops`` on the fake ``security`` (tests/test_store_keychain.Fake).

The module calls the profile keychain file functions of card 2 (``keychain_file.ensure``, ``unlock``,
``set_password``); passwords reach ``security`` on the standard input of ``security -i`` only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_credentials.stores import keychain_file as kf
from browser_credentials.stores import keychain_ops as ops
from test_store_keychain import PROFILE, Fake, kc_kw

NEW = "new-Pass word!1"  # fake passwords only
CURRENT = "current-Pass#2"


@pytest.fixture
def fake(tmp_path):
    (tmp_path / "sec").mkdir()
    return Fake(tmp_path / "sec")


def base(fake, **extra) -> dict:
    return {"profile": PROFILE, "home": str(fake.home), "lock_after_seconds": 120, **extra}


def change(fake, new=NEW, current=None, exists=True, needs_current=False, **kw):
    req = base(fake, new_password=new, expected={"exists": exists, "needs_current": needs_current})
    if current is not None:
        req["current_password"] = current
    return ops.change_password(req, **kc_kw(fake), **kw)


def state_bytes(fake):
    p = Path(fake.home) / "secure-input" / "keychain-state.json"
    return p.read_bytes() if p.exists() else None


def state_of(fake):
    """The state file without its ``updated_at``: a successful ``keychain_file.unlock`` rewrites the same state with
    a new time, which is not a change of the state (a byte comparison fails when the run crosses a second)."""
    raw = state_bytes(fake)
    if raw is None:
        return None
    return {k: v for k, v in json.loads(raw).items() if k != "updated_at"}


def file_of(fake):
    return fake.file(fake.kc_path())


def no_password_outside_stdin(fake, *passwords):
    calls = fake.calls()
    for c in calls:
        blob = json.dumps({"argv": c["argv"], "env": c["env"]})
        for p in passwords:
            assert p not in blob
    return calls


# ---- inspect (the create-time read, and the unlock tool's steps 1-3) -----------------------------------------

def test_inspect_a_missing_file_makes_nothing(fake):
    got = ops.inspect(base(fake), **kc_kw(fake))
    assert got == {"exists": False, "password_state": None, "locked": None, "opened": False, "error": None,
                   "lock_after_seconds": None}
    assert fake.calls() == [] and not Path(fake.kc_path()).exists()


def test_inspect_opens_a_locked_file_with_the_first_password(fake):
    fake.make_keychain(locked=True)
    kf.write_state(fake.home, PROFILE, kf.INITIAL)
    got = ops.inspect(base(fake), **kc_kw(fake))
    assert got == {"exists": True, "password_state": "initial", "locked": False, "opened": True, "error": None,
                   "lock_after_seconds": None}
    assert file_of(fake)["locked"] is False and file_of(fake)["settings"] == "lock-on-sleep timeout=120s"


def test_inspect_a_changed_locked_file_makes_no_security_call(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    got = ops.inspect(base(fake), **kc_kw(fake))
    assert got == {"exists": True, "password_state": "changed", "locked": True, "opened": False,
                   "error": "keychain_locked", "lock_after_seconds": None}
    assert fake.calls() == []


def test_inspect_an_open_changed_file(fake):
    fake.make_keychain(password=CURRENT)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    got = ops.inspect(base(fake), **kc_kw(fake))
    assert got == {"exists": True, "password_state": "changed", "locked": False, "opened": False, "error": None,
                   "lock_after_seconds": None}


# ---- keychain_password ------------------------------------------------------------------------------------------

def test_initial_state_changes_without_the_current_password(fake):
    fake.make_keychain()
    kf.write_state(fake.home, PROFILE, kf.INITIAL)
    got = change(fake)
    assert got == {"ok": True, "error": None, "action": "password_changed", "password_state": "changed"}
    f = file_of(fake)
    assert f["password"] == NEW and f["locked"] is False and f["settings"] == "lock-on-sleep timeout=120s"
    assert kf.read_state(fake.home, PROFILE) == "changed"
    no_password_outside_stdin(fake, NEW, PROFILE + "x")


def test_a_locked_initial_file_is_opened_then_changed(fake):
    fake.make_keychain(locked=True)
    kf.write_state(fake.home, PROFILE, kf.INITIAL)
    assert change(fake)["ok"] is True
    assert file_of(fake)["password"] == NEW and file_of(fake)["locked"] is False


def test_changed_state_needs_the_current_password(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    got = change(fake, current=CURRENT, needs_current=True)
    assert got == {"ok": True, "error": None, "action": "password_changed", "password_state": "changed"}
    assert file_of(fake)["password"] == NEW and file_of(fake)["locked"] is False
    no_password_outside_stdin(fake, NEW, CURRENT)


def test_a_wrong_current_password_changes_nothing(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    before_file, before_state = file_of(fake), state_bytes(fake)
    got = change(fake, current="not-it", needs_current=True)
    assert got == {"ok": False, "error": "wrong_password", "action": None, "password_state": None}
    assert file_of(fake) == before_file and state_bytes(fake) == before_state


@pytest.mark.parametrize("new,state", [(PROFILE, "initial"), ("something-else", "changed")])
def test_the_new_password_decides_the_state(fake, new, state):
    fake.make_keychain(password=CURRENT)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    got = change(fake, new=new, current=CURRENT, needs_current=True)
    assert got["ok"] is True and got["password_state"] == state
    assert kf.read_state(fake.home, PROFILE) == state and file_of(fake)["password"] == new


def test_a_missing_file_is_made_with_the_new_password(fake):
    got = change(fake, exists=False)
    assert got == {"ok": True, "error": None, "action": "password_changed", "password_state": "changed"}
    f = file_of(fake)
    assert f["password"] == NEW and f["locked"] is False and Path(fake.kc_path()).is_file()
    assert kf.read_state(fake.home, PROFILE) == "changed"


@pytest.mark.parametrize("setup,expected", [
    ("changed", {"exists": True, "needs_current": False}),     # open answer said initial, now changed
    ("initial", {"exists": True, "needs_current": True}),      # open answer said changed, now initial
    ("missing", {"exists": True, "needs_current": False}),     # the file went away
    ("initial", {"exists": False, "needs_current": False}),    # a file was made after the open answer
])
def test_a_state_that_changed_after_the_open_answer_changes_nothing(fake, setup, expected):
    if setup != "missing":
        fake.make_keychain(password=PROFILE if setup == "initial" else CURRENT)
        kf.write_state(fake.home, PROFILE, setup)
    before_file, before_state = file_of(fake), state_bytes(fake)
    fake.reset_log()
    got = change(fake, current=CURRENT if expected["needs_current"] else None, **expected)
    assert got == {"ok": False, "error": "keychain_state_changed", "action": None, "password_state": None}
    assert file_of(fake) == before_file and state_bytes(fake) == before_state
    assert fake.calls() == []


def test_an_initial_file_whose_first_password_is_refused_is_a_changed_state(fake):
    fake.make_keychain(password=CURRENT)  # changed outside the plugin
    kf.write_state(fake.home, PROFILE, kf.INITIAL)
    got = change(fake)
    assert got["error"] == "keychain_state_changed" and file_of(fake)["password"] == CURRENT
    assert kf.read_state(fake.home, PROFILE) == "changed"  # card 2's rule corrects the state file


def test_an_unknown_state_is_read_before_comparing(fake):
    fake.make_keychain(password=CURRENT)  # no state file
    got = change(fake, needs_current=False)
    assert got["error"] == "keychain_state_changed" and file_of(fake)["password"] == CURRENT
    got = change(fake, current=CURRENT, needs_current=True)
    assert got["ok"] is True and file_of(fake)["password"] == NEW


@pytest.mark.parametrize("field,value", [("new_password", " lead"), ("new_password", "한글"), ("new_password", ""),
                                         ("current_password", "x" * 1025)],
                         ids=["leading-space", "korean", "empty", "current-1025"])
def test_passwords_outside_the_rule_are_refused_before_any_call(fake, field, value):
    fake.make_keychain(password=CURRENT)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    req = base(fake, new_password=NEW, current_password=CURRENT, expected={"exists": True, "needs_current": True})
    req[field] = value
    got = ops.change_password(req, **kc_kw(fake))
    assert got["error"] == "keychain_password_unsupported" and fake.calls() == []


def test_a_change_that_cannot_be_confirmed_is_unknown(fake, monkeypatch):
    """``set-keychain-password`` runs past its limit and neither password answers: nobody knows (card 6.2)."""
    fake.make_keychain(password=CURRENT)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    monkeypatch.setattr(kf, "CALL_TIMEOUT_S", 0.5)
    fake.set(sleep={"set-keychain-password": 1.0, "unlock-keychain": 0.0})
    real_unlock = kf.unlock
    calls = {"n": 0}

    def unlock(*a, **k):  # the check of the current password answers; the confirmation after the change times out
        calls["n"] += 1
        if calls["n"] > 1:
            return {"ok": False, "error": "keychain_timeout"}
        return real_unlock(*a, **k)

    monkeypatch.setattr(kf, "unlock", unlock)
    before_state = state_of(fake)
    assert before_state == {"keychain_file": "hermes-" + PROFILE, "password_state": "changed"}
    got = change(fake, current=CURRENT, needs_current=True)
    assert got == {"ok": False, "error": "keychain_timeout", "action": None, "password_state": None}
    assert state_of(fake) == before_state


def test_a_failed_change_is_checked_with_the_new_password(fake, monkeypatch):
    """set_password said no, but the new password opens the file: the change happened."""
    fake.make_keychain(password=CURRENT)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    real = kf.set_password

    def set_password(profile, home, old, new, **k):
        real(profile, home, old, new, **k)
        return {"ok": False, "error": "keychain_unavailable"}

    monkeypatch.setattr(kf, "set_password", set_password)
    got = change(fake, current=CURRENT, needs_current=True)
    assert got["ok"] is True and file_of(fake)["password"] == NEW


# ---- keychain_unlock --------------------------------------------------------------------------------------------

def unlock(fake, password=CURRENT):
    return ops.unlock(base(fake, password=password), **kc_kw(fake))


def test_unlock_with_the_right_password(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    assert unlock(fake) == {"ok": True, "error": None, "action": "unlocked", "password_state": "changed",
                            "lock_after_seconds": 120}
    assert file_of(fake)["locked"] is False and file_of(fake)["settings"] == "lock-on-sleep timeout=120s"
    no_password_outside_stdin(fake, CURRENT)


def test_unlock_with_a_wrong_password(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    before = state_bytes(fake)
    assert unlock(fake, "nope") == {"ok": False, "error": "wrong_password", "action": None, "password_state": None}
    assert file_of(fake)["locked"] is True and state_bytes(fake) == before


def test_unlock_an_open_file_still_checks_the_password(fake):
    fake.make_keychain(password=CURRENT)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    assert unlock(fake, "nope")["error"] == "wrong_password"
    assert unlock(fake)["ok"] is True


def test_unlock_a_missing_file(fake):
    assert unlock(fake)["error"] == "keychain_missing" and fake.calls() == []


def test_unlock_refuses_a_password_outside_the_rule(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    assert unlock(fake, "한글")["error"] == "keychain_password_unsupported" and fake.calls() == []


def test_results_never_carry_a_password(fake):
    fake.make_keychain(password=CURRENT, locked=True)
    kf.write_state(fake.home, PROFILE, kf.CHANGED)
    outs = [unlock(fake), change(fake, current=CURRENT, needs_current=True), unlock(fake, NEW), unlock(fake, "nope")]
    text = json.dumps(outs) + (state_bytes(fake) or b"").decode()
    for p in (CURRENT, NEW, "nope"):
        assert p not in text
