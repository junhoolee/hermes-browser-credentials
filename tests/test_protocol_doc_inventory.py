"""docs/protocol.md stays in step with the inventory (card t_ccbe832c): 11.10, the 12 log row, the 13 sentences."""

from __future__ import annotations

import re

import pytest

from browser_credentials import inventory
from browser_credentials import plugin as plugin_mod

from test_protocol_doc import DOC, section, table_rows


def test_section_11_10_names_the_tool_the_command_and_the_result():
    s = section("### 11.10")
    for needle in ("browser_credentials_inventory", "/browser-credentials list", "!browser-credentials list", "`stores`", "`site`",
                   "`other_profiles`", "`totals`", "`uncounted_stores`", "`identifier_visible`", "`other_items_count`",
                   "`tmp_left`", "`public`", "mode=ro", "`phase: \"count\"`", "browser_vault", "action=list"):
        assert needle in s, needle
    for status in ("ok", "locked", "not_set_up", "unavailable"):
        assert f"`{status}`" in s, status
    for store in ("hermes_vault", "env", "keychain_file", "keychain_default", "aside_vault", "bitwarden"):
        assert f"`{store}`" in s, store


def test_section_11_10_says_the_backtick_rule_and_the_aside_category_rule():
    s = section("### 11.10")
    assert "백틱 한 쌍으로 감싸고" in s and "format_message" in s and "le_*_@gmail.com" in s
    aside = next(ln for ln in s.splitlines() if ln.lstrip().startswith("- `aside_vault`"))
    assert "`category` 칸은" in aside and "거르지 않고" in aside


def test_section_11_10_lists_exactly_the_allowed_item_fields():
    s = section("### 11.10")
    line = next(ln for ln in s.splitlines() if ln.startswith("- 항목 칸 허용 목록"))
    assert re.findall(r"`([a-z0-9_]+)`", line) == list(inventory.ITEM_FIELDS)


def test_section_11_10_has_the_constants_with_the_code_values():
    s = section("### 11.10")
    for name in ("FOLD_AFTER", "TEXT_LIMIT", "STORE_TIMEOUT_S", "TOTAL_TIMEOUT_S", "OTHER_PROFILE_WORKERS"):
        value = getattr(inventory, name)
        shown = int(value) if float(value).is_integer() else value
        assert f"`{name}` = {shown}" in s, name


def test_the_count_phase_is_in_section_8():
    s8 = section("## 8.")
    assert '`phase: "count"`' in s8 and '"event": "count"' in s8


def test_vault_locked_also_covers_hermes_login_backends():
    rows = {r[0].strip("`"): r for r in table_rows(section("## 10."))}
    assert "Hermes 로그인 백엔드" in rows["vault_locked"][1]


def test_the_inventory_log_row():
    s12 = section("## 12.")
    rows = {r[0].strip("`"): r[1] for r in table_rows(s12)}
    assert "inventory" in rows
    for field in ("entry", "filtered", "stores", "other_profiles", "vault"):
        assert f"`{field}`" in rows["inventory"], field
    for gone in ("`result`", "`filters`", "`counted`"):
        assert gone not in rows["inventory"], gone
    assert '{"type": "inventory"}' in s12


def test_the_inventory_constants_are_in_table_1_6():
    from test_protocol_doc import doc_constants, same
    doc = doc_constants("### 1.6")
    names = ("STORE_TIMEOUT_S", "TOTAL_TIMEOUT_S", "OTHER_PROFILE_WORKERS", "FOLD_AFTER", "TEXT_LIMIT", "MASK")
    assert sorted(doc) == sorted(names)
    assert {k: doc[k] for k in names if not same(doc[k], getattr(inventory, k))} == {}


def test_readme_facts_carry_the_inventory():
    body = section("## README에 들어갈 사실")
    for needle in ("browser_credentials_inventory", "/browser-credentials list", "!browser-credentials list", "le***@gmail.com",
                   "잠김, 건수 모름", "건수만", "browser_vault action=list", "--site", "--store"):
        assert needle in body, needle


def test_the_inventory_sentences_of_section_13_are_the_code_constants():
    rows = {r[0]: r[1] for r in table_rows(section("## 13."))}
    for name in ("NOTE", "VAULT_LOCKED_NOTE", "KEYCHAIN_NOTE", "TMP_LEFT_NOTE", "ARGS_NOTE"):
        got = [text for where, text in rows.items() if f"`inventory.{name}`" in where]
        assert got == [getattr(inventory, name)], name


def test_section_11_10_says_both_keychains_are_read_by_name_without_opening():
    """A locked keychain dumps its item attributes like an open one (measured on macOS 26.6.2): the list never opens
    a keychain, and a keychain row is never "count unknown" for being locked."""
    s = section("### 11.10")
    for store in ("keychain_file", "keychain_default"):
        line = next(ln for ln in s.splitlines() if ln.lstrip().startswith(f"- `{store}`"))
        assert "열지 않는다" in line and "`locked`" in line and "사이트 주소" in line, store
        assert "keychain_file.status" not in line and "스스로 연다" not in line, store
    assert "오류 없이 0건" not in DOC
    from test_protocol_doc import REPO
    for readme in ("README.md", "README.ko.md"):
        text = (REPO / readme).read_text()
        for old in ("오류 없이 0건", "zero items without an error", "the list opens the locked file by itself",
                    "목록은 플러그인의 다른 도구처럼 잠긴 파일을 스스로 열고 센다", "also unlocks the conversation's profile keychain",
                    "대화 프로필의 잠긴 키체인 파일을 스스로 연다"):
            assert old not in text, (readme, old)


def test_section_11_10_says_the_path_is_ignored_only_in_an_https_address():
    """``parse_site`` drops the path of an ``https://`` address but refuses a bare host with a path."""
    assert inventory.parse_site("https://example.com/login") == "example.com"
    try:
        inventory.parse_site("example.com/login")
    except inventory.ArgsError:
        pass
    else:
        raise AssertionError("a host name with a path is taken")
    line = next(ln for ln in section("### 11.10").splitlines() if ln.startswith("- 인자:"))
    assert "경로는 무시" not in line, line
    assert "`https://` 주소이면 경로와 포트도 무시한다" in line, line
    assert "`example.com/login`" in line and "`inventory.ARGS_NOTE`" in line, line


def test_section_11_10_says_the_aside_row_also_runs_host_profiles():
    """The Aside row is not the index file alone: ``aside.list_vaults`` reads the two ``accounts.json`` and runs
    ``aside --account uN host profiles --json`` per app account for the profile names (no vault screen)."""
    aside = next(ln for ln in section("### 11.10").splitlines() if ln.lstrip().startswith("- `aside_vault`"))
    for needle in ("`aside.list_vaults`", "`accounts.json`", "`aside --account uN host profiles --json`",
                   "프로필 이름", "금고 화면을 열지 않는다"):
        assert needle in aside, needle
    from test_protocol_doc import REPO
    for readme in ("README.md", "README.ko.md"):
        line = next(ln for ln in (REPO / readme).read_text().splitlines() if "vault.encrypted.db" in ln)
        assert "`aside host profiles --json`" in line, readme


def test_the_tool_description_names_no_document_the_agent_cannot_open():
    assert "docs/" not in plugin_mod.INVENTORY_DESCRIPTION
    assert "### 11.10" in DOC
