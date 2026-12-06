"""The fake login pages of scripts/live_login_flow.py: the table of 14 screen shapes and the server that serves them.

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

EXPECTED = {1: "ok", 2: "ok", 3: "ok", 4: "ok", 5: "ok", 6: "no_field", 7: "ok", 8: "ok", 9: "rejected",
            10: "needs_human", 11: "needs_human", 12: "ok", 13: "ok", 14: "ok"}


def test_the_table_fixes_the_14_shapes_and_their_expected_outcomes():
    main = {int(k): v["expected"] for k, v in CASES.items() if not v.get("extra")}
    assert main == EXPECTED
    assert CASES["10"]["human_check"] == "captcha" and CASES["11"]["human_check"] == "device_approval"
    assert [int(k) for k, v in CASES.items() if v.get("clear_check")] == [9, 10, 11, 15]
    assert CASES["15"]["expected"] == "timeout" and CASES["15"]["timeout_s"] == 20


def test_every_page_is_served_and_names_only_example_values():
    for name in sorted(p.name for p in PAGES.glob("case*.html")):
        text = (PAGES / name).read_text()
        assert "@" not in text or "example" in text
    seen = []
    srv = LoginPageServer(lambda case, kind, value: seen.append((case, kind)) or True)
    srv.start()
    try:
        for n in EXPECTED:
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


@pytest.mark.parametrize("case", [3])
def test_the_login_of_case_3_is_saved_for_the_password_screen(case):
    srv = LoginPageServer(lambda *a: False)
    srv.start()
    try:
        assert srv.saved_origin(case) == srv.origin("alt") != srv.origin("main")
    finally:
        srv.stop()
