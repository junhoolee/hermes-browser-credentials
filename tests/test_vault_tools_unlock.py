"""``browser_credentials_unlock``: one tool that opens the profile keychain, the Bitwarden vault or the Aside vault.

The opening itself is the code that was already there (``BrowserCredentials.tool_keychain_unlock`` and
``vault_unlock.tool_vault_unlock``); this tool only routes by ``target``. Nothing here reaches a real store.
"""

from __future__ import annotations

import json

from browser_credentials import vault_tools, vault_unlock
from test_plugin import env, make_plugin  # noqa: F401  (fixture reuse)

UNLOCK_DESCRIPTION = (
    "Open (unlock) one credential store for this session: target \"keychain\" (this session's profile keychain "
    "hermes-<profile>, before a command reads a value from it with security find-generic-password ... -w), "
    "\"bitwarden\" (when browser_vault or browser_credentials_request says Bitwarden is locked), or \"aside\" (when "
    "the Aside vault is locked). When a password is needed the user types it on a one-time page (link in this "
    "conversation); it is never asked in chat and never stored. One link is one try. Bitwarden locks again 30 "
    "minutes after its last use. The Aside native-authentication mode is not supported: the result says "
    "unavailable/native_input_unsupported. The result never carries a password, a value or a session token. "
    "채팅으로 비밀번호를 묻지 말고 이 도구를 쓴다. 결과에는 값이 없다."
)


def test_unlock_schema_is_the_contract():
    assert vault_tools.UNLOCK_DESCRIPTION == UNLOCK_DESCRIPTION
    schema = vault_tools.UNLOCK_SCHEMA
    assert schema["name"] == "browser_credentials_unlock"
    assert schema["description"] == UNLOCK_DESCRIPTION
    params = schema["parameters"]
    assert params["type"] == "object" and params["required"] == ["target"]
    assert list(params["properties"]) == ["target", "purpose", "aside_vault"]
    assert params["properties"]["target"]["enum"] == ["keychain", "bitwarden", "aside"]
    assert params["properties"]["target"]["description"] == (
        "What to open: this session's profile keychain, the Bitwarden vault, or the Aside vault.")
    assert params["properties"]["purpose"] == {
        "type": "string",
        "description": "Why it must be opened, one Korean line for the user (1-200 chars). Optional."}
    assert params["properties"]["aside_vault"] == {
        "type": "string",
        "description": "target=\"aside\" only: the 8-character id of one Aside vault (from an earlier result's "
                       "vaults[].id). Omit to check every Aside vault."}


def test_unlock_tool_routes_three_targets(hermes_root, static_dir, fake_tailscale, monkeypatch):
    svc = make_plugin(hermes_root, static_dir, fake_tailscale)
    seen: list = []

    def keychain(args, **kw):
        seen.append(("keychain", dict(args), kw))
        return json.dumps({"success": True, "status": "already_unlocked", "keychain_file": "hermes-default",
                           "request_id": None, "reason": None, "note": "k"})

    def vault(got_svc, args, *, task_id=None, requester=None):
        assert got_svc is svc and requester is None
        seen.append((args["target"], dict(args), {"task_id": task_id}))
        return json.dumps({"success": True, "target": args["target"], "status": "already_unlocked",
                           "reason": None, "note": "v", "browser_credentials": {"request_id": None}})

    svc.tool_keychain_unlock = keychain
    real_vault_unlock = vault_unlock.tool_vault_unlock
    monkeypatch.setattr(vault_unlock, "tool_vault_unlock", vault)

    k = json.loads(vault_tools.tool_unlock(svc, {"target": "keychain", "purpose": "키체인을 열어야 합니다"},
                                           task_id="t1"))
    b = json.loads(vault_tools.tool_unlock(svc, {"target": "bitwarden"}, task_id="t2"))
    a = json.loads(vault_tools.tool_unlock(svc, {"target": "aside", "aside_vault": "0a1b2c3d"}, task_id="t3"))
    assert [s[0] for s in seen] == ["keychain", "bitwarden", "aside"]
    assert seen[0][1] == {"purpose": "키체인을 열어야 합니다"}  # the keychain tool gets no target or aside_vault
    assert seen[1] == ("bitwarden", {"target": "bitwarden"}, {"task_id": "t2"})
    assert seen[2] == ("aside", {"target": "aside", "aside_vault": "0a1b2c3d"}, {"task_id": "t3"})
    assert k["target"] == "keychain" and k["status"] == "already_unlocked"
    assert b["target"] == "bitwarden" and a["target"] == "aside"

    # aside_vault on another target: refused before anything is opened (bitwarden: the existing check answers)
    seen.clear()
    monkeypatch.setattr(vault_unlock, "tool_vault_unlock", real_vault_unlock)
    for target in ("keychain", "bitwarden"):
        got = json.loads(vault_tools.tool_unlock(svc, {"target": target, "aside_vault": "0a1b2c3d"}))
        assert got["success"] is False and got["status"] == "failed"
        assert got["reason"] == "aside_vault_not_for_target" and got["target"] == target
    assert seen == []

    # an unknown target: nothing is called
    seen.clear()
    for bad in ({"target": "lastpass"}, {}, {"target": 3}):
        got = json.loads(vault_tools.tool_unlock(svc, bad))
        assert got["success"] is False and got["status"] == "failed" and got["reason"] == "unknown_target"
    assert seen == []


def test_unlock_keychain_result_has_target(env):  # noqa: F811
    line = {"exists": True, "password_state": "initial", "locked": False, "opened": True, "error": None,
            "lock_after_seconds": 300}
    svc = env(check_store=lambda home, request: {"keychain_file": dict(line)})
    old = json.loads(svc.tool_keychain_unlock({}))
    new = json.loads(vault_tools.tool_unlock(svc, {"target": "keychain"}))
    assert old["status"] == "unlocked"
    assert new == dict(old, target="keychain")
    assert set(new) == set(old) | {"target"}
