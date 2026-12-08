"""The plugin's own screenshot of the agent's page, for a person to read a second-factor step (contract 6-4).

One ``browser_exec`` call (``ctx.dispatch_tool``) on the task's page does two things:

1. Inside the page, a yes/no check: is a password visible as plain text? A field counts when it is shown, holds a
   value, is not ``type=password``, and is marked as a password field (``data-bc-secret``, which the login tool puts
   on every ``type=password`` field it reads, or ``autocomplete`` ``current-password``/``new-password``). Only the
   boolean leaves the page; no value, no page text. Yes: no screenshot (``plain_secret_visible``).
2. Otherwise Hermes' ``capture_screenshot(path=<file>, max_dim=1800)`` into
   ``<state folder>/captures/<32 random characters>.png``, created here first with mode 0600.

A field that shows dots (``type=password``) does not stop the screenshot: the user allowed that.
Files older than 10 minutes are removed at every capture and when the plugin unloads.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

CAPTURE_TIMEOUT_S = 20  # the browser_exec call that checks and takes the screenshot
CAPTURE_MAX_AGE_S = 600  # a capture file left for the agent (capture "file") is removed after this
MAX_DIM = 1800
ANSWER_MARK = "@@browser-credentials-capture@@ "
FILE_NAME = re.compile(r"^[0-9a-f]{32}\.png$")

# Attributes and structure only (no text content, labels, aria-label or placeholder). The last expression is the
# contract's check as written.
PLAIN_SECRET_JS = r"""(() => {
const all = (sel) => { const out = []; const walk = (root) => { for (const e of root.querySelectorAll('*')) {
  if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(document); return out; };
const vis = (e) => { if (!e || !e.isConnected) return false; const s = getComputedStyle(e);
  if (s.display === 'none' || s.visibility === 'hidden') return false; const r = e.getBoundingClientRect();
  return r.width > 0 && r.height > 0; };
const ac = (e) => (e.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/);
return all('input, textarea').some((e) => vis(e) && (e.value || '').length > 0
  && (e.getAttribute('type') || 'text').toLowerCase() !== 'password'
  && (e.hasAttribute('data-bc-secret') || ac(e).includes('current-password') || ac(e).includes('new-password')));
})()"""


def captures_dir(hermes_root: str) -> Path:
    """``<hermes_root>/secure-input/captures`` (the plugin's state folder keeps its 0.8 name)."""
    return Path(hermes_root) / "secure-input" / "captures"


def sweep(folder: Path, max_age_s: float = CAPTURE_MAX_AGE_S, now: Optional[float] = None) -> int:
    """Remove this plugin's capture files older than ``max_age_s``; the number removed."""
    folder = Path(folder)
    if not folder.is_dir():
        return 0
    now = time.time() if now is None else now
    removed = 0
    for p in folder.iterdir():
        try:
            if FILE_NAME.match(p.name) and p.is_file() and now - p.stat().st_mtime > max_age_s:
                p.unlink()
                removed += 1
        except OSError:
            log.warning("browser-credentials: an old capture file could not be removed")
    return removed


def remove(path: Optional[str]) -> None:
    if not path:
        return
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        log.warning("browser-credentials: a capture file could not be removed")


def _code(path: str) -> str:
    return "\n".join([
        "import json",
        "_e = " + repr(PLAIN_SECRET_JS),
        "try:",
        "    _plain = js(_e)",
        "except Exception:",
        "    _plain = None",
        "_shot = False",
        "if _plain is False:",
        "    capture_screenshot(path=" + repr(path) + ", max_dim=" + str(MAX_DIM) + ")",
        "    _shot = True",
        "print(" + repr(ANSWER_MARK) + " + json.dumps({'plain': _plain if isinstance(_plain, bool) else None,"
        " 'shot': _shot}))",
    ])


def _answer(raw: Any) -> Optional[dict]:
    try:
        result = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(result, dict) or not result.get("success"):
        return None
    for line in str(result.get("output") or "").splitlines():
        if line.startswith(ANSWER_MARK):
            try:
                answer = json.loads(line[len(ANSWER_MARK):])
            except ValueError:
                return None
            return answer if isinstance(answer, dict) else None
    return None


def _fail(reason: str) -> dict:
    return {"ok": False, "path": None, "reason": reason}


def capture(ctx: Any, task_id: Optional[str], target: Optional[str], *, folder: Path) -> dict:
    """``{"ok", "path", "reason"}``: a screenshot of the task's page in ``folder``, or why there is none
    (``plain_secret_visible``, ``page_unreadable``, ``browser_failed``, ``preview_unsupported``)."""
    if target == "preview":  # the Desktop preview page is not reachable through browser_exec
        return _fail("preview_unsupported")
    folder = Path(folder)
    sweep(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = folder / f"{secrets.token_hex(16)}.png"
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except OSError:
        log.warning("browser-credentials: the capture folder could not be written")
        return _fail("browser_failed")
    try:
        raw = ctx.dispatch_tool("browser_exec", {"code": _code(str(path)), "timeout_s": CAPTURE_TIMEOUT_S},
                                task_id=task_id)
    except Exception as exc:  # health: allow BLE001 - no screenshot; the question still goes out
        log.warning("browser-credentials: browser_exec for the capture failed (%s)", type(exc).__name__)
        raw = None
    answer = _answer(raw)
    ok = False
    try:
        ok = bool(answer and answer.get("plain") is False and answer.get("shot") is True and path.stat().st_size > 0)
        if ok:
            os.chmod(path, 0o600)
    except OSError:
        ok = False
    if ok:
        return {"ok": True, "path": str(path), "reason": None}
    remove(str(path))
    if answer is None:
        return _fail("browser_failed")
    if answer.get("plain") is True:
        return _fail("plain_secret_visible")
    if answer.get("plain") is None:
        return _fail("page_unreadable")
    return _fail("browser_failed")
