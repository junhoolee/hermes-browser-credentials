"""The documents say what the unlock screens and the login's Aside row do after the UI review fixes.

docs/protocol.md "화면이 보여 줄 것" describes the vault choice and the unlock password error as the page shows them,
plugin.yaml's description names the Bitwarden and Aside vault features, and both READMEs list ``--profile`` for
``!browser-credentials secret`` as the command's own usage does.
"""

from __future__ import annotations

import re
from pathlib import Path

from browser_credentials.command import USAGE

REPO = Path(__file__).resolve().parent.parent
DOC = (REPO / "docs" / "protocol.md").read_text()
YAML = (REPO / "plugin.yaml").read_text()


def _row(kind: str, when: str) -> str:
    rows = [l for l in DOC.splitlines() if l.startswith(f"| {kind} | {when}")]
    assert len(rows) == 1, (kind, when, rows)
    return rows[0]


def test_no_send_without_a_vault_is_described_as_the_page_does_it():
    assert "보내기 버튼이 눌리지 않는다" not in DOC
    for row in (
        _row("`aside_unlock`", "여는 응답의 `kind`가 `aside_unlock`"),
        _row("사이트 로그인", "Aside 금고 줄이 켜져 있고 `target.aside.choices`가 둘 이상"),
    ):
        assert "고르지 않고 보내면 보내지 않고 선택 칸 아래에 \"Aside 금고를 고르세요.\"를 보인다" in row


def test_aside_unlock_with_one_vault_names_it_between_the_title_and_the_purpose():
    row = _row("`aside_unlock`", "여는 응답의 `kind`가 `aside_unlock`")
    assert "하나뿐이면 고르는 칸 없이 제목 바로 아래, 목적 줄 위에" in row


def test_the_unlock_refusal_sentence_is_the_length_sentence():
    for kind in ("`bitwarden_unlock`", "`aside_unlock`"):
        row = _row(kind, "제출 답 400 `invalid_payload`")
        assert "\"비밀번호는 1,024자까지 넣을 수 있습니다.\"" in row


def test_plugin_description_names_the_vault_features_in_one_sentence():
    line = YAML.split("description:")[1].splitlines()[0]
    first = line.split(". ")[0]
    for needle in ("Aside", "Bitwarden", "unlock"):
        assert needle in first, needle


def test_readmes_list_profile_for_secret_as_usage_does():
    assert re.search(r"browser-credentials secret <keychain_item>.*\[--profile <프로필>\]", USAGE)
    for name in ("README.md", "README.ko.md"):
        lines = [l for l in (REPO / name).read_text().splitlines() if l.startswith("!browser-credentials secret <")]
        assert len(lines) == 1, (name, lines)
        assert "[--profile <" in lines[0], name
