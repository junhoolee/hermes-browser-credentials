"""The keychain store module writes the plugin's own items into the profile's keychain file (docs/protocol.md 8.4).

Fake ``security`` (``test_store_keychain.Fake``) only: it records every call's argv and stdin. Card t_1646e362
section 10, tests 1 to 5 and 9.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials.stores import keychain
from browser_credentials.stores import keychain_file as kf

from test_store_keychain import ACCT, DEFAULT_KC, PROFILE, REQ_ID, SVC, TMP_SVC, Fake, canary

LISTED_SVC = "example-like"


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


def kw(fake):
    return dict(security_path=str(fake.path), keychain_dir=str(fake.kc_dir), lock_probe=fake.lock_probe)


def req(fake, value=None, *, profile=PROFILE, service=SVC, account=ACCT, listed=False, overwrite=True,
        lock_after=300):
    r = {"service": service, "account": account, "listed": listed, "request_id": REQ_ID, "profile": profile,
         "home": str(fake.home), "lock_after_seconds": lock_after}
    if value is not None:
        r.update(value=value, overwrite=overwrite)
    return r


def pre(fake, r):
    return keychain.preflight(r, **kw(fake))


def save(fake, r):
    return keychain.save(r, **kw(fake))


def write_state(fake, state, profile=PROFILE):
    kf.write_state(fake.home, profile, state)


def kc_args(fake):
    """Every keychain file path that reached ``security`` (argv or an ``-i`` line)."""
    out = []
    for c in fake.calls():
        for a in c["argv"]:
            if a.endswith(".keychain-db"):
                out.append(a)
        for token in c["stdin"].split():
            if token.strip('"').endswith(".keychain-db"):
                out.append(token.strip('"'))
    return out


# ---- 1. which file -------------------------------------------------------------------------------------

def test_two_profiles_write_into_two_files(fake):
    paths = []
    for profile in ("alpha", "beta"):
        fake.reset_log()
        r = req(fake, canary(), profile=profile)
        assert pre(fake, r)["available"] is True
        res = save(fake, r)
        assert res["saved"] is True and res["keychain_file"] == f"hermes-{profile}"
        paths.append(set(kc_args(fake)))
    assert paths[0] == {fake.kc_path("alpha")} and paths[1] == {fake.kc_path("beta")}
    assert fake.value_of(SVC, ACCT, kc=fake.kc_path("alpha")) != fake.value_of(SVC, ACCT, kc=fake.kc_path("beta"))
    assert fake.value_of(SVC, ACCT) is None            # nothing in the login keychain


def test_every_call_of_an_existing_item_names_the_profile_file(fake):
    p = fake.make_keychain()
    write_state(fake, "initial")
    fake.add_item(SVC, ACCT, "old-fake", kc=p)
    r = req(fake, canary())
    assert pre(fake, r)["available"] is True
    assert save(fake, r)["saved"] is True
    calls = fake.calls()
    assert [c["argv"][0] for c in calls] == [
        "find-generic-password", "dump-keychain",                                      # preflight
        "find-generic-password", "dump-keychain", "-i", "find-generic-password", "-i",  # save
        "find-generic-password", "delete-generic-password"]
    for c in calls:
        assert c["argv"][-1] == p if c["argv"] != ["-i"] else c["stdin"].rstrip("\n").endswith(f'"{p}"')
    assert ["dump-keychain", "-a", p] in [c["argv"] for c in calls]
    assert fake.value_of(TMP_SVC, ACCT, kc=p) is None


def test_the_login_keychain_item_of_an_earlier_version_is_not_seen(fake):
    fake.add_item(SVC, ACCT, "made-by-0.2", kc=None)     # in the login keychain
    r = req(fake, canary(), overwrite=False)
    assert pre(fake, r) == {"available": True, "reason": None, "exists": False}
    assert save(fake, r)["saved"] is True
    assert fake.state["items"][SVC + "\u0000" + ACCT]["value"] == "made-by-0.2"


# ---- 2. allow-list items: the login keychain, the command lines of before ------------------------------

def _listed_lines(fake, existing):
    if existing:
        fake.add_item(LISTED_SVC, LISTED_SVC, "old-fake", kc=None)
    r = req(fake, "fixed-fake-value", service=LISTED_SVC, account=LISTED_SVC, listed=True)
    assert keychain.preflight(r, **kw(fake))["available"] is True
    res = keychain.save(r, **kw(fake))
    return res, [(c["argv"], c["stdin"]) for c in fake.calls()]


HEX = "fixed-fake-value".encode().hex()
ADD_MAIN = f'add-generic-password -a "{LISTED_SVC}" -s "{LISTED_SVC}" -U -X {HEX}\n'
ADD_TMP = f'add-generic-password -a "{ACCT}" -s "{TMP_SVC}" -U -X {HEX}\n'


def test_listed_new_item_commands_are_those_of_before(fake):
    res, lines = _listed_lines(fake, existing=False)
    assert lines == [
        (["default-keychain"], ""), (["find-generic-password", "-s", LISTED_SVC, "-a", LISTED_SVC], ""),
        (["find-generic-password", "-s", LISTED_SVC, "-a", LISTED_SVC], ""), (["-i"], ADD_MAIN),
        (["find-generic-password", "-s", LISTED_SVC, "-a", LISTED_SVC, "-w"], "")]
    assert res["keychain_file"] is None and res["keychain_created"] is False
    assert fake.load()["files"] == {}


def test_listed_existing_item_commands_are_those_of_before(fake):
    res, lines = _listed_lines(fake, existing=True)
    find = ["find-generic-password", "-s", LISTED_SVC, "-a", LISTED_SVC]
    assert lines == [
        (["default-keychain"], ""), (find, ""), (["dump-keychain", "-a", DEFAULT_KC], ""),
        (find, ""), (["dump-keychain", "-a", DEFAULT_KC], ""), (["-i"], ADD_TMP),
        (["find-generic-password", "-s", TMP_SVC, "-a", ACCT, "-w"], ""), (["-i"], ADD_MAIN), (find + ["-w"], ""),
        (["delete-generic-password", "-s", TMP_SVC, "-a", ACCT], "")]
    assert res["saved"] is True and res["keychain_file"] is None and res["keychain_created"] is False


# ---- 3. a missing file: the save makes it, the check does not --------------------------------------------

def test_preflight_makes_no_file_and_save_makes_it(fake):
    r = req(fake, canary())
    assert pre(fake, r)["exists"] is False
    assert fake.calls() == [] and list(fake.kc_dir.iterdir()) == []
    res = save(fake, r)
    assert res["saved"] is True and res["keychain_created"] is True and res["new_item"] is True
    p = fake.kc_path()
    assert [c["argv"][0] for c in fake.calls()] == ["-i", "set-keychain-settings", "-i", "find-generic-password"]
    assert fake.calls()[0]["stdin"] == f'create-keychain -p "{PROFILE}" "{p}"\n'
    assert kf.read_state(fake.home, PROFILE) == "initial"
    assert fake.file(p)["settings"] == "lock-on-sleep timeout=300s"


def test_the_lock_setting_of_the_request_is_applied_to_a_new_file(fake):
    save(fake, req(fake, canary(), lock_after=0))
    assert fake.file(fake.kc_path())["settings"] == "lock-on-sleep no-timeout"


def test_an_existing_file_is_not_created_again(fake):
    fake.make_keychain()
    write_state(fake, "initial")
    res = save(fake, req(fake, canary()))
    assert res["saved"] is True and res["keychain_created"] is False
    assert all("create-keychain" not in c["stdin"] for c in fake.calls())


def test_create_failure_is_saved_false_and_writes_nothing(fake):
    fake.set(create_rc=1)
    res = save(fake, req(fake, canary()))
    assert res["saved"] is False and res["error"] == "keychain_create_failed"
    assert res["keychain_created"] is False and res["main_touched"] is False and res["main_created"] is False
    assert fake.writes("main") == []


# ---- 4. passwords only on standard input --------------------------------------------------------------

def test_first_password_is_only_on_standard_input(fake):
    save(fake, req(fake, canary(), profile="pw-check"))
    for c in fake.calls():
        assert all("pw-check" not in a or a.endswith(".keychain-db") for a in c["argv"])
    assert '-p "pw-check"' in fake.calls()[0]["stdin"]


# ---- 5. opening before the write -------------------------------------------------------------------------

def test_a_locked_initial_file_is_opened_before_anything_else(fake):
    p = fake.make_keychain(locked=True)
    write_state(fake, "initial")
    r = req(fake, canary())
    assert pre(fake, r)["available"] is True
    calls = fake.calls()
    assert calls[0]["stdin"] == f'unlock-keychain -p "{PROFILE}" "{p}"\n'
    assert calls[1]["argv"] == ["set-keychain-settings", "-l", "-u", "-t", "300", p]
    assert save(fake, r)["saved"] is True


def test_save_opens_a_file_that_locked_again_after_the_check(fake):
    p = fake.make_keychain()
    write_state(fake, "initial")
    r = req(fake, canary())
    assert pre(fake, r)["available"] is True
    fake.set_file(p, locked=True)
    fake.reset_log()
    res = save(fake, r)
    assert res["saved"] is True
    assert fake.calls()[0]["stdin"].startswith("unlock-keychain")


@pytest.mark.parametrize("existing", [False, True])
def test_a_locked_changed_file_is_keychain_locked_and_never_written(fake, existing):
    p = fake.make_keychain(password="changed-fake", locked=True)
    write_state(fake, "changed")
    if existing:
        fake.add_item(SVC, ACCT, "old-fake", kc=p)
    r = req(fake, canary())
    pf = pre(fake, r)
    assert pf["available"] is False and pf["reason"] == "keychain_locked"
    assert pf["exists"] is existing            # attributes read on a locked file (measured: no dialog)
    assert [c["argv"] for c in fake.calls()] == [["find-generic-password", "-s", SVC, "-a", ACCT, p]]
    fake.reset_log()
    res = save(fake, r)
    assert res["saved"] is False and res["error"] == "keychain_locked"
    assert res["main_touched"] is False and res["main_created"] is False and res["tmp_left"] is False
    assert fake.calls() == []
    assert fake.value_of(SVC, ACCT, kc=p) == ("old-fake" if existing else None)


def test_a_file_whose_first_password_no_longer_works_is_keychain_locked_and_marked_changed(fake):
    fake.make_keychain(password="changed-outside", locked=True)
    write_state(fake, "initial")
    pf = pre(fake, req(fake, canary()))
    assert pf["reason"] == "keychain_locked"
    assert kf.read_state(fake.home, PROFILE) == "changed"


def test_an_open_changed_file_is_written_without_a_password(fake):
    p = fake.make_keychain(password="changed-fake")
    write_state(fake, "changed")
    r = req(fake, canary())
    assert pre(fake, r)["available"] is True
    assert save(fake, r)["saved"] is True
    assert all(not c["stdin"].startswith("unlock-keychain") for c in fake.calls())
    assert fake.value_of(SVC, ACCT, kc=p) is not None


def test_a_bad_profile_name_is_unavailable(fake):
    for bad in ("../x", None, "Upper"):
        pf = pre(fake, req(fake, canary(), profile=bad))
        assert pf["available"] is False and pf["reason"] == "keychain_unavailable"
    assert fake.calls() == []


def test_no_home_is_bad_home(fake):
    r = req(fake, canary())
    r["home"] = None
    assert pre(fake, r)["reason"] == "bad_home"


def test_folder_and_probe_are_not_request_fields(fake):
    r = req(fake, canary())
    r.update(keychain_dir="/somewhere/else", security_path="/bin/false", lock_probe="x")
    assert pre(fake, r)["available"] is True
    assert save(fake, r)["saved"] is True
    assert set(kc_args(fake)) == {fake.kc_path()}


# ---- 9. the overwrite rule in the profile file -----------------------------------------------------------

def test_an_item_in_the_profile_file_needs_overwrite(fake):
    p = fake.make_keychain()
    write_state(fake, "initial")
    fake.add_item(SVC, ACCT, "old-fake", kc=p)
    r = req(fake, canary(), overwrite=False)
    pf = pre(fake, r)
    assert pf["available"] is False and pf["reason"] == "would_overwrite" and pf["exists"] is True
    res = save(fake, r)
    assert res["saved"] is False and res["error"] == "would_overwrite"
    assert fake.value_of(SVC, ACCT, kc=p) == "old-fake"
    assert fake.writes("main") == [] and fake.writes("tmp") == []


def test_check_without_value_reports_an_item_of_the_profile_file(fake):
    p = fake.make_keychain()
    write_state(fake, "initial")
    fake.add_item(SVC, ACCT, "old-fake", kc=p)
    pf = pre(fake, req(fake))
    assert pf == {"available": True, "reason": None, "exists": True}


# ---- exists_only: another profile's check (docs/protocol.md 8.5, 11.1) ------------------------------------

def counting_probe(fake):
    seen = []

    def probe(path):
        seen.append(path)
        return fake.lock_probe(path)
    return probe, seen


def state_file(fake):
    return fake.home / kf.STATE_DIR / kf.STATE_FILE


@pytest.mark.parametrize("password", [PROFILE, "changed-fake"])      # a locked initial file, a locked changed one
@pytest.mark.parametrize("existing", [False, True])
def test_exists_only_reads_one_attribute_and_never_opens_probes_or_writes_state(fake, password, existing):
    p = fake.make_keychain(password=password, locked=True)
    if existing:
        fake.add_item(SVC, ACCT, "old-fake", kc=p)
    probe, seen = counting_probe(fake)
    r = req(fake)
    r["exists_only"] = True
    pf = keychain.preflight(r, security_path=str(fake.path), keychain_dir=str(fake.kc_dir), lock_probe=probe)
    assert pf == {"available": True, "reason": None, "exists": existing}
    assert [c["argv"] for c in fake.calls()] == [["find-generic-password", "-s", SVC, "-a", ACCT, p]]
    assert seen == []
    assert not state_file(fake).exists()
    assert fake.file(p)["locked"] is True


def test_exists_only_without_a_file_is_no_call(fake):
    probe, seen = counting_probe(fake)
    r = req(fake)
    r["exists_only"] = True
    pf = keychain.preflight(r, security_path=str(fake.path), keychain_dir=str(fake.kc_dir), lock_probe=probe)
    assert pf == {"available": True, "reason": None, "exists": False}
    assert fake.calls() == [] and seen == [] and not state_file(fake).exists()


def test_exists_only_still_checks_names_and_profile(fake):
    r = req(fake, profile="../x")
    r["exists_only"] = True
    assert pre(fake, r)["reason"] == "keychain_unavailable"
    r = req(fake, service="bad name")
    r["exists_only"] = True
    assert pre(fake, r)["reason"] == "keychain_name_invalid"
    assert fake.calls() == []


def test_exists_only_is_ignored_with_a_value_and_by_save(fake):
    p = fake.make_keychain(locked=True)
    probe, seen = counting_probe(fake)
    r = req(fake, canary())
    r["exists_only"] = True
    pf = keychain.preflight(r, security_path=str(fake.path), keychain_dir=str(fake.kc_dir), lock_probe=probe)
    assert pf["available"] is True
    assert fake.calls()[0]["stdin"].startswith("unlock-keychain")        # ensure ran: the file was opened
    assert seen != [] and kf.read_state(fake.home, PROFILE) == "initial"
    fake.set_file(p, locked=True)
    fake.reset_log()
    res = keychain.save(r, security_path=str(fake.path), keychain_dir=str(fake.kc_dir), lock_probe=probe)
    assert res["saved"] is True and fake.calls()[0]["stdin"].startswith("unlock-keychain")


def test_exists_only_does_not_change_a_listed_item(fake):
    fake.add_item(LISTED_SVC, LISTED_SVC, "old-fake")
    r = req(fake, service=LISTED_SVC, account=LISTED_SVC, listed=True)
    base = pre(fake, r)
    before = [c["argv"] for c in fake.calls()]
    fake.reset_log()
    r["exists_only"] = True
    assert pre(fake, r) == base
    assert [c["argv"] for c in fake.calls()] == before


def test_own_profile_check_still_opens_a_locked_initial_file(fake):
    fake.make_keychain(locked=True)
    pf = pre(fake, req(fake))
    assert pf["available"] is True
    assert fake.calls()[0]["stdin"].startswith("unlock-keychain")


# ---- rows -----------------------------------------------------------------------------------------------

def test_result_rows_carry_the_file_name_and_never_a_value(fake):
    v = canary()
    res = save(fake, req(fake, v))
    assert res["keychain_file"] == f"hermes-{PROFILE}" and res["keychain_created"] is True
    assert v not in json.dumps(res)
    assert set(res) == {"saved", "replaced", "error", "service", "account", "listed", "new_item", "tmp_left",
                        "main_touched", "main_created", "keychain_file", "keychain_created", "default_keychain"}
