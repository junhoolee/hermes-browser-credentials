"""docs/protocol.md and plugin.yaml carry what the keychain password card decided (card t_b2b7eeb8 section 7, test 13).

The page card reads only "화면이 보여 줄 것" and the README card only "README에 들어갈 사실".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from browser_credentials import config
from browser_credentials import plugin as plugin_mod
from test_protocol_doc import section

REPO = Path(__file__).resolve().parent.parent
DOC = (REPO / "docs" / "protocol.md").read_text()
YAML = (REPO / "plugin.yaml").read_text()


def test_constants_and_spec_rules():
    s11 = section("### 1.1")
    assert str(config.KINDS).replace("'", '"') in s11
    assert "`KEYCHAIN_FILE_KINDS`" in s11 and "keychain_password" in s11
    assert "`keychain_password` 390초" in s11 and "`keychain_unlock` 390초" in s11  # 60 + 300 + 10 + 20
    assert "`keychain_password` 25초" in s11  # 20 + 5
    spec = section("## 2.")
    for needle in ("keychain_password", "keychain_unlock", "profile_editable", "target_profile", "overwrite"):
        assert needle in spec, needle


def test_open_submit_and_error_words():
    s31 = section("### 3.1")
    assert '"keychain_file": {"name": "hermes-default", "exists": true, "needs_current": false}' in s31
    assert "needs_current" in s31 and "keychain_unlock" in s31
    s32 = section("### 3.2")
    assert '"type": "keychain_file"' in s32 and "password_changed" in s32 and "unlocked" in s32
    assert "| `wrong_password` | 422 | 예 | 비밀번호가 맞지 않습니다. 다시 입력해 주세요. |" in section("### 3.4")
    s4 = section("## 4.")
    assert '"new_password"' in s4 and '"current_password"' in s4 and '{"kind": "keychain_unlock"' in s4
    s6 = section("## 6.")
    assert "keychain_password" in s6 and "wrong_password" in s6


def test_storage_process_and_reason_words():
    s86 = section("### 8.6")
    for needle in ('"phase": "inspect"', '"event": "keychain_file"', "keychain_ops", "expected", "new_password",
                   "current_password", "password", "표준 입력", "keychain_state_changed"):
        assert needle in s86, needle
    words = section("## 10.")
    for word in ("keychain_state_changed", "keychain_missing", "wrong_password"):
        assert f"| `{word}` |" in words, word


def test_tools_results_log_and_sentences():
    s114 = section("### 11.4")
    assert "keychain_password" in s114 and plugin_mod.KEYCHAIN_PASSWORD_CHANGED_NOTE.format(
        file="hermes-<프로필>") in s114
    s115 = section("### 11.5")
    for needle in ("browser_credentials_unlock", "no_keychain", "already_unlocked", "keychain_path",
                   "lock_after_seconds", "request_id", "purpose"):
        assert needle in s115, needle
    s116 = section("### 11.6")
    assert "/browser-credentials keychain-password" in s116 and "/browser-credentials keychain-unlock" in s116
    assert '"type": "keychain_file", "keychain_file": "hermes-<프로필>"' in section("## 12.")
    s13 = section("## 13.")
    for text in (plugin_mod.KEYCHAIN_OTHER_PROFILE_NOTE, plugin_mod.UNLOCK_NO_KEYCHAIN_NOTE.format(file="{keychain_file}"),
                 plugin_mod.CHECK_LOCKED_NOTE, plugin_mod.KEYCHAIN_PASSWORD_ARGS_NOTE, plugin_mod.UNLOCK_PURPOSE_NOTE,
                 "browser_credentials_unlock을 target `keychain`으로 먼저 불러 사용자에게 비밀번호를 받아 연 뒤 다시 요청하세요.",
                 "그 프로필의 세션에서 browser_credentials_unlock을 target `keychain`으로 부른 뒤 다시 요청해야 합니다.",
                 "변경 완료: 키체인 hermes-<프로필>의 비밀번호를 바꿨습니다", "잠금 해제 완료: 키체인 hermes-<프로필>"):
        assert text in s13, text
    assert "잠금을 푼 뒤 다시 요청하세요." not in DOC  # the old keychain_locked sentence is gone


def test_page_table_has_the_two_new_pages():
    page = section("## 화면이 보여 줄 것")
    rows = [ln for ln in page.splitlines() if ln.startswith("| ")]
    pw = [r for r in rows if r.startswith("| 키체인 비밀번호 바꾸기")]
    ul = [r for r in rows if r.startswith("| 키체인 잠금 해제")]
    assert len(pw) >= 4 and len(ul) >= 2
    text = "\n".join(pw + ul + rows)
    for needle in ("needs_current", "지금 비밀번호", "새 비밀번호 확인", "new_password", "한글과 앞뒤 공백은 쓸 수 없습니다.",
                   "요청 거절", "wrong_password", "too_many_attempts", "비밀번호를 바꿨습니다", "잠금을 풀었습니다",
                   "keychain_state_changed", "keychain_missing"):
        assert needle in text, needle


def test_readme_facts_and_their_order():
    titles = [ln for ln in DOC.splitlines() if ln.startswith("## ")]
    assert titles[-1] == "## README에 들어갈 사실"
    body = section("## README에 들어갈 사실")
    assert len(re.findall(r"^\d+\. ", body, flags=re.M)) >= 13
    for needle in ("/browser-credentials keychain-password", "/browser-credentials keychain-unlock", "browser_credentials_unlock",
                   "browser_credentials_request", "잊으면", "재시동", "잠자기", "프로필 이름으로 되돌리면", "어디에도 저장되지"):
        assert needle in body, needle


def test_plugin_yaml_lists_the_registered_tools_and_the_new_version(hermes_root, monkeypatch):
    from test_keychain_requests_plugin import Ctx

    monkeypatch.setattr(plugin_mod, "sweep_stale", lambda root: 0)
    monkeypatch.setattr(plugin_mod, "_default_hermes_root", lambda: str(hermes_root))
    ctx = Ctx()
    plugin_mod.register(ctx)
    listed = re.findall(r"^  - (\S+)$", YAML.split("provides_tools:")[1].split("provides_hooks:")[0], flags=re.M)
    assert sorted(listed) == sorted(ctx.tools)
    assert "version: 0.9.0" in YAML  # 0.8.0: submitted; 0.7.0: merge t_c0294890; 0.5.0: card t_ccbe832c (browser_credentials_inventory); 0.5.1: list fixes; 0.6.0: https_port; 0.6.1: install scan
    assert "profile" in YAML.split("description:")[1].splitlines()[0]
