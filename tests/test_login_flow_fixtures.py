"""The fake login pages of scripts/live_login_flow.py: the table of 15 screen shapes and the server that serves them.

The browser run itself needs Hermes' browser (scripts/live_login_flow.py); here the table and the server are fixed.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

import pytest

PAGES = Path(__file__).resolve().parent / "fixtures" / "login_pages"
sys.path.insert(0, str(PAGES))
from server import CASES, LoginPageServer  # noqa: E402

EXPECTED = {n: "submitted" for n in (1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 16)} | {6: "no_field"}


def test_the_table_fixes_the_15_shapes_and_their_expected_outcomes():
    main = {int(k): v["expected"] for k, v in CASES.items() if not v.get("extra")}
    assert main == EXPECTED
    assert not any("clear_check" in v or "human_check" in v for v in CASES.values())
    assert CASES["15"]["expected"] == "submitted" and CASES["15"]["timeout_s"] == 20
    assert CASES["16"]["then_click"] == "#later"


def test_case_16_change_later_sends_the_login_form_password_and_says_so_when_it_is_empty():
    text = (PAGES / "case16.html").read_text()
    assert text.count('type=password') == 4  # the login form's field and the box's three
    assert "post('later', {identifier: $('#u').value, password: $('#p').value})" in text
    assert "if (!$('#p').value) { fail(" in text


def test_every_page_is_served_and_names_only_example_values():
    for name in sorted(p.name for p in PAGES.glob("case*.html")):
        text = (PAGES / name).read_text()
        assert "@" not in text or "example" in text
    seen = []
    srv = LoginPageServer(lambda case, kind, value: seen.append((case, kind)) or True)
    srv.start()
    try:
        for n in sorted(EXPECTED):
            with urllib.request.urlopen(srv.url(n), timeout=5) as r:
                assert r.status == 200 and b"common.js" in r.read()
        with urllib.request.urlopen(f"{srv.origin('alt')}/c/03/password", timeout=5) as r:
            assert r.status == 200
        req = urllib.request.Request(srv.url(1) + "api/login", data=json.dumps({"password": "x"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.loads(r.read()) == {"ok": True, "kind": "login"}
        assert seen == [(1, "password")]
    finally:
        srv.stop()


@pytest.mark.parametrize("lang", ["ja", "de"])
def test_the_translated_pages_post_to_the_same_checker(lang):
    """The Japanese and German copies post to ``/<lang>/c/<NN>/api/<kind>`` (a relative address on a page under
    ``/<lang>/``). 0.9.0's server answered those posts 404, so a live run on a translated page never got signed in."""
    seen = []
    srv = LoginPageServer(lambda case, kind, value: seen.append((case, kind)) or True)
    srv.start()
    try:
        url = f"{srv.origin('main')}/{lang}/c/01/api/login"
        req = urllib.request.Request(url, data=json.dumps({"password": "x"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.loads(r.read()) == {"ok": True, "kind": "login"}
        assert seen == [(1, "password")]
    finally:
        srv.stop()


@pytest.mark.parametrize("case", [3])
def test_the_login_of_case_3_is_saved_for_the_password_screen(case):
    srv = LoginPageServer(lambda *a: False)
    srv.start()
    try:
        assert srv.saved_origin(case) == srv.origin("alt") != srv.origin("main")
    finally:
        srv.stop()
