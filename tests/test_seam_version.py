"""Seam 9: version 0.9.0. ``plugin.yaml`` says 0.9.0 and its description has one sentence for each feature.
Its tools and hooks are checked against the registration in test_protocol_doc_keychain_requests.py and test_usage_core.py.
0.9.0 renamed the plugin to browser-credentials; 0.8.0 changed one sentence: the login tool types and submits; the agent reads from the page whether it is signed in.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YAML = (ROOT / "plugin.yaml").read_text(encoding="utf-8")


def test_the_version_is_0_9_2():
    assert "version: 0.9.2\n" in YAML


def test_the_description_names_the_five_login_features():
    description = YAML.split("description:", 1)[1].split("\n", 1)[0]
    for words in ("types and submits a saved login", "reads from the page whether it is signed in", "usage log",
                  "where each saved login may be used", "remaining login sessions", "enabled_stores"):
        assert words in description, words
    assert "logs in to a site in one call" not in description
