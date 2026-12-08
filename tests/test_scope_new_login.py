"""A login newly saved through the plugin's page gets the requesting conversation's user as its first place
(docs/protocol.md 11.13). An overwrite keeps what was there."""

from __future__ import annotations

from types import SimpleNamespace

from browser_credentials import scope
from browser_credentials.launcher import Outcome
from test_scope_command import add_login, changes, entries, item_of, make

REQ = {"type": "agent", "profile": "default", "platform": "slack", "session_key": "s", "user_id": "UEXAMPLE1"}


def saved(meta, *, replaced=False, profile="default", store="hermes_vault"):
    return Outcome("saved", {"target_profile": profile, "stores": [
        {"store": store, "saved": True, "replaced": replaced, "item_id": meta.id, "origin": meta.origin}],
        "storage": {"type": "vault", "origin": meta.origin, "item_id": meta.id}})


def spec(requester=REQ, kind="login", profile="default"):
    return SimpleNamespace(kind=kind, requester=dict(requester), target_profile=profile)


def test_a_new_login_gets_the_requesting_user():
    svc = make()
    meta = add_login()
    scope.on_saved(svc, spec(), saved(meta))
    entry = entries(svc)[scope.login_key(item_of(meta))]
    assert entry["allow"] == [{"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}]
    assert entry["approval_required"] is False
    assert [c["detail"]["change"] for c in changes(svc)] == ["initial"]


def test_an_overwrite_keeps_the_places_that_were_there():
    svc = make()
    old = add_login()
    run_places = [{"type": "cron", "name": "example-job"}]
    key = scope.login_key(item_of(old))
    scope.save(svc.hermes_root(), "default", {"version": 1, "logins": {
        key: dict(scope.new_entry(item_of(old)), allow=run_places)}})
    new = add_login()
    scope.on_saved(svc, spec(dict(REQ, user_id="UEXAMPLE2")), saved(new, replaced=True))
    assert entries(svc)[key]["allow"] == run_places and changes(svc) == []


def test_an_existing_entry_is_not_changed_even_without_the_replaced_flag():
    svc = make()
    meta = add_login()
    key = scope.login_key(item_of(meta))
    scope.save(svc.hermes_root(), "default", {"version": 1, "logins": {key: scope.new_entry(item_of(meta))}})
    scope.on_saved(svc, spec(), saved(meta))
    assert entries(svc)[key]["allow"] is None


def test_no_user_id_no_first_place():
    svc = make()
    meta = add_login()
    scope.on_saved(svc, spec(dict(REQ, user_id="")), saved(meta))
    assert entries(svc) == {}


def test_other_kinds_stores_and_profiles_are_left_alone():
    svc = make()
    meta = add_login()
    scope.on_saved(svc, spec(kind="api_key"), saved(meta))
    scope.on_saved(svc, spec(), saved(meta, store="aside_vault"))
    scope.on_saved(svc, spec(profile="worker"), saved(meta, profile="worker"))
    scope.on_saved(svc, spec(), Outcome("expired", {}))
    assert entries(svc) == {}


def test_a_broken_scope_file_is_left_alone():
    svc = make()
    meta = add_login()
    file = scope.path(svc.hermes_root(), "default")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{ broken")
    scope.on_saved(svc, spec(), saved(meta))
    assert file.read_text() == "{ broken"


def test_finish_hands_every_outcome_to_on_saved(monkeypatch):
    svc = make()
    seen = []
    monkeypatch.setattr(scope, "on_saved", lambda s, sp, out: seen.append((sp, out.status)))
    handle = SimpleNamespace(request_id="r1", spec=spec())
    notifier = SimpleNamespace(update=lambda ref, text: None)
    card = SimpleNamespace()
    monkeypatch.setattr("browser_credentials.plugin.result_text", lambda card, status, meta: "")
    svc.finish(handle, notifier, None, card, Outcome("saved", {}))
    assert seen == [(handle.spec, "saved")]
