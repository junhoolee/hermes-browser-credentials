"""``browser_credentials.screen_capture``: the plugin's own screenshot of the agent's page (contract 6-4).

The plugin asks Hermes' ``browser_exec`` (``ctx.dispatch_tool``) for two things in one call: whether a password is
visible as plain text on the page (a boolean only, worked out inside the page), and, when it is not, Hermes'
``capture_screenshot`` into ``<state folder>/captures/<32 random characters>.png`` (mode 0600, 20 s).

``HeadlessExec`` below stands in for ``browser_exec``: it runs the code the plugin sends, with ``js`` answered by a
real headless Chromium on a page served from 127.0.0.1 and ``capture_screenshot`` taking a real screenshot of that
page. The tests that need it are skipped when no Chromium is found.
"""

from __future__ import annotations

import contextlib
import glob
import html
import http.server
import io
import json
import os
import pwd
import re
import shutil
import socketserver
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

from browser_credentials import screen_capture

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "human_check"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

LOGIN_HTML = """<!doctype html><html lang="ja"><head><meta charset="utf-8"><title>example</title></head>
<body><form><input name="user" type="text" value="browser-credentials-test-user">
<input name="pw" type="{type}" {mark} autocomplete="{ac}" value="{value}">
<button type="submit">x</button></form></body></html>"""


# -- a real browser behind browser_exec ---------------------------------------------------------------------------------

def find_chrome() -> str | None:
    env = os.environ.get("BROWSER_CREDENTIALS_TEST_CHROME", "").strip()
    if env:
        return env
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)  # the tests point HOME at a temp folder
    for pattern in ("Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell",
                    ".cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"):
        found = sorted(glob.glob(str(home / pattern)))
        if found:
            return found[-1]
    for name in ("chrome-headless-shell", "chromium", "google-chrome"):
        path = shutil.which(name)
        if path:
            return path
    return None


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class PageSite:
    """One page on 127.0.0.1; ``/eval/<n>`` serves it with the n-th script added at the end of the body."""

    def __init__(self):
        self.html = "<!doctype html><title>blank</title>"
        self.scripts: dict[int, str] = {}
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = outer.html
                m = re.match(r"^/eval/(\d+)$", self.path)
                if m:
                    tag = "<script>" + outer.scripts[int(m.group(1))] + "</script>"
                    body = body.replace("</body>", tag + "</body>") if "</body>" in body else body + tag
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = _Server(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/"

    def set(self, page_html: str) -> None:
        self.html = page_html

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class HeadlessExec:
    """Hermes' ``browser_exec`` for one task: runs the plugin's Python with ``js`` and ``capture_screenshot``."""

    def __init__(self, site: PageSite, chrome: str, work: Path):
        self.site, self.chrome, self.work = site, chrome, work
        self.calls: list = []
        self.shots: list = []
        self.evals = 0
        (work / "profile").mkdir(parents=True, exist_ok=True)

    def _chrome(self, *args: str) -> str:
        proc = subprocess.run([self.chrome, "--no-first-run", "--disable-gpu", f"--user-data-dir={self.work / 'profile'}",
                               "--window-size=1280,900", *args], capture_output=True, text=True, timeout=60)
        return proc.stdout

    def js(self, expr: str):
        self.evals += 1
        n = self.evals
        literal = json.dumps(expr).replace("</", "<\\/")
        self.site.scripts[n] = ("try { document.title = '@@' + JSON.stringify((0, eval)(" + literal + ")); }"
                                " catch (e) { document.title = '@@ERR'; }")
        dom = self._chrome("--dump-dom", f"{self.site.url}eval/{n}")
        titles = re.findall(r"<title>(.*?)</title>", dom, re.S)
        answer = html.unescape(titles[-1]) if titles else ""
        if not answer.startswith("@@") or answer == "@@ERR":
            raise RuntimeError("page evaluation failed")
        return json.loads(answer[2:])

    def capture_screenshot(self, path=None, full=False, max_dim=None):
        self.shots.append({"path": str(path), "max_dim": max_dim})
        tmp = self.work / f"shot-{len(self.shots)}.png"
        self._chrome(f"--screenshot={tmp}", self.site.url)
        with open(path, "wb") as f:  # like Hermes' writer: into the existing file
            f.write(tmp.read_bytes())
        tmp.unlink()
        return str(path)

    def __call__(self, args: dict, task_id=None) -> str:
        self.calls.append((dict(args), task_id))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                exec(args["code"], {"js": self.js, "capture_screenshot": self.capture_screenshot})  # noqa: S102
        except Exception as exc:  # browser_exec answers a failed run with an error
            return json.dumps({"success": False, "error": f"{type(exc).__name__}"})
        return json.dumps({"success": True, "exit_code": 0, "output": out.getvalue()})


class FakeExec:
    """``browser_exec`` without a browser: ``js`` answers ``plain``; ``capture_screenshot`` writes a small PNG."""

    def __init__(self, plain=False, fail=False):
        self.plain, self.fail = plain, fail
        self.calls: list = []
        self.shots: list = []

    def __call__(self, args: dict, task_id=None) -> str:
        self.calls.append((dict(args), task_id))
        if self.fail:
            return json.dumps({"error": "browser-harness is missing"})
        out = io.StringIO()

        def shot(path=None, full=False, max_dim=None):
            self.shots.append({"path": str(path), "max_dim": max_dim})
            with open(path, "wb") as f:
                f.write(PNG_MAGIC + b"example")
            return str(path)

        with contextlib.redirect_stdout(out):
            exec(args["code"], {"js": lambda expr: self.plain, "capture_screenshot": shot})  # noqa: S102
        return json.dumps({"success": True, "exit_code": 0, "output": out.getvalue()})


class ExecCtx:
    """A plugin ``ctx`` whose ``dispatch_tool("browser_exec", ...)`` is ``exec_``."""

    def __init__(self, exec_):
        self.exec_ = exec_
        self.dispatched: list = []

    def dispatch_tool(self, name, args, **kw):
        self.dispatched.append((name, dict(args), dict(kw)))
        assert name == "browser_exec"
        return self.exec_(args, task_id=kw.get("task_id"))


@pytest.fixture(scope="module")
def chrome():
    path = find_chrome()
    if not path:
        pytest.skip("no headless Chromium on this machine")
    return path


@pytest.fixture
def site():
    s = PageSite()
    yield s
    s.stop()


@pytest.fixture
def headless(site, chrome, tmp_path):
    return HeadlessExec(site, chrome, tmp_path / "chrome")


def pngs(folder: Path) -> list:
    return sorted(folder.glob("*.png")) if folder.exists() else []


# -- the plain-text password check, in a real browser ---------------------------------------------------------------------

def test_capture_skipped_when_plain_password_visible(site, headless, tmp_path, canary):
    """The page's "show password" button turned the marked field into ``type=text``: no screenshot."""
    site.set(LOGIN_HTML.format(type="text", mark="data-bc-secret=1", ac="", value=canary))
    folder = tmp_path / "captures"
    out = screen_capture.capture(ExecCtx(headless), "task-1", None, folder=folder)
    assert out == {"ok": False, "path": None, "reason": "plain_secret_visible"}
    assert headless.shots == [] and pngs(folder) == []
    assert canary not in json.dumps([headless.calls, out])


def test_capture_skipped_when_a_password_autocomplete_field_shows_text(site, headless, tmp_path, canary):
    site.set(LOGIN_HTML.format(type="text", mark="", ac="current-password", value=canary))
    out = screen_capture.capture(ExecCtx(headless), "task-1", None, folder=tmp_path / "captures")
    assert out["reason"] == "plain_secret_visible" and headless.shots == []


def test_capture_allowed_when_password_masked(site, headless, tmp_path, canary):
    """A ``type=password`` field shows dots: the screenshot is allowed (the user's own exception)."""
    site.set(LOGIN_HTML.format(type="password", mark="data-bc-secret=1", ac="current-password", value=canary))
    folder = tmp_path / "captures"
    out = screen_capture.capture(ExecCtx(headless), "task-1", None, folder=folder)
    assert out["ok"] is True and out["reason"] is None
    path = Path(out["path"])
    assert path.parent == folder and re.fullmatch(r"[0-9a-f]{32}\.png", path.name)
    assert path.read_bytes().startswith(PNG_MAGIC)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert headless.shots == [{"path": str(path), "max_dim": 1800}]
    assert canary not in json.dumps([headless.calls, out])


def test_an_empty_field_of_text_type_is_not_a_visible_password(site, headless, tmp_path):
    site.set(LOGIN_HTML.format(type="text", mark="data-bc-secret=1", ac="", value=""))
    out = screen_capture.capture(ExecCtx(headless), "task-1", None, folder=tmp_path / "captures")
    assert out["ok"] is True


# -- how browser_exec is called, without a browser ------------------------------------------------------------------------

def test_capture_runs_one_browser_exec_on_the_task_with_a_20_second_limit(tmp_path):
    exec_ = FakeExec()
    ctx = ExecCtx(exec_)
    out = screen_capture.capture(ctx, "task-7", "browser", folder=tmp_path / "captures")
    assert out["ok"] is True
    [(name, args, kw)] = ctx.dispatched
    assert name == "browser_exec" and set(args) == {"code", "timeout_s"} and kw == {"task_id": "task-7"}
    assert args["timeout_s"] == screen_capture.CAPTURE_TIMEOUT_S == 20
    assert "data-bc-secret" in args["code"] and "max_dim=1800" in args["code"]


def test_the_page_check_reads_no_page_text():
    """Attributes and structure only: no text content, button label, aria-label, placeholder or accessible name."""
    for word in ("textContent", "innerText", "aria-label", "placeholder", "labels", "innerHTML"):
        assert word not in screen_capture.PLAIN_SECRET_JS


def test_an_unknown_answer_is_not_captured(tmp_path):
    out = screen_capture.capture(ExecCtx(FakeExec(plain=None)), "t", None, folder=tmp_path / "captures")
    assert out == {"ok": False, "path": None, "reason": "page_unreadable"} and pngs(tmp_path / "captures") == []


def test_a_failed_browser_exec_leaves_no_file(tmp_path):
    out = screen_capture.capture(ExecCtx(FakeExec(fail=True)), "t", None, folder=tmp_path / "captures")
    assert out == {"ok": False, "path": None, "reason": "browser_failed"} and pngs(tmp_path / "captures") == []


def test_the_preview_page_is_not_captured(tmp_path):
    ctx = ExecCtx(FakeExec())
    out = screen_capture.capture(ctx, "t", "preview", folder=tmp_path / "captures")
    assert out == {"ok": False, "path": None, "reason": "preview_unsupported"} and ctx.dispatched == []


def test_files_older_than_10_minutes_go_at_the_next_capture(tmp_path):
    folder = tmp_path / "captures"
    folder.mkdir()
    old, fresh = folder / ("a" * 32 + ".png"), folder / ("b" * 32 + ".png")
    for p in (old, fresh):
        p.write_bytes(PNG_MAGIC)
    now = time.time()
    os.utime(old, (now - 601, now - 601))
    os.utime(fresh, (now - 60, now - 60))
    assert screen_capture.CAPTURE_MAX_AGE_S == 600
    out = screen_capture.capture(ExecCtx(FakeExec()), "t", None, folder=folder)
    assert not old.exists() and fresh.exists() and Path(out["path"]).exists()


def test_sweep_removes_only_old_capture_files(tmp_path):
    folder = tmp_path / "captures"
    folder.mkdir()
    old, other = folder / ("c" * 32 + ".png"), folder / "notes.txt"
    old.write_bytes(PNG_MAGIC)
    other.write_text("x")
    past = time.time() - 3600
    os.utime(old, (past, past))
    os.utime(other, (past, past))
    assert screen_capture.sweep(folder) == 1
    assert not old.exists() and other.exists()
    assert screen_capture.sweep(tmp_path / "missing") == 0
