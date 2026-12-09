"""Link notifications (card 5.3).

One interface, two implementations:

* ``SlackNotifier``: a normal message in the current Slack conversation/thread: a header, one bullet per fact
  (the plugin's bold label, then the value as typed), the time limit and one URL button (``action_id``
  ``browser_credentials_open``); when the request ends the same message is replaced via ``chat.update`` with
  the result in the same rows and no button, so an expired link never stays clickable in Slack. The top-level
  ``text`` (notifications, screen readers, clients without blocks) is one line without the link.
* ``TextNotifier``: ``ctx.post_message`` text (CLI, Desktop, other chats, and the fallback when the
  Slack route cannot be used); the result replaces it through the handle's ``edit``.

What leaves the machine: the link, purpose, kind, label, target profile, the variable name or site
address, and the result status. Never a value or an identifier (login id).

The Slack route uses the gateway's own adapter client so the bot account and the thread match the
conversation. That needs private gateway attributes (``docs/integration-notes.md`` lists them); when
any of them is missing the notifier falls back to the text message.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .config import DELIVERED_KINDS, OPEN_TTL_S, SUBMIT_TTL_S
from .timeouts import duration_ko
from .stores.keychain_file import name_for as keychain_file_name

log = logging.getLogger(__name__)

KIND_KO = {"api_key": "API 키", "login": "사이트 로그인", "otp_code": "일회용 코드", "secret": "비밀번호",
           "keychain_password": "키체인 비밀번호 바꾸기", "keychain_unlock": "키체인 잠금 해제",
           "bitwarden_unlock": "Bitwarden 잠금 해제", "aside_unlock": "Aside 금고 잠금 해제"}
# bitwarden_unlock (docs/protocol.md 13): the link message's store line and the result texts.
BITWARDEN_STORE_LINE = "저장: 하지 않음(비밀번호는 Bitwarden 잠금 해제에만 쓰입니다)"
BITWARDEN_DELIVERED_TEXT = "전달 완료: Bitwarden 마스터 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다."
BITWARDEN_FAILED_TEXT = "실패: 비밀번호를 넘기지 못했습니다"
# aside_unlock (docs/protocol.md 13): the store line and the delivered text; a failure uses BITWARDEN_FAILED_TEXT.
ASIDE_STORE_LINE = "저장: 하지 않음(비밀번호는 Aside 금고 잠금 해제에만 쓰입니다)"
ASIDE_DELIVERED_TEXT = "전달 완료: Aside 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다."
PASSWORD_ONLY_KINDS = ("bitwarden_unlock", "aside_unlock")  # nothing is stored; the title names the target
KEYCHAIN_FILE_KIND_NAMES = ("keychain_password", "keychain_unlock")  # config.KEYCHAIN_FILE_KINDS
KEYCHAIN_RESULT_TEXT = {"password_changed": "변경 완료: 키체인 {file}의 비밀번호를 바꿨습니다",  # docs/protocol.md 13
                        "unlocked": "잠금 해제 완료: 키체인 {file}"}
STORE_KO = {"env": ".env", "hermes_vault": "Hermes vault", "aside_vault": "Aside 금고", "bitwarden": "Bitwarden",
            "keychain": "Mac 키체인"}
# docs/protocol.md 13: the Aside vault row's sentences (tool note and Slack result). {vault}: the 8-hex vault id,
# {profiles}: its browser profiles' names, {why}: a failure word.
ASIDE_SAVED_NOTE = "Aside 금고 {vault}({profiles})에 로그인을 넣었습니다."
ASIDE_REPLACED_NOTE = "Aside 금고 {vault}({profiles})에서 같은 아이디 항목의 비밀번호를 고쳤습니다(덮어씀)."
ASIDE_OTP_NOT_SAVED_NOTE = "Aside 금고에는 2차 인증 키를 넣지 않았습니다."
ASIDE_EXISTS_NOTE = ("Aside 금고 {vault}에 같은 아이디의 항목이 있어 쓰지 않았습니다. "
                     "덮어쓰려면 overwrite=true 로 다시 요청하세요.")
ASIDE_AMBIGUOUS_NOTE = "Aside 금고 {vault}에 같은 아이디의 항목이 둘 이상이라 쓰지 않았습니다. Aside 금고에서 정리하세요."
ASIDE_LOCKED_NOTE = ("Aside 금고 {vault}가 잠겨 있어 쓰지 않았습니다. browser_credentials_unlock 을 target=\"aside\" 로 "
                     "먼저 부른 뒤 다시 요청하세요.")
ASIDE_UNKNOWN_NOTE = "Aside 금고 {vault}에 저장됐는지 알 수 없습니다. Aside 금고에서 직접 확인하세요."
ASIDE_WRONG_VAULT_NOTE = ("고른 Aside 금고 {vault}가 아닌 다른 금고 계정에 저장된 기록이 있습니다. "
                          "Aside 금고에서 직접 확인하세요.")
ASIDE_FAILED_NOTE = "Aside 금고 {vault}에 저장하지 못했습니다(사유 {why})."
ASIDE_CACHE_NOTE = "Aside 브라우저 캐시에서 이번 저장이 남긴 파일을 지우지 못했습니다."
ASIDE_RESIDUE_NOTE = "Aside 브라우저의 세션 파일에 이번에 넣은 값이 남아 있을 수 있습니다."
ASIDE_ROW_WORDS = {"exists": ASIDE_EXISTS_NOTE, "ambiguous": ASIDE_AMBIGUOUS_NOTE, "vault_locked": ASIDE_LOCKED_NOTE,
                   "unknown": ASIDE_UNKNOWN_NOTE, "wrong_vault": ASIDE_WRONG_VAULT_NOTE}


def aside_notes(rows: list) -> list:
    """The sentences of the ``aside_vault`` rows (docs/protocol.md 13): saved / edited, the authenticator key left
    out, the failure words, a clean-up that left files, a value seen in the Sessions folder."""
    out = []
    for r in rows:
        if not (isinstance(r, dict) and r.get("store") == "aside_vault"):
            continue
        fmt = {"vault": r.get("vault") or "?", "profiles": ", ".join(r.get("profiles") or []) or "-"}
        if r.get("saved") is True:
            out.append((ASIDE_REPLACED_NOTE if r.get("replaced") is True else ASIDE_SAVED_NOTE).format(**fmt))
            if r.get("otp_saved") is False:
                out.append(ASIDE_OTP_NOT_SAVED_NOTE)
        else:
            word = r.get("error") if r.get("error") in STORE_ERROR_WORDS else None
            if r.get("saved") is None and word != "wrong_vault":
                word = "unknown"  # not known whether it was saved: never "저장하지 못함"
            template = ASIDE_ROW_WORDS.get(word or "")
            out.append(template.format(**fmt) if template else
                       ASIDE_FAILED_NOTE.format(why=failure_word_text(word) if word else "unknown", **fmt))
        if r.get("cache_cleaned") is False:
            out.append(ASIDE_CACHE_NOTE)
        if r.get("residue") is True:
            out.append(ASIDE_RESIDUE_NOTE)
    return out
# Appendix A.4: the only failure words a store row may carry. Anything else (another program's text) is never
# shown, only "사유" is dropped.
STORE_ERROR_WORDS = frozenset((
    "store_timeout", "keychain_unavailable", "keychain_timeout", "keychain_acl_denied", "keychain_name_invalid",
    "keychain_value_unsupported", "keychain_line_too_long", "keychain_write_failed", "keychain_verify_failed",
    "invalid_env_var", "invalid_value", "env_write_failed", "bad_home", "env_not_writable", "masked_value",
    "verify_failed", "invalid_identifier_type", "vault_rejected", "unsupported_kind", "internal_error", "no_result",
    "would_overwrite", "otp_keep_failed",
    # the profile's keychain file (docs/protocol.md 8.4, 10)
    "keychain_locked", "keychain_create_failed", "keychain_password_unsupported",
    # the Aside vault (docs/protocol.md 9.4, 10)
    "exists", "ambiguous", "vault_locked", "vault_state_unknown", "unknown", "wrong_vault", "deadline", "busy",
    "aside_not_found", "aside_not_running", "no_vault_account", "unknown_vault", "aside_vault_disabled",
    # Bitwarden (contract 6-1; exists, ambiguous, deadline and internal_error above)
    "bitwarden_locked", "bw_not_found", "bitwarden_unreachable", "bw_failed", "bw_timeout", "unreadable_result"))
RESULT_UNKNOWN_TEXT = "저장 여부를 확인하지 못했습니다."  # appendix A.12
MAIN_TOUCHED_TEXT = "키체인 항목 `{service}`의 기존 값이 바뀌었을 수 있습니다."  # appendix A.12
# RC-1: the main write ran on an item that was not there before (``main_created``) and the save failed.
MAIN_CREATED_TEXT = "키체인에 `{service}` 항목이 새로 만들어졌고 이번에 넣은 값이 들어 있을 수 있습니다."
# Reason ``window_passed_while_saving``: submitted in time, the window passed while saving, nothing saved.
WINDOW_PASSED_WHILE_SAVING_TEXT = "만료: 저장하는 동안 제출 시간이 지났고 저장하지 못했습니다"
# Reason ``window_passed_after_failed_save`` (RC-2): a save failed and could be retried, no other submit came.
WINDOW_PASSED_AFTER_FAILED_SAVE_TEXT = "만료: 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다"
# R3-3: the first sentence is the same, letter for letter, on the page (ui/src/lib/copy.ts).
TMP_LEFT_TEXT = ("임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다. "
                 "Hermes가 도는 컴퓨터에서 README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요.")


def result_unknown(kind: str, status: str, meta: Optional[dict]) -> bool:
    """Nobody knows whether the value was written (appendix A.2 last rows): the request failed with a store result
    nobody saw (``store_timeout``, ``no_result``), or the server ended without its ``done`` line (``child_exited``)
    for a kind that saves."""
    reason = (meta or {}).get("reason")
    return status == "failed" and (reason in ("store_timeout", "no_result")
                                   or (reason == "child_exited" and kind not in DELIVERED_KINDS))


def error_word(row: dict) -> Optional[str]:
    word = row.get("error")
    return word if word in STORE_ERROR_WORDS else None


def _lifetime_parts(open_s, submit_s) -> tuple[str, str]:
    """The time-limit line's two sentences: opening (shown bold in Slack) and submitting."""
    return (f"{duration_ko(open_s)} 안에 열어야 하고 한 번만 열 수 있습니다.", f"연 뒤 {duration_ko(submit_s)} 안에 제출하세요.")


def lifetime_text(open_s, submit_s) -> str:
    """The link message's time-limit line, from the request's own limits (docs/protocol.md 9)."""
    return " ".join(_lifetime_parts(open_s, submit_s))


LIFETIME_TEXT = lifetime_text(OPEN_TTL_S, SUBMIT_TTL_S)  # with the default limits
# macos_login_password: the time line (the page shows the capture's remaining time).
NATIVE_LIFETIME_PARTS = ("캡처 유효 시간 안에 한 번만 열고 제출하세요.", "페이지의 남은 시간이 지나면 종료됩니다.")
FUNNEL_TEXT = "이 링크는 인터넷에서 열립니다(Tailscale Funnel)."
# docs/protocol.md 13: a request with overwrite=true whose preselected store already holds a value.
OVERWRITE_LINK_TEXT = "이미 있는 값을 덮어쓰는 요청입니다: {stores}."
REPLACED_SUFFIX = " (기존 값 덮어씀)"  # after a place whose earlier value was overwritten (``replaced``)
REJECTED_TEXT = "거절: 사용자가 입력 페이지에서 요청을 거절했습니다"  # reason user_cancelled
BUTTON_TEXT = "입력 페이지 열기"
ACTION_ID = "browser_credentials_open"
CALL_TIMEOUT_S = 30.0
SECTION_MAX_CHARS = 3000  # Slack: a section block's text object
HEADER_MAX_CHARS = 150  # Slack: a header block's text
# Assumed sizes, in UTF-16 units (Slack documents none for rich_text): one text element as a section's text, one
# rich_text block's texts together as the markdown block's documented total.
TEXT_ELEMENT_MAX_CHARS = 3000
RICH_TEXT_MAX_CHARS = 12000
# Review P2-1: the longest text of one list item shown whole, in UTF-16 units. Twice the longest value the specs
# bound (the Aside note at 20 profiles of 100 emoji, about 4,100), and so far under RICH_TEXT_MAX_CHARS that one
# item always fits one block. A longer value (env_var and the host of origin have no bound in the spec) shows its
# start, CUT_MARK and its end.
VALUE_MAX_CHARS = 8000
CUT_MARK = "…"
# The small line right below the list when a value is shown shortened (docs/protocol.md 13): plugin words only, the
# row's plugin label (or its place in the list) and how many characters are left out.
CUT_TEXT = "길어서 가운데를 뺀 값: {parts}. 뺀 자리에 …가 있고 앞과 끝은 그대로입니다."
CUT_PART_TEXT = "{name}({n:,}자)"
CUT_LINE_NAME = "{i}번째 줄"  # a list item without a plugin label
# The top-level text as sent, in UTF-16 units. Slack: chat.update refuses a longer text (msg_too_long, "The text field
# cannot exceed 4,000 characters"), which would leave the card with its expired button, and chat.postMessage advises
# at most 4,000. A longer one keeps its start and end, TEXT_CUT_TEXT between them (docs/protocol.md 13).
TEXT_MAX_CHARS = 4000
TEXT_CUT_TEXT = "…(가운데 {n:,}자 뺌)…"


class NotifyError(RuntimeError):
    """The link could not be shown anywhere."""


@dataclass(frozen=True)
class LinkCard:
    kind: str
    label: str
    purpose: str
    target_profile: str
    url: str
    env_var: Optional[str] = None
    origin: Optional[str] = None
    site: Optional[str] = None
    profile_editable: bool = True
    title_prefix: str = ""
    stores: tuple = ()  # RequestSpec.stores rows (appendix A.5)
    keychain: Optional[dict] = None  # RequestSpec.keychain (appendix A.5)
    open_s: int = OPEN_TTL_S  # the request's limits (RequestHandle.open_s, submit_s)
    submit_s: int = SUBMIT_TTL_S
    funnel: bool = False  # the link was added with Tailscale Funnel (RequestHandle.funnel)
    overwrite_stores: tuple = ()  # preselected stores an overwrite=true request will overwrite (store names)
    aside_excluded: int = 0  # requirement 7-4: vault accounts the check before the link left out (not open)
    native_app: Optional[str] = None  # safe display label only, never the private descriptor/PNG
    capture: bool = False  # contract 6-4: a screenshot of the page was posted right above this card


def _esc(text: str) -> str:
    """Write ``&``, ``<``, ``>`` as Slack's entities, the escaping Slack asks for in every text field (review R3-7)."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _plain(text: str) -> dict:
    """A Block Kit ``plain_text`` object: Slack shows it as typed (no bold, code, links, mentions or emoji images;
    review R3-7). Agent-written text goes only into these (escaped) and into unstyled list text (:func:`_bullet`)."""
    return {"type": "plain_text", "text": _esc(text), "emoji": False}


def _quoted(text: str) -> str:
    """An agent-written reason inside the plugin's double quotes; a ``"`` in it becomes ``'`` so the reason cannot
    close the quote and go on as if the plugin said it (review R3-7)."""
    return '"' + _flat(text).replace('"', "'") + '"'


def _flat(text: str) -> str:
    """Requester-written text on one line: every control, line or paragraph separator becomes a space
    (S-6; specs refuse these already, this keeps a raw card from adding a fake line)."""
    return "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in str(text))


def _target_line(card: LinkCard) -> Optional[str]:
    if card.kind == "macos_login_password":
        return f"앱: {card.native_app or card.label} (사람이 확인할 단일 창)"
    if card.kind == "api_key":
        return f"변수: {card.env_var}"
    if card.kind == "login":
        return f"사이트: {card.origin}"
    if card.kind == "secret":
        return None  # the keychain line names what is written
    if card.kind in KEYCHAIN_FILE_KIND_NAMES:
        return f"대상: 키체인 hermes-{card.target_profile}"
    if card.kind in PASSWORD_ONLY_KINDS:
        return None  # the title names Bitwarden or Aside
    return f"사이트: {card.site}"


def _profile_line(card: LinkCard) -> str:
    if card.kind == "macos_login_password":
        return "저장: 하지 않음(확인한 단일 창에 한 번만 전달하며 인증 성공을 뜻하지 않습니다)"
    if card.kind == "otp_code":
        return "저장: 하지 않음(코드는 로그인 페이지에 바로 입력됩니다)"
    if card.kind == "bitwarden_unlock":
        return BITWARDEN_STORE_LINE
    if card.kind == "aside_unlock":
        return ASIDE_STORE_LINE
    if card.kind == "secret":
        if (card.keychain or {}).get("listed") is True:
            return (f"로그를 남길 프로필: {card.target_profile} "
                    "(허용 목록 항목은 Mac 기본 키체인에 있어 프로필과 무관합니다)")
        return f"저장될 프로필: {card.target_profile} (키체인 {keychain_file_name(card.target_profile)})"
    if card.kind in KEYCHAIN_FILE_KIND_NAMES:
        return f"프로필: {card.target_profile} (이 대화의 프로필, 바꿀 수 없음)"
    suffix = " (페이지에서 바꿀 수 있음)" if card.profile_editable else ""
    return f"저장될 프로필: {card.target_profile}{suffix}"


def _store_lines(card: LinkCard) -> list[str]:
    """Where the value goes (plan 5.3, 6.3 R-1): the preselected stores, the keychain item's names (the plugin's
    own text) and each reason the agent wrote (quoted, so it never reads as the plugin's word).

    An allow-list item is named by its service, id, label and used_by; its account is never sent, since an existing
    item's account is often a login id or an email address (review R3-5). The plugin's own items show their fixed
    account."""
    rows = [r for r in card.stores if isinstance(r, dict) and r.get("store") in STORE_KO]
    if not rows:
        return []
    chosen = ", ".join(STORE_KO[r["store"]] for r in rows if r.get("selected")) or "없음"
    fixed = all(r.get("fixed") for r in rows)
    lines = [f"저장 위치: {chosen}" + ("" if fixed else " (페이지에서 켜고 끌 수 있음)")]
    kc_row = next((r for r in rows if r["store"] == "keychain"), None)
    kc = card.keychain or {}
    if kc_row is not None:
        head = "키체인 항목" if kc_row.get("selected") else "키체인 항목(켜면 저장)"
        if kc.get("service") and kc.get("listed"):
            lines.append(f"{head}: {_flat(kc['service'])} (허용 목록 항목 {kc.get('id')}: {_flat(kc.get('label') or '')}, "
                         f"쓰는 곳: {_flat(kc.get('used_by') or '')})")
        elif kc.get("service"):
            lines.append(f"{head}: {kc['service']} (계정 {kc.get('account')}, 이 플러그인 전용 이름)")
        else:
            lines.append(f"{head}: 쓸 수 없음(변수 이름으로 키체인 이름을 만들 수 없습니다)")
    for r in rows:
        if r.get("reason"):
            lines.append(f"Hermes가 적은 이유({STORE_KO[r['store']]}): {_quoted(r['reason'])}")
    return lines


def _title(card: LinkCard) -> str:
    if card.kind == "macos_login_password":
        return "Mac 비밀번호 입력 요청: 앱 화면을 확인하세요"
    return f"자격증명 입력 요청: {KIND_KO.get(card.kind, card.kind)}"


ASIDE_EXCLUDED_TEXT = "열려 있지 않은 Aside 금고 {n}개는 고를 수 없습니다."  # 7-4: locked or unreadable accounts left out (true for both)


# The plugin's own row labels: the words before the first ": " of a card line that the Slack card shows as a bold
# label (a styled list element) before its value (unstyled). Only these fixed words are ever styled; a line whose
# first part is not one of them is shown whole as unstyled text (review R3-7).
CARD_LABELS = frozenset({"이름표", "목적", "앱", "변수", "사이트", "대상", "저장 위치", "키체인 항목", "키체인 항목(켜면 저장)",
                         "저장", "저장될 프로필", "로그를 남길 프로필", "프로필"}
                        | {f"Hermes가 적은 이유({name})" for name in STORE_KO.values()})


def _row(line: str) -> tuple:
    """A card line as a row: ``("fact", label, value)`` when it starts with one of ``CARD_LABELS`` and ``": "``,
    else ``("line", line)``. The label is the plugin's word before the first ``": "``; everything after it, the
    agent-written text among it, is the value."""
    label, sep, value = line.partition(": ")
    if sep and value and label in CARD_LABELS:
        return ("fact", label, value)
    return ("line", line)


def _rows(card: LinkCard) -> list[tuple]:
    """The link message below the title, in order, as rows: the facts and notices (:func:`_row`), then
    ``("time", lead, rest)`` (the time-limit line) and ``("funnel", text)``. Agent-written text is unescaped."""
    target = _target_line(card)
    over = [s for s in STORE_KO if s in card.overwrite_stores]
    head = [f"이름표: {_flat(card.label)}", f"목적: {_flat(card.purpose)}"] + ([_flat(target)] if target else [])
    time = NATIVE_LIFETIME_PARTS if card.kind == "macos_login_password" else _lifetime_parts(card.open_s, card.submit_s)
    # The overwrite warning holds only the plugin's store names, so it can be bold (mrkdwn).
    return ([_row(line) for line in head + _store_lines(card)]
            + ([("warn", OVERWRITE_LINK_TEXT.format(stores=", ".join(STORE_KO[s] for s in over)))] if over else [])
            + ([("note", ASIDE_EXCLUDED_TEXT.format(n=card.aside_excluded))] if card.aside_excluded else [])
            + [_row(_profile_line(card)), ("time", *time)]
            + ([("funnel", FUNNEL_TEXT)] if card.funnel else []))


def _line_of(row: tuple) -> str:
    if row[0] == "fact":
        return f"{row[1]}: {row[2]}"
    if row[0] == "time":
        return f"{row[1]} {row[2]}"
    return row[1]


def _lines(card: LinkCard) -> list[str]:
    """The link message as lines; the first is the title, the rest hold agent-written text unescaped."""
    title = f"{card.title_prefix} {_title(card)}" if card.title_prefix else _title(card)
    return [title] + [_line_of(r) for r in _rows(card)]


def _title_block(card: LinkCard) -> dict:
    """The title as a ``header`` block (``plain_text``, larger bold type); a title with a prefix too long for the
    header's limit stays the bold ``mrkdwn`` section it was before."""
    title = _lines(card)[0]
    if _units(_esc(title)) <= HEADER_MAX_CHARS:
        return {"type": "header", "text": _plain(title)}
    head = (f"{_esc(card.title_prefix)} " if card.title_prefix else "") + f"*{_title(card)}*"
    return {"type": "section", "text": {"type": "mrkdwn", "text": _bounded(head, SECTION_MAX_CHARS)}}


def _context(text: str) -> dict:
    """A small line; within Slack's 3,000 per text (:func:`_bounded`, only an oversize title prefix gets there)."""
    element = _plain(_flat(text))
    return {"type": "context", "elements": [dict(element, text=_bounded(element["text"], SECTION_MAX_CHARS))]}


CAPTURE_HINT_TEXT = "바로 위 화면 캡처를 보고 코드를 입력하세요."  # contract 6-4


# -- the bullet list (layout B) ----------------------------------------------------------------------------------
# Each fact is one item of a ``rich_text_list`` (``bullet``): the plugin's label as a bold ``text`` element, then
# the value as ONE OR MORE ``text`` elements without a ``style`` key. Review R3-7 holds by structure:
# * agent-written text is only ever the ``text`` of an unstyled element of type ``text`` (never ``link``, ``user``,
#   ``channel``, ``usergroup``, ``broadcast``, ``emoji``, ``date``, ``color``, ``team``, and never inside
#   ``rich_text_preformatted`` or ``rich_text_quote``): the plugin builds no other element from any input;
# * a styled (bold) element holds a label of ``CARD_LABELS`` / ``RESULT_LABELS``; a line whose label is not one of
#   them is one item of unstyled text, whole;
# * every text passes :func:`_flat`, so nothing starts a second line: each fact is its own item;
# * the text goes as typed, NOT escaped: Slack does not decode entities inside rich_text text elements (``&lt;``
#   would be shown as those four characters). ``plain_text``/``mrkdwn`` objects and the top-level ``text`` keep
#   :func:`_esc`.


def _units(text: str) -> int:
    """The length Slack may count: UTF-16 code units (a character outside the BMP is two), never fewer than the
    code points. A lone surrogate, which a Python ``str`` can hold, counts one instead of failing (review P3-3)."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


# One character where text may be split: a code point, or a surrogate pair written as two code points (JSON, and so
# Slack, reads ``\ud83d\ude00`` as one emoji), which is never split (review P3-3).
_CHAR = re.compile("[\ud800-\udbff][\udc00-\udfff]|.", re.S)


def _clip(text: str, limit: int, mark: Callable[[int], str], chars: re.Pattern = _CHAR) -> tuple[str, int]:
    """``(text, 0)`` when it has at most ``limit`` UTF-16 units; else ``(start + mark(n) + end, n)`` within ``limit``,
    ``n`` the characters (``chars``) left out of the middle. A character is never cut in two."""
    if _units(text) <= limit:
        return text, 0
    parts = chars.findall(text)
    room = limit - _units(mark(len(parts)))  # the mark with as many digits as it can need
    head = used = 0
    while used + _units(parts[head]) <= room // 2:
        used += _units(parts[head])
        head += 1
    end = len(parts)
    while end > head and used + _units(parts[end - 1]) <= room:
        used += _units(parts[end - 1])
        end -= 1
    return "".join(parts[:head]) + mark(end - head) + "".join(parts[end:]), end - head


# One character of an escaped text (:func:`_esc`): one of its entities, a surrogate pair, a code point.
_SENT_CHAR = re.compile("&(?:amp|lt|gt);|[\ud800-\udbff][\udc00-\udfff]|.", re.S)


def _bounded(sent: str, limit: int) -> str:
    """An escaped text as sent, within ``limit`` UTF-16 units: when longer, its start and end with the plugin's
    ``TEXT_CUT_TEXT`` (how many characters are left out) between them; an entity is never cut (review P2-1)."""
    return _clip(sent, limit, lambda n: TEXT_CUT_TEXT.format(n=n), _SENT_CHAR)[0]


def _shown(text: str) -> tuple[str, int]:
    """A list item's text as shown and the characters left out: past ``VALUE_MAX_CHARS`` its start, ``CUT_MARK``
    and its end (review P2-1)."""
    return _clip(text, VALUE_MAX_CHARS, lambda n: CUT_MARK)


def _texts(text: str) -> list[dict]:
    """``text`` as unstyled text elements of at most ``TEXT_ELEMENT_MAX_CHARS`` UTF-16 units each, in order (Slack
    draws a section's elements as one run, so a long value reads the same; one element for all the specs allow).
    Past ``VALUE_MAX_CHARS`` only its start and end are shown (:func:`_shown`)."""
    pieces, cur, size = [], [], 0
    for ch in _CHAR.findall(_shown(text)[0]):
        n = _units(ch)
        if cur and size + n > TEXT_ELEMENT_MAX_CHARS:
            pieces.append("".join(cur))
            cur, size = [], 0
        cur.append(ch)
        size += n
    return [{"type": "text", "text": p} for p in pieces + (["".join(cur)] if cur else [])]


def _bullet(label: str, value: str) -> dict:
    """One fact: the plugin's ``label`` in bold, two spaces, the ``value`` as typed (on one line)."""
    return {"type": "rich_text_section",
            "elements": [{"type": "text", "text": label, "style": {"bold": True}}] + _texts("  " + _flat(value))}


def _literal(line: str) -> dict:
    """A line that is not a plugin label and its value: the whole line as typed, nothing bold."""
    return {"type": "rich_text_section", "elements": _texts(_flat(line))}


def _bullets(items: list) -> dict:
    return {"type": "rich_text", "elements": [{"type": "rich_text_list", "style": "bullet", "indent": 0,
                                               "elements": items}]}


def _lists(items: list) -> list[dict]:
    """The items as one bullet list; past ``RICH_TEXT_MAX_CHARS`` (only a raw card far beyond the specs) the next
    items go on in another list block right below. An item is never split between blocks."""
    groups, size = [[]], 0
    for item in items:
        n = sum(_units(e["text"]) for e in item["elements"])
        if groups[-1] and size + n > RICH_TEXT_MAX_CHARS:
            groups.append([])
            size = 0
        groups[-1].append(item)
        size += n
    return [_bullets(g) for g in groups if g]


def _fact_blocks(facts: list) -> list[dict]:
    """``("fact", label, value)`` / ``("line", line)`` rows as bullet lists (:func:`_lists`), then, when a value is
    shown shortened (:func:`_texts`), one small line saying which row and how much of it is left out (review P2-1).
    Agent-written text never reaches that line: it names a plugin label or a place in the list, and a number."""
    cut = []
    for i, r in enumerate(facts, 1):
        left_out = _shown("  " + _flat(r[2]) if r[0] == "fact" else _flat(r[1]))[1]  # the text _bullet/_literal show
        if left_out:
            name = r[1] if r[0] == "fact" else CUT_LINE_NAME.format(i=i)
            cut.append(CUT_PART_TEXT.format(name=name, n=left_out))
    return (_lists([_bullet(r[1], r[2]) if r[0] == "fact" else _literal(r[1]) for r in facts])
            + ([_context(CUT_TEXT.format(parts=", ".join(cut)))] if cut else []))


def _notice_blocks(row: tuple) -> list[dict]:
    """The overwrite warning (bold: only the plugin's words and store names) and the left-out vaults (small)."""
    if row[0] == "warn":
        return [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{_esc(row[1])}*"}}]
    return [_context(row[1])]


def _card_blocks(card: LinkCard, attempt: Optional[str] = None) -> list[dict]:
    """The link card's blocks; ``attempt``: a failed submit's line (7-7), the list's last item."""
    rows = _rows(card)
    time = next(r for r in rows if r[0] == "time")
    # The action area: the Funnel note, the time limit (bold: the plugin's own words), the capture hint right
    # before the button (docs/protocol.md 11.17), the button.
    action = ([_context(r[1]) for r in rows if r[0] == "funnel"]
              + [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{_esc(time[1])}* {_esc(time[2])}"}}]
              + ([_context(CAPTURE_HINT_TEXT)] if card.capture else [])
              + [{"type": "actions", "elements": [{"type": "button",
                                                   "text": {"type": "plain_text", "text": BUTTON_TEXT},
                                                   "url": card.url, "action_id": ACTION_ID, "style": "primary"}]}])
    facts = [r for r in rows if r[0] in ("fact", "line")] + (
        [("fact", ATTEMPTS_HEAD_TEXT, attempt)] if attempt is not None else [])
    return ([_title_block(card)]
            + _fact_blocks(facts)
            + [b for r in rows if r[0] in ("warn", "note") for b in _notice_blocks(r)]
            + action)


def build_blocks(card: LinkCard) -> list[dict]:
    """The link card: the title as a header; one bullet list with one item per fact, the plugin's label in bold and
    then its value as unstyled text, so agent-written text shows as typed (review R3-7) and no text needs a line
    break; below the list the overwrite warning (bold) and the left-out vaults (small); then the action area right
    above the button: the Funnel note, the time limit in bold (the plugin's own words) and the capture hint."""
    return _card_blocks(card)


def fallback_text(card: LinkCard) -> str:
    return "\n".join(_lines(card) + [f"{BUTTON_TEXT}: {card.url}"])


def _summary_target(card: LinkCard) -> Optional[str]:
    """What the request is for, in the notification line: a checked name (variable, site, keychain), never a
    free text the agent wrote."""
    if card.kind == "api_key":
        return card.env_var
    if card.kind == "login":
        return card.origin
    if card.kind == "otp_code":
        return card.site
    if card.kind in KEYCHAIN_FILE_KIND_NAMES:
        return f"키체인 hermes-{card.target_profile}"
    if card.kind == "secret":
        return (card.keychain or {}).get("service")
    if card.kind == "macos_login_password":
        return card.native_app
    return None


def summary_text(card: LinkCard) -> str:
    """The link card's notification line (the top-level ``text``): the title, what it is for, and the opening
    limit. Not the one-time link: the button carries it, and this line shows on lock screens."""
    lead = (NATIVE_LIFETIME_PARTS if card.kind == "macos_login_password"
            else _lifetime_parts(card.open_s, card.submit_s))[0]
    target = _summary_target(card)
    return _flat(_lines(card)[0] + (f" ({target})" if target else "") + ". " + lead)


def _row_place(row: dict, card: LinkCard, profile: str) -> str:
    if row["store"] == "env":
        return f"{row.get('env_var') or card.env_var}, 프로필 {row.get('profile') or profile}"
    if row["store"] == "hermes_vault":
        return f"{row.get('origin') or card.origin} 로그인, 프로필 {row.get('profile') or profile}"
    if row["store"] == "aside_vault":
        return f"{row.get('origin') or card.origin} 로그인, Aside 금고 {row.get('vault') or '?'}"
    if row["store"] == "bitwarden":
        return f"{row.get('origin') or card.origin} 로그인, Bitwarden"
    return f"Mac 키체인 {row.get('service') or (card.keychain or {}).get('service')}"


# Security review 3 N-3: a short gloss after a failure word, in the Slack result and the tool note. Only this word.
ERROR_WORD_GLOSS = {"keychain_acl_denied": "접근 허용 목록에 /usr/bin/security 없음",
                    "would_overwrite": "이미 값이 있어 덮어쓰지 않음",
                    "otp_keep_failed": "예전 2차 인증 키를 옮기지 못해 저장하지 않음",
                    "keychain_locked": "키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없음",
                    "bitwarden_locked": "Bitwarden 금고가 잠겨 있음"}


def failure_word_text(word: str) -> str:
    """``word`` or ``word: gloss`` (``ERROR_WORD_GLOSS``), the text after ``사유 ``."""
    gloss = ERROR_WORD_GLOSS.get(word)
    return f"{word}: {gloss}" if gloss else word


def _row_failure(row: dict, card: LinkCard, profile: str) -> str:
    if row.get("saved") is None:
        return f"{_row_place(row, card, profile)}(결과 확인 못 함)"
    word = error_word(row)
    return _row_place(row, card, profile) + (f"(사유 {failure_word_text(word)})" if word else "")


def keychain_failure_notes(rows: list, touched: str = MAIN_TOUCHED_TEXT, created: str = MAIN_CREATED_TEXT) -> list:
    """The sentences of keychain lines that did not save but whose main write ran: an earlier value may have
    changed (``main_touched``, A.13), or the item was made and may hold the value sent (``main_created``, RC-1)."""
    out = []
    for r in rows:
        if not (isinstance(r, dict) and r.get("store") == "keychain" and r.get("saved") is False):
            continue
        if r.get("main_touched") is True:
            out.append(touched.format(service=r.get("service")))
        if r.get("main_created") is True:
            out.append(created.format(service=r.get("service")))
    return out


def keychain_left_of(meta: Optional[dict]) -> Optional[dict]:
    """The end report's ``keychain_left`` (RC2-1, browser_credentials/server.py): what any attempt of the request left in
    its keychain item. Only its service, ``listed`` and the three facts; ``None`` when it is not there."""
    left = (meta or {}).get("keychain_left")
    if not isinstance(left, dict):
        return None
    return {"service": left.get("service"), "listed": left.get("listed") is True,
            **{k: left.get(k) is True for k in ("main_touched", "main_created", "tmp_left")}}


def keychain_notes(rows: list, left: Optional[dict], touched: str = MAIN_TOUCHED_TEXT,
                   created: str = MAIN_CREATED_TEXT) -> list:
    """The keychain sentences of an end report: those of its store lines (:func:`keychain_failure_notes`) and those
    of ``keychain_left`` (RC2-1), each once, earlier value first."""
    failed = [r for r in rows if isinstance(r, dict) and r.get("store") == "keychain" and r.get("saved") is False]
    out: list = []
    for template, key in ((touched, "main_touched"), (created, "main_created")):
        services = [r.get("service") for r in failed if r.get(key) is True]
        if left and left.get(key) is True:
            services.append(left.get("service"))
        out.extend(s for s in (template.format(service=v) for v in services) if s not in out)
    return out


def _then(text: str, sentences: list) -> str:
    """``text`` and the note sentences after it (docs/protocol.md 13): the result sentence ends with a period
    before the first note, so the two never read as one sentence. No note: ``text`` unchanged."""
    if not sentences:
        return text
    return (text if text.endswith(".") else text + ".") + "".join(" " + s for s in sentences)


def tmp_may_be_left(rows: list) -> bool:
    """A temporary keychain item may still hold the new value (R3-3): the keychain module said ``tmp_left``, or
    the keychain row was made without an answer of the storage process (``store_timeout``, ``no_result``), whose
    end skipped the module's own delete of the temporary item."""
    return any(isinstance(r, dict) and r.get("store") == "keychain"
               and (r.get("tmp_left") is True or r.get("error") in ("store_timeout", "no_result")) for r in rows)


def tmp_left_said(rows: list, left: Optional[dict]) -> bool:
    """The end report says a temporary item may be left: a store line says so, or an earlier attempt did (RC2-1)."""
    return tmp_may_be_left(rows) or bool(left and left.get("tmp_left") is True)


# Requirement 7-7 to 7-9 (docs/protocol.md 11, 13): a failed submit while the page stays open, and the failed
# attempts of an ended request. Plain text on the link message (Slack shows it as typed).
ATTEMPT_LINE_TEXT = "{n}번째 제출을 저장하지 못했습니다(사유 {why}). 같은 페이지에서 다시 보낼 수 있습니다. 남은 시도 {left}번."
ATTEMPTS_HEAD_TEXT = "실패한 제출"
# The page's answer words a failed submit can carry, glossed for the person reading the link message.
ATTEMPT_CODE_GLOSS = {"invalid_payload": "입력 형식 오류", "decrypt_failed": "암호화된 값을 풀지 못함",
                      "bad_sid": "세션이 맞지 않음", "replayed": "이미 받은 제출", "masked_value": "가려진 값",
                      "wrong_password": "비밀번호가 맞지 않음", "storage_failed": "저장 실패",
                      "store_unavailable": "쓸 수 없는 저장 위치", "store_failed": "저장 위치를 쓸 수 없어 끝냄"}


def _attempt_why(entry: dict) -> str:
    """The reason of one failed submit: each store and its word, else the page's answer word and its gloss."""
    parts = [f"{STORE_KO.get(s.get('store'), s.get('store'))}: {failure_word_text(s['error'])}"
             for s in entry.get("stores") or [] if isinstance(s, dict) and s.get("error") in STORE_ERROR_WORDS]
    if parts:
        return "; ".join(parts)
    code = entry.get("error_code") if isinstance(entry.get("error_code"), str) else "unknown"
    gloss = ATTEMPT_CODE_GLOSS.get(code)
    return f"{code}: {gloss}" if gloss else code


def attempt_line(event: dict) -> str:
    """The line an ``attempt_failed`` line adds to the link message (the request is still open)."""
    return ATTEMPT_LINE_TEXT.format(n=event.get("attempt"), why=_attempt_why(event), left=event.get("left"))


def _attempts_value(entries: list) -> str:
    return "; ".join(f"{a.get('attempt')}번째 {_attempt_why(a)}" for a in entries) + "."


def attempts_text(attempts: Optional[list]) -> str:
    """The failed attempts of an ended request, in order (7-9); ``""`` when there were none."""
    entries = [a for a in attempts or [] if isinstance(a, dict)]
    if not entries:
        return ""
    return f"{ATTEMPTS_HEAD_TEXT}: " + _attempts_value(entries)


# docs/protocol.md 13: the tool note of a request a store-side failure ended (7-8): the reason and what to do next.
END_NOTES = {
    "bitwarden_locked": ("Bitwarden 금고가 잠겨 있어 저장하지 못했고 요청을 끝냈습니다. `browser_credentials_unlock`을 "
                         "`target` `bitwarden`으로 불러 금고를 연 뒤 새 요청을 만드세요."),
    "vault_locked": ("Aside 금고{vault}가 잠겨 있어 저장하지 못했고 요청을 끝냈습니다. `browser_credentials_unlock`을 "
                     "`target` `aside`로 불러 금고를 연 뒤 새 요청을 만드세요."),
    "vault_state_unknown": ("Aside 금고{vault}의 잠김 상태를 읽지 못해 저장하지 못했고 요청을 끝냈습니다. "
                            "`browser_credentials_unlock`을 `target` `aside`로 불러 금고 상태를 확인한 뒤 새 요청을 "
                            "만드세요."),
    "aside_not_running": ("Aside 앱이 떠 있지 않아 저장하지 못했고 요청을 끝냈습니다. 사용자에게 Aside 앱을 띄워 "
                          "달라고 한 뒤 새 요청을 만드세요."),
}
END_NOTE_OTHER = "저장 위치를 쓸 수 없어 저장하지 못했고 요청을 끝냈습니다(사유 {why}). 원인을 고친 뒤 새 요청을 만드세요."


def end_note(word: str, vault: Optional[str] = None) -> str:
    """The tool note of a request ended by the store-side failure ``word``; ``vault``: the 8-hex vault id."""
    template = END_NOTES.get(word)
    if template is None:
        return END_NOTE_OTHER.format(why=failure_word_text(word))
    return template.format(vault=f" `{vault}`" if vault else "")


class ResultText(str):
    """A result sentence (a ``str``, letter for letter the same) that also carries its rows for the Slack result
    message: ``rows`` are ``(label, value)`` pairs, the label one of the plugin's ``RESULT_LABELS``, the value the
    same words the sentence has there (agent-written text among them, unescaped); ``prefix`` is the title prefix."""

    rows: tuple = ()
    prefix: str = ""

    def __new__(cls, text: str, rows=(), prefix: str = ""):
        obj = super().__new__(cls, text)
        obj.rows, obj.prefix = tuple(rows), prefix
        return obj


NOTE_LABEL = "참고"  # a note sentence after the result (docs/protocol.md 13)
# The labels a result row can have: the result's own first word and the plugin's row names. Only these reach a
# mrkdwn object of a result message (review R3-7).
RESULT_LABELS = frozenset({"저장 완료", "일부만 저장", "실패", "결과", "만료", "거절", "취소", "전달 완료", "변경 완료",
                           "잠금 해제 완료", "요청", "사유", "저장소", NOTE_LABEL, ATTEMPTS_HEAD_TEXT})


def _split(sentence: str) -> tuple[str, str]:
    """A plugin sentence ``"<word>: <rest>"`` (a constant, never agent text) as a result row."""
    word, _, rest = sentence.partition(": ")
    return word, rest


def result_text(card: LinkCard, status: str, meta: Optional[dict]) -> str:
    rows = (meta or {}).get("stores") or []
    notes = aside_notes(rows) + ([TMP_LEFT_TEXT] if tmp_left_said(rows, keychain_left_of(meta)) else [])
    entries = [a for a in (meta or {}).get("attempts") or [] if isinstance(a, dict)]
    tried = attempts_text(entries)
    text, parts = _result_parts(card, status, meta)
    parts = parts + [(NOTE_LABEL, s) for s in notes] + ([(ATTEMPTS_HEAD_TEXT, _attempts_value(entries))] if tried else [])
    return ResultText(_then(text, notes + ([tried] if tried else [])), parts, card.title_prefix)


def _result_text(card: LinkCard, status: str, meta: Optional[dict]) -> str:
    return _result_parts(card, status, meta)[0]


def _result_parts(card: LinkCard, status: str, meta: Optional[dict]) -> tuple[str, list]:
    """The result sentence and its rows (``(label, value)``, :class:`ResultText`), built side by side."""
    meta = meta or {}
    head = f"{card.title_prefix} " if card.title_prefix else ""
    name = f"{KIND_KO.get(card.kind, card.kind)} '{card.label}'"
    asked = ("요청", name)
    reason = meta.get("reason") or ""
    rows = [r for r in meta.get("stores") or [] if isinstance(r, dict) and r.get("store") in STORE_KO]
    profile = meta.get("target_profile") or card.target_profile
    # RC2-1: what earlier attempts of this request left in the keychain item, merged with the store lines.
    touched = keychain_notes(rows, keychain_left_of(meta))
    notes = [(NOTE_LABEL, s) for s in touched]
    if status == "saved" and rows:
        done = "; ".join(_row_place(r, card, profile) + (REPLACED_SUFFIX if r.get("replaced") is True else "")
                         for r in rows if r.get("saved") is True)
        if meta.get("partial") is True:
            failed = "; ".join(_row_failure(r, card, profile) for r in rows if r.get("saved") is not True)
            return (_then(f"{head}일부만 저장: {done}; 실패: {failed} ({name})", touched),
                    [("일부만 저장", done), ("실패", failed), asked] + notes)
        return _then(f"{head}저장 완료: {done}", touched), [("저장 완료", done)] + notes
    if result_unknown(card.kind, status, meta):
        failures = "; ".join(_row_failure(r, card, profile) for r in rows)
        tail = f" 저장소: {failures}." if rows else ""
        return (_then(f"{head}{RESULT_UNKNOWN_TEXT} ({name}){tail}", touched),
                [("결과", RESULT_UNKNOWN_TEXT), asked] + ([("저장소", failures)] if rows else []) + notes)
    if status in ("expired", "cancelled", "failed", "saved") and touched:
        rest = {k: v for k, v in meta.items() if k not in ("stores", "keychain_left")}
        text, parts = _result_parts(card, status, rest)
        return _then(text, touched), parts + notes
    if status == "saved" and card.kind in KEYCHAIN_FILE_KIND_NAMES:
        storage = meta.get("storage") or {}
        action = storage.get("action") if storage.get("action") in KEYCHAIN_RESULT_TEXT else (
            "unlocked" if card.kind == "keychain_unlock" else "password_changed")
        file = storage.get("keychain_file") or f"hermes-{card.target_profile}"
        word, rest_template = _split(KEYCHAIN_RESULT_TEXT[action])
        return head + KEYCHAIN_RESULT_TEXT[action].format(file=file), [(word, rest_template.format(file=file))]
    if status == "saved":
        storage = meta.get("storage") or {}
        profile = meta.get("target_profile") or card.target_profile
        stype = storage.get("type") or ("env" if card.kind == "api_key" else "vault")
        if stype == "env":
            where = storage.get("env_var") or card.env_var
        else:
            where = f"{storage.get('origin') or card.origin} 로그인"
        return f"{head}저장 완료: {where}, 프로필 {profile}", [("저장 완료", f"{where}, 프로필 {profile}")]
    if status == "delivered" and card.kind == "bitwarden_unlock":
        return head + BITWARDEN_DELIVERED_TEXT, [_split(BITWARDEN_DELIVERED_TEXT)]
    if status == "delivered" and card.kind == "aside_unlock":
        return head + ASIDE_DELIVERED_TEXT, [_split(ASIDE_DELIVERED_TEXT)]
    if status == "delivered":
        handed = (f"{card.site} " if card.site else "") + "일회용 코드를 로그인 페이지로 넘겼습니다"
        return (f"{head}전달 완료: {card.site or ''} 일회용 코드를 로그인 페이지로 넘겼습니다".replace("  ", " "),
                [("전달 완료", handed)])
    if status == "expired":
        if reason == "window_passed_while_saving":
            return f"{head}{WINDOW_PASSED_WHILE_SAVING_TEXT} ({name})", [_split(WINDOW_PASSED_WHILE_SAVING_TEXT), asked]
        if reason == "window_passed_after_failed_save":
            return (f"{head}{WINDOW_PASSED_AFTER_FAILED_SAVE_TEXT} ({name})",
                    [_split(WINDOW_PASSED_AFTER_FAILED_SAVE_TEXT), asked])
        if reason == "submit_window_passed":
            late = f"연 뒤 {duration_ko(card.submit_s)} 안에 제출되지 않았습니다"
            return f"{head}만료: {late} ({name})", [("만료", late), asked]
        late = f"{duration_ko(card.open_s)} 안에 열리지 않았습니다"
        return f"{head}만료: {late} ({name})", [("만료", late), asked]
    if status == "cancelled":
        if reason == "user_cancelled":  # the page's "요청 거절" button (docs/protocol.md 13)
            return f"{head}{REJECTED_TEXT} ({name})", [_split(REJECTED_TEXT), asked]
        why = {"parent_gone": "Hermes 쪽에서 요청을 거두었습니다",
               "terminated": "Hermes 쪽에서 요청을 거두었습니다"}.get(reason, "요청이 취소되었습니다")
        return f"{head}취소: {why} ({name})", [("취소", why), asked]
    code = f", 사유 {reason}" if reason else ""
    why_row = [("사유", reason)] if reason else []
    if card.kind == "otp_code":
        return (f"{head}실패: 코드를 로그인 페이지로 넘기지 못했습니다 ({name}{code})",
                [("실패", "코드를 로그인 페이지로 넘기지 못했습니다"), asked] + why_row)
    if card.kind in PASSWORD_ONLY_KINDS:
        return f"{head}{BITWARDEN_FAILED_TEXT} ({name}{code})", [_split(BITWARDEN_FAILED_TEXT), asked] + why_row
    return f"{head}실패: 저장하지 못했습니다 ({name}{code})", [("실패", "저장하지 못했습니다"), asked] + why_row


def result_blocks(text: str) -> list[dict]:
    """The result message, in the card's bullets: the result's first word as a bold label before what happened,
    then the request, the reason, the stores and each note as its own item; values as unstyled text (review R3-7).
    A text without rows (another module's sentence) is one item labelled "결과"; the title prefix is a small line
    above the list."""
    rows = getattr(text, "rows", None) or (("결과", str(text)),)
    prefix = getattr(text, "prefix", "")
    # A row whose label is not the plugin's own (another module's ResultText) is one unstyled line (R3-7).
    facts = [("fact", label, value) if label in RESULT_LABELS and value
             else ("line", f"{label}: {value}" if value else label) for label, value in rows if label or value]
    return ([_context(prefix)] if prefix else []) + _fact_blocks(facts)


# -- implementations ----------------------------------------------------------------------------------


class TextNotifier:
    """``ctx.post_message`` text; ``update`` edits it in place (or posts anew where edits are unsupported)."""

    def __init__(self, post: Callable[[str], Any]):
        self._post = post

    def post_link(self, card: LinkCard) -> Any:
        handle = self._post(fallback_text(card))
        if not getattr(handle, "ok", False):
            raise NotifyError(f"link message refused: {getattr(handle, 'error', None) or 'unknown'}")
        return handle

    def update(self, ref: Any, text: str) -> None:
        try:
            ref.edit(str(text))  # the sentence only (a ResultText's rows are for Slack blocks)
        except Exception:  # health: allow BLE001 - a failed result edit must not fail the request
            log.warning("browser-credentials: result edit failed", exc_info=True)

    def update_link(self, ref: Any, card: LinkCard, line: str) -> None:
        """The request is still open: the link message again, with ``line`` (a failed submit) at its end."""
        self.update(ref, fallback_text(card) + "\n" + line)

    def post_capture(self, path: Optional[str], comment: str, *, question: bool = False) -> str:
        """Contract 6-4. A text conversation takes no picture: ``"file"`` when there is a screenshot at ``path`` (the
        agent attaches it), else ``"failed"``. ``question``: ``comment`` is the agent's line, posted as text either
        way; :class:`NotifyError` when it is refused."""
        if question:
            handle = self._post(comment)
            if not getattr(handle, "ok", False):
                raise NotifyError(f"question refused: {getattr(handle, 'error', None) or 'unknown'}")
        return "file" if path else "failed"


@dataclass(frozen=True)
class SlackTarget:
    channel: str
    thread_ts: Optional[str]
    call: Callable[[str, dict], Any]  # (Web API method name, kwargs) -> response mapping


@dataclass(frozen=True)
class SlackRef:
    channel: str
    ts: str


class SlackNotifier:
    def __init__(self, target: SlackTarget, fallback: Optional[TextNotifier]):
        self._t = target
        self._fallback = fallback

    def _send(self, method: str, kwargs: dict) -> Any:
        """The link card and its updates: the top-level text at most ``TEXT_MAX_CHARS`` units (:func:`_bounded`)."""
        return self._t.call(method, dict(kwargs, text=_bounded(kwargs["text"], TEXT_MAX_CHARS)))

    def post_link(self, card: LinkCard) -> Any:
        # The top-level text is only the notification preview, one short line without the link; mrkdwn false and
        # parse none keep Slack from formatting it or turning addresses into links (review R3-7).
        kwargs: dict[str, Any] = {"channel": self._t.channel, "text": _esc(summary_text(card)),
                                  "blocks": build_blocks(card), "mrkdwn": False, "parse": "none",
                                  "unfurl_links": False, "unfurl_media": False}
        if self._t.thread_ts:
            kwargs["thread_ts"] = self._t.thread_ts
        try:
            resp = self._send("chat_postMessage", kwargs)
            if resp is None or not resp.get("ts"):
                raise NotifyError("chat.postMessage returned no ts")
            return SlackRef(channel=str(resp.get("channel") or self._t.channel), ts=str(resp.get("ts")))
        except Exception as exc:  # health: allow BLE001 - fall back to text
            log.warning("browser-credentials: Slack block post failed (%s); falling back to text", type(exc).__name__)
            if self._fallback is None:
                raise NotifyError("Slack post failed") from None
            return self._fallback.post_link(card)

    def update(self, ref: Any, text: str) -> None:
        if not isinstance(ref, SlackRef):
            if self._fallback is not None:
                self._fallback.update(ref, text)
            return
        try:
            self._send("chat_update", {"channel": ref.channel, "ts": ref.ts, "text": _esc(_flat(text)),
                                       "blocks": result_blocks(text), "parse": "none"})
        except Exception as exc:  # health: allow BLE001
            log.warning("browser-credentials: Slack chat.update failed (%s)", type(exc).__name__)

    def update_link(self, ref: Any, card: LinkCard, line: str) -> None:
        """The request is still open (7-7): the same link message with its button, and ``line`` (a failed submit)
        as a "실패한 제출" item at the end of the list. Each call writes the whole message, so only the latest line
        is there."""
        if not isinstance(ref, SlackRef):
            if self._fallback is not None:
                self._fallback.update_link(ref, card, line)
            return
        try:
            self._send("chat_update", {"channel": ref.channel, "ts": ref.ts,
                                       "text": _esc(_flat(summary_text(card) + " " + line)),
                                       "blocks": _card_blocks(card, attempt=line), "parse": "none"})
        except Exception as exc:  # health: allow BLE001
            log.warning("browser-credentials: Slack chat.update failed (%s)", type(exc).__name__)

    def post_capture(self, path: Optional[str], comment: str, *, question: bool = False) -> str:
        """Contract 6-4: the screenshot at ``path`` as one file message (``files_upload_v2``) with ``comment``;
        ``"attached"``, or ``"failed"`` when there is none or the upload failed. ``question``: without a picture,
        ``comment`` (the agent's line) is posted alone; :class:`NotifyError` when nothing could be posted."""
        thread = {"thread_ts": self._t.thread_ts} if self._t.thread_ts else {}
        if path:
            try:
                resp = self._t.call("files_upload_v2", {"channel": self._t.channel, **thread, "file": path,
                                                        "filename": "screen.png", "initial_comment": _esc(comment)})
                if resp is None or resp.get("ok") is False:
                    raise NotifyError("files.upload returned no file")
                return "attached"
            except Exception as exc:  # health: allow BLE001 - the question still goes out without the picture
                log.warning("browser-credentials: Slack capture upload failed (%s)", type(exc).__name__)
        if question:
            try:
                resp = self._t.call("chat_postMessage", {"channel": self._t.channel, **thread, "text": _esc(comment),
                                                         "mrkdwn": False, "parse": "none"})
                if resp is None or not resp.get("ts"):
                    raise NotifyError("chat.postMessage returned no ts")
            except Exception as exc:  # health: allow BLE001 - fall back to text
                log.warning("browser-credentials: Slack question post failed (%s); falling back to text",
                            type(exc).__name__)
                if self._fallback is None:
                    raise NotifyError("Slack post failed") from None
                self._fallback.post_capture(None, comment, question=True)
        return "failed"


# -- routing ---------------------------------------------------------------------------------------


def resolve_slack_target(ctx: Any) -> Optional[SlackTarget]:
    """The Slack conversation the calling session answers in, through the gateway's adapter client.

    Private gateway names used (any missing one raises and the caller falls back to text):
    ``hermes_cli.plugin_messages._gateway_loop``, ``ctx._manager.home_path``,
    ``SlackAdapter._client_for``, ``SlackAdapter._resolve_thread_ts``.
    Must be called from a worker thread (tool handler, sync command handler), never the gateway loop.
    """
    from gateway.plugin_messages import bound_route, resolve
    from gateway.session_context import bound_session_key
    from hermes_cli.plugin_messages import _gateway_loop

    session_key = bound_session_key()
    if not session_key:
        return None
    runner, loop = _gateway_loop()
    if runner is None or loop is None:
        return None
    route = bound_route()
    plugin_home, plugin_id = ctx._manager.home_path, ctx.plugin_id

    async def _resolve():
        target, _err = await asyncio.to_thread(resolve, runner, session_key=session_key, route=route,
                                               plugin_home=plugin_home, plugin_id=plugin_id)
        if target is None or target.platform != "slack" or target.adapter is None:
            return None
        adapter = target.adapter
        client = adapter._client_for(target.chat_id, target.metadata)
        thread_ts = adapter._resolve_thread_ts(None, target.metadata)
        return client, str(target.chat_id), (str(thread_ts) if thread_ts else None)

    resolved = asyncio.run_coroutine_threadsafe(_resolve(), loop).result(CALL_TIMEOUT_S)
    if resolved is None:
        return None
    client, channel, thread_ts = resolved

    def call(method: str, kwargs: dict) -> Any:
        coro = getattr(client, method)(**kwargs)
        return asyncio.run_coroutine_threadsafe(coro, loop).result(CALL_TIMEOUT_S)

    return SlackTarget(channel=channel, thread_ts=thread_ts, call=call)


def notifier_for_session(ctx: Any, resolver: Callable[[Any], Optional[SlackTarget]] = resolve_slack_target):
    text = TextNotifier(ctx.post_message)
    try:
        target = resolver(ctx)
    except Exception as exc:  # health: allow BLE001 - private gateway attrs moved: use text
        log.warning("browser-credentials: Slack route unavailable (%s: %s); using text messages",
                    type(exc).__name__, str(exc)[:200])
        target = None
    return SlackNotifier(target, text) if target is not None else text
