"""Criterion 4-5, the agent calling Hermes' ``browser_vault fill`` itself. The fill block stops it by default; with the
block turned off (``intercept_core_fill: false``) the login's places still apply before Hermes fills anything."""

from __future__ import annotations

import pytest

from browser_credentials import plugin as plugin_mod
from browser_credentials import usage
from browser_credentials.plugin import BrowserCredentials
from test_login_flow_plugin import saved_login
from test_plugin import FakeCtx
from test_scope_login import chat, write_scope  # noqa: F401 - fixture

U1 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}
U9 = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE9"}


def svc_with(settings):
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' browser_vault
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: settings.get(k, d))


def test_the_block_stops_a_direct_fill_whatever_the_scope(chat, canary):
    meta = saved_login(canary)
    svc = svc_with({})
    write_scope(svc, meta, U1)
    out = svc.pre_tool_call("browser_vault", {"action": "fill", "handle": meta.id})
    assert out == {"action": "block", "message": plugin_mod.BLOCK_FILL_MESSAGE}


def test_with_the_block_off_an_out_of_scope_fill_is_still_stopped_and_logged(chat, canary):
    meta = saved_login(canary)
    svc = svc_with({"intercept_core_fill": False})
    write_scope(svc, meta, U9)
    out = svc.pre_tool_call("browser_vault", {"action": "fill", "handle": meta.id}, task_id="task-x")
    assert out["action"] == "block" and "browser_credentials_login" in out["message"]
    assert out["message"].startswith("browser-credentials:")
    lines = usage.read_uses(svc.hermes_root(), "default")
    assert [(x["detail"]["via"], x["detail"]["reason"]) for x in lines] == [("core_blocked", "scope")]


def test_with_the_block_off_an_in_scope_fill_goes_to_hermes(chat, canary):
    meta = saved_login(canary)
    svc = svc_with({"intercept_core_fill": False})
    write_scope(svc, meta, U1)
    assert svc.pre_tool_call("browser_vault", {"action": "fill", "handle": meta.id}) is None


def test_with_the_code_block_off_an_out_of_scope_code_is_still_stopped(chat, canary):
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc = svc_with({"intercept_core_code_prompt": False})
    write_scope(svc, meta, U9)
    out = svc.pre_tool_call("browser_vault", {"action": "enter_code", "handle": meta.id})
    assert out["action"] == "block" and "browser_credentials_login" in out["message"]
    assert usage.read_uses(svc.hermes_root(), "default")[0]["detail"]["action"] == "enter_code"


@pytest.mark.parametrize("approval", [True])
def test_with_the_block_off_a_login_that_needs_approval_is_stopped(chat, canary, approval):
    """Hermes' own fill cannot ask for this approval: the agent is sent to browser_credentials_login, which does."""
    meta = saved_login(canary)
    svc = svc_with({"intercept_core_fill": False})
    write_scope(svc, meta, U1, approval=approval)
    out = svc.pre_tool_call("browser_vault", {"action": "fill", "handle": meta.id})
    assert out["action"] == "block" and "browser_credentials_login" in out["message"]
    assert usage.read_uses(svc.hermes_root(), "default")[0]["detail"]["reason"] == "approval_denied"
