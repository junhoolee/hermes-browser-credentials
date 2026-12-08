"""The two link time limits and ``use_funnel`` as plugin settings (browser_credentials/timeouts.py)."""

import json
import logging
from pathlib import Path

import pytest

from browser_credentials import timeouts

FIXTURE = Path(__file__).parent / "fixtures" / "duration_ko_cases.json"


@pytest.fixture(autouse=True)
def _fresh_warnings():
    timeouts._reset_warnings()
    yield
    timeouts._reset_warnings()


# -- setting parse (card 5.1) ------------------------------------------------------------------

@pytest.mark.parametrize("value", [15, 60, 90, 600])
def test_open_setting_accepts_integers_in_range(value, caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_setting("open_timeout_seconds", value) == value
    assert caplog.records == []


@pytest.mark.parametrize("value", [60, 300, 3600])
def test_submit_setting_accepts_integers_in_range(value):
    assert timeouts.parse_setting("submit_timeout_seconds", value) == value


@pytest.mark.parametrize("name,value,default", [
    ("open_timeout_seconds", 14, 60), ("open_timeout_seconds", 601, 60),
    ("submit_timeout_seconds", 59, 300), ("submit_timeout_seconds", 3601, 300),
    ("open_timeout_seconds", True, 60), ("open_timeout_seconds", False, 60),
    ("open_timeout_seconds", 90.0, 60), ("submit_timeout_seconds", "90", 300),
    ("submit_timeout_seconds", [90], 300),
])
def test_bad_setting_uses_default(name, value, default, caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_setting(name, value) == default
    assert len(caplog.records) == 1


def test_unset_setting_is_default_without_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_setting("open_timeout_seconds", None) == 60
        assert timeouts.parse_setting("submit_timeout_seconds", None) == 300
    assert caplog.records == []


@pytest.mark.parametrize("value,shown", [(14, "14"), (90.0, "90.0"), (True, "True"),
                                         ("secret-ish text", "str"), ([1, 2], "list"), ({"a": 1}, "dict")])
def test_warning_text_shows_numbers_and_only_the_type_otherwise(value, shown, caplog):
    with caplog.at_level(logging.WARNING):
        timeouts.parse_setting("open_timeout_seconds", value)
    assert [r.getMessage() for r in caplog.records] == [
        f"browser-credentials: setting open_timeout_seconds is not an integer from 15 to 600 (got {shown}); using 60"]
    assert "secret-ish" not in caplog.text


def test_submit_warning_text(caplog):
    with caplog.at_level(logging.WARNING):
        timeouts.parse_setting("submit_timeout_seconds", 59)
    assert caplog.records[0].getMessage() == (
        "browser-credentials: setting submit_timeout_seconds is not an integer from 60 to 3600 (got 59); using 300")


def test_same_bad_value_warns_once_per_process(caplog):
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            timeouts.parse_setting("open_timeout_seconds", 5)
        timeouts.parse_setting("open_timeout_seconds", 6)  # another shown value: one more line
        timeouts.parse_setting("submit_timeout_seconds", 5)  # another setting: one more line
    assert len(caplog.records) == 3


def test_from_settings_reads_each_setting_alone(caplog):
    got = {"open_timeout_seconds": 90, "submit_timeout_seconds": "x"}
    with caplog.at_level(logging.WARNING):
        t = timeouts.from_settings(lambda key, default: got.get(key, default))
    assert (t.open_s, t.submit_s) == (90, 300)  # the bad submit setting leaves open alone
    assert len(caplog.records) == 1


def test_default_timeouts():
    assert (timeouts.Timeouts().open_s, timeouts.Timeouts().submit_s) == (60, 300)


# -- use_funnel (card, latest scope A) ---------------------------------------------------------

def test_use_funnel_only_true_turns_it_on(caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_use_funnel(True) is True
        assert timeouts.parse_use_funnel(False) is False
        assert timeouts.parse_use_funnel(None) is False
    assert caplog.records == []


@pytest.mark.parametrize("value,shown", [("true", "str"), (1, "1"), ("yes", "str"), ([True], "list")])
def test_use_funnel_other_values_are_false_with_one_warning(value, shown, caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_use_funnel(value) is False
        assert timeouts.parse_use_funnel(value) is False
    assert [r.getMessage() for r in caplog.records] == [
        f"browser-credentials: setting use_funnel is not true or false (got {shown}); using false"]


# -- server-side clamp (card 5.2-5) ------------------------------------------------------------

@pytest.mark.parametrize("key,value,want", [
    ("open", 20, 20.0), ("open", 1, 1.0), ("open", 0.5, 0.5), ("open", 10000, 600.0),
    ("open", 0, 60.0), ("open", -5, 60.0), ("open", True, 60.0), ("open", "30", 60.0), ("open", None, 60.0),
    ("submit", 90, 90.0), ("submit", 2.0, 2.0), ("submit", 10000, 3600.0), ("submit", 0, 300.0),
    ("submit", False, 300.0),
])
def test_server_ttl(key, value, want):
    assert timeouts.server_ttl(key, value) == want


# -- stale record limit (card 5.2-6) -----------------------------------------------------------

def test_record_stale_after():
    assert timeouts.stale_after_s(timeouts.Timeouts(90, 600)) == 90 + 600 + 120
    assert timeouts.record_stale_after(810) == 810
    assert timeouts.record_stale_after(None) == 480
    assert timeouts.record_stale_after("810") == 480
    assert timeouts.record_stale_after(True) == 480
    assert timeouts.record_stale_after(0) == 480
    assert timeouts.record_stale_after(-1) == 480
    assert timeouts.record_stale_after(99999) == 600 + 3600 + 120


# -- Korean durations (card 5.4) ---------------------------------------------------------------

def test_duration_ko_matches_shared_cases():
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert [c["seconds"] for c in cases] == [1, 15, 30, 59, 60, 61, 90, 119, 120, 300, 600, 3599, 3600]
    for c in cases:
        assert timeouts.duration_ko(c["seconds"]) == c["text"], c
