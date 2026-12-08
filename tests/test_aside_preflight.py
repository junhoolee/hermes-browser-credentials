"""Requirement 7-1 to 7-6: a login request that starts with the Aside vault turned on reads the lock state of the
vault accounts it may save to before any link is made (and opens a locked one once with the allow-list keychain
value); with no open account it makes no link. The check tool shows each account's state without opening it.

The fake Aside (tests/helpers/fake_aside.py) and a fake ``security`` (tests/helpers/fake_bw.py); no server is
started (a stand-in ``start`` records what it would start). Every value is a fake made per test.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time

import pytest

from helpers.fake_aside import make_fake_aside
from helpers.fake_bw import make_fake_security
from browser_credentials import aside, vault_unlock
from browser_credentials.launcher import Outcome
from browser_credentials.plugin import BrowserCredentials
from test_plugin import FakeCtx

PWM_A, PWM_B = "example-pwm-account-a-0001", "example-pwm-account-b-0002"
ID_A = hashlib.sha256(PWM_A.encode()).hexdigest()[:8]
ID_B = hashlib.sha256(PWM_B.encode()).hexdigest()[:8]
EMAILS = ("vault-a@example.invalid", "vault-b@example.invalid")
ORIGIN = "https://admin.example.invalid"
LOGIN = {"kind": "login", "purpose": "관리 화면 로그인", "label": "admin", "origin": ORIGIN}
ALLOW = [{"id": "example-aside-pw", "service": "example-aside-item", "account": "example-aside-item",
          "label": "Aside 비밀번호", "used_by": "Aside 금고 잠금 해제"}]


class DoneHandle:
    """What ``start`` gives back: a request that ends at once (no server)."""

    def __init__(self, spec):
        self.spec, self.url, self.request_id = spec, "https://box.example.invalid:10000/tok/", "r" * 32
        self.attempts = []

    def wait(self, timeout=None, heartbeat=None):
        return Outcome("cancelled", {"reason": "parent_gone"})

    def cancel(self, *a, **kw):
        return self.wait()


class Notifier:
    def __init__(self):
        self.cards, self.updates = [], []

    def post_link(self, card):
        self.cards.append(card)
        return "ref"

    def update(self, ref, text):
        self.updates.append(text)

    def update_link(self, ref, card, line):
        self.updates.append(line)


class World:
    def __init__(self, tmp_path, monkeypatch, hermes_root):
        self.fake = make_fake_aside(tmp_path / "aside")
        for k, v in self.fake.env().items():
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(aside, "CACHE_SETTLE_S", 0.0)
        self.security = make_fake_security(tmp_path / "secbin")
        monkeypatch.setattr(vault_unlock, "SECURITY_PATH", str(self.security.bin))
        self.pw_a, self.pw_b = "ASIDE-A-" + os.urandom(12).hex(), "ASIDE-B-" + os.urandom(12).hex()
        self.root = hermes_root
        self.settings = {"keychain_items": ALLOW, "enabled_stores": ["aside_vault"]}
        self.started, self.note = [], Notifier()

    def vaults(self, a_locked=False, b_locked=None):
        self.fake.add_profile(0, profile_id="example-profile-id-0", profile_path="Default",
                              label="example-profile-a", vault=PWM_A, email=EMAILS[0], locked=a_locked,
                              password=self.pw_a)
        if b_locked is not None:
            self.fake.add_profile(1, profile_id="example-profile-id-1", profile_path="Profile 1",
                                  label="example-profile-b", vault=PWM_B, email=EMAILS[1], locked=b_locked,
                                  password=self.pw_b)

    def keychain(self, vault_id=ID_A, value=None):
        self.settings["aside_password_keychain_item"] = {vault_id: "example-aside-pw"}
        self.security.put("example-aside-item", "example-aside-item", value or self.pw_a)

    def svc(self):
        values = self.settings

        def start(spec, **kw):
            self.started.append(spec)
            return DoneHandle(spec)

        return BrowserCredentials(FakeCtx(), start=start, notifier_factory=lambda c: self.note,
                           hermes_root=lambda: str(self.root), settings=lambda k, d: values.get(k, d),
                           check_store=lambda home, req: {"preflight": {s: {"available": True, "reason": None,
                                                                            "exists": None} for s in req["stores"]},
                                                          "stores": {}, "done": None, "timed_out": False})

    def ops(self):
        return [c["op"] for c in self.fake.repl_calls()]

    def everything(self, *results):
        return json.dumps([results, [vars(c) for c in self.note.cards], self.note.updates, self.fake.log_text()],
                          ensure_ascii=False, default=str)


@pytest.fixture
def world(tmp_path, monkeypatch, hermes_root):
    return World(tmp_path, monkeypatch, hermes_root)


def request(w, entry, args=None):
    svc = w.svc()
    if entry == "tool":
        return json.loads(svc.tool_request(dict(LOGIN, **(args or {}))))
    return svc.command(f"login {ORIGIN}", platform="slack")


def refused(w, out, entry, code, needle):
    assert w.started == [] and w.note.cards == [] and w.note.updates == []  # no server, no Serve, no message
    if entry == "tool":
        assert out["success"] is False and out["error_code"] == code and out["request_id"] is None
        assert needle in out["note"], out["note"]
    else:
        assert needle in out, out


# --- 7-1 to 7-3: the five vault states and Aside busy, from the agent tool and from the command ----------------------

@pytest.mark.parametrize("entry", ["tool", "command"])
def test_open_vault_makes_the_link(world, entry):
    world.vaults(a_locked=False)
    request(world, entry)
    assert len(world.started) == 1 and world.ops() == ["state"]
    assert [c["id"] for c in world.started[0].aside["choices"]] == [ID_A]


@pytest.mark.parametrize("entry", ["tool", "command"])
def test_locked_vault_the_keychain_value_opens_makes_the_link(world, entry):
    world.vaults(a_locked=True)
    world.keychain()
    out = request(world, entry)
    assert len(world.started) == 1 and world.ops() == ["state", "unlock"]
    assert world.fake.locked(PWM_A) is False
    assert world.pw_a not in world.everything(out)


@pytest.mark.parametrize("entry, needle", [("tool", "`browser_credentials_unlock`"), ("command", "aside-unlock")])
def test_locked_vault_without_a_keychain_value_makes_no_link(world, entry, needle):
    world.vaults(a_locked=True)
    out = request(world, entry)
    refused(world, out, entry, "aside_vault_locked", needle)
    assert world.ops() == ["state"]
    if entry == "tool":
        assert out["aside_vaults"] == [{"id": ID_A, "state": "locked"}]
        assert EMAILS[0] not in json.dumps(out) and PWM_A not in json.dumps(out)


@pytest.mark.parametrize("entry", ["tool", "command"])
def test_unreadable_state_makes_no_link(world, entry):
    world.vaults(a_locked=False)
    world.fake.set_mode(0, "unknown")
    out = request(world, entry)
    refused(world, out, entry, "aside_vault_state_unknown", "상태를 읽지 못")


@pytest.mark.parametrize("entry", ["tool", "command"])
def test_aside_not_running_makes_no_link_and_opens_no_vault_screen(world, entry):
    world.vaults(a_locked=False)
    world.fake.set_running(False)
    out = request(world, entry)
    refused(world, out, entry, "aside_not_running", "Aside 앱")
    assert world.ops() == []


@pytest.mark.parametrize("entry", ["tool", "command"])
def test_aside_busy_makes_no_link(world, entry, monkeypatch):
    world.vaults(a_locked=False)
    monkeypatch.setattr(aside, "LOCK_WAIT_S", 0.3)
    lock = world.root / "secure-input" / "aside.lock"
    held, done = threading.Event(), threading.Event()

    def hold():
        with aside.exclusive(lock):
            held.set()
            done.wait(10)

    t = threading.Thread(target=hold, daemon=True)
    t.start()
    held.wait(5)
    try:
        out = request(world, entry)
    finally:
        done.set()
        t.join(5)
    refused(world, out, entry, "aside_busy", "다른 Aside 금고 작업")


# --- 7-4: two vault accounts ---------------------------------------------------------------------------------------

def test_two_accounts_one_locked_keeps_only_the_open_one_and_says_how_many_were_left_out(world):
    world.vaults(a_locked=True, b_locked=False)
    out = request(world, "tool")
    (spec,) = world.started
    assert [c["id"] for c in spec.aside["choices"]] == [ID_B] and spec.aside["selected"] == ID_B
    assert out["aside_excluded"] == 1
    (card,) = world.note.cards
    assert card.aside_excluded == 1
    from browser_credentials.notify import fallback_text
    assert "열려 있지 않은 Aside 금고 1개는 고를 수 없습니다" in fallback_text(card)


def test_an_account_whose_state_cannot_be_read_is_left_out_without_being_called_locked(world):
    """Review round 1 (optional item): the left-out line must be true for an unreadable account too. Saying
    "locked" sends the person to open a vault, which does not help when the state could not be read."""
    world.vaults(a_locked=False, b_locked=False)
    world.fake.set_mode(0, "unknown")
    out = request(world, "tool")
    (spec,) = world.started
    assert [c["id"] for c in spec.aside["choices"]] == [ID_B]
    assert out["aside_excluded"] == 1
    from browser_credentials.notify import fallback_text
    text = fallback_text(world.note.cards[0])
    assert "열려 있지 않은 Aside 금고 1개는 고를 수 없습니다" in text
    assert "잠긴" not in text


def test_a_named_account_that_is_locked_makes_no_link(world):
    world.vaults(a_locked=True, b_locked=False)
    out = request(world, "tool", {"aside_vault": ID_A})
    refused(world, out, "tool", "aside_vault_locked", "`browser_credentials_unlock`")
    assert out["aside_vaults"] == [{"id": ID_A, "state": "locked"}]


# --- 7-6: the Aside row offered but off: no vault screen before the link ------------------------------------------

@pytest.mark.parametrize("entry", ["tool", "command"])
def test_aside_row_off_reads_no_vault_screen_before_the_link(world, entry):
    world.vaults(a_locked=True)
    world.settings.pop("enabled_stores")
    request(world, entry)
    assert len(world.started) == 1 and world.ops() == []
    assert [r["store"] for r in world.started[0].stores if r["selected"]] == ["hermes_vault"]


def test_agent_turning_the_aside_row_on_reads_the_state(world):
    world.vaults(a_locked=False)
    world.settings.pop("enabled_stores")
    request(world, "tool", {"stores": [{"store": "aside_vault"}]})
    assert len(world.started) == 1 and world.ops() == ["state"]


# --- 7-5: the check tool shows each account's state, reading only --------------------------------------------------

def test_check_tool_shows_the_three_states_without_opening(world):
    world.vaults(a_locked=True, b_locked=False)
    world.fake.add_profile(2, profile_id="example-profile-id-2", profile_path="Profile 2", label="example-profile-c",
                           vault="example-pwm-account-c-0003", email="vault-c@example.invalid", locked=False,
                           password="x")
    world.fake.set_mode(2, "unknown")
    world.keychain()  # a keychain value is there, and still nothing is opened
    out = json.loads(world.svc().tool_check({"kind": "login", "origin": ORIGIN}))
    states = {v["id"]: v["state"] for v in out["aside_vault"]["vaults"]}
    id_c = hashlib.sha256(b"example-pwm-account-c-0003").hexdigest()[:8]
    assert states == {ID_A: "locked", ID_B: "unlocked", id_c: "unknown"}
    assert "unlock" not in world.ops() and world.fake.locked(PWM_A) is True
    assert world.security.calls() == []  # the keychain value is never read


def test_check_tool_reads_no_state_while_the_aside_row_is_off(world):
    world.vaults(a_locked=True)
    world.settings.pop("enabled_stores")
    out = json.loads(world.svc().tool_check({"kind": "login", "origin": ORIGIN}))
    assert [v["state"] for v in out["aside_vault"]["vaults"]] == [None]
    assert world.ops() == []


# --- cost: one state read per account, nothing more ----------------------------------------------------------------

@pytest.mark.parametrize("two", [False, True])
def test_the_check_costs_one_state_read_per_account(world, two):
    world.vaults(a_locked=False, b_locked=False if two else None)
    from browser_credentials import aside_precheck
    svc = world.svc()
    spec, _note, _info = svc._spec_from_args(dict(LOGIN), purpose=LOGIN["purpose"], label=LOGIN["label"],
                                             request=True)
    n = 2 if two else 1
    known = aside.list_vaults()
    t0 = time.monotonic()
    for v in known:  # the floor: one plain state read per account
        aside.check_state(v, lock_path=aside_precheck.lock_path(spec))
    single = time.monotonic() - t0
    before = len(world.ops())
    t0 = time.monotonic()
    got = aside_precheck.check(spec)
    took = time.monotonic() - t0
    assert got.spec is not None and world.ops()[before:] == ["state"] * n
    print(f"MEASURE accounts={n} check_s={took:.3f} plain_reads_s={single:.3f}")
    assert took < single * 1.5 + 0.5  # the check adds no vault-screen work beyond the reads


# --- 7-10: the keychain value goes only to aside repl's standard input ---------------------------------------------

def test_the_vault_password_is_in_no_argument_result_message_or_log(world, hermes_root):
    world.vaults(a_locked=True)
    world.keychain()
    out = request(world, "tool")
    text = world.everything(out)
    assert world.pw_a not in text
    for c in world.fake.calls():
        assert world.pw_a not in json.dumps(c["argv"])
    logs = [p.read_text() for p in hermes_root.rglob("*.jsonl")] + [p.read_text() for p in hermes_root.rglob("*.log")]
    assert all(world.pw_a not in t for t in logs)
    # Files the check could leave: the profile folder and the fake Aside's folder (call log, state, caches). The
    # fake ``security`` folder holds the value on purpose (it is the keychain) and is not scanned.
    for root in (hermes_root, world.fake.folder):
        for p in root.rglob("*"):
            if p.is_file():
                assert world.pw_a.encode() not in p.read_bytes(), p.name
