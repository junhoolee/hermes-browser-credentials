"""Where the parts of 0.9.0 meet (contract 6-7): the checks no single part could run on its own.

1. The registered tools and hooks are the ones ``plugin.yaml`` lists: 8 tools, 4 hooks.
2. The read guard of ``pre_tool_call`` never blocks the plugin's own tools, and Hermes' ``browser_vault`` checks still
   run behind it.
3. The login tool's page script marks a password field with ``data-bc-secret``; after the page turns that field into a
   text field (a "show password" button), the human check's screenshot is skipped as ``skipped_plain_secret``. The
   same page without the login tool's read is captured, so the mark is what decides.
4. After ``browser_credentials_lock`` locked Bitwarden, a login request with the Bitwarden row is refused
   ``bitwarden_locked`` before any link.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest
import yaml

from browser_credentials import login_flow, plugin as plugin_mod, read_guard, vault_tools
from test_bitwarden_precheck import LOCKED_NOTE, core_session, login_args, refused_before_link  # noqa: F401
from test_human_check_tool import Q_CAPTCHA, ask, captures, wire
from test_login_pages_two_languages import IDENTIFIER, LoginPageServer, _chromium, _Page
from test_plugin import env, everything_sent  # noqa: F401  (fixture reuse)
from test_screen_capture import PNG_MAGIC
from test_store_bitwarden import BwWorld

REPO = Path(__file__).resolve().parent.parent
PLUGIN_TOOLS = ("browser_credentials_unlock", "browser_credentials_lock", "browser_credentials_human_check",
                "browser_credentials_check", "browser_credentials_request", "browser_credentials_enter_code",
                "browser_credentials_inventory", "browser_credentials_login")


class _Ctx:
    def __init__(self):
        self.tools, self.hooks = {}, []

    def register_tool(self, name, **_kw):
        self.tools[name] = _kw

    def register_hook(self, name, _cb):
        self.hooks.append(name)

    def __getattr__(self, _name):
        return lambda *a, **k: None


def test_registered_tools_and_hooks_are_the_manifest():
    manifest = yaml.safe_load((REPO / "plugin.yaml").read_text())
    assert manifest["provides_tools"] == ["browser_credentials_check", "browser_credentials_request",
                                          "browser_credentials_enter_code", "browser_credentials_unlock",
                                          "browser_credentials_lock", "browser_credentials_inventory",
                                          "browser_credentials_login", "browser_credentials_human_check"]
    assert manifest["provides_hooks"] == ["pre_tool_call", "post_tool_call", "transform_terminal_output",
                                          "transform_tool_result"]
    ctx = _Ctx()
    plugin_mod.register(ctx)
    assert sorted(ctx.tools) == sorted(manifest["provides_tools"])
    assert sorted(ctx.hooks) == sorted(manifest["provides_hooks"])


# -- 2. the read guard beside the browser_vault checks ----------------------------------------------------------------

def test_read_guard_lets_the_plugin_tools_through_and_keeps_the_vault_checks(env):  # noqa: F811
    svc = env()
    for name in PLUGIN_TOOLS:
        args = {"target": "bitwarden", "check": "captcha", "question": "x", "handle": "v1"}
        assert name not in read_guard.JUDGED
        assert read_guard.guard_tool_call(svc, name, args) is None
        assert svc.pre_tool_call(tool_name=name, args=args, task_id="t") is None
    # Hermes' browser_vault: the plugin's own blocks still answer behind the guard's branch
    assert svc.pre_tool_call(tool_name="browser_vault", args={"action": "save_login"})["action"] == "block"
    assert svc.pre_tool_call(tool_name="browser_vault",
                             args={"action": "unlock", "backend": "bitwarden"})["action"] == "block"
    assert svc.pre_tool_call(tool_name="browser_vault", args={"action": "list"}) is None
    # and a terminal call that prints the Hermes home's auth file is the guard's own block
    blocked = svc.pre_tool_call(tool_name="terminal", args={"command": f"cat {svc.hermes_root()}/auth.json"})
    assert blocked is not None and blocked["action"] == "block"


# -- 3. data-bc-secret from the login tool's read to the human check's capture ----------------------------------------

class _PageExec:
    """Hermes' ``browser_exec`` on one live headless tab: ``js`` runs in that tab, ``capture_screenshot`` writes a
    small PNG (the screenshot itself is not what this test checks)."""

    def __init__(self, page):
        self.page, self.calls, self.shots = page, [], []

    def __call__(self, args: dict, task_id=None) -> str:
        self.calls.append((dict(args), task_id))
        out = io.StringIO()

        def shot(path=None, full=False, max_dim=None):
            self.shots.append(str(path))
            with open(path, "wb") as f:
                f.write(PNG_MAGIC + b"example")
            return str(path)

        with contextlib.redirect_stdout(out):
            exec(args["code"], {"js": self.page.js, "capture_screenshot": shot})  # noqa: S102
        return json.dumps({"success": True, "exit_code": 0, "output": out.getvalue()})


@pytest.fixture(scope="module")
def live_page(tmp_path_factory):
    exe = _chromium()
    srv = LoginPageServer(lambda *_a: False)
    srv.start()
    page = _Page(exe, tmp_path_factory.mktemp("chromium-profile"))
    try:
        yield page, srv
    finally:
        page.close()
        srv.stop()


SHOW_PASSWORD = ("(() => { const p = document.querySelector('#p'); p.value = %s; p.removeAttribute('autocomplete');"
                 " p.type = 'text'; return p.type; })()")


@pytest.mark.parametrize("read_first,capture", [(True, "skipped_plain_secret"), (False, "attached")])
def test_login_tool_mark_makes_the_human_check_skip_a_shown_password(env, live_page, canary,  # noqa: F811
                                                                     read_first, capture):
    page, srv = live_page
    password = "browser-credentials-test-" + canary
    page.open(srv.url(1))
    if read_first:  # the login tool read this screen (its page script marks the password field)
        state = page.js(login_flow._script(login_flow.PROBE_JS, {"identifier": IDENTIFIER, "identifier_selector": None}))
        assert isinstance(state, dict) and state["pw"] is True
        assert page.js("document.querySelector('#p').getAttribute('data-bc-secret')") == "1"
    assert page.js(SHOW_PASSWORD % json.dumps(password)) == "text"
    svc = env()
    exec_ = wire(svc, _PageExec(page))
    res = ask(svc, "captcha", Q_CAPTCHA)
    assert res["capture"] == capture, res
    if read_first:  # no screenshot was taken, no file was left
        assert exec_.shots == [] and list(captures(svc).glob("*.png")) == []
    else:
        assert len(exec_.shots) == 1
    assert password not in everything_sent(svc, [json.dumps(res)]) + json.dumps(exec_.calls)


# -- 4. Bitwarden locked by the plugin, then a login request ---------------------------------------------------------

def test_request_after_bitwarden_lock_is_refused_locked(env, tmp_path, monkeypatch, core_session, hermes_root,  # noqa: F811
                                                        fake_tailscale):
    world = BwWorld(tmp_path, monkeypatch)
    core_session()
    svc = env()
    locked = json.loads(vault_tools.tool_lock(svc, {"target": "bitwarden"}))
    assert locked["status"] == "locked" and locked["state_after"] == "locked"
    assert world.fake.state() == "locked"
    res = json.loads(svc.tool_request(login_args(stores=[{"store": "bitwarden"}])))
    refused_before_link(svc, hermes_root, fake_tailscale, res)
    assert res["error_code"] == "bitwarden_locked" and res["note"] == LOCKED_NOTE
    assert [c["argv"][0] for c in world.fake.calls()] == ["lock", "status"]  # the lock tool's own calls only
