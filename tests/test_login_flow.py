"""``secure_input_login`` flow (criteria 2-1 to 2-3) against a scripted page and a fake Hermes vault.

The real page driver and Hermes' own browser_vault are exercised by ``scripts/live_login_flow.py``; here the
decisions are fixed: which login, which step, which outcome, and that every non-success end clears the fields.
"""

from __future__ import annotations

import json

import pytest

from helpers.fake_login_page import FakeClock, FakePage, FakeVault, Screen, item
from secure_input import login_flow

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
    assert out == {"success": True, "outcome": "ok", "final_url": SITE + "/home"}
    assert vault.fills == ["v1"]
    assert page.typed == [("login", "example-user@example.invalid", None)]
    assert page.cleared == 0


def two_step(pw_url=SITE + "/login/password"):
    return {"id": Screen(SITE + "/login", {"id_field"}, on_next="pw"),
            "pw": Screen(pw_url, {"pw"}, on_submit="home"),
            "home": Screen(SITE + "/home", set())}


def test_id_then_next_then_password_on_the_same_site():
    out, page, vault = run(two_step(), "id", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "ok" and out["final_url"] == SITE + "/home"
    assert page.typed[0][0] == "id" and ("id", "next", None) in page.clicks
    assert vault.fills == ["v1"]


def test_password_screen_on_another_origin_of_the_same_host():
    pw_site = "https://login.example.invalid:8443"
    screens = two_step(pw_url=pw_site + "/password")
    out, page, vault = run(screens, "id", [item("v1", pw_site)], {"site": "login.example.invalid"})
    assert out["outcome"] == "ok" and vault.fills == ["v1"]


def test_page_on_another_host_is_origin_mismatch_and_nothing_is_typed_or_filled():
    screens = {"login": Screen("https://evil.example.invalid/login", {"id_field", "pw"}, on_submit="login")}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": False, "outcome": "origin_mismatch", "final_url": "https://evil.example.invalid/login"}
    assert vault.fills == [] and page.typed == [] and page.cleared == 1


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


def test_choosing_one_of_several_by_handle_logs_in():
    items = [item("v1", SITE, "example-one@example.invalid"), item("v2", SITE, "example-two@example.invalid")]
    out, page, vault = run(one_screen(), "login", items, {"handle": "v2"})
    assert out["outcome"] == "ok" and vault.fills == ["v2"]
    assert page.typed[0][1] == "example-two@example.invalid"


def code_screens(flags=("otp",)):
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="code"),
            "code": Screen(SITE + "/verify", set(flags), on_code="home"),
            "home": Screen(SITE + "/home", set())}


def test_code_screen_with_a_saved_key_enters_the_code_through_hermes_and_submits():
    out, page, vault = run(code_screens(), "login", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out["outcome"] == "ok" and vault.codes == ["v1"]
    assert ("code", "submit", None) in page.clicks


def test_code_field_labelled_only_in_korean_is_marked_before_hermes_enters_the_code():
    out, page, vault = run(code_screens(("otp_unlabeled",)), "login", [item("v1", SITE, otp=True)], {"handle": "v1"})
    assert out["outcome"] == "ok" and page.marked_otp and vault.codes == ["v1"]


def test_code_screen_without_a_saved_key_stops_for_a_human_and_clears():
    out, page, vault = run(code_screens(), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": False, "outcome": "needs_human", "human_check": "code_without_key",
                   "final_url": SITE + "/verify"}
    assert vault.codes == [] and page.cleared == 1 and page.state()["secret_empty"]


def after_password(flags, **kw):
    return {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="next"),
            "next": Screen(SITE + "/login/next", set(flags), **kw),
            "home": Screen(SITE + "/home", set())}


def test_wrong_password_stays_on_the_screen_with_an_error_and_is_rejected_with_the_field_cleared():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="error"),
               "error": Screen(SITE + "/login", {"id_field", "pw", "error"})}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": False, "outcome": "rejected", "final_url": SITE + "/login"}
    assert vault.fills == ["v1"] and page.cleared == 1 and page.state()["secret_empty"]


def test_password_screen_that_does_not_move_on_is_rejected():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit=None)}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "rejected" and vault.fills == ["v1"] and page.cleared == 1


def test_captcha_after_submit_stops_for_a_human_and_clears():
    out, page, _vault = run(after_password({"captcha", "pw"}), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "needs_human" and out["human_check"] == "captcha"
    assert page.cleared == 1 and page.state()["secret_empty"]


def test_phone_approval_wait_stops_for_a_human_and_clears():
    out, page, _vault = run(after_password({"approval"}), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "needs_human" and out["human_check"] == "device_approval"
    assert page.cleared == 1 and page.state()["secret_empty"]


def test_stay_signed_in_screen_is_answered_and_the_login_ends_ok():
    out, page, _vault = run(after_password({"stay"}, on_stay="home"), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "ok" and ("next", "stay", None) in page.clicks and page.cleared == 0


def test_account_chooser_tile_is_picked_then_the_password_screen():
    screens = {"choose": Screen(SITE + "/choose", {"chooser"}, on_account="pw"),
               "pw": Screen(SITE + "/pw", {"pw"}, on_submit="home"), "home": Screen(SITE + "/home", set())}
    out, page, _vault = run(screens, "choose", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "ok" and ("choose", "account", None) in page.clicks


def test_prefilled_id_is_not_typed_again():
    screens = {"id": Screen(SITE + "/login", {"id_field"}, on_next="pw", id_prefilled=True),
               "pw": Screen(SITE + "/pw", {"pw"}, on_submit="home"), "home": Screen(SITE + "/home", set())}
    out, page, _vault = run(screens, "id", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "ok" and page.typed == []


def test_screen_sent_only_by_enter_is_submitted_with_enter():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="home", enter_only=True),
               "home": Screen(SITE + "/home", set())}
    out, page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "ok" and page.enters == 1


def test_new_password_field_is_not_filled_without_the_site_hint():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw", "pw_new_only"}, on_submit="home"),
               "home": Screen(SITE + "/home", set())}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "no_field" and not page.new_password_allowed


def test_new_password_field_is_filled_when_the_site_hint_allows_it():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw", "pw_new_only"}, on_submit="home"),
               "home": Screen(SITE + "/home", set())}
    hints = {"login_hints": {SITE: {"allow_new_password": True}}}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"}, settings=hints)
    assert out["outcome"] == "ok" and page.new_password_allowed and vault.fills == ["v1"]


def test_login_fields_inside_an_iframe_are_no_field():
    screens = {"login": Screen(SITE + "/login", {"iframe"})}
    out, page, vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "no_field" and vault.fills == [] and page.cleared == 1


def test_a_screen_read_without_an_address_is_not_taken_for_success():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="blank"),
               "blank": Screen("", set(), on_submit=None)}
    out, page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"},
                            settings={"login_timeout_seconds": 20})
    assert out["outcome"] == "timeout" and page.cleared == 1


def test_an_error_screen_without_fields_after_the_password_is_rejected():
    out, page, _vault = run(after_password({"error"}), "login", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "rejected" and page.cleared == 1


def test_success_url_pattern_holds_ok_until_the_address_matches():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="mid"),
               "mid": Screen(SITE + "/mid", set())}
    hints = {"login_hints": {SITE: {"success_url_pattern": "/home$"}}, "login_timeout_seconds": 20}
    out, page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"}, settings=hints)
    assert out["outcome"] in ("timeout", "needs_human") and page.cleared == 1


def test_a_redirect_to_another_host_mid_flow_stops_before_the_id_is_typed_there():
    screens = {"start": Screen(SITE + "/start", {"chooser"}, on_account="evil"),
               "evil": Screen("https://evil.example.invalid/login", {"id_field", "pw"}, on_submit="evil")}
    out, page, vault = run(screens, "start", [item("v1", SITE)], {"handle": "v1"})
    assert out["outcome"] == "origin_mismatch"
    assert page.typed == [] and vault.fills == [] and page.cleared == 1


def test_after_the_password_a_move_to_another_host_is_the_signed_in_site():
    screens = {"login": Screen(SITE + "/login", {"id_field", "pw"}, on_submit="app"),
               "app": Screen("https://app.example.invalid/dashboard?session=x", set())}
    out, _page, _vault = run(screens, "login", [item("v1", SITE)], {"handle": "v1"})
    assert out == {"success": True, "outcome": "ok", "final_url": "https://app.example.invalid/dashboard"}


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
