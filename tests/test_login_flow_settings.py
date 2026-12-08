"""Settings of the login tool: ``login_timeout_seconds`` and ``login_hints`` (read from settings only)."""

from __future__ import annotations

import logging

import pytest

from browser_credentials import timeouts


@pytest.fixture(autouse=True)
def _fresh_warnings():
    timeouts._reset_warnings()
    yield
    timeouts._reset_warnings()


def test_login_timeout_default_is_90_without_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_login_timeout(None) == 90
    assert not caplog.records


@pytest.mark.parametrize("value", [20, 21, 90, 299, 300])
def test_login_timeout_accepts_integers_from_20_to_300(value):
    assert timeouts.parse_login_timeout(value) == value


@pytest.mark.parametrize("value", [19, 301, 0, -5, True, "90", "slow-site", 90.0, [90]])
def test_login_timeout_refused_value_is_90_with_one_warning(value, caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts.parse_login_timeout(value) == 90
        assert timeouts.parse_login_timeout(value) == 90
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1 and "login_timeout_seconds" in lines[0]
    if isinstance(value, str) and not value.isdigit():
        assert value not in lines[0]


# -- login_hints -----------------------------------------------------------------------------------------------------
from browser_credentials.login_flow import parse_hints  # noqa: E402


def test_hints_by_site_address():
    hints = parse_hints({"https://login.example.invalid/": {"identifier_selector": "#user", "next_selector": "#go",
                                                            "submit_selector": "#send",
                                                            "success_url_pattern": "/home$",
                                                            "allow_new_password": True}})
    assert hints == {"https://login.example.invalid": {"identifier_selector": "#user", "next_selector": "#go",
                                                       "submit_selector": "#send", "success_url_pattern": "/home$",
                                                       "allow_new_password": True}}


def test_unset_hints_are_empty():
    assert parse_hints(None) == {}


@pytest.mark.parametrize("entry,field", [
    ({"identifier_selector": ""}, "identifier_selector"),
    ({"next_selector": 5}, "next_selector"),
    ({"submit_selector": "x" * 201}, "submit_selector"),
    ({"allow_new_password": "yes"}, "allow_new_password"),
    ({"password_selector": "#pw"}, "password_selector"),
])
def test_a_wrong_entry_is_left_out_alone_and_logged_by_number_and_field(entry, field, caplog):
    value = {"https://good.example.invalid": {"next_selector": "#next"},
             "https://bad.example.invalid": entry}
    with caplog.at_level(logging.WARNING):
        hints = parse_hints(value)
    assert hints == {"https://good.example.invalid": {"next_selector": "#next"}}
    lines = [r.getMessage() for r in caplog.records]
    assert lines == [f"browser-credentials: login_hints item 2 left out (field {field})"]


@pytest.mark.parametrize("pattern", ["/home$", "(unclosed"])
def test_a_0_7_0_entry_with_success_url_pattern_keeps_the_whole_site_entry(pattern, caplog):
    """0.8.0 does not use success_url_pattern; an old setting with it (even one that is not a valid regex) must not
    lose the site's other hints."""
    value = {"https://login.example.invalid": {"submit_selector": "#send", "success_url_pattern": pattern,
                                               "allow_new_password": True}}
    with caplog.at_level(logging.WARNING):
        hints = parse_hints(value)
    assert hints["https://login.example.invalid"]["submit_selector"] == "#send"
    assert hints["https://login.example.invalid"]["allow_new_password"] is True
    assert not caplog.records


def test_a_hint_entry_keyed_by_something_that_is_not_an_address_is_left_out(caplog):
    with caplog.at_level(logging.WARNING):
        assert parse_hints({"login.example.invalid": {"next_selector": "#n"}}) == {}
    assert "item 1 left out (field origin)" in caplog.records[0].getMessage()


def test_hints_that_are_not_a_table_are_ignored_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert parse_hints(["#user"]) == {}
    assert len(caplog.records) == 1 and "#user" not in caplog.records[0].getMessage()


def test_the_tool_takes_no_selector_argument():
    from browser_credentials.plugin import LOGIN_SCHEMA
    params = LOGIN_SCHEMA["parameters"]
    assert set(params["properties"]) == {"site", "handle"}
    assert params["additionalProperties"] is False
