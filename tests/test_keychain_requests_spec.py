"""The two keychain-file kinds: constants, request spec, wait times (card t_b2b7eeb8 6.1, section 9 test 11).

``keychain_password`` changes the requesting profile's keychain password, ``keychain_unlock`` opens it with a password
from the user. Both have no stores and act only on the requesting session's profile.
"""

from __future__ import annotations

import pytest

from browser_credentials import config, launcher
from browser_credentials.lifecycle import HTTP_STATUS
from browser_credentials.plugin import parent_wait_s
from browser_credentials.spec import RequestSpec, SpecError

NEW_KINDS = ("keychain_password", "keychain_unlock")


def kc_spec(root, kind="keychain_password", **over):
    d = {"kind": kind, "purpose": "키체인 비밀번호를 바꿉니다", "label": "키체인 hermes-default",
         "requester": {"type": "agent", "profile": "default", "platform": "slack", "session_key": "s",
                       "user_id": "U1"},
         "target_profile": "default", "profile_editable": False, "hermes_root": str(root)}
    d.update(over)
    return RequestSpec.from_dict(d)


def test_kinds_and_their_stores():
    assert config.KINDS == ("api_key", "login", "otp_code", "secret", "keychain_password", "keychain_unlock",
                            "bitwarden_unlock", "aside_unlock", "macos_login_password")
    assert config.KEYCHAIN_FILE_KINDS == NEW_KINDS
    for kind in NEW_KINDS:
        assert config.KIND_STORES[kind] == () and config.KIND_DEFAULT_STORES[kind] == ()


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_spec_has_no_stores_and_no_names(hermes_root, kind):
    spec = kc_spec(hermes_root, kind)
    assert spec.stores == [] and spec.keychain is None
    assert (spec.env_var, spec.origin, spec.site, spec.overwrite, spec.profile_editable) == (None, None, None, False,
                                                                                            False)


@pytest.mark.parametrize("kind", NEW_KINDS)
@pytest.mark.parametrize("over,field", [
    ({"profile_editable": True}, "profile_editable"),
    ({"target_profile": "worker"}, "target_profile"),
    ({"env_var": "EXA_API_KEY"}, "env_var"),
    ({"origin": "https://example.com"}, "origin"),
    ({"site": "example.com"}, "site"),
    ({"overwrite": True}, "overwrite"),
    ({"keychain": {"id": "x", "service": "hermes-secure-input.x", "account": "hermes-secure-input",
                   "listed": False, "label": None, "used_by": None}}, "keychain"),
    ({"stores": [{"store": "keychain", "selected": True, "fixed": True, "by": "agent", "reason": None,
                  "needed": False}]}, "stores"),
])
def test_spec_refuses_what_the_kinds_do_not_take(hermes_root, kind, over, field):
    with pytest.raises(SpecError) as exc:
        kc_spec(hermes_root, kind, **over)
    assert exc.value.field == field


def test_wrong_password_is_a_422():
    assert HTTP_STATUS["wrong_password"] == 422


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_wait_times_add_the_keychain_store_limit(kind):
    keychain = config.STORE_TIMEOUT_S["keychain"]
    assert parent_wait_s(kind) == 60 + 300 + config.WAIT_MARGIN_S + keychain  # 390 s
    assert parent_wait_s(kind, 90, 600) == 90 + 600 + config.WAIT_MARGIN_S + keychain
    assert launcher.cancel_grace_s(kind) == keychain + config.CANCEL_MARGIN_S  # 25 s


def test_wait_times_of_the_other_kinds_did_not_change():
    assert [parent_wait_s(k) for k in ("api_key", "login", "secret", "otp_code")] == [400, 400, 390, 370]
    assert [launcher.cancel_grace_s(k) for k in ("api_key", "login", "secret", "otp_code")] == [35, 35, 25, 5]
