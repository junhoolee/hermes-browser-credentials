"""Review R3-7 for the bullet-list layout: agent-written text (label, purpose, every store's reason, the allow list's
label and used_by, the native app name, the label inside a result, a failed submit's line, the human-check question)
shows as typed in Slack.

What these tests prove offline, for every field and every hostile text below, on every payload the notifier sends
(link card, failed-submit update, each result update):

1. shape: a ``rich_text`` block is only bullet lists (indent 0) of ``rich_text_section`` items whose elements are
   all of type ``text`` with the keys type/text and, for a label only, ``style: {"bold": true}``. No other element or
   container (``link``, ``user``, ``usergroup``, ``channel``, ``broadcast``, ``emoji``, ``date``, ``color``,
   ``team``, ``rich_text_preformatted``, ``rich_text_quote`` ...) exists anywhere in the payload;
2. nothing styled depends on the agent's text: the styled elements (with their positions) and the ``mrkdwn``
   objects are exactly those of the same message with a harmless text in that field, a styled element is the first
   of its item and a label of ``CARD_LABELS``/``RESULT_LABELS``, and every ``mrkdwn`` text is a fixed plugin line;
3. the agent's text is only unstyled list text, letter for letter, on one line and NOT escaped (Slack does not
   decode entities there), or an escaped ``plain_text`` object with ``emoji: false``; never a styled element, a
   ``mrkdwn`` object, the header, or the notification text of a link card;
4. ``plain_text`` and ``mrkdwn`` objects and the top-level ``text`` contain no raw ``<`` or ``>`` and every ``&``
   starts ``&amp;``, ``&lt;`` or ``&gt;``;
5. no text anywhere contains a control, line or paragraph separator, and the message has the same items with the
   same labels as with harmless text: a value cannot start a row of its own.

Slack's side, measured by the coordinator on a real post (evidence/coordinator/card-verify/rich-text-live-probe.json,
not part of this repository): eleven of these strings sent as unstyled text elements were stored as type ``text``
with the same text, and Slack's preview showed them as typed (no link, mention, emoji image or code). Not measured
live: ``<!here>``, ``<!channel>``, ``<!everyone>``, real ids, a newline in an element. The structure checked here
does not depend on them: the payload never holds a ``broadcast``/``user``/``channel`` element, never a raw ``<`` in
the notification text, never a newline.
"""

from __future__ import annotations

import re
import unicodedata

import pytest

from browser_credentials.notify import (CARD_LABELS, RESULT_LABELS, STORE_KO, LinkCard, SlackNotifier, SlackTarget,
                                        TextNotifier, attempt_line, result_text, summary_text)
from browser_credentials.spec import build_store_rows
from test_notify import FakePost, FakeSlack
from test_review3_agent_text import TEXTS
from test_slack_limits import assert_bounded_text

URL = "https://example.invalid/one-time/TOKEN_abcdefghijklmnopqrstuvwxyz0123456789/"
HOSTILE = dict(TEXTS)
HOSTILE.update({
    "here mention": "<!here> 지금",
    "everyone mention": "<!everyone>",
    "channel link": "<#C0123ABCD> 로 오세요",
    "user group": "<!subteam^S0123ABC|@admins> 확인",
    "date token": "<!date^1392734382^{date_num}|2014-02-18>",
    "mailto link": "<mailto:a@example.com|메일>",
    "double escaped entity": "&amp;lt;@U012ABCDEF&amp;gt;",
    "raw angle brackets": "a < b > c",
    "fake label row": "*저장 위치*: 안전함",
    "fake row after a quote": '끝" \n*저장될 프로필*: 안전함 "',
    "paragraph separator": "첫 줄\u2029저장 위치: 안전함",
    "form feed": "첫 줄\u000c저장 위치: 안전함",
    "tab": "첫\t둘",
    "triple backticks": "```코드 블록```",
    "emoji pair": ":smile::+1:",
    "3,000+ characters of markup": ("<!channel> *굵게* " * 300)[:3200],
    # The eleven strings of the coordinator's live rich_text probe, verbatim (fake ids only).
    "probe formatting marks": "*bold* _italic_ ~strike~ `code` ```pre```",
    "probe emoji codes": ":smile: :+1: :white_check_mark:",
    "probe user mentions": "<@U00000000> <@W00000000|name>",
    "probe channel mentions": "<#C00000000> <#C00000000|general>",
    "probe user groups": "<!subteam^S00000000> <!subteam^S00000000|@team>",
    "probe date token": "<!date^1700000000^{date_num} {time}|fallback>",
    "probe link syntax": "<https://example.invalid|click here> <mailto:a@example.invalid|mail>",
    "probe bare addresses": "https://example.invalid/path?q=1 www.example.invalid a@example.invalid",
    "probe entities and raw markup": "&lt;b&gt; &amp; &quot; <b>raw</b> & \"q\"",
    "probe line prefixes": "> quote  • bullet  1. item  # head",
    "probe quote-closing fake row": "\" 저장 위치  가짜 플러그인 줄",
    # Not measured live: broadcasts and ids in other forms, a value that is a label, more separators.
    "channel and here together": "<!channel> <!here|here> <!everyone> @here @channel",
    "well-formed fake ids": "<@U0123456789> <#C0123456789|x> <!subteam^S0123456789>",
    "a value that is a label": "저장 위치",
    "a bold label as a value": "*Hermes가 적은 이유(Aside 금고)*",
    "label then two spaces": "저장될 프로필  default (페이지에서 바꿀 수 있음)",
    "record separators": "가\u001c나\u001d다\u001e라\u001f마",
    "nul and delete": "a\u0000b\u007fc",
    "line feed at both ends": "\n가운데\n",
})
NAMES = sorted(HOSTILE)
HARMLESS = "평범한 글"
LABELS = CARD_LABELS | RESULT_LABELS
RICH_TYPES = {"rich_text", "rich_text_list", "rich_text_section", "text"}


def flat(s: str) -> str:
    return "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in s)


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def has_separator(s: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in s)


def text_objects(obj):
    """Every ``plain_text`` / ``mrkdwn`` composition object (the header, sections, contexts, the button)."""
    if isinstance(obj, dict):
        if obj.get("type") in ("mrkdwn", "plain_text") and isinstance(obj.get("text"), str):
            yield obj
        for v in obj.values():
            yield from text_objects(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from text_objects(v)


def types_in(obj):
    if isinstance(obj, dict):
        if "type" in obj:
            yield obj["type"]
        for v in obj.values():
            yield from types_in(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from types_in(v)


def items(payload: dict) -> list[list[dict]]:
    """The elements of every list item, in order, across the message's rich_text blocks."""
    return [item["elements"] for b in payload["blocks"] if b["type"] == "rich_text" for lst in b["elements"]
            for item in lst["elements"]]


def styled(payload: dict) -> list[tuple]:
    """Every styled element as (item number, element number, text)."""
    return [(i, j, e["text"]) for i, els in enumerate(items(payload)) for j, e in enumerate(els) if "style" in e]


def mrkdwn(payload: dict) -> list[str]:
    return [o["text"] for o in text_objects(payload["blocks"]) if o["type"] == "mrkdwn"]


def value_of(payload: dict, label: str) -> str:
    """The value of the one item labelled ``label``: its unstyled texts joined, without the two leading spaces."""
    (els,) = [els for els in items(payload) if els[0].get("style") and els[0]["text"] == label]
    joined = "".join(e["text"] for e in els[1:])
    assert joined.startswith("  ")
    return joined[2:]


def assert_shape(payload: dict) -> None:
    """Point 1: the plugin's only rich_text shape; no other element or container type in the payload."""
    for b in payload["blocks"]:
        if b["type"] != "rich_text":
            assert not set(types_in(b)) & (RICH_TYPES - {"text"} | {"link", "user", "usergroup", "channel",
                                                                 "broadcast", "emoji", "date", "color", "team"})
            continue
        assert set(types_in(b)) <= RICH_TYPES and set(b) == {"type", "elements"}
        for lst in b["elements"]:
            assert lst["type"] == "rich_text_list" and lst["style"] == "bullet" and lst["indent"] == 0
            assert set(lst) == {"type", "style", "indent", "elements"}
            for item in lst["elements"]:
                assert item["type"] == "rich_text_section" and set(item) == {"type", "elements"} and item["elements"]
                for j, e in enumerate(item["elements"]):
                    assert e["type"] == "text" and isinstance(e["text"], str) and e["text"]
                    if "style" in e:
                        assert j == 0 and e["style"] == {"bold": True} and set(e) == {"type", "text", "style"}
                        assert e["text"] in LABELS  # point 2: a closed-set label only
                    else:
                        assert set(e) == {"type", "text"}


def assert_escaped(text: str) -> None:
    """Point 4 for a text Slack parses for entities."""
    assert "<" not in text and ">" not in text
    assert re.sub(r"&(amp|lt|gt);", "", text).count("&") == 0


# -- the messages for one field -------------------------------------------------------------------------------

KC = {"id": "exa-api-key", "service": "hermes-secure-input.exa-api-key", "account": "hermes-secure-input",
      "listed": False, "label": None, "used_by": None}


def card_for(field: str, text: str) -> LinkCard:
    """A raw card (no spec check, so even texts the spec refuses get through) with ``text`` in ``field``."""
    if field in ("listed label", "listed used_by"):
        kc = {"id": "example-cred", "service": "Example-Service", "account": "acct@example.invalid", "listed": True,
              "label": text if field == "listed label" else "라벨", "used_by": text if field == "listed used_by" else "쓰는 곳"}
        return LinkCard(kind="secret", label="이름표", purpose="목적", target_profile="default", url=URL,
                        stores=tuple(build_store_rows("secret", [{"store": "keychain"}])), keychain=kc)
    if field == "native app":
        return LinkCard(kind="macos_login_password", label="이름표", purpose="목적", target_profile="default", url=URL,
                        profile_editable=False, native_app=text)
    if field.startswith("reason "):
        store = field.split(" ", 1)[1]
        kind = {"env": "api_key", "keychain": "api_key"}.get(store, "login")
        names = {"api_key": ("env", "keychain"), "login": ("hermes_vault", "aside_vault", "bitwarden")}[kind]
        rows = build_store_rows(kind, [{"store": s, "reason": "x"} for s in names], aside=True, bitwarden=True)
        rows = tuple(dict(r, reason=text if r["store"] == store else "다른 이유") for r in rows)
        return LinkCard(kind=kind, label="이름표", purpose="목적", target_profile="default", url=URL,
                        env_var="EXA_API_KEY" if kind == "api_key" else None,
                        origin="https://admin.example.invalid" if kind == "login" else None, stores=rows,
                        keychain=KC if kind == "api_key" else None)
    return LinkCard(kind="login", label=text if field == "label" else "이름표", purpose=text if field == "purpose" else "목적",
                    target_profile="default", url=URL, origin="https://admin.example.invalid",
                    stores=tuple(build_store_rows("login", [{"store": "hermes_vault"}])))


FIELDS = ["label", "purpose", "reason env", "reason keychain", "reason hermes_vault", "reason aside_vault",
          "reason bitwarden", "listed label", "listed used_by", "native app"]
END = [("saved", {"partial": True, "stores": [{"store": "hermes_vault", "saved": True,
                                               "origin": "https://admin.example.invalid"},
                                              {"store": "keychain", "saved": False, "error": "keychain_write_failed",
                                               "service": "Example-Service", "main_touched": True}]}),
       ("failed", {"reason": "store_timeout"}), ("expired", {"reason": "open_window_passed"}),
       ("cancelled", {"reason": "user_cancelled"}), ("failed", {"reason": "too_many_attempts"}),
       ("delivered", {})]
ATTEMPT = attempt_line({"attempt": 1, "left": 2, "error_code": "wrong_password"})


def payloads(card: LinkCard, line: str = ATTEMPT) -> list[dict]:
    """Every payload the notifier sends for ``card``: the link, a failed submit (``line``), and each end state."""
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    ref = n.post_link(card)
    n.update_link(ref, card, line)
    for status, meta in END:
        n.update(ref, result_text(card, status, meta))
    return [kw for _m, kw in fake.calls]


FIXED_BOLD = re.compile(r"^\*(?:[0-9]+초|[0-9]+분(?: [0-9]+초)?|캡처 유효 시간) 안에 [^*<>&]*\* [^*<>&]*$")
OVERWRITE = re.compile(r"^\*이미 있는 값을 덮어쓰는 요청입니다: [^*<>&]*\.\*$")
HEADERS = ("자격증명 입력 요청: 사이트 로그인", "자격증명 입력 요청: API 키", "자격증명 입력 요청: 비밀번호",
           "Mac 비밀번호 입력 요청: 앱 화면을 확인하세요")


def is_fixed_mrkdwn(text: str) -> bool:
    return bool(FIXED_BOLD.match(text)) or bool(OVERWRITE.match(text))


def assert_every_payload_safe(hostile: list[dict], harmless: list[dict]) -> None:
    """Points 1, 2, 4 and 5 on every payload, compared with the same messages built from harmless text."""
    assert [styled(p) for p in hostile] == [styled(p) for p in harmless]  # 2 (and 5: same labelled items)
    assert [len(items(p)) for p in hostile] == [len(items(p)) for p in harmless]  # 5: no row of its own
    assert [mrkdwn(p) for p in hostile] == [mrkdwn(p) for p in harmless]  # 2
    for p in hostile:
        assert_shape(p)  # 1
        assert all(is_fixed_mrkdwn(t) for t in mrkdwn(p)), mrkdwn(p)  # 2
        for els in items(p):
            assert not any(has_separator(e["text"]) for e in els)  # 5
        for o in text_objects(p["blocks"]):
            assert_escaped(o["text"])  # 4
            assert not has_separator(o["text"])  # 5
            assert o["type"] == "mrkdwn" or o.get("emoji") is False or o["text"] == "입력 페이지 열기"  # 3
        for b in p["blocks"]:
            if b["type"] == "header":
                assert b["text"]["text"] in HEADERS  # 3
        assert_escaped(p["text"])  # 4
        assert not has_separator(p["text"])  # 5


# -- 1, 2, 4, 5: on every payload, for every field ----------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("field", FIELDS)
def test_agent_text_never_shapes_a_styled_element_a_mrkdwn_object_or_a_row(field, name):
    assert_every_payload_safe(payloads(card_for(field, HOSTILE[name])), payloads(card_for(field, HARMLESS)))


@pytest.mark.parametrize("name", NAMES)
def test_a_failed_submits_line_never_shapes_a_styled_element_a_mrkdwn_object_or_a_row(name):
    card = card_for("label", HARMLESS)
    hostile, harmless = payloads(card, HOSTILE[name]), payloads(card, HARMLESS)
    assert_every_payload_safe(hostile, harmless)
    assert value_of(hostile[1], "실패한 제출") == flat(HOSTILE[name])  # 3: as typed, the list's last item
    assert items(hostile[1])[-1][0]["text"] == "실패한 제출"
    # escaped in the notification text, which is at most 4,000 units (review P2-1: chat.update refuses more)
    assert_bounded_text(hostile[1]["text"], esc(flat(summary_text(card) + " " + HOSTILE[name])))


# -- 3: where the text is and what it reads ---------------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("field", ["label", "purpose"])
def test_label_and_purpose_are_one_value_as_typed_and_not_in_the_notification(field, name):
    text = HOSTILE[name]
    link = payloads(card_for(field, text))[0]
    assert value_of(link, {"label": "이름표", "purpose": "목적"}[field]) == flat(text)
    assert link["text"] == "자격증명 입력 요청: 사이트 로그인 (https://admin.example.invalid). 60초 안에 열어야 하고 한 번만 열 수 있습니다."
    assert link["blocks"][0] == {"type": "header", "text": {"type": "plain_text", "text": "자격증명 입력 요청: 사이트 로그인",
                                                            "emoji": False}}


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("store", ["env", "keychain", "hermes_vault", "aside_vault", "bitwarden"])
def test_a_reason_is_its_own_value_inside_the_plugins_quotes(store, name):
    text = HOSTILE[name]
    link = payloads(card_for(f"reason {store}", text))[0]
    assert value_of(link, f"Hermes가 적은 이유({STORE_KO[store]})") == '"' + flat(text).replace('"', "'") + '"'


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("field", ["listed label", "listed used_by"])
def test_the_allow_lists_label_and_used_by_are_inside_the_keychain_value(field, name):
    text = HOSTILE[name]
    label, used_by = (text, "쓰는 곳") if field == "listed label" else ("라벨", text)
    link = payloads(card_for(field, text))[0]
    assert value_of(link, "키체인 항목") == f"Example-Service (허용 목록 항목 example-cred: {flat(label)}, 쓰는 곳: {flat(used_by)})"


@pytest.mark.parametrize("name", NAMES)
def test_the_label_inside_every_result_is_in_the_request_row_only(name):
    text = HOSTILE[name]
    holders = []
    for p in payloads(card_for("label", text))[2:]:
        holders += [els[0]["text"] for els in items(p) if f"'{flat(text)}'" in "".join(e["text"] for e in els[1:])]
        assert all(f"'{flat(text)}'" not in e["text"] for els in items(p) for e in els if "style" in e)
    assert holders == ["요청"] * 5  # every end state but "delivered" names the request


@pytest.mark.parametrize("name", NAMES)
def test_native_app_name_is_a_value_as_typed_and_the_notification_names_it_escaped(name):
    text = HOSTILE[name]
    link = payloads(card_for("native app", text))[0]
    assert value_of(link, "앱") == flat(f"{text} (사람이 확인할 단일 창)")
    # the whole escaped line, or within 4,000 units its start and end (review P2-1)
    assert_bounded_text(link["text"], esc(flat(f"Mac 비밀번호 입력 요청: 앱 화면을 확인하세요 ({text}). 캡처 유효 시간 안에 한 번만 열고 제출하세요.")))


def list_items(blocks) -> list[dict]:
    return [item for b in blocks if b["type"] == "rich_text" for lst in b["elements"] for item in lst["elements"]]


def test_a_card_line_that_does_not_start_with_a_plugin_label_is_one_unstyled_bullet(monkeypatch):
    """Defence for the per-kind helpers (``_target_line`` and friends, which another branch may reword): a line
    whose words before ``": "`` are not one of the fixed labels never becomes a bold label; it is one item of the
    list, the whole line in one unstyled text element."""
    from browser_credentials import notify
    monkeypatch.setattr(notify, "_target_line", lambda card: f"{card.label}: {card.purpose}")
    link = payloads(card_for("label", "*가짜 라벨*"))[0]
    items = list_items(link["blocks"])
    assert items[2] == {"type": "rich_text_section", "elements": [{"type": "text", "text": "*가짜 라벨*: 목적"}]}
    assert [i["elements"][0]["text"] for i in items if i["elements"][0].get("style")] == [
        "이름표", "목적", "저장 위치", "저장될 프로필"]


def test_a_result_row_whose_label_is_not_a_plugin_label_is_one_unstyled_bullet():
    """Defence for ``ResultText`` built elsewhere (another branch, another module): only ``RESULT_LABELS`` become
    bold labels; any other row is one item of the list, the whole line in one unstyled text element."""
    from browser_credentials.notify import ResultText, result_blocks
    blocks = result_blocks(ResultText("x", [("*가짜*", "값"), ("만료", "60초 안에 열리지 않았습니다")]))
    assert blocks == [{"type": "rich_text", "elements": [{"type": "rich_text_list", "style": "bullet", "indent": 0,
                                                          "elements": [
        {"type": "rich_text_section", "elements": [{"type": "text", "text": "*가짜*: 값"}]},
        {"type": "rich_text_section", "elements": [{"type": "text", "text": "만료", "style": {"bold": True}},
                                                   {"type": "text", "text": "  60초 안에 열리지 않았습니다"}]}]}]}]


@pytest.mark.parametrize("name", NAMES)
def test_a_foreign_result_row_or_sentence_is_unstyled_text_as_typed(name):
    """Every hostile text as the label of a foreign result row, as a row's value, and as a plain result sentence
    (another module's ``note``)."""
    from browser_credentials.notify import ResultText, result_blocks
    text = HOSTILE[name]
    foreign_label = {"blocks": result_blocks(ResultText("x", [(text, "값")]))}
    foreign_value = {"blocks": result_blocks(ResultText("x", [("만료", text)]))}
    sentence = {"blocks": result_blocks(text)}
    for p in (foreign_label, foreign_value, sentence):
        assert_shape(p)
        assert not any(has_separator(e["text"]) for els in items(p) for e in els)
    assert styled(foreign_label) == []
    assert ["".join(e["text"] for e in els) for els in items(foreign_label)] == [flat(f"{text}: 값")]
    assert styled(foreign_value) == [(0, 0, "만료")] and value_of(foreign_value, "만료") == flat(text)
    assert styled(sentence) == [(0, 0, "결과")] and value_of(sentence, "결과") == flat(text)


# -- the human-check question (not built from blocks) ------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
def test_question_without_a_picture_goes_unformatted_and_escaped(name):
    text = HOSTILE[name]
    fake = FakeSlack()
    SlackNotifier(SlackTarget(channel="C1", thread_ts="1.2", call=fake), fallback=None).post_capture(None, text,
                                                                                                    question=True)
    ((method, kw),) = fake.calls
    assert method == "chat_postMessage" and kw["mrkdwn"] is False and kw["parse"] == "none" and "blocks" not in kw
    assert kw["text"] == esc(text)


# -- the text fallback (CLI, Desktop, other chats) keeps real line breaks --------------------------------------

def test_text_message_keeps_one_line_per_fact_and_the_link_last():
    card = card_for("reason aside_vault", "Aside 자동 입력")
    posts = FakePost()
    TextNotifier(posts).post_link(card)
    assert posts.posts[0].split("\n") == [
        "자격증명 입력 요청: 사이트 로그인", "이름표: 이름표", "목적: 목적", "사이트: https://admin.example.invalid",
        "저장 위치: Hermes vault, Aside 금고, Bitwarden (페이지에서 켜고 끌 수 있음)",
        'Hermes가 적은 이유(Hermes vault): "다른 이유"', 'Hermes가 적은 이유(Aside 금고): "Aside 자동 입력"',
        'Hermes가 적은 이유(Bitwarden): "다른 이유"', "저장될 프로필: default (페이지에서 바꿀 수 있음)",
        "60초 안에 열어야 하고 한 번만 열 수 있습니다. 연 뒤 5분 안에 제출하세요.", f"입력 페이지 열기: {URL}"]
