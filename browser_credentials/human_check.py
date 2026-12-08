"""Second-factor steps handed to the user with a screenshot instead of stopping (contract 6-4).

- ``browser_credentials_human_check`` (:data:`SCHEMA`, :func:`handle`): a phone/app approval (``device_approval``),
  a captcha (``captcha``) or another step only a person can do (``other``). The plugin takes a screenshot of the
  task's page (:mod:`screen_capture`), posts it with the agent's one-line question in this conversation and returns
  at once with what the agent does next (``next_action``). No waiting, no watcher thread.
- The one-time code link of ``browser_credentials_enter_code`` (:func:`launch_code_link`, called by
  ``BrowserCredentials.code_prompt``): the screenshot goes out first ("코드를 요구하는 화면입니다."), then the link
  card, which says the screenshot is right above it.

No screenshot is taken while a password is visible as plain text on the page; a masked password field is fine.
In a conversation that is not Slack the plugin posts no picture: the result gives the file (``capture_file``).
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import logging
import threading
from typing import Any, Iterator, Optional

from . import screen_capture

log = logging.getLogger(__name__)

TOOL_NAME = "browser_credentials_human_check"
SHORT_DESCRIPTION = "로그인 중 사람 확인(번호 승인, 캡차)을 화면 캡처와 함께 사용자에게 넘기기"
CHECKS = ("device_approval", "captcha", "other")
QUESTION_MAX_CHARS = 300

SCHEMA = {
    "name": TOOL_NAME,
    "description": (
        "Hand a second-factor step to the user instead of stopping: call it when the page waits for a phone/app "
        "approval (check \"device_approval\"), shows a captcha (\"captcha\"), or needs another action only a person "
        "can do (\"other\"). The plugin takes a screenshot of the current page, posts it with your one-line question "
        "in this conversation, and tells you what to do next (next_action). It does not take the screenshot when a "
        "password is visible as plain text on the page. For a one-time code field use browser_credentials_enter_code "
        "instead; never ask for a code or a password in chat. "
        "로그인이 사람 확인에서 막히면 중단하지 말고 이 도구로 사용자에게 넘긴다."),
    "parameters": {
        "type": "object",
        "properties": {
            "check": {"type": "string", "enum": list(CHECKS),
                      "description": "What the page waits for: a phone/app approval, a captcha, or something else a "
                                     "person must do."},
            "question": {"type": "string",
                         "description": "One Korean line for the user (1-300 chars): what to do, or what to answer "
                                        "in chat."},
            "target": {"type": "string", "enum": ["browser", "preview"],
                       "description": "Same as browser_vault target (default browser)."},
        },
        "required": ["check", "question"],
    },
}

NEXT_ACTION = {"device_approval": "wait_for_page_change", "captcha": "wait_for_chat_reply",
               "other": "wait_for_chat_reply"}
NOTES = {
    "wait_for_chat_reply": ("사용자에게 물었습니다. 이 턴을 끝내고 사용자의 답을 기다리세요. 답이 오면 그 글자를 화면의 칸에 "
                            "넣고 제출하세요. 캡차 답은 비밀이 아닙니다."),
    "wait_for_page_change": ("사용자에게 물었습니다. 화면 주소와 상태를 10초 간격으로 12번까지 다시 확인하세요. 화면이 "
                             "넘어가면 이어서 진행하세요. 2분 안에 넘어가지 않으면 사용자에게 승인했는지 채팅으로 묻고 "
                             "답을 기다리세요."),
}
NOTE_NOT_SLACK = "이 대화에는 플러그인이 그림을 올릴 수 없습니다. `capture_file`의 그림을 답글에 첨부하세요."
NOTE_BAD_QUESTION = ("질문이 비어 있거나 300자를 넘어 사용자에게 묻지 않았습니다. 사용자가 할 일이나 채팅으로 답할 것을 "
                     "한국어 한 줄(300자 이내)로 써서 다시 부르세요.")
NOTE_NO_CHANNEL = "이 대화에 글을 올릴 수 없어 사용자에게 묻지 않았습니다."
NOT_ASKED = "사용자에게 묻지 않았습니다"
CODE_COMMENT = "코드를 요구하는 화면입니다."


# -- the screenshot before a code link -------------------------------------------------------------------------------------

_local = threading.local()


@contextlib.contextmanager
def code_capture(task_id: Optional[str], target: Optional[str]) -> Iterator[dict]:
    """``browser_credentials_enter_code``: while Hermes' ``browser_vault`` runs on this thread, a code link made by
    ``code_prompt`` is preceded by a screenshot of ``task_id``'s page. Yields ``{"word", "file"}`` filled in then."""
    info = {"task_id": task_id, "target": target, "word": None, "file": None}
    previous = getattr(_local, "code", None)
    _local.code = info
    try:
        yield info
    finally:
        _local.code = previous


def code_context() -> Optional[dict]:
    return getattr(_local, "code", None)


class _CardNotifier:
    """The notifier of a code link: the link card says whether the screenshot is right above it."""

    def __init__(self, inner: Any, capture: bool):
        self._inner, self._capture = inner, capture

    def post_link(self, card):
        return self._inner.post_link(dataclasses.replace(card, capture=self._capture))

    def update_link(self, ref, card, line):
        return self._inner.update_link(ref, dataclasses.replace(card, capture=self._capture), line)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _LaunchAs:
    """``svc`` as ``BrowserCredentials.launch`` sees it, posting with ``notifier`` (the one the screenshot used)."""

    def __init__(self, svc: Any, notifier: Any):
        self._svc, self._notifier = svc, notifier

    def _notifier_factory(self, _ctx):
        return self._notifier

    def __getattr__(self, name):
        return getattr(self._svc, name)


def launch_code_link(svc: Any, spec: Any):
    """``svc.launch(spec)`` for ``code_prompt``. Called through ``browser_credentials_enter_code``
    (:func:`code_capture`): first the screenshot, then the link card. Otherwise (Hermes' own ``browser_vault`` call,
    whose task is not known here) no screenshot."""
    info = code_context()
    if info is None:
        return svc.launch(spec)
    shot = screen_capture.capture(svc.ctx, info["task_id"], info["target"],
                                  folder=screen_capture.captures_dir(svc.hermes_root()))
    notifier = svc._notifier_factory(svc.ctx)
    try:
        word = notifier.post_capture(shot["path"], CODE_COMMENT)
    except Exception as exc:  # health: allow BLE001 - the code link still goes out
        log.warning("browser-credentials: code screen capture not posted (%s)", type(exc).__name__)
        word = "failed"
    if shot["reason"] == "plain_secret_visible":
        word = "skipped_plain_secret"
    if word == "file":
        info["file"] = shot["path"]
    else:
        screen_capture.remove(shot["path"])
    info["word"] = word
    log.info("browser-credentials: code screen capture %s", word)
    proxy = _LaunchAs(svc, _CardNotifier(notifier, word == "attached"))
    return type(svc).launch(proxy, spec)


# -- browser_credentials_human_check ---------------------------------------------------------------------------------------

def _result(status: str, check: str, *, reason: Optional[str] = None, capture: Optional[str] = None,
            next_action: Optional[str] = None, note: str = "", capture_file: Optional[str] = None) -> str:
    out: dict[str, Any] = {"success": status == "asked", "status": status}
    if reason:
        out["reason"] = reason
    out.update(check=check, capture=capture, next_action=next_action, note=note)
    if capture_file:
        out["capture_file"] = capture_file
    out["browser_credentials"] = {"request_id": None}
    return json.dumps(out, ensure_ascii=False)


def handle(svc: Any, args: dict, *, task_id: Optional[str] = None) -> str:
    from . import store_policy

    args = args if isinstance(args, dict) else {}
    check = str(args.get("check") or "")
    check = check if check in CHECKS else "other"
    raw = args.get("question")
    question = " ".join(raw.split()) if isinstance(raw, str) else ""  # one line
    if not question or len(question) > QUESTION_MAX_CHARS:
        return _result("not_asked", check, reason="bad_question", note=NOTE_BAD_QUESTION)
    policy = svc.policy()
    if policy.state == "error":
        return _result("not_asked", check, reason="config_error",
                       note=store_policy.config_error_text(policy, NOT_ASKED))
    if not (store_policy.core_login_enabled(policy) or store_policy.kind_enabled(policy, "login")):
        return _result("not_asked", check, reason="store_disabled",
                       note=store_policy.refusal(policy, "login", NOT_ASKED) or NOT_ASKED)
    target = args.get("target") if args.get("target") in ("browser", "preview") else None
    shot = screen_capture.capture(svc.ctx, task_id, target, folder=screen_capture.captures_dir(svc.hermes_root()))
    try:
        word = svc._notifier_factory(svc.ctx).post_capture(shot["path"], question, question=True)
    except Exception as exc:  # health: allow BLE001 - nowhere to ask
        log.warning("browser-credentials: human check not posted (%s)", type(exc).__name__)
        screen_capture.remove(shot["path"])
        return _result("not_asked", check, reason="no_channel", note=NOTE_NO_CHANNEL)
    if shot["reason"] == "plain_secret_visible":
        word = "skipped_plain_secret"
    next_action = NEXT_ACTION[check]
    note = NOTES[next_action]
    capture_file = None
    if word == "file":
        capture_file = shot["path"]
        note = note + " " + NOTE_NOT_SLACK
    else:
        screen_capture.remove(shot["path"])
    log.info("browser-credentials: human check %s asked (capture %s)", check, word)
    return _result("asked", check, capture=word, next_action=next_action, note=note, capture_file=capture_file)


def sweep_captures(svc: Any) -> None:
    """At unload: capture files older than 10 minutes (those left for the agent) go."""
    try:
        screen_capture.sweep(screen_capture.captures_dir(svc.hermes_root()))
    except Exception:  # health: allow BLE001 - cleanup must not fail the unload
        log.warning("browser-credentials: capture sweep at unload failed")
