"""``browser_credentials_enter_code``: the site's one-time code during login, through the one-time page.

Mechanism (docs/otp-code-feasibility.md): Hermes' ``browser_vault enter_code`` asks the per-thread
code-prompt slot (``agent.vault_backends.unlock.get_code_prompt_callback``) for the code when no
authenticator key is saved. In a Slack turn the gateway puts a Slack-modal prompt in that slot, which
would carry the code through Slack. This tool runs on the agent's tool thread, swaps the slot for
``BrowserCredentials.code_prompt`` (our page, ``otp_code`` kind), dispatches Hermes' own ``browser_vault``
handler on the SAME thread through ``ctx.dispatch_tool`` (so the slot swap is what it reads, and the
Bot Desktop fence and origin checks stay Hermes'), and restores the previous callback in ``finally``.

The code exists only inside the callback's return value and Hermes' page write; it is never logged,
put in the result, or kept.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

log = logging.getLogger(__name__)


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

    from . import human_check

    svc.last_code_request = None
    previous = unlock.get_code_prompt_callback()
    unlock.set_code_prompt_callback(svc.code_prompt)
    try:  # contract 6-4: a code link made on this thread is preceded by the page's screenshot
        with human_check.code_capture(task_id, call_args.get("target")) as shot:
            raw = svc.ctx.dispatch_tool("browser_vault", call_args, task_id=task_id)
    finally:
        unlock.set_code_prompt_callback(previous)

    try:
        result = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        result = {"success": False, "error": "browser_vault returned an unreadable result"}
    if not isinstance(result, dict):
        result = {"success": False, "error": "browser_vault returned an unreadable result"}
    if result.get("error_type") == "no_code_field":
        from .plugin import NO_CODE_FIELD_NOTE
        result["note"] = NO_CODE_FIELD_NOTE
    if shot["word"]:  # a code link was made: attached, skipped_plain_secret, failed or file
        result["capture"] = shot["word"]
        if shot["file"]:
            result["capture_file"] = shot["file"]
    result["browser_credentials"] = {"request_id": svc.last_code_request}
    if handle:  # a saved login's code: one usage line (docs/protocol.md 11.12)
        from . import usage
        usage.record_result(svc, handle, raw, via="enter_code_tool", requester=svc.requester("agent"),
                            task_id=task_id)
    return json.dumps(result, ensure_ascii=False)
