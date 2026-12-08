"""Two logins on the same site: the candidates a caller gets are only the logins it may use (docs/protocol.md 11.13).
A caller outside a login's places never learns that login's handle or masked id from the tool result."""

from __future__ import annotations

import json

import pytest

from browser_credentials import scope, usage
from test_login_flow_plugin import SITE, hermes_page, login_svc  # noqa: F401 - fixture
from test_scope_login import chat  # noqa: F401 - fixture

U1 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}
U9 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE9"}


def two_logins(canary):
    from agent.vault_store import get_vault_store
    store = get_vault_store()
    a = store.add_item("login", "example-a", {"identifier_type": "email", "identifier": "alpha-user@example.invalid",
                                              "password": canary}, origin=SITE)
    b = store.add_item("login", "example-b", {"identifier_type": "email", "identifier": "bravo-user@example.invalid",
                                              "password": canary + "-b"}, origin=SITE)
    return a, b


def scope_of(svc, scopes: dict):
    """``scopes``: {meta: allow list or None (no places written)}."""
    logins = {}
    for meta, allow in scopes.items():
        item = {"backend": "local", "origin": meta.origin, "identifier": meta.identifier}
        logins[scope.login_key(item)] = dict(scope.new_entry(item), allow=allow)
    scope.save(svc.hermes_root(), "default", {"version": 1, "logins": logins})


def test_one_login_in_scope_is_used_and_the_other_is_never_shown(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    a, b = two_logins(canary)
    svc, ctx = login_svc(page, clock)
    scope_of(svc, {a: [U9], b: [U1]})
    raw = svc.tool_login({"site": SITE}, task_id="task-x")
    out = json.loads(raw)
    assert out["outcome"] == "submitted"  # b was filled and sent; its code screen (no key saved) is the agent's
    assert a.id not in raw and "al***" not in raw
    fills = [args.get("handle") for _n, args, _kw in ctx.dispatched if args.get("action") == "fill"]
    assert fills == [b.id]


def test_two_logins_out_of_scope_refuse_once_without_candidates(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    a, b = two_logins(canary)
    svc, ctx = login_svc(page, clock)
    scope_of(svc, {a: [U9], b: [U9]})
    raw = svc.tool_login({"site": SITE}, task_id="task-x")
    out = json.loads(raw)
    assert out["outcome"] == "refused" and out["reason"] == "scope" and "candidates" not in out
    assert a.id not in raw and b.id not in raw and "***" not in raw
    lines = usage.read_uses(svc.hermes_root(), "default")
    assert len(lines) == 1 and len(ctx.posts) == 1
    d = lines[0]["detail"]
    assert d["handle"] is None and d["identifier_masked"] is None
    assert lines[0]["storage"]["origin"] == SITE


def test_two_logins_in_scope_are_both_candidates(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    a, b = two_logins(canary)
    svc, ctx = login_svc(page, clock)
    scope_of(svc, {a: [U1], b: [U1]})
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["outcome"] == "ambiguous"
    assert {c["handle"] for c in out["candidates"]} == {a.id, b.id}


@pytest.mark.parametrize("mode, expect", [("open", "ambiguous"), ("closed", "submitted")])
def test_a_login_with_no_places_follows_the_default_among_the_candidates(hermes_page, chat, canary, mode, expect):
    page, writes, clock = hermes_page
    a, b = two_logins(canary)
    svc, ctx = login_svc(page, clock)
    svc._settings = lambda k, d: mode if k == "login_scope_default" else d
    scope_of(svc, {a: None, b: [U1]})
    raw = svc.tool_login({"site": SITE}, task_id="task-x")
    assert json.loads(raw)["outcome"] == expect  # closed: b alone, filled and sent
    if mode == "closed":
        assert a.id not in raw
        assert [x.get("handle") for _n, x, _k in ctx.dispatched if x.get("action") == "fill"] == [b.id]


def test_a_login_with_no_places_alone_and_closed_is_refused(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    a, b = two_logins(canary)
    svc, ctx = login_svc(page, clock)
    svc._settings = lambda k, d: "closed" if k == "login_scope_default" else d
    scope_of(svc, {a: None, b: [U9]})
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["outcome"] == "refused" and "candidates" not in out
