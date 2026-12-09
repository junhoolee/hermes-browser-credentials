"""Card "overwrite check" 6.1, 6.2: the tool ``browser_credentials_check``, the refusal before a link is made, ``overwrite``
and ``/browser-credentials ... --overwrite``.

The check runs the real storage process: ``.env`` and the vault in a temp profile home, the real keychain module
bound to a fake ``security`` (``tests/test_integration_keychain.py``; never the real keychain). Requests that do
open a link run the real server with a fake ``tailscale``; Slack is ``FakeSlack``.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from browser_credentials import plugin as plugin_mod
from browser_credentials.command import USAGE, parse_command
from browser_credentials.notify import SlackNotifier, SlackTarget, TextNotifier
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.serve import ServeManager
from test_integration_keychain import real_module_python
from test_plugin import FakeCtx, FakeSlack, live_handle
from test_store_keychain import Fake, with_profile_file

ALLOW = [{"id": "example-cred", "service": "Example-Service", "account": "example-account",
          "label": "예시 비밀번호", "used_by": "예시 잠금 해제 스크립트"}]
KC_DEFAULT = "hermes-secure-input.exa-api-key"
KC_ACCT = "hermes-secure-input"
API = {"kind": "api_key", "purpose": "검색 도구 키", "label": "Exa 키", "env_var": "EXA_API_KEY"}
SECRET = {"kind": "secret", "purpose": "잠금 해제 스크립트가 읽을 비밀번호입니다", "label": "예시 비밀번호"}
LOGIN = {"kind": "login", "purpose": "관리자 로그인", "label": "admin", "origin": "https://admin.example.com"}
NO_OVERLAP = "겹치는 값이 없습니다."


class Recorder:
    """Counts ``start`` calls, then starts the real request."""

    def __init__(self, real):
        self.real = real
        self.calls = 0

    def __call__(self, spec, **kw):
        self.calls += 1
        return self.real(spec, **kw)


@pytest.fixture
def sec(tmp_path, hermes_root):
    (tmp_path / "sec").mkdir()
    return with_profile_file(Fake(tmp_path / "sec"), hermes_root)


@pytest.fixture
def make_svc(hermes_root, static_dir, fake_tailscale, tmp_path, sec, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "U123")
    python = real_module_python(tmp_path / "py", sec.path, sec)
    from browser_credentials import plugin as plugin_mod
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(sec.kc_dir))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", sec.lock_probe)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(sec.path))
    made = []

    def make(profile="default"):
        from browser_credentials.launcher import start_request

        fake = FakeSlack()
        start = Recorder(start_request)
        svc = BrowserCredentials(FakeCtx(profile),
                          notifier_factory=lambda c: SlackNotifier(SlackTarget("C1", "1795.1", fake),
                                                                   TextNotifier(c.post_message)),
                          hermes_root=lambda: str(hermes_root),
                          settings=lambda key, default: ALLOW if key == "keychain_items" else default,
                          start=start, start_kwargs={"static_dir": static_dir, "python": str(python),
                                                     "serve": ServeManager(bin=str(fake_tailscale.bin))})
        svc.fake_slack, svc.recorder = fake, start
        made.append(svc)
        return svc

    yield make
    for svc in made:
        svc.cancel_all()


def check(svc, args):
    out = svc.tool_check(args)
    return out, json.loads(out)


def nothing_started(svc, hermes_root, fake_tailscale):
    assert svc.recorder.calls == 0 and svc.fake_slack.calls == [] and svc.ctx.posts == [] and svc._live == {}
    assert not list(hermes_root.rglob("secure-input/active/*.json"))
    assert not list(hermes_root.rglob("logs/secure-input.jsonl"))
    assert not [c for c in fake_tailscale.calls() if c and c[0] in ("serve", "funnel")]


# --- 6.1 browser_credentials_check -----------------------------------------------------------------------------------

def test_check_api_key_with_env_value(make_svc, hermes_root, fake_tailscale):
    (hermes_root / ".env").write_text("EXA_API_KEY=old-value\n")
    svc = make_svc()
    _raw, res = check(svc, {"kind": "api_key", "env_var": "EXA_API_KEY"})
    assert res == {"success": True, "kind": "api_key", "target_profile": "default",
                   "stores": [{"store": "env", "ident": "EXA_API_KEY", "default_selected": True, "available": True,
                               "unavailable_reason": None, "exists": True},
                              {"store": "keychain", "ident": KC_DEFAULT, "listed": False, "default_selected": False,
                               "available": True, "unavailable_reason": None, "exists": False}],
                   "would_overwrite": ["env"],
                   "note": "이미 값이 있는 저장 위치가 있습니다: .env. 사용자에게 덮어써도 되는지 묻고, 된다고 하면 "
                           "browser_credentials_request에 overwrite=true를 넘기세요. 넘기지 않으면 요청이 만들어지지 않습니다.",
                   "keychain_file": {"name": "hermes-default", "exists": True, "password_state": "initial",
                                     "locked": False}}
    nothing_started(svc, hermes_root, fake_tailscale)


def test_check_api_key_without_values(make_svc, hermes_root, fake_tailscale):
    svc = make_svc()
    _raw, res = check(svc, {"kind": "api_key", "env_var": "EXA_API_KEY"})
    assert [r["exists"] for r in res["stores"]] == [False, False]
    assert res["would_overwrite"] == [] and res["note"] == NO_OVERLAP
    nothing_started(svc, hermes_root, fake_tailscale)


def test_check_api_key_with_keychain_item_only(make_svc, sec, hermes_root, fake_tailscale):
    sec.add_item(KC_DEFAULT, KC_ACCT, "old-value")
    svc = make_svc()
    _raw, res = check(svc, {"kind": "api_key", "env_var": "EXA_API_KEY"})
    assert [(r["store"], r["exists"]) for r in res["stores"]] == [("env", False), ("keychain", True)]
    assert res["would_overwrite"] == ["keychain"] and "이미 값이 있는 저장 위치가 있습니다: Mac 키체인." in res["note"]


def test_check_secret_allow_list_item_names_its_id_never_its_account(make_svc, sec, hermes_root, fake_tailscale):
    sec.add_item("Example-Service", "example-account", "old-value")
    svc = make_svc()
    raw, res = check(svc, {"kind": "secret", "keychain_item": "example-cred"})
    assert res["stores"] == [{"store": "keychain", "ident": "Example-Service", "listed": True,
                              "allow_list_id": "example-cred", "default_selected": True, "available": True,
                              "unavailable_reason": None, "exists": True}]
    assert res["would_overwrite"] == ["keychain"]
    assert "example-account" not in raw and "account" not in raw
    nothing_started(svc, hermes_root, fake_tailscale)


def add_logins(home: Path, *ids, origin="https://admin.example.com", otp=""):
    from browser_credentials.storage import hermes_agent_dir

    if str(hermes_agent_dir()) not in sys.path:
        sys.path.append(str(hermes_agent_dir()))
    from agent.vault_store import VaultStore

    vault = VaultStore(base_dir=home / "vault")
    for i in ids:
        secret = {"identifier_type": "email", "identifier": i, "password": "SECRET-CANARY-pw-" + i}
        if otp:
            secret["otp_secret"] = otp
        vault.add_item(kind="login", label="admin", secret=secret, origin=origin)
    return vault


def test_check_login_in_the_session_profile_lists_the_ids(make_svc, hermes_root, fake_tailscale):
    add_logins(hermes_root, "b@example.com", "a@example.com")
    svc = make_svc()
    _raw, res = check(svc, {"kind": "login", "origin": "https://admin.example.com/login?next=/"})
    assert res["stores"] == [{"store": "hermes_vault", "ident": "https://admin.example.com", "default_selected": True,
                              "available": True, "unavailable_reason": None, "exists": True,
                              "identifiers": ["a@example.com", "b@example.com"]}]
    assert res["would_overwrite"] == []
    assert res["note"] == ("이 사이트에 저장된 로그인이 2개 있습니다. 같은 아이디로 저장하면 그 로그인을 덮어씁니다. "
                           "덮어쓰려면 사용자에게 확인한 뒤 overwrite=true를 넘기세요. 넘기지 않으면 입력 페이지가 "
                           "같은 아이디를 받지 않습니다.")
    nothing_started(svc, hermes_root, fake_tailscale)


def test_check_login_in_another_profile_gives_only_the_count(make_svc, hermes_root):
    add_logins(hermes_root / "profiles" / "worker", "a@example.com", "b@example.com", "c@example.com")
    svc = make_svc()
    raw, res = check(svc, {"kind": "login", "origin": "https://admin.example.com", "target_profile": "worker"})
    (row,) = res["stores"]
    assert res["target_profile"] == "worker" and row["exists"] is True and row["identifier_count"] == 3
    assert "identifiers" not in row and "a@example.com" not in raw
    assert "저장된 로그인이 3개 있습니다" in res["note"]


def test_check_login_without_logins(make_svc, hermes_root):
    _raw, res = check(make_svc(), {"kind": "login", "origin": "https://admin.example.com"})
    (row,) = res["stores"]
    assert row["exists"] is False and row["identifiers"] == [] and res["note"] == NO_OVERLAP


def test_check_result_has_no_value_length_or_key(make_svc, sec, hermes_root):
    value = "SECRET-CANARY-" + "q" * 59  # 73 characters
    (hermes_root / ".env").write_text(f"EXA_API_KEY={value}\n")
    sec.add_item(KC_DEFAULT, KC_ACCT, value)
    add_logins(hermes_root, "me@example.com", otp="JBSWY3DPEHPK3PXP")
    svc = make_svc()
    for args in ({"kind": "api_key", "env_var": "EXA_API_KEY"}, {"kind": "login", "origin": "https://admin.example.com"},
                 {"kind": "secret", "keychain_item": "exa-api-key"}):
        raw, _res = check(svc, args)
        for needle in (value, "73", "JBSWY3DPEHPK3PXP", "SECRET-CANARY", "has_otp", "length"):
            assert needle not in raw, (args, needle)


@pytest.mark.parametrize("args", [
    {"kind": "otp_code"},
    {"kind": "api_key"},
    {"kind": "api_key", "env_var": "lower"},
    {"kind": "api_key", "env_var": "PATH"},
    {"kind": "login", "origin": "http://admin.example.com"},
    {"kind": "secret"},
    {"kind": "secret", "keychain_item": "Example-Service"},
    {"kind": "api_key", "env_var": "EXA_API_KEY", "keychain_item": "example-cred"},
    {"kind": "api_key", "env_var": "EXA_API_KEY", "target_profile": "nobody"},
])
def test_check_bad_arguments_get_the_request_tool_sentence(make_svc, hermes_root, fake_tailscale, args):
    svc = make_svc()
    _raw, res = check(svc, args)
    request = json.loads(svc.tool_request(dict(args, purpose="p", label="l")))
    assert res["success"] is False and res["note"] == request["note"]
    nothing_started(svc, hermes_root, fake_tailscale)


def test_check_schema_and_registration(monkeypatch, hermes_root):
    schema = plugin_mod.build_check_schema(ALLOW)
    props = schema["parameters"]["properties"]
    assert schema["name"] == "browser_credentials_check" and schema["parameters"]["required"] == ["kind"]
    assert set(props) == {"kind", "env_var", "origin", "keychain_item", "target_profile"}
    assert props["kind"]["enum"] == ["api_key", "login", "secret"]
    assert "`example-cred`" in props["keychain_item"]["description"]
    d = schema["description"]
    assert "before browser_credentials_request" in d and "overwrite=true" in d and "never carries a value" in d
    assert "링크를 만들기 전에" in d
    req = plugin_mod.build_request_schema(ALLOW)
    assert "browser_credentials_check" in req["description"] and "overwrite=true" in req["description"]
    assert req["parameters"]["properties"]["overwrite"] == {
        "type": "boolean", "default": False,
        "description": "true only after the user agreed to overwrite an existing value. false (default): the request "
                       "is not created when a selected store already holds a value."}
    text = (Path(plugin_mod.__file__).resolve().parent.parent / "plugin.yaml").read_text()
    assert "  - browser_credentials_check\n" in text and "version: 0.9.1" in text  # 0.4.0 card t_b2b7eeb8 6.6, 0.5.0 t_ccbe832c


# --- 6.2 the refusal before a link is made ------------------------------------------------------------------------

def would_overwrite(svc, args):
    res = json.loads(svc.tool_request(args))
    assert res["success"] is False and res["status"] == "failed" and res["error_code"] == "would_overwrite"
    return res


def test_env_value_and_no_overwrite_makes_no_link(make_svc, hermes_root, fake_tailscale):
    (hermes_root / ".env").write_text("EXA_API_KEY=old\n")
    svc = make_svc()
    res = would_overwrite(svc, dict(API))
    assert res["would_overwrite"] == [{"store": "env", "ident": "EXA_API_KEY"}]
    assert res["note"] == ("이미 값이 있어 요청을 만들지 않았습니다: .env EXA_API_KEY. 사용자에게 덮어써도 되는지 묻고, "
                           "된다고 하면 overwrite=true로 다시 요청하세요.")
    nothing_started(svc, hermes_root, fake_tailscale)


def test_keychain_turned_on_with_a_value_and_no_overwrite_makes_no_link(make_svc, sec, hermes_root, fake_tailscale):
    sec.add_item(KC_DEFAULT, KC_ACCT, "old")
    svc = make_svc()
    res = would_overwrite(svc, dict(API, stores=[{"store": "env"}, {"store": "keychain"}]))
    assert res["would_overwrite"] == [{"store": "keychain", "ident": KC_DEFAULT}]
    assert "Mac 키체인 hermes-secure-input.exa-api-key" in res["note"]
    nothing_started(svc, hermes_root, fake_tailscale)


def test_secret_with_a_value_and_no_overwrite_makes_no_link(make_svc, sec, hermes_root, fake_tailscale):
    sec.add_item("hermes-secure-input.test-there", KC_ACCT, "old")
    svc = make_svc()
    res = would_overwrite(svc, dict(SECRET, keychain_item="test-there"))
    assert res["would_overwrite"] == [{"store": "keychain", "ident": "hermes-secure-input.test-there"}]
    nothing_started(svc, hermes_root, fake_tailscale)


def link_text(svc, timeout=20.0):
    end = time.monotonic() + timeout
    while not svc.fake_slack.calls and time.monotonic() < end:
        time.sleep(0.05)
    method, kwargs = svc.fake_slack.calls[0]
    assert method == "chat_postMessage"
    # Slack readability change: the card's lines are in the blocks; the top-level text is a one-line summary.
    from test_notify import read_lines
    return "\n".join(read_lines(kwargs["blocks"]))


def test_overwrite_true_makes_the_link_and_says_so(make_svc, hermes_root):
    from test_plugin import run_bg

    (hermes_root / ".env").write_text("EXA_API_KEY=old\n")
    svc = make_svc()
    run_bg(svc.tool_request, dict(API, overwrite=True))
    h = live_handle(svc)
    assert h.spec.overwrite is True and svc.recorder.calls == 1
    assert "이미 있는 값을 덮어쓰는 요청입니다: .env." in link_text(svc)


def test_a_value_only_in_a_store_that_is_off_makes_the_link(make_svc, sec, hermes_root):
    from test_plugin import run_bg

    sec.add_item(KC_DEFAULT, KC_ACCT, "old")  # keychain is not preselected for api_key
    svc = make_svc()
    run_bg(svc.tool_request, dict(API))
    h = live_handle(svc)
    assert h.spec.overwrite is False
    assert "덮어쓰는 요청" not in link_text(svc)


def test_login_with_logins_makes_the_link(make_svc, hermes_root):
    from test_plugin import run_bg

    add_logins(hermes_root, "me@example.com")
    svc = make_svc()
    run_bg(svc.tool_request, dict(LOGIN))
    assert live_handle(svc).spec.kind == "login"


@pytest.mark.parametrize("bad", ["true", 1])
def test_overwrite_must_be_a_boolean(make_svc, hermes_root, fake_tailscale, bad):
    svc = make_svc()
    res = json.loads(svc.tool_request(dict(API, overwrite=bad)))
    assert res["success"] is False and "overwrite" in res["note"]
    nothing_started(svc, hermes_root, fake_tailscale)


def test_tool_result_always_has_error_code_would_overwrite_and_reason(make_svc):
    res = json.loads(make_svc().tool_request({"kind": "otp_code", "purpose": "p", "label": "l"}))
    assert res["error_code"] is None and res["would_overwrite"] == [] and res["reason"] is None


# --- 6.2 /browser-credentials --overwrite ------------------------------------------------------------------------------

def test_command_overwrite_flag_parses():
    assert parse_command("key EXA_API_KEY").overwrite is False
    assert parse_command("key EXA_API_KEY --overwrite").overwrite is True
    assert parse_command("login https://admin.example.com --overwrite --label x").overwrite is True
    assert parse_command("secret test-item --overwrite").overwrite is True
    assert "--overwrite" in USAGE


def test_command_without_overwrite_is_refused(make_svc, hermes_root, fake_tailscale):
    (hermes_root / ".env").write_text("EXA_API_KEY=old\n")
    svc = make_svc()
    out = svc.command("key EXA_API_KEY", session_key="sk", platform="slack")
    assert out == "이미 값이 있어 요청을 만들지 않았습니다: .env EXA_API_KEY. 덮어쓰려면 명령 끝에 --overwrite 를 붙이세요."
    nothing_started(svc, hermes_root, fake_tailscale)


def test_command_with_overwrite_opens_the_link(make_svc, hermes_root):
    (hermes_root / ".env").write_text("EXA_API_KEY=old\n")
    svc = make_svc()
    out = svc.command("key EXA_API_KEY --overwrite", session_key="sk", platform="slack")
    assert "입력 링크를 보냈습니다" in out
    assert live_handle(svc).spec.overwrite is True
    assert "이미 있는 값을 덮어쓰는 요청입니다: .env." in link_text(svc)
