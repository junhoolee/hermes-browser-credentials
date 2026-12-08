"""``enabled_stores`` at the list tool and command, the vault and keychain openings, the code tool, the
``pre_tool_call`` hook, and a wrong setting at every entry point (docs/protocol.md 11.14).

Profiles in one temp ``HERMES_HOME``: ``default`` without the setting, ``worker`` with ``[aside_vault]``. The
keychain is the fake ``security`` of ``test_inventory``; ``bw`` and Aside are never run (the vault-unlock handlers
are replaced by stubs that only record that they were reached).
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import inventory, store_policy, vault_unlock
from browser_credentials.launcher import StartError
from test_inventory import FakeBackend, default_probe, meta, sec  # noqa: F401  (sec is a fixture)
from test_plugin import FakeCtx

ASIDE_ONLY = {"enabled_stores": ["aside_vault"]}
WRONG = {"unknown_name": ["aside_vault", "example-unknown-store"], "empty": [], "not_a_list": "aside_vault"}
INTERCEPT_OFF = {"intercept_core_code_prompt": False, "intercept_core_save_login": False,
                 "intercept_core_unlock": False}


@pytest.fixture
def make(sec, hermes_root, monkeypatch):  # noqa: F811
    from browser_credentials import plugin as plugin_mod
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(sec.kc_dir))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(sec.path))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", default_probe("unlocked", sec))
    backends = [FakeBackend("local", [meta("https://example-shop.example.invalid", "example-user@example.invalid")]),
                FakeBackend("bitwarden", needs_unlock=True, unlocked=False)]
    monkeypatch.setattr(inventory, "core_backends", lambda: backends)
    reached = []
    for target in ("bitwarden", "aside"):
        monkeypatch.setitem(vault_unlock.TARGETS, target, lambda svc, *, purpose, target=target, **kw: (
            reached.append(target) or vault_unlock._result(target, "failed", reason="example_stub", note="stub")))

    def start(spec, **kw):
        raise StartError("no server in this test")

    def build(settings=None, profile="default"):
        s = dict(settings or {})
        svc = plugin_mod.BrowserCredentials(FakeCtx(profile), hermes_root=lambda: str(hermes_root), start=start,
                                     settings=lambda k, d: s.get(k, d),
                                     check_store=lambda home, req: {"count": {"hermes_vault": {
                                         "available": True, "reason": None, "count": 1}}})
        svc.reached, svc.backends, svc.settings = reached, backends, s
        return svc

    return build


# --- 6-4: the list -----------------------------------------------------------------------------------------------

def test_aside_only_list_tool_has_only_aside_rows_and_no_other_profile_counts(make):
    out = json.loads(make(ASIDE_ONLY, "worker").tool_inventory({}))
    assert out["success"] is True
    assert {r["store"] for r in out["stores"]} == {"aside_vault"}
    assert out["other_profiles"] == [] and out["totals"]["counted"] == 0


def test_unset_list_tool_is_unchanged(make):
    out = json.loads(make(None, "default").tool_inventory({}))
    assert {"hermes_vault", "bitwarden", "aside_vault", "env"} <= {r["store"] for r in out["stores"]}
    assert out["totals"]["counted"] == 1 and out["other_profiles"][0]["profile"] == "worker"


def test_list_keeps_other_profiles_counts_of_enabled_stores_only(make):
    out = json.loads(make({"enabled_stores": ["env", "bitwarden"]}, "default").tool_inventory({}))
    assert {r["store"] for r in out["stores"]} == {"env", "bitwarden"}
    assert [[s["store"] for s in p["stores"]] for p in out["other_profiles"]] == [["env"]]


def test_aside_only_list_command_names_no_other_store(make):
    text = make(ASIDE_ONLY, "worker").command("list", platform="slack")
    assert "Aside" in text and "Hermes vault" not in text and "Bitwarden" not in text and ".env" not in text
    assert "다른 프로필" not in text


# --- 6-4: opening vaults; the keychain-file kinds and the code tool (docs/protocol.md 11.14 table) -----------------

def test_aside_only_bitwarden_unlock_is_off_and_aside_unlock_is_not(make):
    svc = make(ASIDE_ONLY, "worker")
    out = json.loads(vault_unlock.tool_vault_unlock(svc, {"target": "bitwarden"}))
    assert out["success"] is False and out["reason"] == "store_disabled" and "이 프로필에서 꺼져 있" in out["note"]
    vault_unlock.tool_vault_unlock(svc, {"target": "aside"})
    assert svc.reached == ["aside"]


def test_unset_profile_reaches_both_vault_openings(make):
    svc = make(None, "default")
    vault_unlock.tool_vault_unlock(svc, {"target": "bitwarden"})
    vault_unlock.tool_vault_unlock(svc, {"target": "aside"})
    assert svc.reached == ["bitwarden", "aside"]


def test_bitwarden_unlock_command_is_off_in_the_aside_only_profile(make):
    svc = make(ASIDE_ONLY, "worker")
    text = svc.command("bitwarden-unlock", platform="slack")
    assert "이 프로필에서 꺼져 있" in text and svc.reached == []


def test_keychain_kinds_are_off_without_keychain(make):
    svc = make(ASIDE_ONLY, "worker")
    out = json.loads(svc.tool_keychain_unlock({"purpose": "예시 작업에 키체인이 필요합니다"}))
    assert out["success"] is False and "이 프로필에서 꺼져 있" in out["note"]
    out = json.loads(svc.tool_request({"kind": "keychain_password", "purpose": "예시", "label": "예시"}))
    assert out["success"] is False and "이 프로필에서 꺼져 있" in out["note"]
    for raw in ("keychain-password", "keychain-unlock"):
        assert "이 프로필에서 꺼져 있" in svc.command(raw, platform="slack")


def test_code_tool_is_off_without_a_core_login_store(make):
    from browser_credentials import otp_flow
    svc = make(ASIDE_ONLY, "worker")
    out = json.loads(otp_flow.enter_code(svc, {"handle": "example-handle"}))
    assert out["success"] is False and "이 프로필에서 꺼져 있" in out["note"]
    # Merge t_c0294890: a handle is first looked up in the core's list (no values) to refuse a saved login with one
    # login_use line (seam 1); Hermes is still never asked for a code.
    assert [a.get("action") for _n, a, _kw in svc.ctx.dispatched] in ([], ["list"])


# --- 6-5: the core's browser_vault from the agent ------------------------------------------------------------------

@pytest.mark.parametrize("action", ["list", "fill", "save_login", "enter_code"])
def test_aside_only_profile_blocks_the_core_login_tool(make, action):
    svc = make(dict(ASIDE_ONLY, **INTERCEPT_OFF), "worker")
    got = svc.pre_tool_call("browser_vault", {"action": action, "handle": "example-handle"})
    assert got["action"] == "block" and "Aside 브라우저" in got["message"] and "`enabled_stores`" in got["message"]


@pytest.mark.parametrize("action", ["list", "fill"])
def test_unset_or_core_store_profiles_leave_list_and_fill_alone(make, action):
    # Merge t_c0294890: a profile without hermes_vault (an app left) is blocked too (criterion 6-5, the 12 cells in
    # test_seam_core_block.py); the fill block of intercept_core_fill (default on) is turned off to see the store check.
    for settings in (None, {"enabled_stores": ["hermes_vault"]}, {"enabled_stores": ["hermes_vault", "bitwarden"]}):
        svc = make(dict(settings or {}, intercept_core_fill=False))
        assert svc.pre_tool_call("browser_vault", {"action": action}) is None


def test_the_block_is_one_function_called_first(make):
    assert store_policy.core_vault_block(store_policy.read_policy(["aside_vault"]), {"action": "list"})["action"] \
        == "block"
    assert store_policy.core_vault_block(store_policy.read_policy(None), {"action": "list"}) is None
    assert store_policy.core_vault_block(store_policy.read_policy(["aside_vault"]), {"action": "unlock"}) is None


# --- 6-7: a wrong setting closes all five entry points (3 x 5 = 15) -----------------------------------------------

def _request_tool(svc):
    out = json.loads(svc.tool_request({"kind": "api_key", "purpose": "예시", "label": "예시",
                                       "env_var": "EXAMPLE_API_KEY"}))
    return out["success"], out["note"]


def _request_command(svc):
    return False, svc.command("key EXAMPLE_API_KEY", platform="slack")


def _list_tool(svc):
    out = json.loads(svc.tool_inventory({}))
    return out["success"], out["note"]


def _list_command(svc):
    return False, svc.command("list", platform="slack")


def _vault_unlock(svc):
    out = json.loads(vault_unlock.tool_vault_unlock(svc, {"target": "aside"}))
    return out["success"], out["note"]


ENTRIES = {"request_tool": _request_tool, "request_command": _request_command, "list_tool": _list_tool,
           "list_command": _list_command, "vault_unlock": _vault_unlock}


@pytest.mark.parametrize("entry", list(ENTRIES))
@pytest.mark.parametrize("wrong", list(WRONG))
def test_a_wrong_setting_does_nothing_and_says_config_error(make, entry, wrong):
    svc = make({"enabled_stores": WRONG[wrong]}, "worker")
    success, note = ENTRIES[entry](svc)
    assert success is False
    assert note.startswith("설정 오류") and "`enabled_stores`" in note
    assert store_policy.REASONS_KO[wrong] in note
    assert svc.reached == [] and all(b.calls == [] for b in svc.backends)


def test_a_wrong_setting_also_blocks_the_core_login_tool(make):
    svc = make({"enabled_stores": []}, "worker")
    got = svc.pre_tool_call("browser_vault", {"action": "fill", "handle": "example-handle"})
    # Merge t_c0294890: the block messages start with "browser-credentials: " so the usage log's post_tool_call does not
    # write a second line for this plugin's own block (seam 2).
    assert got["action"] == "block" and got["message"].startswith("browser-credentials: 설정 오류")


# --- Slack: the refusals survive the core's Slack formatting --------------------------------------------------------

def _slack_format(text: str) -> str:
    from plugins.platforms.slack.adapter import SlackAdapter
    return SlackAdapter.__new__(SlackAdapter).format_message(text)


def test_refusal_texts_keep_the_setting_and_store_names_in_slack():
    ok = store_policy.read_policy(["aside_vault", "bitwarden"])
    texts = [store_policy.config_error_text(store_policy.read_policy([])),
             store_policy.refusal(ok, "api_key"), store_policy.outside_text(ok, ["hermes_vault"]),
             store_policy.no_aside_text(ok, "no_vault_account"),
             store_policy.core_vault_block(store_policy.read_policy(["aside_vault"]), {"action": "fill"})["message"]]
    for text in texts:
        out = _slack_format(text)
        for name in ("enabled_stores", "aside_vault", "hermes_vault", "env", "keychain", "bitwarden",
                     "no_vault_account"):
            if f"`{name}`" in text:
                assert f"`{name}`" in out, (name, out)
        assert "`enabled_stores`" in out or "`aside_vault`" in out
