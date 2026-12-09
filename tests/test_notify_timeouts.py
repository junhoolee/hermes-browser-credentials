"""Slack sentences built from the request's own time limits and Funnel mode (card 5.5, latest scope C)."""

from browser_credentials.notify import (FUNNEL_TEXT, LIFETIME_TEXT, LinkCard, build_blocks, fallback_text, lifetime_text,
                                 result_text)
from test_notify import read_lines

URL = "https://fake-host.example-tailnet.ts.net/TOKEN_abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG/"


def card(**over):
    d = dict(kind="api_key", label="Exa 키", purpose="검색에 필요합니다", target_profile="default", url=URL,
             env_var="EXA_API_KEY")
    d.update(over)
    return LinkCard(**d)


def shown(blocks):
    """The lines a person reads (test_notify.read_lines; readability fix: rows instead of one paragraph)."""
    return "\n".join(read_lines(blocks))


def test_default_lifetime_text_is_todays_text():
    assert LIFETIME_TEXT == "60초 안에 열어야 하고 한 번만 열 수 있습니다. 연 뒤 5분 안에 제출하세요."
    assert lifetime_text(60, 300) == LIFETIME_TEXT
    assert fallback_text(card()).splitlines()[-2] == LIFETIME_TEXT


def test_lifetime_text_with_set_limits():
    c = card(open_s=90, submit_s=600)
    want = "1분 30초 안에 열어야 하고 한 번만 열 수 있습니다. 연 뒤 10분 안에 제출하세요."
    assert want in fallback_text(c) and want in shown(build_blocks(c))
    assert LIFETIME_TEXT not in fallback_text(c)


def test_expired_texts_default_are_todays_texts():
    assert result_text(card(), "expired", {"reason": "open_window_passed"}) == (
        "만료: 60초 안에 열리지 않았습니다 (API 키 'Exa 키')")
    assert result_text(card(), "expired", {"reason": "submit_window_passed"}) == (
        "만료: 연 뒤 5분 안에 제출되지 않았습니다 (API 키 'Exa 키')")


def test_expired_texts_with_set_limits():
    c = card(open_s=90, submit_s=600)
    assert result_text(c, "expired", {"reason": "open_window_passed"}) == (
        "만료: 1분 30초 안에 열리지 않았습니다 (API 키 'Exa 키')")
    assert result_text(c, "expired", {"reason": "submit_window_passed"}) == (
        "만료: 연 뒤 10분 안에 제출되지 않았습니다 (API 키 'Exa 키')")


def test_funnel_line_only_when_the_link_opens_on_the_internet():
    assert FUNNEL_TEXT == "이 링크는 인터넷에서 열립니다(Tailscale Funnel)."
    assert FUNNEL_TEXT not in fallback_text(card()) and FUNNEL_TEXT not in shown(build_blocks(card()))
    c = card(funnel=True)
    lines = fallback_text(c).splitlines()
    assert lines[-3:-1] == [LIFETIME_TEXT, FUNNEL_TEXT]
    assert FUNNEL_TEXT in shown(build_blocks(c))


def test_default_card_lines_unchanged():
    assert fallback_text(card()).splitlines() == [
        "자격증명 입력 요청: API 키", "이름표: Exa 키", "목적: 검색에 필요합니다", "변수: EXA_API_KEY",
        "저장될 프로필: default (페이지에서 바꿀 수 있음)", LIFETIME_TEXT, f"입력 페이지 열기: {URL}"]
