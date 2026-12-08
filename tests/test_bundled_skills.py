"""The skills shipped with the plugin: each file exists, its frontmatter matches what ``register`` passes,
the registered list equals the folders under ``skills/``, every tool a skill names is one this plugin
registers, and a core without ``register_skill`` still loads."""

import re

import pytest
import yaml

from browser_credentials import plugin
from browser_credentials.plugin import BUNDLED_SKILLS, SKILLS_DIR, _register_skills

PLUGIN_SOURCE = (SKILLS_DIR.parent / "browser_credentials" / "plugin.py").read_text(encoding="utf-8")
REGISTERED_TOOLS = set(re.findall(r'register_tool\(name="(browser_credentials_[a-z_]+)"', PLUGIN_SOURCE))
SKILL_NAMES = [name for name, _ in BUNDLED_SKILLS]


def _frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, f"{path} has no frontmatter"
    return yaml.safe_load(match.group(1)), text[match.end():]


def test_registered_skills_are_exactly_the_skill_folders():
    assert SKILL_NAMES == ["human-check", "saved-credentials", "credential-save", "vault-open-lock",
                           "secrets-in-commands"]
    folders = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir())
    assert sorted(SKILL_NAMES) == folders


def test_load_check_expects_every_bundled_skill():
    import importlib.util
    spec = importlib.util.spec_from_file_location("plugin_load_check", SKILLS_DIR.parent / "scripts" / "plugin_load_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SKILLS == sorted(f"browser-credentials:{name}" for name in SKILL_NAMES)
    assert set(REGISTERED_TOOLS) <= set(re.findall(r'"(browser_credentials_[a-z_]+)"', module.CHILD))


@pytest.mark.parametrize("name,description", BUNDLED_SKILLS)
def test_each_bundled_skill_file_matches_its_registration(name, description):
    meta, body = _frontmatter(SKILLS_DIR / name / "SKILL.md")
    assert meta["name"] == name
    assert meta["description"] == description
    assert len(description) <= 60
    assert description.startswith("Use when ") and description.endswith(".")
    assert body.strip()


@pytest.mark.parametrize("name", SKILL_NAMES)  # every registered skill, so a third one is checked too
def test_each_skill_names_only_tools_this_plugin_registers(name):
    _meta, body = _frontmatter(SKILLS_DIR / name / "SKILL.md")
    named = set(re.findall(r"browser_credentials_[a-z_]+", body))
    assert named, f"{name} names no tool of this plugin"
    assert named <= REGISTERED_TOOLS, named - REGISTERED_TOOLS


def test_saved_credentials_skill_routes_the_inventory_tool():
    _meta, body = _frontmatter(SKILLS_DIR / "saved-credentials" / "SKILL.md")
    for needed in ("browser_credentials_inventory", "browser_vault action=list", "browser_credentials_check",
                   "browser_credentials_unlock", "browser-credentials list"):
        assert needed in body, needed
    # Both keychain rows are read by name without opening them, locked or not: never offer an unlock to count one.
    assert 'target: "keychain"' not in body and 'target="keychain"' not in body
    assert "keychain" in body and "never opened" in body and "no site address or login id" in body


def test_saved_credentials_skill_wraps_masked_ids_in_backticks():
    # Matches INVENTORY_DESCRIPTION in browser_credentials/plugin.py: Slack reads a bare *** as emphasis.
    _meta, body = _frontmatter(SKILLS_DIR / "saved-credentials" / "SKILL.md")
    assert "inside backticks" in body
    assert "`ex***@example.com`" in body
    assert "exactly as returned" not in body


def test_skills_point_at_each_other_by_qualified_name():
    _m, human = _frontmatter(SKILLS_DIR / "human-check" / "SKILL.md")
    _m, saved = _frontmatter(SKILLS_DIR / "saved-credentials" / "SKILL.md")
    assert "browser-credentials:saved-credentials" in human
    assert "browser-credentials:human-check" in saved


def test_human_check_no_longer_offers_the_blocked_core_code_prompt():
    # browser_vault enter_code is blocked by this plugin's pre_tool_call hook (BLOCK_CODE_MESSAGE).
    _m, human = _frontmatter(SKILLS_DIR / "human-check" / "SKILL.md")
    assert "action=enter_code" not in human


def test_register_skills_passes_each_file_to_the_core():
    calls = []

    class Ctx:
        def register_skill(self, name, path, description=""):
            calls.append((name, path, description))

    _register_skills(Ctx())
    assert [(n, d) for n, _p, d in calls] == list(BUNDLED_SKILLS)
    assert all(p.is_file() for _n, p, _d in calls)


def test_a_core_without_register_skill_or_a_failing_one_only_logs(caplog):
    class Old:
        pass

    class Broken:
        def register_skill(self, *a, **k):
            raise ValueError("clash")

    with caplog.at_level("WARNING", logger=plugin.log.name):
        _register_skills(Old())
        _register_skills(Broken())
    assert "cannot register plugin skills" in caplog.text
    for name in SKILL_NAMES:
        assert f"skill {name} not registered" in caplog.text


def _body(name):
    return _frontmatter(SKILLS_DIR / name / "SKILL.md")[1]


def test_registered_tools_are_the_eight_of_0_9_0():
    assert REGISTERED_TOOLS == {
        "browser_credentials_check", "browser_credentials_request", "browser_credentials_enter_code",
        "browser_credentials_unlock", "browser_credentials_lock", "browser_credentials_inventory",
        "browser_credentials_login", "browser_credentials_human_check"}


def test_skills_never_name_the_removed_unlock_tools():
    for name in SKILL_NAMES:
        body = _body(name)
        assert "browser_credentials_keychain_unlock" not in body and "browser_credentials_vault_unlock" not in body


def test_vault_open_lock_skill_carries_the_lock_rules():
    body = _body("vault-open-lock")
    for needed in ("browser_credentials_unlock", "browser_credentials_lock", "Only when the user asks to lock",
                   "Aside app", "Never lock the Aside vault yourself", "scheduled jobs that use Aside autofill",
                   "macOS login password"):
        assert needed in body, needed


def test_human_check_skill_hands_second_factors_to_a_person():
    body = _body("human-check")
    for needed in ("browser_credentials_enter_code", "browser_credentials_human_check", "wait_for_page_change",
                   "wait_for_chat_reply", "skipped_plain_secret", "core `browser_vault` `enter_code`",
                   "never returns `device_approval`", "`needs_human` with `human_check` `unknown`"):
        assert needed in body, needed
    assert "`device_approval` (approval on the phone" not in body  # the login tool no longer says so


def test_skills_route_bitwarden_handles_and_the_check_key():
    save = _body("credential-save")
    assert "bw:<id>" in save and "top-level key `bitwarden`" in save and "browser_credentials_login" in save


def test_locked_store_at_submit_ends_the_request_in_skills():
    for name in ("credential-save", "vault-open-lock"):
        body = _body(name)
        assert "ends the request at once" in body and "new request" in body, name


def test_secrets_in_commands_skill_passes_values_and_never_prints():
    body = _body("secrets-in-commands")
    for needed in ('NAME=$(security find-generic-password', "is blocked before it runs", "browser-credentials:",
                   "browser_credentials_inventory", "«redacted:browser-credentials»"):
        assert needed in body, needed


def test_human_check_reads_submitted_as_sent_not_signed_in():
    _m, human = _frontmatter(SKILLS_DIR / "human-check" / "SKILL.md")
    assert "| `submitted` |" in human and "It does not mean signed in" in human
    assert "| `ok` |" not in human and "`rejected`" not in human and "returns `ok`" not in human
    assert "Never read a field's value or screenshot the page after the submit" in human
    assert "do not call again (the account can get locked)" in human
