"""``browser_credentials_login`` wired into the plugin: registration, the fill block (criterion 2-4), and Hermes' own
``browser_vault`` doing the password and code writes (criteria 2-1, 2-2).

Hermes' real ``browser_vault`` handler and a real vault in the temp ``HERMES_HOME`` are used; only Hermes' two page
primitives (``_eval_js`` for reading the page, ``_eval_js_secret`` for the write) are faked, as in test_otp_flow.py.
The page the flow drives is the scripted page of helpers/fake_login_page.py.
"""

from __future__ import annotations

import json

import pytest

from helpers.fake_login_page import FakeClock, FakePage, Screen
from browser_credentials import login_flow
from browser_credentials import plugin as plugin_mod
from browser_credentials.plugin import BrowserCredentials
from test_plugin import FakeCtx

SITE = "https://login.example.invalid"
READ_BACK_MARK = "/* scripted-page read-back */ "


# -- the fill block --------------------------------------------------------------------------------------------------
def svc_with(settings):
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: settings.get(k, d))


def test_agent_fill_is_blocked_by_default_and_points_to_the_login_tool():
    out = svc_with({}).pre_tool_call("browser_vault", {"action": "fill", "handle": "v1"})
    assert out == {"action": "block", "message": plugin_mod.BLOCK_FILL_MESSAGE}
    assert plugin_mod.BLOCK_FILL_MESSAGE.startswith("browser-credentials: browser_vault fill is")
    assert "browser_credentials_login" in plugin_mod.BLOCK_FILL_MESSAGE


def test_agent_fill_passes_when_the_setting_is_false():
    assert svc_with({"intercept_core_fill": False}).pre_tool_call("browser_vault", {"action": "fill"}) is None


@pytest.mark.parametrize("value", [True, "false", 0, None])
def test_only_false_turns_the_fill_block_off(value):
    settings = {} if value is None else {"intercept_core_fill": value}
    assert svc_with(settings).pre_tool_call("browser_vault", {"action": "fill"})["action"] == "block"


def test_list_is_not_blocked():
    assert svc_with({}).pre_tool_call("browser_vault", {"action": "list"}) is None


# Only a saved login is blocked: Hermes' fill also fills payment cards (with its own human confirmation) and
# addresses, and browser_credentials_login picks logins only. The kind comes from Hermes' own browser_vault list.
def vault_item(kind):
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' browser_vault with the tool registry
    from agent.vault_store import get_vault_store
    data = {
        "login": {"identifier_type": "email", "identifier": "example-user@example.invalid", "password": "FAKE-PW"},
        "payment": {"card_number": "4111111111111111", "exp_month": "01", "exp_year": "2099", "cvc": "000"},
        "address": {"address_line1": "1 Example Road", "city": "Example", "postal_code": "00000", "country": "XX"},
    }[kind]
    return get_vault_store().add_item(kind, f"example-{kind}", data, origin=SITE).id


@pytest.mark.parametrize("kind, blocked", [("login", True), ("payment", False), ("address", False)])
def test_agent_fill_is_blocked_for_a_login_only(kind, blocked):
    handle = vault_item(kind)
    svc = svc_with({})
    out = svc.pre_tool_call("browser_vault", {"action": "fill", "handle": handle}, task_id="task-x")
    assert (out == {"action": "block", "message": plugin_mod.BLOCK_FILL_MESSAGE}) is blocked
    assert out is None or blocked
    assert [(n, a.get("action"), kw.get("task_id")) for n, a, kw in svc.ctx.dispatched] == \
        [("browser_vault", "list", "task-x")]


@pytest.mark.parametrize("args", [{"action": "fill"}, {"action": "fill", "handle": ""},
                                  {"action": "fill", "handle": "hermes-secure-input-test-none"}])
def test_agent_fill_without_a_known_handle_is_blocked(args):
    vault_item("payment")
    assert svc_with({}).pre_tool_call("browser_vault", args)["action"] == "block"


@pytest.mark.parametrize("answer", [RuntimeError("list failed"), "not json", json.dumps({"success": False}),
                                    json.dumps({"success": True, "items": "x"})])
def test_agent_fill_is_blocked_when_the_list_cannot_be_read(answer):
    handle = vault_item("payment")
    svc = svc_with({})

    def broken(name, args, **kw):
        if isinstance(answer, Exception):
            raise answer
        return answer
    svc.ctx.dispatch_tool = broken
    assert svc.pre_tool_call("browser_vault", {"action": "fill", "handle": handle})["action"] == "block"


def test_the_fill_block_message_says_it_is_for_saved_logins():
    text = plugin_mod.BLOCK_FILL_MESSAGE
    assert "saved login" in text and "browser_credentials_login" in text
    assert "payment" in text and "address" in text  # it tells why a card or address fill was stopped too


def test_request_description_no_longer_sends_the_agent_to_browser_vault_fill():
    assert "browser_vault fill" not in plugin_mod.REQUEST_DESCRIPTION
    assert "browser_credentials_login" in plugin_mod.REQUEST_DESCRIPTION
    for text in (plugin_mod.VAULT_NOTE, plugin_mod.BLOCK_SAVE_LOGIN_MESSAGE, plugin_mod.VAULT_OTHER_PROFILE_NOTE):
        assert "browser_vault fill" not in text


def test_login_schema():
    schema = plugin_mod.LOGIN_SCHEMA
    assert schema["name"] == "browser_credentials_login"
    assert set(schema["parameters"]["properties"]) == {"site", "handle"}
    assert schema["parameters"]["additionalProperties"] is False
    assert "anyOf" not in schema["parameters"]  # some model providers refuse a top-level anyOf


def test_the_description_says_submitted_is_not_signed_in():
    text = plugin_mod.LOGIN_SCHEMA["description"]
    assert "submitted means the values were sent, not that the user is signed in" in text
    assert "look at the screen" in text
    assert "rejected" not in text and "'ok'" not in text and "ok (" not in text


def test_the_description_names_only_the_human_checks_the_tool_returns():
    from browser_credentials import login_flow
    text = plugin_mod.LOGIN_SCHEMA["description"]
    assert "device_approval" not in text and "device approval" not in text and "stay signed in" not in text
    for word in login_flow.HUMAN_CHECKS:
        assert word in text, word
    assert "browser_credentials_human_check" in text and "browser_credentials_enter_code" in text


def test_plugin_yaml_lists_the_tool():
    from pathlib import Path
    text = (Path(plugin_mod.__file__).resolve().parent.parent / "plugin.yaml").read_text()
    assert "  - browser_credentials_login\n" in text


# -- through Hermes' real browser_vault --------------------------------------------------------------------------------
@pytest.fixture
def hermes_page(monkeypatch):
    """Hermes' page primitives answer from the scripted page; every secret-bearing write is recorded."""
    import tools.browser_vault_tool as bvt

    clock = FakeClock()
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="code"),
               "code": Screen(SITE + "/verify", {"otp"}, on_code="home"),
               "home": Screen(SITE + "/home", set())}
    page = FakePage(screens, "login", clock)
    writes: list = []

    def controls():
        s = page.screen
        out = []
        if "pw" in s.flags:
            out.append({"index": 0, "type": "email", "name": "username", "autocomplete": "username", "formIndex": 0})
            out.append({"index": 1, "type": "password", "name": "password", "autocomplete": "current-password",
                        "formIndex": 0})
        if "otp" in s.flags:
            out.append({"index": 0, "type": "text", "name": "otc", "autocomplete": "one-time-code", "formIndex": 0})
        return out

    def fake_eval(task_id, expression):
        if expression == "window.location.href":
            return {"success": True, "result": page.screen.url}
        return {"success": True, "result": json.dumps(controls())}

    def fake_secret(task_id, expression):
        if expression.startswith(READ_BACK_MARK):  # Hermes reads the written fields back: the page kept them
            fields = int(expression[len(READ_BACK_MARK):])
            kept = page.pw_value if "pw" in page.screen.flags else page.otp_value
            return {"success": True, "result": json.dumps({"landed": fields if kept else 0, "reverted": 0})}
        writes.append(expression)
        if "pw" in page.screen.flags:
            page.pw_value = "written"
        else:
            page.otp_value = "written"
        return {"success": True, "result": json.dumps({"filled": 1})}

    # A Hermes that reads the filled fields back after the write (1.0.0 builds that script with
    # build_fill_verify_js) gets a script the scripted page knows by its mark; one without it never asks.
    from agent import vault_login_classifier as classifier
    if hasattr(classifier, "build_fill_verify_js"):
        monkeypatch.setattr(classifier, "build_fill_verify_js",
                            lambda fills, *_a, **_k: READ_BACK_MARK + str(len(fills)))
    monkeypatch.setattr(bvt, "_eval_js", fake_eval)
    monkeypatch.setattr(bvt, "_eval_js_secret", fake_secret)
    monkeypatch.setattr(bvt, "_page_backend", lambda task_id: None)
    monkeypatch.setattr(bvt, "_ensure_supervisor", lambda task_id: None)
    return page, writes, clock


def saved_login(password, otp_seed=None):
    from agent.vault_store import get_vault_store
    data = {"identifier_type": "email", "identifier": "example-user@example.invalid", "password": password}
    if otp_seed:
        data["otp_secret"] = otp_seed
    return get_vault_store().add_item("login", "example", data, origin=SITE)


def login_svc(page, clock):
    ctx = FakeCtx("default")
    svc = BrowserCredentials(ctx, settings=lambda k, d: d, login_page=lambda _ctx, _task_id: page)
    svc.login_clock = (clock, clock.sleep)
    return svc, ctx


def test_password_and_code_are_written_only_by_hermes_browser_vault(hermes_page, canary):
    page, writes, clock = hermes_page
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc, ctx = login_svc(page, clock)
    raw = svc.tool_login({"site": "login.example.invalid"}, task_id="task-login")
    out = json.loads(raw)
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/home"}
    vault_calls = [(name, args.get("action"), args.get("handle")) for name, args, _kw in ctx.dispatched]
    assert vault_calls == [("browser_vault", "list", None), ("browser_vault", "fill", meta.id),
                           ("browser_vault", "enter_code", meta.id)]
    assert all(kw.get("task_id") == "task-login" for _n, _a, kw in ctx.dispatched)
    assert any(canary in w for w in writes)  # Hermes wrote the password into the page ...
    assert canary not in raw  # ... and nothing of it came back
    assert page.typed == [("login", "example-user@example.invalid", None)]


def test_hermes_fill_on_the_scripted_page_reports_the_password_kept(hermes_page, canary):
    """The step every login test above relies on: Hermes' own fill, run on the scripted page, succeeds. A Hermes
    that reads the filled fields back after the write (1.0.0) must find them kept, as a real page keeps them."""
    page, writes, clock = hermes_page
    meta = saved_login(canary)
    out = login_flow.HermesVault(FakeCtx("default"), "task-login").fill(meta.id)
    assert (out.get("success"), out.get("error_type")) == (True, None)
    assert canary not in json.dumps(out)


def test_refusal_injected_at_authorize_means_zero_fill_calls(hermes_page, canary, monkeypatch):
    page, writes, clock = hermes_page
    saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    monkeypatch.setattr(login_flow, "authorize", lambda login, requester, gate=None: "scope")
    svc, ctx = login_svc(page, clock)
    out = json.loads(svc.tool_login({"site": SITE}, task_id="task-login"))
    assert out["outcome"] == "refused" and out["reason"] == "scope"
    assert [args.get("action") for _n, args, _kw in ctx.dispatched] == ["list"]
    assert writes == [] and page.typed == []


def test_the_code_prompt_is_silenced_while_hermes_enters_a_code(hermes_page, canary, monkeypatch):
    """A login whose key cannot make a code must not make Hermes ask the user in chat: the flow's enter_code swaps
    in a prompt that answers nothing, and puts the previous prompt back afterwards."""
    from agent.vault_backends import unlock

    asked = []
    previous = lambda site, hint: asked.append(site) or "123456"  # noqa: E731
    unlock.set_code_prompt_callback(previous)
    try:
        page, writes, clock = hermes_page
        vault = login_flow.HermesVault(FakeCtx("default"), "task-login")
        seen = {}

        def fake_dispatch(name, args, **kw):
            seen["prompt"] = unlock.get_code_prompt_callback()
            return json.dumps({"success": False, "error_type": "code_declined"})

        vault.ctx.dispatch_tool = fake_dispatch
        vault.enter_code("v1")
        assert seen["prompt"] is not previous and seen["prompt"]("example", "") == ""
        assert unlock.get_code_prompt_callback() is previous and asked == []
    finally:
        unlock.set_code_prompt_callback(None)
