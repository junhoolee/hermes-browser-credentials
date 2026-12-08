"""The usage log of saved logins (docs/protocol.md 11.12): one ``login_use`` audit line for every attempt to use a saved
login through the plugin or Hermes' ``browser_vault``, and what the list and ``/browser-credentials log`` read back.

A line never carries a password, a one-time code, an unmasked login id or an address with a query.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from . import audit
from .inventory import mask_identifier
from .profiles import ProfileError, resolve_profile_home

log = logging.getLogger(__name__)

EVENT = "login_use"
VIAS = ("login_tool", "enter_code_tool", "core_blocked", "core_direct")


def store_name(backend: Any) -> Optional[str]:
    """The store a Hermes login backend is listed as (its own vault, ``local``, is ``hermes_vault``)."""
    if not isinstance(backend, str) or not backend:
        return None
    return "hermes_vault" if backend == "local" else backend


def _write(svc: Any, *, origin: Optional[str], requester: dict, detail: dict) -> bool:
    try:
        ok = audit.write_unbound(svc.hermes_root(), svc.session_profile(), EVENT, request_id=None,
                                 requester=requester, purpose=None, kind="login", label=None,
                                 storage={"type": "vault", "origin": origin}, detail=detail)
    except Exception as exc:  # health: allow BLE001 - the log line never changes the login's result
        log.warning("browser-credentials: the login use line could not be written (%s)", type(exc).__name__)
        return False
    if not ok:
        log.warning("browser-credentials: the login use line could not be written")
    return ok


def _detail(*, handle: Any, identifier_masked: Any, outcome: str, via: str, store: Any, reason: Any = None,
            human_check: Any = None, **extra: Any) -> dict:
    detail: dict = {"handle": handle, "identifier_masked": identifier_masked, "outcome": outcome, "via": via,
                    "store": store}
    if reason:
        detail["reason"] = reason
    if human_check:
        detail["human_check"] = human_check
    detail.update(extra)
    return detail


def record(svc: Any, *, item: Optional[dict], outcome: str, via: str, requester: dict,
           site: Optional[str] = None, reason: Optional[str] = None, human_check: Optional[str] = None,
           **extra: Any) -> bool:
    """Write one ``login_use`` line in the session profile's log. ``item``: the saved login as Hermes'
    ``browser_vault list`` shows it (or None when no login was picked). Never raises; False when not written."""
    item = item if isinstance(item, dict) else {}
    detail = _detail(handle=item.get("handle"), identifier_masked=mask_identifier(item.get("identifier")),
                     outcome=outcome, via=via, store=store_name(item.get("backend")), reason=reason,
                     human_check=human_check, **extra)
    return _write(svc, origin=item.get("origin") or site, requester=requester, detail=detail)


_WORD_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def find_item(svc: Any, handle: Any, task_id: Optional[str] = None) -> Optional[dict]:
    """The saved item ``handle`` names, from Hermes' own ``browser_vault list`` (no values); None when there is no
    handle, it is not listed (a locked manager lists nothing) or the list cannot be read."""
    handle = str(handle or "").strip()
    if not handle:
        return None
    try:
        raw = svc.ctx.dispatch_tool("browser_vault", {"action": "list"}, task_id=task_id)
        items = (json.loads(raw) if isinstance(raw, str) else dict(raw)).get("items")
    except Exception as exc:  # health: allow BLE001 - the line is then written without the login's names
        log.warning("browser-credentials: browser_vault list not readable for the use log (%s)", type(exc).__name__)
        return None
    found = [i for i in items if isinstance(i, dict) and i.get("handle") == handle] if isinstance(items, list) else []
    return dict(found[0]) if len(found) == 1 else None


def outcome_of(result: Any) -> tuple:
    """``(outcome, human_check, core_error)`` of one Hermes ``browser_vault`` fill or enter_code result, in the words
    of ``browser_credentials_login`` (docs/protocol.md 11.12). ``core_error`` is Hermes' error word, or None."""
    try:
        out = json.loads(result) if isinstance(result, str) else dict(result or {})
    except (TypeError, ValueError):
        out = {}
    if not isinstance(out, dict):
        out = {}
    if out.get("success") is True:
        return "ok", None, None
    word = out.get("error_type")
    word = word if isinstance(word, str) and _WORD_RE.fullmatch(word) else None
    if word in ("origin_mismatch", "origin_changed", "no_origin"):
        return "origin_mismatch", None, word
    if word in (None, "no_code_field"):
        return "no_field", None, word
    if word in ("prompt_unavailable", "code_declined"):
        return "needs_human", "code_without_key", word
    return "needs_human", "unknown", word


def record_result(svc: Any, handle: Any, result: Any, *, via: str, requester: dict,
                  task_id: Optional[str] = None) -> bool:
    """The line of one Hermes ``browser_vault`` fill or enter_code on a saved login, from its result. Never raises."""
    try:
        item = find_item(svc, handle, task_id) or {}
        outcome, human_check, core_error = outcome_of(result)
        extra = {"core_error": core_error} if core_error else {}
        return record(svc, item=item, outcome=outcome, via=via, requester=requester, human_check=human_check,
                      **extra)
    except Exception as exc:  # health: allow BLE001 - the log line never changes the tool's result
        log.warning("browser-credentials: the login use line could not be written (%s)", type(exc).__name__)
        return False


CORE_ACTIONS = ("fill", "enter_code")
NOT_LOGINS = ("payment", "address")  # Hermes' fill also fills these: not a saved login's use


_LOOKUP = object()  # record_blocked: look the item up (the caller has not)


def _core_attempt(svc: Any, args: Any, task_id: Optional[str], item: Any = _LOOKUP) -> Optional[tuple]:
    """``(action, item or None, handle given)`` when ``args`` try to use a saved login through Hermes'
    ``browser_vault``; None for anything else (a code without a saved login, a card, an address, other actions)."""
    if not isinstance(args, dict):
        return None
    action = str(args.get("action") or "")
    handle = str(args.get("handle") or "").strip()
    if action not in CORE_ACTIONS or (action == "enter_code" and not handle):
        return None
    if item is _LOOKUP:
        item = find_item(svc, handle, task_id)
    if item is not None and item.get("kind") in NOT_LOGINS:
        return None
    return action, item, bool(handle)


def _core_extra(action: str, item: Optional[dict], handle_given: bool) -> dict:
    extra: dict = {"action": action}
    if item is None and handle_given:  # the agent's text is never written: only that it named nothing listed
        extra["unknown_handle"] = True
    return extra


def record_blocked(svc: Any, args: Any, *, task_id: Optional[str] = None, reason: str = "direct_call_blocked",
                   item: Any = _LOOKUP) -> bool:
    """The line of a direct ``browser_vault`` fill or enter_code on a saved login that was blocked. ``item``: the
    listed item when the caller already looked it up (one ``list`` per call). Never raises."""
    try:
        got = _core_attempt(svc, args, task_id, item)
        if got is None:
            return False
        action, item, given = got
        return record(svc, item=item, outcome="refused", via="core_blocked", requester=svc.requester("agent"),
                      reason=reason, **_core_extra(action, item, given))
    except Exception as exc:  # health: allow BLE001 - the log line never changes the block
        log.warning("browser-credentials: the login use line could not be written (%s)", type(exc).__name__)
        return False


def post_tool_call(svc: Any, tool_name: str = "", args: Any = None, result: Any = None, status: Any = None,
                   error_message: Any = None, task_id: Optional[str] = None, **_kw: Any) -> None:
    """Hermes' ``post_tool_call``: the agent's own ``browser_vault`` fill or enter_code on a saved login. A call this
    plugin blocked was written by ``pre_tool_call`` already (Hermes sends status ``blocked`` with the plugin's
    message); a call another plugin blocked is written here as blocked; a call that ran is written from its result.
    The plugin's own calls (``ctx.dispatch_tool``) never come here. Never raises."""
    if tool_name != "browser_vault":
        return
    try:
        if status == "blocked":
            if str(error_message or "").startswith("browser-credentials:"):
                return
            record_blocked(svc, args, task_id=task_id, reason="blocked_by_other")
            return
        got = _core_attempt(svc, args, task_id)
        if got is None:
            return
        action, item, given = got
        outcome, human_check, core_error = outcome_of(result)
        extra = _core_extra(action, item, given)
        if core_error:
            extra["core_error"] = core_error
        record(svc, item=item, outcome=outcome, via="core_direct", requester=svc.requester("agent"),
               human_check=human_check, **extra)
    except Exception as exc:  # health: allow BLE001 - an observer hook never fails the call
        log.warning("browser-credentials: the login use line could not be written (%s)", type(exc).__name__)


# -- reading back -------------------------------------------------------------------------------------------------------
WINDOW = timedelta(days=30)


def log_path(hermes_root: str, profile: str) -> Optional[Path]:
    try:
        return resolve_profile_home(profile, hermes_root) / "logs" / "secure-input.jsonl"
    except ProfileError:
        return None


def read_uses(hermes_root: str, profile: str) -> list:
    """The ``login_use`` lines of ``profile``'s log in file order. The file is read once, line by line (it is never
    cut); a line that is not a JSON object with that event is skipped."""
    path = log_path(hermes_root, profile)
    out: list = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:  # type: ignore[arg-type]
            for text in f:
                try:
                    line = json.loads(text)
                except ValueError:
                    continue
                if isinstance(line, dict) and line.get("event") == EVENT and isinstance(line.get("detail"), dict) \
                        and _when(line) is not None:
                    out.append(line)
    except (OSError, TypeError):
        return []
    return out


def _when(line: dict) -> Optional[datetime]:
    try:
        ts = datetime.fromisoformat(str(line.get("ts")))
    except ValueError:
        return None
    return ts if ts.tzinfo is not None else ts.astimezone()


def site_of(line: dict) -> Optional[str]:
    """The line's site: the login's address (``login_use``, ``scope_change``) or the host ``logout`` cleared."""
    storage = line.get("storage") if isinstance(line.get("storage"), dict) else {}
    site = storage.get("origin")
    if site is None and line.get("event") == "session_logout" and isinstance(line.get("detail"), dict):
        site = line["detail"].get("site")
    return site if isinstance(site, str) else None


LOG_EVENTS = (EVENT, "scope_change", "session_logout")  # what /browser-credentials log shows (seam 5)


def read_log(hermes_root: str, profile: str) -> list:
    """The lines ``/browser-credentials log`` shows, in file order: ``login_use`` (as :func:`read_uses`), ``scope_change``
    and ``session_logout``. Only ``login_use`` lines count as uses or refusals."""
    path = log_path(hermes_root, profile)
    out: list = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:  # type: ignore[arg-type]
            for text in f:
                try:
                    line = json.loads(text)
                except ValueError:
                    continue
                if isinstance(line, dict) and line.get("event") in LOG_EVENTS \
                        and isinstance(line.get("detail"), dict) and _when(line) is not None:
                    out.append(line)
    except (OSError, TypeError):
        return []
    return out


def login_key(line: dict) -> tuple:
    """(store, site, masked id): what a login row of the list shows, so the two can be matched without a handle."""
    d = line["detail"]
    return d.get("store"), site_of(line), d.get("identifier_masked")


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


USE_OUTCOMES = ("ok", "submitted")  # the lines "마지막 사용, 최근 30일 N회" counts


def summarize(uses: list, now: Optional[datetime] = None) -> dict:
    """``logins``: per (store, site, masked id) the last use time and the number of uses in the last 30 days (a use is
    a line with outcome :data:`USE_OUTCOMES`: ``submitted`` of the 0.8.0 login tool, ``ok`` of 0.7.0 lines and of
    the other ways in); ``refused_30d``: ``refused`` lines in the last 30 days; ``since``: the first line's time and
    whether it is less than 30 days ago (the counts then start there)."""
    now = now or _now()
    start = now - WINDOW
    logins: dict = {}
    refused = 0
    by_reason: dict = {}
    for line in uses:
        when = _when(line)
        outcome = line["detail"].get("outcome")
        if outcome == "refused" and when >= start:
            refused += 1
            reason = line["detail"].get("reason")
            reason = reason if isinstance(reason, str) and _WORD_RE.fullmatch(reason) else "unknown"
            by_reason[reason] = by_reason.get(reason, 0) + 1
        if outcome not in USE_OUTCOMES:
            continue
        entry = logins.setdefault(login_key(line), {"last_used": None, "uses_30d": 0})
        if entry["last_used"] is None or when >= _when({"ts": entry["last_used"]}):
            entry["last_used"] = line["ts"]
        if when >= start:
            entry["uses_30d"] += 1
    first = _when(uses[0]) if uses else None
    return {"logins": logins, "refused_30d": refused, "refused_by_reason": by_reason,
            "since": uses[0]["ts"] if uses else None, "since_within_30d": first is not None and first > start}


# -- the list (docs/protocol.md 11.10, 11.12) ---------------------------------------------------------------------------
NOT_LOGIN_ROWS = ("env", "keychain_file", "keychain_default", "aside_vault")  # rows whose items are no saved login


def annotate_inventory(result: dict, uses: list, now: Optional[datetime] = None) -> dict:
    """The inventory result with ``last_used`` and ``uses_30d`` on every login item (Hermes' vault and its login
    backends) and ``usage`` (``refused_30d``, ``since``, ``since_within_30d``) on the result. A login item is matched
    to its lines by store, site and masked id: the list shows no handle."""
    from . import inventory
    if not isinstance(result, dict) or result.get("success") is not True:
        return result
    s = summarize(uses, now)
    out = json.loads(json.dumps(result))
    for row in out.get("stores") or []:
        if row.get("store") in NOT_LOGIN_ROWS:
            continue
        for item in row.get("items") or []:
            got = s["logins"].get((row.get("store"), item.get("site"), item.get("identifier")), {})
            item["last_used"] = got.get("last_used")
            item["uses_30d"] = got.get("uses_30d", 0)
    out["usage"] = {"refused_30d": s["refused_30d"], "refused_by_reason": s["refused_by_reason"], "since": s["since"],
                    "since_within_30d": s["since_within_30d"]}
    return inventory.public(out)


def when_text(ts: Any) -> str:
    """``YYYY-MM-DD HH:MM`` of a line's time, in the offset it was written with (the Mac's local time)."""
    when = _when({"ts": ts})
    return when.strftime("%Y-%m-%d %H:%M") if when else str(ts)


def item_text(item: dict) -> str:
    """The tail of a login item's line in the list: its last use and its uses of the last 30 days."""
    if "uses_30d" not in item:
        return ""
    if not item.get("last_used"):
        return ", 사용 기록 없음"
    return f", 마지막 사용 {when_text(item['last_used'])}, 최근 30일 {item.get('uses_30d') or 0}회"


REASON_SHORT_KO = {"scope": "쓸 수 없는 곳에서", "approval_denied": "승인 거절", "approval_timeout": "승인 시간 지남",
                   "store_disabled": "꺼진 저장 위치", "config_error": "설정 오류",
                   "direct_call_blocked": "직접 채우려 해서 막음", "blocked_by_other": "다른 플러그인이 막음"}


def refused_text(count: Any, by_reason: Any = None) -> Optional[str]:
    """``거절된 시도 N건(최근 30일)`` and, when known, ``: <까닭> n건, ...`` (only the reasons that happened, in the
    order of :data:`REASON_SHORT_KO`, an unknown reason last)."""
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        return None
    text = f"거절된 시도 {count}건(최근 30일)"
    if isinstance(by_reason, dict) and by_reason:
        order = list(REASON_SHORT_KO) + sorted(k for k in by_reason if k not in REASON_SHORT_KO)
        parts = [f"{REASON_SHORT_KO.get(k, '사유 모름')} {by_reason[k]}건" for k in order
                 if isinstance(by_reason.get(k), int) and by_reason[k] > 0]
        if parts:
            text += ": " + ", ".join(parts)
    return text


def refused_line(count: Any, prefix: str, by_reason: Any = None) -> Optional[str]:
    text = refused_text(count, by_reason)
    if text is None:
        return None
    return (f"{text}. 사이트별로는 {prefix}browser-credentials log <사이트>, 모든 사이트는 {prefix}browser-credentials log "
            "로 봅니다.")


def since_line(summary: Any) -> Optional[str]:
    if not isinstance(summary, dict) or summary.get("since_within_30d") is not True or not summary.get("since"):
        return None
    return f"최근 30일 횟수는 기록을 시작한 {when_text(summary['since'])[:10]}부터 셉니다."


def list_head_lines(summary: Any, prefix: str) -> list:
    """The list's lines under its title: the refused attempts (when there are some) and where the counts start."""
    summary = summary if isinstance(summary, dict) else {}
    return [x for x in (refused_line(summary.get("refused_30d"), prefix, summary.get("refused_by_reason")),
                        since_line(summary)) if x]


# -- /browser-credentials log <사이트> (docs/protocol.md 11.12) -----------------------------------------------------------------
LOG_LIMIT = 20
OUTCOME_KO = {"submitted": "제출함", "ok": "성공", "no_login": "저장된 로그인 없음",
              "ambiguous": "로그인이 여럿이라 고르지 않음", "origin_mismatch": "페이지 주소가 저장된 사이트와 달라 멈춤",
              "no_field": "입력칸을 찾지 못함", "needs_human": "사람 확인 필요", "rejected": "사이트가 거절", "refused": "거절", "timeout": "시간 초과"}
# device_approval: the login tool no longer returns it (0.9.0), but log lines written by 0.8.x still hold it.
HUMAN_CHECK_KO = {"captcha": "보안 문자", "device_approval": "휴대폰 승인",
                  "code_without_key": "일회용 코드, 저장된 2차 인증 키 없음", "unknown": "종류 모름"}
REASON_KO = {"scope": "쓸 수 있는 곳이 아님", "approval_denied": "승인 거절", "approval_timeout": "승인 시간 지남",
             "store_disabled": "이 프로필에서 꺼진 저장 위치", "config_error": "설정 오류",
             "direct_call_blocked": "에이전트가 직접 채우려 해서 막음", "blocked_by_other": "다른 플러그인이 막음"}
VIA_KO = {"login_tool": "로그인 도구", "enter_code_tool": "코드 입력 도구", "core_blocked": "에이전트의 직접 호출",
          "core_direct": "에이전트의 직접 호출(막지 않음)"}
SITE_ARG_KO = "사이트는 호스트 이름(login.example.com)이나 주소(https://login.example.com)로 적습니다."
_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


def _code(value: Any) -> str:
    inner = str(value if value is not None else "").replace("`", "")
    return f"`{inner}`" if inner else "``"


def host_of(site: Any) -> Optional[str]:
    """The host of a site argument or a line's site (an address or a host[:port]), lower-case; None if neither."""
    if not isinstance(site, str) or not site.strip():
        return None
    text = site.strip().lower()
    try:
        host = urlsplit(text if "://" in text else "https://" + text).hostname
    except ValueError:
        return None
    host = (host or "").rstrip(".")
    return host if _HOST_RE.fullmatch(host) else None


def _on_host(line: dict, host: str) -> bool:
    h = host_of(site_of(line))
    return h is not None and (h == host or h.endswith("." + host))


def result_text(detail: dict) -> str:
    outcome = detail.get("outcome")
    words = OUTCOME_KO.get(outcome, "결과 모름")
    if outcome == "needs_human" and detail.get("human_check"):
        words += f"({HUMAN_CHECK_KO.get(detail['human_check'], '종류 모름')})"
    if outcome == "refused" and detail.get("reason"):
        words += f"({REASON_KO.get(detail['reason'], '사유 모름')})"
    return words


def caller_text(requester: Any) -> str:
    """Who asked: the cron job's name, or the chat platform and user."""
    req = requester if isinstance(requester, dict) else {}
    cron = req.get("cron") if isinstance(req.get("cron"), dict) else None
    if cron:
        return f"예약 작업 {_code(cron.get('name') or cron.get('id'))}"
    platform, user = str(req.get("platform") or ""), str(req.get("user_id") or "")
    name = "Slack" if platform == "slack" else platform
    if name and user:
        return f"{name} 사용자 {_code(user)}"
    if name:
        return f"{name} 대화"
    return "알 수 없음"


CHANGE_KO = {"initial": "쓸 수 있는 곳을 처음 정함", "apply": "제안한 쓸 수 있는 곳을 확정함",
             "allow_user": "쓸 수 있는 곳에 사용자를 더함", "allow_job": "쓸 수 있는 곳에 예약 작업을 더함",
             "deny_user": "쓸 수 있는 곳에서 사용자를 뺌", "deny_job": "쓸 수 있는 곳에서 예약 작업을 뺌",
             "clear": "쓸 수 있는 곳을 지움", "approval_on": "승인 필요를 켬", "approval_off": "승인 필요를 끔"}


def event_text(line: dict) -> str:
    """What happened, for each kind of line the log shows."""
    d = line["detail"]
    if line.get("event") == "scope_change":
        return CHANGE_KO.get(d.get("change"), "쓸 수 있는 곳을 바꿈")
    if line.get("event") == "session_logout":
        cookies = d.get("aside_cookies")
        aside = "Aside 쿠키 지우지 않음" if d.get("aside_status") in ("off", "not_set_up") or cookies is None \
            else f"Aside 쿠키 {cookies}개"
        return f"세션 지움({aside}, 쿠키 파일 {d.get('session_files') or 0}개)"
    return result_text(d)


def _row_text(line: dict, host: Optional[str]) -> str:
    """One line of the log. ``host``: the site asked for (its subdomains name their site), or ``None`` for every
    site (each line names its site, "사이트 모름" when the line has none)."""
    d = line["detail"]
    parts = [f"{when_text(line['ts'])} {event_text(line)}", f"시킨 곳 {caller_text(line.get('requester'))}"]
    if d.get("identifier_masked"):
        parts.append(f"아이디 {_code(d['identifier_masked'])}")
    if line.get("event", EVENT) == EVENT:
        parts.append(VIA_KO.get(d.get("via"), "들어온 길 모름"))
    line_host = host_of(site_of(line))
    if host is None:
        parts.append(f"사이트 {_code(line_host)}" if line_host else "사이트 모름")
    elif line_host != host:
        parts.append(f"사이트 {_code(site_of(line))}")
    return "- " + ", ".join(parts)


def log_text(uses: list, site: Any, *, profile: str, prefix: str = "!", now: Optional[datetime] = None) -> str:
    """The answer of ``/browser-credentials log <사이트>``: the site's (and its subdomains') last :data:`LOG_LIMIT` lines,
    newest first, each with its time, result, caller, masked id and way in; the refused attempts of the last 30 days
    on top. ``site`` ``None``: every site, a line without a site included. Made by the command handler; no model
    reads or writes it."""
    if site is None:
        host, mine = None, list(uses)
        if not mine:
            return f"저장된 로그인을 쓴 기록이 없습니다(프로필 {profile}, 0건)."
        title = "모든 사이트의"
    else:
        host = host_of(site)
        if host is None:
            return SITE_ARG_KO
        mine = [u for u in uses if _on_host(u, host)]
        if not mine:
            return f"{_code(host)}에서 저장된 로그인을 쓴 기록이 없습니다(프로필 {profile}, 0건)."
        title = _code(host)
    mine.sort(key=_when, reverse=True)
    shown = mine[:LOG_LIMIT]
    lines = [f"{title} 로그인 사용 기록(프로필 {profile}): 최신순 {len(shown)}건, 전체 {len(mine)}건"]
    s = summarize([u for u in mine if u.get("event", EVENT) == EVENT], now)  # uses and refusals: login_use only
    refused = refused_text(s["refused_30d"], s["refused_by_reason"])
    if refused:
        lines.append(f"{refused}.")
    lines += [_row_text(u, host) for u in shown]
    return "\n".join(lines)


def record_login_exit(svc: Any, rec: dict) -> bool:
    """The line of one ``browser_credentials_login`` end, from its exit record (docs/protocol.md 11.11.2)."""
    detail = _detail(handle=rec.get("handle"), identifier_masked=rec.get("identifier_masked"),
                     outcome=str(rec.get("outcome")), via="login_tool", store=store_name(rec.get("backend")),
                     reason=rec.get("reason"), human_check=rec.get("human_check"))
    return _write(svc, origin=rec.get("site"), requester=dict(rec.get("requester") or {}), detail=detail)
