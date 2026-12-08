"""Card "overwrite check" 6.3-6.7: the words the agent and Slack get ("덮어썼습니다", "거절"), the new reason words and
the value rules that stay as they are.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from browser_credentials import notify, plugin as plugin_mod
from browser_credentials.launcher import Outcome
from browser_credentials.notify import LinkCard, result_text
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.validation import is_keychain_value
from test_plugin import FakeCtx

REPO = Path(__file__).resolve().parent.parent


def card(kind="api_key", **kw):
    base = dict(kind=kind, label="Exa 키", purpose="검색", target_profile="default", url="https://x.invalid/t/",
                env_var="EXA_API_KEY" if kind == "api_key" else None,
                origin="https://admin.example.com" if kind == "login" else None)
    base.update(kw)
    return LinkCard(**base)


def tool_result(kind, outcome, **kw):
    svc = BrowserCredentials(FakeCtx())
    return json.loads(svc.result(kind=kind, label="Exa 키", target_profile="default", env_var="EXA_API_KEY",
                                 outcome=outcome, **kw))


# --- 6.6 "요청 거절" -------------------------------------------------------------------------------------------

def test_slack_says_rejected_when_the_user_rejects_on_the_page():
    assert result_text(card(), "cancelled", {"reason": "user_cancelled"}) == \
        "거절: 사용자가 입력 페이지에서 요청을 거절했습니다 (API 키 'Exa 키')"


@pytest.mark.parametrize("reason", ["parent_gone", "terminated"])
def test_slack_keeps_cancelled_for_the_other_reasons(reason):
    assert result_text(card(), "cancelled", {"reason": reason}) == \
        "취소: Hermes 쪽에서 요청을 거두었습니다 (API 키 'Exa 키')"


def test_tool_note_and_reason_when_the_user_rejects():
    res = tool_result("api_key", Outcome(status="cancelled", meta={"reason": "user_cancelled"}))
    assert res["status"] == "cancelled" and res["reason"] == "user_cancelled"
    assert res["note"] == "사용자가 입력 페이지에서 요청을 거절했습니다. 같은 턴에 다시 요청하지 마세요."


def test_tool_note_and_reason_for_another_cancel():
    res = tool_result("api_key", Outcome(status="cancelled", meta={"reason": "parent_gone"}))
    assert res["reason"] == "parent_gone"
    assert res["note"] == "요청이 취소되었습니다. 같은 턴에 다시 요청하지 마세요."


def test_tool_reason_is_null_when_saved():
    meta = {"stores": [{"store": "env", "saved": True, "replaced": False, "error": None, "env_var": "EXA_API_KEY"}]}
    assert tool_result("api_key", Outcome(status="saved", meta=meta))["reason"] is None


# --- 6.5 "덮어썼습니다" -------------------------------------------------------------------------------------------

ENV_ROW = {"store": "env", "saved": True, "error": None, "env_var": "EXA_API_KEY", "profile": "default"}
KC_ROW = {"store": "keychain", "saved": True, "error": None, "service": "hermes-secure-input.exa-api-key",
          "account": "hermes-secure-input", "listed": False, "new_item": False}
VAULT_ROW = {"store": "hermes_vault", "saved": True, "error": None, "origin": "https://admin.example.com",
             "item_id": "vault_1", "profile": "default", "has_otp": True, "removed_count": 1, "replace_error": False}


def test_tool_note_says_overwritten_after_each_replaced_store():
    meta = {"stores": [dict(ENV_ROW, replaced=True), dict(KC_ROW, replaced=True)]}
    note = tool_result("api_key", Outcome(status="saved", meta=meta))["note"]
    env_part, kc_part = note.split("값은 Mac 키체인 항목")
    assert ".env의 기존 값을 덮어썼습니다." in env_part
    assert "Mac 키체인의 기존 값을 덮어썼습니다." in kc_part


def test_tool_note_has_no_overwrite_sentence_for_a_new_value():
    meta = {"stores": [dict(ENV_ROW, replaced=False)]}
    assert "덮어썼습니다" not in tool_result("api_key", Outcome(status="saved", meta=meta))["note"]


def test_slack_says_overwritten_after_each_replaced_place():
    meta = {"stores": [dict(ENV_ROW, replaced=True), dict(KC_ROW, replaced=False)]}
    assert result_text(card(), "saved", meta) == \
        "저장 완료: EXA_API_KEY, 프로필 default (기존 값 덮어씀); Mac 키체인 hermes-secure-input.exa-api-key"


def test_slack_login_overwrite():
    meta = {"stores": [dict(VAULT_ROW, replaced=True)]}
    assert result_text(card("login"), "saved", meta) == \
        "저장 완료: https://admin.example.com 로그인, 프로필 default (기존 값 덮어씀)"


def test_no_old_word_for_overwriting_is_left():
    out = subprocess.run(["git", "grep", "-nE", "바꿔 저장|값을 바꿉니다|바꿔 저장했", "--", "browser_credentials/*.py",
                          "browser_credentials/stores"], cwd=REPO, capture_output=True, text=True)
    assert out.stdout == ""


# --- 6.4 otp_kept ---------------------------------------------------------------------------------------------

def test_tool_note_when_the_old_authenticator_key_was_kept():
    meta = {"stores": [dict(VAULT_ROW, replaced=True, otp_kept=True)]}
    res = tool_result("login", Outcome(status="saved", meta=meta), origin="https://admin.example.com")
    assert "2차 인증 키 칸이 비어 있어 예전 로그인의 2차 인증 키를 그대로 두었습니다." in res["note"]
    assert res["stores"][0]["otp_kept"] is True


def test_otp_kept_stays_out_of_the_page_answer():
    from browser_credentials.server import _public_row
    from browser_credentials.stores.base import PARENT_ONLY_FIELDS, make_row

    assert "otp_kept" in PARENT_ONLY_FIELDS
    row = make_row("hermes_vault", dict(VAULT_ROW, replaced=True, otp_kept=True))
    assert row["otp_kept"] is True and "otp_kept" not in _public_row(row)


# --- 6.3 new reason words --------------------------------------------------------------------------------------

def test_new_reason_words_and_their_glosses():
    assert {"would_overwrite", "otp_keep_failed"} <= notify.STORE_ERROR_WORDS
    assert notify.failure_word_text("would_overwrite") == "would_overwrite: 이미 값이 있어 덮어쓰지 않음"
    assert notify.failure_word_text("otp_keep_failed") == \
        "otp_keep_failed: 예전 2차 인증 키를 옮기지 못해 저장하지 않음"


def test_overwrite_link_line_constant():
    assert notify.OVERWRITE_LINK_TEXT.format(stores=".env, Mac 키체인") == \
        "이미 있는 값을 덮어쓰는 요청입니다: .env, Mac 키체인."
    assert "이미 있는 값을 덮어쓰는 요청입니다: .env." in notify.fallback_text(card(overwrite_stores=("env",)))
    assert "덮어쓰는" not in notify.fallback_text(card())


# --- 6.7 the value rules stay as they are -----------------------------------------------------------------------

@pytest.mark.parametrize("value", ["한글값", "abc 한글 é", " lead", "trail ", "x" * 1025, ""])
def test_keychain_value_rule_still_refuses(value):
    assert is_keychain_value(value) is False


@pytest.mark.parametrize("value", ["a", "x" * 1024, "in side space", "~!@#$%^&*()"])
def test_keychain_value_rule_still_accepts(value):
    assert is_keychain_value(value) is True


@pytest.mark.parametrize("value", ["한글값", " lead", "trail ", "x" * 1025])
def test_keychain_module_still_says_value_unsupported(value, tmp_path):
    from browser_credentials.stores import keychain
    from test_store_keychain import kc_kw, make_fake, req

    got = keychain.preflight(req(value), **kc_kw(make_fake(tmp_path)))
    assert got["available"] is False and got["reason"] == "keychain_value_unsupported"


def test_server_still_refuses_a_secret_value_with_korean_or_edge_spaces(spec_dict, static_dir):
    from test_server_stores import FakeStorage, harness, plain

    h = harness(spec_dict, static_dir, kind="secret", store=FakeStorage())
    h.client.open()
    for value in ("한글값", " lead", "trail ", "x" * 1025):
        r = h.client.submit(plain(kind="secret", value=value, stores=("keychain",)))
        assert r.status_code == 400 and r.json()["error_code"] == "invalid_payload"
