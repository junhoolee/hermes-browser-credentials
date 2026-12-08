"""The agent's direct ``browser_vault`` fill and enter_code on a saved login (criterion 3-2, path c): one line when
the plugin blocks it (``pre_tool_call``), one line from ``post_tool_call`` when the profile turned the block off, and
never two lines for one call: Hermes also sends ``post_tool_call`` (status ``blocked``) for a call a plugin blocked.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import plugin as plugin_mod
from browser_credentials import usage
from browser_credentials.plugin import BrowserCredentials
from test_login_flow_plugin import SITE, saved_login, vault_item
from test_plugin import FakeCtx


@pytest.fixture(autouse=True)
def slack_session(monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "U123")


def make(hermes_root, settings=None):
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' browser_vault with the tool registry
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: (settings or {}).get(k, d),
                       hermes_root=lambda: str(hermes_root))


def uses(hermes_root) -> list:
    path = hermes_root / "logs" / "secure-input.jsonl"
    if not path.exists():
        return []
    return [x for x in (json.loads(t) for t in path.read_text().splitlines() if t.strip()) if x["event"] == "login_use"]


def hermes_post(svc, args, result, block):
    """What Hermes sends after the call: status blocked with the block message, or the tool's result."""
    if block is not None:
        return svc.post_tool_call(tool_name="browser_vault", args=args, result=json.dumps({"error": block["message"]}),
                                  status="blocked", error_type="plugin_block", error_message=block["message"],
                                  task_id="t1")
    return svc.post_tool_call(tool_name="browser_vault", args=args, result=result, status="ok", task_id="t1")


def test_a_blocked_fill_leaves_one_line_and_the_blocked_post_adds_none(hermes_root, canary):
    meta = saved_login(canary)
    svc = make(hermes_root)
    args = {"action": "fill", "handle": meta.id}
    block = svc.pre_tool_call("browser_vault", args, task_id="t1")
    assert block["action"] == "block"
    hermes_post(svc, args, None, block)
    [line] = uses(hermes_root)
    assert line["detail"] == {"handle": meta.id, "identifier_masked": "ex***@example.invalid", "outcome": "refused",
                              "via": "core_blocked", "store": "hermes_vault", "reason": "direct_call_blocked",
                              "action": "fill"}
    assert line["storage"]["origin"] == SITE and line["requester"]["user_id"] == "U123"


def test_a_blocked_code_with_a_saved_login_leaves_one_line(hermes_root, canary):
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc = make(hermes_root)
    args = {"action": "enter_code", "handle": meta.id}
    block = svc.pre_tool_call("browser_vault", args, task_id="t1")
    hermes_post(svc, args, None, block)
    [line] = uses(hermes_root)
    assert line["detail"]["via"] == "core_blocked" and line["detail"]["action"] == "enter_code"
    assert line["detail"]["handle"] == meta.id


def test_a_blocked_code_without_a_saved_login_is_no_use_of_one(hermes_root):
    svc = make(hermes_root)
    args = {"action": "enter_code"}
    hermes_post(svc, args, None, svc.pre_tool_call("browser_vault", args, task_id="t1"))
    assert uses(hermes_root) == []


def test_a_blocked_fill_with_an_unknown_handle_keeps_the_agents_text_out(hermes_root):
    svc = make(hermes_root)
    args = {"action": "fill", "handle": "not-a-handle FAKE-SECRET-TEXT"}
    hermes_post(svc, args, None, svc.pre_tool_call("browser_vault", args, task_id="t1"))
    [line] = uses(hermes_root)
    assert line["detail"]["handle"] is None and line["detail"]["unknown_handle"] is True
    assert "FAKE-SECRET-TEXT" not in json.dumps(line)


def test_a_fill_the_profile_lets_through_is_logged_from_its_result(hermes_root, canary):
    meta = saved_login(canary)
    svc = make(hermes_root, {"intercept_core_fill": False})
    args = {"action": "fill", "handle": meta.id}
    assert svc.pre_tool_call("browser_vault", args, task_id="t1") is None
    assert uses(hermes_root) == []
    hermes_post(svc, args, json.dumps({"success": True, "filled_fields": 1}), None)
    [line] = uses(hermes_root)
    assert line["detail"]["via"] == "core_direct" and line["detail"]["outcome"] == "ok"
    assert line["detail"]["handle"] == meta.id


def test_a_code_the_profile_lets_through_is_logged_from_its_result(hermes_root, canary):
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc = make(hermes_root, {"intercept_core_code_prompt": False})
    args = {"action": "enter_code", "handle": meta.id}
    assert svc.pre_tool_call("browser_vault", args, task_id="t1") is None
    hermes_post(svc, args, json.dumps({"success": False, "error_type": "origin_mismatch"}), None)
    [line] = uses(hermes_root)
    assert line["detail"]["via"] == "core_direct" and line["detail"]["outcome"] == "origin_mismatch"
    assert line["detail"]["core_error"] == "origin_mismatch"


@pytest.mark.parametrize("kind", ["payment", "address"])
def test_a_card_or_address_fill_is_not_a_login_use(hermes_root, kind):
    handle = vault_item(kind)
    svc = make(hermes_root)
    args = {"action": "fill", "handle": handle}
    assert svc.pre_tool_call("browser_vault", args, task_id="t1") is None
    hermes_post(svc, args, json.dumps({"success": True}), None)
    assert uses(hermes_root) == []


def test_a_fill_another_plugin_blocked_is_logged_as_blocked(hermes_root, canary):
    meta = saved_login(canary)
    svc = make(hermes_root, {"intercept_core_fill": False})
    args = {"action": "fill", "handle": meta.id}
    hermes_post(svc, args, None, {"action": "block", "message": "another-plugin: no"})
    [line] = uses(hermes_root)
    assert line["detail"]["via"] == "core_blocked" and line["detail"]["outcome"] == "refused"


@pytest.mark.parametrize("args", [{"action": "list"}, {"action": "save_login"}, {"action": "unlock"}])
def test_other_browser_vault_actions_leave_no_line(hermes_root, args):
    svc = make(hermes_root)
    hermes_post(svc, args, json.dumps({"success": True}), None)
    assert uses(hermes_root) == []


def test_other_tools_leave_no_line(hermes_root):
    """browser_credentials_login and browser_credentials_enter_code write their own line: their post_tool_call adds none."""
    svc = make(hermes_root)
    for name in ("browser_credentials_login", "browser_credentials_enter_code", "browser_exec"):
        svc.post_tool_call(tool_name=name, args={"handle": "x"}, result="{}", status="ok")
    assert uses(hermes_root) == []


def test_the_post_hook_is_registered_and_listed():
    from pathlib import Path

    class Ctx(FakeCtx):
        def __init__(self):
            super().__init__("default")
            self.hooks = []

        def register_tool(self, **_kw):
            pass

        def register_command(self, *_a, **_kw):
            pass

        def register_hook(self, name, fn):
            self.hooks.append(name)

        def register_slack_action_handler(self, *_a):
            pass

        def on_unload(self, _fn):
            pass

    ctx = Ctx()
    plugin_mod.register(ctx)
    assert ctx.hooks == ["pre_tool_call", "post_tool_call", "transform_terminal_output", "transform_tool_result"]
    text = (Path(plugin_mod.__file__).resolve().parent.parent / "plugin.yaml").read_text()
    assert "provides_hooks:\n  - pre_tool_call\n  - post_tool_call\n" in text


def test_the_plugins_own_calls_skip_hermes_hooks():
    """ctx.dispatch_tool goes straight to the registry, so the plugin's own browser_vault calls (login tool, code
    tool, list) never reach post_tool_call and are not logged twice."""
    import inspect

    from hermes_cli.plugins_context import PluginContext
    source = inspect.getsource(PluginContext.dispatch_tool)
    assert "registry.dispatch(" in source and "handle_function_call" not in source


def test_a_failing_log_write_does_not_change_the_block(hermes_root, canary, monkeypatch):
    meta = saved_login(canary)
    svc = make(hermes_root)
    monkeypatch.setattr(usage.audit, "write_unbound", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    out = svc.pre_tool_call("browser_vault", {"action": "fill", "handle": meta.id}, task_id="t1")
    assert out == {"action": "block", "message": plugin_mod.BLOCK_FILL_MESSAGE}
