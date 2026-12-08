"""docs/protocol.md carries what the profile keychain file card decided (card t_1646e362 section 8).

The README card reads only the section "README에 들어갈 사실"; the page card reads "화면이 보여 줄 것".
"""

from __future__ import annotations

import re
from pathlib import Path

from browser_credentials.stores import keychain_file
from test_protocol_doc import doc_constants, public_constants, same, section

REPO = Path(__file__).resolve().parent.parent
DOC = (REPO / "docs" / "protocol.md").read_text()
LINES = DOC.splitlines()


def test_keychain_file_constants_match_table_1_5():
    doc = doc_constants("### 1.5")
    code = public_constants(keychain_file)
    assert sorted(set(code) - set(doc)) == []
    assert sorted(set(doc) - set(code)) == []
    assert {k: doc[k] for k in doc if not same(doc[k], code[k])} == {}


def test_readme_facts_is_the_last_section_numbered():
    titles = [ln for ln in LINES if ln.startswith("## ")]
    assert titles[-1] == "## README에 들어갈 사실"
    assert titles[-2].startswith("## 화면이 보여 줄 것")
    body = section("## README에 들어갈 사실")
    items = re.findall(r"^\d+\. ", body, flags=re.M)
    assert len(items) >= 8
    for needle in ("프로필 이름", "한 사람", "여러 사람", "~/Library/Keychains/hermes-<프로필>.keychain-db",
                   "security find-generic-password", "keychain_lock_after_seconds", "300", "다른 프로필",
                   "macOS 사용자", "로그인 키체인", "0.2", "옮기지 않"):
        assert needle in body, needle


def test_section_8_4_and_the_other_places_are_written():
    s84 = section("### 8.4")
    for needle in ("hermes-<프로필>", "SecKeychainGetStatus", "keychain_locked", "initial", "changed",
                   "set-keychain-settings", "show-keychain-info", "13", "표준 입력", "list-keychains"):
        assert needle in s84, needle
    assert "keychain_lock_after_seconds" in section("### 1.4")
    assert "keychain_file" in section("### 3.1") and "keychain_created" in section("### 3.2")
    for word in ("keychain_locked", "keychain_create_failed", "keychain_password_unsupported"):
        assert word in section("## 10.")
    assert "keychain_file" in section("### 11.1")
    assert "SecKeychainGetStatus" in section("### 9.3")
    assert "2026-11-28" in section("## 14.") and "26.6.2" in section("## 14.")
    boundary = section("### 8.5")
    assert "같은 macOS 사용자" in boundary and "신뢰 앱" in boundary
    page = section("## 화면이 보여 줄 것")
    assert "keychain_file" in page and "keychain_locked" in page
