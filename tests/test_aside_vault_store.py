"""The ``aside_vault`` store module (docs/protocol.md 9.4): add or edit a login in an Aside vault account through
the fake ``aside`` (tests/helpers/fake_aside.py), the audit-log rule, the cache clean-up and the late save.

Every value here is a fake made per test. No test starts the real Aside or reads a real keychain item.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path

import pytest

from helpers.fake_aside import make_fake_aside
from browser_credentials import aside
from browser_credentials.stores import aside_vault
from browser_credentials.stores.base import ROW_FIELDS, make_row

PWM_A = "example-pwm-account-a-0001"
PWM_B = "example-pwm-account-b-0002"
ID_A = hashlib.sha256(PWM_A.encode()).hexdigest()[:8]
ID_B = hashlib.sha256(PWM_B.encode()).hexdigest()[:8]
HOST = "admin.example.invalid"
ORIGIN = f"https://{HOST}"
LABEL = "hermes-secure-input-test-admin"
EMAIL_A = "vault-a@example.invalid"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    f = make_fake_aside(tmp_path / "aside")
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    f.add_profile(0, profile_id="example-profile-id-0", profile_path="Default", label="example-profile-a",
                  vault=PWM_A, email=EMAIL_A, sync=False, password="example-aside-unlock-pw")
    f.add_profile(1, profile_id="example-profile-id-1", profile_path="Profile 1", label="example-profile-b",
                  vault=PWM_B, email="vault-b@example.invalid", sync=False, password="example-aside-unlock-pw-b")
    monkeypatch.setattr(aside, "STATEMENT_TIMEOUT_S", 3.0)
    monkeypatch.setattr(aside, "CACHE_SETTLE_S", 0.0)
    monkeypatch.setattr(aside_vault, "AUDIT_WAIT_S", 2.0)
    monkeypatch.setattr(aside_vault, "POLL_S", 0.05)
    monkeypatch.setattr(aside_vault, "keychain_value", lambda item: None)
    return f


def values():
    return {"password": "pw-" + secrets.token_hex(8), "otp": "JBSWY3DP" + secrets.token_hex(4).upper(),
            "identifier": f"user-{secrets.token_hex(3)}@example.invalid"}


def req(tmp_path, v, *, vault=ID_A, otp=False, overwrite=False, keychain=None, **over):
    r = {"origin": ORIGIN, "label": LABEL, "aside_vault": vault, "lock_path": str(tmp_path / "aside.lock"),
         "aside_keychain": keychain, "identifier_type": "email", "identifier": v["identifier"],
         "password": v["password"], "otp_secret": v["otp"] if otp else "", "overwrite": overwrite}
    r.update(over)
    return r


def saves(fake):
    return [c for c in fake.repl_calls() if c["op"] == "save"]


def writes(fake):
    return [x for x in fake.audit_lines() if x["type"] in ("item_created", "item_updated", "item_deleted")]


def row_of(res):
    return make_row("aside_vault", res, origin=ORIGIN)


# --- the row ------------------------------------------------------------------------------------------------

def test_row_fields():
    assert ROW_FIELDS["aside_vault"] == ("origin", "vault", "profiles", "otp_saved", "cache_cleaned", "residue",
                                         "unlocked_via")


# --- preflight ---------------------------------------------------------------------------------------------

def test_preflight_is_available_without_opening_the_vault_screen(fake, tmp_path):
    assert aside_vault.preflight({"origin": ORIGIN, "label": LABEL, "aside_vault": None}) == \
        {"available": True, "reason": None, "exists": None}
    assert fake.repl_calls() == []


@pytest.mark.parametrize("setup, word", [
    (lambda f, mp: f.set_running(False), "aside_not_running"),
    (lambda f, mp: mp.setenv("BROWSER_CREDENTIALS_ASIDE_BIN", str(f.folder / "missing")), "aside_not_found"),
    (lambda f, mp: f.remove_files(), "no_vault_account"),
])
def test_preflight_unavailable_words(fake, monkeypatch, setup, word):
    setup(fake, monkeypatch)
    got = aside_vault.preflight({"origin": ORIGIN, "label": LABEL, "aside_vault": ID_A})
    assert got == {"available": False, "reason": word, "exists": None}
    assert fake.repl_calls() == []


def test_preflight_unknown_vault(fake):
    got = aside_vault.preflight({"origin": ORIGIN, "label": LABEL, "aside_vault": "0badc0de"})
    assert got["available"] is False and got["reason"] == "unknown_vault"


# --- 4. add ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("otp", [False, True])
def test_add_when_the_host_has_no_item(fake, tmp_path, otp):
    v = values()
    res = aside_vault.save(req(tmp_path, v, otp=otp))
    row = row_of(res)
    assert row["saved"] is True and row["replaced"] is False and row["error"] is None
    assert row["vault"] == ID_A and row["profiles"] == ["example-profile-a"]
    assert row["otp_saved"] is (True if otp else None)
    assert row["cache_cleaned"] is True and row["residue"] is False
    (item,) = fake.items(PWM_A)
    assert (item["title"], item["user"], item["pw"], item["url"]) == (LABEL, v["identifier"], v["password"], ORIGIN)
    assert item["otp"] == (v["otp"] if otp else "")
    (call,) = saves(fake)
    assert call["candidates"] == 0 and call["opened"] == 0 and call["action"] == "add"  # no item for the host
    assert fake.items(PWM_B) == []


def test_add_after_reading_the_host_items_with_only_other_ids(fake, tmp_path):
    v = values()
    fake.add_item(PWM_A, title="example-old", user="someone-else@example.invalid", password="old-" + "x" * 8,
                  host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v)))
    assert row["saved"] is True and row["replaced"] is False
    (call,) = saves(fake)
    assert call["candidates"] == 1 and call["opened"] == 1 and call["action"] == "add"


def test_a_vault_screen_of_another_structure_stops_before_writing(fake, tmp_path):
    fake.set_save_mode(0, "screen_changed")
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert (row["saved"], row["error"]) == (False, "screen_changed")
    assert writes(fake) == [] and fake.items(PWM_A) == []


# --- 5. edit -----------------------------------------------------------------------------------------------

def test_edit_only_the_item_with_the_same_id(fake, tmp_path):
    v = values()
    old = "old-" + secrets.token_hex(6)
    same = fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password=old, host=HOST)
    other = fake.add_item(PWM_A, title="example-other", user="other@example.invalid", password="keep-" + "y" * 6,
                          host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, otp=True, overwrite=True)))
    assert row["saved"] is True and row["replaced"] is True and row["otp_saved"] is False
    items = {i["id"]: i for i in fake.items(PWM_A)}
    assert items[same]["pw"] == v["password"] and items[same]["otp"] == ""
    assert items[other]["pw"] == "keep-" + "y" * 6
    assert [(x["type"], x["itemId"]) for x in writes(fake)] == [("item_updated", same)]
    assert not fake.cache_files("Default") or all(old.encode() not in p.read_bytes() for p in fake.cache_files())


# --- 6. exists, ambiguous, partial ids ----------------------------------------------------------------------

def test_exists_without_permission_writes_nothing(fake, tmp_path):
    v = values()
    fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password="old-pw-1", host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=False)))
    assert (row["saved"], row["error"]) == (False, "exists")
    assert writes(fake) == []


def test_ambiguous_writes_nothing(fake, tmp_path):
    v = values()
    for t in ("example-one", "example-two"):
        fake.add_item(PWM_A, title=t, user=v["identifier"], password="old-pw-2", host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["error"]) == (False, "ambiguous")
    assert writes(fake) == []


def test_a_longer_id_is_not_the_same_id(fake, tmp_path):
    v = dict(values(), identifier="a@example.invalid")
    fake.add_item(PWM_A, title="example-aa", user="aa@example.invalid", password="old-pw-3", host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=False)))
    assert row["saved"] is True and row["replaced"] is False
    assert [x["type"] for x in writes(fake)] == ["item_created"]


# --- 6b. F2: only the host's items (ids from the index) are opened; another site's item with the id never counts --

OTHER_H = "example-other-user"  # the user of the host's other item: it is opened as a candidate and does not count


def _with_host_item(fake):
    return fake.add_item(PWM_A, title="example-intranet", user=OTHER_H, password="keep-h-" + secrets.token_hex(4),
                         host=HOST)


def _other_site(fake, user, *, host="chat.other.example.invalid", title="example-chat", **kw):
    pw = "keep-x-" + secrets.token_hex(6)
    return fake.add_item(PWM_A, title=title, user=user, password=pw, host=host, **kw), pw


def _pw(fake, iid):
    return next(i["pw"] for i in fake.items(PWM_A) if i["id"] == iid)


@pytest.mark.parametrize("overwrite", [True, False])
def test_other_site_item_whose_user_holds_the_host_is_not_the_same_id(fake, tmp_path, overwrite):
    v = dict(values(), identifier=f"me@{HOST}")
    _with_host_item(fake)
    x, x_pw = _other_site(fake, v["identifier"])
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=overwrite)))
    assert (row["saved"], row["replaced"], row["error"]) == (True, False, None)
    assert _pw(fake, x) == x_pw
    assert [x_["type"] for x_ in writes(fake)] == ["item_created"]


@pytest.mark.parametrize("x_host", [f"sub.{HOST}", f"not{HOST}"])
def test_other_site_item_whose_address_holds_the_host_is_not_edited(fake, tmp_path, x_host):
    v = dict(values(), identifier="example-buyer")
    _with_host_item(fake)
    x, x_pw = _other_site(fake, v["identifier"], host=x_host, url=f"https://{x_host}/login")
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["replaced"]) == (True, False)
    assert _pw(fake, x) == x_pw and [x_["type"] for x_ in writes(fake)] == ["item_created"]


def test_two_other_site_items_with_the_id_are_not_ambiguous(fake, tmp_path):
    v = dict(values(), identifier=f"me@{HOST}")
    _with_host_item(fake)
    a, a_pw = _other_site(fake, v["identifier"])
    b, b_pw = _other_site(fake, v["identifier"], host="mail.other.example.invalid", title="example-mail")
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["replaced"], row["error"]) == (True, False, None)
    assert (_pw(fake, a), _pw(fake, b)) == (a_pw, b_pw)


def test_only_the_host_item_is_edited_when_another_site_has_the_id_too(fake, tmp_path):
    v = dict(values(), identifier=f"me@{HOST}")
    x, x_pw = _other_site(fake, v["identifier"])
    mine = fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password="old-" + secrets.token_hex(4),
                         host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["replaced"]) == (True, True)
    assert _pw(fake, mine) == v["password"] and _pw(fake, x) == x_pw
    assert [(w["type"], w["itemId"]) for w in writes(fake)] == [("item_updated", mine)]


@pytest.mark.parametrize("overwrite, n_mine, word", [(False, 1, "exists"), (True, 2, "ambiguous")])
def test_host_items_with_the_id_still_refuse_with_another_site_listed(fake, tmp_path, overwrite, n_mine, word):
    v = dict(values(), identifier=f"me@{HOST}")
    _other_site(fake, v["identifier"])
    for i in range(n_mine):
        fake.add_item(PWM_A, title=f"example-mine-{i}", user=v["identifier"], password="***", host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=overwrite)))
    assert (row["saved"], row["error"]) == (False, word)
    assert writes(fake) == []


def test_a_candidate_whose_address_cannot_be_read_stops_without_writing(fake, tmp_path):
    v = dict(values(), identifier=f"me@{HOST}")
    _with_host_item(fake)
    fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password="old-unreadable", host=HOST, url_readable=False)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["error"]) == (False, "internal_error")
    assert writes(fake) == []


def test_more_candidates_than_the_limit_stop_without_writing(fake, tmp_path):
    v = dict(values(), identifier=f"me@{HOST}")
    _with_host_item(fake)
    for i in range(aside.MAX_SAME_ID_CANDIDATES):
        fake.add_item(PWM_A, title=f"example-site-{i}", user=f"example-user-{i}", password=f"old-site-{i}", host=HOST)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["error"]) == (False, "internal_error")
    assert writes(fake) == [] and saves(fake)[0]["opened"] == 0


def test_no_host_item_adds_without_opening_any_even_with_another_site_holding_the_id(fake, tmp_path):
    v = dict(values(), identifier=f"me@{HOST}")
    x, x_pw = _other_site(fake, v["identifier"])
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=True)))
    assert (row["saved"], row["replaced"]) == (True, False)
    (call,) = saves(fake)
    assert call["candidates"] == 0 and call["opened"] == 0 and _pw(fake, x) == x_pw


def test_the_opened_host_item_cache_file_is_removed(fake, tmp_path):
    """Opening a host item's edit form caches its password; the clean-up removes that file too."""
    v = dict(values(), identifier=f"me@{HOST}")
    h = _with_host_item(fake)
    aside_vault.save(req(tmp_path, v, overwrite=True))
    assert saves(fake)[0]["opened"] == 1
    assert _plain_in_cache(fake, _pw(fake, h), v["password"]) == []


def test_the_statement_compares_whole_ids_inside_the_page():
    line = aside.build_statement("save", args={"label": LABEL, "origin": ORIGIN, "host": HOST,
                                               "identifier": "a@example.invalid", "password": "p", "otp": ""},
                                 candidates=["item-1"], overwrite=False, deadline_ms=40000)
    assert ".value === ident && hs.includes(host)" in line and "endsWith" not in line
    assert "fill(__a.host)" not in line and "fill(__a.identifier)" in line  # no search box; the id only in the form


# --- 7. locked ---------------------------------------------------------------------------------------------

def test_locked_vault_opens_with_the_keychain_value_then_saves(fake, tmp_path, monkeypatch):
    fake.set_locked(PWM_A, True)
    seen = []
    monkeypatch.setattr(aside_vault, "keychain_value",
                        lambda item: seen.append(dict(item)) or "example-aside-unlock-pw")
    item = {"service": "example-aside-item", "account": "example-aside-item"}
    row = row_of(aside_vault.save(req(tmp_path, values(), keychain=item)))
    assert row["saved"] is True and seen == [item]
    assert [c["op"] for c in fake.repl_calls()] == ["state", "unlock", "save"]


@pytest.mark.parametrize("value", [None, "wrong-aside-password"])
def test_locked_vault_without_a_working_keychain_value_writes_nothing(fake, tmp_path, monkeypatch, value):
    fake.set_locked(PWM_A, True)
    monkeypatch.setattr(aside_vault, "keychain_value", lambda item: value)
    item = {"service": "example-aside-item", "account": "example-aside-item"} if value else None
    row = row_of(aside_vault.save(req(tmp_path, values(), keychain=item)))
    assert (row["saved"], row["error"]) == (False, "vault_locked")
    assert saves(fake) == [] and writes(fake) == []


def test_unknown_state_writes_nothing(fake, tmp_path):
    fake.set_mode(0, "unknown")
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert (row["saved"], row["error"]) == (False, "vault_state_unknown")
    assert saves(fake) == []


# --- 8. late save, nothing saved, midnight, wrong vault -----------------------------------------------------

def test_late_save_after_the_cli_was_killed_is_saved(fake, tmp_path):
    fake.set_save_mode(0, "late", late_s=1.0, hang_s=30)
    t0 = time.monotonic()
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert row["saved"] is True and row["error"] is None
    assert time.monotonic() - t0 < 3.0 + 2.0 + 3.0


def test_no_save_is_unknown_not_failed(fake, tmp_path):
    fake.set_save_mode(0, "nosave", hang_s=30)
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert (row["saved"], row["error"]) == (None, "unknown")


def test_stopped_before_save_is_not_saved(fake, tmp_path):
    fake.set_save_mode(0, "deadline")
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert (row["saved"], row["error"]) == (False, "deadline")


def test_audit_line_in_the_next_day_file_counts(fake, tmp_path):
    fake.set_save_mode(0, "midnight")
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert row["saved"] is True


def test_audit_line_in_another_vault_is_wrong_vault(fake, tmp_path):
    fake.set_save_mode(0, "wrong_vault")
    row = row_of(aside_vault.save(req(tmp_path, values())))
    assert (row["saved"], row["error"]) == (None, "wrong_vault")


def test_recover_reads_the_audit_log_and_cleans_the_cache(fake, tmp_path):
    """The server's path when the storage process gave no aside_vault row (docs/protocol.md 6.3)."""
    v = values()
    since = time.time()
    fake.set_save_mode(0, "ok")
    aside.run_statement("u0", aside.build_statement(
        "save", args={"label": LABEL, "origin": ORIGIN, "host": HOST, "identifier": v["identifier"],
                      "password": v["password"], "otp": ""}, candidates=[], overwrite=False, deadline_ms=40000))
    assert any(v["password"].encode() in p.read_bytes() for p in fake.cache_files())
    row = row_of(aside_vault.recover(req(tmp_path, v), since))
    assert row["saved"] is True and row["cache_cleaned"] is True
    assert not any(v["password"].encode() in p.read_bytes() for p in fake.cache_files())


def _save_later(v, delay_s):
    def run():
        time.sleep(delay_s)
        aside.run_statement("u0", aside.build_statement(
            "save", args={"label": LABEL, "origin": ORIGIN, "host": HOST, "identifier": v["identifier"],
                          "password": v["password"], "otp": ""}, candidates=[], overwrite=False, deadline_ms=40000))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def test_recover_soon_after_the_start_waits_the_full_audit_wait(fake, tmp_path, monkeypatch):
    """The storage process died right after sending the statement; Aside saves a few seconds later (measured:
    up to 5.85 s after the request), so the server waits up to AUDIT_WAIT_S, not only the short floor."""
    monkeypatch.setattr(aside_vault, "AUDIT_WAIT_S", 6.0)
    v = values()
    since = time.time()
    t = _save_later(v, 4.5)
    row = row_of(aside_vault.recover(req(tmp_path, v), since))
    t.join(10)
    assert row["saved"] is True


def test_recover_long_after_the_statement_limit_waits_only_the_floor(fake, tmp_path, monkeypatch):
    """When the storage process ran into its own limit, the statement limit and the audit wait are long past:
    the server reads for RECOVER_WAIT_S only (keeps the parent's margin)."""
    monkeypatch.setattr(aside_vault, "AUDIT_WAIT_S", 6.0)
    t0 = time.monotonic()
    row = row_of(aside_vault.recover(req(tmp_path, values()), time.time() - 100))
    assert (row["saved"], row["error"]) == (None, "unknown")
    assert time.monotonic() - t0 < aside_vault.RECOVER_WAIT_S + 2.0


def test_recover_without_an_audit_line_is_unknown(fake, tmp_path):
    row = row_of(aside_vault.recover(req(tmp_path, values()), time.time()))
    assert (row["saved"], row["error"]) == (None, "unknown")


# --- 10. cache clean-up ------------------------------------------------------------------------------------

def test_cache_rule_removes_new_vault_files_and_value_files_only(fake, tmp_path):
    v = values()
    cache = fake.caches / "Default" / "Cache" / "Cache_Data"
    before_pm = cache / "0000000000000001_0"
    before_pm.write_bytes(b"1/0/_dk_ http://127.0.0.1:21420/trpc/passwordManager.vault.getItem?input=old\x00")
    old = time.time() - 600
    os.utime(before_pm, (old, old))
    time.sleep(0.01)
    row = row_of(aside_vault.save(req(tmp_path, v)))
    assert row["cache_cleaned"] is True
    left = fake.cache_files("Default")
    assert before_pm in left  # older than the operation: kept
    names = [p.read_bytes() for p in left if p != before_pm]
    assert names and all(b"unrelated-cache-entry" in b for b in names)  # the other address without a value stays
    assert not any(v["password"].encode() in p.read_bytes() for p in left)


def test_edit_removes_the_old_password_file(fake, tmp_path):
    v = values()
    old = "old-" + secrets.token_hex(6)
    fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password=old, host=HOST)
    aside_vault.save(req(tmp_path, v, overwrite=True))
    for p in fake.cache_files():
        data = p.read_bytes()
        assert old.encode() not in data and v["password"].encode() not in data


def _plain_in_cache(fake, *values_):
    return [v for v in values_ if any(v.encode() in p.read_bytes() for p in fake.cache_files())]


@pytest.mark.parametrize("overwrite", [False, True])
def test_cache_is_cleaned_before_the_audit_wait_and_again_after_it(fake, tmp_path, monkeypatch, overwrite):
    """L2: the clean-up runs right after the statement ends, so neither the new value nor (on an edit) the item's
    old password waits in the cache through the audit-log wait; it runs once more after the wait."""
    v = values()
    old = "old-" + secrets.token_hex(6)
    if overwrite:
        fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password=old, host=HOST)
    real_wait, real_clean = aside_vault._wait_for_log, aside.clean_cache
    seen = []
    monkeypatch.setattr(aside, "clean_cache", lambda *a, **k: seen.append("clean") or real_clean(*a, **k))

    def wait(*a, **k):
        seen.append(("wait", _plain_in_cache(fake, v["password"], old)))
        return real_wait(*a, **k)

    monkeypatch.setattr(aside_vault, "_wait_for_log", wait)
    row = row_of(aside_vault.save(req(tmp_path, v, overwrite=overwrite)))
    assert row["saved"] is True and row["replaced"] is overwrite and row["cache_cleaned"] is True
    assert seen[-3:] == ["clean", ("wait", []), "clean"]
    assert _plain_in_cache(fake, v["password"], old) == []


def test_cache_is_cleaned_when_the_statement_raises(fake, tmp_path, monkeypatch):
    v = values()
    real_run = aside.run_statement

    def run_then_fail(cli, line, **k):
        got = real_run(cli, line, **k)
        if line.startswith('/*hsi:{"op": "save"'):
            raise RuntimeError("the CLI call broke after the statement ran")
        return got

    monkeypatch.setattr(aside, "run_statement", run_then_fail)
    with pytest.raises(RuntimeError):
        aside_vault.save(req(tmp_path, v))
    assert len(fake.items(PWM_A)) == 1  # the statement did save
    assert _plain_in_cache(fake, v["password"]) == []


def test_clean_up_failure_is_reported(fake, tmp_path):
    cache = fake.caches / "Default" / "Cache" / "Cache_Data"
    v = values()
    real_remove = os.remove

    def refuse(path, *a, **k):
        if str(path).startswith(str(cache)):
            raise PermissionError(path)
        return real_remove(path, *a, **k)

    import browser_credentials.aside as mod
    orig = mod.os.remove
    mod.os.remove = refuse
    try:
        row = row_of(aside_vault.save(req(tmp_path, v)))
    finally:
        mod.os.remove = orig
    assert row["saved"] is True and row["cache_cleaned"] is False


def test_session_residue_is_reported_not_removed(fake, tmp_path):
    fake.set_save_mode(0, "session_residue")
    v = values()
    row = row_of(aside_vault.save(req(tmp_path, v)))
    assert row["saved"] is True and row["residue"] is True
    assert (fake.support / "Default" / "Sessions" / "Session_1").exists()


# --- 11, 12. no value, no real id ----------------------------------------------------------------------------

def test_no_value_id_or_email_leaves_the_module(fake, tmp_path, capfd, caplog):
    v = values()
    fake.add_item(PWM_A, title="example-mine", user=v["identifier"], password="old-pw-9", host=HOST)
    res = aside_vault.save(req(tmp_path, v, otp=True, overwrite=True))
    out = capfd.readouterr()
    text = json.dumps(res) + out.out + out.err + caplog.text + fake.log_text()
    for needle in (v["password"], v["otp"], v["identifier"], "old-pw-9", PWM_A, PWM_B, EMAIL_A):
        assert needle not in text
    for c in fake.calls():
        assert c.get("candidates") is None or type(c["candidates"]) is int  # a count, never an id or a value
        assert not any(x in json.dumps(c["argv"]) for x in (v["password"], v["identifier"]))


def test_the_vault_account_of_another_choice_is_used(fake, tmp_path):
    row = row_of(aside_vault.save(req(tmp_path, values(), vault=ID_B)))
    assert row["saved"] is True and row["vault"] == ID_B
    assert fake.items(PWM_A) == [] and len(fake.items(PWM_B)) == 1
    assert {c["account"] for c in saves(fake)} == {"u1"}


def test_host_counts_per_vault(fake):
    fake.add_item(PWM_A, title="t1", user="u1@example.invalid", password="pw-a", host=HOST)
    fake.add_item(PWM_A, title="t2", user="u2@example.invalid", password="pw-b", host="other.example.invalid")
    vaults = {v.id: v for v in aside.list_vaults()}
    assert aside.host_item_count(vaults[ID_A], HOST) == 1
    assert aside.host_item_count(vaults[ID_B], HOST) == 0
    assert aside.host_item_count(vaults[ID_A], "none.example.invalid") == 0
