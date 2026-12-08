"""No step of the plugin finds a web or OS element by the words a person reads on the screen (the plugin's rule:
a screen in another language must work the same).

1. ``test_no_phrase_selectors_in_product_code`` runs the grep commands of the design's phrase-selector census on the
   product code (``browser_credentials/``, ``ui/src``, ``scripts``) and expects only the lines of :data:`REMAINING`, each
   with the reason it is not a phrase selector. ``getByRole``, ``getByText`` and ``getByLabel`` are 0 lines.
2. ``test_native_title_compared_with_runtime_process_name``: the macOS authentication window is accepted when its title
   is the name the running Aside daemon process has right now (read from the system), in any language; there is no
   fixed English title in the code.
"""

from __future__ import annotations

import os
import re
import struct
import subprocess
import uuid
import zlib
from pathlib import Path
from unittest.mock import patch

import pytest

from browser_credentials import native_capture
from browser_credentials.native_ax_bridge import AXProbe
from browser_credentials.native_consumer import NativeDenied

REPO = Path(__file__).resolve().parent.parent

# The census commands, as the design wrote them (package folder renamed to browser_credentials).
GREPS = [
    r'grep -rnE "getByRole|getByText|getByLabel|getByPlaceholder|getByTitle|getByAltText" browser_credentials ui/src scripts',
    r'grep -rnE "innerText|textContent|aria-label|placeholder|\.labels|\balt\b|\.title\b|words\(|labelOf\(|bodyText\(" '
    r'browser_credentials --include=*.py',
    r'grep -rnE "snapshot\(\)|\.tree|textbox \\\\?\"|link \\\\?\"" browser_credentials --include=*.py',
    r'grep -rnE "AXTitle|AXDescription|AXValue|AXHelp|AXPlaceholder|AXRoleDescription|kAXTitle|kAXDescription|kAXValue" '
    r'browser_credentials scripts',
    r'grep -rnE "window_title|title ==|title !=|\.title\(\)|owner_name|kCGWindowName|kCGWindowOwnerName" '
    r'browser_credentials --include=native*.py',
    r'grep -rnE "\.lower\(\)|in err|in error|in .*stderr|\"locked\" in|not logged in" browser_credentials/vault_unlock.py '
    r'browser_credentials/stores browser_credentials/inventory.py browser_credentials/sessions.py',
    r'grep -nE "textbox|link \\\\\"|snapshot\(\)" browser_credentials/aside.py',
]
# The census's Hangul-regex command uses ``grep -P``, which macOS grep does not have; the same pattern in Python.
HANGUL_REGEX = re.compile(r"re\.compile\(.*[\uac00-\ud7a3]|/[^/\n]*[\uac00-\ud7a3][^/\n]*/[a-z]*\.test")

# (file, the line without its number, why it stays)
BUNDLE = "<one line of the built input page>"  # browser_credentials/static: a minified build, its line stands for itself
RUNTIME = "compares values read while running (the requester's id, a value read before), not a fixed phrase"
REMAINING = [
    ("browser_credentials/login_flow.py",
     "const words = (e) => ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').replace(/\\s+/g, ' ').trim();",
     "only used to compare with the request's id and to see that an alert is not empty"),
    ("browser_credentials/login_flow.py",
     "(words(e).toLowerCase().includes(low) && words(e).length <= 200)) || null; };",
     "account tile: holds the request's id (a value of this run)"),
    ("browser_credentials/login_flow.py",
     "error: all('[role=alert]').some((e) => vis(e) && words(e).length > 0) || all('input[aria-invalid=true]').some(vis),",
     "an alert counts when it is shown and not empty; its words are not read"),
    ("browser_credentials/aside.py",
     "'[data-slot=\"input-group\"] input[data-slot=\"input-group-control\"][aria-label]')];",
     "the attribute must exist; its text is not read"),
    ("browser_credentials/server.py", 'failed = store_words(out["unavailable"], "reason")', "grep match on store_words"),
    ("browser_credentials/server.py", 'failed = store_words(rows, "error")', "grep match on store_words"),
    ("browser_credentials/attempts.py", "def store_words(failed: Iterable[dict], key: str) -> list[dict]:",
     "grep match on store_words"),
    ("browser_credentials/native_ax_bridge.py", 'or self.text_attr(window, "AXTitle") != binding["window_title"]', RUNTIME),
    ("browser_credentials/native_ax_bridge.py", 'or self.text_attr(window, "AXTitle") != binding["window_title"]',
     "the same line, matched by a second census command"),
    ("browser_credentials/native_ax_bridge.py", 'if key == "AXValue":', "refuses to read a value"),
    ("browser_credentials/native_ax_bridge.py",
     'return self._ax().AXUIElementIsAttributeSettable(el, self.string("AXValue"), c.byref(flag)) == 0 and flag.value',
     "asks whether the field takes a value"),
    ("browser_credentials/native_ax_bridge.py", 'key = self.cf.CFStringCreateWithCString(None, b"AXValue", UTF8)',
     "the attribute the value is written to"),
    ("browser_credentials/native_delivery.py",
     "storage, crypto keys, screenshots, AXValue reads or automatic Vault-operation proof.", "a docstring"),
    ("browser_credentials/native_delivery.py",
     '"executable", "code_identity", "session_id", "window_id", "window_title", "preview_id",', "a key list"),
    ("browser_credentials/native_delivery.py",
     'or not _line(d["app_name"], 128) or d["app_name"] != d["window_title"]', RUNTIME),
    ("browser_credentials/native_capture.py", "title = probe.text_attr(window, 'AXTitle')",
     "the window title is read to compare it with the daemon's running name"),
    ("browser_credentials/native_capture.py", "if title != running_name:", RUNTIME),
    ("browser_credentials/native_capture.py", "window_id=probe.window_number(window), window_title=title,",
     "the title read above is kept for the later same-window check"),
    ("browser_credentials/stores/aside_vault.py", 'return (urlsplit(str(origin or "")).hostname or "").lower()',
     "lower-cases a host name"),
    ("browser_credentials/stores/bitwarden.py", 'return (urlsplit(str(origin or "")).hostname or "").lower()',
     "lower-cases a host name"),
    ("browser_credentials/inventory.py", 'return host.rstrip(".").lower() if host else None', "lower-cases a host name"),
    ("browser_credentials/sessions.py", 'key = str(host_key or "").lower().rstrip(".")', "lower-cases a cookie host"),
    ("browser_credentials/sessions.py", 'key = str(host_key or "").lower().rstrip(".")', "lower-cases a cookie host"),
    ("browser_credentials/read_guard.py",
     '"""Step 1: every ``$( ... )`` and backtick part becomes a placeholder; returns (outer text, [inner texts])."""',
     "a docstring about shell command text (grep match on placeholder); no screen"),
    ("browser_credentials/read_guard.py",
     "def _path_words(rest: list[str], ctx: Optional[dict] = None) -> tuple[list[str], list[str]]:",
     "splits a shell command into words (grep match on words(); no screen"),
    ("browser_credentials/read_guard.py", "paths, doubtful = _path_words(rest, ctx)",
     "the same shell-word helper (grep match on words(); no screen"),
    ("browser_credentials/screen_capture.py",
     "# Attributes and structure only (no text content, labels, aria-label or placeholder). The last expression is the",
     "a comment saying the capture check reads no text"),
    ("browser_credentials/static/<build>", BUNDLE,
     "the input page's build (ui/src) tests whether its own notice text ends in a Korean ending; it finds no element"),
]
NATIVE_HTTP_WRITES = 5  # native_http.py's page sets its own status text (textContent = ...); it finds nothing by text


def _census() -> list[tuple[str, str]]:
    out = []
    for cmd in GREPS:
        p = subprocess.run(cmd, shell=True, cwd=REPO, capture_output=True, text=True)
        assert p.returncode in (0, 1), (cmd, p.stderr)
        aside_only = cmd.startswith("grep -nE")
        for line in p.stdout.splitlines():
            if line.startswith("Binary file "):  # a bytecode cache a test run left; not source
                continue
            if aside_only:  # grep -n on one file: <line>:<text>
                out.append(("browser_credentials/aside.py", line.split(":", 1)[1].strip()))
            else:
                path, _n, text = line.split(":", 2)
                out.append((path, text.strip()))
    for folder in ("browser_credentials", "scripts"):
        for path in sorted((REPO / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                rel = str(path.relative_to(REPO))
                for text in path.read_text(errors="replace").splitlines():
                    if HANGUL_REGEX.search(text):
                        built = rel.startswith("browser_credentials/static/")  # its file name changes with each build
                        out.append(("browser_credentials/static/<build>", BUNDLE) if built else (rel, text.strip()))
    return out


def test_no_phrase_selectors_in_product_code():
    got = _census()
    assert not [x for x in got if re.search(r"getBy(Role|Text|Label)", x[1])]
    rest = [x for x in got if not (x[0] == "browser_credentials/native_http.py" and "textContent" in x[1])]
    assert len(got) - len(rest) == NATIVE_HTTP_WRITES
    assert sorted(rest) == sorted((f, t) for f, t, _why in REMAINING)


# -- the macOS authentication window -------------------------------------------------------------------------------
REQUESTER = dict(type="agent", profile="owner1", platform="fixture", session_key="public-session", user_id="public-user")
RENDERER = "/System/Library/Frameworks/LocalAuthentication.framework/Support/coreautha"
DAEMON_BUNDLE = "/Users/x/Library/Application Support/Aside/AsideDaemon/mac-arm64/1.0/Aside Daemon.app"
DAEMON = DAEMON_BUNDLE + "/Contents/MacOS/aside-daemon"
HELPER_BUNDLE = DAEMON_BUNDLE + "/Contents/Applications/Aside Password Importer.app"
HELPER = HELPER_BUNDLE + "/Contents/MacOS/aside-password-importer"
OTHER_DAEMON_BUNDLE = DAEMON_BUNDLE.replace("/1.0/", "/0.9/")
# What each fake bundle's Contents/Info.plist says: (CFBundleIdentifier, CFBundleExecutable).
BUNDLES = {DAEMON_BUNDLE: ("at.studio.AsideBrowser.daemon", "aside-daemon"),
           OTHER_DAEMON_BUNDLE: ("at.studio.AsideBrowser.daemon", "aside-daemon"),
           HELPER_BUNDLE: ("at.studio.AsideBrowser.PasswordImporter", "aside-password-importer")}


def _png() -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b""))


class _Probe(AXProbe):
    """Only the OS observations the capture makes; the policy code is the plugin's own."""

    def __init__(self, *, title: str, processes: dict, names: dict):
        super().__init__()  # CoreFoundation only
        self.title, self.processes, self.run_names = title, processes, names
        self.closed = 0
        self.asked_names: list = []

    def process_identity(self, pid):
        return dict(pid=pid, uid=os.getuid(), process_birth="123:456", executable=RENDERER, code_identity="a" * 64)

    def console(self):
        return "b" * 64

    def trusted(self):
        return True

    def apple_renderer(self, pid):
        return True

    def app(self, pid):
        return 100

    def array_attr(self, ref, key):
        return [101] if (ref, key) == (100, "AXWindows") else []

    def text_attr(self, ref, key):
        assert key not in ("AXValue", "AXDescription")
        return self.title if (ref, key) == (101, "AXTitle") else None

    def window_number(self, ref):
        return 99

    def inspect_human_window(self, binding):
        return dict(self.process_identity(binding["pid"]), session_id="b" * 64, console_unlocked=True, trusted=True,
                    windows=1, secure_fields=1, buttons=1, field_secure=True, field_enabled=True, value_settable=True,
                    refs=(101, 102, 103), cancel_ref=104)

    def same(self, a, b):
        return a == b

    def user_process_paths(self):
        return dict(self.processes)

    def running_name(self, pid):
        self.asked_names.append(pid)
        return self.run_names.get(pid)

    def close(self):
        self.closed += 1
        super().close()


def _capture(probe):
    shots = []
    with patch.object(native_capture, "AXProbe", return_value=probe), \
            patch.object(native_capture, "_renderer_pids", return_value=[4242]), \
            patch.object(native_capture, "_bundle_info", side_effect=BUNDLES.get), \
            patch.object(native_capture, "_capture_png", side_effect=lambda w: shots.append(w) or _png()):
        try:
            d = native_capture.capture_aside(requester=dict(REQUESTER), request_id=uuid.uuid4().hex)
        except NativeDenied as exc:
            return str(exc), shots
    return d, shots


@pytest.mark.parametrize("name", ["Aside Daemon", "アサイド デーモン", "Aside-Hintergrunddienst"])
def test_native_title_compared_with_runtime_process_name(name):
    probe = _Probe(title=name, processes={4242: RENDERER, 777: DAEMON, 778: "/usr/bin/other"}, names={777: name})
    d, shots = _capture(probe)
    assert isinstance(d, dict) and d["app_name"] == d["window_title"] == name and shots == [99]
    assert probe.asked_names == [777] and probe.closed == 1


def test_the_daemon_helper_app_is_not_a_second_daemon():
    """The daemon's bundle carries a helper app in ``Contents/Applications/``; with both running, the daemon is the
    one process counted (its name is the only one asked)."""
    probe = _Probe(title="アサイド デーモン", processes={4242: RENDERER, 777: DAEMON, 780: HELPER},
                   names={777: "アサイド デーモン", 780: "アサイド デーモン"})
    d, shots = _capture(probe)
    assert isinstance(d, dict) and d["app_name"] == "アサイド デーモン" and shots == [99]
    assert probe.asked_names == [777]


def test_bundle_info_reads_the_info_plist(tmp_path):
    import plistlib
    bundle = tmp_path / "AsideDaemon" / "Aside Daemon.app"
    (bundle / "Contents" / "MacOS").mkdir(parents=True)
    with open(bundle / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": native_capture.DAEMON_BUNDLE_ID, "CFBundleExecutable": "aside-daemon"}, f)
    assert native_capture._bundle_info(str(bundle)) == (native_capture.DAEMON_BUNDLE_ID, "aside-daemon")
    assert native_capture._is_daemon_executable(str(bundle / "Contents" / "MacOS" / "aside-daemon")) is True
    assert native_capture._is_daemon_executable(str(bundle / "Contents" / "MacOS" / "other")) is False
    assert native_capture._bundle_info(str(tmp_path / "missing.app")) is None


@pytest.mark.parametrize("processes, names, title", [
    ({777: DAEMON}, {777: "アサイド デーモン"}, "Aside Daemon"),  # the window is not the running daemon's
    ({}, {}, "Aside Daemon"),  # no daemon process
    ({777: DAEMON, 779: OTHER_DAEMON_BUNDLE + "/Contents/MacOS/aside-daemon"}, {777: "Aside Daemon", 779: "Aside Daemon"},
     "Aside Daemon"),  # two daemon processes
    ({780: HELPER}, {780: "Aside Daemon"}, "Aside Daemon"),  # only the helper app runs
    ({777: "/Applications/AsideDaemonHelper/Aside Daemon"}, {777: "Aside Daemon"}, "Aside Daemon"),  # not a path part
    ({777: DAEMON.replace("aside-daemon", "renamed")}, {777: "Aside Daemon"}, "Aside Daemon"),  # not the bundle's exe
    ({777: DAEMON}, {}, ""),  # the system gives no name
])
def test_native_window_refused_without_one_running_daemon_of_that_name(processes, names, title):
    d, shots = _capture(_Probe(title=title, processes=processes, names=names))
    assert d == "native_capture_unavailable" and shots == []


def test_no_fixed_window_title_in_the_capture_code():
    for name in ("native_capture.py", "plugin.py"):
        text = (REPO / "browser_credentials" / name).read_text()
        assert "Aside Daemon" not in text and "ASIDE_APP" not in text


def _native_plugin(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from browser_credentials.plugin import BrowserCredentials
    (tmp_path / "profiles" / "owner1").mkdir(parents=True, exist_ok=True)
    for key, val in (("PLATFORM", "fixture"), ("KEY", "public-session"), ("USER_ID", "public-user")):
        monkeypatch.setenv("HERMES_SESSION_" + key, val)
    ctx = SimpleNamespace(profile_name="owner1", current_cron_execution=lambda: None)
    return BrowserCredentials(ctx, hermes_root=lambda: str(tmp_path),
                              settings=lambda key, default: ["aside_vault"] if key == "enabled_stores" else default)


@pytest.mark.parametrize("name", ["Aside Daemon", "アサイド デーモン", "Aside-Hintergrunddienst"])
def test_private_entry_takes_a_descriptor_of_the_running_daemon_in_any_language(tmp_path, monkeypatch, name):
    """A descriptor handed to the private entry is checked against the running daemon's name read now, not against a
    fixed English name: the same result in every language, and a refusal when the names differ."""
    d, _shots = _capture(_Probe(title=name, processes={4242: RENDERER, 777: DAEMON}, names={777: name}))
    assert isinstance(d, dict)
    p = _native_plugin(tmp_path, monkeypatch)
    import json as _json
    with patch.object(native_capture, "running_daemon_name", return_value=name), \
            patch.object(p, "_run_blocking", return_value='{"status": "reached"}') as run:
        out = p.native_password_prompt(dict(d), purpose="PUBLIC", label="x", aside_account_checked=True)
    assert out == '{"status": "reached"}' and run.call_count == 1
    with patch.object(native_capture, "running_daemon_name", return_value=name + " 2"), \
            patch.object(p, "_run_blocking", side_effect=AssertionError("must not launch")):
        refused = _json.loads(p.native_password_prompt(dict(d), purpose="PUBLIC", label="x", aside_account_checked=True))
    assert refused["status"] == "failed" and refused["reason"] == "native_aside_window_required"
    with patch.object(native_capture, "running_daemon_name", side_effect=NativeDenied("native_aside_window_required")), \
            patch.object(p, "_run_blocking", side_effect=AssertionError("must not launch")):
        none = _json.loads(p.native_password_prompt(dict(d), purpose="PUBLIC", label="x", aside_account_checked=True))
    assert none["reason"] == "native_aside_window_required"
