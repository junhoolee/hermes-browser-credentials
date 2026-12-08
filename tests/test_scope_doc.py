"""docs/protocol.md 11.13 names what browser_credentials/scope.py does, with the code's own values."""

from __future__ import annotations

from browser_credentials import audit, scope, usage
from test_usage_doc import section


def test_section_11_13_has_the_file_the_key_and_the_settings():
    s = section("### 11.13")
    for needle in (f"secure-input/{scope.FILE_NAME}", "0600", "0700", "`login-`", "sha256", scope._KEY_SALT,
                   f"`{scope.SETTING_DEFAULT}`", f"`{scope.SETTING_OWNERS}`",
                   f"`scope.APPROVAL_TIMEOUT_S` = {scope.APPROVAL_TIMEOUT_S}초", "`config_error`", "`scope`",
                   "`approval_denied`", "`approval_timeout`", "request_elicitation_consent", "approvals.approvers",
                   "`scope.check_direct_fill`", "`scope.on_saved`", "no_conversation"):
        assert needle in s, needle


def test_section_11_13_lists_every_command():
    s = section("### 11.13")
    for cmd in ("/browser-credentials scope`", "/browser-credentials scope apply`", "allow user", "allow job", "deny user",
                "clear`", "/browser-credentials approval <사이트> on\\|off`", "--login <번호>"):
        assert cmd in s, cmd


def test_section_1_4_has_the_two_settings():
    s = section("### 1.4 플러그인 설정")
    assert f"| `{scope.SETTING_DEFAULT}` | `open` |" in s and f"| `{scope.SETTING_OWNERS}` | 없음 |" in s


def test_section_12_has_the_scope_change_line():
    assert "scope_change" in audit.EVENTS
    assert "| `scope_change` |" in section("## 12.")


def test_section_11_12_has_every_short_reason_and_the_site_less_log():
    s = section("### 11.12")
    for word, text in usage.REASON_SHORT_KO.items():
        assert f"| `{word}` | {text} |" in s, word
    assert "/browser-credentials log [<사이트>]" in s and "사이트 모름" in s
