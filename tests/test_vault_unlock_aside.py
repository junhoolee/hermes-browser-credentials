"""``aside_unlock`` and ``browser_credentials_unlock`` with ``target="aside"`` (docs/protocol.md 2, 4, 11.8, 11.9, 13).

The request kind is tested in process (spec, ASGI app with a fake clock). The tool runs against the fake ``aside``
of ``helpers.fake_aside`` (fake Aside folders, ``BROWSER_CREDENTIALS_ASIDE_*``) and a fake ``security`` for the allow-list
keychain item. No test starts the real Aside or reads the real keychain.
"""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from browser_credentials import config
from browser_credentials.spec import RequestSpec, SpecError
from test_plugin import env  # noqa: F401  (fixture reuse)
from test_server_app import Harness

ID_A = hashlib.sha256(b"example-pwm-account-a-0001").hexdigest()[:8]
ID_B = hashlib.sha256(b"example-pwm-account-b-0002").hexdigest()[:8]
CHOICE_A = {"id": ID_A, "profiles": ["example-profile-a"], "account": "a@example.invalid", "sync": True}
CHOICE_B = {"id": ID_B, "profiles": ["example-profile-b"], "account": "example-vault-b", "sync": False}


def aside_spec(spec_dict, choices=(CHOICE_A,), selected="auto", **over):
    sel = (choices[0]["id"] if len(choices) == 1 else None) if selected == "auto" else selected
    base = dict(kind="aside_unlock", profile_editable=False, purpose="Aside 금고를 열어야 합니다",
                label="Aside 금고 잠금 해제", aside={"choices": [dict(c) for c in choices], "selected": sel})
    base.update(over)
    return spec_dict(**base)


# --- test 9: the kind, its spec rules and its submit -------------------------------------------------

def test_kind_is_known_delivered_and_has_no_store():
    assert "aside_unlock" in config.KINDS and "aside_unlock" in config.DELIVERED_KINDS
    assert config.KIND_STORES["aside_unlock"] == () and config.KIND_DEFAULT_STORES["aside_unlock"] == ()
    assert config.ASIDE_PASSWORD_MAX_CHARS == 1024


def test_spec_accepts_one_and_two_choices(spec_dict):
    one = RequestSpec.from_dict(aside_spec(spec_dict))
    assert one.aside == {"choices": [CHOICE_A], "selected": ID_A}
    assert one.stores == [] and one.keychain is None and one.overwrite is False
    two = RequestSpec.from_dict(aside_spec(spec_dict, choices=(CHOICE_A, CHOICE_B)))
    assert two.aside["selected"] is None and len(two.aside["choices"]) == 2
    RequestSpec.from_dict(aside_spec(spec_dict, choices=(CHOICE_A, CHOICE_B), selected=ID_B))


def test_spec_repr_has_no_account():
    from browser_credentials.spec import RequestSpec as RS  # noqa: N814
    assert "aside" in {f for f in RS.__dataclass_fields__}
    assert RS.__dataclass_fields__["aside"].repr is False


@pytest.mark.parametrize("over,field", [
    ({"target_profile": "worker"}, "target_profile"),
    ({"overwrite": True}, "overwrite"),
    ({"profile_editable": True}, "profile_editable"),
    ({"env_var": "EXAMPLE_KEY"}, "env_var"),
    ({"origin": "https://vault.example.com"}, "origin"),
    ({"site": "vault.example.com"}, "site"),
    ({"aside": None}, "aside"),
    ({"aside": {"choices": [], "selected": None}}, "aside"),
    ({"aside": {"choices": [CHOICE_A], "selected": None}}, "aside"),
    ({"aside": {"choices": [CHOICE_A], "selected": ID_B}}, "aside"),
    ({"aside": {"choices": [CHOICE_A, CHOICE_A], "selected": None}}, "aside"),
    ({"aside": {"choices": [dict(CHOICE_A, id="XYZ")], "selected": "XYZ"}}, "aside"),
    ({"aside": {"choices": [dict(CHOICE_A, extra=1)], "selected": ID_A}}, "aside"),
    ({"aside": {"choices": [dict(CHOICE_A, sync="yes")], "selected": ID_A}}, "aside"),
    ({"aside": {"choices": [dict(CHOICE_A, profiles="example-profile-a")], "selected": ID_A}}, "aside"),
    ({"aside": {"choices": [dict(CHOICE_A, account="two\nlines")], "selected": ID_A}}, "aside"),
    ({"aside": {"choices": [CHOICE_A]}}, "aside"),
])
def test_spec_rule_breaks_are_refused(spec_dict, over, field):
    with pytest.raises(SpecError) as exc:
        RequestSpec.from_dict(aside_spec(spec_dict, **over))
    assert exc.value.field == field


def test_other_kinds_refuse_the_aside_field(spec_dict):
    with pytest.raises(SpecError) as exc:
        RequestSpec.from_dict(spec_dict(kind="api_key", aside={"choices": [CHOICE_A], "selected": ID_A}))
    assert exc.value.field == "aside"


@pytest.fixture
def aside_harness(spec_dict, static_dir):
    return lambda **kw: Harness(RequestSpec.from_dict(aside_spec(spec_dict, **kw)), static_dir)


def test_open_answer_carries_the_choices_with_the_account(aside_harness):
    h = aside_harness(choices=(CHOICE_A, CHOICE_B))
    r = h.client.open()
    assert r.status_code == 200
    assert r.json()["target"]["aside"] == {"choices": [CHOICE_A, CHOICE_B], "selected": None}


def test_password_and_vault_are_delivered_untrimmed(aside_harness):
    h = aside_harness(choices=(CHOICE_A, CHOICE_B))
    assert h.client.open().status_code == 200
    password = "  " + "p" * 1020 + "  "  # 1024 characters with spaces at both ends
    r = h.client.submit({"kind": "aside_unlock", "password": password, "aside_vault": ID_B})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["result"]["status"] == "delivered"
    assert password not in r.text and "a@example.invalid" not in r.text
    status, meta, code = h.terminal[0]
    assert status == "delivered" and code == password
    assert meta["storage"] == {"type": "aside"} and meta["aside_vault"] == ID_B
    assert password not in json.dumps(meta)


@pytest.mark.parametrize("plain", [
    {"kind": "aside_unlock", "password": "p" * 1025, "aside_vault": ID_A},
    {"kind": "aside_unlock", "password": "", "aside_vault": ID_A},
    {"kind": "aside_unlock", "password": "two\nlines", "aside_vault": ID_A},
    {"kind": "aside_unlock", "password": "trailing\n", "aside_vault": ID_A},
    {"kind": "aside_unlock", "password": "nul\x00inside", "aside_vault": ID_A},
    {"kind": "aside_unlock", "password": 12345, "aside_vault": ID_A},
    {"kind": "aside_unlock", "password": "ok", "aside_vault": "deadbeef"},
    {"kind": "aside_unlock", "password": "ok", "aside_vault": None},
    {"kind": "aside_unlock", "password": "ok"},
    {"kind": "aside_unlock", "password": "ok", "aside_vault": ID_A, "target_profile": "default"},
    {"kind": "aside_unlock", "aside_vault": ID_A},
])
def test_bad_submits_are_refused(aside_harness, plain):
    h = aside_harness()
    assert h.client.open().status_code == 200
    r = h.client.submit(plain)
    assert r.status_code == 400 and r.json()["error_code"] == "invalid_payload"
    assert h.terminal == []


def test_1024_characters_pass_and_1025_do_not(aside_harness):
    h = aside_harness()
    assert h.client.open().status_code == 200
    assert h.client.submit({"kind": "aside_unlock", "password": "x" * 1025, "aside_vault": ID_A}).status_code == 400
    r = h.client.submit({"kind": "aside_unlock", "password": "x" * 1024, "aside_vault": ID_A})
    assert r.status_code == 200 and h.terminal[0][2] == "x" * 1024


def test_audit_storage_is_aside_without_account(aside_harness, hermes_root):
    h = aside_harness()
    assert h.client.open().status_code == 200
    h.client.submit({"kind": "aside_unlock", "password": "secret-" + os.urandom(8).hex(), "aside_vault": ID_A})
    text = "".join(p.read_text() for p in hermes_root.rglob("secure-input.jsonl"))
    assert '"storage": {"type": "aside"}' in text
    assert "a@example.invalid" not in text and "secret-" not in text


# --- the link message --------------------------------------------------------------------------------

def _card(**over):
    from browser_credentials.notify import LinkCard
    base = dict(kind="aside_unlock", label="Aside 금고 잠금 해제", purpose="Aside 금고를 열어야 합니다",
                target_profile="default", url="https://fake-host.example-tailnet.ts.net/T/", profile_editable=False)
    base.update(over)
    return LinkCard(**base)


def test_link_message_names_the_kind_and_says_nothing_is_stored():
    from browser_credentials.notify import fallback_text
    text = fallback_text(_card())
    assert "자격증명 입력 요청: Aside 금고 잠금 해제" in text
    assert "저장: 하지 않음(비밀번호는 Aside 금고 잠금 해제에만 쓰입니다)" in text
    assert "사이트:" not in text and "저장될 프로필" not in text


@pytest.mark.parametrize("status,meta,expected", [
    ("delivered", {"storage": {"type": "aside"}, "aside_vault": ID_A},
     "전달 완료: Aside 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다."),
    ("failed", {"reason": "too_many_attempts"},
     "실패: 비밀번호를 넘기지 못했습니다 (Aside 금고 잠금 해제 'Aside 금고 잠금 해제', 사유 too_many_attempts)"),
    ("cancelled", {"reason": "user_cancelled"},
     "거절: 사용자가 입력 페이지에서 요청을 거절했습니다 (Aside 금고 잠금 해제 'Aside 금고 잠금 해제')"),
    ("expired", {"reason": "open_window_passed"},
     "만료: 60초 안에 열리지 않았습니다 (Aside 금고 잠금 해제 'Aside 금고 잠금 해제')"),
])
def test_result_texts(status, meta, expected):
    from browser_credentials.notify import result_text
    assert result_text(_card(), status, meta) == expected


# --- the tool: fixtures ------------------------------------------------------------------------------

PWM_A, PWM_B = "example-pwm-account-a-0001", "example-pwm-account-b-0002"
UUID_A = "00000000-0000-4000-8000-00000000000a"
UUID_B = "00000000-0000-4000-8000-00000000000b"
ALLOW = [{"id": "example-aside-password", "service": "example-aside-item", "account": "example-aside-account",
          "label": "Aside 비밀번호", "used_by": "Aside 금고 잠금 해제"},
         {"id": "example-aside-password-b", "service": "example-aside-item-b", "account": "example-aside-account",
          "label": "Aside 비밀번호 B", "used_by": "Aside 금고 잠금 해제"}]


def _secret(prefix: str) -> str:
    return prefix + os.urandom(24).hex()


class AsideWorld:
    """One test's Aside: the fake ``aside`` and folders, a fake ``security`` with the allow-list items."""

    def __init__(self, env_factory, tmp_path, monkeypatch):
        from helpers.fake_aside import make_fake_aside
        from helpers.fake_bw import make_fake_security
        from browser_credentials import aside, vault_unlock
        self.fake = make_fake_aside(tmp_path / "aside")
        for k, v in self.fake.env().items():
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(aside, "CACHE_SETTLE_S", 0.0)
        self.security = make_fake_security(tmp_path / "secbin")
        monkeypatch.setattr(vault_unlock, "SECURITY_PATH", str(self.security.bin))
        self.password_a = _secret("ASIDE-A-")
        self.password_b = _secret("ASIDE-B-")
        self.settings: dict = {"keychain_items": ALLOW}
        self._env = env_factory

    def one_vault(self, locked=True):
        self.fake.add_profile(0, profile_id=UUID_A, profile_path="Default", label="example-profile-a",
                              vault=PWM_A, email="a@example.invalid", sync=True, locked=locked,
                              password=self.password_a)

    def two_vaults(self, locked=(True, True)):
        self.one_vault(locked[0])
        self.fake.add_profile(1, profile_id=UUID_B, profile_path="Profile 1", label="example-profile-b",
                              vault=PWM_B, email="b@example.invalid", sync=False, locked=locked[1],
                              password=self.password_b)

    def keychain(self, which="example-aside-item", value=None):
        self.security.put(which, "example-aside-account", value if value is not None else self.password_a)

    def svc(self, **kw):
        values = self.settings
        return self._env(settings=lambda key, default: values.get(key, default), **kw)

    def ops(self):
        return [(c["account"], c["op"]) for c in self.fake.repl_calls()]

    def secrets(self):
        return (self.password_a, self.password_b)


@pytest.fixture
def world(env, tmp_path, monkeypatch):  # noqa: F811
    return AsideWorld(env, tmp_path, monkeypatch)


def run_tool(svc, args=None):
    from test_plugin import run_bg
    from browser_credentials import vault_tools
    return run_bg(vault_tools.tool_unlock, svc, dict(args or {"target": "aside"}), task_id="task-aside")


def finish(t, box):
    t.join(60)
    assert not t.is_alive()
    return json.loads(box["r"])


def submit(svc, password, vault_id=ID_A, *, expect=200):
    from helpers.browser_client import BrowserClient
    from test_plugin import live_handle
    h = live_handle(svc)
    assert h.spec.kind == "aside_unlock" and h.spec.profile_editable is False
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    r = c.submit({"kind": "aside_unlock", "password": password, "aside_vault": vault_id})
    assert r.status_code == expect, r.text
    return h, c


def audit_text(hermes_root) -> str:
    return "".join(p.read_text() for p in hermes_root.rglob("secure-input.jsonl"))


# --- test 4: the order -------------------------------------------------------------------------------

def test_open_vault_is_already_unlocked_without_a_link(world):
    from browser_credentials import vault_unlock
    world.one_vault(locked=False)
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res == {"success": True, "target": "aside", "status": "already_unlocked", "reason": None, "via": None,
                   "vaults": [{"id": ID_A, "profiles": ["example-profile-a"], "state": "unlocked"}],
                   "note": vault_unlock.ASIDE_ALREADY_UNLOCKED_NOTE, "browser_credentials": {"request_id": None}}
    assert svc.fake_slack.calls == [] and svc._live == {}
    assert world.ops() == [("u0", "state")]
    assert world.fake.cache_files() == []  # the state check's cache file was removed


def test_locked_vault_opens_with_the_keychain_value_without_a_link(world):
    from browser_credentials import vault_unlock
    world.one_vault()
    world.keychain()
    world.settings["aside_password_keychain_item"] = "example-aside-password"
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "unlocked" and res["via"] == "keychain" and res["success"] is True
    assert res["note"] == vault_unlock.ASIDE_UNLOCKED_NOTE
    assert res["vaults"] == [{"id": ID_A, "profiles": ["example-profile-a"], "state": "unlocked"}]
    assert svc.fake_slack.calls == [] and world.ops() == [("u0", "state"), ("u0", "unlock")]
    assert world.fake.locked(PWM_A) is False
    assert [c["argv"] for c in world.security.calls()] == [
        ["find-generic-password", "-s", "example-aside-item", "-a", "example-aside-account", "-w"]]
    assert world.fake.cache_files() == []


def test_wrong_keychain_value_then_link_opens_it(world, hermes_root, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    world.one_vault()
    wrong = _secret("WRONG-KEYCHAIN-")
    world.keychain(value=wrong)
    world.settings["aside_password_keychain_item"] = "example-aside-password"
    svc = world.svc()
    t, box = run_tool(svc)
    h, c = submit(svc, world.password_a)
    res = finish(t, box)
    assert res["status"] == "unlocked" and res["via"] == "link" and res["browser_credentials"] == {"request_id": h.request_id}
    unlocks = [x for x in world.ops() if x[1] == "unlock"]
    assert len(unlocks) == 2  # one keychain try, one link try
    assert h.spec.aside == {"choices": [{"id": ID_A, "profiles": ["example-profile-a"],
                                         "account": "a@example.invalid", "sync": True}], "selected": ID_A}
    assert c.opened["target"]["aside"]["choices"][0]["account"] == "a@example.invalid"
    # test 3: neither value anywhere
    from test_plugin import everything_sent
    sent = everything_sent(svc, [box["r"]])
    for where in (sent, caplog.text, audit_text(hermes_root), world.fake.log_text(), world.security.log_text()):
        for value in (wrong, world.password_a):
            assert value not in where
    assert "전달 완료: Aside 비밀번호를 받았습니다." in svc.fake_slack.calls[-1][1]["text"]
    assert world.fake.cache_files() == []


def test_wrong_link_value_is_aside_rejected_after_one_try(world):
    from browser_credentials import vault_unlock
    world.one_vault()
    svc = world.svc()
    t, box = run_tool(svc)
    submit(svc, "not-" + world.password_a)
    res = finish(t, box)
    assert res["status"] == "unlock_failed" and res["reason"] == "aside_rejected" and res["via"] == "link"
    assert res["note"] == vault_unlock.ASIDE_REJECTED_NOTE
    assert res["vaults"][0]["state"] == "locked"
    assert world.ops() == [("u0", "state"), ("u0", "unlock")]


def test_no_setting_goes_straight_to_the_link(world):
    world.one_vault()
    svc = world.svc()
    t, box = run_tool(svc)
    submit(svc, world.password_a)
    res = finish(t, box)
    assert res["status"] == "unlocked" and res["via"] == "link"
    assert world.security.calls() == []
    assert world.ops() == [("u0", "state"), ("u0", "unlock")]


# --- test 5: two vault accounts ----------------------------------------------------------------------

def test_two_locked_vaults_ask_with_two_choices_and_open_the_chosen_one(world):
    world.two_vaults()
    svc = world.svc()
    t, box = run_tool(svc)
    from helpers.browser_client import BrowserClient
    from test_plugin import live_handle
    h = live_handle(svc)
    assert [c["id"] for c in h.spec.aside["choices"]] == [ID_A, ID_B] and h.spec.aside["selected"] is None
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    bad = c.submit({"kind": "aside_unlock", "password": world.password_b, "aside_vault": "0badc0de"})
    assert bad.status_code == 400
    assert c.submit({"kind": "aside_unlock", "password": world.password_b, "aside_vault": ID_B}).status_code == 200
    res = finish(t, box)
    assert res["status"] == "unlocked" and res["via"] == "link"
    assert {v["id"]: v["state"] for v in res["vaults"]} == {ID_A: "locked", ID_B: "unlocked"}
    assert world.fake.locked(PWM_A) is True and world.fake.locked(PWM_B) is False
    assert world.ops() == [("u0", "state"), ("u1", "state"), ("u1", "unlock")]


def test_aside_vault_argument_limits_the_check_to_one_vault(world):
    world.two_vaults(locked=(True, False))
    svc = world.svc()
    res = finish(*run_tool(svc, {"target": "aside", "aside_vault": ID_B}))
    assert res["status"] == "already_unlocked"
    assert res["vaults"] == [{"id": ID_B, "profiles": ["example-profile-b"], "state": "unlocked"}]
    assert world.ops() == [("u1", "state")]


# --- test 6: the setting -----------------------------------------------------------------------------

def test_string_setting_with_two_vaults_is_for_the_u0_vault(world):
    world.two_vaults()
    world.keychain()
    world.settings["aside_password_keychain_item"] = "example-aside-password"
    svc = world.svc()
    t, box = run_tool(svc)
    from test_plugin import live_handle
    h = live_handle(svc)  # B is still locked: a link with B only
    assert [c["id"] for c in h.spec.aside["choices"]] == [ID_B] and h.spec.aside["selected"] == ID_B
    submit(svc, world.password_b, ID_B)
    res = finish(t, box)
    assert res["status"] == "unlocked" and res["via"] == "link"
    assert [x for x in world.ops() if x[1] == "unlock"] == [("u0", "unlock"), ("u1", "unlock")]


def test_table_setting_maps_vault_ids_to_items(world):
    world.two_vaults()
    world.keychain()
    world.keychain("example-aside-item-b", world.password_b)
    world.settings["aside_password_keychain_item"] = {ID_A: "example-aside-password",
                                                      ID_B: "example-aside-password-b"}
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "unlocked" and res["via"] == "keychain"
    assert {v["id"]: v["state"] for v in res["vaults"]} == {ID_A: "unlocked", ID_B: "unlocked"}
    assert svc.fake_slack.calls == []
    services = [c["argv"][2] for c in world.security.calls()]
    assert services == ["example-aside-item", "example-aside-item-b"]


def test_setting_naming_an_id_outside_the_allow_list_is_not_used(world, caplog):
    import logging
    caplog.set_level(logging.WARNING)
    world.one_vault()
    world.security.put("not-allowed-item", "example-aside-account", world.password_a)
    world.settings["aside_password_keychain_item"] = "not-allowed-item"
    svc = world.svc()
    t, box = run_tool(svc)
    submit(svc, world.password_a)
    res = finish(t, box)
    assert res["via"] == "link"
    assert world.security.calls() == []
    assert sum("aside_password_keychain_item" in r.getMessage() for r in caplog.records) == 1


def test_keychain_reads_only_allow_list_items(world):
    world.two_vaults()
    world.settings["aside_password_keychain_item"] = {ID_A: "example-aside-password", ID_B: "nope"}
    svc = world.svc()
    t, box = run_tool(svc)
    from test_plugin import live_handle
    h = live_handle(svc)
    assert len(h.spec.aside["choices"]) == 2
    svc.cancel_all()
    finish(t, box)
    allowed = {(i["service"], i["account"]) for i in ALLOW}
    for c in world.security.calls():
        argv = c["argv"]
        assert (argv[argv.index("-s") + 1], argv[argv.index("-a") + 1]) in allowed


# --- test 8: not usable ------------------------------------------------------------------------------

def test_no_aside_is_unavailable(world, monkeypatch, tmp_path):
    world.one_vault()
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_BIN", str(tmp_path / "no-aside"))
    res = finish(*run_tool(world.svc()))
    assert (res["status"], res["reason"]) == ("unavailable", "aside_not_found")


def test_app_not_running_is_unavailable(world):
    world.one_vault()
    world.fake.set_running(False)
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert (res["status"], res["reason"]) == ("unavailable", "aside_not_running")
    assert world.ops() == [] and svc.fake_slack.calls == []


def test_no_vault_account_is_unavailable(world):
    world.fake.add_profile(0, profile_id=UUID_A, profile_path="Default", label="example-profile-a", vault=None)
    res = finish(*run_tool(world.svc()))
    assert (res["status"], res["reason"]) == ("unavailable", "no_vault_account")


@pytest.mark.parametrize("bad", ["deadbeef", "XYZ", 12])
def test_unknown_aside_vault_is_failed(world, bad):
    world.one_vault()
    res = finish(*run_tool(world.svc(), {"target": "aside", "aside_vault": bad}))
    assert (res["status"], res["reason"]) == ("failed", "unknown_vault")
    assert world.ops() == []


def test_aside_vault_with_bitwarden_target_is_refused(world):
    from browser_credentials import vault_unlock
    res = finish(*run_tool(world.svc(), {"target": "bitwarden", "aside_vault": ID_A}))
    assert (res["status"], res["reason"]) == ("failed", "aside_vault_not_for_target")
    assert res["note"] == vault_unlock.ASIDE_VAULT_ARG_NOTE


def test_busy_when_another_aside_operation_holds_the_lock(world, hermes_root, monkeypatch):
    from pathlib import Path
    from browser_credentials import aside
    world.one_vault()
    monkeypatch.setattr(aside, "LOCK_WAIT_S", 0.3)
    with aside.exclusive(Path(str(hermes_root)) / "secure-input" / "aside.lock"):
        res = finish(*run_tool(world.svc()))
    assert (res["status"], res["reason"]) == ("unavailable", "busy")
    assert world.ops() == []


def test_unreadable_state_is_failed(world):
    world.one_vault()
    world.fake.set_mode(0, "unknown")
    res = finish(*run_tool(world.svc()))
    assert (res["status"], res["reason"]) == ("failed", "aside_state_unknown")
    assert res["vaults"][0]["state"] == "unknown"


# --- test 11: refused and expired --------------------------------------------------------------------

def test_user_rejects_the_page(world):
    from helpers.browser_client import BrowserClient
    from test_plugin import live_handle
    world.one_vault()
    svc = world.svc()
    t, box = run_tool(svc)
    h = live_handle(svc)
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200 and c.cancel().status_code == 200
    res = finish(t, box)
    assert res["status"] == "declined" and res["reason"] == "cancelled" and res["target"] == "aside"
    assert res["browser_credentials"] == {"request_id": h.request_id}
    assert world.ops() == [("u0", "state")]


def test_expired_link_is_declined_expired(world):
    from browser_credentials import plugin as plugin_mod
    world.one_vault()
    svc = world.svc(start=lambda spec, **kw: plugin_mod.start_request(spec, _test_ttls={"open": 1.0, "submit": 2.0},
                                                                      **kw))
    res = finish(*run_tool(svc))
    assert res["status"] == "declined" and res["reason"] == "expired"
    assert "만료" in svc.fake_slack.calls[-1][1]["text"]


# --- test 2: no real id anywhere but the page's open answer ------------------------------------------

def test_real_ids_and_email_stay_inside(world, hermes_root, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    world.two_vaults()
    svc = world.svc()
    t, box = run_tool(svc)
    h, c = submit(svc, world.password_a, ID_A)
    res = finish(t, box)
    assert res["status"] == "unlocked"
    from test_plugin import everything_sent
    sent = everything_sent(svc, [box["r"]])
    for where in (sent, caplog.text, audit_text(hermes_root)):
        for real in (PWM_A, PWM_B, UUID_A, UUID_B, "app-account:0", "app-account:1", "a@example.invalid",
                     "b@example.invalid"):
            assert real not in where, real
    assert "a@example.invalid" in json.dumps(c.opened)


def test_purpose_default_and_custom(world):
    from browser_credentials import vault_unlock
    from test_plugin import live_handle
    world.one_vault()
    svc = world.svc()
    t, box = run_tool(svc)
    h = live_handle(svc)
    assert h.spec.purpose == vault_unlock.ASIDE_DEFAULT_PURPOSE == "Aside 금고를 열어야 합니다"
    svc.cancel_all()
    finish(t, box)


def test_schema_and_description():
    from browser_credentials.vault_tools import UNLOCK_SCHEMA
    props = UNLOCK_SCHEMA["parameters"]["properties"]
    assert props["target"]["enum"] == ["keychain", "bitwarden", "aside"]
    assert props["aside_vault"]["type"] == "string"
    d = UNLOCK_SCHEMA["description"]
    for needle in ('"aside" (when the Aside vault is locked)', "one-time page", "never asked in chat",
                   "채팅으로 비밀번호를 묻지 말고"):
        assert needle in d, needle


# --- test 10: the two commands -----------------------------------------------------------------------

@pytest.mark.parametrize("action,target", [("bitwarden-unlock", "bitwarden"), ("aside-unlock", "aside")])
def test_commands_take_purpose_only(action, target):
    from browser_credentials.command import CommandError, parse_command
    cmd = parse_command(action)
    assert (cmd.action, cmd.target, cmd.purpose) == (action, target, "")
    cmd = parse_command(f'{action} --purpose "예시 사이트 로그인 전에 엽니다"')
    assert cmd.purpose == "예시 사이트 로그인 전에 엽니다" and cmd.profile is None
    for bad in (f"{action} --profile worker", f"{action} --label x", f"{action} --overwrite", f"{action} extra",
                f"{action} --purpose", f'{action} --purpose ""'):
        with pytest.raises(CommandError) as exc:
            parse_command(bad)
        assert action in str(exc.value) or "--purpose" in str(exc.value)


def test_usage_and_unknown_subcommand_name_both_commands():
    from browser_credentials.command import USAGE, CommandError, parse_command
    assert "/browser-credentials bitwarden-unlock [--purpose" in USAGE and "/browser-credentials aside-unlock [--purpose" in USAGE
    with pytest.raises(CommandError) as exc:
        parse_command("nope")
    assert "bitwarden-unlock" in exc.value.reason and "aside-unlock" in exc.value.reason


def _wait_posts(svc, n, timeout=30.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end and len(svc.ctx.posts) < n:
        time.sleep(0.05)
    return list(svc.ctx.posts)


def test_aside_unlock_command_answers_at_once_and_reports_the_tool_note(world):
    from browser_credentials import vault_unlock
    from browser_credentials.plugin import VAULT_COMMAND_STARTED_TEXT
    world.one_vault(locked=False)
    svc = world.svc(slack=False)
    text = svc.command("aside-unlock", platform="slack", session_key="s1")
    assert text == VAULT_COMMAND_STARTED_TEXT.format(name="Aside 금고 잠금 해제")
    posts = _wait_posts(svc, 1)
    assert posts == [f"Aside 금고 잠금 해제 결과: {vault_unlock.ASIDE_ALREADY_UNLOCKED_NOTE}"]


def test_aside_unlock_command_link_is_a_user_request(world):
    from test_plugin import live_handle
    world.one_vault()
    svc = world.svc()
    svc.command('aside-unlock --purpose "예시 사이트 로그인 전에 엽니다"', platform="slack", session_key="s1")
    h = live_handle(svc)
    assert h.spec.requester["type"] == "user" and h.spec.purpose == "예시 사이트 로그인 전에 엽니다"
    submit(svc, world.password_a)
    posts = _wait_posts(svc, 1)
    from browser_credentials import vault_unlock
    assert posts[-1] == f"Aside 금고 잠금 해제 결과: {vault_unlock.ASIDE_UNLOCKED_NOTE}"
    assert world.password_a not in json.dumps(posts)


def test_bitwarden_unlock_command_unlock_is_seen_by_the_agent_thread(env, tmp_path, monkeypatch):  # noqa: F811
    """docs/protocol.md 11.6: the command's thread unlocks; the session token is process memory keyed by the
    profile, so the agent's later browser_vault call (another thread) finds it open, owned by the session."""
    import threading
    import tools.browser_vault_tool  # noqa: F401
    from agent.vault_backends import unlock
    from helpers.fake_bw import make_fake_bw
    from test_plugin import live_handle
    from helpers.browser_client import BrowserClient
    password = _secret("MASTER-")
    fake = make_fake_bw(tmp_path / "bwbin", tmp_path / "bwdata", password=password, initial="locked")
    monkeypatch.setenv("PATH", f"{fake.folder}:/usr/bin:/bin")
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(fake.appdata))
    svc = env(slack=False)
    unlock.set_current_session_id("session-cmd-1")
    try:
        svc.command("bitwarden-unlock", platform="slack", session_key="s1")
    finally:
        unlock.set_current_session_id(None)
    h = live_handle(svc)
    assert h.spec.kind == "bitwarden_unlock" and h.spec.requester["type"] == "user"
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    assert c.submit({"kind": "bitwarden_unlock", "password": password}).status_code == 200
    from browser_credentials import vault_unlock
    posts = _wait_posts(svc, 2)
    assert posts[-1] == f"Bitwarden 금고 잠금 해제 결과: {vault_unlock.UNLOCKED_NOTE}"
    seen = {}
    t = threading.Thread(target=lambda: seen.setdefault("open", unlock.is_unlocked("bitwarden")))
    t.start()
    t.join(5)
    try:
        assert seen["open"] is True
        unlock.release_session("session-cmd-1")  # the conversation's session ends: its unlock goes
        assert unlock.is_unlocked("bitwarden") is False
    finally:
        unlock.lock("bitwarden")
    assert password not in json.dumps(posts)


# --- test 11: docs/protocol.md carries the words of the code -----------------------------------------

def test_protocol_doc_aside_constants_spec_submit_and_audit():
    from browser_credentials import config
    from test_protocol_doc import section
    s11 = section("### 1.1")
    assert str(config.DELIVERED_KINDS).replace("'", '"') in s11
    assert "`ASIDE_PASSWORD_MAX_CHARS` | `1024`" in s11 and "`aside_unlock` 370초" in s11
    assert "`aside_unlock`의 `password`" in section("### 1.3") and "`aside_unlock`의 `aside_vault`" in section("### 1.3")
    assert "`aside_password_keychain_item`" in section("### 1.4")
    spec = section("## 2.")
    assert "**`aside_unlock`.**" in spec
    part = spec.split("**`aside_unlock`.**")[1].split("###")[0]
    for needle in ('"choices"', '"selected"', "sha256", "pwmAccountId", "repr=False", 'SpecError("aside"'):
        assert needle in part, needle
    assert '{"kind": "aside_unlock", "password": "...", "aside_vault": "<금고 식별자>"}' in section("## 4.")
    assert "`target.aside`" in section("### 3.1")
    assert '`{"type": "aside"}`' in section("## 12.") and "`aside` 일곱이다" in section("### 3.2")
    assert "`vault`, `aside_vault`, `keychain`, `browser_page`" in section("### 3.2")  # the login's Aside vault


def test_protocol_doc_aside_tool_and_commands():
    from browser_credentials import aside as aside_mod
    from test_protocol_doc import section
    s = section("### 11.9")
    for status in ("unlocked", "already_unlocked", "declined", "unlock_failed", "unavailable", "failed"):
        assert f"| `{status}` |" in s, status
    for reason in ("aside_not_found", "aside_not_running", "no_vault_account", "busy", "unknown_vault",
                   "aside_state_unknown", "aside_rejected", "expired", "cancelled", "start_failed"):
        assert f"`{reason}`" in s, reason
    for name in ("BROWSER_CREDENTIALS_ASIDE_BIN", "BROWSER_CREDENTIALS_ASIDE_HOME", "BROWSER_CREDENTIALS_ASIDE_CACHE_DIR",
                 "BROWSER_CREDENTIALS_ASIDE_SUPPORT_DIR", "Unlock password", "Enter account password", "Search items",
                 "Cache/Cache_Data", "/trpc/passwordManager.", "autocomplete=off", "aside.lock", '"via"',
                 "ensure_unlocked"):
        assert name in s, name
    assert f"{int(aside_mod.STATEMENT_TIMEOUT_S)}초" in s and f"{int(aside_mod.LOCK_WAIT_S)}초" in s
    assert "`aside_vault_not_for_target`" in section("### 11.8")
    s116 = section("### 11.6")
    for needle in ("/browser-credentials bitwarden-unlock [--purpose", "/browser-credentials aside-unlock [--purpose",
                   "contextvars.copy_context()", "release_session", "_IDLE_TTL_S"):
        assert needle in s116, needle


def test_protocol_doc_aside_fixed_sentences_are_the_code_constants():
    from browser_credentials import notify
    from browser_credentials import plugin as p
    from browser_credentials import vault_unlock as v
    from test_protocol_doc import section
    s13 = section("## 13.")
    for text in (v.UNKNOWN_TARGET_NOTE, v.ASIDE_DEFAULT_PURPOSE, v.ASIDE_UNLOCKED_NOTE, v.ASIDE_ALREADY_UNLOCKED_NOTE,
                 v.ASIDE_NOT_FOUND_NOTE, v.ASIDE_NOT_RUNNING_NOTE, v.NO_VAULT_ACCOUNT_NOTE, v.ASIDE_BUSY_NOTE,
                 v.UNKNOWN_VAULT_NOTE, v.ASIDE_VAULT_ARG_NOTE, v.ASIDE_REJECTED_NOTE, v.ASIDE_STATE_UNKNOWN_NOTE,
                 notify.ASIDE_STORE_LINE, notify.ASIDE_DELIVERED_TEXT, p.VAULT_COMMAND_STARTED_TEXT,
                 p.VAULT_COMMAND_RESULT_TEXT, p.VAULT_COMMAND_FAILED_NOTE):
        assert text in s13, text


def test_protocol_doc_screen_row_for_aside_unlock():
    from test_protocol_doc import section
    screen = section("## 화면이 보여 줄 것")
    row = next(ln for ln in screen.splitlines() if ln.startswith("| `aside_unlock`"))
    for needle in ("제목", "목적", "비밀번호 칸 하나", "금고 계정", "aside_vault", "보내기", "요청 거절", "저장하지 않"):
        assert needle in row, needle


def test_protocol_doc_readme_facts_for_aside_and_commands():
    from test_protocol_doc import section
    readme = section("## README에 들어갈 사실")
    part = readme.split("Aside 금고 잠금 해제(11.9절")[1]
    for needle in ('target="aside"', "aside_password_keychain_item", "keychain_items",
                   "hermes config set plugins.entries.browser-credentials.settings.aside_password_keychain_item",
                   "Aside 앱을 띄우지 않는다", "Cache_Data", "!browser-credentials aside-unlock",
                   "!browser-credentials bitwarden-unlock", "30분"):
        assert needle in part, needle
