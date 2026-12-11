"""Hermes' own browser keeps no login session after it closes (docs/protocol.md 11.15, condition 5-4).

Optional: runs only where the Hermes checkout and its Chromium can be loaded (else skip). In a temp ``HERMES_HOME``
with no ``browser.user_data_dir`` the core picks a throwaway profile folder (``tools/browser_session.py``
``_launch_target``, ``tools/browser_launcher.py`` ``_default_user_data_dir``). The test gets a cookie from a local
server on 127.0.0.1, closes the browser the core's way (``stop_browser``), opens it again with the same key and
expects 0 cookies. If a core update starts keeping the profile, this fails.
"""

from __future__ import annotations

import http.server
import json
import socketserver
import threading
import time

import pytest

COOKIE = "hermes-secure-input-test-core-cookie"


def _core():
    try:
        try:  # Hermes 1.0.0 keeps the browser launcher and session in browser/, older ones in tools/
            from browser import launcher as browser_launcher, session as browser_session
        except ImportError:
            from tools import browser_launcher, browser_session
        from hermes_cli.browser_runtime import chromium_executable
        from websockets.sync.client import connect
    except Exception as exc:  # health: allow BLE001 - no Hermes checkout here
        pytest.skip(f"Hermes core not importable ({type(exc).__name__})")
    exe = chromium_executable()
    if not exe:
        pytest.skip("no Chromium for Hermes' browser on this machine")
    return browser_launcher, browser_session, connect


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><title>t</title><p>ok</p>"
        self.send_response(200)
        self.send_header("Set-Cookie", f"{COOKIE}=1; Max-Age=86400; Path=/")
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class _Cdp:
    def __init__(self, connect, url):
        self.ws = connect(url, open_timeout=20, max_size=None)
        self.n = 0

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        deadline = time.time() + 30
        while time.time() < deadline:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(msg["error"].get("message"))
                return msg.get("result") or {}
        raise TimeoutError(method)

    def test_cookies(self):
        return [c for c in self.call("Storage.getCookies").get("cookies", []) if c.get("name") == COOKIE]

    def close(self):
        self.ws.close()


def test_hermes_browser_forgets_cookies_when_it_closes(tmp_path, monkeypatch):
    launcher, session, connect = _core()
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    key, kwargs, shared = session._launch_target("hermes-secure-input-test-cookies")
    assert shared is False and "user_data_dir" not in kwargs  # no fixed profile folder in a fresh home

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/set"
    try:
        browser, err = launcher.launch_chromium(key, headed=False, **kwargs)
        assert browser is not None, err
        first_dir = browser.user_data_dir
        assert browser.ephemeral is True and first_dir.startswith(str(home))
        cdp = _Cdp(connect, browser.cdp_url)
        try:
            cdp.call("Target.createTarget", url=url)
            got = []
            for _ in range(50):
                got = cdp.test_cookies()
                if got:
                    break
                time.sleep(0.2)
            assert len(got) == 1 and got[0]["expires"] > time.time()  # a persistent cookie, as a login keeps
        finally:
            cdp.close()
        launcher.stop_browser(key)
        # The mechanism: closing removes the profile folder (and with it the Cookies file). Measured: a kept folder
        # stopped the same way does not always have the cookie on disk yet, so the reopen check below alone would
        # not catch a core that starts keeping the folder; this line does.
        assert not __import__("os").path.exists(first_dir)

        browser, err = launcher.launch_chromium(key, headed=False, **kwargs)
        assert browser is not None, err
        cdp = _Cdp(connect, browser.cdp_url)
        try:
            assert cdp.test_cookies() == []
        finally:
            cdp.close()
        launcher.stop_browser(key)
    finally:
        try:
            launcher.stop_browser(key)
        finally:
            srv.shutdown()
