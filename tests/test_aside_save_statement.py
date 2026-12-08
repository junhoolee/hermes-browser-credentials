"""The ``save`` statement's own JavaScript (``browser_credentials.aside.build_statement``), run in node against a stand-in
of Aside's vault screen (``helpers/vault_screen.mjs``) whose words are Japanese or German. The statement finds every
element by its structure (form id, input names, button types, menu order) and goes to the edit screens by address;
the same-id candidates are the item ids the vault account's index gives for the host (``aside.host_item_ids``). The
verdict is the store module's own (``aside_vault._match`` / ``_decide`` / ``STOP_WORDS``).

These tests need ``node`` on ``PATH``; without it they are skipped (the fake ``aside`` tests still cover the store).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from browser_credentials import aside
from browser_credentials.stores import aside_vault

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")
SCREEN = Path(__file__).parent / "helpers" / "vault_screen.mjs"
H = "admin.example.invalid"
LABEL = "browser-credentials-test-statement"
NEW = "example-new-password"
KEY = "EXAMPLEFAKEKEYAAA"
FIELDS = ["title", "loginPrimary.username", "loginPrimary.password", "loginPrimary.urls.0.url"]


def item(iid, title, user, *urls, **kw):
    return dict({"id": iid, "title": title, "user": user, "urls": list(urls), "password": "old-" + iid}, **kw)


MINE_OTHER = item("h-other", "example-intranet", "example-other-user", f"https://{H}/login")


def host_ids(items):
    """What the vault account's index gives for the host: the items with an address on exactly that host."""
    return [i["id"] for i in items if any(u.split("/")[2] == H for u in i["urls"])]


def run(tmp_path, items, ident, *, overwrite, candidates="index", lang="ja", variant="", otp=""):
    ids = host_ids(items) if candidates == "index" else candidates
    line = aside.build_statement("save", args={"label": LABEL, "origin": f"https://{H}", "host": H,
                                               "identifier": ident, "password": NEW, "otp": otp},
                                 candidates=ids, overwrite=overwrite)
    (tmp_path / "s.js").write_text(line)
    (tmp_path / "i.json").write_text(json.dumps(items))
    p = subprocess.run([str(NODE), str(SCREEN), str(tmp_path / "s.js"), str(tmp_path / "i.json"), lang, variant],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-500:]
    got = json.loads(p.stdout)
    marks = aside._marks("\n".join(got["marks"]))
    assert "ERR" not in marks, got["marks"]
    action = aside_vault._match(got["events"], label=LABEL, host_ids=set(host_ids(items)))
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
    assert got["opened"] == ["h-other"]  # another site's item is never a candidate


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
    assert verdict == {"saved": True, "replaced": False, "error": None} and got["opened"] == ["h-other"]


@pytest.mark.parametrize("order", ["host_first", "host_last"])
def test_only_the_host_item_is_edited_and_it_is_checked_last(tmp_path, order):
    ident = f"me@{H}"
    mine = item("mine", "example-mine", ident, f"https://{H}/")
    other_user = item("o", "example-other", "example-other-user", f"https://{H}/")
    items = [mine, other_user] if order == "host_first" else [other_user, mine]
    verdict, got, _ = run(tmp_path, items, ident, overwrite=True)
    assert verdict == {"saved": True, "replaced": True, "error": None}
    assert got["changed"] == ["mine"] and got["opened"][-1] == "mine"
    assert got["typed"] == ["loginPrimary.password"]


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
    assert verdict == {"saved": False, "error": word} and got["events"] == [] and got["typed"] == []


@pytest.mark.parametrize("case", ["exists", "ambiguous", "unverified"])
def test_a_stop_closes_the_edit_form_it_opened(tmp_path, case):
    """Measured on the real screen: closing the tab right after a candidate's edit form (open, or closed with
    Cancel) left that form's user name in the profile's Sessions files. A stop after a form was opened goes to
    the vault page again first."""
    ident = f"me@{H}"
    mine = [item(f"m{i}", f"example-mine-{i}", ident, f"https://{H}/", hidden_urls=case == "unverified")
            for i in range(2 if case == "ambiguous" else 1)]
    verdict, got, marks = run(tmp_path, mine, ident, overwrite=case != "exists")
    assert marks["STOP"] == [case] and got["events"] == []
    assert got["final_screen"] == "list"


def test_an_unreadable_address_stops_without_writing(tmp_path):
    ident = f"me@{H}"
    x = item("x", "example-chat", "example-buyer", f"https://{H}/", hidden_urls=True)
    verdict, got, marks = run(tmp_path, [MINE_OTHER, x], ident, overwrite=True)
    assert verdict == {"saved": False, "error": "internal_error"} and got["events"] == []
    assert marks["STOP"] == ["unverified"] and got["typed"] == []


def test_more_candidates_than_the_limit_stop_before_opening_any(tmp_path):
    ident = f"me@{H}"
    xs = [item(f"x{i}", f"example-site-{i}", f"example-user-{i}", f"https://{H}/")
          for i in range(aside.MAX_SAME_ID_CANDIDATES + 1)]
    verdict, got, _ = run(tmp_path, xs, ident, overwrite=True)
    assert verdict == {"saved": False, "error": "internal_error"}
    assert got["events"] == [] and got["opened"] == []


def test_an_unreadable_index_stops_before_opening_any(tmp_path):
    verdict, got, marks = run(tmp_path, [MINE_OTHER], f"me@{H}", overwrite=True, candidates=None)
    assert verdict == {"saved": False, "error": "internal_error"} and marks["STOP"] == ["unverified"]
    assert got["opened"] == [] and got["typed"] == []


def test_without_a_host_item_nothing_is_opened(tmp_path):
    ident = f"me@{H}"
    x = item("x", "example-chat", "example-chat-user", "https://chat.other.example.invalid/")
    verdict, got, _ = run(tmp_path, [x], ident, overwrite=True)
    assert verdict["saved"] is True and got["opened"] == [] and got["changed"] == ["new-1"]
    assert got["typed"] == FIELDS


# -- the same statement on a screen in two languages -----------------------------------------------------------------
def _scenarios(tmp_path, lang):
    ident = f"me@{H}"
    mine = item("mine", "example-mine", ident, f"https://{H}/")
    out = {}
    for name, items, kw in (("add", [MINE_OTHER], {"overwrite": False}),
                            ("edit", [MINE_OTHER, mine], {"overwrite": True}),
                            ("same_id", [MINE_OTHER, mine], {"overwrite": False}),
                            ("otp", [], {"overwrite": False, "otp": KEY})):
        folder = tmp_path / lang / name
        folder.mkdir(parents=True)
        verdict, got, marks = run(folder, [dict(i) for i in items], ident, lang=lang, **kw)
        out[name] = {"verdict": verdict, "marks": [m for m in got["marks"] if m.startswith("M_")],
                     "typed": got["typed"], "opened": got["opened"], "otp": got["otp"]}
    return out


def test_aside_save_statement_two_languages(tmp_path):
    ja, de = _scenarios(tmp_path, "ja"), _scenarios(tmp_path, "de")
    assert ja == de
    common = ["M_CLOSED:0", "M_STATE:unlocked"]
    assert ja["add"]["marks"] == common + ["M_CAND:1", "M_SAME:0", "M_ACTION:add", "M_CLICKED:save", "M_DONE:ok"]
    assert ja["add"]["verdict"] == {"saved": True, "replaced": False, "error": None} and ja["add"]["typed"] == FIELDS
    assert ja["edit"]["marks"] == common + ["M_CAND:2", "M_SAME:1", "M_ACTION:edit", "M_CLICKED:save", "M_DONE:ok"]
    assert ja["edit"]["verdict"] == {"saved": True, "replaced": True, "error": None}
    assert ja["edit"]["typed"] == ["loginPrimary.password"] and ja["edit"]["opened"] == ["h-other", "mine"]
    assert ja["same_id"]["marks"] == common + ["M_CAND:2", "M_SAME:1", "M_STOP:exists", "M_DONE:ok"]
    assert ja["same_id"]["verdict"] == {"saved": False, "error": "exists"} and ja["same_id"]["typed"] == []
    assert ja["otp"]["marks"] == common + ["M_CAND:0", "M_SAME:0", "M_ACTION:add", "M_OTP:saved", "M_CLICKED:save",
                                           "M_DONE:ok"]
    assert ja["otp"]["otp"] == ["new-0"] and ja["otp"]["typed"] == FIELDS + ["sections.0.fields.1.value"]


@pytest.mark.parametrize("lang", ["ja", "de"])
@pytest.mark.parametrize("path", ["add", "edit"])
def test_aside_screen_changed_stops_before_typing(tmp_path, lang, path):
    ident = f"me@{H}"
    items = [item("mine", "example-mine", ident, f"https://{H}/")] if path == "edit" else []
    verdict, got, marks = run(tmp_path, items, ident, overwrite=True, lang=lang, variant="renamed")
    assert marks["STOP"] == ["screen_changed"] and "CLICKED" not in marks
    assert verdict == {"saved": False, "error": "screen_changed"}
    assert got["typed"] == [] and got["events"] == [] and got["final_screen"] == "list"


def test_an_otp_menu_of_another_length_is_not_pressed_and_the_login_is_still_saved(tmp_path):
    verdict, got, marks = run(tmp_path, [], f"me@{H}", overwrite=False, variant="menu7", otp=KEY)
    assert marks["OTP"] == ["none"] and verdict["saved"] is True and got["otp"] == []
    assert got["typed"] == FIELDS


def test_the_statement_names_no_screen_word():
    line = aside.build_statement("save", args={"label": LABEL, "origin": f"https://{H}", "host": H,
                                               "identifier": "me", "password": NEW, "otp": KEY},
                                 candidates=["a"], overwrite=True)
    for word in ("getByRole", "snapshot", "'Save'", "'Edit'", "Add item", "Website", "Username", "Search items",
                 "One-Time Password", "Add new section", "Add custom field"):
        assert word not in line
