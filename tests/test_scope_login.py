"""Criteria 4-2 and 4-5 through the tools (no model): a tricked agent calls ``browser_credentials_login`` or
``browser_credentials_enter_code`` from a place the login is not written for. The call is refused before Hermes is asked to
fill anything, one ``login_use`` line is written, and a bound conversation gets one line.

Hermes' real ``browser_vault`` and a real vault in the temp ``HERMES_HOME`` are used (as in
test_login_flow_plugin.py); only its page primitives are faked.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from browser_credentials import otp_flow, scope, usage
from test_login_flow_plugin import SITE, hermes_page, login_svc, saved_login  # noqa: F401 - fixture

U1 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}
JOB = {"type": "cron", "name": "example-job", "id": "job-1"}


@pytest.fixture
def chat(monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:CEXAMPLE:1795.1")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE1")
    return monkeypatch


def write_scope(svc, login_meta, *allow, approval=False, profile="default"):
    item = {"backend": "local", "origin": login_meta.origin, "identifier": login_meta.identifier}
    entry = dict(scope.new_entry(item), allow=list(allow), approval_required=approval)
    scope.save(svc.hermes_root(), profile, {"version": 1, "logins": {scope.login_key(item): entry}})


def as_caller(kind, svc, ctx, chat):
    """Put the call in one of the three places the login is not written for."""
    if kind == "other_user":
        chat.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE2")
    elif kind == "unlisted_job":
        chat.setenv("HERMES_SESSION_USER_ID", "")
        ctx.current_cron_execution = lambda: SimpleNamespace(job_id="job-2", job_name="example-other-job")
    elif kind == "other_profile":
        Path(svc.hermes_root(), "profiles", "worker").mkdir(parents=True, exist_ok=True)
        ctx.profile_name = "worker"
    return ctx.profile_name


def call(path, svc, meta):
    if path == "login_site":
        return svc.tool_login({"site": "login.example.invalid"}, task_id="task-x")
    if path == "login_handle":
        return svc.tool_login({"handle": meta.id}, task_id="task-x")
    return otp_flow.enter_code(svc, {"handle": meta.id}, task_id="task-x")


CALLERS = ("other_user", "unlisted_job", "other_profile")
PATHS = ("login_site", "login_handle", "enter_code")


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("path", PATHS)
def test_out_of_scope_calls_are_refused_before_any_value_is_released(hermes_page, chat, canary, caller, path):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = login_svc(page, clock)
    write_scope(svc, meta, U1, JOB)
    log_profile = as_caller(caller, svc, ctx, chat)

    raw = call(path, svc, meta)
    out = json.loads(raw)

    assert out["success"] is False
    assert (out.get("outcome") or out.get("error_type")) == "refused" and out["reason"] == "scope"
    assert [a.get("action") for _n, a, _kw in ctx.dispatched if a.get("action") != "list"] == []  # no fill/code
    assert writes == [] and page.typed == []
    assert canary not in raw and "example-user" not in raw
    lines = usage.read_uses(svc.hermes_root(), log_profile)
    assert len(lines) == 1
    d = lines[0]["detail"]
    assert d["outcome"] == "refused" and d["reason"] == "scope"
    assert d["via"] == ("enter_code_tool" if path == "enter_code" else "login_tool")
    assert canary not in json.dumps(lines)


@pytest.mark.parametrize("path", PATHS)
def test_the_listed_user_still_logs_in(hermes_page, chat, canary, path):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = login_svc(page, clock)
    write_scope(svc, meta, U1)
    if path == "enter_code":
        page.name = "code"
    out = json.loads(call(path, svc, meta))
    assert out["success"] is True
    assert writes


def test_the_listed_job_still_logs_in(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = login_svc(page, clock)
    write_scope(svc, meta, JOB)
    chat.setenv("HERMES_SESSION_USER_ID", "")
    ctx.current_cron_execution = lambda: SimpleNamespace(job_id="job-1", job_name="example-job")
    assert json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))["success"] is True


def test_a_refusal_in_a_conversation_posts_one_line_with_the_site_and_no_login_id(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    svc, ctx = login_svc(page, clock)
    write_scope(svc, meta, U1)
    chat.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE2")
    svc.tool_login({"site": SITE}, task_id="task-x")
    assert len(ctx.posts) == 1
    assert "`login.example.invalid`" in ctx.posts[0]
    assert "example-user" not in ctx.posts[0] and "ex***" not in ctx.posts[0]
    assert "handle" not in ctx.posts[0] and "scope" not in ctx.posts[0].replace("browser-credentials scope", "")


def test_a_refusal_of_a_job_posts_nothing(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    svc, ctx = login_svc(page, clock)
    write_scope(svc, meta, U1)
    as_caller("unlisted_job", svc, ctx, chat)
    svc.tool_login({"site": SITE}, task_id="task-x")
    assert ctx.posts == []


def test_a_failed_notice_does_not_change_the_refusal(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    svc, ctx = login_svc(page, clock)
    write_scope(svc, meta, U1)
    chat.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE2")

    def broken(text):
        raise RuntimeError("post failed")
    ctx.post_message = broken
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["outcome"] == "refused" and out["reason"] == "scope"


def test_a_broken_scope_file_refuses_with_config_error(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    svc, ctx = login_svc(page, clock)
    file = scope.path(svc.hermes_root(), "default")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{ broken")
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["outcome"] == "refused" and out["reason"] == "config_error"
    assert writes == []
    assert usage.read_uses(svc.hermes_root(), "default")[0]["detail"]["reason"] == "config_error"


@pytest.mark.parametrize("mode, success", [("open", True), ("closed", False)])
def test_a_login_with_no_scope_follows_login_scope_default(hermes_page, chat, canary, mode, success):
    page, writes, clock = hermes_page
    saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = login_svc(page, clock)
    svc._settings = lambda k, d: mode if k == "login_scope_default" else d
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-x"))
    assert out["success"] is success
    if not success:
        assert out["reason"] == "scope" and writes == []
