"""The texts of requirement 7-7 to 7-9 (docs/protocol.md 11, 13): the failure line on a link message that stays
open, the failed attempts in the end result, and the tool note of a request a store-side failure ended.
Each new text also goes through Hermes' Slack formatting unchanged where it names a vault id or a tool.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials.launcher import Outcome
from browser_credentials.notify import (LinkCard, SlackNotifier, SlackTarget, TextNotifier, attempt_line, attempts_text,
                                 result_text)
from browser_credentials.plugin import BrowserCredentials
from test_plugin import FakeCtx, FakeHandle, FakeSlack

VAULT = "1a2b3c4d"
ORIGIN = "https://admin.example.invalid"
CARD = LinkCard(kind="login", label="admin", purpose="관리 화면 로그인", target_profile="default",
                url="https://box.example.invalid:10000/tok/", origin=ORIGIN,
                stores=({"store": "aside_vault", "selected": True, "fixed": True, "by": "default", "reason": None,
                         "needed": False},))


def ev(**over):
    d = {"event": "attempt_failed", "attempt": 2, "error_code": "store_unavailable",
         "stores": [{"store": "aside_vault", "error": "aside_not_running"}], "failures": 1, "left": 4,
         "retryable": True}
    d.update(over)
    return d


def test_attempt_line_says_which_try_why_and_that_the_page_takes_another():
    line = attempt_line(ev())
    assert line == ("2번째 제출을 저장하지 못했습니다(사유 Aside 금고: aside_not_running). "
                    "같은 페이지에서 다시 보낼 수 있습니다. 남은 시도 4번.")


def test_attempt_line_without_stores_names_the_answer_word():
    line = attempt_line(ev(attempt=1, error_code="invalid_payload", stores=[], failures=1, left=4))
    assert "1번째 제출" in line and "invalid_payload" in line and "남은 시도 4번" in line


def test_slack_link_update_keeps_the_button_and_adds_the_line():
    slack = FakeSlack()
    n = SlackNotifier(SlackTarget("C1", "1795.1", slack), None)
    ref = n.post_link(CARD)
    n.update_link(ref, CARD, attempt_line(ev()))
    method, kw = slack.calls[-1]
    assert method == "chat_update" and kw["ts"] == ref.ts
    assert any(b["type"] == "actions" and b["elements"][0]["url"] == CARD.url for b in kw["blocks"])
    assert "aside_not_running" in json.dumps(kw["blocks"], ensure_ascii=False)
    n.update_link(ref, CARD, attempt_line(ev(attempt=3)))  # the same message again: never two failure lines
    assert json.dumps(slack.calls[-1][1]["blocks"], ensure_ascii=False).count("번째 제출") == 1


def test_text_link_update_edits_the_message_with_the_link_and_the_line():
    ctx = FakeCtx()
    n = TextNotifier(ctx.post_message)
    ref = n.post_link(CARD)
    n.update_link(ref, CARD, attempt_line(ev()))
    (edit,) = ctx.handles[0].edits
    assert CARD.url in edit and edit.endswith(attempt_line(ev()))


def test_end_result_lists_the_failed_attempts_in_order():
    meta = {"reason": "too_many_attempts", "attempts": [
        {"attempt": 1, "error_code": "storage_failed", "stores": [{"store": "aside_vault", "error": "busy"}]},
        {"attempt": 2, "error_code": "invalid_payload", "stores": []}]}
    text = result_text(CARD, "failed", meta)
    assert attempts_text(meta["attempts"]) in text
    assert text.index("1번째") < text.index("2번째")
    assert attempts_text([]) == ""


def svc():
    return BrowserCredentials(FakeCtx(), hermes_root=lambda: "/nonexistent", settings=lambda k, d: d)


@pytest.mark.parametrize("word, needles", [
    ("vault_locked", ("`browser_credentials_unlock`", "`aside`", "새 요청")),
    ("vault_state_unknown", ("`browser_credentials_unlock`", "새 요청")),
    ("aside_not_running", ("Aside 앱", "새 요청")),
])
def test_tool_note_of_a_request_a_store_side_failure_ended(word, needles):
    out = Outcome("failed", {"reason": word, "attempts": [
        {"attempt": 1, "error_code": "store_failed", "stores": [{"store": "aside_vault", "error": word}]}]})
    res = json.loads(svc().result(kind="login", label="admin", target_profile="default", origin=ORIGIN,
                                  outcome=out))
    assert res["status"] == "failed" and res["reason"] == word
    assert res["attempts"] == out.meta["attempts"]
    for n in needles:
        assert n in res["note"], (n, res["note"])
    assert res["note"].count("Aside 금고") <= 2  # not the store sentence on top of the end sentence


def _slack_format(text: str) -> str:
    from plugins.platforms.slack.adapter import SlackAdapter
    return SlackAdapter.__new__(SlackAdapter).format_message(text)


def test_new_texts_keep_vault_ids_tool_names_and_words_through_slack_formatting():
    from browser_credentials import notify
    texts = [attempt_line(ev(stores=[{"store": "aside_vault", "error": "vault_locked"}])),
             attempts_text([{"attempt": 1, "error_code": "store_failed",
                             "stores": [{"store": "aside_vault", "error": "vault_locked"}]}]),
             *[notify.end_note(w, vault=VAULT) for w in ("vault_locked", "vault_state_unknown", "aside_not_running",
                                                         "aside_not_found", "keychain_locked")]]
    from browser_credentials.plugin import ASIDE_PRECHECK_COMMAND_TEXTS, ASIDE_PRECHECK_NOTES  # 7-3, 7-4
    texts += [*ASIDE_PRECHECK_NOTES.values(), *ASIDE_PRECHECK_COMMAND_TEXTS.values(),
              notify.ASIDE_EXCLUDED_TEXT.format(n=1)]
    for text in texts:
        out = _slack_format(text)
        for needle in ("browser_credentials_unlock", VAULT, "vault_locked", "aside_not_running", "`aside`",
                       "`target`", "`aside-unlock`", "Aside 금고 1개"):
            if needle in text:
                assert needle in out, (needle, out)
