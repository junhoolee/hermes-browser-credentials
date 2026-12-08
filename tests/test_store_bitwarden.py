"""The ``bitwarden`` store of login requests (contract 6-1 card 3): ``stores.bitwarden.preflight`` and ``save``.

``save`` runs in this process against the fake ``bw`` of ``helpers.fake_bw`` (first on ``PATH``, its data in a
temporary ``BITWARDENCLI_APPDATA_DIR``). No test calls the real ``bw`` or reads its data folder.
"""

from __future__ import annotations

import base64
import json
import time

import pytest

from helpers.fake_bw import login_item, make_fake_bw
from browser_credentials import config
from browser_credentials.stores import base

ORIGIN = "https://login.example.invalid"
SESSION = "browser-credentials-test-session-" + "5e55" * 8
PASSWORD = "browser-credentials-test-password-" + "a1" * 8
OTP = "JBSWY3DPEHPK3PXP"
USER = "browser-credentials-test-user@example.invalid"


class BwWorld:
    """One test's fake Bitwarden: the fake ``bw`` first on ``PATH``, its data folder, an unlocked session."""

    def __init__(self, tmp_path, monkeypatch):
        self.fake = make_fake_bw(tmp_path / "fake-bw", tmp_path / "bw-appdata", password="unused")
        monkeypatch.setenv("PATH", f"{self.fake.folder}:/usr/bin:/bin")
        monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(self.fake.appdata))
        self.fake.unlock_with(SESSION)

    def secrets(self) -> tuple:
        return (SESSION, PASSWORD, OTP)

    def leaks_in_args(self) -> int:
        """How many times a fake value appears in the arguments of every ``bw`` call."""
        return sum(arg.count(s) for c in self.fake.calls() for arg in c["argv"] for s in self.secrets())


@pytest.fixture
def bw(tmp_path, monkeypatch):
    return BwWorld(tmp_path, monkeypatch)


def save_req(**over) -> dict:
    req = {"origin": ORIGIN, "label": "browser-credentials-test-login", "identifier_type": "email",
           "identifier": USER, "password": PASSWORD, "otp_secret": OTP, "overwrite": False, "session": SESSION,
           "deadline": time.monotonic() + config.STORE_TIMEOUT_S["bitwarden"]}
    req.update(over)
    return req


def run_save(**over) -> dict:
    from browser_credentials.stores import bitwarden
    return bitwarden.save(save_req(**over))


def writes(bw) -> list:
    return [c["argv"] for c in bw.fake.calls() if c["argv"] and c["argv"][0] in ("create", "edit")]


# --- constants -----------------------------------------------------------------------------------------------

def test_bitwarden_store_constants():
    assert config.STORE_NAMES == ("env", "hermes_vault", "aside_vault", "bitwarden", "keychain")
    assert config.KIND_STORES["login"] == ("hermes_vault", "aside_vault", "bitwarden")
    assert config.OPTIONAL_STORES == ("aside_vault", "bitwarden")
    assert config.STORE_TIMEOUT_S["bitwarden"] == 90.0
    assert config.KIND_DEFAULT_STORES["login"] == ("hermes_vault",)
    assert base.ROW_FIELDS["bitwarden"] == ("origin", "item_id", "has_otp", "otp_kept", "sync")
    from browser_credentials.stores import bitwarden
    assert bitwarden.BW_CALL_TIMEOUT_S == 30.0 and bitwarden.WRITE_MARGIN_S == 35.0


def test_store_request_gives_the_session_and_values_only_to_a_save():
    from browser_credentials.storage import store_request
    req = {"phase": "save", "kind": "login", "stores": ["bitwarden"], "label": "L", "origin": ORIGIN,
           "identifier_type": "email", "identifier": "i", "password": "p", "otp_secret": "o",
           "bitwarden_session": SESSION, "env_var": "NOPE",
           "overwrite": {"env": False, "keychain": False, "login_identifiers": [], "bitwarden": True}}
    before = time.monotonic()
    got = store_request("bitwarden", req)
    deadline = got.pop("deadline")
    assert before + 90.0 <= deadline <= time.monotonic() + 90.0
    assert got == {"label": "L", "origin": ORIGIN, "identifier_type": "email", "identifier": "i", "password": "p",
                   "otp_secret": "o", "overwrite": True, "session": SESSION}
    assert store_request("bitwarden", dict(req, phase="preflight")) == {"label": "L", "origin": ORIGIN}
    assert store_request("bitwarden", dict(req, overwrite={"bitwarden": "yes"}))["overwrite"] is False


# --- save: add -----------------------------------------------------------------------------------------------

def test_bitwarden_create_item_value_only_on_stdin(bw):
    row = run_save()
    assert row["saved"] is True and row["replaced"] is False and row["error"] is None
    assert row["item_id"] == "bw:browser-credentials-test-1"
    assert row["has_otp"] is True and row["otp_kept"] is False and row["sync"] == "ok"
    (item,) = bw.fake.items()
    assert item["type"] == 1 and item["name"] == "browser-credentials-test-login"
    assert item["login"] == {"uris": [{"match": None, "uri": ORIGIN}], "username": USER, "password": PASSWORD,
                             "totp": OTP}
    assert {k: item[k] for k in ("organizationId", "collectionIds", "folderId", "notes", "favorite", "fields",
                                 "reprompt")} == {"organizationId": None, "collectionIds": None, "folderId": None,
                                                  "notes": None, "favorite": False, "fields": [], "reprompt": 0}
    assert writes(bw) == [["create", "item", "--nointeraction"]]
    create = next(c for c in bw.fake.calls() if c["argv"][0] == "create")
    assert create["stdin_len"] > 0 and "BW_SESSION" in create["env"]
    assert bw.leaks_in_args() == 0
    assert "encode" not in bw.fake.commands()
    assert [c["argv"][0] for c in bw.fake.calls()] == ["status", "sync", "list", "create", "sync"]


def test_a_new_login_without_otp_has_no_key(bw):
    row = run_save(otp_secret="")
    assert row["saved"] is True and row["has_otp"] is False and row["otp_kept"] is False
    assert bw.fake.items()[0]["login"]["totp"] is None


def test_another_login_id_on_the_same_site_is_a_new_item(bw):
    bw.fake.add_item(login_item("other", ORIGIN, "someone-else@example.invalid", "old"))
    row = run_save()
    assert row["saved"] is True and row["replaced"] is False and row["item_id"] == "bw:browser-credentials-test-2"
    assert len(bw.fake.items()) == 2


def test_a_never_match_address_is_not_the_same_login(bw):
    item = login_item("never", ORIGIN, USER, "old")
    item["login"]["uris"] = [{"match": 5, "uri": ORIGIN}]
    bw.fake.add_item(item)
    assert run_save()["replaced"] is False and len(bw.fake.items()) == 2


def test_the_same_login_is_found_by_its_normalized_address_and_trimmed_id(bw):
    item = login_item("same", ORIGIN.upper() + ":443/login?x=1", "  " + USER + " ", "old")
    old_id = bw.fake.add_item(item)
    row = run_save(overwrite=True)
    assert row["saved"] is True and row["replaced"] is True and row["item_id"] == f"bw:{old_id}"


# --- save: edit ----------------------------------------------------------------------------------------------

def test_bitwarden_edit_keeps_other_fields(bw):
    old = login_item("keep-name", ORIGIN, USER, "old-password", totp="OLDKEYOLDKEYOLDK", notes="keep-notes",
                     favorite=True, folderId="browser-credentials-test-folder",
                     fields=[{"name": "keep", "value": "field", "type": 0}])
    old["login"]["uris"].append({"match": 1, "uri": "https://other.example.invalid"})
    old_id = bw.fake.add_item(old)
    row = run_save(overwrite=True)
    assert row["saved"] is True and row["replaced"] is True and row["item_id"] == f"bw:{old_id}"
    assert row["otp_kept"] is False and row["has_otp"] is True and row["sync"] == "ok"
    (item,) = bw.fake.items()
    assert item["login"]["password"] == PASSWORD and item["login"]["totp"] == OTP
    for key in ("name", "notes", "favorite", "folderId", "fields", "type"):
        assert item[key] == old[key]
    assert item["login"]["uris"] == old["login"]["uris"] and item["login"]["username"] == old["login"]["username"]
    assert writes(bw) == [["edit", "item", old_id, "--nointeraction"]]
    assert bw.leaks_in_args() == 0


def test_bitwarden_empty_otp_keeps_old_key(bw):
    old_id = bw.fake.add_item(login_item("k", ORIGIN, USER, "old-password", totp="OLDKEYOLDKEYOLDK"))
    row = run_save(overwrite=True, otp_secret="")
    assert row["saved"] is True and row["replaced"] is True and row["item_id"] == f"bw:{old_id}"
    assert row["otp_kept"] is True and row["has_otp"] is True
    assert bw.fake.items()[0]["login"]["totp"] == "OLDKEYOLDKEYOLDK"
    assert bw.fake.items()[0]["login"]["password"] == PASSWORD


def test_bitwarden_same_id_without_overwrite_is_exists(bw):
    bw.fake.add_item(login_item("k", ORIGIN, USER, "old-password"))
    before = bw.fake.items()
    row = run_save(overwrite=False)
    assert row["saved"] is False and row["error"] == "exists" and row["item_id"] is None
    assert writes(bw) == [] and bw.fake.items() == before


def test_bitwarden_two_same_ids_is_ambiguous(bw):
    bw.fake.add_item(login_item("a", ORIGIN, USER, "old-1"))
    bw.fake.add_item(login_item("b", ORIGIN + "/other", USER, "old-2"))
    before = bw.fake.items()
    row = run_save(overwrite=True)
    assert row["saved"] is False and row["error"] == "ambiguous"
    assert writes(bw) == [] and bw.fake.items() == before


# --- save: stops before writing ----------------------------------------------------------------------------

def test_bitwarden_locked_at_save_is_bitwarden_locked(bw):
    row = run_save(session="browser-credentials-test-wrong-session")
    assert row["saved"] is False and row["error"] == "bitwarden_locked"
    assert bw.fake.commands() == ["status"] and bw.fake.items() == []


def test_no_session_at_save_is_bitwarden_locked_without_any_call(bw):
    row = run_save(session=None)
    assert row["saved"] is False and row["error"] == "bitwarden_locked" and bw.fake.calls() == []


def test_bitwarden_sync_failure_writes_nothing(bw):
    bw.fake.set_sync_fail()
    row = run_save()
    assert row["saved"] is False and row["error"] == "bitwarden_unreachable"
    assert bw.fake.commands() == ["status", "sync"] and bw.fake.items() == []


def test_bitwarden_deadline_before_write(bw):
    row = run_save(deadline=time.monotonic() + 34.0)
    assert row["saved"] is False and row["error"] == "deadline"
    assert writes(bw) == [] and bw.fake.items() == []


def test_a_failed_write_says_bw_failed_without_its_text(bw, monkeypatch):
    from browser_credentials.stores import bitwarden
    real = bitwarden._bw_call

    def failing(bw_bin, args, env, *, stdin=None, timeout):
        if args[0] == "create":
            args = ["create", "item", "not-base64"]  # the fake refuses an argument after "item"
        return real(bw_bin, args, env, stdin=stdin, timeout=timeout)
    monkeypatch.setattr(bitwarden, "_bw_call", failing)
    row = run_save()
    assert row["saved"] is False and row["error"] == "bw_failed" and bw.fake.items() == []


def test_a_write_past_its_limit_is_bw_timeout(bw, monkeypatch):
    import subprocess
    from browser_credentials.stores import bitwarden
    real = bitwarden._bw_call

    def slow(bw_bin, args, env, *, stdin=None, timeout):
        if args[0] == "create":
            raise subprocess.TimeoutExpired(args, timeout)
        return real(bw_bin, args, env, stdin=stdin, timeout=timeout)
    monkeypatch.setattr(bitwarden, "_bw_call", slow)
    row = run_save()
    assert row["saved"] is None and row["error"] == "bw_timeout"


def test_an_answer_without_an_id_is_unreadable_result(bw, monkeypatch):
    from browser_credentials.stores import bitwarden
    real = bitwarden._bw_call

    def no_id(bw_bin, args, env, *, stdin=None, timeout):
        got = real(bw_bin, args, env, stdin=stdin, timeout=timeout)
        return (got[0], b"{}") if args[0] == "create" else got
    monkeypatch.setattr(bitwarden, "_bw_call", no_id)
    row = run_save()
    assert row["saved"] is None and row["error"] == "unreadable_result"


def test_a_second_sync_failure_is_not_a_save_failure(bw, monkeypatch):
    from browser_credentials.stores import bitwarden
    real = bitwarden._bw_call
    seen = []

    def second_sync_fails(bw_bin, args, env, *, stdin=None, timeout):
        if args[0] == "sync":
            seen.append(1)
            if len(seen) == 2:
                return 1, b""
        return real(bw_bin, args, env, stdin=stdin, timeout=timeout)
    monkeypatch.setattr(bitwarden, "_bw_call", second_sync_fails)
    row = run_save()
    assert row["saved"] is True and row["sync"] == "failed"


def test_no_bw_is_bw_not_found(bw, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    row = run_save()
    assert row["saved"] is False and row["error"] == "bw_not_found"


def test_save_never_raises(bw, monkeypatch):
    from browser_credentials.stores import bitwarden

    def boom(*a, **kw):
        raise RuntimeError("x")
    monkeypatch.setattr(bitwarden, "_bw_call", boom)
    row = run_save()
    assert row["saved"] is None and row["error"] == "internal_error"


def test_the_item_json_goes_base64_encoded(bw, monkeypatch):
    from browser_credentials.stores import bitwarden
    real = bitwarden._bw_call
    sent = []

    def spy(bw_bin, args, env, *, stdin=None, timeout):
        if stdin is not None:
            sent.append(stdin)
        return real(bw_bin, args, env, stdin=stdin, timeout=timeout)
    monkeypatch.setattr(bitwarden, "_bw_call", spy)
    run_save()
    (raw,) = sent
    assert json.loads(base64.b64decode(raw))["login"]["password"] == PASSWORD


# --- preflight -----------------------------------------------------------------------------------------------

def test_preflight_is_available_with_bw_and_writes_nothing(bw):
    from browser_credentials.stores import bitwarden
    assert bitwarden.preflight({"origin": ORIGIN, "label": "L"}) == {"available": True, "reason": None,
                                                                    "exists": None}
    assert bw.fake.calls() == []


def test_preflight_without_bw_is_bw_not_found(bw, monkeypatch):
    from browser_credentials.stores import bitwarden
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert bitwarden.preflight({"origin": ORIGIN})["reason"] == "bw_not_found"
