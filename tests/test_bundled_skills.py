"""The skill shipped with the plugin: the file exists, its frontmatter matches what ``register`` passes,
every tool it names is one this plugin registers, and a core without ``register_skill`` still loads."""

import re

import yaml

from secure_input import plugin
from secure_input.plugin import BUNDLED_SKILLS, SKILLS_DIR, _register_skills


def _frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, f"{path} has no frontmatter"
    return yaml.safe_load(match.group(1)), text[match.end():]


def test_each_bundled_skill_file_matches_its_registration():
    assert [name for name, _ in BUNDLED_SKILLS] == ["human-check"]
    for name, description in BUNDLED_SKILLS:
        meta, _body = _frontmatter(SKILLS_DIR / name / "SKILL.md")
        assert meta["name"] == name
        assert meta["description"] == description
        assert len(description) <= 60


def test_human_check_names_only_tools_this_plugin_registers():
    _meta, body = _frontmatter(SKILLS_DIR / "human-check" / "SKILL.md")
    named = set(re.findall(r"`(secure_input_[a-z_]+)`", body))
    registered = set(re.findall(r'register_tool\(name="(secure_input_[a-z_]+)"',
                                (SKILLS_DIR.parent / "secure_input" / "plugin.py").read_text(encoding="utf-8")))
    assert named and named <= registered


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
    assert "skill human-check not registered" in caplog.text
