"""``browser_credentials.aside``: the shared Aside part (docs/protocol.md 11.9).

Everything runs against the fake ``aside`` of ``helpers.fake_aside`` and fake Aside folders under the test's
temporary folder (``BROWSER_CREDENTIALS_ASIDE_*``). No test starts the real Aside.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time

import pytest

from helpers.fake_aside import make_fake_aside
from browser_credentials import aside

PWM_A = "example-pwm-account-a-0001"
PWM_B = "example-pwm-account-b-0002"
UUID_A = "00000000-0000-4000-8000-00000000000a"
UUID_B = "00000000-0000-4000-8000-00000000000b"
UUID_C = "00000000-0000-4000-8000-00000000000c"


def vid(pwm: str) -> str:
    return hashlib.sha256(pwm.encode()).hexdigest()[:8]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    f = make_fake_aside(tmp_path / "aside")
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(aside, "CACHE_SETTLE_S", 0.0)
    return f


def two_vaults(fake, *, locked=(False, False), passwords=("", "")):
    fake.add_profile(0, profile_id=UUID_A, profile_path="Default", label="example-profile-a", vault=PWM_A,
                     email="a@example.invalid", sync=True, locked=locked[0], password=passwords[0])
    fake.add_profile(1, profile_id=UUID_B, profile_path="Profile 1", label="example-profile-b", vault=PWM_B,
                     name="example-vault-b", sync=False, locked=locked[1], password=passwords[1])


# --- test 1: the vault account list ------------------------------------------------------------------

def test_two_profiles_on_two_vault_accounts(fake):
    two_vaults(fake)
    vaults = aside.list_vaults()
    assert [v.id for v in vaults] == [vid(PWM_A), vid(PWM_B)]
    a, b = vaults
    assert a.profiles == ("example-profile-a",) and a.account == "a@example.invalid" and a.sync is True
    assert a.cli_account == "u0" and a.profile_paths == ("Default",)
    assert b.profiles == ("example-profile-b",) and b.account == "example-vault-b" and b.sync is False
    assert b.cli_account == "u1" and b.profile_paths == ("Profile 1",)


def test_two_profiles_on_one_vault_account_are_one_entry(fake):
    fake.add_profile(0, profile_id=UUID_A, profile_path="Default", label="example-profile-a", vault=PWM_A,
                     email="a@example.invalid")
    fake.add_profile(1, profile_id=UUID_B, profile_path="Profile 1", label="example-profile-b", vault=PWM_A)
    vaults = aside.list_vaults()
    assert len(vaults) == 1
    v = vaults[0]
    assert v.id == vid(PWM_A) and v.profiles == ("example-profile-a", "example-profile-b")
    assert v.profile_paths == ("Default", "Profile 1") and v.cli_account == "u0"


def test_profile_without_a_vault_is_left_out(fake):
    fake.add_profile(0, profile_id=UUID_A, profile_path="Default", label="example-profile-a", vault=PWM_A)
    fake.add_profile(2, profile_id=UUID_C, profile_path="Profile 2", label="example-profile-c", vault=None)
    vaults = aside.list_vaults()
    assert [v.profiles for v in vaults] == [("example-profile-a",)]


def test_no_files_is_an_empty_list(fake):
    fake.remove_files()
    assert aside.list_vaults() == []


def test_vault_id_is_the_first_8_hex_of_sha256(fake):
    two_vaults(fake)
    for v, pwm in zip(aside.list_vaults(), (PWM_A, PWM_B)):
        assert v.id == hashlib.sha256(pwm.encode("utf-8")).hexdigest()[:8]
        assert len(v.id) == 8 and int(v.id, 16) >= 0


def test_outward_shapes_carry_no_real_id(fake):
    two_vaults(fake)
    a = aside.list_vaults()[0]
    assert a.public() == {"id": vid(PWM_A), "profiles": ["example-profile-a"]}
    assert a.choice() == {"id": vid(PWM_A), "profiles": ["example-profile-a"], "account": "a@example.invalid",
                          "sync": True}
    text = repr(a) + str(a) + json.dumps(a.public()) + json.dumps(a.choice())
    for real in (PWM_A, UUID_A, "app-account:0"):
        assert real not in text
    assert "a@example.invalid" not in repr(a) + str(a)


# --- finding the executable and the app --------------------------------------------------------------

def test_binary_comes_from_the_setting_variable_then_path(fake, monkeypatch, tmp_path):
    assert aside.aside_bin() == str(fake.bin)
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_BIN", str(tmp_path / "nothing-here"))
    assert aside.aside_bin() is None
    monkeypatch.delenv("BROWSER_CREDENTIALS_ASIDE_BIN")
    monkeypatch.setenv("PATH", f"{fake.folder}:/usr/bin:/bin")
    assert aside.aside_bin() == str(fake.bin)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert aside.aside_bin() is None


def test_app_running_reads_host_profiles_without_the_vault_screen(fake):
    two_vaults(fake)
    assert aside.app_running() is True
    fake.set_running(False)
    assert aside.app_running() is False
    assert fake.repl_calls() == []


# --- statements --------------------------------------------------------------------------------------

def test_statement_is_one_line_with_a_readable_head_and_no_value_in_the_head():
    value = "pw-" + os.urandom(16).hex() + '"\n\\'
    line = aside.build_statement("unlock", value=value)
    assert "\n" not in line and line.startswith('/*hsi:{"op": "unlock"}*/')
    head = line.split("*/", 1)[0]
    assert value not in head and os.urandom(0) == b""
    assert aside.POPUP_URL in line
    assert "finally" in line and "Target.closeTarget" in line
    assert "autocomplete" in line  # every field is marked before the value is typed
    # the value is scrubbed from error text before it is printed
    assert ".split(__v).join('<v>')" in line
    assert "M_STATE:" in line


def test_state_statement_has_no_value():
    line = aside.build_statement("state")
    assert line.startswith('/*hsi:{"op": "state"}*/') and "__v" not in line


def test_value_goes_only_on_stdin(fake):
    two_vaults(fake, locked=(True, False), passwords=("example-right-" + os.urandom(8).hex(), ""))
    value = "example-wrong-" + os.urandom(16).hex()
    v = aside.list_vaults()[0]
    got = aside.run_statement(v.cli_account, aside.build_statement("unlock", value=value))
    assert got["marks"]["STATE"] == ["locked"] and got["timed_out"] is False
    call = fake.repl_calls()[-1]
    assert call["argv"] == ["--account", "u0", "repl"]
    # EOF ends piped REPL input; `exit` would itself be evaluated as invalid JavaScript.
    assert call["exit_line"] is False and call["stdin_lines"] == 1
    assert value not in json.dumps(call) and value not in fake.log_text()
    assert all(value not in k for k in call["env"])
    assert "some aside chatter" not in json.dumps(got)


def test_marks_are_the_only_output_read(fake):
    two_vaults(fake)
    got = aside.run_statement("u0", aside.build_statement("state"))
    assert set(got) == {"marks", "timed_out", "rc"}
    assert got["marks"]["STATE"] == ["unlocked"] and got["marks"]["DONE"] == ["ok"]


def test_statement_timeout_is_45_seconds_and_kills(fake, monkeypatch):
    assert aside.STATEMENT_TIMEOUT_S == 45.0
    two_vaults(fake)
    fake.set_mode(0, "hang", hang_s=30)
    monkeypatch.setattr(aside, "STATEMENT_TIMEOUT_S", 1.0)
    t0 = time.monotonic()
    got = aside.run_statement("u0", aside.build_statement("state"))
    assert got["timed_out"] is True and time.monotonic() - t0 < 10


# --- test 7: the cache clean-up ----------------------------------------------------------------------

def _old_pm_file(fake, profile_path="Default", url="http://127.0.0.1:21420/trpc/passwordManager.vault.getItem"):
    d = fake.caches / profile_path / "Cache" / "Cache_Data"
    p = d / ("old%013d_0" % len(list(d.iterdir())))
    p.write_bytes(b"\x30\x5c" + b"1/0/_dk_x x " + url.encode() + b"\x00old")
    past = time.time() - 3600
    os.utime(p, (past, past))
    return p


def test_state_check_cleans_new_vault_cache_files_only(fake, tmp_path):
    two_vaults(fake)
    v = aside.list_vaults()[0]
    old = _old_pm_file(fake)
    lock = tmp_path / "lock" / "aside.lock"
    got = aside.check_state(v, lock_path=lock)
    assert got["state"] == "unlocked" and got["cache_cleaned"] is True and got["removed"] == 1
    assert fake.cache_files("Default") == [old]


def test_new_file_with_another_address_is_left(fake, tmp_path):
    two_vaults(fake)
    v = aside.list_vaults()[0]
    d = fake.caches / "Default" / "Cache" / "Cache_Data"

    def other_writer():  # a page in the same profile caches something while the statement runs
        time.sleep(0.2)
        (d / "otherpage_0").write_bytes(b"1/0/_dk_x x https://www.example.invalid/app.js\x00body")

    th = threading.Thread(target=other_writer)
    th.start()
    got = aside.check_state(v, lock_path=tmp_path / "aside.lock")
    th.join()
    assert got["cache_cleaned"] is True
    assert [p.name for p in fake.cache_files("Default")] == ["otherpage_0"]


def test_new_file_holding_the_value_is_removed_in_every_form(fake, tmp_path):
    value = "example-pw-" + os.urandom(12).hex() + " &/"
    two_vaults(fake, locked=(True, False), passwords=(value, ""))
    v = aside.list_vaults()[0]
    d = fake.caches / "Default" / "Cache" / "Cache_Data"
    start = time.time()
    (d / "plain_0").write_bytes(b"no key " + value.encode())
    (d / "utf16_0").write_bytes(b"no key " + value.encode("utf-16-le"))
    from urllib.parse import quote
    (d / "pct_0").write_bytes(b"no key " + quote(value, safe="").encode())
    (d / "unrelated_0").write_bytes(b"no key nothing")
    got = aside.clean_cache(v.profile_paths, since=start - 0.001, values=(value,))
    assert got["cache_cleaned"] is True and got["removed"] == 3
    assert [p.name for p in fake.cache_files("Default")] == ["unrelated_0"]


def test_unlock_cleans_the_value_files(fake, tmp_path):
    value = "example-pw-" + os.urandom(12).hex()
    two_vaults(fake, locked=(True, False), passwords=(value, ""))
    v = aside.list_vaults()[0]
    got = aside.try_unlock(v, value, lock_path=tmp_path / "aside.lock")
    assert got["state"] == "unlocked" and got["cache_cleaned"] is True and got["removed"] == 2
    assert fake.cache_files("Default") == []
    assert fake.locked(PWM_A) is False


@pytest.mark.parametrize("mode", ["error", "hang", "unknown"])
def test_clean_up_runs_when_the_statement_fails_or_times_out(fake, tmp_path, monkeypatch, mode):
    two_vaults(fake)
    fake.set_mode(0, mode, hang_s=3)
    monkeypatch.setattr(aside, "STATEMENT_TIMEOUT_S", 1.0)
    v = aside.list_vaults()[0]
    d = fake.caches / "Default" / "Cache" / "Cache_Data"
    def late_writer():  # the statement keeps running inside Aside: its cache file appears while we wait
        time.sleep(0.3)
        (d / "late_0").write_bytes(b"1/0/_dk_x x http://127.0.0.1:21420/trpc/passwordManager.vault.getItem\x00")

    th = threading.Thread(target=late_writer)
    if mode == "hang":
        th.start()
    got = aside.check_state(v, lock_path=tmp_path / "aside.lock")
    if mode == "hang":
        th.join()
    assert got["state"] == "unknown"
    assert got["cache_cleaned"] is True
    assert fake.cache_files("Default") == []


def test_other_profile_cache_is_not_touched(fake, tmp_path):
    two_vaults(fake)
    a = aside.list_vaults()[0]
    d = fake.caches / "Profile 1" / "Cache" / "Cache_Data"
    (d / "b_0").write_bytes(b"1/0/_dk_x x http://127.0.0.1:21420/trpc/passwordManager.vault.getItem\x00")
    aside.check_state(a, lock_path=tmp_path / "aside.lock")
    assert [p.name for p in fake.cache_files("Profile 1")] == ["b_0"]


def test_clean_up_result_has_no_file_names(fake, tmp_path, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    two_vaults(fake)
    got = aside.check_state(aside.list_vaults()[0], lock_path=tmp_path / "aside.lock")
    assert set(got) == {"state", "cache_cleaned", "removed", "closed_tabs"}
    assert "Cache_Data" not in caplog.text and "_0" not in caplog.text


# --- one at a time, left-over tabs -------------------------------------------------------------------

def test_second_operation_is_busy_while_the_lock_is_held(fake, tmp_path, monkeypatch):
    two_vaults(fake)
    monkeypatch.setattr(aside, "LOCK_WAIT_S", 0.3)
    assert aside.LOCK_WAIT_S == 0.3
    lock = tmp_path / "aside.lock"
    v = aside.list_vaults()[0]
    with aside.exclusive(lock):
        with pytest.raises(aside.AsideBusy):
            aside.check_state(v, lock_path=lock)
    assert aside.check_state(v, lock_path=lock)["state"] == "unlocked"


def test_lock_wait_default_is_30_seconds():
    assert aside.LOCK_WAIT_S == 30.0


def test_left_over_vault_tabs_are_closed_at_the_start(fake, tmp_path):
    two_vaults(fake)
    fake.set_leftover_tabs(2)
    got = aside.check_state(aside.list_vaults()[0], lock_path=tmp_path / "aside.lock")
    assert got["closed_tabs"] == 2


# --- fail-closed statement results (no real CLI or vault) ---------------------------------------------

def test_run_statement_uses_eof_without_an_exit_expression(monkeypatch):
    """Current Aside executes `exit` as JS and returns rc=1; EOF ends the pipe cleanly."""
    from types import SimpleNamespace
    received = []
    line = 'console.log("M_STATE:locked"); console.log("M_DONE:ok");'

    def offline_cli(argv, **kwargs):
        received.append(kwargs['input'])
        bad_trailer = kwargs['input'].splitlines()[1:] != []
        return SimpleNamespace(
            stdout='M_STATE:locked\nM_DONE:ok\n',
            stderr="ReferenceError: 'exit' is not defined" if bad_trailer else '',
            returncode=1 if bad_trailer else 0,
        )

    monkeypatch.setattr(aside.subprocess, 'run', offline_cli)
    result = aside.run_statement('u0', line, bin_path='/offline/aside')
    assert result['rc'] == 0
    assert received == [line + '\n']
    assert result['marks'] == {'STATE': ['locked'], 'DONE': ['ok']}

@pytest.mark.parametrize('marks, rc, timed_out', [
    ({'STATE': ['locked', 'unlocked'], 'DONE': ['ok']}, 0, False),
    ({'STATE': ['unlocked', 'unlocked'], 'DONE': ['ok']}, 0, False),
    ({'STATE': ['unlocked'], 'DONE': ['ok'], 'ERR': ['err']}, 0, False),
    ({'STATE': ['unlocked'], 'DONE': ['ok']}, 1, False),
    ({'STATE': ['unlocked'], 'DONE': ['ok']}, 0, True),
    ({'STATE': ['unlocked']}, 0, False),
    ({'STATE': ['unlocked'], 'DONE': ['ok', 'ok']}, 0, False),
])
def test_incomplete_or_conflicting_results_are_unknown_and_still_cleaned(monkeypatch, marks, rc, timed_out):
    cleaned = []
    monkeypatch.setattr(aside, 'run_statement', lambda *a, **kw: {
        'marks': marks, 'rc': rc, 'timed_out': timed_out})
    monkeypatch.setattr(aside, 'clean_cache', lambda paths, since, **kw: (
        cleaned.append(tuple(paths)) or {'cache_cleaned': True, 'removed': 0}))
    vault = aside.Vault(id='1234abcd', profiles=('offline',), account='', profile_paths=('Default',))
    result = aside._operation(vault, 'state')
    assert result['state'] == 'unknown'
    assert result['cache_cleaned'] is True
    assert cleaned == [('Default',)]


# --- ensure_unlocked (the next card's automatic open) ------------------------------------------------

def test_ensure_unlocked_with_keychain_value(fake, tmp_path):
    value = "example-pw-" + os.urandom(12).hex()
    two_vaults(fake, locked=(True, False), passwords=(value, ""))
    v = aside.list_vaults()[0]
    asked = []
    state = aside.ensure_unlocked(v, lock_path=tmp_path / "aside.lock",
                                  keychain_value=lambda vault: asked.append(vault.id) or value)
    assert state == "unlocked" and asked == [v.id]
    assert [c["op"] for c in fake.repl_calls()] == ["state", "unlock"]


def test_ensure_unlocked_without_keychain_stays_locked(fake, tmp_path):
    two_vaults(fake, locked=(True, False), passwords=("x", ""))
    v = aside.list_vaults()[0]
    assert aside.ensure_unlocked(v, lock_path=tmp_path / "aside.lock", keychain_value=None) == "locked"
    assert aside.ensure_unlocked(v, lock_path=tmp_path / "aside.lock", keychain_value=lambda vault: None) == "locked"
    assert [c["op"] for c in fake.repl_calls()] == ["state", "state"]


def test_ensure_unlocked_open_vault_reads_no_keychain(fake, tmp_path):
    two_vaults(fake)
    asked = []
    state = aside.ensure_unlocked(aside.list_vaults()[0], lock_path=tmp_path / "aside.lock",
                                  keychain_value=lambda vault: asked.append(1) or "x")
    assert state == "unlocked" and asked == []
