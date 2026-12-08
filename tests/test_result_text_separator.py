"""The Slack result message ends its result sentence with a period before any note that follows (docs/protocol.md
13), so "저장 완료: ..." and the Aside vault, keychain and temporary-item sentences read as separate sentences."""

from __future__ import annotations

import hashlib

import pytest

from browser_credentials import notify
from browser_credentials.notify import LinkCard, result_text

ORIGIN = "https://admin.example.invalid"
VAULT = hashlib.sha256(b"example-pwm-account-a-0001").hexdigest()[:8]
KC = "hermes-secure-input.example-api-key"


def _card(kind="login", **over):
    base = dict(kind=kind, label="admin", purpose="example", target_profile="default",
                url="https://fake-host.example-tailnet.ts.net/T/", origin=ORIGIN, profile_editable=False)
    if kind == "api_key":
        base.update(origin=None, env_var="EXAMPLE_API_KEY", keychain={"service": KC, "account": "hermes-secure-input"})
    base.update(over)
    return LinkCard(**base)


def _aside(**kw):
    row = {"store": "aside_vault", "saved": True, "replaced": False, "error": None, "origin": ORIGIN, "vault": VAULT,
           "profiles": ["example-profile-a"], "otp_saved": None, "cache_cleaned": True, "residue": False}
    row.update(kw)
    return row


HV = {"store": "hermes_vault", "saved": True, "replaced": False, "error": None, "origin": ORIGIN, "profile": "default"}


def test_aside_saved_result_and_note_are_two_sentences():
    text = result_text(_card(), "saved", {"stores": [HV, _aside()], "partial": False, "target_profile": "default"})
    note = notify.ASIDE_SAVED_NOTE.format(vault=VAULT, profiles="example-profile-a")
    assert text == (f"저장 완료: {ORIGIN} 로그인, 프로필 default; {ORIGIN} 로그인, Aside 금고 {VAULT}. {note}")


def test_aside_only_saved_reads_as_two_sentences():
    text = result_text(_card(), "saved", {"stores": [_aside()], "partial": False, "target_profile": "default"})
    assert f"Aside 금고 {VAULT}. Aside 금고 {VAULT}(example-profile-a)에 로그인을 넣었습니다." in text


def test_partial_with_an_aside_failure_puts_a_period_after_the_label():
    text = result_text(_card(), "saved", {"stores": [HV, _aside(saved=False, error="exists")], "partial": True,
                                          "target_profile": "default"})
    note = notify.ASIDE_EXISTS_NOTE.format(vault=VAULT)
    assert text.endswith(f"(사이트 로그인 'admin'). {note}")


@pytest.mark.parametrize("status, meta", [
    ("saved", {"stores": [{"store": "env", "saved": True, "replaced": False, "error": None,
                           "env_var": "EXAMPLE_API_KEY", "profile": "default"},
                          {"store": "keychain", "saved": False, "replaced": None, "error": "keychain_write_failed",
                           "service": KC, "main_created": True}], "partial": True, "target_profile": "default"}),
    ("failed", {"reason": "store_failed", "stores": [{"store": "keychain", "saved": False, "replaced": None,
                                                      "error": "keychain_write_failed", "service": KC,
                                                      "main_touched": True}]}),
])
def test_keychain_notes_follow_a_period_too(status, meta):
    text = result_text(_card("api_key"), status, meta)
    first = notify.MAIN_CREATED_TEXT.format(service=KC) if status == "saved" else \
        notify.MAIN_TOUCHED_TEXT.format(service=KC)
    i = text.index(first)
    assert text[i - 2:i] == ". "


def test_a_result_without_a_note_is_unchanged():
    assert result_text(_card(), "saved", {"stores": [HV], "partial": False, "target_profile": "default"}) == \
        f"저장 완료: {ORIGIN} 로그인, 프로필 default"


def test_no_forbidden_marks_in_the_aside_result():
    text = result_text(_card(), "saved", {"stores": [HV, _aside(otp_saved=False, cache_cleaned=False)],
                                          "partial": False, "target_profile": "default"})
    assert not any(mark in text for mark in ("·", "—", "→"))
    assert ".." not in text
