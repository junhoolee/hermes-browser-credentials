"""``bitwarden_unlock`` and ``browser_credentials_unlock`` target bitwarden (docs/protocol.md 2, 4, 11.7, 13).

The request kind is tested in process (spec, ASGI app with a fake clock). The tool runs against Hermes' real
``browser_vault`` handler and a fake ``bw`` (``helpers.fake_bw``) placed first on ``PATH``; the profile keychain
is read through a fake ``security`` (``helpers.fake_bw.make_fake_security``). No test reaches a Bitwarden server
or the real keychain.
"""

from __future__ import annotations

import json
import logging
import os
import threading

import pytest

from helpers.browser_client import BrowserClient
from helpers.fake_bw import make_fake_bw, make_fake_security
from browser_credentials import config, vault_unlock
from browser_credentials import plugin as plugin_mod
from browser_credentials.plugin import BLOCK_UNLOCK_MESSAGE
from browser_credentials.spec import RequestSpec, SpecError
from browser_credentials.stores import keychain_file
from test_plugin import env, everything_sent, live_handle, make_plugin, run_bg  # noqa: F401  (fixture reuse)
from test_plugin_stores import svc_factory  # noqa: F401  (fixture reuse)
from test_server_app import Harness


def bw_spec(spec_dict, **over):
    base = dict(kind="bitwarden_unlock", profile_editable=False, purpose="Bitwarden 금고를 열어야 합니다",
                label="Bitwarden 잠금 해제")
    base.update(over)
    return spec_dict(**base)


# --- test 10: the kind, its spec rules and its submit ------------------------------------------------

def test_kind_is_known_and_has_no_store():
    assert "bitwarden_unlock" in config.KINDS
    assert config.KIND_STORES["bitwarden_unlock"] == ()
    assert config.KIND_DEFAULT_STORES["bitwarden_unlock"] == ()
    assert config.kind_store_timeout_s("bitwarden_unlock") == config.kind_store_timeout_s("otp_code")


def test_spec_accepts_the_requesting_profile_only(spec_dict):
    spec = RequestSpec.from_dict(bw_spec(spec_dict))
    assert spec.stores == [] and spec.keychain is None and spec.overwrite is False


@pytest.mark.parametrize("over,field", [
    ({"target_profile": "worker"}, "target_profile"),
    ({"overwrite": True}, "overwrite"),
    ({"profile_editable": True}, "profile_editable"),
    ({"env_var": "BW_CLIENTID"}, "env_var"),
    ({"origin": "https://vault.example.com"}, "origin"),
    ({"site": "vault.example.com"}, "site"),
])
def test_spec_rule_breaks_are_refused(spec_dict, over, field):
    with pytest.raises(SpecError) as exc:
        RequestSpec.from_dict(bw_spec(spec_dict, **over))
    assert exc.value.field == field


@pytest.fixture
def bw_harness(spec_dict, static_dir):
    return lambda: Harness(RequestSpec.from_dict(bw_spec(spec_dict)), static_dir)


def test_password_is_delivered_once_untrimmed(bw_harness):
    h = bw_harness()
    assert h.client.open().status_code == 200
    password = "  " + "p" * 1020 + "  "  # 1024 characters with spaces at both ends
    r = h.client.submit({"kind": "bitwarden_unlock", "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["result"]["status"] == "delivered"
    assert password not in r.text
    assert h.terminal == [("delivered", h.terminal[0][1], password)]
    assert h.terminal[0][1]["storage"] == {"type": "bitwarden"}


def _card(**over):
    from browser_credentials.notify import LinkCard
    base = dict(kind="bitwarden_unlock", label="Bitwarden 잠금 해제", purpose="Bitwarden 금고를 열어야 합니다",
                target_profile="default", url="https://fake-host.example-tailnet.ts.net/T/", profile_editable=False)
    base.update(over)
    return LinkCard(**base)


def test_link_message_names_the_kind_and_says_nothing_is_stored():
    from browser_credentials.notify import fallback_text
    text = fallback_text(_card())
    assert "자격증명 입력 요청: Bitwarden 잠금 해제" in text
    assert "저장: 하지 않음(비밀번호는 Bitwarden 잠금 해제에만 쓰입니다)" in text
    assert "사이트:" not in text and "저장될 프로필" not in text


@pytest.mark.parametrize("status,meta,expected", [
    ("delivered", {"storage": {"type": "bitwarden"}},
     "전달 완료: Bitwarden 마스터 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다."),
    ("failed", {"reason": "too_many_attempts"},
     "실패: 비밀번호를 넘기지 못했습니다 (Bitwarden 잠금 해제 'Bitwarden 잠금 해제', 사유 too_many_attempts)"),
    ("failed", {"reason": "child_exited"},
     "실패: 비밀번호를 넘기지 못했습니다 (Bitwarden 잠금 해제 'Bitwarden 잠금 해제', 사유 child_exited)"),
    ("cancelled", {"reason": "user_cancelled"},
     "거절: 사용자가 입력 페이지에서 요청을 거절했습니다 (Bitwarden 잠금 해제 'Bitwarden 잠금 해제')"),
    ("expired", {"reason": "open_window_passed"}, "만료: 60초 안에 열리지 않았습니다 (Bitwarden 잠금 해제 'Bitwarden 잠금 해제')"),
])
def test_result_texts(status, meta, expected):
    from browser_credentials.notify import result_text
    assert result_text(_card(), status, meta) == expected


@pytest.mark.parametrize("plain", [
    {"kind": "bitwarden_unlock", "password": "p" * 1025},
    {"kind": "bitwarden_unlock", "password": ""},
    {"kind": "bitwarden_unlock", "password": "two\nlines"},
    {"kind": "bitwarden_unlock", "password": "trailing-newline\n"},
    {"kind": "bitwarden_unlock", "password": "nul\x00inside"},
    {"kind": "bitwarden_unlock", "password": 12345},
    {"kind": "bitwarden_unlock", "password": "ok", "target_profile": "default"},
    {"kind": "bitwarden_unlock", "code": "ok"},
    {"kind": "bitwarden_unlock"},
])
def test_bad_submits_are_refused(bw_harness, plain):
    h = bw_harness()
    assert h.client.open().status_code == 200
    r = h.client.submit(plain)
    assert r.status_code == 400 and r.json()["error_code"] == "invalid_payload"
    assert h.terminal == []


# --- the tool: fixtures ------------------------------------------------------------------------------

def _secret(prefix: str) -> str:
    return prefix + os.urandom(24).hex()


class Bw:
    """One test's Bitwarden world: fake ``bw`` first on PATH, fake ``security``, fake keychain-file inspect."""

    def __init__(self, env_factory, tmp_path, monkeypatch, initial):
        self.password = _secret("MASTER-")
        self.client_id = "user." + _secret("")
        self.client_secret = _secret("CS-")
        self.fake = make_fake_bw(tmp_path / "bwbin", tmp_path / "bwdata", password=self.password,
                                 client_id=self.client_id, client_secret=self.client_secret, initial=initial)
        monkeypatch.setenv("PATH", f"{self.fake.folder}:/usr/bin:/bin")
        monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(self.fake.appdata))
        self.security = make_fake_security(tmp_path / "secbin")
        monkeypatch.setattr(vault_unlock, "SECURITY_PATH", str(self.security.bin))
        self.keychain_line = {"exists": True, "password_state": "initial", "locked": False, "opened": False,
                              "error": None}
        self.inspects = 0
        self._env = env_factory

    def check_store(self, home, request):
        assert request["phase"] == "inspect"
        self.inspects += 1
        return {"keychain_file": dict(self.keychain_line)}

    def put_api_key(self, which=("bitwarden-client-id", "bitwarden-client-secret")):
        values = {"bitwarden-client-id": self.client_id, "bitwarden-client-secret": self.client_secret}
        for item in which:
            self.security.put("hermes-secure-input." + item, "hermes-secure-input", values[item])

    def svc(self, **kw):
        return self._env(check_store=self.check_store, **kw)

    def secrets(self):
        return (self.password, self.client_id, self.client_secret)


@pytest.fixture
def bw(env, tmp_path, monkeypatch):  # noqa: F811
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' real browser_vault handler
    made = []

    def make(initial="locked"):
        world = Bw(env, tmp_path, monkeypatch, initial)
        made.append(world)
        return world

    yield make
    from agent.vault_backends import unlock
    unlock.lock("bitwarden")


def run_tool(svc, args=None):
    """Run the tool on its own thread with a previous unlock prompt installed (the gateway's, say)."""
    from agent.vault_backends import unlock

    box = {}

    def body():
        def previous(backend_name, display_name):
            box["previous_called"] = True
            return ""

        unlock.set_unlock_prompt_callback(previous)
        try:
            box["result"] = vault_unlock.tool_vault_unlock(svc, dict(args or {"target": "bitwarden"}),
                                                           task_id="task-bw")
        except BaseException as exc:  # noqa: BLE001 - the test reads it
            box["raised"] = exc
        box["restored"] = unlock.get_unlock_prompt_callback() is previous
        unlock.set_unlock_prompt_callback(None)

    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t, box


def finish(t, box):
    t.join(60)
    assert not t.is_alive()
    assert "raised" not in box, box.get("raised")
    return json.loads(box["result"])


def submit_password(svc, password):
    h = live_handle(svc)
    assert h.spec.kind == "bitwarden_unlock" and h.spec.profile_editable is False
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    r = c.submit({"kind": "bitwarden_unlock", "password": password})
    assert r.status_code == 200, r.text
    return h


def audit_text(hermes_root) -> str:
    return "".join(p.read_text() for p in hermes_root.rglob("secure-input.jsonl"))


# --- test 1: the guard -------------------------------------------------------------------------------

def test_guard_blocks_core_bitwarden_unlock(hermes_root, static_dir, fake_tailscale):
    svc = make_plugin(hermes_root, static_dir, fake_tailscale)
    got = svc.pre_tool_call(tool_name="browser_vault", args={"action": "unlock", "backend": "bitwarden"})
    assert got == {"action": "block", "message": BLOCK_UNLOCK_MESSAGE}
    assert "browser_credentials_unlock" in got["message"] and 'target="bitwarden"' in got["message"]


def test_guard_off_by_setting(hermes_root, static_dir, fake_tailscale):
    svc = make_plugin(hermes_root, static_dir, fake_tailscale, settings={"intercept_core_unlock": False})
    assert svc.pre_tool_call(tool_name="browser_vault", args={"action": "unlock", "backend": "bitwarden"}) is None


def test_guard_leaves_onepassword_alone(hermes_root, static_dir, fake_tailscale):
    svc = make_plugin(hermes_root, static_dir, fake_tailscale)
    assert svc.pre_tool_call(tool_name="browser_vault", args={"action": "unlock", "backend": "onepassword"}) is None
    assert svc.pre_tool_call(tool_name="browser_vault", args={"action": "unlock"}) is None


def test_dispatch_tool_does_not_run_pre_tool_call():
    """The tool calls Hermes through ``ctx.dispatch_tool`` -> ``registry.dispatch``; neither fires the hook."""
    import inspect as _inspect

    from hermes_cli.plugins_context import PluginContext
    from tools.registry import ToolRegistry
    dispatch_src = _inspect.getsource(PluginContext.dispatch_tool)
    assert "registry.dispatch(" in dispatch_src and "pre_tool_call" not in dispatch_src
    assert "pre_tool_call" not in _inspect.getsource(ToolRegistry.dispatch)


# --- tests 2, 3, 4: first login, link, unlock; callback restored; no value anywhere ------------------

def test_first_login_then_unlock_and_no_value_anywhere(bw, hermes_root, caplog):
    caplog.set_level(logging.DEBUG)
    world = bw(initial="unauthenticated")
    world.put_api_key()
    svc = world.svc()
    t, box = run_tool(svc)
    h = submit_password(svc, world.password)
    res = finish(t, box)
    assert res == {"success": True, "target": "bitwarden", "status": "unlocked", "reason": None,
                   "note": vault_unlock.UNLOCKED_NOTE, "browser_credentials": {"request_id": h.request_id}}
    assert box["restored"] is True and "previous_called" not in box
    # test 4: one login before the unlock, the two values only in the child's environment
    assert world.fake.commands() == ["status", "login", "unlock"]
    login = world.fake.calls()[1]
    assert login["argv"] == ["login", "--apikey", "--nointeraction"]
    assert {"BW_CLIENTID", "BW_CLIENTSECRET"} <= set(login["env"])
    assert "BW_CLIENTID" not in os.environ and "BW_CLIENTSECRET" not in os.environ
    assert login["appdata"] == str(world.fake.appdata)
    # the keychain items were read with the plugin's own names from this profile's keychain file
    reads = [c["argv"] for c in world.security.calls()]
    path = str(keychain_file.path_for("default", keychain_dir=plugin_mod.KEYCHAIN_DIR))
    assert reads == [["find-generic-password", "-s", "hermes-secure-input.bitwarden-client-id", "-a",
                      "hermes-secure-input", "-w", path],
                     ["find-generic-password", "-s", "hermes-secure-input.bitwarden-client-secret", "-a",
                      "hermes-secure-input", "-w", path]]
    # test 3: the master password and both API key values appear nowhere
    sent = everything_sent(svc, [box["result"]])
    for where in (sent, caplog.text, audit_text(hermes_root), world.fake.log_text(), world.security.log_text()):
        for value in world.secrets():
            assert value not in where
    assert "전달 완료: Bitwarden 마스터 비밀번호를 받았습니다." in svc.fake_slack.calls[-1][1]["text"]
    from agent.vault_backends import unlock
    assert unlock.is_unlocked("bitwarden")


def test_callback_restored_when_core_call_raises(bw):
    world = bw()
    svc = world.svc()

    def boom(*a, **kw):
        raise RuntimeError("dispatch exploded")

    svc.ctx.dispatch_tool = boom
    t, box = run_tool(svc)
    res = finish(t, box)
    assert res["status"] == "failed" and res["success"] is False
    assert box["restored"] is True


def test_callback_restored_when_request_cannot_start(bw, caplog):
    caplog.set_level(logging.DEBUG)
    world = bw()

    def no_start(spec, **kw):
        raise RuntimeError("cannot start " + world.password)

    svc = world.svc(start=no_start)
    t, box = run_tool(svc)
    res = finish(t, box)
    assert res["status"] == "declined" and res["reason"] == "start_failed"
    assert res["browser_credentials"] == {"request_id": None}
    assert box["restored"] is True
    assert world.password not in caplog.text and "RuntimeError" in caplog.text
    assert world.fake.commands() == ["status"]  # the core never ran bw unlock


# --- test 5: no API key -----------------------------------------------------------------------------

def test_no_api_key_items_needs_api_key_and_makes_no_link(bw):
    world = bw(initial="unauthenticated")
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res == {"success": False, "target": "bitwarden", "status": "needs_api_key", "reason": None,
                   "missing": [{"env_var": "BW_CLIENTID", "keychain_item": "bitwarden-client-id"},
                               {"env_var": "BW_CLIENTSECRET", "keychain_item": "bitwarden-client-secret"}],
                   "note": vault_unlock.NEEDS_API_KEY_NOTE, "browser_credentials": {"request_id": None}}
    assert svc.fake_slack.calls == [] and svc.ctx.posts == [] and svc._live == {}
    assert world.fake.commands() == ["status"]
    for needle in ("계정 설정 > 보안 > 키", "browser_credentials_request", 'kind="api_key"', "env_var", "keychain_item",
                   'stores=[{"store": "keychain", "reason": "Bitwarden CLI 첫 로그인에 씁니다"}]', "다시 부르"):
        assert needle in res["note"]


def test_one_missing_api_key_item_is_the_only_one_listed(bw):
    world = bw(initial="unauthenticated")
    world.put_api_key(which=("bitwarden-client-id",))
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "needs_api_key"
    assert res["missing"] == [{"env_var": "BW_CLIENTSECRET", "keychain_item": "bitwarden-client-secret"}]
    assert svc.fake_slack.calls == [] and world.fake.commands() == ["status"]
    assert world.client_id not in json.dumps(res)


def test_no_profile_keychain_needs_api_key(bw):
    world = bw(initial="unauthenticated")
    world.keychain_line = {"exists": False, "password_state": None, "locked": None, "opened": False,
                           "error": "keychain_missing"}
    res = finish(*run_tool(world.svc()))
    assert res["status"] == "needs_api_key" and len(res["missing"]) == 2
    assert world.security.calls() == []


def test_locked_profile_keychain_with_changed_password(bw):
    world = bw(initial="unauthenticated")
    world.put_api_key()
    world.keychain_line = {"exists": True, "password_state": "changed", "locked": True, "opened": False,
                           "error": "keychain_locked"}
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "keychain_locked" and res["note"] == vault_unlock.KEYCHAIN_LOCKED_NOTE
    assert "browser_credentials_unlock" in res["note"] and "target keychain" in res["note"]
    assert world.security.calls() == [] and svc.fake_slack.calls == []


def test_login_failure_says_login_failed_without_bw_text(bw, caplog):
    caplog.set_level(logging.DEBUG)
    world = bw(initial="unauthenticated")
    world.security.put("hermes-secure-input.bitwarden-client-id", "hermes-secure-input", "user.wrong-id")
    world.security.put("hermes-secure-input.bitwarden-client-secret", "hermes-secure-input", world.client_secret)
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res == {"success": False, "target": "bitwarden", "status": "login_failed", "reason": "bw_login_failed",
                   "note": vault_unlock.LOGIN_FAILED_NOTE, "browser_credentials": {"request_id": None}}
    assert "incorrect" not in json.dumps(res) and "incorrect" not in caplog.text
    assert world.client_secret not in caplog.text
    assert world.fake.commands() == ["status", "login"] and svc.fake_slack.calls == []


# --- tests 6, 7: wrong password, rejected, expired ---------------------------------------------------

def test_wrong_password_is_unlock_failed_without_core_text(bw):
    world = bw()
    svc = world.svc()
    t, box = run_tool(svc)
    submit_password(svc, "not-" + world.password)
    res = finish(t, box)
    assert res["status"] == "unlock_failed" and res["reason"] == "bw_rejected"
    assert res["note"] == vault_unlock.BW_REJECTED_NOTE
    assert "Invalid master password" not in box["result"] and "Bitwarden unlock failed" not in box["result"]
    assert world.fake.commands() == ["status", "unlock", "status"]  # the reason comes from bw status


def test_user_rejects_the_page(bw):
    world = bw()
    svc = world.svc()
    t, box = run_tool(svc)
    h = live_handle(svc)
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200 and c.cancel().status_code == 200
    res = finish(t, box)
    assert res["status"] == "declined" and res["reason"] == "cancelled"
    assert "같은 턴에 다시 요청하지 마세요." in res["note"]
    assert res["browser_credentials"] == {"request_id": h.request_id}
    assert world.fake.commands() == ["status"]


def test_expired_link_is_declined_expired(bw):
    world = bw()
    svc = world.svc(start=lambda spec, **kw: plugin_mod.start_request(spec, _test_ttls={"open": 1.0, "submit": 2.0},
                                                                      **kw))
    res = finish(*run_tool(svc))
    assert res["status"] == "declined" and res["reason"] == "expired"
    assert "만료" in svc.fake_slack.calls[-1][1]["text"]


# --- tests 8, 9: already open, no bw, no prompt here ------------------------------------------------

def test_already_unlocked_makes_no_link(bw):
    from agent.vault_backends import unlock
    world = bw()
    unlock.store_session_token("bitwarden", "FAKE-TOKEN", unlock.begin_unlock("bitwarden"))
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "already_unlocked" and res["success"] is True
    assert svc.fake_slack.calls == [] and world.fake.calls() == []


def test_no_bw_is_unavailable(bw, monkeypatch):
    world = bw()
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    res = finish(*run_tool(world.svc()))
    assert res["status"] == "unavailable" and res["reason"] == "bw_not_found"


def test_core_cannot_prompt_here_is_unavailable(bw, monkeypatch):
    import tools.approval_context as ac
    monkeypatch.setattr(ac, "_no_user_can_answer", lambda: True)
    world = bw()
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "unavailable" and res["reason"] == "no_prompt_here"
    assert svc.fake_slack.calls == []


def test_bad_purpose_or_target_makes_no_link(bw):
    world = bw()
    svc = world.svc()
    res = finish(*run_tool(svc, {"target": "bitwarden", "purpose": "두 줄\n목적"}))
    assert res["status"] == "failed" and res["reason"] == "bad_purpose"
    res = finish(*run_tool(svc, {"target": "lastpass"}))
    assert res["status"] == "failed" and res["reason"] == "unknown_target" and res["target"] == "lastpass"
    assert svc.fake_slack.calls == [] and world.fake.calls() == []


def test_purpose_reaches_the_link(bw):
    world = bw()
    svc = world.svc()
    t, box = run_tool(svc, {"target": "bitwarden", "purpose": "예시 사이트에 로그인하려면 금고를 열어야 합니다"})
    h = submit_password(svc, world.password)
    assert h.spec.purpose == "예시 사이트에 로그인하려면 금고를 열어야 합니다"
    assert finish(t, box)["status"] == "unlocked"


def test_descriptions_point_at_the_tool():
    from browser_credentials.plugin import REQUEST_DESCRIPTION
    from browser_credentials.vault_tools import UNLOCK_SCHEMA
    d = UNLOCK_SCHEMA["description"]
    for needle in ("says Bitwarden is locked", "one-time page", "never stored", "30 minutes",
                   "never carries a password, a value or a session token", "채팅으로 비밀번호를 묻지 말고"):
        assert needle in d
    assert UNLOCK_SCHEMA["parameters"]["properties"]["target"]["enum"] == ["keychain", "bitwarden", "aside"]
    assert UNLOCK_SCHEMA["parameters"]["required"] == ["target"]
    assert 'browser_credentials_unlock with target="bitwarden"' in REQUEST_DESCRIPTION


# --- test 12: docs/protocol.md carries the words of the code -----------------------------------------

def test_protocol_doc_constants_spec_and_submit():
    from test_protocol_doc import section
    s11 = section("### 1.1")
    assert str(config.DELIVERED_KINDS).replace("'", '"') in s11
    assert "`BITWARDEN_PASSWORD_MAX_CHARS` | `1024`" in s11
    assert "`bitwarden_unlock` 370초" in s11 and "`bitwarden_unlock` 5초" in s11
    assert "`bitwarden_unlock`의 `password` | 1자에서 1,024자" in section("### 1.3")
    spec = section("## 2.")
    assert "**`bitwarden_unlock`.**" in spec
    for needle in ("profile_editable", "target_profile", "overwrite", "env_var", "origin", "site", "keychain"):
        assert needle in spec.split("**`bitwarden_unlock`.**")[1].split("###")[0], needle
    assert '{"kind": "bitwarden_unlock", "password": "..."}' in section("## 4.")
    assert '"type": "bitwarden"' in section("### 3.2") and '"type": "bitwarden"' in section("## 12.")


def test_protocol_doc_tool_statuses_reasons_and_guard():
    from test_protocol_doc import section
    s = section("### 11.8")
    assert "`browser_credentials_unlock`" in s and '"target": "bitwarden"' in s
    for status in ("unlocked", "already_unlocked", "needs_api_key", "keychain_locked", "login_failed", "declined",
                   "unlock_failed", "unavailable", "failed"):
        assert f"| `{status}` |" in s, status
    for reason in ("bw_not_found", "backend_off", "no_prompt_here", "bw_status_unreadable", "keychain_unreadable",
                   "bw_login_failed", "expired", "cancelled", "start_failed", "not_logged_in", "bw_rejected",
                   "unreadable_result", "bad_purpose", "unknown_target"):
        assert f"`{reason}`" in s, reason
    for name in ("bitwarden-client-id", "bitwarden-client-secret", "BW_CLIENTID", "BW_CLIENTSECRET",
                 "bw login --apikey --nointeraction", "bw status --nointeraction", "dispatch_tool",
                 "intercept_core_unlock"):
        assert name in s, name
    assert "intercept_core_unlock" in section("### 1.4")


def test_protocol_doc_fixed_sentences_are_the_code_constants():
    from browser_credentials import notify
    from browser_credentials import plugin as p
    from test_protocol_doc import section
    s13 = section("## 13.")
    for text in (notify.BITWARDEN_STORE_LINE, notify.BITWARDEN_DELIVERED_TEXT, notify.BITWARDEN_FAILED_TEXT,
                 vault_unlock.UNLOCKED_NOTE, vault_unlock.ALREADY_UNLOCKED_NOTE, vault_unlock.NEEDS_API_KEY_NOTE,
                 vault_unlock.KEYCHAIN_LOCKED_NOTE, vault_unlock.KEYCHAIN_UNREADABLE_NOTE,
                 vault_unlock.LOGIN_FAILED_NOTE, vault_unlock.BW_REJECTED_NOTE, vault_unlock.NOT_LOGGED_IN_NOTE,
                 vault_unlock.START_FAILED_NOTE, vault_unlock.REQUEST_FAILED_NOTE, vault_unlock.EXPIRED_SUFFIX.strip(),
                 vault_unlock.BW_NOT_FOUND_NOTE, vault_unlock.BACKEND_OFF_NOTE, vault_unlock.NO_PROMPT_HERE_NOTE,
                 vault_unlock.STATUS_UNREADABLE_NOTE, vault_unlock.RESULT_UNREADABLE_NOTE,
                 vault_unlock.UNKNOWN_TARGET_NOTE, p.BLOCK_UNLOCK_MESSAGE):
        assert text in s13, text


def test_protocol_doc_screen_and_readme_facts():
    from test_protocol_doc import section
    screen = section("## 화면이 보여 줄 것")
    row = next(ln for ln in screen.splitlines() if ln.startswith("| `bitwarden_unlock`"))
    for needle in ("제목", "목적", "비밀번호 칸 하나", "보내기", "요청 거절", "저장하지 않"):
        assert needle in row, needle
    readme = section("## README에 들어갈 사실")
    assert "bw config server <주소>" in readme
    assert "BITWARDENCLI_APPDATA_DIR" in readme and "나눌 수 있다" in readme


def test_env_keep_copy_matches_core():
    from agent.vault_backends import bitwarden as core_bw
    assert vault_unlock.BW_ENV_KEEP == core_bw._ENV_KEEP


# --- test 11: the API key items are asked for with the existing api_key kind -----------------------

def test_api_key_request_for_bw_clientid_creates_a_keychain_only_request(svc_factory):
    svc = svc_factory()
    t, box = run_bg(svc.tool_request, {"kind": "api_key", "purpose": "Bitwarden CLI 첫 로그인에 씁니다",
                                       "label": "Bitwarden client_id", "env_var": "BW_CLIENTID",
                                       "keychain_item": "bitwarden-client-id",
                                       "stores": [{"store": "keychain", "reason": "Bitwarden CLI 첫 로그인에 씁니다"}]})
    h = live_handle(svc)
    rows = {r["store"]: r for r in h.spec.stores}
    assert rows["keychain"]["selected"] is True and rows["env"]["selected"] is False
    assert h.spec.keychain["service"] == "hermes-secure-input.bitwarden-client-id"
    assert h.spec.keychain["account"] == "hermes-secure-input"
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    opened = {r["store"]: r["selected"] for r in c.opened["target"]["stores"]}
    assert opened == {"env": False, "keychain": True}
    assert c.cancel().status_code == 200
    t.join(30)
    assert json.loads(box["r"])["status"] == "cancelled"


# --- the unlock failure's reason comes from `bw status`, not from bw's words ---------------------------------

def _core_says(world, error, state):
    """A core ``browser_vault`` unlock that failed with ``error`` and left the fake ``bw`` in ``state``."""
    def dispatch(*a, **kw):
        data = world.fake._state()
        data["status"] = state
        world.fake._write_state(data)
        return json.dumps({"success": False, "error_type": "unlock_failed", "error": error})
    return dispatch


def test_unlock_failure_after_logout_is_not_logged_in_in_any_language(bw):
    world = bw()
    svc = world.svc()
    svc.ctx.dispatch_tool = _core_says(world, "Bitwarden: Sie sind nicht angemeldet.", "unauthenticated")
    res = finish(*run_tool(svc))
    assert res["status"] == "unlock_failed" and res["reason"] == "not_logged_in"
    assert res["note"] == vault_unlock.NOT_LOGGED_IN_NOTE


def test_unlock_failure_while_logged_in_is_rejected_whatever_bw_said(bw):
    world = bw()
    svc = world.svc()
    svc.ctx.dispatch_tool = _core_says(world, "Bitwarden unlock failed: You are not logged in.", "locked")
    res = finish(*run_tool(svc))
    assert res["status"] == "unlock_failed" and res["reason"] == "bw_rejected"
    assert res["note"] == vault_unlock.BW_REJECTED_NOTE
