"""The skills shipped with the plugin: each file exists, its frontmatter matches what ``register`` passes,
the registered list equals the folders under ``skills/``, every tool a skill names is one this plugin
registers, and a core without ``register_skill`` still loads."""

import re

import pytest
import yaml

from secure_input import plugin
from secure_input.plugin import BUNDLED_SKILLS, SKILLS_DIR, _register_skills

PLUGIN_SOURCE = (SKILLS_DIR.parent / "secure_input" / "plugin.py").read_text(encoding="utf-8")
REGISTERED_TOOLS = set(re.findall(r'register_tool\(name="(secure_input_[a-z_]+)"', PLUGIN_SOURCE))
SKILL_NAMES = [name for name, _ in BUNDLED_SKILLS]


def _frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, f"{path} has no frontmatter"
    return yaml.safe_load(match.group(1)), text[match.end():]


def test_registered_skills_are_exactly_the_skill_folders():
    assert SKILL_NAMES == ["human-check", "saved-credentials"]
    folders = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir())
    assert sorted(SKILL_NAMES) == folders


def test_load_check_expects_every_bundled_skill():
    import importlib.util
    spec = importlib.util.spec_from_file_location("plugin_load_check", SKILLS_DIR.parent / "scripts" / "plugin_load_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SKILLS == sorted(f"secure-input:{name}" for name in SKILL_NAMES)
    assert set(REGISTERED_TOOLS) <= set(re.findall(r'"(secure_input_[a-z_]+)"', module.CHILD))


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
    named = set(re.findall(r"secure_input_[a-z_]+", body))
    assert named, f"{name} names no tool of this plugin"
    assert named <= REGISTERED_TOOLS, named - REGISTERED_TOOLS


def test_saved_credentials_skill_routes_the_inventory_tool():
    _meta, body = _frontmatter(SKILLS_DIR / "saved-credentials" / "SKILL.md")
    for needed in ("secure_input_inventory", "browser_vault action=list", "secure_input_check",
                   "secure_input_vault_unlock", "secure-input list"):
        assert needed in body, needed
    # Both keychain rows are read by name without opening them, locked or not: never offer an unlock to count one.
    assert "secure_input_keychain_unlock" not in body
    assert "keychain" in body and "never opened" in body and "no site address or login id" in body


def test_saved_credentials_skill_wraps_masked_ids_in_backticks():
    # Matches INVENTORY_DESCRIPTION in secure_input/plugin.py: Slack reads a bare *** as emphasis.
    _meta, body = _frontmatter(SKILLS_DIR / "saved-credentials" / "SKILL.md")
    assert "inside backticks" in body
    assert "`ex***@example.com`" in body
    assert "exactly as returned" not in body


def test_skills_point_at_each_other_by_qualified_name():
    _m, human = _frontmatter(SKILLS_DIR / "human-check" / "SKILL.md")
    _m, saved = _frontmatter(SKILLS_DIR / "saved-credentials" / "SKILL.md")
    assert "secure-input:saved-credentials" in human
    assert "secure-input:human-check" in saved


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


def test_human_check_reads_submitted_as_sent_not_signed_in():
    _m, human = _frontmatter(SKILLS_DIR / "human-check" / "SKILL.md")
    assert "| `submitted` |" in human and "It does not mean signed in" in human
    assert "| `ok` |" not in human and "`rejected`" not in human and "returns `ok`" not in human
    assert "Never read a field's value or screenshot the page after the submit" in human
    assert "do not call again (the account can get locked)" in human
