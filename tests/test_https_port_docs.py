"""0.6.0: the docs describe the setting ``https_port`` (default 10000) instead of a fixed port 443."""

from __future__ import annotations

import re

import pytest

from conftest import REPO_ROOT

README = (REPO_ROOT / "README.md").read_text()
README_KO = (REPO_ROOT / "README.ko.md").read_text()
PROTOCOL = (REPO_ROOT / "docs" / "protocol.md").read_text()
PLUGIN_YAML = (REPO_ROOT / "plugin.yaml").read_text()


def test_version_is_0_6_1_everywhere():
    assert "version: 0.9.1\n" in PLUGIN_YAML
    assert "describes version 0.9.1 of the plugin" in README
    assert "플러그인 0.9.1판" in README_KO


@pytest.mark.parametrize("text,words", [
    (README, ["0.6.0", "443", "10000", "https_port: 443", "ACL"]),
    (README_KO, ["0.6.0", "443", "10000", "https_port: 443", "ACL"]),
], ids=["en", "ko"])
def test_each_readme_has_the_upgrade_note_in_one_paragraph(text, words):
    paragraphs = [p for p in text.split("\n\n") if "0.6.0" in p and "https_port: 443" in p]
    assert paragraphs, "no upgrade note"
    assert all(w in paragraphs[0] for w in words)


@pytest.mark.parametrize("text", [README, README_KO], ids=["en", "ko"])
def test_each_readme_documents_the_setting(text):
    assert "settings.https_port" in text  # the hermes config set command
    assert re.search(r"\| `https_port` \|[^\n]*\| 10000 \|", text), "no https_port row in a settings table"


@pytest.mark.parametrize("text", [README, README_KO, PROTOCOL], ids=["en", "ko", "protocol"])
def test_no_fixed_443_commands_or_acl_examples_are_left(text):
    assert "--https=443" not in text
    assert "hermes-computer:443" not in text


@pytest.mark.parametrize("text", [README, README_KO], ids=["en", "ko"])
def test_the_acl_example_and_the_test_command_use_10000(text):
    assert '"hermes-computer:10000"' in text
    assert "serve --bg --https=10000 --set-path /browser-credentials-test" in text
    assert "serve --https=10000 --set-path /browser-credentials-test off" in text


@pytest.mark.parametrize("text", [README, README_KO, PROTOCOL], ids=["en", "ko", "protocol"])
def test_the_new_refusals_are_documented(text):
    assert "port_funnel_on" in text and "port_in_use" in text


@pytest.mark.parametrize("text", [README, README_KO], ids=["en", "ko"])
def test_the_old_funnel_off_paragraph_is_replaced_by_the_refusal(text):
    assert "If you switched on Funnel on port 443 yourself" not in text
    assert "사용자가 443번에 직접 켜 둔 Funnel이 있으면" not in text


def test_protocol_7_1_names_the_setting_and_the_link_form():
    assert "https_port" in PROTOCOL
    assert "https://<호스트>:<포트>/<토큰>/" in PROTOCOL
    assert "serve --bg --https=<포트> --set-path /<토큰>" in PROTOCOL
