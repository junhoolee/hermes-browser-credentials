"""Hermes runs an install-time scan on every plugin (``hermes plugins install``/``update``).

A ``high`` finding makes the verdict ``caution``, which asks the installing user to confirm
before the plugin is copied in. These tests keep the published tree at ``safe``:

1. without Hermes: the two patterns that tripped the scan on 0.6.0 must match nothing in the
   files this repository ships;
2. with Hermes importable: the real scanner, run on a clean export of the repository, must
   return ``safe``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

from conftest import HERMES_AGENT_DIR, REPO_ROOT

# Copied verbatim from Hermes ``tools/skills_guard.py`` (THREAT_PATTERNS):
#   line 319, id ``destructive_home_rm``: recursive delete aimed at the home folder;
#   line 419, id ``inline_shell_exec``: ``!`` followed by a backtick, read as a shell snippet.
DESTRUCTIVE_HOME_RM = re.compile(
    r'(?<![A-Za-z0-9])rm\s+(-[^\s]*)?r.*(?:\$HOME|~[/\s*]|~$)|(?<![A-Za-z0-9])rmdir\s+.*(?:\$HOME|~[/\s*]|~$)',
    re.IGNORECASE)
INLINE_SHELL_EXEC = re.compile(r'!`[^`\s][^`\n]*`', re.IGNORECASE)

# This file quotes both patterns, so it matches itself. The real scanner test below still
# covers it (it lives in the test tree, where the scanner lowers findings one step).
THIS_FILE = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()

# Folders the installer never ships or the scanner never reads.
_SKIPPED_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "test-results",
                 "playwright-report", ".pytest_cache"}


def _shipped_files() -> list[str]:
    """Files in the repository: ``git ls-files`` in a checkout, a folder walk in an export."""
    if (REPO_ROOT / ".git").exists():
        out = subprocess.run(["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
                             capture_output=True, check=True).stdout
        return [p for p in out.decode().split("\0") if p]
    files = []
    for root, dirs, names in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIPPED_DIRS]
        for name in names:
            files.append((Path(root) / name).relative_to(REPO_ROOT).as_posix())
    return files


def _matches(pattern: re.Pattern[str]) -> list[str]:
    hits = []
    for rel in _shipped_files():
        if rel == THIS_FILE:
            continue
        path = REPO_ROOT / rel
        if not path.is_file() or path.is_symlink():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), 1):
            m = pattern.search(line)
            if m:
                hits.append(f"{rel}:{lineno}: {m.group(0)[:60]!r}")
    return hits


def test_no_shipped_file_has_a_recursive_home_delete():
    assert _matches(DESTRUCTIVE_HOME_RM) == []


def test_no_shipped_file_has_an_inline_shell_marker():
    assert _matches(INLINE_SHELL_EXEC) == []


def _scanner():
    if HERMES_AGENT_DIR is None:
        return None
    try:
        from hermes_cli.plugins_install_scan import scan_plugin
    except Exception:  # noqa: BLE001 - any import failure means "no scanner here"
        return None
    return scan_plugin


def _export(dest: Path) -> Path:
    """A clean copy of what an install would fetch: ``git archive HEAD`` in a checkout."""
    target = dest / "hermes-browser-credentials"
    target.mkdir()
    if (REPO_ROOT / ".git").exists():
        archive = dest / "export.tar"
        with archive.open("wb") as fh:
            subprocess.run(["git", "-C", str(REPO_ROOT), "archive", "HEAD"], stdout=fh, check=True)
        with tarfile.open(archive) as tar:
            tar.extractall(target, filter="data")
        archive.unlink()
    else:
        shutil.copytree(REPO_ROOT, target, dirs_exist_ok=True, symlinks=True,
                        ignore=shutil.ignore_patterns(*_SKIPPED_DIRS))
    return target


def test_hermes_install_scan_verdict_is_safe():
    scan_plugin = _scanner()
    if scan_plugin is None:
        pytest.skip("Hermes scanner (hermes_cli.plugins_install_scan) is not importable")
    with tempfile.TemporaryDirectory(prefix="si-scan-") as tmp:
        result = scan_plugin(_export(Path(tmp)))
    serious = [f"{f.severity} {f.pattern_id} {f.file}:{f.line}" for f in result.findings
               if f.severity in ("high", "critical")]
    assert (result.verdict, serious) == ("safe", [])
