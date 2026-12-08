"""docs/protocol.md 11.11 and 1.4 describe ``browser_credentials_login`` as the code does; docs/integration-notes.md names the
Hermes internals it leans on."""

from __future__ import annotations

import json
import re
from pathlib import Path

from browser_credentials import login_flow
from browser_credentials import plugin as plugin_mod
from browser_credentials import timeouts

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = (ROOT / "docs" / "protocol.md").read_text()
NOTES = (ROOT / "docs" / "integration-notes.md").read_text()
CASES = json.loads((ROOT / "tests" / "fixtures" / "login_pages" / "cases.json").read_text())


def section(head: str, text: str = PROTOCOL) -> str:
    start = text.index(head)
    level = head.split(" ")[0]
    nxt = re.search(r"^#{1,%d} " % len(level), text[start + len(head):], re.M)
    return text[start: start + len(head) + (nxt.start() if nxt else len(text))]


def test_section_11_11_sits_before_section_12():
    assert PROTOCOL.index("### 11.11 로그인 도구 `browser_credentials_login`") < PROTOCOL.index("## 12. 로그")


def test_every_outcome_human_check_and_reason_word_is_documented():
    s = section("### 11.11 로그인 도구 `browser_credentials_login`")
    for word in login_flow.OUTCOMES + login_flow.HUMAN_CHECKS + login_flow.REFUSE_REASONS:
        assert f"`{word}`" in s, word


def test_the_15_shapes_table_matches_the_fixture_table():
    s = section("#### 11.11.4 화면 꼴 15종")
    for key, case in CASES.items():
        row = next((line for line in s.splitlines() if line.startswith(f"| {key} |")), None)
        assert row is not None, key
        assert f"`{case['expected']}`" in row, key


def test_settings_of_the_login_tool_are_in_1_4():
    s = section("### 1.4 플러그인 설정")
    assert f"`{timeouts.SETTING_LOGIN_TIMEOUT}` | {timeouts.LOGIN_TIMEOUT_DEFAULT_S} | 20 이상 300 이하의 정수" in s
    assert f"`{login_flow.SETTING_HINTS}`" in s
    assert f"| `{plugin_mod.SETTING_FILL}` | `browser_vault` `action: \"fill\"`" in s
    for field in login_flow.HINT_FIELDS:
        assert f"`{field}`" in s, field


def test_the_steps_table_stops_at_the_password_and_says_what_happens_after():
    s = section("#### 11.11.3 비밀번호까지의 걸음과 제출 뒤")
    assert "| 화면(비밀번호 제출 전) |" in s and "`success_url_pattern`" in s
    assert "`rejected`" not in s and "`ok`" not in s
    assert "결과를 가르지 않는다" in s and "칸을 비우지 않으므로" in s


def test_11_11_says_submitted_is_not_signed_in():
    s = section("#### 11.11.1 인자와 결과")
    assert "참은 \"값을 보냈다\"는 뜻이고 \"로그인됐다\"는 뜻이 아니다" in s
    assert "`ok`와 `rejected`는 0.8.0에서 없어졌다" in s


def test_integration_notes_name_the_hermes_internals_with_file_and_line():
    s = section("## 6. 저장된 로그인으로 로그인 (`browser_credentials_login`)", NOTES)
    for name in ("browser_exec", "browser_vault", "_bound_page_origin", "set_code_prompt_callback", "press_key",
                 "registry.dispatch"):
        assert name in s, name
    assert re.search(r"tools/browser_vault_tool\.py:\d+", s) and re.search(r"tools/browser_use_cli\.py:\d+", s)
