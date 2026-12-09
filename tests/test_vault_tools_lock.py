"""``browser_credentials_lock``: lock this session's profile keychain file or Hermes' Bitwarden session.

Keychain tests use the real ``/usr/bin/security`` on throwaway files named ``hermes-browser-credentials-test-*``
in ``tmp_path`` (macOS only), deleted at the end. A value is read back only through the Security framework with
user interaction switched off in a child process, so a locked file never shows a dialog. Bitwarden tests use a fake
``bw`` (``helpers.fake_bw``) first on ``PATH`` and Hermes' real token store
(``agent.vault_backends.unlock``). Passwords, values and session tokens are fake.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pwd
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import yaml

from helpers.fake_bw import make_fake_bw
from browser_credentials import plugin as plugin_mod
from browser_credentials import vault_tools, vault_unlock
from browser_credentials.stores import keychain_file as kf
from browser_credentials.stores import keychain_ops
from test_plugin import env, everything_sent  # noqa: F401  (fixture reuse)
from test_rename_compat import RecordingCtx

REPO = Path(__file__).resolve().parent.parent
SECURITY = "/usr/bin/security"
ITEM_SVC = "hermes-secure-input.browser-credentials-test-item"
ITEM_ACCT = "hermes-secure-input"
on_mac = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                            reason="the real macOS security tool only")

LOCK_DESCRIPTION = (
    "Lock one credential store: target \"keychain\" locks this session's profile keychain hermes-<profile>; target "
    "\"bitwarden\" drops Hermes' Bitwarden session and runs bw lock. Call it only when the user asks to lock. After "
    "locking, commands and logins that read from that store fail until browser_credentials_unlock is called again. "
    "The result reads the state again after locking (state_after) and never carries a value. target \"aside\" "
    "locks ONE Aside vault (aside_vault: its 8-character id from browser_credentials_inventory or an unlock "
    "result; required when this Mac has more than one) through the extension's own lock message, never Lock-all; "
    "a locked Aside vault stops scheduled jobs that use its autofill until it is opened again. "
    "사용자가 잠그라고 할 때만 쓴다. 결과에는 값이 없다."
)

# A value read that can never show a dialog: user interaction is off in this child process only.
READ_CHILD = r"""
import ctypes, hashlib, json, os, sys
path, svc, acct = sys.argv[1:4]
sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
sec.SecKeychainSetUserInteractionAllowed.argtypes = [ctypes.c_bool]
sec.SecKeychainOpen.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
sec.SecKeychainFindGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32,
                                               ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32),
                                               ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
sec.SecKeychainFindGenericPassword.restype = ctypes.c_int32
sec.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
if sec.SecKeychainSetUserInteractionAllowed(False) != 0:
    print(json.dumps({"err": "interaction"})); sys.exit(0)
ref = ctypes.c_void_p()
if sec.SecKeychainOpen(os.fsencode(path), ctypes.byref(ref)) != 0:
    print(json.dumps({"err": "open"})); sys.exit(0)
n, data = ctypes.c_uint32(), ctypes.c_void_p()
s, a = svc.encode(), acct.encode()
err = sec.SecKeychainFindGenericPassword(ref, len(s), s, len(a), a, ctypes.byref(n), ctypes.byref(data), None)
out = {"err": err}
if err == 0:
    out["sha"] = hashlib.sha256(ctypes.string_at(data, n.value)).hexdigest()
    sec.SecKeychainItemFreeContent(None, data)
print(json.dumps(out))
"""

WRAPPER = """#!/bin/sh
printf '%s\\n' "$*" >> {log}
exec {security} "$@"
"""


def _sec(*argv):
    return subprocess.run([SECURITY, *argv], capture_output=True, timeout=10)


def _search_list() -> bytes:
    e = dict(os.environ, HOME=pwd.getpwuid(os.getuid()).pw_dir)
    return subprocess.run([SECURITY, "list-keychains", "-d", "user"], capture_output=True, timeout=10, env=e).stdout


def audit_lines(hermes_root) -> list[dict]:
    out = []
    for p in sorted(hermes_root.rglob("secure-input.jsonl")):
        out += [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
    return out


def audit_text(hermes_root) -> str:
    return "".join(p.read_text() for p in hermes_root.rglob("secure-input.jsonl"))


# --- the schema ----------------------------------------------------------------------------------------------

def test_lock_schema_is_the_contract():
    assert vault_tools.LOCK_DESCRIPTION == LOCK_DESCRIPTION
    schema = vault_tools.LOCK_SCHEMA
    assert schema == {"name": "browser_credentials_lock", "description": LOCK_DESCRIPTION,
                      "parameters": {"type": "object", "properties": {"target": {
                          "type": "string", "enum": ["keychain", "bitwarden", "aside"],
                          "description": "What to lock: this session's profile keychain, the Bitwarden vault, or one "
                                         "Aside vault."},
                          "aside_vault": {"type": "string", "description": "target=\"aside\" only: the 8-character "
                                                                         "id of the one Aside vault to lock."}},
                          "required": ["target"]}}
    assert vault_tools.BW_LOCK_TIMEOUT_S == 30.0


# --- keychain: real security on throwaway files ----------------------------------------------------------------

class RealKeychains:
    def __init__(self, tmp_path: Path, hermes_root: Path):
        self.kc_dir = tmp_path / "Keychains"
        self.kc_dir.mkdir()
        self.hermes_root = hermes_root
        self.log = tmp_path / "security-calls.txt"
        self.wrapper = tmp_path / "security-wrapper"
        self.wrapper.write_text(WRAPPER.format(log=str(self.log), security=SECURITY))
        self.wrapper.chmod(0o700)
        self.child = tmp_path / "read_child.py"
        self.child.write_text(READ_CHILD)
        self.made: list[Path] = []
        self.values: dict = {}

    def home(self, profile: str) -> Path:
        h = self.hermes_root / "profiles" / profile
        h.mkdir(parents=True, exist_ok=True)
        return h

    def path(self, profile: str) -> Path:
        return kf.path_for(profile, keychain_dir=str(self.kc_dir))

    def make(self) -> str:
        profile = f"browser-credentials-test-{uuid.uuid4().hex[:8]}"
        got = kf.ensure(profile, self.home(profile), 300, create=True, security_path=SECURITY,
                        keychain_dir=str(self.kc_dir))
        assert got["created"] is True and got["locked"] is False, got
        path = self.path(profile)
        assert path.name.startswith("hermes-browser-credentials-test-")
        self.made.append(path)
        value = "fake-value-" + os.urandom(8).hex()
        r = _sec("add-generic-password", "-A", "-s", ITEM_SVC, "-a", ITEM_ACCT, "-w", value, str(path))
        assert r.returncode == 0, r.stderr
        self.values[profile] = value
        return profile

    def check_store(self, home, request):
        line = keychain_ops.inspect({"profile": request["profile"], "home": str(home),
                                     "lock_after_seconds": request.get("keychain_lock_after_seconds"),
                                     "report_lock_after": request.get("kind") == "keychain_unlock"},
                                    security_path=SECURITY, keychain_dir=str(self.kc_dir))
        return {"keychain_file": line}

    def read(self, profile: str) -> dict:
        proc = subprocess.run([sys.executable, str(self.child), str(self.path(profile)), ITEM_SVC, ITEM_ACCT],
                              capture_output=True, text=True, timeout=20)
        return json.loads(proc.stdout)

    def read_ok(self, profile: str) -> bool:
        got = self.read(profile)
        return got["err"] == 0 and got["sha"] == hashlib.sha256(self.values[profile].encode()).hexdigest()

    def state(self, profile: str):
        return kf.framework_lock_state(str(self.path(profile)))

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def real(tmp_path, hermes_root, monkeypatch):
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)  # security as measured (docs/protocol.md 14)
    before = _search_list()
    world = RealKeychains(tmp_path, hermes_root)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(world.kc_dir))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(world.wrapper))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", kf.framework_lock_state)  # conftest's default says "missing"
    try:
        yield world
    finally:
        for path in world.made:
            if path.exists():
                _sec("delete-keychain", str(path))
            assert not path.exists()
        assert _search_list() == before


def lock_tool(svc, target, **more):
    return json.loads(vault_tools.tool_lock(svc, {"target": target, **more}))


@on_mac
def test_lock_keychain_then_read_fails(real, env):  # noqa: F811
    p = real.make()
    assert kf.lock(p, security_path=SECURITY, keychain_dir=str(real.kc_dir))["ok"] is True
    assert real.state(p) == "locked"
    svc = env(profile=p, check_store=real.check_store)
    opened = json.loads(vault_tools.tool_unlock(svc, {"target": "keychain"}))
    assert opened["status"] == "unlocked" and opened["target"] == "keychain"
    assert real.state(p) == "unlocked" and real.read_ok(p)
    res = lock_tool(svc, "keychain")
    assert res == {"success": True, "target": "keychain", "status": "locked", "reason": None,
                   "state_after": "locked", "note": res["note"], "keychain_file": f"hermes-{p}",
                   "browser_credentials": {"request_id": None}}
    assert f"hermes-{p}" in res["note"] and "browser_credentials_unlock" in res["note"]
    assert real.state(p) == "locked"
    got = real.read(p)
    assert got["err"] != 0 and "sha" not in got
    assert real.calls().count(f"lock-keychain {real.path(p)}") == 1
    assert real.values[p] not in json.dumps(res)


@on_mac
def test_lock_keychain_already_locked(real, env):  # noqa: F811
    p = real.make()
    assert kf.lock(p, security_path=SECURITY, keychain_dir=str(real.kc_dir))["ok"] is True
    svc = env(profile=p, check_store=real.check_store)
    res = lock_tool(svc, "keychain")
    assert res["success"] is True and res["status"] == "already_locked" and res["reason"] is None
    assert res["state_after"] == "locked" and res["keychain_file"] == f"hermes-{p}"
    assert real.calls() == []  # no security call at all: nothing was opened or locked again
    assert real.state(p) == "locked"


@on_mac
def test_lock_keychain_other_profile_untouched(real, env):  # noqa: F811
    p, q = real.make(), real.make()
    assert real.state(p) == "unlocked" and real.state(q) == "unlocked"
    svc = env(profile=p, check_store=real.check_store)
    res = lock_tool(svc, "keychain")
    assert res["status"] == "locked" and res["keychain_file"] == f"hermes-{p}"
    assert real.state(p) == "locked"
    assert real.state(q) == "unlocked" and real.read_ok(q)
    assert real.calls() == [f"lock-keychain {real.path(p)}"]


def test_lock_keychain_without_a_file_says_no_keychain(env, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(tmp_path / "empty"))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", lambda path: pytest.fail("no probe without a file"))
    res = lock_tool(env(), "keychain")
    assert res["success"] is False and res["status"] == "no_keychain" and res["state_after"] == "unknown"
    assert res["keychain_file"] == "hermes-default"


def test_lock_keychain_still_open_after_lock_fails(env, tmp_path, monkeypatch):  # noqa: F811
    kc = tmp_path / "kc"
    kc.mkdir()
    (kc / "hermes-default.keychain-db").write_bytes(b"")
    fake = tmp_path / "security"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o700)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(kc))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(fake))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", lambda path: "unlocked")
    res = lock_tool(env(), "keychain")
    assert res["success"] is False and res["status"] == "failed" and res["reason"] == "still_unlocked"
    assert res["state_after"] == "unlocked"


# --- bitwarden: fake bw, Hermes' real token store -------------------------------------------------------------

def _token() -> str:
    return "FAKE-SESSION-TOKEN-" + os.urandom(12).hex()


def _hold(token: str) -> None:
    from agent.vault_backends import unlock
    assert unlock.store_session_token("bitwarden", token, unlock.begin_unlock("bitwarden")) is True
    assert unlock.is_unlocked("bitwarden")


@pytest.fixture
def bwl(tmp_path, monkeypatch):
    from agent.vault_backends import unlock

    def make(on_path=True, **kw):
        kw.setdefault("initial", "unlocked")
        fake = make_fake_bw(tmp_path / "bwbin", tmp_path / "bwdata", **kw)
        monkeypatch.setenv("PATH", f"{fake.folder}:/usr/bin:/bin" if on_path else "/usr/bin:/bin")
        monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(fake.appdata))
        return fake

    unlock.lock("bitwarden")
    yield make
    unlock.lock("bitwarden")


def test_lock_bitwarden_drops_core_token_and_runs_bw_lock(bwl, env, caplog):  # noqa: F811
    from agent.vault_backends import unlock
    caplog.set_level(logging.DEBUG)
    fake = bwl()
    token = _token()
    _hold(token)
    res = lock_tool(env(), "bitwarden")
    assert res == {"success": True, "target": "bitwarden", "status": "locked", "reason": None,
                   "state_after": "locked", "cli_status": "locked", "note": vault_tools.BITWARDEN_LOCKED_NOTE,
                   "browser_credentials": {"request_id": None}}
    assert unlock.is_unlocked("bitwarden") is False
    locks = [c for c in fake.calls() if c["argv"] and c["argv"][0] == "lock"]
    assert len(locks) == 1 and locks[0]["argv"] == ["lock", "--nointeraction"]
    assert "BW_SESSION" not in locks[0]["env"] and "BITWARDENCLI_APPDATA_DIR" in locks[0]["env"]
    assert fake.state() == "locked"
    for where in (json.dumps(res), fake.log_text(), caplog.text):
        assert token not in where


def test_lock_bitwarden_then_list_is_empty(bwl, env):  # noqa: F811
    fake = bwl()
    _hold(_token())
    assert lock_tool(env(), "bitwarden")["status"] == "locked"
    backend = vault_unlock._core_bitwarden()
    assert backend is not None
    assert backend.list_items() == []
    assert "list" not in fake.commands()


def test_lock_bitwarden_without_bw_still_drops_token(bwl, env):  # noqa: F811
    from agent.vault_backends import unlock
    bwl(on_path=False)
    _hold(_token())
    res = lock_tool(env(), "bitwarden")
    assert res["success"] is True and res["status"] == "locked" and res["reason"] == "bw_not_found"
    assert res["state_after"] == "locked" and res["cli_status"] is None
    assert unlock.is_unlocked("bitwarden") is False


def test_lock_bitwarden_already_locked_runs_nothing(bwl, env):  # noqa: F811
    fake = bwl()
    res = lock_tool(env(), "bitwarden")
    assert res["success"] is True and res["status"] == "already_locked" and res["state_after"] == "locked"
    assert fake.calls() == []


@pytest.mark.parametrize("over,limit,reason", [({"lock_rc": 1}, None, "bw_failed"),
                                               ({"lock_sleep": 5.0}, 1.0, "bw_timeout")])
def test_lock_bitwarden_bw_lock_failure_still_drops_token(bwl, env, monkeypatch, over, limit, reason):  # noqa: F811
    from agent.vault_backends import unlock
    if limit is not None:  # only the timeout case shortens the 30 s limit; a busy machine starts the fake slowly
        monkeypatch.setattr(vault_tools, "BW_LOCK_TIMEOUT_S", limit)
    bwl(**over)
    _hold(_token())
    res = lock_tool(env(), "bitwarden")
    assert res["status"] == "locked" and res["reason"] == reason and res["state_after"] == "locked"
    assert unlock.is_unlocked("bitwarden") is False


# --- aside and other targets ----------------------------------------------------------------------------------

class FakeVault:
    def __init__(self, vid, profile):
        self.id, self._p, self.cli_account, self.profile_paths = vid, profile, "u9", []

    def public(self):
        return {"id": self.id, "profiles": [self._p]}


@pytest.fixture()
def fake_aside(monkeypatch):
    from browser_credentials import aside
    state = {"vaults": [FakeVault("aaaaaaaa", "Work"), FakeVault("bbbbbbbb", "test")], "now": {}, "locks": [],
             "after": "locked"}
    monkeypatch.setattr(aside, "aside_bin", lambda: "/fake/aside")
    monkeypatch.setattr(aside, "app_running", lambda b=None: True)
    monkeypatch.setattr(aside, "list_vaults", lambda b=None: list(state["vaults"]))
    monkeypatch.setattr(aside, "check_state", lambda v, lock_path: {"state": state["now"].get(v.id, "unlocked")})

    def try_lock(v, lock_path):
        state["locks"].append(v.id)
        state["now"][v.id] = state["after"]
        return {"state": state["after"], "sent": True}
    monkeypatch.setattr(aside, "try_lock", try_lock)
    return state


def test_lock_aside_needs_one_vault_when_several(env, hermes_root, fake_aside):  # noqa: F811
    res = lock_tool(env(), "aside")
    assert res["status"] == "failed" and res["reason"] == "pick_vault" and res["state_after"] == "unknown"
    assert [v["id"] for v in res["vaults"]] == ["aaaaaaaa", "bbbbbbbb"]
    assert fake_aside["locks"] == []


def test_lock_aside_locks_only_the_named_vault(env, hermes_root, fake_aside):  # noqa: F811
    svc = env()
    res = json.loads(vault_tools.tool_lock(svc, {"target": "aside", "aside_vault": "bbbbbbbb"}))
    assert res["success"] is True and res["status"] == "locked" and res["state_after"] == "locked"
    assert res["vault"] == "bbbbbbbb" and fake_aside["locks"] == ["bbbbbbbb"]
    assert "bbbbbbbb(test)" in res["note"]
    again = json.loads(vault_tools.tool_lock(svc, {"target": "aside", "aside_vault": "bbbbbbbb"}))
    assert again["status"] == "already_locked" and fake_aside["locks"] == ["bbbbbbbb"]
    lines = audit_lines(hermes_root)
    assert [rec["kind"] for rec in lines] == ["aside_lock", "aside_lock"]
    assert lines[0]["detail"]["vault"] == "bbbbbbbb" and lines[0]["detail"]["result"] == "locked"


def test_lock_aside_reports_a_lock_that_did_not_take(env, fake_aside):  # noqa: F811
    fake_aside["after"] = "unlocked"
    res = lock_tool(env(), "aside", aside_vault="aaaaaaaa")
    assert res["success"] is False and res["reason"] == "still_unlocked" and res["state_after"] == "unlocked"


def test_lock_aside_bad_vault_ids(env, fake_aside):  # noqa: F811
    for bad in ("nothex!!", "cccccccc", 7):
        res = lock_tool(env(), "aside", aside_vault=bad)
        assert res["status"] == "failed" and res["reason"] == "unknown_vault"
    assert fake_aside["locks"] == []


def test_lock_unknown_target(env, hermes_root):  # noqa: F811
    svc = env()
    for bad in ({"target": "lastpass"}, {}, {"target": None}):
        got = json.loads(vault_tools.tool_lock(svc, bad))
        assert got["success"] is False and got["status"] == "failed" and got["reason"] == "unknown_target"
    assert "aside" in vault_tools.LOCK_SCHEMA["parameters"]["properties"]["target"]["enum"]
    assert audit_lines(hermes_root) == []  # no target, no line


# --- the audit line --------------------------------------------------------------------------------------------

def test_lock_writes_one_audit_line_without_values(bwl, env, hermes_root, tmp_path, monkeypatch):  # noqa: F811
    bwl()
    token = _token()
    _hold(token)
    svc = env()
    res = vault_tools.tool_lock(svc, {"target": "bitwarden"})
    lines = audit_lines(hermes_root)
    assert len(lines) == 1
    (rec,) = lines
    assert rec["event"] == "vault_unlock" and rec["kind"] == "bitwarden_lock"
    assert rec["storage"] == {"type": "bitwarden"} and rec["request_id"] is None
    assert rec["requester"]["type"] == "agent"
    assert rec["detail"] == {"target": "bitwarden", "vault": None, "via": None, "result": "locked", "reason": None,
                             "state_after": "locked"}
    # the keychain: one more line of its own kind
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(tmp_path / "empty"))
    vault_tools.tool_lock(svc, {"target": "keychain"})
    lines = audit_lines(hermes_root)
    assert len(lines) == 2 and lines[1]["kind"] == "keychain_lock" and lines[1]["storage"] == {"type": "keychain"}
    assert lines[1]["detail"]["result"] == "no_keychain"
    for where in (audit_text(hermes_root), res, everything_sent(svc, [res])):
        assert token not in where


# --- the old names ---------------------------------------------------------------------------------------------

def test_old_unlock_tool_names_are_gone(monkeypatch):
    old = ("browser_credentials_keychain_unlock", "browser_credentials_vault_unlock")
    monkeypatch.setattr(plugin_mod, "sweep_stale", lambda root: None)
    ctx = RecordingCtx()
    plugin_mod.register(ctx)
    assert sorted(ctx.tools) == sorted(["browser_credentials_check", "browser_credentials_request",
                                        "browser_credentials_enter_code", "browser_credentials_unlock",
                                        "browser_credentials_lock", "browser_credentials_inventory",
                                        "browser_credentials_login", "browser_credentials_human_check"])
    assert not set(old) & set(ctx.tools)
    assert ctx.tools["browser_credentials_unlock"] == vault_tools.UNLOCK_SCHEMA
    assert ctx.tools["browser_credentials_lock"] == vault_tools.LOCK_SCHEMA
    manifest = yaml.safe_load((REPO / "plugin.yaml").read_text(encoding="utf-8"))
    assert {"browser_credentials_unlock", "browser_credentials_lock"} <= set(manifest["provides_tools"])
    assert not set(old) & set(manifest["provides_tools"])
