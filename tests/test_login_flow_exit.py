"""The two places later work attaches to: ``authorize`` (before any value) and the one exit (every end).

Also the call's time limit (``login_timeout_seconds``): past it the fields are cleared and the end is ``timeout``.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from helpers.fake_login_page import FakeClock, FakePage, FakeVault, Screen, item
from secure_input import login_flow
from test_login_flow import SITE, FakeSvc, code_screens, one_screen

SOURCE = Path(login_flow.__file__)


@pytest.fixture
def exits(monkeypatch):
    seen: list = []
    monkeypatch.setattr(login_flow, "EXIT_HOOKS", [seen.append])
    return seen


def make(screens, start, items, settings=None):
    clock = FakeClock()
    page = FakePage(screens, start, clock)
    vault = FakeVault(page, items)
    flow = login_flow.LoginFlow(FakeSvc(settings), page=page, vault=vault, clock=clock, sleep=clock.sleep)
    return flow, page, vault, clock


@pytest.mark.parametrize("reason", ["scope", "approval_denied", "approval_timeout", "store_disabled", "config_error"])
def test_refusal_from_authorize_releases_nothing(monkeypatch, exits, reason):
    calls = []
    monkeypatch.setattr(login_flow, "authorize", lambda login, requester, gate=None: calls.append((login, requester)) or reason)
    flow, page, vault, _ = make(code_screens(), "login", [item("v1", SITE, otp=True)])
    out = json.loads(flow.run({"handle": "v1"}))
    assert out == {"success": False, "outcome": "refused", "reason": reason, "final_url": SITE + "/login"}
    assert vault.fills == [] and vault.codes == [] and page.typed == []
    assert calls[0][0]["handle"] == "v1" and calls[0][1]["type"] == "agent"
    assert len(exits) == 1 and exits[0]["outcome"] == "refused" and exits[0]["reason"] == reason


def test_authorize_allows_by_default():
    assert login_flow.authorize({"handle": "v1"}, {"type": "agent"}) is None


def test_every_end_passes_the_exit_once(exits):
    cases = [
        (one_screen(), "login", [item("v1", SITE)], {"handle": "v1"}, "ok"),
        (one_screen(), "login", [], {"handle": "v1"}, "no_login"),
        (one_screen(), "login", [item("v1", SITE), item("v2", SITE)], {"site": SITE}, "ambiguous"),
        (code_screens(), "login", [item("v1", SITE)], {"handle": "v1"}, "needs_human"),
        ({"x": Screen("https://evil.example.invalid/", {"pw"})}, "x", [item("v1", SITE)], {"handle": "v1"},
         "origin_mismatch"),
        ({"x": Screen(SITE + "/", {"iframe"})}, "x", [item("v1", SITE)], {"handle": "v1"}, "no_field"),
    ]
    for screens, start, items, args, want in cases:
        exits.clear()
        flow, *_ = make(screens, start, items)
        assert json.loads(flow.run(args))["outcome"] == want
        assert [e["outcome"] for e in exits] == [want]


def test_exit_record_has_the_masked_id_and_the_caller_but_no_values(exits):
    flow, *_ = make(one_screen(), "login", [item("v1", SITE)])
    flow.run({"handle": "v1"})
    rec = exits[0]
    assert rec["handle"] == "v1" and rec["identifier_masked"] == "ex***@example.invalid"
    assert rec["requester"]["type"] == "agent" and rec["site"] == SITE
    assert "example-user" not in json.dumps(rec) and "FAKE-PW" not in json.dumps(rec)


def test_an_error_inside_the_flow_ends_needs_human_unknown_through_the_exit_and_clears(exits):
    flow, page, vault, _ = make(one_screen(), "login", [item("v1", SITE)])
    page.broken = "type_identifier"
    out = json.loads(flow.run({"handle": "v1"}))
    assert out["outcome"] == "needs_human" and out["human_check"] == "unknown"
    assert [e["outcome"] for e in exits] == ["needs_human"] and page.cleared == 1


def test_a_failing_exit_hook_does_not_change_the_result(monkeypatch):
    def boom(_rec):
        raise RuntimeError("x")
    monkeypatch.setattr(login_flow, "EXIT_HOOKS", [boom])
    flow, *_ = make(one_screen(), "login", [item("v1", SITE)])
    assert json.loads(flow.run({"handle": "v1"}))["outcome"] == "ok"


def test_neither_site_nor_handle_is_no_login(exits):
    flow, page, vault, _ = make(one_screen(), "login", [item("v1", SITE)])
    assert json.loads(flow.run({}))["outcome"] == "no_login"
    assert vault.fills == [] and len(exits) == 1


# -- clearing the fields at the exit (criterion 2-3) -------------------------------------------------------------------
def rejected_screens():
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="bad"),
            "bad": Screen(SITE + "/login", {"id_field", "pw", "error"}, keeps_secret=True)}


def test_clearing_once_on_a_failed_end_records_fields_cleared_true(exits):
    flow, page, *_ = make(rejected_screens(), "login", [item("v1", SITE)])
    assert json.loads(flow.run({"handle": "v1"}))["outcome"] == "rejected"
    assert page.cleared == 1 and exits[0]["fields_cleared"] is True


@pytest.mark.parametrize("first", [False, "raise"])
def test_a_first_clear_that_fails_is_tried_once_more(exits, first):
    flow, page, *_ = make(rejected_screens(), "login", [item("v1", SITE)])
    page.clear_answers = [first, True]
    out = json.loads(flow.run({"handle": "v1"}))
    assert page.cleared == 2 and page.state()["secret_empty"]
    assert exits[0]["fields_cleared"] is True
    assert set(out) == {"success", "outcome", "final_url"}  # the tool result gets no new field


@pytest.mark.parametrize("answers", [[False, False], ["raise", "raise"], [False, "raise"]])
def test_fields_that_stay_filled_leave_one_warning_and_fields_cleared_false(exits, caplog, answers):
    flow, page, *_ = make(rejected_screens(), "login", [item("v1", SITE)])
    page.clear_answers = list(answers)
    with caplog.at_level("WARNING", logger="secure_input"):
        out = json.loads(flow.run({"handle": "v1"}))
    assert page.cleared == 2 and exits[0]["fields_cleared"] is False
    assert set(out) == {"success", "outcome", "final_url"} and out["outcome"] == "rejected"
    stays = [r for r in caplog.records if "still filled" in r.getMessage()]
    assert len(stays) == 1 and "FAKE-PW" not in caplog.text


def test_a_success_does_not_clear_and_records_fields_cleared_none(exits):
    flow, page, *_ = make(one_screen(), "login", [item("v1", SITE)])
    assert json.loads(flow.run({"handle": "v1"}))["outcome"] == "ok"
    assert page.cleared == 0 and exits[0]["fields_cleared"] is None


def test_run_is_the_only_function_that_returns_the_result_and_returns_only_through_exit():
    tree = ast.parse(SOURCE.read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "LoginFlow")
    run = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "run")
    returns = [n for n in ast.walk(run) if isinstance(n, ast.Return)]
    assert len(returns) == 1
    call = returns[0].value
    assert isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "_exit"
    # Inside LoginFlow only _exit returns a JSON text; every other method returns an Outcome, a signature or a state.
    exit_fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_exit")
    inside_exit = {id(n) for n in ast.walk(exit_fn)}

    def returns_json(ret: ast.Return) -> bool:
        return any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "dumps"
                   and getattr(c.func.value, "id", "") == "json" for c in ast.walk(ret))

    json_returns = [n for n in ast.walk(cls) if isinstance(n, ast.Return) and returns_json(n)]
    assert json_returns and all(id(n) in inside_exit for n in json_returns)


# -- time limit ------------------------------------------------------------------------------------------------------
def stuck_after_password():
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="spin"),
            "spin": Screen(SITE + "/login", {"busy"})}


@pytest.mark.parametrize("limit", [20, 90, 300])
def test_past_the_time_limit_the_end_is_timeout_and_the_fields_are_cleared(exits, limit):
    settings = {"login_timeout_seconds": limit} if limit != 90 else None
    flow, page, vault, clock = make(stuck_after_password(), "login", [item("v1", SITE)], settings)
    start = clock.now
    out = json.loads(flow.run({"handle": "v1"}))
    assert out == {"success": False, "outcome": "timeout", "final_url": SITE + "/login"}
    assert vault.fills == ["v1"] and page.cleared == 1 and page.state()["secret_empty"]
    assert limit <= clock.now - start <= limit + login_flow.STEP_WAIT_S
    assert [e["outcome"] for e in exits] == ["timeout"]


def test_a_wrong_time_limit_setting_uses_90_seconds():
    flow, page, vault, clock = make(stuck_after_password(), "login", [item("v1", SITE)],
                                    {"login_timeout_seconds": 5})
    start = clock.now
    assert json.loads(flow.run({"handle": "v1"}))["outcome"] == "timeout"
    assert 90 <= clock.now - start <= 90 + login_flow.STEP_WAIT_S


def test_id_screen_that_never_shows_a_password_field_times_out_or_ends_no_field():
    screens = {"id": Screen(SITE + "/login", {"id_field"}, on_next=None)}
    flow, page, vault, clock = make(screens, "id", [item("v1", SITE)], {"login_timeout_seconds": 20})
    out = json.loads(flow.run({"handle": "v1"}))
    assert out["outcome"] in ("timeout", "no_field") and vault.fills == [] and page.cleared == 1
