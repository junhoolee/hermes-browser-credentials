"""``browser_credentials_enter_code``: the site's one-time code during login, through the one-time page.

Mechanism (docs/otp-code-feasibility.md): Hermes' ``browser_vault enter_code`` asks the per-thread
code-prompt slot (``agent.vault_backends.unlock.get_code_prompt_callback``) for the code when no
authenticator key is saved. In a Slack turn the gateway puts a Slack-modal prompt in that slot, which
would carry the code through Slack. This tool runs on the agent's tool thread, swaps the slot for
``BrowserCredentials.code_prompt`` (our page, ``otp_code`` kind), dispatches Hermes' own ``browser_vault``
handler on the SAME thread through ``ctx.dispatch_tool`` (so the slot swap is what it reads, and the
Bot Desktop fence and origin checks stay Hermes'), and restores the previous callback in ``finally``.

A code field with no structural mark (only a label, in any language): Hermes answers ``no_code_field``. The tool
then numbers the page's empty text fields (:data:`.login_flow.CODE_PICK_JS`, structure only). With exactly one, it
marks that field ``autocomplete=one-time-code`` and asks Hermes again, so the person gets the code link with a
screenshot that shows the numbered box. With several, it answers ``pick_code_field`` with ``capture_file``: a
screenshot of the numbered page for the agent to look at itself (``status: look``); the agent calls again with
``field=<number>``. Only when no screenshot can be kept (a plain-text password on screen) or the agent cannot tell is
the person asked for the number. With none, the note says to hand the step to the person with
``browser_credentials_human_check``; the tool never tells the agent to stop.

The code exists only inside the callback's return value and Hermes' page write; it is never logged,
put in the result, or kept.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

log = logging.getLogger(__name__)


def _parse(raw: Any) -> dict:
    try:
        result = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        result = None
    if not isinstance(result, dict):
        result = {"success": False, "error": "browser_vault returned an unreadable result"}
    return result


def _quiet(fn, default):
    """A page step that must not break the code call: no browser or no page answer gives ``default``."""
    try:
        return fn()
    except Exception as exc:  # health: allow BLE001 - PageError, a closed browser, a harness error
        log.info("browser-credentials: code field numbering skipped (%s)", type(exc).__name__)
        return default


def _field_arg(args: dict) -> Optional[int]:
    value = (args or {}).get("field")
    if value is None or isinstance(value, bool):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def _ask_for_field(svc: Any, n: int, target: Optional[str], task_id: Optional[str], note: str) -> dict:
    """The numbered page goes to the person with a fixed question (``browser_credentials_human_check``'s posting, so a
    page showing a plain-text password is not captured); the answer is a field number in chat, never the code."""
    from . import human_check
    from .plugin import PICK_CODE_FIELD_NOT_ASKED_NOTE, PICK_CODE_FIELD_QUESTION

    asked = _parse(human_check.handle(svc, {"check": "other", "question": PICK_CODE_FIELD_QUESTION.format(n=n),
                                            "target": target}, task_id=task_id))
    out = {"success": False, "error_type": "pick_code_field", "fields": n, "status": asked.get("status"),
           "capture": asked.get("capture"), "next_action": asked.get("next_action")}
    if asked.get("capture_file"):
        out["capture_file"] = asked["capture_file"]
    out["note"] = note if asked.get("status") == "asked" else PICK_CODE_FIELD_NOT_ASKED_NOTE.format(n=n)
    return out


def _show_agent(svc: Any, n: int, target: Optional[str], task_id: Optional[str], note: str) -> Optional[dict]:
    """The numbered page as a screenshot file for the agent itself to look at (no posting). ``None`` when no
    screenshot could be kept (a plain-text password on screen, no page): then the person is asked instead."""
    from . import screen_capture

    shot = _quiet(lambda: screen_capture.capture(svc.ctx, task_id, target,
                                                 folder=screen_capture.captures_dir(svc.hermes_root())), None)
    if not shot or not shot.get("path") or shot.get("reason"):
        if shot:
            screen_capture.remove(shot.get("path"))
        return None
    return {"success": False, "error_type": "pick_code_field", "fields": n, "status": "look",
            "capture": "file", "capture_file": shot["path"], "note": note}


def enter_code(svc: Any, args: dict, *, task_id: Optional[str] = None) -> str:
    from . import store_policy

    handle = str((args or {}).get("handle") or "")
    if handle:  # a saved login: its store and where it may be used, before Hermes is asked for a code
        from . import scope  # docs/protocol.md 11.13, 11.14: refused/store_disabled or config_error, one login_use line
        refused = scope.check_code(svc, handle, task_id=task_id)
        if refused is not None:
            return refused
    refused = store_policy.refusal(svc.policy(), "otp_code", "코드를 받지 않았습니다")
    if refused is not None:  # docs/protocol.md 11.14: no core login store, or a wrong setting; Hermes is not called
        return json.dumps({"success": False, "error": "store_disabled", "note": refused,
                           "browser_credentials": {"request_id": None}}, ensure_ascii=False)
    from agent.vault_backends import unlock

    call_args: dict[str, Any] = {"action": "enter_code"}
    if handle:
        call_args["handle"] = handle
    if (args or {}).get("target"):
        call_args["target"] = str(args["target"])
    on_browser = call_args.get("target", "browser") == "browser"
    field = _field_arg(args) if on_browser else None

    from . import human_check
    from .login_flow import ExecPage
    from .plugin import (BAD_CODE_FIELD_LOOK_NOTE, BAD_CODE_FIELD_NOTE, NO_CODE_FIELD_NOTE, PICK_CODE_FIELD_LOOK_NOTE,
                         PICK_CODE_FIELD_NOTE)

    page = ExecPage(svc.ctx, task_id) if on_browser else None
    core_raw = None
    keep_numbers = False
    code_field = None

    def core() -> dict:
        nonlocal core_raw
        core_raw = svc.ctx.dispatch_tool("browser_vault", call_args, task_id=task_id)
        return _parse(core_raw)

    svc.last_code_request = None
    previous = unlock.get_code_prompt_callback()
    unlock.set_code_prompt_callback(svc.code_prompt)
    try:  # contract 6-4: a code link made on this thread is preceded by the page's screenshot
        with human_check.code_capture(task_id, call_args.get("target")) as shot:
            if field is not None:  # the agent picked a numbered field after pick_code_field
                if _quiet(lambda: page.mark_code_candidate(field), False):
                    code_field = "picked"
                    result = core()
                else:  # the page changed: number again and ask again
                    n = _quiet(lambda: page.code_candidates(badges=True), 0)
                    keep_numbers = n > 0
                    result = ((_show_agent(svc, n, call_args.get("target"), task_id,
                                           BAD_CODE_FIELD_LOOK_NOTE.format(field=field, n=n))
                               or _ask_for_field(svc, n, call_args.get("target"), task_id,
                                                 BAD_CODE_FIELD_NOTE.format(field=field, n=n))) if n
                              else {"success": False, "error_type": "no_code_field", "fields": 0})
            else:
                result = core()
                if result.get("error_type") == "no_code_field":
                    n = _quiet(lambda: page.code_candidates(badges=True), 0) if page is not None else 0
                    if n == 1 and _quiet(lambda: page.mark_code_candidate(1), False):
                        code_field = "only_empty_field"  # the code link's screenshot shows the box numbered 1
                        result = core()
                    elif n > 1:
                        keep_numbers = True  # the numbers stay on the page until a field is picked
                        # The agent looks at the numbered screenshot itself first; the person only when no
                        # screenshot could be kept (a plain-text password on screen) or the agent cannot tell.
                        result = (_show_agent(svc, n, call_args.get("target"), task_id,
                                              PICK_CODE_FIELD_LOOK_NOTE.format(n=n))
                                  or _ask_for_field(svc, n, call_args.get("target"), task_id,
                                                    PICK_CODE_FIELD_NOTE.format(n=n)))
    finally:
        unlock.set_code_prompt_callback(previous)
        if page is not None and not keep_numbers:
            _quiet(page.clear_code_candidates, False)

    if result.get("error_type") == "no_code_field":
        result["note"] = NO_CODE_FIELD_NOTE
    if code_field:
        result["code_field"] = code_field
    if shot["word"] and result.get("status") != "look":  # a code link was made: attached, skipped_plain_secret, ...
        result["capture"] = shot["word"]
        if shot["file"]:
            result["capture_file"] = shot["file"]
    result["browser_credentials"] = {"request_id": svc.last_code_request}
    if handle and core_raw is not None and result.get("error_type") != "pick_code_field":
        from . import usage  # a saved login's code: one usage line (docs/protocol.md 11.12)
        usage.record_result(svc, handle, core_raw, via="enter_code_tool", requester=svc.requester("agent"),
                            task_id=task_id)
    return json.dumps(result, ensure_ascii=False)
