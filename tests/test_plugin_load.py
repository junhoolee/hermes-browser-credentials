"""Criterion 2 (and the real hook path of criteria 6/12): Hermes' own plugin loader registers the
tools, the command, the hook and the Slack ack, and Hermes' own ``pre_tool_call`` directive path
blocks every ``enter_code`` (with or without a handle), ``save_login`` and ``fill`` only while the settings are on.
The plugin's own ``ctx.dispatch_tool`` does not pass that hook (criterion 2-4)."""

import json
import subprocess
import sys

from conftest import REPO_ROOT

TOOLS = {"browser_credentials_check": "browser_credentials", "browser_credentials_request": "browser_credentials",
         "browser_credentials_enter_code": "browser_credentials", "browser_credentials_unlock": "browser_credentials",
         "browser_credentials_inventory": "browser_credentials", "browser_credentials_lock": "browser_credentials",
         "browser_credentials_login": "browser_credentials", "browser_credentials_human_check": "browser_credentials"}


def test_hermes_loader_registers_tools_command_and_hook():
    proc = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "plugin_load_check.py")],
                          capture_output=True, text=True, timeout=400)
    assert proc.returncode == 0, proc.stdout + proc.stderr[-2000:]
    on, off = (json.loads(line) for line in proc.stdout.splitlines()[:2])
    assert on["plugins"] == {"browser-credentials": True} and on["errors"] == {}
    assert on["tools"] == TOOLS
    assert on["command_browser_credentials"] is True and sorted(on["hooks"]) == ["post_tool_call", "pre_tool_call",
                                                                                  "transform_terminal_output",
                                                                                  "transform_tool_result"]
    assert on["slack_actions"] == ["'browser_credentials_open'"]
    names = ("credential-save", "human-check", "saved-credentials", "secrets-in-commands", "vault-open-lock")
    assert list(on["skills"]) == [f"browser-credentials:{name}" for name in names]
    for name in names:
        assert on["skills"][f"browser-credentials:{name}"].endswith(f"skills/{name}/SKILL.md")
    d = on["directives"]
    assert d["enter_code"][0] == "block" and d["enter_code"][1].startswith("browser-credentials: browser_vault enter_code is")
    assert d["enter_code_handle"] == d["enter_code"]  # a handle does not get past the hook
    assert d["save_login"][0] == "block"
    assert d["fill"][0] == "block" and d["fill"][1].startswith("browser-credentials: browser_vault fill is")
    # A saved login is blocked; a saved payment card or address passes (Hermes' list gives the kind).
    assert d["fill_login"] == d["fill"] and d["fill_payment"] is None and d["fill_address"] is None
    assert 0 <= on["fill_check_seconds"] < 5  # the hook runs in a 30 s worker thread; the list call is quick
    assert d["list"] is None
    assert d["unlock_bitwarden"][0] == "block"
    assert d["unlock_bitwarden"][1].startswith("browser-credentials: browser_vault unlock for Bitwarden")
    assert d["unlock_onepassword"] is None
    assert off["directives"] == {"enter_code": None, "enter_code_handle": None, "save_login": None, "fill": None,
                                 "fill_login": None, "fill_payment": None, "fill_address": None, "list": None, "unlock_bitwarden": None, "unlock_onepassword": None}
    # The plugin's own ctx.dispatch_tool reaches Hermes' handler even while the hook blocks the agent's fill.
    assert on["plugin_fill"] == {"blocked": False, "reached_handler": True}
    assert proc.stdout.strip().endswith("RESULT: PASS")
