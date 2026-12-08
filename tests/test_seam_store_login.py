"""Seam 1 (docs/protocol.md 11.11, 11.14): the setting ``enabled_stores`` before ``browser_credentials_login`` and the
saved-login path of ``browser_credentials_enter_code``.

A login saved in a store the profile does not use is refused (``store_disabled``) before Hermes is asked to fill
anything; a wrong setting refuses every login (``config_error``). Either way one ``login_use`` line is written.
Hermes' real ``browser_vault`` and a real vault in the temp ``HERMES_HOME`` are used (as in test_scope_login.py);
only the page primitives are faked.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import otp_flow, usage
from browser_credentials.plugin import BrowserCredentials
from test_login_flow_plugin import SITE, hermes_page, saved_login  # noqa: F401 - fixture
from test_plugin import FakeCtx

CASES = {
    "no_core_store": ({"enabled_stores": ["aside_vault"]}, "store_disabled"),
    "app_only": ({"enabled_stores": ["aside_vault", "bitwarden"]}, "store_disabled"),
    "wrong_setting": ({"enabled_stores": ["aside_vault", "example-unknown-store"]}, "config_error"),
}
PATHS = ("login_tool", "enter_code_tool")


def svc_for(page, clock, settings):
    ctx = FakeCtx("default")
    svc = BrowserCredentials(ctx, settings=lambda k, d: settings.get(k, d), login_page=lambda _ctx, _task_id: page)
    svc.login_clock = (clock, clock.sleep)
    return svc, ctx


def call(path, svc, meta):
    if path == "login_tool":
        return svc.tool_login({"site": "login.example.invalid"}, task_id="task-x")
    return otp_flow.enter_code(svc, {"handle": meta.id}, task_id="task-x")


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("path", PATHS)
def test_a_login_outside_the_profile_stores_is_refused_before_any_value(hermes_page, canary, case, path):
    page, writes, clock = hermes_page
    settings, reason = CASES[case]
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = svc_for(page, clock, settings)

    raw = call(path, svc, meta)
    out = json.loads(raw)

    assert out["success"] is False
    assert (out.get("outcome") or out.get("error_type")) == "refused" and out["reason"] == reason
    assert [a.get("action") for _n, a, _kw in ctx.dispatched if a.get("action") != "list"] == []  # no fill/code
    assert writes == [] and page.typed == []
    assert canary not in raw
    lines = usage.read_uses(svc.hermes_root(), "default")
    assert len(lines) == 1
    d = lines[0]["detail"]
    assert d["outcome"] == "refused" and d["reason"] == reason and d["via"] == path


def test_a_store_refusal_in_a_chat_gets_a_notice_naming_the_setting(hermes_page, canary, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:CEXAMPLE:1795.1")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE1")
    page, _writes, clock = hermes_page
    saved_login(canary)
    for settings, _reason in CASES.values():
        svc, ctx = svc_for(page, clock, settings)
        svc.tool_login({"site": "login.example.invalid"}, task_id="task-x")
        assert len(ctx.posts) == 1
        assert "`login.example.invalid`" in ctx.posts[0] and "`enabled_stores`" in ctx.posts[0]
        assert "example-user" not in ctx.posts[0]


@pytest.mark.parametrize("path", PATHS)
def test_a_profile_with_hermes_vault_still_uses_the_login(hermes_page, canary, path):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = svc_for(page, clock, {"enabled_stores": ["hermes_vault", "aside_vault"]})
    out = json.loads(call(path, svc, meta))
    assert out.get("reason") is None
    assert any(a.get("action") in ("fill", "enter_code") for _n, a, _kw in ctx.dispatched)
