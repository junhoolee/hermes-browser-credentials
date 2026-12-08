"""Every text this card adds for Slack keeps its masked ids, user ids, job names and site addresses through Hermes'
Slack adapter (``SlackAdapter.format_message``), and no scope file or log line carries a value or an unmasked id."""

from __future__ import annotations

import html
import json
from types import SimpleNamespace

from browser_credentials import scope, usage
from test_inventory import _slack_format
from test_login_flow_plugin import SITE, hermes_page, saved_login  # noqa: F401 - fixture
from test_scope_approval import Surface, svc_for
from test_scope_command import ME, add_login, make, run, use_line
from test_scope_login import chat, write_scope  # noqa: F401 - fixture

U1 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}


def same_after_slack(text: str) -> str:
    sent = _slack_format(text)
    assert html.unescape(sent) == text, (text, sent)
    return sent


def test_command_answers_survive_the_slack_adapter():
    svc = make()
    meta = add_login()
    use_line(svc, meta, "example-job", "job-1")
    texts = [run(svc, "scope"), run(svc, "scope login.example.invalid allow user me"),
             run(svc, "approval login.example.invalid on"), run(svc, "scope login.example.invalid deny job x"),
             run(svc, "scope apply")]
    add_login("example-other@example.invalid")
    texts.append(run(svc, "scope login.example.invalid clear"))
    for text in texts:
        sent = same_after_slack(text)
        assert "_*" not in sent and "*_" not in sent
    assert "`ex***@example.invalid`" in texts[0] and "`UEXAMPLE1`" in texts[0] and "`example-job`" in texts[0]
    assert "`login.example.invalid`" in texts[1]


def test_the_refusal_notice_and_the_approval_message_survive_the_slack_adapter(hermes_page, chat, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    surface = Surface("decline")
    svc, ctx = svc_for(page, clock, surface)
    write_scope(svc, meta, U1, approval=True)
    svc.tool_login({"site": SITE}, task_id="task-x")
    message, description, _t = surface.asked[0]
    for text in (message, description, ctx.posts[0]):
        same_after_slack(text)
    for reason in scope.NOTICE:
        same_after_slack("browser-credentials: " + scope.NOTICE[reason].format(site="`login.example.invalid`", prefix="!"))


def test_no_value_or_unmasked_id_in_the_scope_file_or_the_log(hermes_page, chat, canary):
    """A whole run: a new login's first place, a change, an approval, a refusal. Then the two files are searched."""
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = svc_for(page, clock, Surface("accept", "decline"))
    from browser_credentials.launcher import Outcome
    scope.on_saved(svc, SimpleNamespace(kind="login", requester=dict(svc.requester("user"), user_id="UEXAMPLE1"),
                                        target_profile="default"),
                   Outcome("saved", {"target_profile": "default", "stores": [
                       {"store": "hermes_vault", "saved": True, "replaced": False, "item_id": meta.id}]}))
    svc.command("approval login.example.invalid on", source=ME, platform="slack", session_key="s")
    svc.tool_login({"site": SITE}, task_id="task-x")
    page.name = "login"
    svc.tool_login({"site": SITE}, task_id="task-x")
    chat.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE2")
    svc.tool_login({"site": SITE}, task_id="task-x")
    scope_text = scope.path(svc.hermes_root(), "default").read_text()
    log_text = usage.log_path(svc.hermes_root(), "default").read_text()
    lines = [json.loads(x) for x in log_text.splitlines()]
    assert {x["event"] for x in lines} >= {"scope_change", "login_use"}
    assert [x["detail"].get("reason") for x in lines if x["event"] == "login_use"] == \
        [None, "approval_denied", "scope"]
    for text in (scope_text, log_text):
        assert text.count(canary) == 0
        assert text.count("example-user@example.invalid") == 0
        assert text.count("JBSWY3DPEHPK3PXP") == 0
