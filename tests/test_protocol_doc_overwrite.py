"""docs/protocol.md carries what the overwrite card decided (card t_18ec284f section 7).

The page card reads only this document, so the new section "화면이 보여 줄 것" must be there with its
rows, and the new words, fields and fixed sentences must be written down.
"""

from __future__ import annotations

from pathlib import Path

from browser_credentials import notify, plugin

REPO = Path(__file__).resolve().parent.parent
DOC = (REPO / "docs" / "protocol.md").read_text()
LINES = DOC.splitlines()


def section(title_prefix: str) -> str:
    start = next(i for i, ln in enumerate(LINES) if ln.startswith(title_prefix))
    level = len(title_prefix) - len(title_prefix.lstrip("#"))
    end = next((i for i in range(start + 1, len(LINES))
                if LINES[i].startswith("#") and len(LINES[i]) - len(LINES[i].lstrip("#")) <= level), len(LINES))
    return "\n".join(LINES[start:end])


def test_page_table_is_the_last_section_after_the_plan_differences():
    """Only "README에 들어갈 사실" (card t_1646e362) comes after the page table."""
    titles = [ln for ln in LINES if ln.startswith("## ")]
    assert titles[-1] == "## README에 들어갈 사실"
    assert titles[-2].startswith("## 화면이 보여 줄 것")
    assert titles[-3] == "## 계획서 부록 A와 다른 점"


def test_page_table_has_the_required_rows():
    table = section("## 화면이 보여 줄 것")
    for needle in ("overwrite_allowed", "existing_identifiers", "target.overwrite", "would_overwrite",
                   "otp_keep_failed", "2차 인증 키(선택)", "요청 거절", "replaced", "덮어썼습니다",
                   "이미 값이 있어 저장하지 않았습니다", "한글"):
        assert needle in table, needle
    assert table.count("\n| ") >= 10  # header plus at least ten rows


def test_check_tool_and_overwrite_argument_are_documented():
    for needle in ("browser_credentials_check", "identifier_count", "default_selected", "would_overwrite",
                   "--overwrite", "error_code", "\"reason\"", "otp_kept", "login_identifiers"):
        assert needle in DOC, needle


def test_fixed_sentences_of_the_card_are_in_section_13():
    s13 = section("## 13.")
    for sentence in (plugin.CHECK_NONE_NOTE, plugin.REJECTED_NOTE, notify.REJECTED_TEXT,
                     "보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다."):
        assert sentence in s13, sentence
    assert "보내면 그 값을 바꿉니다" not in s13


def test_section_8_3_says_the_preflight_line_may_carry_login_ids():
    s83 = section("### 8.3")
    assert "identifiers" in s83


def test_value_rule_reason_and_otp_key_facts_are_written():
    s13_ = section("### 1.3")
    assert "61626320ed959ceab88020c3a9" in s13_
    assert "otpauth://totp" in DOC and "normalize_otp_secret" in DOC
