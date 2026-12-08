"""Criterion 4-3: a login marked "approval needed" asks a person before any value is released, through a fake approval
surface (``BrowserCredentials(approver=...)``) or Hermes' own one. One approval covers one login; a listed scheduled job
passes without asking; three minutes without an answer refuse."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from helpers.fake_login_page import FakeClock
from browser_credentials import otp_flow, scope, usage
from test_login_flow_plugin import SITE, hermes_page, saved_login  # noqa: F401 - fixture
from test_plugin import FakeCtx
from test_scope_login import chat, write_scope  # noqa: F401 - fixture
from browser_credentials.plugin import BrowserCredentials

U1 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}
JOB = {"type": "cron", "name": "example-job", "id": "job-1"}


class Surface:
    """A fake approval surface: answers in order, records what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list = []

    def __call__(self, message, description, timeout_s):
        self.asked.append((message, description, timeout_s))
        return self.answers.pop(0)


def svc_for(page, clock, surface, settings=None):
    ctx = FakeCtx("default")
    settings = dict(settings or {})
    svc = BrowserCredentials(ctx, settings=lambda k, d: settings.get(k, d), login_page=lambda _c, _t: page,
                      approver=surface)
    svc.login_clock = (clock, clock.sleep)
    return svc, ctx


def fills(ctx):
    return [a.get("action") for _n, a, _k in ctx.dispatched if a.get("action") in ("fill", "enter_code")]


@pytest.mark.parametrize("answer, reason", [("decline", "approval_denied"), ("timeout", "approval_timeout")])
def test_no_approval_releases_nothing(hermes_page, chat, canary, answer, reason):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    surface = Surface(answer)
    svc, ctx = svc_for(page, clock, surface)
    write_scope(svc, meta, U1, approval=True)
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["outcome"] == "refused" and out["reason"] == reason
    assert fills(ctx) == [] and writes == []
    lines = usage.read_uses(svc.hermes_root(), "default")
    assert [(x["detail"]["outcome"], x["detail"]["reason"]) for x in lines] == [("refused", reason)]
    assert len(ctx.posts) == 1


def test_an_approval_lets_the_login_go_on_and_says_only_the_site_and_masked_id(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    surface = Surface("accept")
    svc, ctx = svc_for(page, clock, surface)
    write_scope(svc, meta, U1, approval=True)
    assert json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))["success"] is True
    assert fills(ctx) == ["fill", "enter_code"]
    (message, description, timeout_s), = surface.asked
    assert timeout_s == 180
    assert "`login.example.invalid`" in message and "`ex***@example.invalid`" in message
    assert "example-user" not in message + description and canary not in message + description
    assert meta.id not in message + description


def test_the_login_time_limit_starts_after_the_approval(hermes_page, chat, canary):
    """A person may take up to 3 minutes; the login's own limit (90 s by default) is not eaten by that wait."""
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")

    def slow(message, description, timeout_s):
        clock.now += 170
        return "accept"
    svc, ctx = svc_for(page, clock, slow)
    write_scope(svc, meta, U1, approval=True)
    assert json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))["success"] is True


def test_one_approval_covers_one_login(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    surface = Surface("accept", "decline")
    svc, ctx = svc_for(page, clock, surface)
    write_scope(svc, meta, U1, approval=True)
    svc.tool_login({"site": SITE}, task_id="task-x")
    page.name = "login"
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert len(surface.asked) == 2
    assert out["reason"] == "approval_denied"


def test_a_listed_job_passes_without_asking(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    surface = Surface()
    svc, ctx = svc_for(page, clock, surface)
    write_scope(svc, meta, U1, JOB, approval=True)
    chat.setenv("HERMES_SESSION_USER_ID", "")
    ctx.current_cron_execution = lambda: SimpleNamespace(job_id="job-1", job_name="example-job")
    assert json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))["success"] is True
    assert surface.asked == []


def test_an_unlisted_job_on_an_open_login_has_nobody_to_ask(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    surface = Surface("accept")
    svc, ctx = svc_for(page, clock, surface)
    item = {"backend": "local", "origin": meta.origin, "identifier": meta.identifier}
    scope.save(svc.hermes_root(), "default", {"version": 1, "logins": {
        scope.login_key(item): dict(scope.new_entry(item), approval_required=True)}})
    chat.setenv("HERMES_SESSION_USER_ID", "")
    ctx.current_cron_execution = lambda: SimpleNamespace(job_id="job-2", job_name="example-other-job")
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["reason"] == "approval_denied" and surface.asked == [] and fills(ctx) == []


def test_hermes_own_surface_with_nobody_to_answer_refuses(hermes_page, chat, canary):
    """No fake surface: Hermes' request_elicitation_consent in a scheduled run declines at once."""
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    svc, ctx = svc_for(page, clock, None)
    write_scope(svc, meta, U1, approval=True)
    chat.setenv("HERMES_CRON_SESSION", "1")
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["reason"] == "approval_denied" and fills(ctx) == []


def test_enter_code_asks_too(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    surface = Surface("decline")
    svc, ctx = svc_for(page, clock, surface)
    write_scope(svc, meta, U1, approval=True)
    page.name = "code"
    out = json.loads(otp_flow.enter_code(svc, {"handle": meta.id}, task_id="task-x"))
    assert out["error_type"] == "refused" and out["reason"] == "approval_denied"
    assert fills(ctx) == [] and len(surface.asked) == 1


# -- who may press ----------------------------------------------------------------------------------------------------
def test_a_caller_outside_owners_is_not_asked(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    surface = Surface("accept")
    svc, ctx = svc_for(page, clock, surface, {"owners": ["slack:UEXAMPLE9"]})
    write_scope(svc, meta, U1, approval=True)
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["reason"] == "approval_denied" and surface.asked == []


def test_a_caller_in_owners_is_asked(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    surface = Surface("accept")
    svc, ctx = svc_for(page, clock, surface, {"owners": ["slack:UEXAMPLE1"]})
    write_scope(svc, meta, U1, approval=True)
    svc.tool_login({"site": SITE}, task_id="task-x")
    assert len(surface.asked) == 1


@pytest.mark.parametrize("owners", [[], "slack:UEXAMPLE1", ["slack-UEXAMPLE1"], [1]])
def test_a_wrong_owners_setting_lets_nobody_approve(hermes_page, chat, canary, owners, caplog):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    surface = Surface("accept")
    svc, ctx = svc_for(page, clock, surface, {"owners": owners})
    write_scope(svc, meta, U1, approval=True)
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["reason"] == "approval_denied" and surface.asked == []
    assert "owners" in caplog.text


@pytest.mark.parametrize("value, parsed", [(None, (None, True)), (["slack:U1", "discord:42"], (["slack:U1", "discord:42"],
                                                                                               True)),
                                           ([], (None, False)), ("slack:U1", (None, False)), (["U1"], (None, False))])
def test_parse_owners(value, parsed):
    assert scope.parse_owners(value) == parsed


# -- the three minutes (an injected clock) ----------------------------------------------------------------------------
def test_no_answer_in_180_seconds_is_a_timeout_and_the_prompt_is_withdrawn():
    clock = FakeClock()
    gate = threading.Event()
    withdrawn = []
    answer = scope.wait_answer(lambda: gate.wait() and "accept", 180, clock=clock, sleep=clock.sleep,
                               withdraw=lambda: withdrawn.append(clock.now))
    gate.set()
    assert answer == "timeout" and len(withdrawn) == 1
    assert 1180.0 <= withdrawn[0] < 1181.0


def test_an_answer_inside_the_time_is_used():
    clock = FakeClock()
    assert scope.wait_answer(lambda: "accept", 180, clock=clock, sleep=clock.sleep, withdraw=lambda: None) == "accept"
    assert scope.wait_answer(lambda: "decline", 180, clock=clock, sleep=clock.sleep, withdraw=lambda: None) == \
        "decline"


@pytest.mark.parametrize("core, mine", [("accept", "accept"), ("decline", "decline"), ("cancel", "timeout"),
                                        ("weird", "decline")])
def test_hermes_answers_map_to_three_words(core, mine):
    clock = FakeClock()
    assert scope.wait_answer(lambda: core, 180, clock=clock, sleep=clock.sleep, withdraw=lambda: None) == mine


def test_a_failing_surface_is_a_refusal():
    clock = FakeClock()

    def broken():
        raise RuntimeError("surface down")
    assert scope.wait_answer(broken, 180, clock=clock, sleep=clock.sleep, withdraw=lambda: None) == "decline"
