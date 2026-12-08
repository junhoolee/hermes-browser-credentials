"""The per-profile keychain file module (docs/protocol.md 8.4): ``browser_credentials.stores.keychain_file``.

Every test plugs the fake ``security`` (``test_store_keychain.Fake``) in through the ``security_path`` argument, the
keychain folder through ``keychain_dir`` and the lock probe through ``lock_probe``; the real keychain is never
touched here (``tests/test_keychain_file_real.py`` uses real ``security`` on throwaway files in ``tmp_path``).
Passwords are fake.
"""

from __future__ import annotations

import inspect
import json
import os
import stat
import sys

import pytest

from browser_credentials.stores import keychain_file as kf

from test_store_keychain import PROFILE, Fake


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


def kw(fake, **extra):
    return dict(security_path=str(fake.path), keychain_dir=str(fake.kc_dir), lock_probe=fake.lock_probe, **extra)


def state_of(fake):
    p = fake.home / "secure-input" / "keychain-state.json"
    return json.loads(p.read_text()) if p.exists() else None


def write_state(fake, password_state):
    d = fake.home / "secure-input"
    d.mkdir(mode=0o700, exist_ok=True)
    (d / "keychain-state.json").write_text(json.dumps({"keychain_file": f"hermes-{PROFILE}",
                                                       "password_state": password_state,
                                                       "updated_at": "2026-11-28T00:00:00+00:00"}))


def argvs(fake):
    return [c["argv"] for c in fake.calls()]


def stdins(fake):
    return [c["stdin"] for c in fake.calls() if c["argv"] == ["-i"]]


# ---- names ---------------------------------------------------------------------------------------

def test_name_and_path_of_a_profile(fake):
    assert kf.name_for("default") == "hermes-default"
    assert kf.name_for("work-2") == "hermes-work-2"
    assert kf.path_for("default", keychain_dir=str(fake.kc_dir)) == fake.kc_dir / "hermes-default.keychain-db"


def test_default_folder_is_library_keychains_of_the_user_and_not_the_environment(monkeypatch, tmp_path):
    import pwd
    monkeypatch.setenv("HOME", str(tmp_path))
    real = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Library", "Keychains")
    assert str(kf.default_keychain_dir()) == real
    assert str(kf.path_for("default")) == os.path.join(real, "hermes-default.keychain-db")


@pytest.mark.parametrize("bad", ["", "Default", "../x", "a/b", "x" * 65, None, 3, "-x"])
def test_bad_profile_names_are_refused_without_a_call(fake, bad):
    assert kf.valid_profile(bad) is False
    out = kf.ensure(bad, fake.home, 300, **kw(fake))
    assert out["ok"] is False and out["error"] == "keychain_unavailable"
    assert fake.calls() == []


def test_folder_and_executable_are_arguments_only():
    for fn in (kf.status, kf.ensure, kf.unlock, kf.set_password, kf.lock):
        params = inspect.signature(fn).parameters
        assert params["security_path"].default == "/usr/bin/security"
        assert params["security_path"].kind is inspect.Parameter.KEYWORD_ONLY
        assert params["keychain_dir"].default is None
        assert params["keychain_dir"].kind is inspect.Parameter.KEYWORD_ONLY
    src = inspect.getsource(kf)
    assert "os.environ" not in src and "getenv" not in src and "expanduser" not in src and "Path.home" not in src


def test_module_imports_only_the_standard_library():
    import ast
    tree = ast.parse(inspect.getsource(kf))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            names.add((node.module or "").split(".")[0])
    assert names <= set(sys.stdlib_module_names) | {"__future__"}


# ---- lock after: the setting (docs/protocol.md 1.4) -----------------------------------------------

@pytest.mark.parametrize("value,expected", [(300, 300), (0, 0), (30, 30), (86400, 86400), (29, 300), (86401, 300),
                                            (True, 300), (False, 300), ("300", 300), (90.0, 300), (None, 300),
                                            (-5, 300)])
def test_lock_after_value(value, expected):
    assert kf.lock_after(value) == expected


# ---- ensure: a missing file -----------------------------------------------------------------------

def test_ensure_without_create_makes_nothing(fake):
    out = kf.ensure(PROFILE, fake.home, 300, create=False, **kw(fake))
    assert out == {"ok": True, "error": None, "created": False, "opened": False, "exists": False,
                   "password_state": None, "locked": None}
    assert fake.calls() == []
    assert list(fake.kc_dir.iterdir()) == []
    assert state_of(fake) is None


def test_ensure_creates_the_file_with_the_profile_name_and_applies_the_lock_setting(fake):
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out == {"ok": True, "error": None, "created": True, "opened": False, "exists": True,
                   "password_state": "initial", "locked": False}
    p = fake.kc_path()
    assert fake.file(p)["password"] == PROFILE
    assert fake.file(p)["settings"] == "lock-on-sleep timeout=300s"
    assert argvs(fake) == [["-i"], ["set-keychain-settings", "-l", "-u", "-t", "300", p]]
    assert stdins(fake) == [f'create-keychain -p "{PROFILE}" "{p}"\n']
    st = state_of(fake)
    assert st["keychain_file"] == f"hermes-{PROFILE}" and st["password_state"] == "initial"
    assert set(st) == {"keychain_file", "password_state", "updated_at"}


def test_state_file_and_folder_modes(fake):
    kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    folder = fake.home / "secure-input"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "keychain-state.json").stat().st_mode) == 0o600
    assert [p.name for p in folder.iterdir()] == ["keychain-state.json"]  # the temp file was renamed


def test_ensure_with_zero_lock_after_never_locks_by_time(fake):
    kf.ensure(PROFILE, fake.home, 0, **kw(fake))
    p = fake.kc_path()
    assert argvs(fake)[1] == ["set-keychain-settings", "-l", p]
    assert fake.file(p)["settings"] == "lock-on-sleep no-timeout"


def test_create_failure_is_keychain_create_failed(fake):
    fake.set(create_rc=1)
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out["ok"] is False and out["error"] == "keychain_create_failed" and out["created"] is False
    assert state_of(fake) is None


def test_create_timeout_is_keychain_timeout(fake, monkeypatch):
    monkeypatch.setattr(kf, "CALL_TIMEOUT_S", 0.5)
    fake.set(sleep={"create-keychain": 30})
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out["ok"] is False and out["error"] == "keychain_timeout"


def test_a_file_made_in_between_is_used_not_remade(fake):
    """``create-keychain`` on a path that is there answers 48 (measured); the file is then an existing one."""
    fake.make_keychain()
    os.unlink(fake.kc_path())       # is_file() says missing, the fake still has it: create answers 48
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out["error"] in (None, "keychain_unavailable")
    assert out["created"] is False


# ---- ensure: an existing file ---------------------------------------------------------------------

def test_existing_unlocked_file_with_known_state_makes_no_call(fake):
    fake.make_keychain()
    write_state(fake, "initial")
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out == {"ok": True, "error": None, "created": False, "opened": False, "exists": True,
                   "password_state": "initial", "locked": False}
    assert fake.calls() == []


def test_locked_initial_file_is_opened_with_the_profile_name_then_the_setting_is_applied(fake):
    p = fake.make_keychain(locked=True)
    write_state(fake, "initial")
    out = kf.ensure(PROFILE, fake.home, 120, **kw(fake))
    assert out["ok"] is True and out["opened"] is True and out["locked"] is False
    assert stdins(fake) == [f'unlock-keychain -p "{PROFILE}" "{p}"\n']
    assert argvs(fake)[1] == ["set-keychain-settings", "-l", "-u", "-t", "120", p]
    assert fake.file(p)["locked"] is False


def test_locked_changed_file_is_keychain_locked_and_nothing_is_tried(fake):
    fake.make_keychain(password="other-fake-pw", locked=True)
    write_state(fake, "changed")
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out["ok"] is False and out["error"] == "keychain_locked"
    assert out["password_state"] == "changed" and out["locked"] is True and out["exists"] is True
    assert fake.calls() == []


def test_initial_state_that_no_longer_opens_is_corrected_to_changed(fake):
    fake.make_keychain(password="changed-outside", locked=True)
    write_state(fake, "initial")
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert out["error"] == "keychain_locked"
    assert state_of(fake)["password_state"] == "changed"


@pytest.mark.parametrize("password,locked,expected", [
    (PROFILE, True, "initial"), (PROFILE, False, "initial"),
    ("other-fake-pw", True, "changed"), ("other-fake-pw", False, "changed")])
def test_unknown_state_is_found_by_one_unlock_with_the_profile_name(fake, password, locked, expected):
    p = fake.make_keychain(password=password, locked=locked)
    out = kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert state_of(fake)["password_state"] == expected
    assert stdins(fake)[0] == f'unlock-keychain -p "{PROFILE}" "{p}"\n'
    if expected == "changed" and locked:
        assert out["error"] == "keychain_locked"
    else:
        assert out["ok"] is True


@pytest.mark.parametrize("after", ["unlocked", "locked", None])
def test_an_open_file_refusing_the_first_password_is_probed_again(fake, after):
    """Review 1 fix 3: after rc 51 on an open file the lock state is asked again (the probe, no security call):
    if the wrong try locked it, the file is ``keychain_locked`` and nothing that would show a dialog follows."""
    fake.make_keychain(password="other-fake-pw", locked=False)
    answers = iter(["unlocked", after])
    seen = []

    def probe(path):
        seen.append(path)
        return next(answers)
    out = kf.ensure(PROFILE, fake.home, 300, **dict(kw(fake), lock_probe=probe))
    assert len(seen) == 2
    assert state_of(fake)["password_state"] == "changed" and out["password_state"] == "changed"
    assert len(fake.calls()) == 1                                # the one unlock try
    if after == "unlocked":
        assert out["ok"] is True and out["locked"] is False and out["error"] is None
    elif after == "locked":
        assert out["ok"] is False and out["locked"] is True and out["error"] == "keychain_locked"
    else:
        assert out["ok"] is False and out["locked"] is None and out["error"] == "keychain_unavailable"


def test_broken_state_file_counts_as_unknown(fake):
    fake.make_keychain()
    d = fake.home / "secure-input"
    d.mkdir()
    (d / "keychain-state.json").write_text("{not json")
    kf.ensure(PROFILE, fake.home, 300, **kw(fake))
    assert state_of(fake)["password_state"] == "initial"


def test_state_file_of_another_keychain_name_counts_as_unknown(fake):
    fake.make_keychain()
    d = fake.home / "secure-input"
    d.mkdir()
    (d / "keychain-state.json").write_text(json.dumps({"keychain_file": "hermes-other", "password_state": "changed"}))
    assert kf.read_state(fake.home, PROFILE) is None


def test_unknown_lock_state_is_unavailable(fake):
    fake.make_keychain()
    write_state(fake, "initial")
    out = kf.ensure(PROFILE, fake.home, 300, **dict(kw(fake), lock_probe=lambda p: None))
    assert out["ok"] is False and out["error"] == "keychain_unavailable"
    assert fake.calls() == []


def test_no_profile_home_is_bad_home(fake):
    out = kf.ensure(PROFILE, None, 300, **kw(fake))
    assert out["ok"] is False and out["error"] == "bad_home"
    assert fake.calls() == []


# ---- passwords only on standard input ----------------------------------------------------------------

def test_password_never_in_arguments_or_environment(fake):
    pw = "Fake-Pw-" + "Q7x" * 3
    p = fake.make_keychain(password=pw, locked=True)
    write_state(fake, "changed")
    assert kf.unlock(PROFILE, fake.home, pw, **kw(fake))["ok"] is True
    assert kf.set_password(PROFILE, fake.home, pw, pw + "-new", **kw(fake))["ok"] is True
    os.unlink(p)
    fake.load()
    fake.state["files"].pop(p)
    fake.write_state()
    assert kf.ensure("prof2", fake.home, 300, **kw(fake))["created"] is True
    for c in fake.calls():
        for secret in (pw, pw + "-new", "prof2"):
            assert not any(secret in a for a in c["argv"] if not a.endswith(".keychain-db"))
            assert secret not in "\n".join(f"{k}={v}" for k, v in c["env"].items())
    joined = "".join(stdins(fake))
    assert f'-p "{pw}"' in joined and f'-o "{pw}" -p "{pw}-new"' in joined and '-p "prof2"' in joined


@pytest.mark.parametrize("pw,line", [('a"b', 'a\\"b'), ("a\\b", "a\\\\b"), ("a b", "a b"), ("a'b#$c", "a'b#$c")])
def test_password_quoting_on_the_line(fake, pw, line):
    p = fake.make_keychain(password=pw, locked=True)
    assert kf.unlock(PROFILE, fake.home, pw, **kw(fake))["ok"] is True
    assert stdins(fake)[0] == f'unlock-keychain -p "{line}" "{p}"\n'


@pytest.mark.parametrize("pw", ["", " lead", "trail ", "한글", "tab\tx", "new\nline", "x" * 1025, None, 5])
def test_unsupported_passwords_are_refused_without_a_call(fake, pw):
    fake.make_keychain(locked=True)
    assert kf.unlock(PROFILE, fake.home, pw, **kw(fake)) == {"ok": False, "error": "keychain_password_unsupported"}
    assert kf.set_password(PROFILE, fake.home, PROFILE, pw, **kw(fake)) == {
        "ok": False, "error": "keychain_password_unsupported"}
    assert fake.calls() == []


def test_a_line_over_the_limit_is_refused(fake, monkeypatch):
    """1,024 quotes make a 2,048-byte password on the line; with this test's long folder that is still under 2,400,
    so the limit is lowered to the line of a 60-character password."""
    fake.make_keychain(locked=True)
    pw = '"' * 60
    line = f'unlock-keychain -p "{chr(92) + chr(34)}" "{fake.kc_path()}"\n'
    monkeypatch.setattr(kf, "MAX_LINE_BYTES", len(line.encode()) + 100)
    assert kf.unlock(PROFILE, fake.home, pw, **kw(fake))["error"] == "keychain_password_unsupported"
    assert kf.set_password(PROFILE, fake.home, "ok-old", pw, **kw(fake))["error"] == "keychain_password_unsupported"
    assert fake.calls() == []


# ---- unlock, set_password, lock -------------------------------------------------------------------

def test_unlock_wrong_password(fake):
    p = fake.make_keychain(password="right-fake", locked=True)
    assert kf.unlock(PROFILE, fake.home, "wrong-fake", **kw(fake)) == {"ok": False, "error": "wrong_password"}
    assert fake.file(p)["locked"] is True


def test_unlock_missing_file(fake):
    assert kf.unlock(PROFILE, fake.home, "x", **kw(fake)) == {"ok": False, "error": "keychain_missing"}
    assert fake.calls() == []


def test_unlock_writes_the_state_of_the_password_that_opened_it(fake):
    fake.make_keychain(password="right-fake", locked=True)
    assert kf.unlock(PROFILE, fake.home, "right-fake", lock_after_seconds=60, **kw(fake))["ok"] is True
    assert state_of(fake)["password_state"] == "changed"
    assert argvs(fake)[-1][:5] == ["set-keychain-settings", "-l", "-u", "-t", "60"]


def test_set_password_then_only_the_new_one_opens(fake):
    p = fake.make_keychain()
    write_state(fake, "initial")
    assert kf.set_password(PROFILE, fake.home, PROFILE, "new-fake-pw", **kw(fake)) == {"ok": True, "error": None}
    assert state_of(fake)["password_state"] == "changed"
    assert fake.file(p)["password"] == "new-fake-pw" and fake.file(p)["locked"] is False
    assert kf.lock(PROFILE, **{k: v for k, v in kw(fake).items() if k != "lock_probe"}) == {"ok": True, "error": None}
    assert kf.unlock(PROFILE, fake.home, PROFILE, **kw(fake))["error"] == "wrong_password"
    assert kf.unlock(PROFILE, fake.home, "new-fake-pw", **kw(fake))["ok"] is True


def test_set_password_back_to_the_profile_name_is_initial(fake):
    fake.make_keychain(password="was-changed")
    write_state(fake, "changed")
    assert kf.set_password(PROFILE, fake.home, "was-changed", PROFILE, **kw(fake))["ok"] is True
    assert state_of(fake)["password_state"] == "initial"


def test_set_password_wrong_old_changes_nothing(fake):
    p = fake.make_keychain()
    write_state(fake, "initial")
    assert kf.set_password(PROFILE, fake.home, "wrong-old", "new-fake", **kw(fake)) == {
        "ok": False, "error": "wrong_password"}
    assert fake.file(p)["password"] == PROFILE
    assert state_of(fake)["password_state"] == "initial"


def test_lock_missing_file(fake):
    assert kf.lock(PROFILE, security_path=str(fake.path), keychain_dir=str(fake.kc_dir)) == {
        "ok": False, "error": "keychain_missing"}


# ---- status --------------------------------------------------------------------------------------------

def test_status_of_a_missing_file(fake):
    assert kf.status(PROFILE, fake.home, **kw(fake)) == {"exists": False, "password_state": None, "locked": None,
                                                         "lock_after_seconds": None}
    assert fake.calls() == []


def test_status_of_an_unlocked_file_reads_its_setting(fake):
    fake.make_keychain(settings="lock-on-sleep timeout=120s")
    write_state(fake, "initial")
    assert kf.status(PROFILE, fake.home, **kw(fake)) == {"exists": True, "password_state": "initial",
                                                         "locked": False, "lock_after_seconds": 120}


def test_status_reads_no_timeout_as_zero(fake):
    fake.make_keychain(settings="lock-on-sleep no-timeout")
    write_state(fake, "initial")
    assert kf.status(PROFILE, fake.home, **kw(fake))["lock_after_seconds"] == 0


def test_status_of_a_locked_changed_file_never_reads_settings(fake):
    """``show-keychain-info`` on a locked file starts SecurityAgent (measured): it is not run."""
    fake.make_keychain(password="x-fake", locked=True)
    write_state(fake, "changed")
    assert kf.status(PROFILE, fake.home, **kw(fake)) == {"exists": True, "password_state": "changed", "locked": True,
                                                         "lock_after_seconds": None}
    assert fake.calls() == []


def test_results_never_hold_a_password(fake):
    pw = "Canary-Fake-Pw-91"
    fake.make_keychain(password=pw, locked=True)
    outs = [kf.unlock(PROFILE, fake.home, pw, **kw(fake)), kf.unlock(PROFILE, fake.home, pw + "x", **kw(fake)),
            kf.set_password(PROFILE, fake.home, pw, pw + "2", **kw(fake)), kf.status(PROFILE, fake.home, **kw(fake))]
    assert pw not in json.dumps(outs)
    assert pw not in (fake.home / "secure-input" / "keychain-state.json").read_text()


def test_functions_never_raise(fake, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")

    fake.make_keychain(locked=True)
    monkeypatch.setattr(kf, "_run", boom)
    assert kf.unlock(PROFILE, fake.home, "x", **kw(fake)) == {"ok": False, "error": "internal_error"}
    assert kf.ensure(PROFILE, fake.home, 300, **kw(fake))["error"] == "internal_error"
    assert kf.set_password(PROFILE, fake.home, "a", "b", **kw(fake))["error"] == "internal_error"
    assert kf.lock(PROFILE, security_path=str(fake.path), keychain_dir=str(fake.kc_dir))["error"] == "internal_error"
    assert kf.status(PROFILE, fake.home, **kw(fake))["exists"] is True
