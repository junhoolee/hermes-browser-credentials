"""The usage log of saved logins (criterion 3): one ``login_use`` line per attempt, read back for the list and
``/browser-credentials log``."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from browser_credentials import audit, usage

SITE = "https://login.example.invalid"


class Svc:
    """What usage needs from the plugin: the Hermes root, the session profile and the caller."""

    def __init__(self, root: Path, profile: str = "default", requester=None):
        self.root = root
        self.profile = profile
        self._requester = requester or {"type": "agent", "profile": profile, "platform": "slack",
                                        "session_key": "agent:main:slack:thread:C1:1795.1", "user_id": "U123"}

    def hermes_root(self):
        return str(self.root)

    def session_profile(self):
        return self.profile

    def requester(self, rtype, **_kw):
        return dict(self._requester, type=rtype)


def lines_of(root: Path, profile_home: Path = None) -> list:
    path = (profile_home or root) / "logs" / "secure-input.jsonl"
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def test_login_use_is_an_audit_event():
    assert "login_use" in audit.EVENTS


def test_record_writes_one_login_use_line_with_the_audit_fields(hermes_root):
    svc = Svc(hermes_root)
    item = {"handle": "vault_1", "backend": "local", "origin": SITE, "identifier": "example-user@example.invalid"}
    assert usage.record(svc, item=item, outcome="ok", via="login_tool", requester=svc.requester("agent"))
    [line] = lines_of(hermes_root)
    assert tuple(line) == audit.AUDIT_FIELDS
    assert line["event"] == "login_use" and line["request_id"] is None and line["path_fp"] is None
    assert line["kind"] == "login" and line["stores"] == [] and line["target_profile"] == "default"
    assert line["storage"] == {"type": "vault", "origin": SITE}
    assert line["requester"]["user_id"] == "U123"
    assert line["detail"] == {"handle": "vault_1", "identifier_masked": "ex***@example.invalid", "outcome": "ok",
                              "via": "login_tool", "store": "hermes_vault"}


# -- reading back ------------------------------------------------------------------------------------------------------
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone(timedelta(hours=9)))


def use_line(days_ago: float, outcome="ok", *, site=SITE, idm="ex***@example.invalid", store="hermes_vault",
             requester=None, via="login_tool", **extra) -> dict:
    return {"ts": (NOW - timedelta(days=days_ago)).isoformat(), "event": "login_use", "request_id": None,
            "path_fp": None, "requester": requester or {"type": "agent", "profile": "default", "platform": "slack",
                                                        "session_key": "s", "user_id": "U123"},
            "purpose": None, "kind": "login", "label": None, "target_profile": "default",
            "storage": {"type": "vault", "origin": site}, "stores": [],
            "detail": {"handle": "vault_1", "identifier_masked": idm, "outcome": outcome, "via": via,
                       "store": store, **extra}}


def write_log(root: Path, records: list, junk: tuple = ()) -> None:
    path = root / "logs" / "secure-input.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
        for j in junk:
            f.write(j + "\n")


def test_reading_keeps_login_use_lines_only_and_skips_broken_ones(hermes_root):
    other = dict(use_line(1), event="saved")
    write_log(hermes_root, [use_line(2), other, use_line(1, "rejected")], junk=("{broken", "[1, 2]", ""))
    got = usage.read_uses(str(hermes_root), "default")
    assert [u["detail"]["outcome"] for u in got] == ["ok", "rejected"]


def test_reading_a_missing_log_is_empty(hermes_root):
    assert usage.read_uses(str(hermes_root), "default") == []


def test_summary_counts_ok_lines_of_the_last_30_days(hermes_root):
    write_log(hermes_root, [use_line(31), use_line(20), use_line(5, "rejected"), use_line(3), use_line(2, "refused",
                                                                                                      reason="scope")])
    s = usage.summarize(usage.read_uses(str(hermes_root), "default"), now=NOW)
    key = ("hermes_vault", SITE, "ex***@example.invalid")
    assert s["logins"][key]["uses_30d"] == 2
    assert s["logins"][key]["last_used"] == use_line(3)["ts"]
    assert s["refused_30d"] == 1
    assert s["since"] == use_line(31)["ts"] and s["since_within_30d"] is False


def test_summary_of_a_log_started_10_days_ago_says_so(hermes_root):
    write_log(hermes_root, [use_line(10), use_line(1)])
    s = usage.summarize(usage.read_uses(str(hermes_root), "default"), now=NOW)
    assert s["since"] == use_line(10)["ts"] and s["since_within_30d"] is True


def test_a_use_older_than_30_days_is_the_last_use_but_not_counted(hermes_root):
    write_log(hermes_root, [use_line(31)])
    s = usage.summarize(usage.read_uses(str(hermes_root), "default"), now=NOW)
    key = ("hermes_vault", SITE, "ex***@example.invalid")
    assert s["logins"][key] == {"last_used": use_line(31)["ts"], "uses_30d": 0}


def test_summary_counts_0_8_0_submitted_lines_together_with_0_7_0_ok_lines(hermes_root):
    """A log written by 0.7.0 (ok, rejected, fields_cleared) and then by 0.8.0 (submitted) is read as it is."""
    write_log(hermes_root, [use_line(9, "ok", fields_cleared=None), use_line(8, "rejected", fields_cleared=True),
                            use_line(6, "ok", via="core_direct"), use_line(4, "submitted"), use_line(2, "submitted"),
                            use_line(1, "needs_human", human_check="captcha")])
    uses = usage.read_uses(str(hermes_root), "default")
    assert [u["detail"]["outcome"] for u in uses] == ["ok", "rejected", "ok", "submitted", "submitted", "needs_human"]
    s = usage.summarize(uses, now=NOW)
    key = ("hermes_vault", SITE, "ex***@example.invalid")
    assert s["logins"][key] == {"last_used": use_line(2)["ts"], "uses_30d": 4}


def test_a_0_8_0_login_tool_line_has_no_fields_cleared_key(hermes_root):
    svc = Svc(hermes_root)
    rec = {"outcome": "submitted", "success": True, "handle": "vault_1", "identifier_masked": "ex***@example.invalid",
           "site": SITE, "final_url": SITE + "/home", "requester": svc.requester("agent"), "human_check": None,
           "reason": None, "backend": "local"}
    assert usage.record_login_exit(svc, rec)
    [line] = usage.read_uses(str(hermes_root), "default")
    assert line["detail"]["outcome"] == "submitted" and "fields_cleared" not in line["detail"]
