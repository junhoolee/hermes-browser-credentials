"""Seam 13 (docs/protocol.md 8.2): a server started through another process gets a temporary keychain folder too.

``conftest``'s entry guard sees only the servers this pytest process starts. These tests start one through a stand-in
parent (tests/test_launcher.py's ``parent_script``), the e2e driver (scripts/e2e_real_driver.py, run by
ui/e2e/real-server.spec.ts) and the capture driver (ui/e2e/capture_driver.py). The middle process gets
tests/helpers/server_guard.py as its server's interpreter: it records the ``keychain_dir`` the server was sent and
starts the server only when that is a temporary folder, so the real ``~/Library/Keychains`` is never opened here.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile

from conftest import REPO_ROOT
from helpers.server_guard import guarded_python, starts
from test_launcher import parent_script


def _first_line(proc, timeout=30):
    import selectors
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    if not sel.select(timeout):
        return ""
    return proc.stdout.readline()


def _stop(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def test_a_stand_in_parent_sends_its_server_a_temporary_folder(spec_dict, static_dir, fake_tailscale, tmp_path):
    python, log = guarded_python(tmp_path / "guard", tempfile.gettempdir())
    proc = subprocess.Popen([sys.executable, "-c", parent_script(spec_dict, static_dir, fake_tailscale, python)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        _first_line(proc)
    finally:
        _stop(proc)
    assert [s["ok"] for s in starts(log)] == [True], starts(log)


def test_the_e2e_driver_sends_its_server_a_temporary_folder(tmp_path):
    python, log = guarded_python(tmp_path / "guard", tempfile.gettempdir())
    proc = subprocess.Popen([sys.executable, "-P", str(REPO_ROOT / "scripts" / "e2e_real_driver.py"), "--kind",
                             "api_key", "--python", str(python)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        first = _first_line(proc)
    finally:
        _stop(proc)
    assert [s["ok"] for s in starts(log)] == [True], (starts(log), first, proc.stderr.read()[-800:])
    assert json.loads(first)["event"] == "ready"


def test_the_capture_driver_sends_its_server_a_temporary_folder(tmp_path):
    python, log = guarded_python(tmp_path / "guard", tempfile.gettempdir())
    proc = subprocess.Popen([sys.executable, "-P", str(REPO_ROOT / "ui" / "e2e" / "capture_driver.py"), "--scenario",
                             "B", "--mode", "form", "--python", str(python)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        first = _first_line(proc)
    finally:
        _stop(proc)
    assert [s["ok"] for s in starts(log)] == [True], (starts(log), first, proc.stderr.read()[-800:])
    assert json.loads(first)["event"] == "ready"
