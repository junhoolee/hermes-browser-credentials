"""Where each saved login may be used (docs/protocol.md 11.13): the scope file, its key and the decision.

Criterion 4-1/4-2 at the module level; the tool paths are in test_scope_login.py.
"""

from __future__ import annotations

import json
import os
import stat

import pytest

from browser_credentials import scope

SITE = "https://login.example.invalid"
LOGIN = {"handle": "vault_aaaa", "backend": "local", "kind": "login", "origin": SITE,
         "identifier": "example-user@example.invalid"}
USER = {"type": "agent", "profile": "default", "platform": "slack", "session_key": "s1", "user_id": "UEXAMPLE1"}
OTHER_USER = dict(USER, user_id="UEXAMPLE2")
CRON = dict(USER, platform="", user_id="", cron={"id": "job-1", "name": "example-job"})
CLI = {"type": "agent", "profile": "default", "platform": "", "session_key": "", "user_id": ""}


# -- the key ----------------------------------------------------------------------------------------------------------
def test_the_key_survives_an_overwrite_that_gives_a_new_handle():
    assert scope.login_key(LOGIN) == scope.login_key(dict(LOGIN, handle="vault_bbbb"))


@pytest.mark.parametrize("change", [{"origin": "https://other.example.invalid"}, {"backend": "bitwarden"},
                                    {"identifier": "example-other@example.invalid"}])
def test_the_key_differs_by_store_site_and_login_id(change):
    assert scope.login_key(LOGIN) != scope.login_key(dict(LOGIN, **change))


def test_the_key_carries_no_login_id():
    key = scope.login_key(LOGIN)
    assert "example-user" not in key and "example.invalid" not in key
    assert key.startswith("login-") and len(key) == len("login-") + 32


# -- the file ---------------------------------------------------------------------------------------------------------
def test_a_missing_file_reads_as_no_logins(hermes_root):
    assert scope.load(str(hermes_root), "default") == {"version": 1, "logins": {}}


def test_save_writes_0600_in_a_0700_folder_and_reads_back(hermes_root):
    data = {"version": 1, "logins": {scope.login_key(LOGIN): scope.new_entry(LOGIN)}}
    scope.save(str(hermes_root), "default", data)
    path = scope.path(str(hermes_root), "default")
    assert path == hermes_root / "secure-input" / "login-scopes.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert scope.load(str(hermes_root), "default") == data
    assert [p.name for p in path.parent.iterdir()] == ["login-scopes.json"]  # no temp file left


def test_a_profile_reads_its_own_file(hermes_root):
    scope.save(str(hermes_root), "worker", {"version": 1, "logins": {"login-x": scope.new_entry(LOGIN)}})
    assert scope.path(str(hermes_root), "worker") == hermes_root / "profiles" / "worker" / "secure-input" / \
        "login-scopes.json"
    assert scope.load(str(hermes_root), "default")["logins"] == {}


def test_a_new_entry_names_the_login_without_its_id(hermes_root):
    entry = scope.new_entry(LOGIN)
    assert entry["allow"] is None and entry["approval_required"] is False
    assert entry["site"] == SITE and entry["store"] == "hermes_vault"
    assert entry["identifier_masked"] == "ex***@example.invalid"
    assert "example-user" not in json.dumps(entry)


@pytest.mark.parametrize("text", ["{", "[]", '{"version": 2, "logins": {}}', '{"version": 1, "logins": []}',
                                  '{"version": 1, "logins": {"k": {"allow": "x"}}}',
                                  '{"version": 1, "logins": {"k": {"allow": [{"type": "robot"}]}}}',
                                  '{"version": 1, "logins": {"k": {"allow": [], "approval_required": "yes"}}}'])
def test_a_broken_file_raises(hermes_root, text):
    path = scope.path(str(hermes_root), "default")
    path.parent.mkdir(parents=True)
    path.write_text(text)
    with pytest.raises(scope.ScopeFileError):
        scope.load(str(hermes_root), "default")


# -- the decision -----------------------------------------------------------------------------------------------------
def entry(*allow, approval=False):
    return dict(scope.new_entry(LOGIN), allow=list(allow), approval_required=approval)


U1 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}
JOB = {"type": "cron", "name": "example-job", "id": "job-1"}


@pytest.mark.parametrize("mode, refusal", [("open", None), ("closed", "scope")])
def test_a_login_without_a_scope_follows_the_default(mode, refusal):
    assert scope.decide(None, USER, profile="default", default=mode) == refusal
    assert scope.decide(dict(scope.new_entry(LOGIN)), USER, profile="default", default=mode) == refusal


def test_the_listed_user_passes_and_another_user_is_refused():
    e = entry(U1)
    assert scope.decide(e, USER, profile="default", default="open") is None
    assert scope.decide(e, OTHER_USER, profile="default", default="open") == "scope"


def test_the_user_must_match_on_the_platform_too():
    assert scope.decide(entry(U1), dict(USER, platform="discord"), profile="default", default="open") == "scope"


def test_a_cron_job_matches_by_id_when_the_scope_has_one():
    assert scope.decide(entry(JOB), CRON, profile="default", default="open") is None
    renamed = dict(CRON, cron={"id": "job-1", "name": "example-renamed"})
    assert scope.decide(entry(JOB), renamed, profile="default", default="open") is None
    other = dict(CRON, cron={"id": "job-2", "name": "example-job"})
    assert scope.decide(entry(JOB), other, profile="default", default="open") == "scope"


def test_a_cron_job_matches_by_name_when_the_scope_has_no_id():
    by_name = {"type": "cron", "name": "example-job"}
    assert scope.decide(entry(by_name), CRON, profile="default", default="open") is None
    assert scope.decide(entry(by_name), dict(CRON, cron={"id": "job-9", "name": "x"}), profile="default",
                        default="open") == "scope"


def test_a_cron_job_is_not_a_user_even_with_a_user_id_in_its_context():
    assert scope.decide(entry(U1), dict(CRON, platform="slack", user_id="UEXAMPLE1"), profile="default",
                        default="open") == "scope"


def test_a_caller_with_neither_user_nor_job_is_refused_on_a_scoped_login():
    assert scope.decide(entry(U1), CLI, profile="default", default="open") == "scope"


def test_another_profile_is_refused_even_when_listed():
    assert scope.decide(entry(U1), dict(USER, profile="worker"), profile="default", default="open") == "scope"
    assert scope.decide(None, dict(USER, profile="worker"), profile="default", default="open") == "scope"


def test_an_empty_allow_list_refuses_everyone():
    assert scope.decide(entry(), USER, profile="default", default="open") == "scope"


@pytest.mark.parametrize("value, mode", [(None, "open"), ("open", "open"), ("closed", "closed"), ("OPEN", "closed"),
                                         ("", "closed"), (True, "closed"), (["open"], "closed")])
def test_default_mode(value, mode, caplog):
    assert scope.default_mode(value) == mode
    if value not in (None, "open", "closed"):
        assert "login_scope_default" in caplog.text
