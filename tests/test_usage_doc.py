"""docs/protocol.md stays in step with the usage log: 11.12 and the ``login_use`` row of 12."""

from __future__ import annotations

from browser_credentials import usage
from test_protocol_doc import section, table_rows


def test_section_11_12_names_the_event_the_ways_in_and_the_command():
    s = section("### 11.12")
    for needle in ("`login_use`", "/browser-credentials log <사이트>", "!browser-credentials log", "`post_tool_call`",
                   "`pre_tool_call`", "`ctx.dispatch_tool`", "`last_used`", "`uses_30d`", "`refused_30d`",
                   "`since_within_30d`"):
        assert needle in s, needle
    for via in usage.VIAS:
        assert f"`{via}`" in s, via
    assert f"`LOG_LIMIT` = {usage.LOG_LIMIT}" in s


def test_section_11_12_says_what_is_counted():
    s = section("### 11.12")
    assert "`outcome`이 `submitted`이거나 `ok`인 줄만 센다" in s
    assert "`outcome`이 `refused`인 줄" in s


def test_section_11_12_has_every_result_word_in_korean():
    s = section("### 11.12")
    for words in list(usage.OUTCOME_KO.values()) + list(usage.REASON_KO.values()) + list(usage.VIA_KO.values()):
        assert words in s, words


def test_the_login_use_log_row():
    rows = {r[0].strip("`"): r[1] for r in table_rows(section("## 12."))}
    assert "login_use" in rows
    for field in ("handle", "identifier_masked", "outcome", "reason", "human_check", "via", "store",
                  "action", "unknown_handle", "core_error"):
        assert f"`{field}`" in rows["login_use"], field
    assert "0.7.0" in rows["login_use"] and "`fields_cleared`" in rows["login_use"]  # old lines may carry it
