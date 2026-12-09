"""The Slack link card and result message layout (readability fix, the requester's approved layout B): a header, ONE
bullet list with one item per fact (the plugin's label in bold, then the value as typed), the time limit next to
the button, a one-line notification text.

Every Slack call goes through ``FakeSlack`` (test_notify), which keeps the whole payload as the Web API gets it.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials.notify import LinkCard, SlackNotifier, SlackTarget, build_blocks, result_text
from browser_credentials.spec import build_store_rows
from test_notify import FakeSlack

URL = "https://example.invalid/one-time/TOKEN_abcdefghijklmnopqrstuvwxyz0123456789/"
PURPOSE = "주간 매출 리포트를 받으려고 관리자 콘솔에 로그인합니다. 로그인한 뒤 리포트 메뉴만 엽니다."
REASON = "Aside 브라우저에서 자동 입력하려고 저장합니다"
LINE_BREAKS = ("\n", "\r", "\u2028", "\u2029", "\u0085", "\u000b", "\u000c")


def login_card(**over) -> LinkCard:
    d = dict(kind="login", label="예시 관리자 콘솔", purpose=PURPOSE, target_profile="default", url=URL,
             origin="https://admin.example.invalid",
             stores=tuple(build_store_rows("login", [{"store": "hermes_vault"},
                                                     {"store": "aside_vault", "reason": REASON}], aside=True)))
    d.update(over)
    return LinkCard(**d)


def text_objects(obj):
    if isinstance(obj, dict):
        if obj.get("type") in ("mrkdwn", "plain_text") and isinstance(obj.get("text"), str):
            yield obj
        for v in obj.values():
            yield from text_objects(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from text_objects(v)


def bullet(label: str, value: str) -> dict:
    """One fact of the approved layout B: the plugin's label in bold, then two spaces and the value as typed."""
    return {"type": "rich_text_section", "elements": [{"type": "text", "text": label, "style": {"bold": True}},
                                                      {"type": "text", "text": "  " + value}]}


def bullet_list(items: list) -> dict:
    return {"type": "rich_text", "elements": [{"type": "rich_text_list", "style": "bullet", "indent": 0,
                                               "elements": items}]}


def test_login_card_is_the_approved_layout_b():
    """The blocks the requester approved (a header, ONE bullet list with one fact per item, the bold time line, the
    button), as Slack stored them for the same card; Slack only added ``emoji: true`` to the button's text."""
    assert build_blocks(login_card()) == [
        {"type": "header", "text": {"type": "plain_text", "text": "자격증명 입력 요청: 사이트 로그인", "emoji": False}},
        bullet_list([bullet("이름표", "예시 관리자 콘솔"), bullet("목적", PURPOSE),
                     bullet("사이트", "https://admin.example.invalid"),
                     bullet("저장 위치", "Hermes vault, Aside 금고 (페이지에서 켜고 끌 수 있음)"),
                     bullet("Hermes가 적은 이유(Aside 금고)", f'"{REASON}"'),
                     bullet("저장될 프로필", "default (페이지에서 바꿀 수 있음)")]),
        bold_lead("60초 안에 열어야 하고 한 번만 열 수 있습니다.", "연 뒤 5분 안에 제출하세요."),
        BUTTON]


def test_title_is_a_header_block_with_the_prefix_as_plain_text():
    assert build_blocks(login_card())[0] == {
        "type": "header", "text": {"type": "plain_text", "text": "자격증명 입력 요청: 사이트 로그인", "emoji": False}}
    assert build_blocks(login_card(title_prefix="[테스트] <&>"))[0]["text"]["text"] == \
        "[테스트] &lt;&amp;&gt; 자격증명 입력 요청: 사이트 로그인"


def bold_lead(lead: str, rest: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": f"*{lead}* {rest}"}}


BUTTON = {"type": "actions", "elements": [{"type": "button", "text": {"type": "plain_text", "text": "입력 페이지 열기"},
                                           "url": URL, "action_id": "browser_credentials_open", "style": "primary"}]}


def test_time_limit_is_a_bold_line_right_above_a_primary_button():
    blocks = build_blocks(login_card())
    assert blocks[-2:] == [bold_lead("60초 안에 열어야 하고 한 번만 열 수 있습니다.", "연 뒤 5분 안에 제출하세요."), BUTTON]
    other = build_blocks(login_card(open_s=90, submit_s=600))
    assert other[-2] == bold_lead("1분 30초 안에 열어야 하고 한 번만 열 수 있습니다.", "연 뒤 10분 안에 제출하세요.")


def test_native_card_time_line_is_bold_above_the_button():
    card = login_card(kind="macos_login_password", origin=None, stores=(), profile_editable=False,
                      native_app="Example Daemon")
    assert build_blocks(card)[-2] == bold_lead("캡처 유효 시간 안에 한 번만 열고 제출하세요.",
                                               "페이지의 남은 시간이 지나면 종료됩니다.")


def test_funnel_note_sits_just_above_the_time_limit():
    blocks = build_blocks(login_card(funnel=True))
    assert blocks[-3] == {"type": "context", "elements": [
        {"type": "plain_text", "text": "이 링크는 인터넷에서 열립니다(Tailscale Funnel).", "emoji": False}]}
    assert blocks[-2]["text"]["text"].startswith("*60초 안에")


CAPTURE_HINT = {"type": "context", "elements": [{"type": "plain_text", "text": "바로 위 화면 캡처를 보고 코드를 입력하세요.",
                                                 "emoji": False}]}


def test_the_capture_hint_stays_right_before_the_button_below_the_time_limit():
    card = login_card(kind="otp_code", origin=None, site="login.example.invalid", stores=(), capture=True,
                      funnel=True)
    blocks = build_blocks(card)
    assert blocks[-1]["type"] == "actions" and blocks[-2] == CAPTURE_HINT  # docs/protocol.md 11.17
    assert blocks[-3]["text"]["text"].startswith("*60초 안에") and blocks[-4]["type"] == "context"
    without = build_blocks(login_card(kind="otp_code", origin=None, site="login.example.invalid", stores=(),
                                      funnel=True))
    assert blocks == without[:-1] + [CAPTURE_HINT] + without[-1:]


def test_the_list_stays_one_and_the_overwrite_warning_and_the_left_out_vaults_follow_it():
    """The facts stay one bullet list; the overwrite warning (bold, the plugin's own words) and the note on the
    vaults that could not be offered (small grey) come right below it, so they are the last lines read before the
    time limit and the button."""
    blocks = build_blocks(login_card(overwrite_stores=("hermes_vault",), aside_excluded=2))
    assert [b["type"] for b in blocks] == ["header", "rich_text", "section", "context", "section", "actions"]
    assert [i["elements"][0]["text"] for i in blocks[1]["elements"][0]["elements"]] == [
        "이름표", "목적", "사이트", "저장 위치", "Hermes가 적은 이유(Aside 금고)", "저장될 프로필"]
    assert blocks[2] == {"type": "section", "text": {"type": "mrkdwn",
                                                     "text": "*이미 있는 값을 덮어쓰는 요청입니다: Hermes vault.*"}}
    assert blocks[3] == {"type": "context", "elements": [
        {"type": "plain_text", "text": "열려 있지 않은 Aside 금고 2개는 고를 수 없습니다.", "emoji": False}]}
    assert blocks[4] == bold_lead("60초 안에 열어야 하고 한 번만 열 수 있습니다.", "연 뒤 5분 안에 제출하세요.")


def posted(card: LinkCard) -> dict:
    fake = FakeSlack()
    SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None).post_link(card)
    ((method, payload),) = fake.calls
    assert method == "chat_postMessage"
    return payload


def test_notification_text_is_one_short_line_without_the_one_time_link():
    p = posted(login_card(title_prefix="[테스트]"))
    assert p["text"] == "[테스트] 자격증명 입력 요청: 사이트 로그인 (https://admin.example.invalid). 60초 안에 열어야 하고 한 번만 열 수 있습니다."
    assert URL not in json.dumps(p["text"]) and "예시 관리자 콘솔" not in p["text"] and PURPOSE not in p["text"]
    assert p["mrkdwn"] is False and p["parse"] == "none" and p["unfurl_links"] is False and p["unfurl_media"] is False
    assert p["blocks"][-1]["elements"][0]["url"] == URL  # the link is only on the button


def test_list_texts_go_as_typed_and_the_other_texts_keep_slacks_entities():
    """Slack shows a rich_text text element without decoding entities (the coordinator's live probe: ``&lt;b&gt;``
    showed as those eight characters), so list texts go as typed; ``plain_text``, ``mrkdwn`` and the top-level
    ``text`` keep ``&amp;`` ``&lt;`` ``&gt;``. Both directions: nothing shown double-escaped, no raw ``<`` there."""
    c = login_card(label="Exa <키> & co", purpose="a &lt;b&gt; c", title_prefix="[<테스트>]")
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    ref = n.post_link(c)
    n.update_link(ref, c, "1번째 <x> & y")
    n.update(ref, result_text(c, "expired", {"reason": "open_window_passed"}))
    from browser_credentials.notify import ResultText
    n.update(ref, ResultText("z", [("*가짜* <!channel>", "값 & <b>")]))
    (_, post), (_, again), (_, res), (_, other) = fake.calls
    assert rich_items(post["blocks"])[:2] == [bullet("이름표", "Exa <키> & co")["elements"],
                                             bullet("목적", "a &lt;b&gt; c")["elements"]]
    assert rich_items(again["blocks"])[-1] == bullet("실패한 제출", "1번째 <x> & y")["elements"]
    assert rich_items(res["blocks"])[1] == bullet("요청", "사이트 로그인 'Exa <키> & co'")["elements"]
    assert rich_items(other["blocks"]) == [[{"type": "text", "text": "*가짜* <!channel>: 값 & <b>"}]]
    assert post["blocks"][0]["text"]["text"] == "[&lt;테스트&gt;] 자격증명 입력 요청: 사이트 로그인"
    assert res["blocks"][0] == {"type": "context",
                                "elements": [{"type": "plain_text", "text": "[&lt;테스트&gt;]", "emoji": False}]}
    assert post["text"].startswith("[&lt;테스트&gt;] 자격증명 입력 요청")
    assert again["text"].endswith("1번째 &lt;x&gt; &amp; y") and "&lt;키&gt;" in res["text"]


def test_notification_text_names_the_target_of_each_kind():
    assert posted(login_card(kind="api_key", origin=None, env_var="EXA_API_KEY", stores=()))["text"] == \
        "자격증명 입력 요청: API 키 (EXA_API_KEY). 60초 안에 열어야 하고 한 번만 열 수 있습니다."
    assert posted(login_card(kind="otp_code", origin=None, site="accounts.example.com", stores=()))["text"] == \
        "자격증명 입력 요청: 일회용 코드 (accounts.example.com). 60초 안에 열어야 하고 한 번만 열 수 있습니다."
    assert posted(login_card(kind="keychain_unlock", origin=None, stores=(), target_profile="worker"))["text"] == \
        "자격증명 입력 요청: 키체인 잠금 해제 (키체인 hermes-worker). 60초 안에 열어야 하고 한 번만 열 수 있습니다."
    assert posted(login_card(kind="aside_unlock", origin=None, stores=()))["text"] == \
        "자격증명 입력 요청: Aside 금고 잠금 해제. 60초 안에 열어야 하고 한 번만 열 수 있습니다."
    assert posted(login_card(kind="macos_login_password", origin=None, stores=(), native_app="Example Daemon"))["text"] == \
        "Mac 비밀번호 입력 요청: 앱 화면을 확인하세요 (Example Daemon). 캡처 유효 시간 안에 한 번만 열고 제출하세요."
    assert posted(login_card(kind="macos_login_password", origin=None, stores=(), native_app=None))["text"] == \
        "Mac 비밀번호 입력 요청: 앱 화면을 확인하세요. 캡처 유효 시간 안에 한 번만 열고 제출하세요."


ATTEMPT = "1번째 제출을 저장하지 못했습니다(사유 keychain_locked). 같은 페이지에서 다시 보낼 수 있습니다. 남은 시도 2번."


def test_failed_submit_is_the_last_bullet_of_the_list_and_the_button_stays():
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    c = login_card(funnel=True, overwrite_stores=("hermes_vault",))
    n.update_link(n.post_link(c), c, ATTEMPT)
    (_, post), (method, upd) = fake.calls
    assert method == "chat_update" and upd["parse"] == "none"
    want = json.loads(json.dumps(post["blocks"]))
    want[1]["elements"][0]["elements"].append(bullet("실패한 제출", ATTEMPT))  # the rest is the card as posted
    assert upd["blocks"] == want
    assert upd["text"] == post["text"] + " " + ATTEMPT and URL not in upd["text"]


def updated(card: LinkCard, text: str) -> dict:
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    n.update(n.post_link(card), text)
    (_, _post), (method, upd) = fake.calls
    assert method == "chat_update" and upd["parse"] == "none"
    assert URL not in json.dumps(upd) and all(b["type"] != "actions" for b in upd["blocks"])
    return upd


def rich_items(blocks) -> list[list[dict]]:
    """The elements of every item of the bullet lists, in order."""
    return [item["elements"] for b in blocks if b["type"] == "rich_text" for lst in b["elements"]
            for item in lst["elements"]]


def shown_rows(blocks) -> list[tuple[str, str]]:
    """``(label, value)`` of each bullet: the bold label and the unstyled value without its two leading spaces."""
    out = []
    for label, value in rich_items(blocks):
        assert label["style"] == {"bold": True} and "style" not in value and value["text"].startswith("  ")
        out.append((label["text"], value["text"][2:]))
    return out


SAVED = {"target_profile": "default", "stores": [
    {"store": "hermes_vault", "saved": True, "origin": "https://admin.example.invalid", "profile": "default"},
    {"store": "aside_vault", "saved": True, "origin": "https://admin.example.invalid", "vault": "1a2b3c4d",
     "profiles": ["example-profile"]}]}


def test_saved_result_shows_what_happened_and_the_note_as_rows_and_keeps_its_sentence():
    c = login_card()
    text = result_text(c, "saved", SAVED)
    place = "https://admin.example.invalid 로그인"
    assert text == (f"저장 완료: {place}, 프로필 default; {place}, Aside 금고 1a2b3c4d. "
                    "Aside 금고 1a2b3c4d(example-profile)에 로그인을 넣었습니다.")  # docs/protocol.md 13
    upd = updated(c, text)
    assert shown_rows(upd["blocks"]) == [("저장 완료", f"{place}, 프로필 default; {place}, Aside 금고 1a2b3c4d"),
                                         ("참고", "Aside 금고 1a2b3c4d(example-profile)에 로그인을 넣었습니다.")]
    assert [b["type"] for b in upd["blocks"]] == ["rich_text"] and upd["text"] == text


API_ROWS = tuple(build_store_rows("api_key", [{"store": "env"}, {"store": "keychain", "reason": "백업", "needed": True}]))
API_KC = {"id": "exa-api-key", "service": "hermes-secure-input.exa-api-key", "account": "hermes-secure-input",
          "listed": False, "label": None, "used_by": None}
KC_ROW = {"store": "keychain", "service": "hermes-secure-input.exa-api-key"}
NAME = "API 키 '예시 키'"
END_STATES = {  # name: (kind, status, meta, rows)
    "partial with a touched item and an attempt": (
        "api_key", "saved",
        {"partial": True, "stores": [{"store": "env", "saved": True, "env_var": "EXA_API_KEY"},
                                     dict(KC_ROW, saved=False, error="keychain_write_failed", main_touched=True)],
         "attempts": [{"attempt": 1, "stores": [{"store": "keychain", "error": "keychain_write_failed"}]}]},
        [("일부만 저장", "EXA_API_KEY, 프로필 default"),
         ("실패", "Mac 키체인 hermes-secure-input.exa-api-key(사유 keychain_write_failed)"), ("요청", NAME),
         ("참고", "키체인 항목 `hermes-secure-input.exa-api-key`의 기존 값이 바뀌었을 수 있습니다."),
         ("실패한 제출", "1번째 Mac 키체인: keychain_write_failed.")]),
    "result unknown": (
        "api_key", "failed", {"reason": "store_timeout", "stores": [dict(KC_ROW, saved=None, error="store_timeout")]},
        [("결과", "저장 여부를 확인하지 못했습니다."), ("요청", NAME),
         ("저장소", "Mac 키체인 hermes-secure-input.exa-api-key(결과 확인 못 함)"),
         ("참고", "임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다. Hermes가 도는 컴퓨터에서 README의 "
                  "'남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요.")]),
    "saved to .env": ("api_key", "saved", {"storage": {"type": "env", "env_var": "EXA_API_KEY"}},
                      [("저장 완료", "EXA_API_KEY, 프로필 default")]),
    "keychain password changed": ("keychain_password", "saved", {"storage": {"keychain_file": "hermes-default"}},
                                  [("변경 완료", "키체인 hermes-default의 비밀번호를 바꿨습니다")]),
    "keychain unlocked": ("keychain_unlock", "saved", {}, [("잠금 해제 완료", "키체인 hermes-default")]),
    "bitwarden delivered": ("bitwarden_unlock", "delivered", {},
                            [("전달 완료", "Bitwarden 마스터 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다.")]),
    "aside delivered": ("aside_unlock", "delivered", {},
                        [("전달 완료", "Aside 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다.")]),
    "code delivered": ("otp_code", "delivered", {}, [("전달 완료", "accounts.example.com 일회용 코드를 로그인 페이지로 넘겼습니다")]),
    "not opened": ("api_key", "expired", {"reason": "open_window_passed"},
                   [("만료", "60초 안에 열리지 않았습니다"), ("요청", NAME)]),
    "not submitted": ("api_key", "expired", {"reason": "submit_window_passed"},
                      [("만료", "연 뒤 5분 안에 제출되지 않았습니다"), ("요청", NAME)]),
    "window passed while saving": ("api_key", "expired", {"reason": "window_passed_while_saving"},
                                   [("만료", "저장하는 동안 제출 시간이 지났고 저장하지 못했습니다"), ("요청", NAME)]),
    "window passed after a failed save": (
        "api_key", "expired", {"reason": "window_passed_after_failed_save"},
        [("만료", "보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다"), ("요청", NAME)]),
    "rejected on the page": ("api_key", "cancelled", {"reason": "user_cancelled"},
                             [("거절", "사용자가 입력 페이지에서 요청을 거절했습니다"), ("요청", NAME)]),
    "withdrawn by Hermes": ("api_key", "cancelled", {"reason": "terminated"},
                            [("취소", "Hermes 쪽에서 요청을 거두었습니다"), ("요청", NAME)]),
    "failed with a reason": ("api_key", "failed", {"reason": "too_many_attempts"},
                             [("실패", "저장하지 못했습니다"), ("요청", NAME), ("사유", "too_many_attempts")]),
    "code not handed over": ("otp_code", "failed", {"reason": "too_many_attempts"},
                             [("실패", "코드를 로그인 페이지로 넘기지 못했습니다"), ("요청", "일회용 코드 '예시 키'"),
                              ("사유", "too_many_attempts")]),
    "password not handed over": ("aside_unlock", "failed", {},
                                 [("실패", "비밀번호를 넘기지 못했습니다"), ("요청", "Aside 금고 잠금 해제 '예시 키'")]),
    "expired with a touched item": (
        "api_key", "expired", {"reason": "submit_window_passed", "stores": [dict(KC_ROW, saved=False, main_touched=True)]},
        [("만료", "연 뒤 5분 안에 제출되지 않았습니다"), ("요청", NAME),
         ("참고", "키체인 항목 `hermes-secure-input.exa-api-key`의 기존 값이 바뀌었을 수 있습니다.")]),
}


def end_card(kind: str, **over) -> LinkCard:
    d: dict = dict(kind=kind, label="예시 키", purpose="목적", target_profile="default", url=URL,
                   env_var="EXA_API_KEY" if kind == "api_key" else None,
                   site="accounts.example.com" if kind == "otp_code" else None,
                   stores=API_ROWS if kind == "api_key" else (), keychain=API_KC if kind == "api_key" else None)
    d.update(over)
    return LinkCard(**d)


@pytest.mark.parametrize("state", sorted(END_STATES))
def test_every_end_state_is_rows_of_what_happened_the_request_the_reason_and_the_notes(state):
    kind, status, meta, want = END_STATES[state]
    c = end_card(kind)
    text = result_text(c, status, meta)
    upd = updated(c, text)
    assert shown_rows(upd["blocks"]) == want
    assert [b["type"] for b in upd["blocks"]] == ["rich_text"]
    assert upd["text"] == text.replace("&", "&amp;").replace("<", "&lt;")
    for _, value in want:  # the rows hold the sentence's own words, nothing added
        assert value in text


def test_a_result_with_a_title_prefix_starts_with_it_as_a_note():
    c = end_card("api_key", title_prefix="[테스트]")
    upd = updated(c, result_text(c, "expired", {"reason": "open_window_passed"}))
    assert upd["blocks"][0] == {"type": "context",
                                "elements": [{"type": "plain_text", "text": "[테스트]", "emoji": False}]}
    assert shown_rows(upd["blocks"][1:]) == [("만료", "60초 안에 열리지 않았습니다"), ("요청", NAME)]
    assert [b["type"] for b in upd["blocks"]] == ["context", "rich_text"]


def test_a_result_sentence_from_elsewhere_is_one_result_row():
    note = "사용자가 확인한 단일 창에 입력을 전달했습니다. 저장하지 않았으며 인증 완료를 뜻하지 않습니다."
    upd = updated(end_card("macos_login_password"), note)
    assert upd["blocks"] == [bullet_list([bullet("결과", note)])]
    assert upd["text"] == note


TEXT_ELEMENT_MAX = 3000  # assumption: Slack documents no rich_text sizes (as a section's text)
RICH_TEXT_MAX = 12000  # assumption: a rich_text block's texts together (as the markdown block's documented total)


def units(s: str) -> int:
    """Length in UTF-16 code units (an emoji outside the BMP counts two), never less than in code points."""
    return len(s.encode("utf-16-le")) // 2


def assert_valid_rich_text(b) -> None:
    """The plugin's rich_text shape and the size assumption: bullet lists of items of text elements, each 1 to 3,000
    UTF-16 units without a line break, unstyled or bold only; at most 12,000 units in the block."""
    assert b["elements"] and set(b) == {"type", "elements"}
    total = 0
    for lst in b["elements"]:
        assert lst["type"] == "rich_text_list" and lst["style"] == "bullet" and lst["indent"] == 0 and lst["elements"]
        for item in lst["elements"]:
            assert item["type"] == "rich_text_section" and item["elements"] and set(item) == {"type", "elements"}
            for e in item["elements"]:
                assert e["type"] == "text" and set(e) <= {"type", "text", "style"}
                assert e.get("style", {"bold": True}) == {"bold": True}
                assert 1 <= units(e["text"]) <= TEXT_ELEMENT_MAX and not any(c in e["text"] for c in LINE_BREAKS)
                total += units(e["text"])
    assert total <= RICH_TEXT_MAX


def assert_valid_message(blocks) -> None:
    """Slack's documented limits for the block types the plugin uses (docs.slack.dev reference/block-kit), and the
    stated assumption for rich_text, which Slack does not document."""
    assert 1 <= len(blocks) <= 50
    for b in blocks:
        t = b["type"]
        if t == "rich_text":
            assert_valid_rich_text(b)
        elif t == "header":
            assert b["text"]["type"] == "plain_text" and 1 <= units(b["text"]["text"]) <= 150  # review P3-4
        elif t == "section":
            assert "text" in b or "fields" in b
            if "text" in b:
                assert 1 <= len(b["text"]["text"]) <= 3000
            if "fields" in b:
                assert 1 <= len(b["fields"]) <= 10 and all(1 <= len(f["text"]) <= 2000 for f in b["fields"])
        elif t == "context":
            assert 1 <= len(b["elements"]) <= 10 and all(1 <= len(e["text"]) <= 3000 for e in b["elements"])
        elif t == "actions":
            assert 1 <= len(b["elements"]) <= 25
            for e in b["elements"]:
                assert 1 <= len(e["text"]["text"]) <= 75 and len(e["url"]) <= 3000 and len(e["action_id"]) <= 255
        else:
            raise AssertionError(f"unexpected block type {t}")
    for o in text_objects(blocks):
        assert o["text"].strip() and not any(c in o["text"] for c in LINE_BREAKS)
        assert o["type"] == "mrkdwn" or o.get("emoji") is False or o["text"] == "입력 페이지 열기"


AMP = "&"  # the character that grows most once escaped (five characters)
LISTED_MAX = {"id": "a" * 40, "service": "S" * 128, "account": "x", "listed": True, "label": AMP * 120,
              "used_by": AMP * 120}


def longest_cards():
    every_store = {"api_key": [{"store": "env", "reason": AMP * 120},
                               {"store": "keychain", "reason": AMP * 120, "needed": True}],
                   "login": [{"store": s, "reason": AMP * 120} for s in ("hermes_vault", "aside_vault", "bitwarden")],
                   "secret": [{"store": "keychain", "reason": AMP * 120}]}
    for kind in ("api_key", "login", "secret", "otp_code", "keychain_password", "keychain_unlock",
                 "bitwarden_unlock", "aside_unlock", "macos_login_password"):
        stores = tuple(build_store_rows(kind, every_store[kind], aside=True, bitwarden=True)) \
            if kind in every_store else ()
        yield LinkCard(kind=kind, label=AMP * 80, purpose=AMP * 200, target_profile="p" * 64, url=URL,
                       env_var="A" * 128, origin="https://" + "a" * 63 + "." + "b" * 63 + ".example", site="a" * 200,
                       stores=stores, keychain=LISTED_MAX if kind in ("api_key", "secret") else None,
                       title_prefix="[" + "테스트" * 10 + "]", funnel=True,
                       overwrite_stores=tuple(r["store"] for r in stores), aside_excluded=20, capture=True,
                       native_app=AMP * 80, profile_editable=kind in ("api_key", "login", "secret"))


@pytest.mark.parametrize("card", list(longest_cards()), ids=lambda c: c.kind)
def test_the_longest_inputs_the_specs_allow_make_valid_messages(card):
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    ref = n.post_link(card)
    n.update_link(ref, card, ATTEMPT)
    meta = {"reason": "store_timeout", "stores": [{"store": "keychain", "saved": None, "error": "store_timeout",
                                                   "service": "S" * 128}],
            "attempts": [{"attempt": i, "stores": [{"store": "keychain", "error": "keychain_write_failed"}]}
                         for i in range(1, 4)]}
    for status, m in [("saved", {"partial": True, "stores": [{"store": "env", "saved": True, "env_var": "A" * 128},
                                                             {"store": "keychain", "saved": False,
                                                              "error": "keychain_acl_denied", "service": "S" * 128,
                                                              "main_touched": True, "main_created": True,
                                                              "tmp_left": True}]}),
                      ("failed", meta), ("expired", {}), ("cancelled", {"reason": "user_cancelled"})]:
        n.update(ref, result_text(card, status, m))
    for _method, payload in fake.calls:
        assert_valid_message(payload["blocks"])
        assert 1 <= len(payload["text"]) <= 4000


def test_a_value_longer_than_a_text_element_goes_on_in_the_same_bullet_uncut():
    """Assumption (Slack documents no rich_text sizes): a text element holds at most 3,000 characters, like a
    section's text. A longer value (only a raw card, far beyond the specs) goes on in more unstyled text elements of
    the same item, which Slack draws on the same line run."""
    label = "가" * 1990 + "&" * 10 + "나" * 2500  # 4,500 characters, as typed
    blocks = build_blocks(login_card(label=label))
    assert_valid_message(blocks)
    first, second = rich_items(blocks)[:2]
    assert first[0] == {"type": "text", "text": "이름표", "style": {"bold": True}}
    assert [len(e["text"]) for e in first[1:]] == [3000, 1502] and all(set(e) == {"type", "text"} for e in first[1:])
    assert "".join(e["text"] for e in first[1:]) == "  " + label
    assert second[0]["text"] == "목적"


def test_text_elements_are_measured_in_utf16_units():
    """Review P3-4: if Slack counts UTF-16 code units (as JavaScript does), an emoji outside the BMP counts two. The
    split counts units, so a value of such emoji stays inside the assumed 3,000 per element."""
    label = "\U0001F600" * 2001  # 4,002 units
    blocks = build_blocks(login_card(label=label))
    assert_valid_message(blocks)
    first = rich_items(blocks)[0]
    assert "".join(e["text"] for e in first[1:]) == "  " + label
    assert [units(e["text"]) for e in first[1:]] == [3000, 1004]


def test_an_unbounded_variable_name_keeps_one_item_and_few_blocks():
    """Review P2-1: the spec does not bound ``env_var``. A 90,000-character name is still one item, shown as its
    start and end (``notify.VALUE_MAX_CHARS``), and every payload stays inside the limits: text elements of at most
    3,000 units, at most 12,000 per block (the partial result's two long items go into two blocks), few blocks."""
    fake = FakeSlack()
    n = SlackNotifier(SlackTarget(channel="C1", thread_ts="1795.1", call=fake), fallback=None)
    name = "A" * 90000
    c = login_card(kind="api_key", origin=None, env_var=name, stores=())
    ref = n.post_link(c)
    n.update(ref, result_text(c, "saved", {"storage": {"type": "env", "env_var": name}}))
    n.update(ref, result_text(c, "saved", {"partial": True, "stores": [
        {"store": "env", "saved": True, "env_var": name},
        {"store": "keychain", "saved": False, "error": "keychain_write_failed",
         "service": "hermes-secure-input." + name.lower()}]}))
    for _m, p in fake.calls:
        assert_valid_message(p["blocks"])
        assert len(p["blocks"]) <= 6
        assert len([i for i in rich_items(p["blocks"]) if "A" * 100 in "".join(e["text"] for e in i)]) == 1
    assert [b["type"] for b in fake.calls[-1][1]["blocks"]].count("rich_text") == 2


def test_a_long_foreign_row_or_unlabelled_line_is_split_like_a_value():
    """Review P3-6: a foreign result row and a line without a plugin label go through the same 3,000-unit split."""
    from browser_credentials.notify import ResultText, result_blocks
    blocks = result_blocks(ResultText("x", [("가" * 5000, "값")]))
    assert_valid_message(blocks)
    (item,) = rich_items(blocks)
    assert "".join(e["text"] for e in item) == "가" * 5000 + ": 값" and len(item) == 2


def test_rows_that_would_pass_one_blocks_size_go_on_in_the_next_list_block():
    """Assumption: at most 12,000 characters in one rich_text block. The rows that would pass it (only a raw card
    far beyond the specs) go on, in order, in another rich_text list right below; a row is never split."""
    big = "가" * 5000
    rows = tuple(dict(r, reason=big) for r in build_store_rows("login", [{"store": "hermes_vault", "reason": "x"}]))
    blocks = build_blocks(login_card(label=big, purpose=big, stores=rows))
    assert_valid_message(blocks)
    assert [b["type"] for b in blocks] == ["header", "rich_text", "rich_text", "section", "actions"]
    assert [i[0]["text"] for i in rich_items(blocks[1:2])] == ["이름표", "목적", "사이트", "저장 위치"]
    assert [i[0]["text"] for i in rich_items(blocks[2:3])] == ["Hermes가 적은 이유(Hermes vault)", "저장될 프로필"]
    assert rich_items(blocks[2:3])[0][1:] == [{"type": "text", "text": '  "' + big[:2997]},
                                             {"type": "text", "text": big[2997:] + '"'}]


def test_the_text_message_gets_the_result_as_a_plain_str_with_the_same_words():
    from browser_credentials.notify import TextNotifier
    from test_notify import FakePost
    c = end_card("api_key")
    text = result_text(c, "expired", {"reason": "open_window_passed"})
    posts = FakePost()
    tn = TextNotifier(posts)
    tn.update(tn.post_link(c), text)
    assert posts.handles[0].edits == ["만료: 60초 안에 열리지 않았습니다 (API 키 '예시 키')"]
    assert type(posts.handles[0].edits[0]) is str  # not the row-carrying subclass


def test_a_title_too_long_for_a_header_stays_a_bold_section():
    prefix = "[" + "&" * 30 + "]"  # 152 characters once escaped, over the header's 150
    first = build_blocks(login_card(title_prefix=prefix))[0]
    assert first == {"type": "section",
                     "text": {"type": "mrkdwn", "text": "[" + "&amp;" * 30 + "] *자격증명 입력 요청: 사이트 로그인*"}}
