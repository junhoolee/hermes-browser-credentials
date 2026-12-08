"""``login_flow.ExecPage``: the page driver over Hermes' ``browser_exec`` (default session).

The real browser runs in scripts/live_login_flow.py. Here: what the driver sends to ``browser_exec`` and how it reads
the answer. It must use the default session (no ``session`` argument), send no value but the login id, and read only
the marked answer line.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import login_flow


class ExecCtx:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls: list = []

    def dispatch_tool(self, name, args, **kw):
        self.calls.append((name, dict(args), dict(kw)))
        answer = self.answers.pop(0)
        if isinstance(answer, str):
            return answer
        return json.dumps({"success": True, "exit_code": 0,
                           "output": "noise\n" + login_flow.ANSWER_MARK + json.dumps(answer) + "\n"})


def test_state_runs_one_browser_exec_in_the_default_session_and_reads_the_marked_line():
    st = {"url": "https://login.example.invalid/x", "pw": True}
    ctx = ExecCtx([st])
    page = login_flow.ExecPage(ctx, "task-1")
    assert page.state("example-user@example.invalid") == st
    name, args, kw = ctx.calls[0]
    assert name == "browser_exec" and set(args) == {"code", "timeout_s"} and kw == {"task_id": "task-1"}
    assert "example-user@example.invalid" in args["code"]


def test_a_failed_browser_exec_raises_page_error():
    ctx = ExecCtx([json.dumps({"error": "browser-harness is missing"})])
    with pytest.raises(login_flow.PageError):
        login_flow.ExecPage(ctx, None).state(None)


def test_an_answer_without_the_mark_raises_page_error():
    ctx = ExecCtx([json.dumps({"success": True, "output": "{\"url\": \"x\"}"})])
    with pytest.raises(login_flow.PageError):
        login_flow.ExecPage(ctx, None).state(None)


@pytest.mark.parametrize("call,args", [("type_identifier", ("example-user@example.invalid", None)),
                                       ("click", ("next", "#next")), ("click", ("account", None)),
                                       ("press_enter", ()), ("mark_otp_field", ()), ("allow_new_password", ())])
def test_actions_answer_a_boolean(call, args):
    ctx = ExecCtx([True])
    assert getattr(login_flow.ExecPage(ctx, "t"), call)(*args) is True
    assert ctx.calls[0][0] == "browser_exec"


def test_wait_change_loops_inside_one_browser_exec_and_falls_back_to_a_fresh_read():
    ctx = ExecCtx([{}, {"url": "https://login.example.invalid/home"}])
    page = login_flow.ExecPage(ctx, "t")
    st = page.wait_change("before-signature", 3.0)
    assert st == {"url": "https://login.example.invalid/home"}
    code = ctx.calls[0][1]["code"]
    assert "before-signature" in code and "time.sleep" in code
    assert ctx.calls[0][1]["timeout_s"] >= 3


def test_the_driver_scripts_never_read_a_field_value_back():
    """The page answers booleans: no script returns ``.value`` of a password or code field."""
    for script in (login_flow.PROBE_JS, login_flow.ACTION_JS, login_flow.COMMON_JS):
        assert "return e.value" not in script and "values:" not in script


def test_the_driver_has_no_call_that_empties_a_field():
    assert not hasattr(login_flow.ExecPage, "clear") and not hasattr(login_flow, "CLEAR_JS")
