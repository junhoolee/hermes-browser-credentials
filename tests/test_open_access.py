"""Who may open the link: whoever can reach the unguessable path through the tailnet.

The server does not look at which Tailscale account sent a request; the tailnet access rules (ACL)
decide who can reach the link. Extra request headers change nothing, and plugin settings the plugin
does not know are ignored.
"""

from __future__ import annotations

import json
import os

from starlette.testclient import TestClient

from helpers.browser_client import BrowserClient
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec
from test_lifecycle import FakeClock

PORT = 45681
HOST = "box.example-tailnet.ts.net"
API_ARGS = {"kind": "api_key", "purpose": "Exa 검색 도구 키 등록", "label": "Exa API key", "env_var": "EXA_API_KEY"}


def in_process_server(spec_dict, static_dir):
    ctx = ServerContext(RequestSpec.from_dict(spec_dict()), token="T" + os.urandom(24).hex(),
                        request_id=os.urandom(16).hex(), static_dir=static_dir, public_host=HOST, port=PORT,
                        clock=FakeClock())
    http = TestClient(create_app(ctx), base_url=f"http://127.0.0.1:{PORT}")
    return ctx, http, f"http://127.0.0.1:{PORT}/{ctx.token}/"


def test_open_without_any_added_header_is_200(spec_dict, static_dir):
    ctx, http, base = in_process_server(spec_dict, static_dir)
    r = BrowserClient(base, client=http).open()
    assert r.status_code == 200, r.text
    assert ctx.lc.state == "opened"


def test_open_with_an_unknown_extra_header_is_200(spec_dict, static_dir):
    ctx, http, base = in_process_server(spec_dict, static_dir)
    r = http.post(base + "api/open", content="{}",
                  headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{PORT}",
                           "X-Any-Header": "anyone@example.com"})
    assert r.status_code == 200, r.text
    assert ctx.lc.state == "opened"


def test_request_server_listens_only_on_loopback(spec_dict, static_dir, fake_tailscale):
    """With no account check left, the listener must stay on 127.0.0.1: only Tailscale Serve reaches it."""
    import shutil
    import subprocess

    import pytest

    from browser_credentials.launcher import start_request
    from browser_credentials.serve import ServeManager

    lsof = shutil.which("lsof") or ("/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else None)
    if lsof is None:
        pytest.skip("lsof not available")
    h = start_request(RequestSpec.from_dict(spec_dict()), static_dir=static_dir,
                      serve=ServeManager(bin=str(fake_tailscale.bin)))
    try:
        out = subprocess.run([lsof, "-nP", "-a", "-p", str(h.pid), "-iTCP", "-sTCP:LISTEN"],
                             capture_output=True, text=True, timeout=20).stdout
        listening = [ln.split()[8] for ln in out.splitlines()[1:] if ln.strip()]
        assert listening == [f"127.0.0.1:{h.port}"], out
    finally:
        h.cancel()


def test_unknown_plugin_setting_still_makes_a_request_the_browser_can_open(hermes_root, static_dir, fake_tailscale):
    from test_plugin import live_handle, make_plugin, run_bg

    svc = make_plugin(hermes_root, static_dir, fake_tailscale, settings={"some_removed_setting": ["x@example.com"]})
    t, box = run_bg(svc.tool_request, dict(API_ARGS))
    try:
        h = live_handle(svc)
        assert BrowserClient(h.local_url).open().status_code == 200
    finally:
        svc.cancel_all()
        t.join(15)
    assert json.loads(box["r"])["status"] == "cancelled"
