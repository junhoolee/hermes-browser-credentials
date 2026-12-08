"""``/browser-credentials log <사이트>`` (criterion 3-4): the last 20 uses of one site, newest first, straight from the command
handler (no model)."""

from __future__ import annotations

import pytest

from browser_credentials import command, usage
from browser_credentials.command import CommandError, parse_command
from test_inventory import _slack_format
from test_usage import NOW, SITE, use_line, write_log

HOST = "login.example.invalid"


def text_for(hermes_root, site=HOST):
    return usage.log_text(usage.read_uses(str(hermes_root), "default"), site, profile="default", prefix="!", now=NOW)


def test_the_command_parses_one_site():
    assert parse_command("log login.example.invalid") == command.ParsedCommand(action="log", site=HOST)
    assert parse_command("log https://login.example.invalid/x?y=1").site == "https://login.example.invalid/x?y=1"


@pytest.mark.parametrize("raw", ["log a.example.invalid b.example.invalid", "log --site a.example.invalid"])
def test_the_command_wants_exactly_one_site(raw):
    with pytest.raises(CommandError):
        parse_command(raw)


def test_usage_and_hint_name_the_log_command():
    assert "/browser-credentials log [<사이트>]" in command.USAGE
    from browser_credentials import plugin as plugin_mod
    assert "log [<사이트>]" in plugin_mod.COMMAND_ARGS_HINT


def test_no_use_says_zero(hermes_root):
    assert text_for(hermes_root) == f"`{HOST}`에서 저장된 로그인을 쓴 기록이 없습니다(프로필 default, 0건)."


def test_a_wrong_site_says_how_to_write_it(hermes_root):
    assert "호스트" in text_for(hermes_root, site="not a site")


def test_twenty_newest_first(hermes_root):
    write_log(hermes_root, [use_line(25 - i, outcome="ok") for i in range(25)])
    lines = text_for(hermes_root).splitlines()
    assert lines[0] == f"`{HOST}` 로그인 사용 기록(프로필 default): 최신순 20건, 전체 25건"
    rows = [ln for ln in lines if ln.startswith("- ")]
    assert len(rows) == 20
    assert rows[0].startswith("- " + usage.when_text(use_line(1)["ts"]))
    assert rows[-1].startswith("- " + usage.when_text(use_line(20)["ts"]))


def test_a_line_shows_time_result_caller_and_masked_id(hermes_root):
    write_log(hermes_root, [use_line(1)])
    row = [ln for ln in text_for(hermes_root).splitlines() if ln.startswith("- ")][0]
    assert row == "- 2026-12-05 12:00 성공, 시킨 곳 Slack 사용자 `U123`, 아이디 `ex***@example.invalid`, 로그인 도구"


def test_a_cron_job_is_named(hermes_root):
    req = {"type": "agent", "profile": "default", "platform": "", "session_key": "", "user_id": "",
           "cron": {"id": "job-1", "name": "example-nightly-check"}}
    write_log(hermes_root, [use_line(1, requester=req, via="enter_code_tool")])
    assert "시킨 곳 예약 작업 `example-nightly-check`" in text_for(hermes_root)
    assert "코드 입력 도구" in text_for(hermes_root)


@pytest.mark.parametrize("outcome, extra, words", [
    ("submitted", {}, "제출함"),
    ("ok", {}, "성공"),
    ("rejected", {}, "사이트가 거절"),
    ("needs_human", {"human_check": "captcha"}, "사람 확인 필요(보안 문자)"),
    ("needs_human", {"human_check": "code_without_key"}, "사람 확인 필요(일회용 코드, 저장된 2차 인증 키 없음)"),
    ("refused", {"reason": "scope"}, "거절(쓸 수 있는 곳이 아님)"),
    ("refused", {"reason": "direct_call_blocked"}, "거절(에이전트가 직접 채우려 해서 막음)"),
    ("origin_mismatch", {}, "페이지 주소가 저장된 사이트와 달라 멈춤"),
    ("timeout", {}, "시간 초과"),
])
def test_results_are_in_words(hermes_root, outcome, extra, words):
    write_log(hermes_root, [use_line(1, outcome, **extra)])
    assert words in text_for(hermes_root)
    for word in ("handle", "origin", "scope", "outcome", outcome if outcome != "timeout" else "x-none"):
        assert word not in text_for(hermes_root).replace(HOST, "")


def test_0_7_0_lines_with_fields_cleared_are_read_and_the_key_is_not_shown(hermes_root):
    write_log(hermes_root, [use_line(1, "rejected", fields_cleared=False), use_line(2, "rejected", fields_cleared=True),
                            use_line(3, "submitted")])
    rows = [ln for ln in text_for(hermes_root).splitlines() if ln.startswith("- ")]
    assert len(rows) == 3 and "사이트가 거절" in rows[0] and "제출함" in rows[2]
    assert not any("입력칸" in r for r in rows)


def test_the_refused_attempts_of_the_site_are_on_top(hermes_root):
    write_log(hermes_root, [use_line(2, "refused", reason="scope"), use_line(1),
                            use_line(1, "refused", site="https://other.example.invalid", reason="scope")])
    lines = text_for(hermes_root).splitlines()
    assert lines[1] == "거절된 시도 1건(최근 30일): 쓸 수 없는 곳에서 1건."


def test_only_the_site_and_its_subdomains(hermes_root):
    write_log(hermes_root, [use_line(3, site="https://other.example.invalid"),
                            use_line(2, site="https://sso.login.example.invalid"), use_line(1)])
    rows = [ln for ln in text_for(hermes_root).splitlines() if ln.startswith("- ")]
    assert len(rows) == 2 and "`https://sso.login.example.invalid`" in rows[1] and "sso" not in rows[0]


def test_an_address_is_taken_by_its_host(hermes_root):
    write_log(hermes_root, [use_line(1)])
    assert "전체 1건" in text_for(hermes_root, site="https://login.example.invalid/login?next=x")


def test_the_log_text_survives_the_slack_adapter(hermes_root):
    write_log(hermes_root, [use_line(2, "refused", reason="scope"), use_line(1, "rejected", fields_cleared=False)])
    text = text_for(hermes_root)
    sent = _slack_format(text)
    assert f"`{HOST}`" in sent and "`U123`" in sent and "`ex***@example.invalid`" in sent
    assert sent.count("`") % 2 == 0 and "_*" not in sent and "*_" not in sent
    assert "사이트가 거절" in sent


def test_the_command_answers_from_the_handler(hermes_root, monkeypatch):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx

    write_log(hermes_root, [use_line(1)])
    monkeypatch.setattr(usage, "_now", lambda: NOW)
    svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root))
    out = svc.command("log login.example.invalid", platform="slack")
    assert out.startswith(f"`{HOST}` 로그인 사용 기록(프로필 default)") and "성공" in out
    assert svc.ctx.dispatched == []  # nothing else was called


def test_a_0_8_line_with_device_approval_still_reads():
    """0.9.0's login tool never writes device_approval, but a log kept from 0.8.x holds such lines."""
    from browser_credentials import login_flow
    assert "device_approval" not in login_flow.HUMAN_CHECKS
    assert usage.result_text({"outcome": "needs_human", "human_check": "device_approval"}) == "사람 확인 필요(휴대폰 승인)"
