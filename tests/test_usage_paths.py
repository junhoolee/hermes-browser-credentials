"""No path is left out (criterion 3-2) and no value is written (criterion 3-3).

Hermes' real ``browser_vault`` and a real vault in the temp ``HERMES_HOME`` are used, with Hermes' two page primitives
faked as in test_login_flow_plugin.py (fixture ``hermes_page``). The plugin's log goes to a temp Hermes root.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from browser_credentials import otp_flow
from browser_credentials.plugin import BrowserCredentials
from test_login_flow_plugin import SITE, hermes_page, saved_login  # noqa: F401 - hermes_page is a fixture
from test_plugin import FakeCtx

FAKE_ID = "example-user@example.invalid"  # saved_login's login id


@dataclass(frozen=True)
class FakeCronExecution:
    job_id: str
    job_name: str


class CronCtx(FakeCtx):
    def __init__(self, execution):
        super().__init__("default")
        self._execution = execution

    def current_cron_execution(self):
        return self._execution


@pytest.fixture
def slack_session(monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "U123")


def make_svc(hermes_root, page, clock, ctx=None, settings=None):
    ctx = ctx or FakeCtx("default")
    svc = BrowserCredentials(ctx, settings=lambda k, d: (settings or {}).get(k, d), hermes_root=lambda: str(hermes_root),
                      login_page=lambda _ctx, _task_id: page)
    svc.login_clock = (clock, clock.sleep)
    return svc


def uses(hermes_root) -> list:
    path = hermes_root / "logs" / "secure-input.jsonl"
    if not path.exists():
        return []
    return [x for x in (json.loads(t) for t in path.read_text().splitlines() if t.strip()) if x["event"] == "login_use"]


def test_a_login_from_a_slack_conversation_leaves_one_line(hermes_root, hermes_page, canary, slack_session):
    page, _writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    out = json.loads(make_svc(hermes_root, page, clock).tool_login({"site": "login.example.invalid"}, task_id="t1"))
    assert out["outcome"] == "submitted"
    [line] = uses(hermes_root)
    assert line["detail"]["via"] == "login_tool" and line["detail"]["outcome"] == "submitted"
    assert line["detail"]["handle"] == meta.id and line["detail"]["store"] == "hermes_vault"
    assert line["detail"]["identifier_masked"] == "ex***@example.invalid"
    assert line["storage"] == {"type": "vault", "origin": SITE}
    assert line["requester"]["platform"] == "slack" and line["requester"]["user_id"] == "U123"
    assert line["target_profile"] == "default" and "cron" not in line["requester"]


def test_a_login_from_a_cron_job_names_the_job(hermes_root, hermes_page, canary):
    page, _writes, clock = hermes_page
    saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    ctx = CronCtx(FakeCronExecution("job-123", "example-nightly-check"))
    out = json.loads(make_svc(hermes_root, page, clock, ctx=ctx).tool_login({"site": SITE}, task_id="t1"))
    assert out["outcome"] == "submitted"
    [line] = uses(hermes_root)
    assert line["requester"]["cron"] == {"id": "job-123", "name": "example-nightly-check"}
    assert line["detail"]["via"] == "login_tool"


def test_a_code_screen_after_the_password_without_a_key_leaves_one_submitted_line(hermes_root, hermes_page, canary):
    """The page is left at the code screen and the login has no authenticator key: the tool stops at submitted."""
    page, writes, clock = hermes_page
    saved_login(canary)
    out = json.loads(make_svc(hermes_root, page, clock).tool_login({"site": SITE}, task_id="t1"))
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/verify"}
    assert len(writes) == 1  # the password only
    [line] = uses(hermes_root)
    assert line["detail"]["outcome"] == "submitted" and "fields_cleared" not in line["detail"]
    assert "human_check" not in line["detail"] and canary not in json.dumps(line)


def test_the_code_tool_with_a_saved_login_leaves_one_line(hermes_root, hermes_page, canary, slack_session):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    page.name = "code"
    svc = make_svc(hermes_root, page, clock)
    out = json.loads(otp_flow.enter_code(svc, {"handle": meta.id}, task_id="t1"))
    assert out["success"] is True and writes  # Hermes minted and wrote the code
    [line] = uses(hermes_root)
    assert line["detail"]["via"] == "enter_code_tool" and line["detail"]["outcome"] == "ok"
    assert line["detail"]["handle"] == meta.id and line["detail"]["store"] == "hermes_vault"
    assert line["detail"]["identifier_masked"] == "ex***@example.invalid"
    assert line["storage"]["origin"] == SITE and line["requester"]["user_id"] == "U123"


def test_the_code_tool_without_a_saved_login_leaves_no_line(hermes_root, hermes_page, monkeypatch):
    page, _writes, clock = hermes_page
    page.name = "code"
    svc = make_svc(hermes_root, page, clock)
    monkeypatch.setattr(svc, "code_prompt", lambda site, hint="": "")
    otp_flow.enter_code(svc, {}, task_id="t1")
    assert uses(hermes_root) == []


def test_the_log_carries_no_password_code_or_full_login_id(hermes_root, hermes_page, canary, slack_session,
                                                          monkeypatch):
    """Criterion 3-3: every path once with a fake password, a fake code and a fake login id, then the three markers
    are searched in the whole log file: 0 each."""
    import tools.browser_vault_tool as bvt
    from agent.vault_store import get_vault_store

    page, writes, clock = hermes_page
    fake_id = "hermes-secure-input-test-id-" + canary[-8:] + "@example.invalid"
    fake_code = "731905"
    meta = get_vault_store().add_item("login", "example", {"identifier_type": "email", "identifier": fake_id,
                                                           "password": canary}, origin=SITE)
    svc = make_svc(hermes_root, page, clock, settings={"intercept_core_fill": False})
    svc.tool_login({"handle": meta.id}, task_id="t1")  # password written; the code screen has no key
    page.name = "code"
    monkeypatch.setattr(svc, "code_prompt", lambda site, hint="": fake_code)
    otp_flow.enter_code(svc, {"handle": meta.id}, task_id="t1")  # the code from the (faked) one-time page
    blocked = make_svc(hermes_root, page, clock)
    args = {"action": "fill", "handle": meta.id}
    blocked.pre_tool_call("browser_vault", args, task_id="t1")
    page.name = "login"
    svc.post_tool_call(tool_name="browser_vault", args=args, result=bvt._handle_vault(args, task_id="t1"),
                       status="ok", task_id="t1")
    assert any(canary in w for w in writes) and any(fake_code in w for w in writes)  # the values did reach the page
    text = (hermes_root / "logs" / "secure-input.jsonl").read_text()
    assert len(uses(hermes_root)) == 4
    assert {u["detail"]["via"] for u in uses(hermes_root)} == {"login_tool", "enter_code_tool", "core_blocked",
                                                               "core_direct"}
    assert text.count(canary) == 0 and text.count(fake_code) == 0 and text.count(fake_id) == 0
    assert text.count(fake_id.split("@")[0]) == 0  # not even the part before @


def test_three_paths_three_lines_two_direct_calls_two_lines_no_duplicate(hermes_root, hermes_page, canary,
                                                                         slack_session):
    """The card's count: a Slack login, a cron login and the code tool give 3 lines; a blocked and a let-through direct
    fill give 2 more (Hermes' blocked post_tool_call adds none); 5 lines in all."""
    import tools.browser_vault_tool as bvt

    page, _writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    make_svc(hermes_root, page, clock).tool_login({"handle": meta.id}, task_id="t1")
    page.name = "login"
    cron = CronCtx(FakeCronExecution("job-123", "example-nightly-check"))
    make_svc(hermes_root, page, clock, ctx=cron).tool_login({"handle": meta.id}, task_id="t1")
    page.name = "code"
    otp_flow.enter_code(make_svc(hermes_root, page, clock), {"handle": meta.id}, task_id="t1")
    assert len(uses(hermes_root)) == 3
    args = {"action": "fill", "handle": meta.id}
    blocking = make_svc(hermes_root, page, clock)
    block = blocking.pre_tool_call("browser_vault", args, task_id="t1")
    blocking.post_tool_call(tool_name="browser_vault", args=args, result="{}", status="blocked",
                            error_message=block["message"], task_id="t1")
    page.name = "login"
    open_svc = make_svc(hermes_root, page, clock, settings={"intercept_core_fill": False})
    assert open_svc.pre_tool_call("browser_vault", args, task_id="t1") is None
    open_svc.post_tool_call(tool_name="browser_vault", args=args, result=bvt._handle_vault(args, task_id="t1"),
                            status="ok", task_id="t1")
    lines = uses(hermes_root)
    assert [(u["detail"]["via"], "cron" in u["requester"]) for u in lines] == [
        ("login_tool", False), ("login_tool", True), ("enter_code_tool", False), ("core_blocked", False),
        ("core_direct", False)]
    for u in lines:  # criterion 3-1: time, site, which login, result, who asked, profile
        assert u["ts"] and u["storage"]["origin"] == SITE and u["detail"]["handle"] == meta.id
        assert u["detail"]["outcome"] and u["requester"] and u["target_profile"] == "default"


def test_a_site_without_a_saved_login_still_leaves_a_line_with_the_site(hermes_root, hermes_page):
    page, _writes, clock = hermes_page
    out = json.loads(make_svc(hermes_root, page, clock).tool_login(
        {"site": "https://other.example.invalid/login?next=x"}, task_id="t1"))
    assert out["outcome"] == "no_login"
    [line] = uses(hermes_root)
    assert line["detail"]["handle"] is None and line["detail"]["outcome"] == "no_login"
    assert line["storage"]["origin"] == "https://other.example.invalid"
