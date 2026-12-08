"""The tools, the command and the texts of keychain_password and keychain_unlock (card t_b2b7eeb8 6.2-6.5; section 9
tests 5, 6, 9, 10). The request handle and the storage process are fakes.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import notify
from browser_credentials import plugin as plugin_mod
from browser_credentials.command import USAGE, CommandError, parse_command
from browser_credentials.launcher import Outcome
from browser_credentials.notify import LinkCard, result_text
from browser_credentials.plugin import BrowserCredentials

NEW = "plug-New-password1"
READ_CMD = ("`security find-generic-password -s <service> -a hermes-secure-input -w "
            "~/Library/Keychains/hermes-default.keychain-db`")


class Ctx:
    plugin_id = "browser-credentials"

    def __init__(self, profile="default"):
        self.profile_name = profile
        self.tools, self.commands = {}, {}

    def get_config(self, key, default=None):
        return default

    def register_tool(self, name, toolset, schema, handler, **kw):
        self.tools[name] = (schema, handler)

    def register_command(self, name, handler, **kw):
        self.commands[name] = kw

    def register_hook(self, *a, **kw):
        pass

    def register_slack_action_handler(self, *a, **kw):
        pass

    def on_unload(self, fn):
        pass


class Notes:
    def __init__(self):
        self.cards, self.updates = [], []

    def post_link(self, card):
        self.cards.append(card)
        return "ref"

    def update(self, ref, text):
        self.updates.append(text)


class DoneHandle:
    def __init__(self, spec, kw, outcome):
        self.spec, self.kw, self.outcome = spec, kw, outcome
        self.open_s, self.submit_s, self.funnel = 60, 300, False
        self.request_id = "f" * 32
        self.url = "https://example.invalid/t/"

    def wait(self, timeout=None, heartbeat=None):
        return self.outcome

    def cancel(self, *a, **kw):
        return self.outcome


def saved(action, state="changed", profile="default"):
    name = f"hermes-{profile}"
    return Outcome(status="saved", meta={
        "request_id": "f" * 32, "kind": "keychain_password" if action == "password_changed" else "keychain_unlock",
        "target_profile": profile, "partial": False, "stores": [],
        "storage": {"type": "keychain_file", "keychain_file": name, "action": action, "profile": profile},
        "keychain_file": {"name": name, "password_state": state, "lock_after_seconds": 300}})


@pytest.fixture
def make(hermes_root, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")

    def _make(outcome=None, inspect=None, profile="default", settings=None):
        started, inspected = [], []
        notes = Notes()

        def start(spec, **kw):
            h = DoneHandle(spec, kw, outcome or saved("password_changed"))
            started.append(h)
            return h

        def check_store(home, request):
            inspected.append((home, dict(request)))
            line = inspect if inspect is not None else {"exists": True, "password_state": "changed", "locked": True,
                                                         "opened": False, "error": "keychain_locked"}
            return {"preflight": {}, "stores": {}, "done": {"event": "done", "ok": True}, "timed_out": False,
                    "keychain_file": dict(line)}

        svc = BrowserCredentials(Ctx(profile), start=start, notifier_factory=lambda c: notes,
                          hermes_root=lambda: str(hermes_root), interrupted=lambda: False,
                          settings=lambda k, d: (settings or {}).get(k, d), tool_deadline=lambda: None,
                          check_store=check_store)
        svc.started, svc.inspected, svc.notes = started, inspected, notes
        return svc

    return _make


# ---- browser_credentials_request(kind="keychain_password") ----------------------------------------------------------

def password_req(**extra):
    return dict({"kind": "keychain_password", "purpose": "여러 사람이 쓰는 장비라 키체인 비밀번호를 바꿉니다",
                 "label": "키체인 비밀번호"}, **extra)


def test_keychain_password_makes_a_link_for_the_session_profile(make):
    svc = make()
    res = json.loads(svc.tool_request(password_req()))
    (h,) = svc.started
    assert h.spec.kind == "keychain_password" and h.spec.target_profile == "default"
    assert h.spec.profile_editable is False and h.spec.stores == []
    assert svc.inspected == []  # no overwrite check: the kind has no store
    assert res["success"] is True and res["status"] == "saved" and res["kind"] == "keychain_password"
    assert res["storage"] == {"type": "keychain_file", "keychain_file": "hermes-default", "action": "password_changed",
                              "profile": "default"}
    assert res["note"] == ("키체인 `hermes-default`의 비밀번호를 바꿨습니다. 새 비밀번호는 어디에도 저장되지 않았습니다. "
                           "이 키체인이 잠기면 browser_credentials_unlock(target `keychain`)으로 사용자에게 비밀번호를 받아 엽니다.")


def test_back_to_the_first_password_has_its_own_note(make):
    svc = make(outcome=saved("password_changed", state="initial"))
    res = json.loads(svc.tool_request(password_req()))
    assert res["note"] == ("키체인 `hermes-default`의 비밀번호가 처음 비밀번호(프로필 이름)로 돌아갔습니다. "
                           "잠겨도 플러그인이 스스로 엽니다.")


def test_the_label_defaults_to_the_keychain_name(make):
    svc = make()
    json.loads(svc.tool_request({"kind": "keychain_password", "purpose": "키체인 비밀번호를 바꿉니다"}))
    assert svc.started[0].spec.label == "키체인 hermes-default"


@pytest.mark.parametrize("extra", [{"target_profile": "worker"}])
def test_another_profiles_keychain_is_refused(make, extra):
    svc = make()
    res = json.loads(svc.tool_request(password_req(**extra)))
    assert svc.started == [] and svc.notes.cards == []
    assert res["success"] is False and res["status"] == "failed"
    assert res["note"] == "다른 프로필의 키체인은 이 세션에서 다룰 수 없습니다. 요청을 만들지 않았습니다."


def test_the_session_profile_named_is_fine(make):
    svc = make()
    json.loads(svc.tool_request(password_req(target_profile="default")))
    assert len(svc.started) == 1


@pytest.mark.parametrize("extra", [{"env_var": "EXA_API_KEY"}, {"origin": "https://example.com"},
                                   {"keychain_item": "x"}, {"stores": [{"store": "keychain"}]},
                                   {"overwrite": True}])
def test_names_and_stores_are_refused(make, extra):
    svc = make()
    res = json.loads(svc.tool_request(password_req(**extra)))
    assert svc.started == [] and res["success"] is False
    assert res["note"] == ("keychain_password 요청은 env_var, origin, keychain_item, stores, overwrite를 받지 않습니다. "
                           "요청을 만들지 않았습니다.")


@pytest.mark.parametrize("outcome,note", [
    (Outcome(status="failed", meta={"reason": "store_timeout", "stores": []}), "저장 여부를 확인하지 못했습니다."),
    (Outcome(status="failed", meta={"reason": "no_result", "stores": []}), "저장 여부를 확인하지 못했습니다."),
    (Outcome(status="failed", meta={"reason": "too_many_attempts"}), "저장하지 못했습니다(사유 too_many_attempts)."),
    (Outcome(status="cancelled", meta={"reason": "user_cancelled"}),
     "사용자가 입력 페이지에서 요청을 거절했습니다. 같은 턴에 다시 요청하지 마세요."),
])
def test_failure_notes(make, outcome, note):
    svc = make(outcome=outcome)
    res = json.loads(svc.tool_request(password_req()))
    assert res["note"] == note and res["success"] is False


def test_the_request_schema_lists_keychain_password_and_when_to_use_it():
    schema = plugin_mod.build_request_schema()
    assert schema["parameters"]["properties"]["kind"]["enum"] == ["api_key", "login", "secret", "keychain_password"]
    d = schema["description"]
    assert "kind='keychain_password'" in d and "only when the user asks to change the keychain password" in d
    assert "several people use this machine" in d


def test_the_check_tool_still_takes_three_kinds(make):
    assert plugin_mod.build_check_schema()["parameters"]["properties"]["kind"]["enum"] == ["api_key", "login",
                                                                                         "secret"]
    svc = make()
    res = json.loads(svc.tool_check({"kind": "keychain_password"}))
    assert res["success"] is False and svc.inspected == []


# ---- browser_credentials_unlock, target keychain (test 6) ----------------------------------------------------------

def unlock(svc, **args):
    return json.loads(svc.tool_keychain_unlock(args))


def common(res, state):
    assert res["keychain_file"] == "hermes-default"
    assert res["keychain_path"] == "~/Library/Keychains/hermes-default.keychain-db"
    assert res["password_state"] == state and res["lock_after_seconds"] == 300


def nothing_started(svc):
    assert svc.started == [] and svc.notes.cards == [] and svc.notes.updates == []


def test_unlock_1_no_keychain(make):
    svc = make(inspect={"exists": False, "password_state": None, "locked": None, "opened": False, "error": None})
    res = unlock(svc)
    nothing_started(svc)
    assert res["success"] is False and res["status"] == "no_keychain" and res["request_id"] is None
    common(res, None)
    assert res["note"] == "키체인 `hermes-default`이 아직 없습니다. 키체인에 저장한 값이 없습니다."


def test_unlock_2_already_unlocked(make):
    svc = make(inspect={"exists": True, "password_state": "changed", "locked": False, "opened": False,
                        "error": None, "lock_after_seconds": 300})
    res = unlock(svc)
    nothing_started(svc)
    assert res["success"] is True and res["status"] == "already_unlocked" and res["reason"] is None
    common(res, "changed")
    assert res["note"] == ("키체인 `hermes-default`이 열려 있습니다. 5분 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다. "
                           f"값을 읽는 명령: {READ_CMD}. 읽은 값을 대화에 적지 마세요.")


def test_unlock_3_the_plugin_opens_a_first_password_file(make):
    svc = make(inspect={"exists": True, "password_state": "initial", "locked": False, "opened": True,
                        "error": None, "lock_after_seconds": 300})
    res = unlock(svc)
    nothing_started(svc)
    assert res["success"] is True and res["status"] == "unlocked" and res["request_id"] is None
    common(res, "initial")
    (home, req), = svc.inspected
    assert req["phase"] == "inspect" and req["kind"] == "keychain_unlock" and req["profile"] == "default"


@pytest.mark.parametrize("first", [
    {"exists": True, "password_state": "changed", "locked": True, "opened": False, "error": "keychain_locked"},
    # step 5: the state said initial, the first password was refused, ensure wrote changed and said locked
    {"exists": True, "password_state": "changed", "locked": True, "opened": False, "error": "keychain_locked"},
])
def test_unlock_4_and_5_send_a_link(make, first):
    svc = make(inspect=first, outcome=saved("unlocked"))
    res = unlock(svc, purpose="배포 스크립트가 키체인 값을 읽어야 합니다")
    (h,) = svc.started
    assert h.spec.kind == "keychain_unlock" and h.spec.target_profile == "default"
    assert h.spec.purpose == "배포 스크립트가 키체인 값을 읽어야 합니다" and h.spec.label == "키체인 hermes-default"
    assert len(svc.notes.cards) == 1 and svc.notes.updates == ["잠금 해제 완료: 키체인 hermes-default"]
    assert res["success"] is True and res["status"] == "unlocked" and res["request_id"] == "f" * 32
    common(res, "changed")
    assert res["note"].startswith("키체인 `hermes-default`이 열려 있습니다.")


def test_unlock_purpose_defaults(make):
    svc = make(outcome=saved("unlocked"))
    unlock(svc)
    assert svc.started[0].spec.purpose == "잠긴 키체인을 열어야 합니다"


@pytest.mark.parametrize("bad", ["   ", "x" * 201, "두 줄\n입니다", 7])
def test_unlock_purpose_must_be_one_line(make, bad):
    svc = make()
    res = unlock(svc, purpose=bad)
    assert res["status"] == "failed" and res["success"] is False and svc.inspected == [] and svc.started == []
    assert res["note"] == "purpose는 한 줄 1자에서 200자로 적습니다. 요청을 만들지 않았습니다."


@pytest.mark.parametrize("outcome,status,note", [
    (Outcome(status="cancelled", meta={"reason": "user_cancelled"}), "cancelled",
     "사용자가 입력 페이지에서 요청을 거절했습니다. 같은 턴에 다시 요청하지 마세요."),
    (Outcome(status="expired", meta={"reason": "open_window_passed"}), "expired",
     plugin_mod.expired_note("open_window_passed", 60, 300) + " 다시 필요하면 사용자에게 알리고 새 요청을 만드세요."),
    (Outcome(status="failed", meta={"reason": "too_many_attempts"}), "failed",
     "저장하지 못했습니다(사유 too_many_attempts)."),
    (Outcome(status="failed", meta={"reason": "no_result"}), "failed", "저장 여부를 확인하지 못했습니다."),
])
def test_unlock_link_endings(make, outcome, status, note):
    svc = make(outcome=outcome)
    res = unlock(svc)
    assert res["status"] == status and res["success"] is False and res["note"] == note
    assert res["reason"] == outcome.meta["reason"] and res["request_id"] == "f" * 32


def test_unlock_takes_no_profile_argument_and_ignores_one(make, hermes_root):
    from browser_credentials import vault_tools
    schema = vault_tools.UNLOCK_SCHEMA
    assert schema["name"] == "browser_credentials_unlock"
    assert set(schema["parameters"]["properties"]) == {"target", "purpose", "aside_vault"}
    assert schema["parameters"]["required"] == ["target"]
    svc = make(inspect={"exists": True, "password_state": "initial", "locked": False, "opened": True,
                        "error": None, "lock_after_seconds": 300})
    res = unlock(svc, target_profile="worker")
    (home, req), = svc.inspected
    assert str(home) == str(hermes_root) and req["profile"] == "default" and res["keychain_file"] == "hermes-default"


def test_unlock_in_another_session_profile_opens_that_profile(make, hermes_root):
    svc = make(profile="worker", inspect={"exists": True, "password_state": "initial", "locked": False,
                                          "opened": True, "error": None})
    res = unlock(svc)
    (home, req), = svc.inspected
    assert str(home) == str(hermes_root / "profiles" / "worker") and req["profile"] == "worker"
    assert res["keychain_file"] == "hermes-worker"


def test_unlock_description():
    from browser_credentials import vault_tools
    d = vault_tools.UNLOCK_SCHEMA["description"]
    for part in ("this session's profile keychain hermes-<profile>", "before a command reads a value from it",
                 "never asked in chat", "never carries a password, a value or a session token"):
        assert part in d


@pytest.mark.parametrize("seconds,text", [(0, "잠자기에 들어가면 다시 잠깁니다."),
                                          (90, "1분 30초 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다.")])
def test_unlock_note_says_when_it_locks_again(make, seconds, text):
    svc = make(inspect={"exists": True, "password_state": "initial", "locked": False, "opened": True,
                        "error": None, "lock_after_seconds": seconds}, settings={"keychain_lock_after_seconds": 300})
    res = unlock(svc)
    assert f"열려 있습니다. {text} 값을 읽는 명령" in res["note"] and res["lock_after_seconds"] == seconds


def test_unlock_tool_is_registered_and_listed(hermes_root, monkeypatch):
    monkeypatch.setattr(plugin_mod, "sweep_stale", lambda root: 0)
    monkeypatch.setattr(plugin_mod, "_default_hermes_root", lambda: str(hermes_root))
    ctx = Ctx()
    plugin_mod.register(ctx)
    assert set(ctx.tools) == {"browser_credentials_check", "browser_credentials_request", "browser_credentials_enter_code",
                              "browser_credentials_unlock", "browser_credentials_lock", "browser_credentials_inventory",
                              "browser_credentials_login", "browser_credentials_human_check"}
    hint = ctx.commands["browser-credentials"]["args_hint"]
    assert "keychain-password" in hint and "keychain-unlock" in hint
    assert "list [--store <이름>] [--site <호스트>]" in hint  # card t_ccbe832c 4.1


# ---- 6.4: the keychain_locked sentences ----------------------------------------------------------------------

LOCKED_OWN = ("키체인 `hermes-default`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. browser_credentials_unlock을 "
              "target `keychain`으로 먼저 불러 사용자에게 비밀번호를 받아 연 뒤 다시 요청하세요.")
LOCKED_OTHER = ("키체인 `hermes-worker`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. 그 프로필의 세션에서 "
                "browser_credentials_unlock을 target `keychain`으로 부른 뒤 다시 요청해야 합니다.")


@pytest.mark.parametrize("profile,text", [("default", LOCKED_OWN), ("worker", LOCKED_OTHER)])
def test_the_locked_note_names_the_unlock_tool(hermes_root, profile, text):
    svc = BrowserCredentials(Ctx(), hermes_root=lambda: str(hermes_root))
    out = Outcome(status="expired", meta={"reason": "open_window_passed", "unavailable_reasons": ["keychain_locked"],
                                          "target_profile": profile})
    res = json.loads(svc.result(kind="secret", label="l", target_profile=profile, outcome=out))
    assert res["note"].endswith(text)


def test_the_check_note_says_to_unlock_first(hermes_root, tmp_path, monkeypatch):
    from browser_credentials.stores import keychain_file as kf
    from test_store_keychain import Fake

    (tmp_path / "f").mkdir()
    fake = Fake(tmp_path / "f")
    fake.make_keychain("default", password="changed-fake", locked=True)
    kf.write_state(hermes_root, "default", "changed")
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(fake.kc_dir))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", fake.lock_probe)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(fake.path))
    svc = BrowserCredentials(Ctx(), hermes_root=lambda: str(hermes_root), check_store=lambda home, req: {"preflight": {}})
    res = json.loads(svc.tool_check({"kind": "secret", "keychain_item": "exa-key"}))
    assert res["note"].endswith(" 키체인이 잠겨 있습니다. 키체인에 저장하려면 browser_credentials_unlock을 target `keychain`으로 먼저 부르세요.")
    fake.set_file(fake.kc_path("default"), locked=False)
    res = json.loads(svc.tool_check({"kind": "secret", "keychain_item": "exa-key"}))
    assert "browser_credentials_unlock" not in res["note"]


# ---- Slack texts (test 9) ------------------------------------------------------------------------------------

def card(kind, **kw):
    return LinkCard(kind=kind, label=kw.pop("label", "키체인 hermes-default"), purpose="p", target_profile="default",
                    url="https://example.invalid/t/", profile_editable=False, **kw)


def test_link_message_title_and_target():
    text = notify.fallback_text(card("keychain_password"))
    lines = text.splitlines()
    assert lines[0] == "자격증명 입력 요청: 키체인 비밀번호 바꾸기"
    assert "대상: 키체인 hermes-default" in lines
    assert not [x for x in lines if x.startswith("저장 위치") or x.startswith("저장될 프로필")]
    assert notify.fallback_text(card("keychain_unlock")).splitlines()[0] == "자격증명 입력 요청: 키체인 잠금 해제"


def test_result_messages():
    assert result_text(card("keychain_password"), "saved", saved("password_changed").meta) == \
        "변경 완료: 키체인 hermes-default의 비밀번호를 바꿨습니다"
    assert result_text(card("keychain_unlock"), "saved", saved("unlocked").meta) == "잠금 해제 완료: 키체인 hermes-default"
    assert result_text(card("keychain_password"), "failed", {"reason": "store_timeout"}).startswith(
        "저장 여부를 확인하지 못했습니다.")


def test_the_link_message_carries_no_password(make):
    svc = make()
    svc.tool_request(password_req())
    blob = json.dumps([notify.fallback_text(c) for c in svc.notes.cards] + svc.notes.updates, ensure_ascii=False)
    assert NEW not in blob and "password\"" not in blob


# ---- the command (test 10) -----------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,action", [("keychain-password", "keychain-password"),
                                        ("keychain-unlock", "keychain-unlock")])
def test_commands_parse(raw, action):
    cmd = parse_command(raw)
    assert cmd.action == action and cmd.kind == action.replace("-", "_") and cmd.profile is None
    assert parse_command(raw + ' --purpose "배포 전에 엽니다"').purpose == "배포 전에 엽니다"


@pytest.mark.parametrize("raw", ["keychain-password --profile worker", "keychain-unlock --label x",
                                 "keychain-password --overwrite", "keychain-unlock extra", "keychain-password x y"])
def test_commands_refuse_other_options(raw):
    with pytest.raises(CommandError):
        parse_command(raw)


def test_usage_lists_the_two_commands():
    assert '/browser-credentials keychain-password [--purpose "<문구>"]' in USAGE
    assert '/browser-credentials keychain-unlock [--purpose "<문구>"]' in USAGE


def test_command_keychain_password_sends_a_link(make):
    svc = make()
    text = svc.command("keychain-password")
    assert text == "입력 링크를 보냈습니다(키체인 hermes-default). 결과는 링크 메시지에 표시됩니다."
    (h,) = svc.started
    assert h.spec.kind == "keychain_password" and h.spec.requester["type"] == "user"


def test_command_keychain_unlock_answers_at_once_when_no_link_is_needed(make):
    svc = make(inspect={"exists": True, "password_state": "initial", "locked": False, "opened": True,
                        "error": None, "lock_after_seconds": 300})
    text = svc.command("keychain-unlock")
    nothing_started(svc)
    assert text.startswith("키체인 `hermes-default`이 열려 있습니다.")


def test_command_keychain_unlock_sends_a_link_when_the_password_was_changed(make):
    svc = make()
    text = svc.command("keychain-unlock")
    assert text == "입력 링크를 보냈습니다(키체인 hermes-default). 결과는 링크 메시지에 표시됩니다."
    assert svc.started[0].spec.kind == "keychain_unlock"
