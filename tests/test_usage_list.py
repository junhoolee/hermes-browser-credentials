"""The list shows each saved login's last use and its uses of the last 30 days (criterion 3-4), and the refused
attempts on top. The agent's list tool gets the same two fields."""

from __future__ import annotations

import json

from browser_credentials import inventory, usage
from test_inventory import _slack_format
from test_usage import NOW, SITE, use_line, write_log

OTHER = "https://other.example.invalid"


def listed(items, store="hermes_vault"):
    """A public inventory result with one login store."""
    return inventory.public({
        "success": True, "profile": "default", "filters": {"stores": None, "site": None},
        "stores": [{"store": store, "status": "ok", "reason": None, "count": len(items), "items": items},
                   {"store": "env", "status": "ok", "reason": None, "count": 1,
                    "items": [{"env_var": "EXAMPLE_API_KEY", "saved_by_plugin": True}]}],
        "other_profiles": [], "totals": {"counted": len(items) + 1, "uncounted_stores": []}, "note": inventory.NOTE})


ITEMS = [{"site": SITE, "identifier": "example-user@example.invalid", "identifier_type": "email"},
         {"site": OTHER, "identifier": "example-login", "identifier_type": "username"}]


def annotated(hermes_root, records):
    write_log(hermes_root, records)
    return usage.annotate_inventory(listed(ITEMS), usage.read_uses(str(hermes_root), "default"), now=NOW)


def test_logins_get_the_last_use_and_the_30_day_count(hermes_root):
    out = annotated(hermes_root, [use_line(31), use_line(20), use_line(5, "rejected"), use_line(3)])
    first, second = out["stores"][0]["items"]
    assert first["last_used"] == use_line(3)["ts"] and first["uses_30d"] == 2
    assert second["last_used"] is None and second["uses_30d"] == 0
    assert "last_used" not in out["stores"][1]["items"][0]  # .env has no logins
    assert out["usage"] == {"refused_30d": 0, "since": use_line(31)["ts"], "since_within_30d": False,
                            "refused_by_reason": {}}


def test_a_list_with_no_use_at_all(hermes_root):
    out = annotated(hermes_root, [])
    assert [(i["last_used"], i["uses_30d"]) for i in out["stores"][0]["items"]] == [(None, 0), (None, 0)]
    assert out["usage"] == {"refused_30d": 0, "since": None, "since_within_30d": False,
                            "refused_by_reason": {}}


def test_one_use_31_days_ago_is_the_last_use_and_not_counted(hermes_root):
    out = annotated(hermes_root, [use_line(31)])
    assert (out["stores"][0]["items"][0]["last_used"], out["stores"][0]["items"][0]["uses_30d"]) == \
        (use_line(31)["ts"], 0)


def test_the_two_fields_survive_the_public_filter():
    assert {"last_used", "uses_30d"} <= set(inventory.ITEM_FIELDS)
    assert "usage" in inventory.RESULT_FIELDS


def test_the_slack_text_shows_last_use_and_count(hermes_root):
    text = inventory.slack_text(annotated(hermes_root, [use_line(31), use_line(20), use_line(3)]), prefix="!")
    assert "- https://login.example.invalid `ex***@example.invalid`, 마지막 사용 2026-12-03 12:00, 최근 30일 2회" in text
    assert "- https://other.example.invalid `ex***`, 사용 기록 없음" in text
    assert "거절된 시도" not in text and "기록 시작" not in text


def test_the_slack_text_says_when_the_log_started_within_30_days(hermes_root):
    text = inventory.slack_text(annotated(hermes_root, [use_line(10), use_line(1)]), prefix="!")
    assert "최근 30일 횟수는 기록을 시작한 2026-11-26부터 셉니다." in text
    assert "최근 30일 2회" in text


def test_the_refused_attempts_are_on_top_and_only_when_there_are_some(hermes_root):
    text = inventory.slack_text(annotated(hermes_root, [use_line(40, "refused", reason="scope"),
                                                        use_line(2, "refused", reason="scope"),
                                                        use_line(1, "refused", reason="direct_call_blocked")]),
                                prefix="!")
    lines = text.splitlines()
    assert lines[1] == ("거절된 시도 2건(최근 30일): 쓸 수 없는 곳에서 1건, 직접 채우려 해서 막음 1건. "
                        "사이트별로는 !browser-credentials log <사이트>, 모든 사이트는 !browser-credentials log 로 봅니다.")


def test_the_list_text_survives_the_slack_adapter(hermes_root):
    text = inventory.slack_text(annotated(hermes_root, [use_line(10), use_line(1, "refused", reason="scope")]),
                                prefix="!")
    sent = _slack_format(text)
    assert "`ex***@example.invalid`" in sent and "`ex***`" in sent
    assert "https://login.example.invalid" in sent and "마지막 사용 2026-11-26 12:00, 최근 30일 1회" in sent
    assert "거절된 시도 1건(최근 30일)" in sent
    assert sent.count("`") % 2 == 0 and "_*" not in sent and "*_" not in sent


def test_the_plugin_list_and_the_agent_tool_carry_the_two_fields(hermes_root, monkeypatch):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx

    write_log(hermes_root, [use_line(3)])
    svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root))
    monkeypatch.setattr(inventory, "build", lambda deps, stores=None, site=None: listed(ITEMS))
    monkeypatch.setattr(usage, "_now", lambda: NOW)
    tool = json.loads(svc.tool_inventory({}))
    assert tool["stores"][0]["items"][0]["last_used"] == use_line(3)["ts"]
    assert tool["stores"][0]["items"][0]["uses_30d"] == 1 and tool["usage"]["refused_30d"] == 0
    text = svc.command("list", platform="slack")
    assert "마지막 사용 2026-12-03 12:00, 최근 30일 1회" in text
