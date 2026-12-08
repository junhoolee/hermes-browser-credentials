"""A ``python`` stand-in for tests that start a server through another process (docs/protocol.md 8.2).

``conftest``'s entry guard sees only the server and storage processes this pytest process starts. A test that first
starts another Python process (a driver, a stand-in parent) cannot be seen there. Give that process this stand-in as
the interpreter for its server: the stand-in reads the server's first stdin line (its config), writes the
``keychain_dir`` it was sent to a log, and starts the real server only when that folder is under ``allowed_root``.
Otherwise it exits with code 3 before the server runs, so the real ``~/Library/Keychains`` is never opened even when
the test fails. Anything other than ``-m browser_credentials.server`` runs unchanged.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

_GUARD = r'''
import json, os, runpy, sys
log, root = sys.argv[1], os.path.realpath(sys.argv[2])
line = sys.stdin.readline()
try:
    folder = json.loads(line).get("keychain_dir")
except ValueError:
    folder = None
ok = isinstance(folder, str) and os.path.realpath(folder).startswith(root + os.sep)
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps({"keychain_dir": folder, "ok": ok}) + "\n")
if not ok:
    sys.exit(3)


class _Stdin:
    """The config line first, then the parent's stdin as it is (EOF still means the parent is gone)."""

    def __init__(self, first, rest):
        self._first, self._rest = first, rest

    def readline(self, *a):
        if self._first is not None:
            out, self._first = self._first, None
            return out
        return self._rest.readline(*a)

    def read(self, *a):
        if self._first is not None:
            out, self._first = self._first, None
            return out
        return self._rest.read(*a)

    def __getattr__(self, name):
        return getattr(self._rest, name)


sys.stdin = _Stdin(line, sys.stdin)
sys.argv = ["browser_credentials.server"]
runpy.run_module("browser_credentials.server", run_name="__main__", alter_sys=True)
'''


def guarded_python(folder: Path, allowed_root: Path) -> tuple[Path, Path]:
    """``(stand-in python, log)``. Each log line is ``{"keychain_dir", "ok"}`` for one server start."""
    folder.mkdir(parents=True, exist_ok=True)
    guard = folder / "server_guard.py"
    guard.write_text(_GUARD)
    log = folder / "server-starts.jsonl"
    wrapper = folder / "python-guarded"
    wrapper.write_text("#!/bin/sh\n"
                       "case \"$*\" in\n"
                       f"  *browser_credentials.server*) exec '{sys.executable}' -P '{guard}' '{log}' '{allowed_root}' ;;\n"
                       "esac\n"
                       f"exec '{sys.executable}' \"$@\"\n")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    return wrapper, log


def starts(log: Path) -> list:
    """The server starts the stand-in saw, in order."""
    if not log.exists():
        return []
    return [json.loads(t) for t in log.read_text(encoding="utf-8").splitlines() if t.strip()]
