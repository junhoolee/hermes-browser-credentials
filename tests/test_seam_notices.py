"""Seam 10 (notices): in one conversation, branch 1's refusal notice and requirement 7's failed-submit mark on an open
request's link message do not wipe each other out. The refusal is a message of its own (``ctx.post_message``); the
failed submit edits only the link message, and the edit keeps the link card and adds the line at its end.
The approval of branch 1 is the core's own prompt (``request_elicitation_consent``), not a plugin message.
"""

from __future__ import annotations

from browser_credentials import notify, scope
from browser_credentials.notify import LinkCard, TextNotifier
from browser_credentials.plugin import BrowserCredentials
from test_plugin import FakeCtx


def test_a_refusal_notice_and_a_failed_submit_line_each_keep_their_own_message(monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:CEXAMPLE:1795.1")
    ctx = FakeCtx("default")
    svc = BrowserCredentials(ctx, settings=lambda k, d: d)
    notifier = TextNotifier(ctx.post_message)
    card = LinkCard(url="https://example.invalid/si/x", purpose="관리 화면 로그인", kind="login", label="admin",
                    target_profile="default", open_s=60, submit_s=300)
    link = notifier.post_link(card)

    scope.notify_refused(svc, {"outcome": "refused", "reason": "store_disabled", "site": "https://login.example.invalid",
                               "requester": svc.requester("agent")})
    line = notify.attempt_line({"attempt": 1, "error_code": "store_unavailable",
                                "stores": [{"store": "aside_vault", "error": "aside_not_running"}], "left": 4})
    notifier.update_link(link, card, line)

    assert len(ctx.posts) == 2  # the link card and the refusal: two messages
    refusal = ctx.posts[1]
    assert refusal.startswith("browser-credentials: ") and "`login.example.invalid`" in refusal
    assert ctx.handles[1].edits == []  # nobody edits the refusal
    [edited] = ctx.handles[0].edits  # the failed submit edits the link message only ...
    assert edited.startswith(notify.fallback_text(card)) and edited.endswith(line)  # ... keeping the card
    assert "막았습니다" not in edited
