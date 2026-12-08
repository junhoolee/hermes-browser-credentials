"""``browser_credentials_login`` flow (criteria 2-1 to 2-3) against a scripted page and a fake Hermes vault.

The real page driver and Hermes' own browser_vault are exercised by ``scripts/live_login_flow.py``; here the
decisions are fixed: which login, which step, which outcome. Once the password is submitted the tool stops with
``submitted`` and leaves the page as it is: whatever the next screen shows is for the agent to read.
"""

from __future__ import annotations

import json

import pytest

from helpers.fake_login_page import FakeClock, FakePage, FakeVault, Screen, item
from browser_credentials import login_flow

SITE = "https://login.example.invalid"
RESULT_KEYS = {"success", "outcome", "final_url", "human_check", "reason", "candidates"}


class FakeSvc:
    def __init__(self, settings=None):
        self.settings = dict(settings or {})

    def setting(self, key, default):
        return self.settings.get(key, default)

    def requester(self, rtype, **_kw):
        return {"type": rtype, "profile": "default", "platform": "slack", "session_key": "s", "user_id": "U1"}


def run(screens, start, items, args, settings=None, clock=None):
    clock = clock or FakeClock()
    page = FakePage(screens, start, clock)
    vault = FakeVault(page, items)
    flow = login_flow.LoginFlow(FakeSvc(settings), page=page, vault=vault, clock=clock, sleep=clock.sleep)
    out = json.loads(flow.run(args))
    assert set(out) <= RESULT_KEYS
    return out, page, vault


def one_screen():
    return {"login": Screen(SITE + "/login?next=%2Fhome#top", {"id_field", "pw"}, on_submit="home"),
            "home": Screen(SITE + "/home?x=1#y", set())}


def test_one_screen_login_types_the_id_fills_the_password_and_submits():
    out, page, vault = run(one_screen(), "login", [item("v1", SITE)], {"site": "login.example.invalid"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/home"}
    assert vault.fills == ["v1"]
    assert page.typed == [("login", "example-user@example.invalid", None)]


def two_step(pw_url=SITE + "/login/password"):
    return {"id": Screen(SITE + "/login", {"id_field"}, on_next="pw"),
            "pw": Screen(pw_url, {"pw"}, on_submit="home"),
            "home": Screen(SITE + "/home", set())}


def test_id_then_next_then_password_on_the_same_site():
    out, page, vault = run(two_step(), "id", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and out["final_url"] == SITE + "/home"
    assert page.typed[0][0] == "id" and ("id", "next", None) in page.clicks
    assert vault.fills == ["v1"]


def test_password_screen_on_another_origin_of_the_same_host():
    pw_site = "https://login.example.invalid:8443"
    screens = two_step(pw_url=pw_site + "/password")
    out, page, vault = run(screens, "id", [item("v1", pw_site)], {"site": "login.example.invalid"})
    assert out["outcome"] == "submitted" and vault.fills == ["v1"]


def test_page_on_another_host_is_origin_mismatch_and_nothing_is_typed_or_filled():
    screens = {"login": Screen("https://evil.example.invalid/login", {"id_field", "pw"}, on_submit="login")}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": False, "outcome": "origin_mismatch", "final_url": "https://evil.example.invalid/login"}
    assert vault.fills == [] and page.typed == []


def test_hermes_origin_refusal_maps_to_origin_mismatch():
    screens = {"login": Screen(SITE + ":444/login", {"id_field", "pw"}, on_submit="login")}
    out, _page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "origin_mismatch" and vault.fills == ["v1"]


def test_no_saved_login_for_the_site():
    out, _page, vault = run(one_screen(), "login", [item("v1", "https://other.example.invalid")],
                            {"site": "login.example.invalid"})
    assert out == {"success": False, "outcome": "no_login", "final_url": SITE + "/login"}
    assert vault.fills == []


def test_unknown_handle_is_no_login():
    out, _page, vault = run(one_screen(), "login", [item("v1", SITE)], {"handle": "nope"})
    assert out["outcome"] == "no_login" and vault.fills == []


def test_several_logins_for_the_site_are_ambiguous_with_masked_candidates_and_no_fill():
    items = [item("v1", SITE, "example-one@example.invalid"), item("v2", SITE, "example-two@example.invalid")]
    out, page, vault = run(one_screen(), "login", items, {"site": SITE})
    assert out["outcome"] == "ambiguous" and out["success"] is False
    assert out["candidates"] == [{"handle": "v1", "identifier_masked": "ex***@example.invalid"},
                                 {"handle": "v2", "identifier_masked": "ex***@example.invalid"}]
    assert vault.fills == [] and page.typed == []
    assert "example-one" not in json.dumps(out)


def test_choosing_one_of_several_by_handle_submits_that_one():
    items = [item("v1", SITE, "example-one@example.invalid"), item("v2", SITE, "example-two@example.invalid")]
    out, page, vault = run(one_screen(), "login", items, {"handle": "v2"})
    assert out["outcome"] == "submitted" and vault.fills == ["v2"]
    assert page.typed[0][1] == "example-two@example.invalid"


def code_screens(flags=("otp",)):
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="code"),
            "code": Screen(SITE + "/verify", set(flags), on_code="home"),
            "home": Screen(SITE + "/home", set())}


def test_code_screen_with_a_saved_key_enters_the_code_through_hermes_and_submits():
    out, page, vault = run(code_screens(), "login", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/home"}
    assert vault.codes == ["v1"] and ("code", "submit", None) in page.clicks


def test_code_field_labelled_only_in_korean_is_marked_before_hermes_enters_the_code():
    out, page, vault = run(code_screens(("otp_unlabeled",)), "login", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and page.marked_otp and vault.codes == ["v1"]


def test_code_screen_after_the_password_without_a_saved_key_ends_submitted_and_enters_nothing():
    out, page, vault = run(code_screens(), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/verify"}
    assert vault.codes == [] and not page.marked_otp


def after_password(flags, **kw):
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="next"),
            "next": Screen(SITE + "/login/next", set(flags), **kw),
            "home": Screen(SITE + "/home", set())}


def test_wrong_password_screen_ends_submitted_and_the_field_is_left_as_it_is():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="error"),
               "error": Screen(SITE + "/login", {"id_field", "pw", "error"})}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/login"}
    assert vault.fills == ["v1"] and page.state()["secret_empty"] is False


def test_password_screen_that_does_not_move_on_ends_submitted_after_one_wait():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit=None)}
    clock = FakeClock()
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"}, clock=clock)
    assert out["outcome"] == "submitted" and vault.fills == ["v1"]
    assert page.calls.count("wait_change") == 1 and clock.now - 1000.0 == login_flow.STEP_WAIT_S


@pytest.mark.parametrize("flags", [{"captcha", "pw"}, set(), {"error"}, {"chooser"}])
def test_any_screen_after_the_password_ends_submitted_without_pressing_anything(flags):
    out, page, vault = run(after_password(flags, on_account="home"), "login", [item("v1", SITE)],
                           {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/login/next"}
    assert vault.fills == ["v1"] and vault.codes == []
    assert [c for c in page.clicks if c[0] == "next"] == [] and page.enters == 0


def test_a_screen_without_any_field_before_the_password_is_for_a_human():
    """An approval wait or a notice is known only by its words, which the tool does not read."""
    screens = {"wait": Screen(SITE + "/login", set()), "home": Screen(SITE + "/home", set())}
    out, page, vault = run(screens, "wait", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": False, "outcome": "needs_human", "human_check": "unknown", "final_url": SITE + "/login"}
    assert vault.fills == [] and page.clicks == [] and page.enters == 0


def test_fields_inside_a_frame_are_still_no_field():
    screens = {"frame": Screen(SITE + "/login", {"iframe"})}
    out, _page, vault = run(screens, "frame", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "no_field" and vault.fills == []


def test_account_chooser_tile_is_picked_then_the_password_screen():
    screens = {"choose": Screen(SITE + "/choose", {"chooser"}, on_account="pw"),
               "pw": Screen(SITE + "/pw", {"pw"}, on_submit="home"), "home": Screen(SITE + "/home", set())}
    out, page, _vault = run(screens, "choose", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and ("choose", "account", None) in page.clicks


def test_prefilled_id_is_not_typed_again():
    screens = {"id": Screen(SITE + "/login", {"id_field"}, on_next="pw", id_prefilled=True),
               "pw": Screen(SITE + "/pw", {"pw"}, on_submit="home"), "home": Screen(SITE + "/home", set())}
    out, page, _vault = run(screens, "id", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and page.typed == []


def test_screen_sent_only_by_enter_is_submitted_with_enter():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="home", enter_only=True),
               "home": Screen(SITE + "/home", set())}
    out, page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "submitted" and page.enters == 1


def test_new_password_field_is_not_filled_without_the_site_hint():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw", "pw_new_only"}, on_submit="home"),
               "home": Screen(SITE + "/home", set())}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "no_field" and not page.new_password_allowed and vault.fills == []


def test_new_password_field_is_filled_when_the_site_hint_allows_it():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw", "pw_new_only"}, on_submit="home"),
               "home": Screen(SITE + "/home", set())}
    hints = {"login_hints": {SITE: {"allow_new_password": True}}}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"}, settings=hints)
    assert out["outcome"] == "submitted" and page.new_password_allowed and vault.fills == ["v1"]


def test_login_fields_inside_an_iframe_are_no_field():
    screens = {"login": Screen(SITE + "/login", {"iframe"})}
    out, _page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "no_field" and vault.fills == []


def test_a_screen_read_without_an_address_after_the_password_ends_submitted():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="blank"),
               "blank": Screen("", set(), on_submit=None)}
    out, _page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"},
                             settings={"login_timeout_seconds": 20})
    assert out["outcome"] == "submitted"


def test_success_url_pattern_is_accepted_and_not_waited_for():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="mid"),
               "mid": Screen(SITE + "/mid", set())}
    clock = FakeClock()
    hints = {"login_hints": {SITE: {"success_url_pattern": "/home$", "submit_selector": "#send"}},
             "login_timeout_seconds": 20}
    out, page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"}, settings=hints, clock=clock)
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/mid"}
    assert ("login", "submit", "#send") in page.clicks  # the rest of the entry is still used
    assert clock.now - 1000.0 < login_flow.STEP_WAIT_S


def test_a_redirect_to_another_host_mid_flow_stops_before_the_id_is_typed_there():
    screens = {"start": Screen(SITE + "/start", {"chooser"}, on_account="evil"),
               "evil": Screen("https://evil.example.invalid/login", {"id_field", "pw"}, on_submit="evil")}
    out, page, vault = run(screens, "start", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "origin_mismatch"
    assert page.typed == [] and vault.fills == []


def test_after_the_password_a_move_to_another_host_ends_submitted_with_that_address():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="app"),
               "app": Screen("https://app.example.invalid/dashboard?session=x", set())}
    out, _page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "submitted", "final_url": "https://app.example.invalid/dashboard"}


# -- the page address in the result ------------------------------------------------------------------------------------
@pytest.mark.parametrize("url, want", [
    ("https://user:pw@login.example.invalid:8443/home?q=1#x", "https://login.example.invalid:8443/home"),
    ("https://user@Login.Example.invalid/", "https://login.example.invalid/"),
    ("http://127.0.0.1:8080", "http://127.0.0.1:8080/"),
    ("https://[::1]:9/a", "https://[::1]:9/a"),
])
def test_page_address_drops_user_info_query_and_fragment(url, want):
    assert login_flow.page_address(url) == want


def test_origin_of_drops_user_info():
    assert login_flow.origin_of("https://user:pw@login.example.invalid:8443/x") == "https://login.example.invalid:8443"
