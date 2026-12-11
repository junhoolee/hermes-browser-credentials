"""The 0.9.0 rename from secure-input to browser-credentials.

Two places keep reading the old names, and only when the new name is absent:

1. settings: ``plugins.entries.browser-credentials`` when that entry exists (only it), else
   ``plugins.entries.secure-input.settings``; the two entries are never mixed;
2. environment variables: ``BROWSER_CREDENTIALS_<NAME>`` when set, else ``SECURE_INPUT_<NAME>``.

Nothing else keeps an alias: the old tool names, toolset and command are not registered.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from browser_credentials import aside, serve, storage
from browser_credentials import plugin as plugin_mod
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.validation import check_env_var_name

REPO = Path(__file__).resolve().parent.parent

NEW_TOOLS = ("browser_credentials_check", "browser_credentials_request", "browser_credentials_enter_code",
             "browser_credentials_unlock", "browser_credentials_lock",
             "browser_credentials_inventory", "browser_credentials_login", "browser_credentials_human_check")
OLD_TOOLS = tuple(name.replace("browser_credentials_", "secure_input_") for name in NEW_TOOLS)


class NoConfigCtx:
    """Like Hermes' ``ctx.get_config`` for a profile without a ``browser-credentials`` entry."""

    plugin_id = "browser-credentials"
    profile_name = "default"

    def get_config(self, key, default=None):
        return None


def _home_with(monkeypatch, tmp_path: Path, entries: dict) -> None:
    home = tmp_path / "hermes-home"
    home.mkdir()
    (home / "config.yaml").write_text(yaml.safe_dump({"plugins": {"entries": entries}}), encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))


# -- settings ---------------------------------------------------------------------------------------------

def test_settings_read_the_new_entry(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path, {"browser-credentials": {"settings": {"open_timeout_seconds": 90}}})
    assert BrowserCredentials(NoConfigCtx()).setting("open_timeout_seconds", 60) == 90


def test_settings_read_the_old_entry_when_the_new_one_is_absent(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path, {"secure-input": {"settings": {"open_timeout_seconds": 90}}})
    assert BrowserCredentials(NoConfigCtx()).setting("open_timeout_seconds", 60) == 90


def test_settings_new_entry_wins_and_the_old_one_is_not_mixed_in(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path, {
        "browser-credentials": {"settings": {"open_timeout_seconds": 90}},
        "secure-input": {"settings": {"open_timeout_seconds": 30, "submit_timeout_seconds": 600}},
    })
    svc = BrowserCredentials(NoConfigCtx())
    assert svc.setting("open_timeout_seconds", 60) == 90
    assert svc.setting("submit_timeout_seconds", 300) == 300


def test_settings_an_empty_new_entry_still_hides_the_old_one(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path, {
        "browser-credentials": {"enabled": True},
        "secure-input": {"settings": {"open_timeout_seconds": 30}},
    })
    assert BrowserCredentials(NoConfigCtx()).setting("open_timeout_seconds", 60) == 60


# -- environment variables -------------------------------------------------------------------------------

def _exe(tmp_path: Path, name: str) -> str:
    path = tmp_path / name
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


ENV_READERS = (
    ("ASIDE_HOME", lambda: str(aside.aside_home())),
    ("ASIDE_CACHE_DIR", lambda: str(aside.caches_root())),
    ("ASIDE_SUPPORT_DIR", lambda: str(aside.support_root())),
    ("ASIDE_BIN", aside.aside_bin),
    ("TAILSCALE_BIN", serve.find_tailscale_bin),
    ("HERMES_AGENT_DIR", lambda: str(storage.hermes_agent_dir())),
)


@pytest.fixture
def clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("BROWSER_CREDENTIALS_", "SECURE_INPUT_")):
            monkeypatch.delenv(name)
    return monkeypatch


@pytest.mark.parametrize("suffix,read", ENV_READERS, ids=[s for s, _ in ENV_READERS])
def test_env_new_name_only(clean_env, tmp_path, suffix, read):
    new = _exe(tmp_path, "new")
    clean_env.setenv(f"BROWSER_CREDENTIALS_{suffix}", new)
    assert read() == new


@pytest.mark.parametrize("suffix,read", ENV_READERS, ids=[s for s, _ in ENV_READERS])
def test_env_old_name_only(clean_env, tmp_path, suffix, read):
    old = _exe(tmp_path, "old")
    clean_env.setenv(f"SECURE_INPUT_{suffix}", old)
    assert read() == old


@pytest.mark.parametrize("suffix,read", ENV_READERS, ids=[s for s, _ in ENV_READERS])
def test_env_new_name_wins_over_the_old_one(clean_env, tmp_path, suffix, read):
    new, old = _exe(tmp_path, "new"), _exe(tmp_path, "old")
    clean_env.setenv(f"BROWSER_CREDENTIALS_{suffix}", new)
    clean_env.setenv(f"SECURE_INPUT_{suffix}", old)
    assert read() == new


@pytest.mark.parametrize("name", ["BROWSER_CREDENTIALS_TAILSCALE_BIN", "SECURE_INPUT_TAILSCALE_BIN"])
def test_env_names_the_plugin_reads_cannot_be_saved(name):
    with pytest.raises(ValueError, match="reserved"):
        check_env_var_name(name)


# -- no aliases --------------------------------------------------------------------------------------------

class RecordingCtx(NoConfigCtx):
    def __init__(self):
        self.tools, self.toolsets, self.commands, self.actions, self.skills = {}, set(), {}, [], []

    def get_config(self, key, default=None):
        return default

    def register_tool(self, name, toolset, schema, handler, **kw):
        self.tools[name] = schema
        self.toolsets.add(toolset)

    def register_command(self, name, handler, **kw):
        self.commands[name] = kw

    def register_hook(self, *a, **kw):
        pass

    def register_skill(self, name, path, **kw):
        self.skills.append(name)

    def register_slack_action_handler(self, action_id, handler):
        self.actions.append(action_id)

    def on_unload(self, fn):
        pass


@pytest.fixture
def registered(monkeypatch, tmp_path):
    monkeypatch.setattr(plugin_mod, "sweep_stale", lambda root: None)
    ctx = RecordingCtx()
    plugin_mod.register(ctx)
    return ctx


def test_register_uses_only_the_new_tool_names(registered):
    assert sorted(registered.tools) == sorted(NEW_TOOLS)
    assert not set(OLD_TOOLS) & set(registered.tools)
    assert all(registered.tools[name]["name"] == name for name in NEW_TOOLS)


def test_register_uses_only_the_new_toolset_and_command(registered):
    assert registered.toolsets == {"browser_credentials"}
    assert list(registered.commands) == ["browser-credentials"]
    assert registered.actions == ["browser_credentials_open"]


def test_manifest_has_the_new_name_version_and_tools():
    manifest = yaml.safe_load((REPO / "plugin.yaml").read_text(encoding="utf-8"))
    assert manifest["name"] == "browser-credentials"
    assert manifest["version"] == "0.9.2"
    assert manifest["provides_tools"] == list(NEW_TOOLS)


def test_the_old_package_folder_is_gone():
    assert not (REPO / "secure_input").exists()
    assert (REPO / "browser_credentials" / "plugin.py").is_file()
