"""Seams 1 and 2 at ``pre_tool_call`` (docs/protocol.md 11.14, criterion 6-5): the agent's own ``browser_vault``.

* Without ``hermes_vault`` in ``enabled_stores`` (a password-manager app may remain) ``list``, ``fill``,
  ``save_login`` and ``enter_code`` are blocked, whatever the ``intercept_core_*`` settings say. The answer points to
  the login and list tools when an app remains, and to the Aside browser when no core login store is left.
* With ``hermes_vault`` the store check lets them through to the other settings.
* A blocked ``fill`` or ``enter_code`` on a saved login leaves exactly one ``login_use`` line (``via`` ``core_blocked``),
  whichever check blocked it; Hermes' ``post_tool_call`` (status ``blocked``) adds none.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import usage
from browser_credentials.plugin import BrowserCredentials
from test_login_flow_plugin import saved_login
from test_plugin import FakeCtx

PROFILES = {"aside_only": ["aside_vault"], "aside_and_app": ["aside_vault", "bitwarden"],
            "with_hermes_vault": ["hermes_vault", "aside_vault"]}
ACTIONS = ("list", "fill", "save_login", "enter_code")
INTERCEPT_OFF = {"intercept_core_fill": False, "intercept_core_code_prompt": False,
                 "intercept_core_save_login": False, "intercept_core_unlock": False}
# The 12 cells: is the call blocked by the store check?
TABLE = {(p, a): p != "with_hermes_vault" for p in PROFILES for a in ACTIONS}


def make(hermes_root, settings):
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' browser_vault with the tool registry
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: settings.get(k, d),
                       hermes_root=lambda: str(hermes_root))


def uses(hermes_root) -> list:
    return usage.read_uses(str(hermes_root), "default")


@pytest.mark.parametrize("profile", sorted(PROFILES))
@pytest.mark.parametrize("action", ACTIONS)
def test_the_twelve_cells_with_every_intercept_setting_off(hermes_root, profile, action):
    svc = make(hermes_root, dict(INTERCEPT_OFF, enabled_stores=PROFILES[profile]))
    got = svc.pre_tool_call("browser_vault", {"action": action, "handle": "example-handle"}, task_id="t1")
    blocked = got is not None and got.get("action") == "block" and "`enabled_stores`" in got.get("message", "")
    assert blocked is TABLE[(profile, action)]


@pytest.mark.parametrize("action", ACTIONS)
def test_an_app_left_points_to_the_login_and_list_tools(hermes_root, action):
    svc = make(hermes_root, {"enabled_stores": PROFILES["aside_and_app"]})
    message = svc.pre_tool_call("browser_vault", {"action": action})["message"]
    assert "browser_credentials_login" in message and "browser_credentials_inventory" in message
    assert "Aside 브라우저" not in message and "`bitwarden`" in message


@pytest.mark.parametrize("action", ACTIONS)
def test_no_core_login_store_points_to_the_aside_browser(hermes_root, action):
    message = make(hermes_root, {"enabled_stores": PROFILES["aside_only"]}).pre_tool_call(
        "browser_vault", {"action": action})["message"]
    assert "Aside 브라우저" in message and "browser_credentials_login" not in message


def hermes_post(svc, args, block):
    return svc.post_tool_call(tool_name="browser_vault", args=args, result=json.dumps({"error": block["message"]}),
                              status="blocked", error_type="plugin_block", error_message=block["message"],
                              task_id="t1")


SEAM2 = {"store_check_app_left": ({"enabled_stores": ["aside_vault", "bitwarden"]}, "store_disabled"),
         "store_check_wrong": ({"enabled_stores": "aside_vault"}, "config_error"),
         "intercept": ({}, "direct_call_blocked")}


@pytest.mark.parametrize("case", sorted(SEAM2))
@pytest.mark.parametrize("action", ("fill", "enter_code"))
def test_a_blocked_fill_or_code_leaves_one_line_whichever_check_blocked_it(hermes_root, canary, case, action):
    settings, reason = SEAM2[case]
    meta = saved_login(canary, otp_seed="JBSWY3DPEHPK3PXP")
    svc = make(hermes_root, settings)
    args = {"action": action, "handle": meta.id}
    block = svc.pre_tool_call("browser_vault", args, task_id="t1")
    assert block["action"] == "block" and block["message"].startswith("browser-credentials:")
    hermes_post(svc, args, block)
    [line] = uses(hermes_root)
    d = line["detail"]
    assert d["via"] == "core_blocked" and d["action"] == action and d["reason"] == reason
    assert d["outcome"] == "refused" and canary not in json.dumps(line)


@pytest.mark.parametrize("action", ("list", "save_login"))
def test_a_blocked_list_or_save_login_writes_no_use_line(hermes_root, action):
    svc = make(hermes_root, {"enabled_stores": ["aside_vault"]})
    args = {"action": action}
    hermes_post(svc, args, svc.pre_tool_call("browser_vault", args, task_id="t1"))
    assert uses(hermes_root) == []
