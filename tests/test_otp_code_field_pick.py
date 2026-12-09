"""``browser_credentials_enter_code`` on a code field with no structural mark (only a label, in any language).

The live acceptance run of 0.9.0 found that the tool then told the agent to stop the login. Now it numbers the page's
empty text fields (structure only) and: with one, marks it and asks Hermes again, so the person gets the code link
with a screenshot; with several, answers ``pick_code_field`` and takes ``field=<number>`` on the next call; with none,
tells the agent to hand the step to the person with ``browser_credentials_human_check``.

Hermes' real ``browser_vault`` handler runs; the page is faked at its page primitives (as in test_otp_flow.py) and
the plugin's page driver (``ExecPage`` numbering calls) is faked here.
"""

from __future__ import annotations

import json

import pytest

from helpers.browser_client import BrowserClient
from test_otp_flow import FakeAdapter, page, run_enter_code  # noqa: F401  (fixture reuse)
from test_plugin import FakeCtx, env, everything_sent, live_handle, run_bg  # noqa: F401  (fixture reuse)

UNMARKED = {"index": 0, "type": "text", "name": "n1", "label": "", "formIndex": 0}


@pytest.fixture
def numbering(monkeypatch, page):  # noqa: F811
    """The plugin's numbering calls on a page with ``count`` empty text fields; marking field N makes Hermes see a
    one-time-code field (what ``autocomplete=one-time-code`` does on a real page)."""
    from browser_credentials import login_flow

    state = {"count": 1, "numbered": 0, "marked": [], "cleared": 0}

    def code_candidates(self, badges=True):
        state["numbered"] += 1
        return state["count"]

    def mark_code_candidate(self, field):
        if field > state["count"]:
            return False
        state["marked"].append(field)
        page["controls"] = [dict(UNMARKED, autocomplete="one-time-code")]
        return True

    def clear_code_candidates(self):
        state["cleared"] += 1
        return True

    monkeypatch.setattr(login_flow.ExecPage, "code_candidates", code_candidates)
    monkeypatch.setattr(login_flow.ExecPage, "mark_code_candidate", mark_code_candidate)
    monkeypatch.setattr(login_flow.ExecPage, "clear_code_candidates", clear_code_candidates)
    page["controls"] = [dict(UNMARKED)]
    return state


def test_the_only_empty_field_gets_the_code_through_the_link(env, page, numbering, canary):  # noqa: F811
    svc = env()
    adapter = FakeAdapter()
    t, box = run_enter_code(svc, adapter)
    h = live_handle(svc)
    assert h.spec.kind == "otp_code"
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    assert c.submit({"kind": "otp_code", "code": canary}).status_code == 200
    t.join(30)
    res = json.loads(box["result"])
    assert res["success"] is True and res["filled_fields"] == 1 and res["code_field"] == "only_empty_field"
    assert numbering["marked"] == [1] and numbering["cleared"] == 1
    assert adapter.code_prompts == 0
    assert canary not in everything_sent(svc, [box["result"]])


def test_several_empty_fields_answer_pick_code_field_and_keep_the_numbers(env, page, numbering):  # noqa: F811
    numbering["count"] = 3
    svc = env()
    adapter = FakeAdapter()
    t, box = run_enter_code(svc, adapter)
    t.join(30)
    res = json.loads(box["result"])
    assert res["success"] is False and res["error_type"] == "pick_code_field" and res["fields"] == 3
    assert res["status"] == "asked" and res["next_action"] == "wait_for_chat_reply"
    assert "field=<번호>" in res["note"] and "채팅으로 묻지 마세요" in res["note"] and "멈추" not in res["note"]
    assert numbering["marked"] == [] and numbering["cleared"] == 0  # the numbers stay on the page for the person
    posted = " ".join(json.dumps(c[1], ensure_ascii=False) for c in svc.fake_slack.calls)
    assert "빨간 번호" in posted and "코드는 채팅에 쓰지 마세요" in posted  # the person is asked for a number only
    assert res["browser_credentials"]["request_id"] is None  # no code link yet


def test_the_picked_field_number_gets_the_code(env, page, numbering, canary):  # noqa: F811
    numbering["count"] = 3
    svc = env()
    adapter = FakeAdapter()
    t, box = run_enter_code(svc, adapter, {"field": 2})
    h = live_handle(svc)
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    assert c.submit({"kind": "otp_code", "code": canary}).status_code == 200
    t.join(30)
    res = json.loads(box["result"])
    assert res["success"] is True and res["code_field"] == "picked"
    assert numbering["marked"] == [2] and numbering["cleared"] == 1


def test_a_field_number_the_page_no_longer_has_numbers_again(env, page, numbering):  # noqa: F811
    numbering["count"] = 2
    svc = env()
    t, box = run_enter_code(svc, FakeAdapter(), {"field": 5})
    t.join(30)
    res = json.loads(box["result"])
    assert res["error_type"] == "pick_code_field" and res["fields"] == 2 and "5번" in res["note"]
    assert numbering["numbered"] == 1 and res["status"] == "asked"
    assert res["browser_credentials"]["request_id"] is None


def test_no_empty_field_hands_the_step_to_a_person(env, page, numbering):  # noqa: F811
    numbering["count"] = 0
    svc = env()
    t, box = run_enter_code(svc, FakeAdapter())
    t.join(30)
    res = json.loads(box["result"])
    assert res["error_type"] == "no_code_field"
    assert "browser_credentials_human_check" in res["note"] and "멈추세요" not in res["note"]


@pytest.mark.parametrize("bad", [0, -1, "x", True, None])
def test_a_bad_field_argument_is_ignored(env, page, numbering, bad):  # noqa: F811
    numbering["count"] = 2
    svc = env()
    t, box = run_enter_code(svc, FakeAdapter(), {"field": bad})
    t.join(30)
    res = json.loads(box["result"])
    assert res["error_type"] == "pick_code_field" and numbering["marked"] == []


def test_the_numbering_script_reads_no_words_and_no_values():
    from browser_credentials import login_flow
    js = login_flow.CODE_PICK_JS
    for word in ("innerText", "textContent", "aria-label", "placeholder", "labels", "return e.value"):
        assert word not in js
    assert "one-time-code" in js and "createTextNode(String(i + 1))" in js


def test_the_schema_offers_the_field_number():
    from browser_credentials.plugin import ENTER_CODE_SCHEMA
    prop = ENTER_CODE_SCHEMA["parameters"]["properties"]["field"]
    assert prop["type"] == "integer" and prop["minimum"] == 1
    assert ENTER_CODE_SCHEMA["parameters"]["required"] == []


def test_several_empty_fields_first_show_the_numbered_screenshot_to_the_agent(env, page, numbering, monkeypatch,
                                                                              tmp_path):  # noqa: F811
    from browser_credentials import screen_capture
    shot = tmp_path / "numbered.png"
    shot.write_bytes(b"\x89PNG fake")
    monkeypatch.setattr(screen_capture, "capture", lambda ctx, task_id, target, folder: {"path": str(shot),
                                                                                         "reason": None})
    numbering["count"] = 3
    svc = env()
    t, box = run_enter_code(svc, FakeAdapter())
    t.join(30)
    res = json.loads(box["result"])
    assert res["error_type"] == "pick_code_field" and res["status"] == "look" and res["fields"] == 3
    assert res["capture_file"] == str(shot) and "vision_analyze" in res["note"] and "field=<번호>" in res["note"]
    assert numbering["cleared"] == 0  # the numbers stay for the next call
    posted = " ".join(json.dumps(c[1], ensure_ascii=False) for c in svc.fake_slack.calls)
    assert "빨간 번호" not in posted  # nobody was asked: the agent looks first


def test_a_plain_password_on_screen_asks_the_person_instead(env, page, numbering, monkeypatch, tmp_path):  # noqa: F811
    from browser_credentials import screen_capture
    monkeypatch.setattr(screen_capture, "capture", lambda ctx, task_id, target, folder: {
        "path": None, "reason": "plain_secret_visible"})
    numbering["count"] = 2
    svc = env()
    t, box = run_enter_code(svc, FakeAdapter())
    t.join(30)
    res = json.loads(box["result"])
    assert res["error_type"] == "pick_code_field" and res["status"] != "look" and "capture_file" not in res
