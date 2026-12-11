"""The login tool reads a screen by its structure, not by its words (docs/protocol.md 13; the plugin's rule: no
selector by screen text).

Every screen the fake login pages (``tests/fixtures/login_pages``) show has a Japanese copy (``ja/``) and a German copy
(``de/``) with the same tags, attributes, ``name``, ``id`` and ``autocomplete``; only the text differs. The login
tool's own page script (:data:`browser_credentials.login_flow.PROBE_JS`) runs in a real Chromium on each screen of the
three versions, and the screen state it answers must be the same in all three and equal to :data:`EXPECTED`.

:data:`EXPECTED` is what the plugin's probe answered on the Korean and English pages before the change (0.9.0
``aeaaf6b``), except the screens that were recognised by their words only; those rows carry a comment and are listed
with the old and the new answer in the card's ``changed_expectations.md``.

Needs Hermes' Chromium (``hermes_cli.browser_runtime.chromium_executable``) and ``websockets``; else skipped.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from browser_credentials import login_flow

PAGES = Path(__file__).resolve().parent / "fixtures" / "login_pages"
sys.path.insert(0, str(PAGES))
from server import LoginPageServer  # noqa: E402

IDENTIFIER = "example-user@example.invalid"
LANGS = (None, "ja", "de")  # None: the Korean and English pages of the main table

# (screen, case, path after /c/NN/, script run in the page to show the screen the way the page's own code does)
SCREENS = [
    ("01-login", 1, "", ""),
    ("02-id", 2, "", ""),
    ("02-password", 2, "", "hide('#s1'); show('#s2');"),
    ("03-id", 3, "", ""),
    ("03-password", 3, "password", ""),
    ("04-new-password", 4, "", ""),
    ("05-no-form", 5, "", ""),
    ("06-iframe", 6, "", ""),
    ("07-login", 7, "", ""),
    ("07-code", 7, "", "hide('#f'); show('#c');"),
    ("08-login", 8, "", ""),
    ("08-code", 8, "", "hide('#f'); show('#c');"),
    ("09-error", 9, "", "fail();"),
    ("10-captcha", 10, "", "show('#cap');"),
    ("11-approval", 11, "", "hide('#f'); show('#wait');"),
    ("12-enter-only", 12, "", ""),
    ("13-stay", 13, "", "hide('#f'); show('#kmsi');"),
    ("14-chooser", 14, "", ""),
    ("15-busy", 15, "", "hide('#f'); show('#spin');"),
    ("16-expired", 16, "", "show('#expired');"),
]
KEYS = ("id_field", "id_filled", "pw", "pw_new_only", "otp", "otp_unlabeled", "captcha", "error", "chooser", "busy",
        "iframe", "secret_empty")


def _row(on: str = "", **extra) -> dict:
    out = {k: False for k in KEYS}
    out["secret_empty"] = True
    out.update({k: True for k in on.split()})
    out.update(extra)
    return out


EXPECTED = {
    "01-login": _row("id_field pw"),
    "02-id": _row("id_field"),
    "02-password": _row("pw"),
    "03-id": _row("id_field"),
    "03-password": _row("pw"),
    "04-new-password": _row("id_field pw pw_new_only"),
    "05-no-form": _row("id_field pw"),
    "06-iframe": _row("iframe"),
    "07-login": _row("id_field pw"),
    # Changed: the code field was found by its English name and label ("Verification code", totp); now only
    # autocomplete=one-time-code makes a field the code field Hermes knows, and the name totp a code field to mark.
    "07-code": _row("otp_unlabeled"),
    "08-login": _row("id_field pw"),
    # Changed: the code field had only the Korean label 인증번호 (name n1, no inputmode, no pattern). It is now the
    # one text field of a form with a submit button: an id field.
    "08-code": _row("id_field"),
    "09-error": _row("id_field pw error"),
    "10-captcha": _row("id_field pw captcha"),
    # Changed: the key "approval" (found by the words of the screen) is gone; the screen has no field.
    "11-approval": _row(),
    "12-enter-only": _row("id_field pw"),
    # Changed: the key "stay" (found by the words of the screen) is gone; the screen has no field.
    "13-stay": _row(),
    "14-chooser": _row("chooser"),
    "15-busy": _row("busy"),
    "16-expired": _row("id_field pw"),
}


def _chromium() -> str:
    try:
        from hermes_cli.browser_runtime import chromium_executable
        import websockets.sync.client  # noqa: F401
    except Exception as exc:  # health: allow BLE001 - no Hermes checkout here
        pytest.skip(f"Hermes core not importable ({type(exc).__name__})")
    exe = chromium_executable()
    if not exe:
        pytest.skip("no Chromium for Hermes' browser on this machine")
    return exe


class _Page:
    """One headless Chromium tab over the DevTools protocol (no Hermes browser session, no profile kept)."""

    def __init__(self, exe: str, folder: Path):
        from websockets.sync.client import connect
        # --use-mock-keychain: the test browser never touches the macOS keychain. Without it an http page waits
        # for the keychain when HOME is a temporary folder, and Page.navigate never answers.
        self.proc = subprocess.Popen([exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={folder}",
                                      "--use-mock-keychain", "--no-first-run", "--no-default-browser-check",
                                      "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = folder / "DevToolsActivePort"
        deadline = time.time() + 30
        while not port_file.exists() or len(port_file.read_text().split()) < 2:
            if time.time() > deadline or self.proc.poll() is not None:
                self.close()
                pytest.skip("Chromium did not start")
            time.sleep(0.1)
        port, path = port_file.read_text().split()[:2]
        self.ws = connect(f"ws://127.0.0.1:{port}{path}", open_timeout=20, max_size=None)
        self.n = 0
        self.session = None
        target = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]

    def call(self, method: str, **params) -> dict:
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params}
        if self.session:
            msg["sessionId"] = self.session
        self.ws.send(json.dumps(msg))
        deadline = time.time() + 30
        while time.time() < deadline:
            got = json.loads(self.ws.recv(timeout=30))
            if got.get("id") == self.n:
                if "error" in got:
                    raise RuntimeError(got["error"].get("message"))
                return got.get("result") or {}
        raise TimeoutError(method)

    def js(self, expr: str):
        out = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if out.get("exceptionDetails"):
            raise RuntimeError(str(out["exceptionDetails"].get("text")))
        return out.get("result", {}).get("value")

    def open(self, url: str) -> None:
        self.call("Page.navigate", url=url)
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                if self.js("location.href") == url and self.js(
                        "document.readyState === 'complete' && typeof fail === 'function'"):
                    return
            except RuntimeError:
                pass
            time.sleep(0.05)
        raise TimeoutError(url)

    def close(self) -> None:
        try:
            if getattr(self, "ws", None) is not None:
                self.ws.close()
        finally:
            self.proc.kill()
            self.proc.wait(timeout=10)


@pytest.fixture(scope="module")
def page_and_server(tmp_path_factory):
    exe = _chromium()
    srv = LoginPageServer(lambda *_a: False)
    srv.start()
    page = _Page(exe, tmp_path_factory.mktemp("chromium-profile"))
    try:
        yield page, srv
    finally:
        page.close()
        srv.stop()


def probe(page: _Page, srv: LoginPageServer, case: int, rest: str, setup: str, lang) -> dict:
    page.open(srv.url(case, lang) + rest)
    if setup:
        page.js(setup)
    st = page.js(login_flow._script(login_flow.PROBE_JS, {"identifier": IDENTIFIER, "identifier_selector": None}))
    assert isinstance(st, dict)
    return st


def test_login_pages_same_state_in_two_languages(page_and_server):
    page, srv = page_and_server
    got = {lang: {} for lang in LANGS}
    for lang in LANGS:
        for name, case, rest, setup in SCREENS:
            st = probe(page, srv, case, rest, setup, lang)
            got[lang][name] = {k: st.get(k) for k in KEYS}
    assert len(SCREENS) == 20
    assert got["ja"] == got["de"]
    assert got["ja"] == EXPECTED
    assert got[None] == EXPECTED


def test_the_state_keys_no_longer_carry_screen_word_judgements():
    assert set(login_flow.STATE_KEYS) == {"url"} | set(KEYS) - {"secret_empty"}
    assert "device_approval" not in login_flow.HUMAN_CHECKS


def test_the_probe_marks_every_password_field_for_the_capture(page_and_server):
    """The capture of the human check (another part of the plugin) knows a password field by ``data-bc-secret``,
    also after a page turned it into a text field to show the password."""
    page, srv = page_and_server
    for lang in LANGS:
        probe(page, srv, 16, "", "show('#expired');", lang)
        assert page.js("document.querySelectorAll('input[type=password]').length") == 4
        assert page.js("document.querySelectorAll('input[type=password][data-bc-secret=\"1\"]').length") == 4
