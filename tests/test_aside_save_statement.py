"""The ``save`` statement's own JavaScript (``secure_input.aside.build_statement``), run in node against a stand-in
of Aside's vault screen (``helpers/vault_screen.mjs``) whose list filter is Aside's (substring of title, user name or
any address). The verdict is the store module's own (``aside_vault._match`` / ``_decide`` / ``STOP_WORDS``).

These tests need ``node`` on ``PATH``; without it they are skipped (the fake ``aside`` tests still cover the store).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from secure_input import aside
from secure_input.stores import aside_vault

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")
SCREEN = Path(__file__).parent / "helpers" / "vault_screen.mjs"
H = "admin.example.invalid"
LABEL = "hermes-secure-input-test-statement"
NEW = "example-new-password"


def item(iid, title, user, *urls, **kw):
    return dict({"id": iid, "title": title, "user": user, "urls": list(urls), "password": "old-" + iid}, **kw)


MINE_OTHER = item("h-other", "example-intranet", "example-other-user", f"https://{H}/login")


def run(tmp_path, items, ident, *, overwrite, search=True):
    line = aside.build_statement("save", args={"label": LABEL, "origin": f"https://{H}", "host": H,
                                               "identifier": ident, "password": NEW, "otp": ""},
                                 search=search, overwrite=overwrite)
    (tmp_path / "s.js").write_text(line)
    (tmp_path / "i.json").write_text(json.dumps(items))
    p = subprocess.run([str(NODE), str(SCREEN), str(tmp_path / "s.js"), str(tmp_path / "i.json")], capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-500:]
    got = json.loads(p.stdout)
    marks = aside._marks("\n".join(got["marks"]))
    assert "ERR" not in marks, got["marks"]
    host_ids = {i["id"] for i in items if any(u.split("/")[2] == H for u in i["urls"])}
    action = aside_vault._match(got["events"], label=LABEL, host_ids=host_ids)
    stop = (marks.get("STOP") or [None])[-1]
    if action is None and stop is not None:
        verdict = {"saved": False, "error": aside_vault.STOP_WORDS.get(stop, "internal_error")}
    else:
        verdict = aside_vault._decide("vault" if action else None, action)
    return verdict, got, marks


@pytest.mark.parametrize("overwrite", [True, False])
def test_other_site_item_with_the_id_holding_the_host_is_not_counted(tmp_path, overwrite):
    ident = f"me@{H}"
    x = item("x", "example-chat", ident, "https://chat.other.example.invalid/")
    verdict, got, marks = run(tmp_path, [MINE_OTHER, x], ident, overwrite=overwrite)
    assert verdict == {"saved": True, "replaced": False, "error": None}
    assert got["changed"] == ["new-2"] and marks["CAND"] == ["1"] and marks["SAME"] == ["0"]


@pytest.mark.parametrize("x_url", [f"https://sub.{H}/", f"https://not{H}/"])
def test_other_site_item_whose_address_holds_the_host_is_not_edited(tmp_path, x_url):
    x = item("x", "example-shop", "example-buyer", x_url)
    verdict, got, _ = run(tmp_path, [MINE_OTHER, x], "example-buyer", overwrite=True)
    assert verdict["saved"] is True and verdict["replaced"] is False and "x" not in got["changed"]


def test_two_other_site_items_are_not_ambiguous(tmp_path):
    ident = f"me@{H}"
    xs = [item("x1", "example-chat", ident, "https://chat.other.example.invalid/"),
          item("x2", "example-mail", ident, "https://mail.other.example.invalid/")]
    verdict, got, _ = run(tmp_path, [MINE_OTHER] + xs, ident, overwrite=True)
    assert verdict == {"saved": True, "replaced": False, "error": None} and got["opened"] == ["x1", "x2"]


@pytest.mark.parametrize("order", ["host_first", "host_last"])
def test_only_the_host_item_is_edited_and_it_is_checked_last(tmp_path, order):
    ident = f"me@{H}"
    mine = item("mine", "example-mine", ident, f"https://{H}/")
    x = item("x", "example-chat", ident, "https://chat.other.example.invalid/")
    items = [mine, x] if order == "host_first" else [x, mine]
    verdict, got, _ = run(tmp_path, items, ident, overwrite=True)
    assert verdict == {"saved": True, "replaced": True, "error": None}
    assert got["changed"] == ["mine"] and got["opened"][-1] == "mine"


def test_a_title_that_looks_like_the_site_address_does_not_count(tmp_path):
    ident = f"me@{H}"
    x = item("x", f"https://{H}/", ident, "https://chat.other.example.invalid/")
    verdict, got, _ = run(tmp_path, [MINE_OTHER, x], ident, overwrite=True)
    assert verdict["replaced"] is False and "x" not in got["changed"]


@pytest.mark.parametrize("overwrite, n_mine, word", [(False, 1, "exists"), (True, 2, "ambiguous")])
def test_host_items_with_the_id_still_refuse(tmp_path, overwrite, n_mine, word):
    ident = f"me@{H}"
    mine = [item(f"m{i}", f"example-mine-{i}", ident, f"https://{H}/") for i in range(n_mine)]
    x = item("x", "example-chat", ident, "https://chat.other.example.invalid/")
    verdict, got, _ = run(tmp_path, [x] + mine, ident, overwrite=overwrite)
    assert verdict == {"saved": False, "error": word} and got["events"] == []


@pytest.mark.parametrize("case", ["exists", "ambiguous", "unverified"])
def test_a_stop_closes_the_edit_form_it_opened(tmp_path, case):
    """Measured on the real screen: closing the tab right after a candidate's edit form (open, or closed with
    Cancel) left that form's user name in the profile's Sessions files. A stop after a form was opened goes to
    the vault page again first."""
    ident = f"me@{H}"
    mine = [item(f"m{i}", f"example-mine-{i}", ident, f"https://{H}/") for i in range(2 if case == "ambiguous" else 1)]
    x = item("x", "example-chat", ident, "https://chat.other.example.invalid/", hidden_urls=case == "unverified")
    verdict, got, marks = run(tmp_path, mine + [x], ident, overwrite=case != "exists")
    assert marks["STOP"] == [case] and got["events"] == []
    assert got["final_screen"] == "list"


def test_an_unreadable_address_stops_without_writing(tmp_path):
    ident = f"me@{H}"
    x = item("x", "example-chat", ident, "https://chat.other.example.invalid/", hidden_urls=True)
    verdict, got, marks = run(tmp_path, [MINE_OTHER, x], ident, overwrite=True)
    assert verdict == {"saved": False, "error": "internal_error"} and got["events"] == []
    assert marks["STOP"] == ["unverified"]


def test_more_candidates_than_the_limit_stop_before_opening_any(tmp_path):
    ident = f"me@{H}"
    xs = [item(f"x{i}", f"example-site-{i}", ident, f"https://site{i}.other.example.invalid/")
          for i in range(aside.MAX_SAME_ID_CANDIDATES + 1)]
    verdict, got, _ = run(tmp_path, [MINE_OTHER] + xs, ident, overwrite=True)
    assert verdict == {"saved": False, "error": "internal_error"}
    assert got["events"] == [] and got["opened"] == []


def test_without_a_search_nothing_is_opened(tmp_path):
    ident = f"me@{H}"
    x = item("x", "example-chat", ident, "https://chat.other.example.invalid/")
    verdict, got, _ = run(tmp_path, [x], ident, overwrite=True, search=False)
    assert verdict["saved"] is True and got["opened"] == [] and got["changed"] == ["new-1"]
