"""When ``ctx.get_config`` gives nothing, the plugin reads its settings where Hermes keeps them:
``plugins.entries.secure-input.settings.<key>`` in the profile's ``config.yaml``."""

from pathlib import Path


from secure_input.plugin import SecureInput


class NoConfigCtx:
    plugin_id = "secure-input"
    profile_name = "default"

    def get_config(self, key, default=None):
        return None


def _home_with(monkeypatch, tmp_path: Path, yaml_text: str) -> None:
    home = tmp_path / "hermes-home"
    home.mkdir()
    (home / "config.yaml").write_text(yaml_text, encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))


def test_fallback_reads_the_settings_mapping(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path,
               "plugins:\n  entries:\n    secure-input:\n      settings:\n        open_timeout_seconds: 90\n")
    assert SecureInput(NoConfigCtx()).setting("open_timeout_seconds", 60) == 90


def test_fallback_ignores_a_key_directly_under_the_entry(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path,
               "plugins:\n  entries:\n    secure-input:\n      open_timeout_seconds: 90\n")
    assert SecureInput(NoConfigCtx()).setting("open_timeout_seconds", 60) == 60


def test_fallback_uses_the_default_when_settings_is_not_a_mapping(monkeypatch, tmp_path):
    _home_with(monkeypatch, tmp_path,
               "plugins:\n  entries:\n    secure-input:\n      settings: 90\n")
    assert SecureInput(NoConfigCtx()).setting("open_timeout_seconds", 60) == 60
