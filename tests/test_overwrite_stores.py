"""Card "overwrite check" 6.2-6.4: ``RequestSpec.overwrite``, the store modules' check right before a write, the
login ids of the create-time check and the authenticator key a login overwrite keeps.

Store modules run in the real storage process against Hermes' real ``.env`` writer and ``VaultStore`` in a temp
profile home; the keychain module runs against a fake ``security`` (never the real keychain).
"""

from __future__ import annotations

import json
import os
import sys

import pytest

from conftest import make_spec_dict
from browser_credentials.spec import RequestSpec, SpecError


# --- 6.2: RequestSpec.overwrite --------------------------------------------------------------------------------

def test_spec_overwrite_defaults_to_false_and_round_trips(hermes_root):
    spec = RequestSpec.from_dict(make_spec_dict(hermes_root))
    assert spec.overwrite is False
    on = RequestSpec.from_dict(make_spec_dict(hermes_root, overwrite=True))
    assert on.overwrite is True
    assert RequestSpec.from_dict(on.to_dict()).overwrite is True


@pytest.mark.parametrize("bad", ["true", 1, None])
def test_spec_overwrite_must_be_a_boolean(hermes_root, bad):
    with pytest.raises(SpecError) as ei:
        RequestSpec.from_dict(make_spec_dict(hermes_root, overwrite=bad))
    assert ei.value.field == "overwrite"


def test_otp_code_spec_never_overwrites(hermes_root):
    with pytest.raises(SpecError) as ei:
        RequestSpec.from_dict(make_spec_dict(hermes_root, kind="otp_code", overwrite=True))
    assert ei.value.field == "overwrite"


# --- 6.3: env, the check right before a write --------------------------------------------------------------------

@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "profile-home"
    h.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(h))
    return h


def test_env_create_time_check_reports_exists_without_judging(home):
    from browser_credentials.stores import env

    assert env.preflight({"env_var": "EXA_API_KEY"}) == {"available": True, "reason": None, "exists": False}
    (home / ".env").write_text("EXA_API_KEY=old\n")
    assert env.preflight({"env_var": "EXA_API_KEY"}) == {"available": True, "reason": None, "exists": True}


@pytest.mark.parametrize("request_extra", [{}, {"overwrite": False}, {"overwrite": "true"}])
def test_env_save_phase_check_refuses_an_existing_variable_without_permission(home, canary, request_extra):
    from browser_credentials.stores import env

    (home / ".env").write_text("EXA_API_KEY=old\n")
    got = env.preflight(dict({"env_var": "EXA_API_KEY", "value": canary}, **request_extra))
    assert got == {"available": False, "reason": "would_overwrite", "exists": True}


def test_env_save_phase_check_lets_a_permitted_overwrite_and_a_new_variable_through(home, canary):
    from browser_credentials.stores import env

    assert env.preflight({"env_var": "EXA_API_KEY", "value": canary})["available"] is True
    (home / ".env").write_text("EXA_API_KEY=old\n")
    assert env.preflight({"env_var": "EXA_API_KEY", "value": canary, "overwrite": True}) == {
        "available": True, "reason": None, "exists": True}


def test_env_save_refuses_inside_the_lock_and_leaves_the_file_byte_for_byte(home, canary):
    from browser_credentials.stores import env

    before = b"# kept\nEXA_API_KEY=old\nOTHER=1\n"
    (home / ".env").write_bytes(before)
    row = env.save({"env_var": "EXA_API_KEY", "value": canary})
    assert row == {"saved": False, "replaced": None, "error": "would_overwrite", "env_var": "EXA_API_KEY"}
    assert (home / ".env").read_bytes() == before


def test_env_save_with_permission_overwrites_and_says_replaced(home, canary):
    from browser_credentials.stores import env

    (home / ".env").write_text("EXA_API_KEY=old\n")
    row = env.save({"env_var": "EXA_API_KEY", "value": canary, "overwrite": True})
    assert row == {"saved": True, "replaced": True, "error": None, "env_var": "EXA_API_KEY"}
    assert canary in (home / ".env").read_text()


# --- 6.3: keychain, the check right before a write (fake security only) -------------------------------------

from test_store_keychain import ACCT, SVC, kc_kw, make_fake  # noqa: E402
from test_store_keychain import req as kc_req  # noqa: E402


@pytest.fixture
def fake_sec(tmp_path):
    folder = tmp_path / "fake-security"
    folder.mkdir()
    return make_fake(folder)


def test_keychain_create_time_check_reports_exists_without_judging(fake_sec):
    from browser_credentials.stores import keychain

    assert keychain.preflight(kc_req(), **kc_kw(fake_sec))["exists"] is False
    fake_sec.add_item(SVC, ACCT, "old-value")
    assert keychain.preflight(kc_req(), **kc_kw(fake_sec)) == {
        "available": True, "reason": None, "exists": True}


@pytest.mark.parametrize("permission", [None, False, "true"])
def test_keychain_save_phase_check_refuses_an_existing_item_without_permission(fake_sec, canary, permission):
    from browser_credentials.stores import keychain

    fake_sec.add_item(SVC, ACCT, "old-value")
    got = keychain.preflight(kc_req(canary, overwrite=permission), **kc_kw(fake_sec))
    assert got == {"available": False, "reason": "would_overwrite", "exists": True}


def test_keychain_save_refuses_an_existing_item_and_writes_nothing(fake_sec, canary):
    from browser_credentials.stores import keychain

    request = kc_req(canary, overwrite=None)
    assert keychain.preflight(request, **kc_kw(fake_sec))["available"] is True
    fake_sec.add_item(SVC, ACCT, "old-value")  # appeared between the check and the write
    fake_sec.reset_log()
    row = keychain.save(request, **kc_kw(fake_sec))
    assert row["saved"] is False and row["error"] == "would_overwrite"
    assert row["main_touched"] is False and row["main_created"] is False and row["tmp_left"] is False
    assert fake_sec.value_of(SVC, ACCT) == "old-value"
    assert fake_sec.writes("main") == [] and fake_sec.writes("tmp") == []


def test_keychain_save_with_permission_overwrites(fake_sec, canary):
    from browser_credentials.stores import keychain

    fake_sec.add_item(SVC, ACCT, "old-value")
    request = kc_req(canary, overwrite=True)
    assert keychain.preflight(request, **kc_kw(fake_sec))["available"] is True
    row = keychain.save(request, **kc_kw(fake_sec))
    assert row["saved"] is True and row["replaced"] is True
    assert fake_sec.value_of(SVC, ACCT) == canary


# --- 6.3, 6.4: hermes_vault (real VaultStore in a temp profile home) --------------------------------------------

from test_login_replace import ORIGIN, pw, vault, vault_home  # noqa: E402,F401

OLD_KEY = "JBSWY3DPEHPK3PXP"
NEW_KEY = "KRSXG5CTMVRXEZLU"


def vault_request(phase, *, identifier="me@example.com", password=None, otp="", allow=None, origin=ORIGIN):
    request = {"phase": phase, "kind": "login", "stores": ["hermes_vault"], "request_id": "0" * 32,
               "label": "Example", "origin": origin}
    if phase == "save":
        request.update(identifier_type="email", identifier=identifier, password=password or pw(), otp_secret=otp)
    if allow is not None:
        request["overwrite"] = {"env": False, "keychain": False, "login_identifiers": list(allow)}
    return request


def vrun(home, phase, **kw):
    from browser_credentials.storage import run_storage

    return run_storage(sys.executable, home, vault_request(phase, **kw))


def add_login(vault, identifier, *, otp="", origin=ORIGIN, password=None):
    secret = {"identifier_type": "email", "identifier": identifier, "password": password or pw()}
    if otp:
        secret["otp_secret"] = otp
    return vault.add_item(kind="login", label="Example", secret=secret, origin=origin)


def test_vault_create_time_check_lists_the_ids_of_that_site_only(vault_home, vault):
    out = vrun(vault_home, "preflight")
    assert out["preflight"]["hermes_vault"] == {"available": True, "reason": None, "exists": False,
                                                "identifiers": []}
    add_login(vault, "b@example.com")
    add_login(vault, "a@example.com")
    add_login(vault, "a@example.com")
    add_login(vault, "c@example.com", origin="https://other.example.com")
    out = vrun(vault_home, "preflight")
    assert out["preflight"]["hermes_vault"] == {"available": True, "reason": None, "exists": True,
                                                "identifiers": ["a@example.com", "b@example.com"]}
    assert out["stores"] == {}


def test_vault_create_time_check_keeps_at_most_50_ids(vault_home, vault):
    for n in range(55):
        add_login(vault, f"user{n:02d}@example.com")
    ids = vrun(vault_home, "preflight")["preflight"]["hermes_vault"]["identifiers"]
    assert len(ids) == 50 and ids == sorted(ids) and ids[0] == "user00@example.com"


def test_vault_same_id_without_permission_is_refused_and_the_old_login_stays(vault_home, vault):
    first = pw()
    old = add_login(vault, "me@example.com", otp=OLD_KEY, password=first)
    for allow in (None, [], ["other@example.com"]):
        out = vrun(vault_home, "save", allow=allow)
        assert out["preflight"]["hermes_vault"]["reason"] == "would_overwrite"
        assert out["preflight"]["hermes_vault"]["available"] is False
        assert out["done"]["error"] == "store_unavailable" and out["stores"] == {}
    assert [m.id for m in vault.list_items()] == [old.id]
    assert vault.resolve_secret(old.id) == {"password": first, "otp_secret": OLD_KEY}


def test_vault_other_id_needs_no_permission(vault_home, vault):
    add_login(vault, "me@example.com")
    out = vrun(vault_home, "save", identifier="you@example.com")
    assert out["stores"]["hermes_vault"]["saved"] is True
    assert out["stores"]["hermes_vault"]["replaced"] is False
    assert len(vault.list_items()) == 2


def test_vault_permitted_overwrite_with_empty_key_field_keeps_the_old_key(vault_home, vault):
    add_login(vault, "me@example.com", otp=OLD_KEY)
    second = pw()
    out = vrun(vault_home, "save", allow=[" me@example.com "], password=second)
    row = out["stores"]["hermes_vault"]
    assert row["saved"] is True and row["replaced"] is True and row["otp_kept"] is True and row["has_otp"] is True
    (only,) = vault.list_items()
    assert only.id == row["item_id"]
    assert vault.resolve_secret(only.id) == {"password": second, "otp_secret": OLD_KEY}


def test_vault_kept_key_is_the_newest_old_login_with_a_key(vault_home, vault):
    add_login(vault, "me@example.com", otp=OLD_KEY)
    add_login(vault, "me@example.com", otp=NEW_KEY)
    add_login(vault, "me@example.com")  # newest, but without a key
    row = vrun(vault_home, "save", allow=["me@example.com"])["stores"]["hermes_vault"]
    assert row["otp_kept"] is True
    (only,) = vault.list_items()
    assert vault.resolve_secret(only.id)["otp_secret"] == NEW_KEY


def test_vault_permitted_overwrite_with_a_new_key_takes_the_new_key(vault_home, vault):
    add_login(vault, "me@example.com", otp=OLD_KEY)
    row = vrun(vault_home, "save", allow=["me@example.com"], otp=NEW_KEY)["stores"]["hermes_vault"]
    assert row["saved"] is True and row["otp_kept"] is False and row["has_otp"] is True
    (only,) = vault.list_items()
    assert vault.resolve_secret(only.id)["otp_secret"] == NEW_KEY


def test_vault_overwrite_of_a_login_without_a_key_keeps_none(vault_home, vault):
    add_login(vault, "me@example.com")
    row = vrun(vault_home, "save", allow=["me@example.com"])["stores"]["hermes_vault"]
    assert row["saved"] is True and row["replaced"] is True and row["otp_kept"] is False and row["has_otp"] is False


def test_vault_new_login_says_otp_kept_false(vault_home, vault):
    row = vrun(vault_home, "save")["stores"]["hermes_vault"]
    assert row["saved"] is True and row["otp_kept"] is False


def _in_process_vault(vault_home, monkeypatch):
    from agent import vault_store

    monkeypatch.setenv("HERMES_HOME", str(vault_home))
    real = vault_store.VaultStore

    class Here(real):
        def __init__(self, base_dir=None):
            super().__init__(base_dir=base_dir or vault_home / "vault")

    monkeypatch.setattr(vault_store, "VaultStore", Here)
    return Here


def test_vault_key_read_failure_is_otp_keep_failed_and_writes_nothing(vault_home, vault, monkeypatch):
    from browser_credentials.stores import hermes_vault

    first = pw()
    old = add_login(vault, "me@example.com", otp=OLD_KEY, password=first)
    here = _in_process_vault(vault_home, monkeypatch)

    def boom(self, item_id):
        raise OSError("cannot read")

    monkeypatch.setattr(here, "resolve_secret", boom)
    row = hermes_vault.save(dict(label="Example", origin=ORIGIN, identifier_type="email", identifier="me@example.com",
                                 password=pw(), otp_secret="", overwrite_identifiers=["me@example.com"]))
    assert row["saved"] is False and row["error"] == "otp_keep_failed"
    assert [m.id for m in vault.list_items()] == [old.id]
    assert vault.resolve_secret(old.id) == {"password": first, "otp_secret": OLD_KEY}


def test_vault_save_rechecks_inside_the_lock(vault_home, vault, monkeypatch):
    from browser_credentials.stores import hermes_vault

    _in_process_vault(vault_home, monkeypatch)
    request = dict(label="Example", origin=ORIGIN, identifier_type="email", identifier="me@example.com",
                   password=pw(), otp_secret="")
    assert hermes_vault.preflight(request)["available"] is True
    old = add_login(vault, "me@example.com")  # appeared between the check and the write
    row = hermes_vault.save(request)
    assert row["saved"] is False and row["error"] == "would_overwrite"
    assert [m.id for m in vault.list_items()] == [old.id]


def test_kept_key_never_leaves_the_storage_process(vault_home, vault, tmp_path):
    from test_storage_v2 import raw_run

    add_login(vault, "me@example.com", otp=OLD_KEY)
    code, stdout, stderr = raw_run(sys.executable, vault_home, vault_request("save", allow=["me@example.com"]))
    assert code == 0 and '"otp_kept": true' in stdout
    assert OLD_KEY not in stdout and OLD_KEY not in stderr
    for p in vault_home.rglob("*"):
        if p.is_file() and p.suffix in (".jsonl", ".log", ".json"):
            assert OLD_KEY not in p.read_text(errors="replace")
