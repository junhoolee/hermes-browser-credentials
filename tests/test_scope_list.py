"""What the list and the log show of where logins may be used (docs/protocol.md 11.12, 11.13):
- each login line of ``/browser-credentials list`` says where it may be used, or that no place is written;
- the refused attempts on top are split by reason (only the reasons that happened);
- ``/browser-credentials log`` without a site shows every site's last 20 lines, a line without a site as "사이트 모름".
Every text goes through Hermes' Slack adapter unchanged."""

from __future__ import annotations

import html
import json

import pytest

from browser_credentials import inventory, scope, usage
from browser_credentials.command import ParsedCommand, parse_command
from test_inventory import _slack_format
from test_usage import NOW, SITE, use_line, write_log
from test_usage_list import ITEMS, OTHER, listed


def entry_for(site, identifier, allow, approval=False):
    item = {"backend": "local", "origin": site, "identifier": identifier}
    return scope.login_key(item), dict(scope.new_entry(item), allow=allow, approval_required=approval)


def list_text(hermes_root, monkeypatch, settings=None, records=()):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx
    settings = dict(settings or {})
    write_log(hermes_root, list(records))
    svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root),
                      settings=lambda k, d: settings.get(k, d))
    monkeypatch.setattr(inventory, "build", lambda deps, stores=None, site=None: listed(ITEMS))
    monkeypatch.setattr(usage, "_now", lambda: NOW)
    return svc, svc.command("list", platform="slack")


# -- the login lines --------------------------------------------------------------------------------------------------
def test_each_login_line_says_where_it_may_be_used(hermes_root, monkeypatch):
    k1, e1 = entry_for(SITE, "example-user@example.invalid",
                       [{"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"},
                        {"type": "cron", "name": "example-job"}], approval=True)
    scope.save(str(hermes_root), "default", {"version": 1, "logins": {k1: e1}})
    _svc, text = list_text(hermes_root, monkeypatch)
    assert ("- https://login.example.invalid `ex***@example.invalid`, 사용 기록 없음, "
            "쓸 수 있는 곳 Slack 사용자 `UEXAMPLE1`, 예약 작업 `example-job`, 승인 필요") in text
    assert "- https://other.example.invalid `ex***`, 사용 기록 없음, 쓸 수 있는 곳 없음(제한 없음)" in text
    sent = _slack_format(text)
    assert "`UEXAMPLE1`" in sent and "`example-job`" in sent and "`ex***@example.invalid`" in sent


def test_closed_default_says_blocked(hermes_root, monkeypatch):
    _svc, text = list_text(hermes_root, monkeypatch, {"login_scope_default": "closed"})
    assert "쓸 수 있는 곳 없음(막힘)" in text and "제한 없음" not in text


def test_a_broken_scope_file_says_so_on_the_lines(hermes_root, monkeypatch):
    file = scope.path(str(hermes_root), "default")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{")
    _svc, text = list_text(hermes_root, monkeypatch)
    assert "쓸 수 있는 곳을 읽지 못함(설정 오류)" in text


def test_the_agent_list_tool_does_not_get_the_places(hermes_root, monkeypatch):
    k1, e1 = entry_for(SITE, "example-user@example.invalid",
                       [{"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}])
    scope.save(str(hermes_root), "default", {"version": 1, "logins": {k1: e1}})
    svc, _text = list_text(hermes_root, monkeypatch)
    assert "UEXAMPLE1" not in svc.tool_inventory({})


# -- the refused attempts, by reason ----------------------------------------------------------------------------------
REFUSALS = [use_line(2, "refused", reason="scope"), use_line(2, "refused", reason="scope"),
            use_line(1, "refused", reason="direct_call_blocked", via="core_blocked"),
            use_line(1, "refused", reason="direct_call_blocked", via="core_blocked"),
            use_line(1, "refused", reason="direct_call_blocked", via="core_blocked"),
            use_line(40, "refused", reason="scope")]


def test_the_list_head_splits_the_refusals_by_reason(hermes_root, monkeypatch):
    _svc, text = list_text(hermes_root, monkeypatch, records=REFUSALS)
    head = text.splitlines()[1]
    assert head == ("거절된 시도 5건(최근 30일): 쓸 수 없는 곳에서 2건, 직접 채우려 해서 막음 3건. "
                    "사이트별로는 !browser-credentials log <사이트>, 모든 사이트는 !browser-credentials log 로 봅니다.")
    assert html.unescape(_slack_format(text).splitlines()[1]) == head


def test_one_reason_only_names_that_reason(hermes_root, monkeypatch):
    _svc, text = list_text(hermes_root, monkeypatch, records=[use_line(1, "refused", reason="approval_timeout")])
    assert text.splitlines()[1].startswith("거절된 시도 1건(최근 30일): 승인 시간 지남 1건. ")


def test_no_refusal_no_line(hermes_root, monkeypatch):
    _svc, text = list_text(hermes_root, monkeypatch, records=[use_line(1)])
    assert "거절된 시도" not in text


def test_the_split_adds_up_to_the_total():
    s = usage.summarize(REFUSALS + [use_line(1, "refused")], NOW)
    assert s["refused_30d"] == 6 and sum(s["refused_by_reason"].values()) == 6
    assert s["refused_by_reason"] == {"scope": 2, "direct_call_blocked": 3, None: 1} or \
        s["refused_by_reason"] == {"scope": 2, "direct_call_blocked": 3, "unknown": 1}


def test_the_split_survives_the_public_filter():
    raw = listed(ITEMS)
    raw["usage"] = {"refused_30d": 3, "since": None, "since_within_30d": False,
                    "refused_by_reason": {"scope": 1, "direct_call_blocked": 2, "BAD WORD": 9, "x": "y"}}
    assert inventory.public(raw)["usage"]["refused_by_reason"] == {"scope": 1, "direct_call_blocked": 2}


def test_the_log_head_splits_too(hermes_root):
    write_log(hermes_root, REFUSALS)
    text = usage.log_text(usage.read_uses(str(hermes_root), "default"), "login.example.invalid", profile="default",
                          prefix="!", now=NOW)
    assert text.splitlines()[1] == "거절된 시도 5건(최근 30일): 쓸 수 없는 곳에서 2건, 직접 채우려 해서 막음 3건."


# -- /browser-credentials log without a site ---------------------------------------------------------------------------------
def test_log_without_a_site_parses():
    assert parse_command("log") == ParsedCommand(action="log", site=None)


def test_log_without_a_site_shows_every_site_and_unknown_sites(hermes_root):
    unknown = use_line(1, "refused", site=None, idm=None, reason="direct_call_blocked", via="core_blocked",
                       action="fill", unknown_handle=True)
    unknown["detail"]["handle"] = None
    write_log(hermes_root, [use_line(3), use_line(2, site=OTHER, idm="ex***"), unknown])
    text = usage.log_text(usage.read_uses(str(hermes_root), "default"), None, profile="default", prefix="!",
                          now=NOW)
    lines = text.splitlines()
    assert lines[0] == "모든 사이트의 로그인 사용 기록(프로필 default): 최신순 3건, 전체 3건"
    rows = [x for x in lines if x.startswith("- ")]
    assert len(rows) == 3
    assert "사이트 모름" in rows[0] and "에이전트가 직접 채우려 해서 막음" in rows[0]
    assert "사이트 `other.example.invalid`" in rows[1] and "사이트 `login.example.invalid`" in rows[2]
    assert "example-user" not in text and "vault_1" not in text
    sent = _slack_format(text)
    assert sent == text or sent.replace("&", "&amp;") == text.replace("&", "&amp;")
    assert "`other.example.invalid`" in sent and "`ex***@example.invalid`" in sent


def test_log_without_a_site_and_no_lines(hermes_root):
    assert usage.log_text([], None, profile="default", prefix="!", now=NOW) == \
        "저장된 로그인을 쓴 기록이 없습니다(프로필 default, 0건)."


def test_log_without_a_site_keeps_twenty(hermes_root):
    write_log(hermes_root, [use_line(25 - i) for i in range(25)])
    text = usage.log_text(usage.read_uses(str(hermes_root), "default"), None, profile="default", prefix="!",
                          now=NOW)
    assert len([x for x in text.splitlines() if x.startswith("- ")]) == 20


def test_a_line_with_agent_text_as_site_shows_no_text(hermes_root):
    odd = use_line(1, "refused", site="javascript:alert(1) example-user@example.invalid", reason="scope")
    write_log(hermes_root, [odd])
    text = usage.log_text(usage.read_uses(str(hermes_root), "default"), None, profile="default", prefix="!",
                          now=NOW)
    assert "example-user" not in text and "javascript" not in text and "alert" not in text


def test_usage_and_hint_say_log_without_a_site():
    from browser_credentials.command import USAGE
    from browser_credentials.plugin import COMMAND_ARGS_HINT
    assert "/browser-credentials log [<사이트>]" in USAGE and "log [<사이트>]" in COMMAND_ARGS_HINT


def test_the_plugin_command_log_without_a_site(hermes_root):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx
    write_log(hermes_root, [use_line(1)])
    svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root))
    assert svc.command("log", platform="slack").startswith("모든 사이트의 로그인 사용 기록")


@pytest.mark.parametrize("raw", ["log a.example.invalid b.example.invalid", "log --site a.example.invalid"])
def test_log_still_takes_at_most_one_site(raw):
    from browser_credentials.command import CommandError
    with pytest.raises(CommandError):
        parse_command(raw)


def test_json_dump_of_a_list_result_has_no_unmasked_id(hermes_root, monkeypatch):
    _svc, text = list_text(hermes_root, monkeypatch, records=REFUSALS)
    assert "example-user" not in text and "example-login" not in text
    assert "example-user" not in json.dumps(text)
