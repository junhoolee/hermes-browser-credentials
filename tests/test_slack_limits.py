"""The edges of the Slack messages (review of layout B, P2-1, P3-3, P3-4): any Python ``str`` builds every payload,
and no input length takes a message outside the plugin's own limits.

Every Slack call goes through ``FakeSlack`` (test_notify), which keeps the whole payload as the Web API gets it.
"""

from __future__ import annotations

import json
import re

import pytest

from browser_credentials.notify import (LinkCard, SlackNotifier, SlackTarget, TextNotifier, attempt_line,
                                        build_blocks, fallback_text, result_text, summary_text)
from browser_credentials.spec import build_store_rows
from test_notify import FakePost, FakeSlack
from test_slack_layout import ATTEMPT, assert_valid_message, login_card, rich_items, text_objects, units

LONE = "\ud800"  # a lone surrogate: a Python str can hold one, UTF-16 and UTF-8 cannot encode it strictly
VALUE_MAX = 8000  # the longest item text shown whole, in UTF-16 units (the code's VALUE_MAX_CHARS)
LONG = "A" * 45000 + "B" * 45000  # 90,000 characters: an unbounded variable name (review P2-1)


def api_card(env_var: str = LONG, **over) -> LinkCard:
    return login_card(kind="api_key", origin=None, env_var=env_var, stores=(), **over)


def test_a_value_too_long_to_show_whole_keeps_its_start_and_end_inside_the_limits():
    """Review P2-1: the spec bounds neither ``env_var`` nor the host of ``origin``. Such a value is shown as its
    start, ``…`` and its end, at most 8,000 UTF-16 units in its item (the two spaces included), so one item fits one
    rich_text block; the split into text elements of at most 3,000 units is unchanged."""
    blocks = build_blocks(api_card())
    assert_valid_message(blocks)
    (item,) = [i for i in rich_items(blocks) if i[0]["text"] == "변수"]
    assert "".join(e["text"] for e in item[1:]) == "  " + "A" * 3997 + "…" + "B" * 4000
    assert [units(e["text"]) for e in item[1:]] == [3000, 3000, 2000]


def cut_note(parts: str) -> dict:
    return {"type": "context", "elements": [{"type": "plain_text", "emoji": False,
                                             "text": f"길어서 가운데를 뺀 값: {parts}. 뺀 자리에 …가 있고 앞과 끝은 그대로입니다."}]}


def test_the_message_says_in_its_own_words_which_value_is_shortened_and_by_how_much():
    """Review P2-1: when part of a value is not shown, a small line right below the list names the row by the
    plugin's label and says how many characters are left out (90,000 - 3,997 - 4,000 = 82,003). The link card, the
    failed-submit update and the result say it alike; only the plugin writes this line."""
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    c = api_card()
    ref = n.post_link(c)
    n.update_link(ref, c, ATTEMPT)
    n.update(ref, result_text(c, "saved", {"storage": {"type": "env", "env_var": LONG}}))
    (_, post), (_, again), (_, res) = fake.calls
    assert [b["type"] for b in post["blocks"]] == ["header", "rich_text", "context", "section", "actions"]
    assert post["blocks"][2] == cut_note("변수(82,003자)") and again["blocks"][2] == cut_note("변수(82,003자)")
    # the result's row: "  " + the name + ", 프로필 default" (90,015 characters), 7,999 of them shown
    assert res["blocks"] == res["blocks"][:1] + [cut_note("저장 완료(82,016자)")]
    assert "".join(e["text"] for e in rich_items(res["blocks"])[0][1:]).endswith("B, 프로필 default")


TEXT_MAX = 4000  # the top-level text as sent, in UTF-16 units (the code's TEXT_MAX_CHARS)
SENT_CHAR = re.compile("&(?:amp|lt|gt);|.", re.S)  # one character of the escaped text: an entity is one


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def assert_bounded_text(sent: str, whole: str, limit: int = TEXT_MAX) -> None:
    """``sent`` is ``whole`` (the escaped text) when it fits, else its start, the plugin's "…(가운데 N자 뺌)…" and its
    end, within ``limit``; N is exactly the characters left out and no entity is cut."""
    assert 1 <= units(sent) <= limit
    if units(whole) <= limit:
        assert sent == whole
        return
    m = re.fullmatch(r"(.+)…\(가운데 ([0-9,]+)자 뺌\)…(.+)", sent, re.S)
    assert m, sent[:200]
    head, n, tail = m.group(1), int(m.group(2).replace(",", "")), m.group(3)
    assert whole.startswith(head) and whole.endswith(tail)
    assert n == len(SENT_CHAR.findall(whole[len(head):len(whole) - len(tail)]))
    assert "&" not in re.sub("&(?:amp|lt|gt);", "", sent)


def test_the_top_level_text_stays_within_4000_units_and_says_how_much_it_left_out():
    """Review P2-1: the top-level text (notification, screen readers, clients without blocks) of the link card, the
    failed-submit update and the result is at most 4,000 UTF-16 units as sent: chat.update refuses a longer text
    (msg_too_long, "The text field cannot exceed 4,000 characters"), and chat.postMessage advises 4,000. A longer one
    keeps its start and end and says in the plugin's words how many characters are left out."""
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    c = api_card(label="&" * 90000)  # the label is in the result sentence: 450,000 characters once escaped
    ref = n.post_link(c)
    n.update_link(ref, c, ATTEMPT)
    text = result_text(c, "expired", {"reason": "open_window_passed"})
    n.update(ref, text)
    (_, post), (_, again), (_, res) = fake.calls
    assert_bounded_text(post["text"], esc(summary_text(c)))
    assert_bounded_text(again["text"], esc(summary_text(c) + " " + ATTEMPT))
    assert_bounded_text(res["text"], esc(str(text)))
    assert post["text"].startswith("자격증명 입력 요청: API 키 (AAA") and post["text"].endswith("B). 60초 안에 열어야 하고 한 번만 열 수 있습니다.")
    assert again["text"].endswith(ATTEMPT) and res["text"].startswith("만료: 60초 안에 열리지 않았습니다 (API 키 '&amp;")


def test_an_oversize_title_prefix_stays_inside_the_section_and_context_limits():
    """Review P2-1 for the operator's ``title_prefix``: past the header's 150 the title is a bold mrkdwn section, and
    the result shows the prefix as a context line; both stay within Slack's 3,000 per text, with the start and end
    and the plugin's count of what is left out."""
    prefix = "[" + "&" * 90000 + "]"
    c = login_card(title_prefix=prefix)
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    n.update(n.post_link(c), result_text(c, "expired", {"reason": "open_window_passed"}))
    (_, post), (_, res) = fake.calls
    title = post["blocks"][0]
    assert title["type"] == "section" and title["text"]["type"] == "mrkdwn"
    assert_bounded_text(title["text"]["text"], esc(prefix) + " *자격증명 입력 요청: 사이트 로그인*", 3000)
    assert title["text"]["text"].endswith("&amp;] *자격증명 입력 요청: 사이트 로그인*")
    assert res["blocks"][0]["type"] == "context"
    assert_bounded_text(res["blocks"][0]["elements"][0]["text"], esc(prefix), 3000)
    for _m, p in fake.calls:
        assert_valid_message(p["blocks"])


def test_a_shortened_line_without_a_plugin_label_is_named_by_its_place_never_by_its_text():
    """Review P2-1 with R3-7: the note names a row by the plugin's label, or by its place in the list when the row
    has none (another module's row, an unlabelled line), so no agent text reaches the small line."""
    from browser_credentials.notify import ResultText, result_blocks
    blocks = result_blocks(ResultText("x", [("요청", "짧은 값"), ("<!here> *가짜*" * 900, "값")]))
    assert_valid_message(blocks)
    # line 2: "<!here> *가짜*" (12 characters) x 900 + ": 값" = 10,803 characters, 7,999 shown
    assert blocks[-1] == cut_note("2번째 줄(2,804자)")
    assert "<!here>" not in json.dumps(blocks[-1], ensure_ascii=False)


def test_a_value_that_imitates_the_note_or_the_mark_stays_an_unstyled_value():
    """Only a real shortening adds the note: a value that copies the note's words or the marks is shown as typed,
    in its unstyled text element, and no small line appears."""
    fake_note = cut_note("변수(82,003자)")["elements"][0]["text"]
    c = login_card(label="…(가운데 5자 뺌)…", purpose="앞…끝 " + fake_note)
    blocks = build_blocks(c)
    assert "context" not in [b["type"] for b in blocks]
    assert [e for i in rich_items(blocks)[:2] for e in i[1:]] == [{"type": "text", "text": "  …(가운데 5자 뺌)…"},
                                                                 {"type": "text", "text": "  앞…끝 " + fake_note}]


# --- every field at every length (review P2-1; written after the code, checked with seeded mutants) ---------------

LENGTHS = (3000, 12000, 90000)
FILLS = {"bmp": "가", "astral": "\U0001F600"}  # one and two UTF-16 units
LISTED = {"id": "a", "service": "svc", "account": "x", "listed": True, "label": "l", "used_by": "u"}


def field_case(field: str, v: str):
    """``(card, failed-submit event, [(status, meta)])`` with ``v`` in ``field``: the agent-written fields, the spec
    fields without a bound, the operator's prefix and the end report's free texts."""
    ev = {"attempt": 1, "left": 2, "error_code": "invalid_payload"}
    results = [("expired", {"reason": "open_window_passed"})]
    if field in ("allow-list label", "allow-list used_by", "keychain service"):
        kc = dict(LISTED, **{{"allow-list label": "label", "allow-list used_by": "used_by",
                              "keychain service": "service"}[field]: v})
        card = login_card(kind="secret", origin=None, stores=tuple(build_store_rows("secret", [{"store": "keychain"}])),
                          keychain=kc)
        results.append(("failed", {"reason": "store_timeout", "stores": [
            {"store": "keychain", "saved": None, "error": "store_timeout", "service": kc["service"]}]}))
    elif field == "env_var":
        card = api_card(env_var=v)
        results += [("saved", {"storage": {"type": "env", "env_var": v}}),
                    ("saved", {"partial": True, "stores": [{"store": "env", "saved": True, "env_var": v},
                                                           {"store": "keychain", "saved": False, "service": "s",
                                                            "error": "keychain_write_failed"}]})]
    elif field == "origin host":
        card = login_card(origin="https://" + v)
        results += [("saved", {"storage": {"type": "vault", "origin": card.origin}}),
                    ("saved", {"stores": [{"store": "hermes_vault", "saved": True, "origin": card.origin},
                                          {"store": "aside_vault", "saved": True, "origin": card.origin,
                                           "vault": "1a2b3c4d", "profiles": ["p"]}]})]
    elif field == "site":
        card = login_card(kind="otp_code", origin=None, site=v, stores=())
        results.append(("delivered", {}))
    else:
        card = {"label": lambda: login_card(label=v), "purpose": lambda: login_card(purpose=v),
                "store reason": lambda: login_card(stores=tuple(  # the spec bounds it; a raw row does not
                    dict(r, reason=v) for r in build_store_rows("login", [{"store": "hermes_vault", "reason": "x"}]))),
                "native app": lambda: login_card(kind="macos_login_password", origin=None, stores=(), native_app=v),
                "target profile": lambda: login_card(target_profile=v),
                "title prefix": lambda: login_card(title_prefix=v)}.get(field, login_card)()
        ev = dict(ev, error_code=v) if field == "attempt error_code" else ev
        results += {"target profile": [("saved", {"storage": {"type": "vault", "origin": card.origin}})],
                    "attempt error_code": [("expired", {"reason": "window_passed_after_failed_save",
                                                        "attempts": [ev]})],
                    "aside profiles": [("saved", {"stores": [{"store": "aside_vault", "saved": True,
                                                              "origin": card.origin, "vault": "1a2b3c4d",
                                                              "profiles": [v]}]})],
                    "result reason": [("failed", {"reason": v})]}.get(field, [])
    return card, ev, results


FIELDS = ("label", "purpose", "store reason", "allow-list label", "allow-list used_by", "keychain service", "env_var",
          "origin host", "site", "native app", "target profile", "title prefix", "attempt error_code",
          "aside profiles", "result reason")


def item_texts(blocks) -> list[str]:
    return ["".join(e["text"] for e in els) for els in rich_items(blocks)]


@pytest.mark.parametrize("fill", sorted(FILLS))
@pytest.mark.parametrize("length", LENGTHS)
@pytest.mark.parametrize("field", FIELDS)
def test_every_field_at_any_length_keeps_every_payload_inside_the_limits(field, length, fill):
    """3,000 / 12,000 / 90,000 characters, BMP and emoji, in each field: every payload (the link card, the failed
    submit, the results) keeps Slack's documented limits and the stated ones (text element <= 3,000 units, rich_text
    block <= 12,000, <= 50 blocks, top-level text <= 4,000). Wherever the value shows (a list item, the title, a
    small line), its start and its end show; a shortened item comes with the plugin's line saying so, and only then."""
    f = FILLS[fill]
    v = "START-" + f * (length - 10) + "-END"
    card, ev, results = field_case(field, v)
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    ref = n.post_link(card)
    line = attempt_line(ev)
    n.update_link(ref, card, line)
    texts = [result_text(card, status, meta) for status, meta in results]
    for t in texts:
        n.update(ref, t)
    wholes = [summary_text(card), summary_text(card) + " " + line] + [str(t) for t in texts]
    assert len(fake.calls) == len(wholes)
    for (_m, p), whole in zip(fake.calls, wholes):
        assert_valid_message(p["blocks"])
        assert_bounded_text(p["text"], esc(whole))
        shown = item_texts(p["blocks"]) + [o["text"] for o in text_objects(p["blocks"])]
        for s in shown:
            if f * 50 in s:
                assert "START-" in s and "-END" in s
        notes = [b for b in p["blocks"] if b["type"] == "context"
                 and b["elements"][0]["text"].startswith("길어서 가운데를 뺀 값: ")]
        assert len(notes) == (1 if any("…" in s for s in item_texts(p["blocks"])) else 0)
    assert any(f * 50 in s for _m, p in fake.calls for s in item_texts(p["blocks"]) + [
        o["text"] for o in text_objects(p["blocks"])])  # the value is shown somewhere


def lone_cards() -> dict:
    """One card per place a lone surrogate can come from: the agent's label, purpose and store reason, the
    variable name, the site address and the operator's title prefix."""
    rows = tuple(build_store_rows("login", [{"store": "hermes_vault", "reason": f"이유{LONE}"}]))
    return {"label": login_card(label=f"키{LONE}"), "purpose": login_card(purpose=f"{LONE}목적"),
            "reason": login_card(stores=rows),
            "env_var": login_card(kind="api_key", origin=None, env_var=f"EXA{LONE}_KEY", stores=()),
            "origin": login_card(origin=f"https://a{LONE}.example.invalid"),
            "title_prefix": login_card(title_prefix=f"[{LONE}]")}


@pytest.mark.parametrize("field", sorted(lone_cards()))
def test_a_lone_surrogate_in_any_field_still_builds_every_payload_as_json(field):
    """Review P3-3: base posts such a card; counting it must not raise before the post. The link card, the
    failed-submit update and the result all reach the Web API as JSON (Python escapes the surrogate as ``\\ud800``)."""
    card = lone_cards()[field]
    fake = FakeSlack()  # json.dumps + json.loads of every payload
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    ref = n.post_link(card)
    n.update_link(ref, card, ATTEMPT)
    n.update(ref, result_text(card, "expired", {"reason": "open_window_passed"}))
    assert [m for m, _ in fake.calls] == ["chat_postMessage", "chat_update", "chat_update"]
    for _m, payload in fake.calls[:2]:  # the card and its update show every field; the result names fewer
        assert LONE in json.dumps(payload, ensure_ascii=False)


def test_a_surrogate_pair_written_as_two_code_points_is_never_split_between_elements():
    """Review P3-3: JSON (and so Slack) reads ``\\ud83d\\ude00`` as one emoji. Two lone surrogates that make a pair
    stay in one text element when a value is split at 3,000 units, so neither element ends or starts with half."""
    pair = "\ud83d\ude00"
    label = "x" * 2997 + pair + "y" * 10  # "  " and 2,997 = 2,999 units before the pair
    first = rich_items(build_blocks(login_card(label=label)))[0]
    assert [e["text"] for e in first[1:]] == ["  " + "x" * 2997, pair + "y" * 10]


def test_the_header_counts_its_title_in_utf16_units():
    """Review P3-4: the header's 150 is counted like every other size, in UTF-16 units. A prefix of emoji outside the
    BMP makes 87 code points but 152 units, so the title stays the bold mrkdwn line."""
    prefix = "[" + "\U0001F600" * 65 + "]"
    first = build_blocks(login_card(title_prefix=prefix))[0]
    assert first == {"type": "section", "text": {"type": "mrkdwn", "text": prefix + " *자격증명 입력 요청: 사이트 로그인*"}}


def test_a_client_that_cannot_encode_a_lone_surrogate_gets_the_text_message_as_on_base():
    """Review P3-3: when the Slack client refuses the text (here: strict UTF-8, as an HTTP body needs), the existing
    text-message fallback is reached, as on base."""
    def strict_utf8(method, kwargs):
        json.dumps(kwargs, ensure_ascii=False).encode("utf-8")
        raise AssertionError("unreachable: the payload holds a lone surrogate")

    card = login_card(label=f"키{LONE}")
    posts = FakePost()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=strict_utf8), fallback=TextNotifier(posts))
    n.post_link(card)
    assert posts.posts == [fallback_text(card)]
