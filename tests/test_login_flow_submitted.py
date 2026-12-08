"""After the password is submitted the tool stops: the end is ``submitted`` and the page's fields are left as they are.

Case 16 of the fake login pages: a site whose password has expired shows, on the same address after sign-in, a
"change password" box with three password fields. Its "change later" button sends the sign-in again with what is left
in the login form's password field. The agent reads that screen and presses the button itself; the tool must not have
judged the screen or emptied the field.
"""

from __future__ import annotations

import json

import pytest

from helpers.fake_login_page import FakeClock, FakePage, FakeVault, Screen, item
from browser_credentials import login_flow
from test_login_flow import SITE, FakeSvc, code_screens, one_screen, run


def expired_password():
    later = lambda page: "home" if page.pw_value else "empty"  # noqa: E731 - sends the login form's password again
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="expired"),
            "expired": Screen(SITE + "/login", {"id_field", "pw"}, buttons={"later": later}),
            "empty": Screen(SITE + "/login", {"id_field", "pw", "error"}),
            "home": Screen(SITE + "/home", set())}


def test_expired_password_box_ends_submitted():
    out, _page, vault = run(expired_password(), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/login"}
    assert vault.fills == ["v1"]


def test_expired_password_box_keeps_the_password_so_change_later_signs_in():
    _out, page, _vault = run(expired_password(), "login", [item("v1", SITE)], {"handle": "v1"})
    assert page.state()["secret_empty"] is False  # the login form's password field is not empty
    assert page.press("later") == "home"  # the agent presses "change later" and is signed in


# -- the invariant: a password filled in the call <=> the end is submitted ------------------------------------------
def make(screens, start, items, settings=None):
    clock = FakeClock()
    page = FakePage(screens, start, clock)
    vault = FakeVault(page, items)
    flow = login_flow.LoginFlow(FakeSvc(settings), page=page, vault=vault, clock=clock, sleep=clock.sleep)
    return flow, page, vault


def _broken_after_submit(page):
    page.broken = "wait_change"  # the first wait of one_screen() comes right after the submit


def _code_entry_fails(vault):
    vault.enter_code = lambda handle: vault.codes.append(handle) or {"success": False, "error_type": "no_code_field"}


AFTER_PASSWORD = {
    "time limit while the page loads": ({"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="spin"),
                                         "spin": Screen(SITE + "/login", {"busy"})}, [item("v1", SITE)], None),
    "an error in the page driver": (one_screen(), [item("v1", SITE)], "broken"),
    "the code entry fails": (code_screens(), [item("v1", SITE, otp=True)], "code_fails"),
    "a move to another host": ({"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="app"),
                                "app": Screen("https://app.example.invalid/x", {"pw", "otp"})},
                               [item("v1", SITE, otp=True)], None),
    "a password field again": ({"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="login")},
                               [item("v1", SITE)], None),
}


@pytest.mark.parametrize("name", sorted(AFTER_PASSWORD))
def test_every_end_after_the_password_is_submitted(name):
    screens, items, trouble = AFTER_PASSWORD[name]
    flow, page, vault = make(screens, "login", items, {"login_timeout_seconds": 20})
    if trouble == "broken":
        _broken_after_submit(page)
    if trouble == "code_fails":
        _code_entry_fails(vault)
    out = json.loads(flow.run({"handle": "v1"}))
    assert out["outcome"] == "submitted" and out["success"] is True and vault.fills == ["v1"]
    assert set(out) == {"success", "outcome", "final_url"}


def test_the_step_cap_after_the_password_cannot_turn_the_end_into_anything_but_submitted(monkeypatch):
    monkeypatch.setattr(login_flow, "MAX_STEPS", 1)
    flow, _page, vault = make(one_screen(), "login", [item("v1", SITE)])
    assert json.loads(flow.run({"handle": "v1"}))["outcome"] == "submitted" and vault.fills == ["v1"]


BEFORE_PASSWORD = {
    "no_login": (one_screen(), "login", [], {"handle": "v1"}),
    "ambiguous": (one_screen(), "login", [item("v1", SITE), item("v2", SITE)], {"site": SITE}),
    "origin_mismatch": ({"x": Screen("https://evil.example.invalid/", {"pw"})}, "x", [item("v1", SITE)],
                        {"handle": "v1"}),
    "no_field": ({"x": Screen(SITE + "/", {"iframe"})}, "x", [item("v1", SITE)], {"handle": "v1"}),
    "needs_human": ({"x": Screen(SITE + "/", {"captcha", "pw"})}, "x", [item("v1", SITE)], {"handle": "v1"}),
    "timeout": ({"x": Screen(SITE + "/", {"busy"})}, "x", [item("v1", SITE)], {"handle": "v1"}),
}


@pytest.mark.parametrize("want", sorted(BEFORE_PASSWORD))
def test_no_end_without_a_filled_password_is_submitted(want):
    screens, start, items, args = BEFORE_PASSWORD[want]
    flow, _page, vault = make(screens, start, items, {"login_timeout_seconds": 20})
    out = json.loads(flow.run(args))
    assert out["outcome"] == want and out["success"] is False and vault.fills == []


def test_a_fill_that_hermes_refuses_is_not_submitted():
    flow, _page, vault = make(one_screen(), "login", [item("v1", SITE)])
    vault.fill_result = {"success": False, "error": "No login form fields were found on the current page."}
    out = json.loads(flow.run({"handle": "v1"}))
    assert out["outcome"] == "no_field" and out["success"] is False and vault.fills == ["v1"]


def test_the_exit_never_lets_submitted_out_of_a_call_without_a_filled_password(monkeypatch):
    flow, _page, vault = make(one_screen(), "login", [item("v1", SITE)])
    monkeypatch.setattr(flow, "_steps", lambda args: login_flow.Outcome("submitted"))
    out = json.loads(flow.run({"handle": "v1"}))
    assert out["outcome"] == "needs_human" and out["human_check"] == "unknown" and vault.fills == []


# -- once per call -------------------------------------------------------------------------------------------------
def test_the_password_is_filled_once_even_when_a_password_field_shows_again():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="again"),
               "again": Screen(SITE + "/login/again", {"pw"}, on_submit="home"),
               "home": Screen(SITE + "/home", set())}
    out, _page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and vault.fills == ["v1"]


def test_the_code_is_entered_once_even_when_the_code_screen_comes_back():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="code"),
               "code": Screen(SITE + "/verify", {"otp"}, on_code="code2"),
               "code2": Screen(SITE + "/verify/again", {"otp"}, on_code="home"),
               "home": Screen(SITE + "/home", set())}
    out, _page, vault = run(screens, "login", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/verify/again"}
    assert vault.fills == ["v1"] and vault.codes == ["v1"]


def test_no_code_is_entered_on_another_host_after_the_password():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="other"),
               "other": Screen("https://other.example.invalid/verify", {"otp"}, on_code="other")}
    out, page, vault = run(screens, "login", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and vault.codes == [] and not page.marked_otp


def test_a_code_screen_before_the_password_that_comes_back_after_the_code_needs_a_human():
    screens = {"code": Screen(SITE + "/verify", {"otp"}, on_code="code2"),
               "code2": Screen(SITE + "/verify/again", {"otp"}, on_code="code2")}
    out, _page, vault = run(screens, "code", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out == {"success": False, "outcome": "needs_human", "human_check": "unknown",
                   "final_url": SITE + "/verify/again"}
    assert vault.codes == ["v1"] and vault.fills == []
