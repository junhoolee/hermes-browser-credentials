"""The setting ``enabled_stores`` at the plugin's entry points (docs/protocol.md 1.4, 11.14): the request tool and
command, the check tool, the list tool and command, the vault-unlock tool and commands, and the ``pre_tool_call``
hook. Two profiles share one temp ``HERMES_HOME``: ``default`` with no setting and ``worker`` with
``enabled_stores: [aside_vault]``.

Aside is the fake of ``helpers.fake_aside``; no test starts a server, the real Aside or ``bw``.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials.launcher import StartError
from browser_credentials.plugin import BrowserCredentials
from test_aside_vault_requests import ID_A, LOGIN, CheckStore, make_fake
from test_plugin import FakeCtx


def svc_of(hermes_root, settings=None, *, profile="default", store=None):
    """A ``BrowserCredentials`` for ``profile`` whose settings are the dict ``svc.settings`` (read on every call, so a
    test changes it in place like an edited config). ``svc.started`` lists the specs a link was started for."""
    s = dict(settings or {})
    started = []

    def start(spec, **kw):
        started.append(spec)
        raise StartError("no server in this test")

    svc = BrowserCredentials(FakeCtx(profile), hermes_root=lambda: str(hermes_root), settings=lambda k, d: s.get(k, d),
                      check_store=store or CheckStore(), start=start)
    svc.started = started
    svc.settings = s
    return svc


def rows_of(spec):
    return [(r["store"], r["selected"], r["fixed"]) for r in spec.stores]


# --- 6-2: the `!browser-credentials login` command's page has the Aside vault row like the agent's request ----------

def test_agent_login_request_offers_the_aside_vault_row(hermes_root, tmp_path, monkeypatch):
    """Positive control: on a machine with the Aside vault the agent's login request has the row."""
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root)
    svc.tool_request(dict(LOGIN))
    (spec,) = svc.started
    assert [r["store"] for r in spec.stores] == ["hermes_vault", "aside_vault"]
    assert spec.aside is not None


def test_login_command_offers_the_aside_vault_row_like_the_agent_request(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    svc = svc_of(hermes_root)
    svc.command(f"login {LOGIN['origin']}", platform="slack")
    (spec,) = svc.started
    assert [r["store"] for r in spec.stores] == ["hermes_vault", "aside_vault"]
    assert spec.aside["selected"] == ID_A and [c["id"] for c in spec.aside["choices"]] == [ID_A]


# --- 6-2, 6-3, 6-6: the request tool in a profile with enabled_stores: [aside_vault] -----------------------------

ASIDE_ONLY = {"enabled_stores": ["aside_vault"]}
API_KEY = {"kind": "api_key", "purpose": "예시 API 키 등록", "label": "example key", "env_var": "EXAMPLE_API_KEY"}


def test_aside_only_profile_login_request_has_one_fixed_aside_row(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    svc = svc_of(hermes_root, ASIDE_ONLY, profile="worker")
    svc.tool_request(dict(LOGIN))
    (spec,) = svc.started
    assert rows_of(spec) == [("aside_vault", True, True)]
    assert spec.aside["selected"] == ID_A and spec.enabled_stores == ["aside_vault"]


def test_unset_profile_login_request_is_unchanged_on_the_same_machine(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    svc = svc_of(hermes_root, profile="default")
    svc.tool_request(dict(LOGIN))
    (spec,) = svc.started
    assert rows_of(spec) == [("hermes_vault", True, False), ("aside_vault", False, False)]
    assert spec.enabled_stores is None


def test_aside_only_profile_makes_no_api_key_link_and_names_its_stores(hermes_root):
    svc = svc_of(hermes_root, ASIDE_ONLY, profile="worker")
    out = json.loads(svc.tool_request(dict(API_KEY)))
    assert out["success"] is False and svc.started == []
    assert "이 프로필에서 꺼져 있" in out["note"] and "`aside_vault`" in out["note"]
    assert "`enabled_stores`" in out["note"]


@pytest.mark.parametrize("args", [{"stores": [{"store": "hermes_vault", "reason": "예시"}]},
                                  {"stores": [{"store": "aside_vault"}, {"store": "hermes_vault"}]}])
def test_naming_a_store_outside_the_setting_is_refused_before_a_link(hermes_root, tmp_path, monkeypatch, args):
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root, ASIDE_ONLY, profile="worker")
    out = json.loads(svc.tool_request(dict(LOGIN, **args)))
    assert out["success"] is False and svc.started == []
    assert "`hermes_vault`" in out["note"] and "`aside_vault`" in out["note"] and "`enabled_stores`" in out["note"]


def test_naming_the_aside_vault_where_the_setting_leaves_it_out_is_refused(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root, {"enabled_stores": ["hermes_vault"]}, profile="worker")
    out = json.loads(svc.tool_request(dict(LOGIN, aside_vault=ID_A)))
    assert out["success"] is False and svc.started == [] and "`aside_vault`" in out["note"]
    svc.tool_request(dict(LOGIN))
    (spec,) = svc.started
    assert rows_of(spec) == [("hermes_vault", True, True)] and spec.aside is None


@pytest.mark.parametrize("how, word", [("no_bin", "aside_not_found"), ("no_vault", "no_vault_account"),
                                       ("setting_off", "aside_vault_disabled")])
def test_aside_only_profile_without_a_usable_aside_vault_saves_nowhere_else(hermes_root, tmp_path, monkeypatch,
                                                                            how, word):
    settings = dict(ASIDE_ONLY)
    if how != "no_bin":
        f = make_fake(tmp_path, monkeypatch)
        if how == "no_vault":
            f.remove_files()
        else:
            settings["aside_vault_enabled"] = False
    svc = svc_of(hermes_root, settings, profile="worker")
    out = json.loads(svc.tool_request(dict(LOGIN)))
    assert out["success"] is False and svc.started == []
    assert word in out["note"] and "Hermes vault" not in out["note"].replace("`hermes_vault`", "")


def test_an_edited_setting_counts_from_the_next_request(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    svc = svc_of(hermes_root, profile="worker")
    svc.tool_request(dict(LOGIN))
    svc.settings["enabled_stores"] = ["aside_vault"]
    svc.tool_request(dict(LOGIN))
    del svc.settings["enabled_stores"]
    svc.tool_request(dict(LOGIN))
    assert [rows_of(s) for s in svc.started] == [
        [("hermes_vault", True, False), ("aside_vault", False, False)], [("aside_vault", True, True)],
        [("hermes_vault", True, False), ("aside_vault", False, False)]]


def test_aside_only_login_command_page_has_one_fixed_aside_row(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    svc = svc_of(hermes_root, ASIDE_ONLY, profile="worker")
    svc.command(f"login {LOGIN['origin']}", platform="slack")
    (spec,) = svc.started
    assert rows_of(spec) == [("aside_vault", True, True)]


def test_aside_only_key_command_makes_no_link(hermes_root):
    svc = svc_of(hermes_root, ASIDE_ONLY, profile="worker")
    text = svc.command("key EXAMPLE_API_KEY", platform="slack")
    assert svc.started == [] and "이 프로필에서 꺼져 있" in text and "`aside_vault`" in text


def test_check_tool_lists_only_the_enabled_rows(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root, ASIDE_ONLY, profile="worker")
    out = json.loads(svc.tool_check(dict(LOGIN)))
    assert out["success"] is True and [r["store"] for r in out["stores"]] == ["aside_vault"]
    out = json.loads(svc.tool_check(dict(API_KEY)))
    assert out["success"] is False and "이 프로필에서 꺼져 있" in out["note"]


# --- 6-1, 6-8 (server side): two profiles of one HERMES_HOME, the setting read from each profile's config.yaml --

def _write_settings(home, settings_yaml):
    home.mkdir(parents=True, exist_ok=True)
    text = "plugins:\n  entries:\n    browser-credentials:\n      settings:\n" + settings_yaml if settings_yaml else "{}\n"
    (home / "config.yaml").write_text(text, encoding="utf-8")


def _real_svc(hermes_root, profile):
    started = []

    def start(spec, **kw):
        started.append(spec)
        raise StartError("no server in this test")

    svc = BrowserCredentials(FakeCtx(profile), hermes_root=lambda: str(hermes_root), check_store=CheckStore(), start=start)
    svc.started = started
    return svc


def test_two_profiles_of_one_home_answer_differently_from_their_config_files(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    worker_home = hermes_root / "profiles" / "worker"
    _write_settings(hermes_root, "")
    _write_settings(worker_home, "        enabled_stores: [aside_vault]\n")
    answers = {}
    for profile, home in (("default", hermes_root), ("worker", worker_home)):
        monkeypatch.setenv("HERMES_HOME", str(home))
        svc = _real_svc(hermes_root, profile)
        svc.tool_request(dict(LOGIN))
        key = json.loads(svc.tool_request({"kind": "api_key", "purpose": "예시", "label": "예시",
                                           "env_var": "EXAMPLE_API_KEY"}))
        block = svc.pre_tool_call("browser_vault", {"action": "list"})
        answers[profile] = (rows_of(svc.started[0]), len(svc.started), block is not None, key["note"])
    assert answers["default"][:3] == ([("hermes_vault", True, False), ("aside_vault", False, False)], 2, False)
    assert answers["worker"][:3] == ([("aside_vault", True, True)], 1, True)
    assert "이 프로필에서 꺼져 있" in answers["worker"][3] and "이 프로필에서 꺼져 있" not in answers["default"][3]


def test_an_edited_config_file_counts_from_the_next_request(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False)
    worker_home = hermes_root / "profiles" / "worker"
    _write_settings(worker_home, "")
    monkeypatch.setenv("HERMES_HOME", str(worker_home))
    svc = _real_svc(hermes_root, "worker")
    svc.tool_request(dict(LOGIN))
    _write_settings(worker_home, "        enabled_stores: [aside_vault]\n")
    svc.tool_request(dict(LOGIN))
    _write_settings(worker_home, "        enabled_stores: []\n")
    out = json.loads(svc.tool_request(dict(LOGIN)))
    assert [rows_of(s) for s in svc.started] == [[("hermes_vault", True, False), ("aside_vault", False, False)],
                                                 [("aside_vault", True, True)]]
    assert out["note"].startswith("설정 오류")
