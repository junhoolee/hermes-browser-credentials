#!/usr/bin/env python3
"""Load this repository as a Hermes plugin in a throwaway HERMES_HOME and list what it registered.

    ~/.hermes/hermes-agent/.venv/bin/python scripts/plugin_load_check.py

Creates ``<tmp>/hermes`` with ``config.yaml`` (``plugins.enabled: [browser-credentials]``) and a symlink
``plugins/browser-credentials -> <repo>``, then runs Hermes' own plugin loader in a child process with
``HOME`` and ``HERMES_HOME`` pointed at the temp folder (the real ``~/.hermes`` is never read for
config and never written). Prints one JSON line and exits non-zero if anything is missing.
"""

from __future__ import annotations

import json
import os
import pwd
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)  # not $HOME: tests point HOME at a temp folder
HERMES_AGENT = Path(os.environ.get("BROWSER_CREDENTIALS_HERMES_AGENT_DIR") or _REAL_HOME / ".hermes" / "hermes-agent")

CHILD = r"""
import json, sys
from hermes_cli.plugins import discover_plugins, get_plugin_manager, get_plugin_command_handler
discover_plugins(force=True)
mgr = get_plugin_manager()
from tools.registry import registry
tools = {}
for name in ("browser_credentials_check", "browser_credentials_request", "browser_credentials_enter_code", "browser_credentials_unlock",
             "browser_credentials_inventory", "browser_credentials_lock", "browser_credentials_login",
             "browser_credentials_human_check"):
    entry = registry.get_entry(name, scope=mgr.scope_key)
    tools[name] = None if entry is None else entry.toolset
loaded = {k: bool(v.enabled) for k, v in mgr._plugins.items() if k == "browser-credentials"}
errors = {k: str(getattr(v, "error", "") or "") for k, v in mgr._plugins.items()
          if k == "browser-credentials" and getattr(v, "error", None)}
hooks = sorted(h for h, cbs in getattr(mgr, "_hooks", {}).items() if any("browser_credentials" in getattr(cb, "__module__", "") or "browser_credentials" in getattr(getattr(cb, "__self__", None), "__module__", "") for cb in cbs))
# Hermes' own pre_tool_call directive path (what the tool executor consults before dispatch).
from hermes_cli.plugins import _get_pre_tool_call_directive_details as directive
def d(args):
    r = directive("browser_vault", args)
    return None if r is None or getattr(r, "action", None) is None else [r.action, (r.message or "")[:60]]
__import__("importlib").import_module("tools.browser_vault_tool")  # registers browser_vault (the loader alone does not import Hermes' tools)
# One saved item of each kind in this temp HERMES_HOME's vault (fake values): the fill block asks Hermes' list for the kind.
from agent.vault_store import get_vault_store
_store = get_vault_store()
_site = "https://login.example.invalid"
saved = {
    "login": _store.add_item("login", "example-login", {"identifier_type": "email", "identifier": "example-user@example.invalid",
                                                        "password": "hermes-secure-input-test-pw"}, origin=_site).id,
    "payment": _store.add_item("payment", "example-card", {"card_number": "4111111111111111", "exp_month": "01",
                                                           "exp_year": "2099", "cvc": "000"}, origin=_site).id,
    "address": _store.add_item("address", "example-address", {"address_line1": "1 Example Road", "city": "Example",
                                                              "postal_code": "00000", "country": "XX"}, origin=_site).id,
}
import time as _time
_t0 = _time.monotonic()
_fill_login = d({"action": "fill", "handle": saved["login"]})
fill_check_seconds = round(_time.monotonic() - _t0, 4)
directives = {"enter_code": d({"action": "enter_code"}), "enter_code_handle": d({"action": "enter_code", "handle": "v1"}),
              "save_login": d({"action": "save_login"}), "fill": d({"action": "fill", "handle": "v1"}),
              "fill_login": _fill_login, "fill_payment": d({"action": "fill", "handle": saved["payment"]}),
              "fill_address": d({"action": "fill", "handle": saved["address"]}),
              "list": d({"action": "list"}),
              "unlock_bitwarden": d({"action": "unlock", "backend": "bitwarden"}),
              "unlock_onepassword": d({"action": "unlock", "backend": "onepassword"})}
# The plugin's own ctx.dispatch_tool: Hermes' handler answers (no browser here: an unknown handle), not the hook.
from hermes_cli.plugins_context import PluginContext
raw = PluginContext(mgr._plugins["browser-credentials"].manifest, mgr).dispatch_tool(
    "browser_vault", {"action": "fill", "handle": "hermes-secure-input-test-none"})
plugin_fill = {"blocked": "browser-credentials:" in raw, "reached_handler": "No vault item" in raw}
# The usage log (docs/protocol.md 11.12) through Hermes' real tool path: the agent's direct fill leaves one login_use
# line (blocked, or let through when the block is off), the plugin's own ctx.dispatch_tool leaves none. An unknown
# handle keeps Hermes' fill from opening a browser.
import os as _os
from pathlib import Path as _Path
def _vias():
    p = _Path(_os.environ["HERMES_HOME"]) / "logs" / "secure-input.jsonl"
    lines = [json.loads(t) for t in p.read_text().splitlines() if t.strip()] if p.exists() else []
    return [x["detail"].get("via") for x in lines if x.get("event") == "login_use"]
import model_tools
_none = {"action": "fill", "handle": "hermes-secure-input-test-none"}
_n0 = len(_vias())
model_tools.handle_function_call("browser_vault", dict(_none), task_id="si-load")
_n1 = len(_vias())
PluginContext(mgr._plugins["browser-credentials"].manifest, mgr).dispatch_tool("browser_vault", dict(_none))
usage_lines = {"agent_fill": _vias()[_n0:_n1], "plugin_fill": _vias()[_n1:]}
print(json.dumps({"plugins": loaded, "errors": errors, "tools": tools,
                  "command_browser_credentials": get_plugin_command_handler("browser-credentials") is not None,
                  "hooks": hooks,
                  "slack_actions": [repr(a) for a, _cb, plugin in getattr(mgr, "_slack_action_handlers", []) if plugin == "browser-credentials"],
                  "directives": directives, "plugin_fill": plugin_fill, "fill_check_seconds": fill_check_seconds,
                  "usage_lines": usage_lines,
                  "skills": {q: str(e["path"]) for q, e in sorted(getattr(mgr, "_plugin_skills", {}).items())
                             if e.get("plugin_key") == "browser-credentials"}}, ensure_ascii=False))
"""

# Every skill in browser_credentials.plugin.BUNDLED_SKILLS, qualified and sorted (tests/test_bundled_skills.py keeps them equal).
SKILLS = ["browser-credentials:credential-save", "browser-credentials:human-check",
          "browser-credentials:saved-credentials", "browser-credentials:secrets-in-commands",
          "browser-credentials:vault-open-lock"]

CONFIG_ON = "plugins:\n  enabled:\n    - browser-credentials\n"
CONFIG_OFF = CONFIG_ON + ("  entries:\n    browser-credentials:\n      settings:\n        intercept_core_code_prompt: false\n"
                          "        intercept_core_save_login: false\n        intercept_core_unlock: false\n"
                          "        intercept_core_fill: false\n")


def run(config_text: str) -> dict | None:
    with tempfile.TemporaryDirectory(prefix="si-load-") as tmp:
        home = Path(tmp)
        hermes = home / ".hermes"
        (hermes / "plugins").mkdir(parents=True)
        (hermes / "plugins" / "browser-credentials").symlink_to(REPO, target_is_directory=True)
        (hermes / "config.yaml").write_text(config_text)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HERMES_", "BROWSER_CREDENTIALS_", "SECURE_INPUT_"))}
        env.update(HOME=str(home), HERMES_HOME=str(hermes), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONPATH=str(HERMES_AGENT), BROWSER_CREDENTIALS_TAILSCALE_BIN="/usr/bin/false")
        proc = subprocess.run([sys.executable, "-c", CHILD], cwd=str(HERMES_AGENT), env=env, capture_output=True,
                              text=True, timeout=180)
        line = (proc.stdout.strip().splitlines() or [""])[-1]
        print(line)
        if proc.returncode != 0:
            print(proc.stderr[-4000:], file=sys.stderr)
            return None
        return json.loads(line)


def main() -> int:
    on = run(CONFIG_ON)
    off = run(CONFIG_OFF)
    if on is None or off is None:
        print("RESULT: FAIL")
        return 1
    dir_on, dir_off = on["directives"], off["directives"]
    ok = (on["plugins"].get("browser-credentials") is True
          and on["tools"] == {"browser_credentials_check": "browser_credentials", "browser_credentials_request": "browser_credentials",
                              "browser_credentials_enter_code": "browser_credentials", "browser_credentials_unlock": "browser_credentials",
                              "browser_credentials_inventory": "browser_credentials", "browser_credentials_lock": "browser_credentials",
                              "browser_credentials_login": "browser_credentials",
                              "browser_credentials_human_check": "browser_credentials"}
          and on["command_browser_credentials"]
          and sorted(on["hooks"]) == ["post_tool_call", "pre_tool_call", "transform_terminal_output",
                                      "transform_tool_result"]
          and dir_on["unlock_bitwarden"] and dir_on["unlock_bitwarden"][0] == "block"
          and dir_on["unlock_onepassword"] is None
          and dir_on["enter_code"] and dir_on["enter_code"][0] == "block"
          and dir_on["save_login"] and dir_on["save_login"][0] == "block"
          and dir_on["enter_code_handle"] and dir_on["enter_code_handle"][0] == "block" and dir_on["fill"] and dir_on["fill"][0] == "block" and dir_on["list"] is None
          and dir_on["fill_login"] == dir_on["fill"] and dir_on["fill_payment"] is None and dir_on["fill_address"] is None
          and on["plugin_fill"] == {"blocked": False, "reached_handler": True}
          and on["usage_lines"] == {"agent_fill": ["core_blocked"], "plugin_fill": []}
          and off["usage_lines"] == {"agent_fill": ["core_direct"], "plugin_fill": []}
          and list(on.get("skills", {})) == SKILLS
          and all(Path(on["skills"][q]).is_file() for q in SKILLS)
          and all(v is None for v in dir_off.values()))
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
