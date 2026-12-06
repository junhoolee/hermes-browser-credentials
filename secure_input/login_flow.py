"""``secure_input_login``: log in with a saved login in one tool call (docs/protocol.md 13).

The agent opens the site's login page first, then calls the tool with ``site`` or ``handle``. On the task's default
browser session's current page the tool types the saved login id, moves past an id-only screen, has Hermes fill the
password, submits, has Hermes enter the one-time code when the login has an authenticator key, and judges the end.

Where values go:

- The password and the one-time code are written only by Hermes' own ``browser_vault`` (``fill``, ``enter_code``)
  through ``ctx.dispatch_tool``: its exact-origin check (``_bound_page_origin``) and its redaction registration stay
  Hermes'. This module never reads a password or a code and holds none in a variable.
- The login id is not a secret; it is typed into the page by the page driver. Results and log lines show it masked.
- Page work that is not a secret (read the screen, type the id, press buttons, wait, clear fields) runs through
  ``browser_exec`` on the default session (:class:`ExecPage`). The page answers with booleans and the page address only;
  no screen text, no field value and no screenshot comes back.

Every end goes through :meth:`LoginFlow._exit` (the one exit): it clears the password and code fields of the page on
every end that is not a success, builds the result and calls :data:`EXIT_HOOKS`. :func:`authorize` is the one gate
every login passes before Hermes is asked to fill anything.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from .inventory import mask_identifier
from .timeouts import SETTING_LOGIN_TIMEOUT, parse_login_timeout

log = logging.getLogger(__name__)

OUTCOMES = ("ok", "no_login", "ambiguous", "origin_mismatch", "no_field", "needs_human", "rejected", "refused",
            "timeout")
HUMAN_CHECKS = ("captcha", "device_approval", "code_without_key", "unknown")
REFUSE_REASONS = ("scope", "approval_denied", "approval_timeout", "store_disabled", "config_error")

SETTING_HINTS = "login_hints"
HINT_FIELDS = ("identifier_selector", "next_selector", "submit_selector", "success_url_pattern", "allow_new_password")
HINT_TEXT_MAX = 200

STATE_KEYS = ("url", "id_field", "id_filled", "pw", "pw_new_only", "otp", "otp_unlabeled", "captcha", "approval",
              "error", "stay", "chooser", "busy", "iframe")
STEP_WAIT_S = 15.0  # longest wait for one screen change; the call's own limit still applies
MAX_STEPS = 12  # screens one call walks at most (id, password, code, interstitials ...)


@dataclass
class Outcome:
    outcome: str
    human_check: Optional[str] = None
    reason: Optional[str] = None
    candidates: Optional[list] = None


class _Timeout(Exception):
    pass


# -- the two places later work attaches to ----------------------------------------------------------------------------
def authorize(login: dict, requester: dict, gate: Any = None) -> Optional[str]:
    """The gate before any value is released: ``None`` allows, a word of :data:`REFUSE_REASONS` refuses (Hermes' fill
    is then never called). ``gate``: the plugin's :class:`secure_input.scope.Gate` (where the login may be used and
    whether it needs a person's approval); without one everything is allowed."""
    return gate.authorize(login, requester) if gate is not None else None


EXIT_HOOKS: list[Callable[[dict], None]] = []  # each gets the exit record (no values); the usage log attaches here


# -- small helpers ----------------------------------------------------------------------------------------------------
def _origin_parts(url: Any) -> Optional[tuple]:
    """``(scheme://host[:port], path)`` of ``url``: user info, query and fragment dropped; None if not an address."""
    if not isinstance(url, str) or "://" not in url:
        return None
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not parts.scheme or not host:
        return None
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme.lower()}://{host}{f':{port}' if port is not None else ''}", parts.path or "/"


def page_address(url: Any) -> Optional[str]:
    """``scheme://host[:port]/path`` of ``url`` (user info, query and fragment dropped), or ``None``."""
    got = _origin_parts(url)
    return got[0] + got[1] if got else None


def origin_of(url: Any) -> Optional[str]:
    got = _origin_parts(url)
    return got[0] if got else None


def _host(origin: Optional[str]) -> str:
    return (urlsplit(origin).hostname or "") if origin else ""


def login_origins(login: dict) -> list[str]:
    out = [str(login.get("origin") or "")] + [str(o) for o in (login.get("allowed_origins") or [])]
    return [o.lower() for o in dict.fromkeys(out) if o]


def site_matches(site: str, login: dict) -> bool:
    """``site`` (an address or a host, port optional) names this login: an address compares by origin, a host by host
    and port (a host without a port matches any port)."""
    text = site.strip().lower()
    if not text:
        return False
    if "://" in text:
        want = origin_of(text)
        return want is not None and want in login_origins(login)
    parts = urlsplit("https://" + text)
    for origin in login_origins(login):
        o = urlsplit(origin)
        if parts.port is not None:
            if (o.hostname, o.port) == (parts.hostname, parts.port):
                return True
        elif o.hostname == parts.hostname:
            return True
    return False


def signature(state: dict) -> str:
    """What a screen looks like to the flow (the page driver compares the same list while it waits)."""
    return json.dumps([state.get(k) for k in STATE_KEYS])


def parse_hints(value: Any) -> dict:
    """``login_hints``: ``{origin: {identifier_selector, next_selector, submit_selector, success_url_pattern,
    allow_new_password}}``. An entry with a wrong field is left out whole; the log line names its number and the field,
    never its text."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        log.warning("secure-input: setting %s is not a table of sites; ignored", SETTING_HINTS)
        return {}
    out: dict = {}
    for index, (origin, entry) in enumerate(value.items(), start=1):
        bad = _bad_hint_field(origin, entry)
        if bad is not None:
            log.warning("secure-input: %s item %d left out (field %s)", SETTING_HINTS, index, bad)
            continue
        out[origin_of(origin)] = dict(entry)
    return out


def _bad_hint_field(origin: Any, entry: Any) -> Optional[str]:
    if not isinstance(origin, str) or origin_of(origin) is None:
        return "origin"
    if not isinstance(entry, dict):
        return "entry"
    for key, val in entry.items():
        if key not in HINT_FIELDS:
            return str(key) if isinstance(key, str) and len(key) <= 40 else "unknown"
        if key == "allow_new_password":
            if not isinstance(val, bool):
                return key
            continue
        if not isinstance(val, str) or not val.strip() or len(val) > HINT_TEXT_MAX:
            return key
        if key == "success_url_pattern":
            try:
                re.compile(val)
            except re.error:
                return key
    return None


# -- the flow ---------------------------------------------------------------------------------------------------------
@dataclass
class _Run:
    login: Optional[dict] = None
    hint: dict = field(default_factory=dict)
    password_sent: int = 0
    code_sent: int = 0
    id_steps: int = 0
    last_url: Optional[str] = None
    asked_site: Optional[str] = None  # the site argument as an origin or a host, for the exit record


_HOST_ARG_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,252})(:[0-9]{1,5})?$")


def asked_site(site: Any) -> Optional[str]:
    """The ``site`` argument as an origin (an address: user info, path, query dropped) or a host[:port]; None when it
    is neither, so no free text of the agent's reaches the record."""
    text = str(site or "").strip().lower()
    if "://" in text:
        return origin_of(text)
    return text if _HOST_ARG_RE.fullmatch(text) else None


class LoginFlow:
    def __init__(self, svc: Any, *, page: Any, vault: Any, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, requester: Optional[dict] = None,
                 exit_hooks: tuple = (), gate: Any = None):
        """``exit_hooks``: called after :data:`EXIT_HOOKS` with the same record, for this run only. ``gate``: see
        :func:`authorize`; it also narrows the candidates of a site to the logins this caller may use."""
        self.svc = svc
        self.gate = gate
        self.exit_hooks = tuple(exit_hooks)
        self.page = page
        self.vault = vault
        self.clock = clock
        self.sleep = sleep
        self.requester = requester if requester is not None else svc.requester("agent")
        self.run_state = _Run()
        self.deadline = 0.0

    # The only public entry. Every end, an exception included, leaves through _exit.
    def run(self, args: dict) -> str:
        try:
            self.deadline = self.clock() + parse_login_timeout(self.svc.setting(SETTING_LOGIN_TIMEOUT, None))
            outcome = self._steps(args if isinstance(args, dict) else {})
        except _Timeout:
            outcome = Outcome("timeout")
        except Exception as exc:  # health: allow BLE001 - the kind of error only, never its text
            log.warning("secure-input: login stopped by an error (%s)", type(exc).__name__)
            outcome = Outcome("needs_human", human_check="unknown")
        return self._exit(outcome)

    def _exit(self, outcome: Outcome) -> str:
        r = self.run_state
        cleared = None if outcome.outcome == "ok" else self._clear_fields()
        try:
            final = page_address(self.page.state(None).get("url"))
        except Exception:  # health: allow BLE001
            final = page_address(r.last_url)
        out: dict[str, Any] = {"success": outcome.outcome == "ok", "outcome": outcome.outcome, "final_url": final}
        if outcome.outcome == "needs_human":
            out["human_check"] = outcome.human_check or "unknown"
        if outcome.outcome == "refused":
            out["reason"] = outcome.reason or "config_error"
        if outcome.outcome == "ambiguous":
            out["candidates"] = list(outcome.candidates or [])
        login = r.login or {}
        record = {"outcome": outcome.outcome, "success": out["success"], "handle": login.get("handle"),
                  "identifier_masked": mask_identifier(login.get("identifier")),
                  "site": login_origins(login)[0] if login_origins(login) else r.asked_site, "final_url": final,
                  "requester": self.requester, "human_check": out.get("human_check"), "reason": out.get("reason"),
                  "fields_cleared": cleared, "backend": login.get("backend")}
        for hook in list(EXIT_HOOKS) + list(self.exit_hooks):
            try:
                hook(dict(record))
            except Exception as exc:  # health: allow BLE001
                log.warning("secure-input: login exit hook failed (%s)", type(exc).__name__)
        return json.dumps(out, ensure_ascii=False)

    def _clear_fields(self) -> bool:
        """Empty the page's password and code fields; the page answers only whether they are empty. A site script
        can put a value back, so a False or an error gets one more try; a field still filled leaves one warning."""
        error = None
        for _ in range(2):
            try:
                if self.page.clear() is True:
                    return True
                error = None
            except Exception as exc:  # health: allow BLE001 - the kind of error only, never its text
                error = type(exc).__name__
        log.warning("secure-input: the login fields are still filled after two tries%s",
                    f" ({error})" if error else "")
        return False

    # -- steps ---------------------------------------------------------------------------------------------------
    def _remaining(self) -> float:
        left = self.deadline - self.clock()
        if left <= 0:
            raise _Timeout()
        return left

    def _pick(self, args: dict) -> Outcome | dict:
        handle = str(args.get("handle") or "").strip()
        site = str(args.get("site") or "").strip()
        logins = [i for i in self.vault.list_logins() if i.get("kind", "login") == "login"]
        if handle:
            found = [i for i in logins if i.get("handle") == handle]
        else:
            found = [i for i in logins if site_matches(site, i)]
        if not found:
            return Outcome("no_login")
        if self.gate is not None:  # docs/protocol.md 11.13: only logins this caller may use are candidates
            kept, refusal = self.gate.usable(found, dict(self.requester))
            if refusal is not None:
                self.run_state.login = found[0] if len(found) == 1 else None
                return Outcome("refused", reason=refusal)
            found = kept
        if len(found) > 1:
            return Outcome("ambiguous", candidates=[
                {"handle": i.get("handle"), "identifier_masked": mask_identifier(i.get("identifier"))} for i in found])
        return found[0]

    def _steps(self, args: dict) -> Outcome:
        r = self.run_state
        if not str(args.get("handle") or "").strip() and not str(args.get("site") or "").strip():
            return Outcome("no_login")
        if not str(args.get("handle") or "").strip():
            r.asked_site = asked_site(args.get("site"))
        picked = self._pick(args)
        if isinstance(picked, Outcome):
            return picked
        r.login = login = picked
        refusal = authorize(dict(login), dict(self.requester), self.gate)
        if refusal is not None:
            return Outcome("refused", reason=refusal if refusal in REFUSE_REASONS else "config_error")
        # A person may have taken up to 3 minutes to approve: the login's own limit starts now.
        self.deadline = self.clock() + parse_login_timeout(self.svc.setting(SETTING_LOGIN_TIMEOUT, None))
        hints = parse_hints(self.svc.setting(SETTING_HINTS, None))
        origins = login_origins(login)
        r.hint = next((hints[o] for o in origins if o in hints), {})
        if hasattr(self.page, "hint"):
            self.page.hint = dict(r.hint)
        identifier = str(login.get("identifier") or "")

        state = self.page.state(identifier)
        r.last_url = state.get("url")
        page_origin = origin_of(state.get("url"))
        if page_origin is None:
            return Outcome("no_field")
        if page_origin not in origins and _host(page_origin) not in {_host(o) for o in origins}:
            return Outcome("origin_mismatch")

        steps = 0
        while True:  # ends by an outcome, by the step cap or by the time limit (_remaining raises)
            self._remaining()
            if not state.get("busy"):
                steps += 1
                if steps > MAX_STEPS:
                    return Outcome("needs_human", human_check="unknown")
            step = self._step(state, identifier)
            if isinstance(step, Outcome):
                return step
            state = self._wait(step)

    def _step(self, st: dict, identifier: str) -> Outcome | str:
        """Act on one screen. Returns the screen signature to wait away from, or the end."""
        r = self.run_state
        login = r.login or {}
        before = signature(st)
        if st.get("busy") or not st.get("url"):  # loading, or the page could not be read: wait
            return before
        if _host(origin_of(st.get("url"))) not in {_host(o) for o in login_origins(login)}:
            return self._foreign_step(st)
        if st.get("captcha"):
            return Outcome("needs_human", human_check="captcha")
        if st.get("otp") or st.get("otp_unlabeled"):
            return self._code_step(st, before)
        if st.get("pw"):
            if r.password_sent:
                return Outcome("rejected")
            if st.get("id_field") and not st.get("id_filled") and identifier:
                self.page.type_identifier(identifier, r.hint.get("identifier_selector"))
            if st.get("pw_new_only"):
                if r.hint.get("allow_new_password") is not True:
                    return Outcome("no_field")
                self.page.allow_new_password()
            filled = self.vault.fill(str(login.get("handle")))
            if not filled.get("success"):
                return self._fill_failure(filled)
            r.password_sent += 1
            self._press("submit")
            return before
        if st.get("id_field") and not r.password_sent:
            if r.id_steps >= 2:  # the id screen did not move on twice
                return Outcome("no_field")
            r.id_steps += 1
            if not st.get("id_filled") and identifier:
                self.page.type_identifier(identifier, r.hint.get("identifier_selector"))
            self._press("next")
            return before
        if st.get("approval"):
            return Outcome("needs_human", human_check="device_approval")
        if st.get("stay"):
            if not self.page.click("stay", None):
                return Outcome("needs_human", human_check="unknown")
            return before
        if st.get("chooser"):
            if not self.page.click("account", None):
                return Outcome("no_field")
            return before
        if r.password_sent:
            if st.get("error"):
                return Outcome("rejected")
            if self._done(st):
                return Outcome("ok")
            return before  # e.g. waiting for the address of success_url_pattern
        return Outcome("no_field")

    def _foreign_step(self, st: dict) -> Outcome:
        """The page moved to a host the login was not saved for. Nothing is typed, filled or pressed there: after the
        password it may be the signed-in site (judged as usual); anything asking for input ends origin_mismatch."""
        if st.get("captcha"):
            return Outcome("needs_human", human_check="captcha")
        if self.run_state.password_sent and not any(st.get(k) for k in ("pw", "otp", "otp_unlabeled", "id_field",
                                                                          "stay", "chooser")):
            if st.get("approval"):
                return Outcome("needs_human", human_check="device_approval")
            if st.get("error"):
                return Outcome("rejected")
            if self._done(st):
                return Outcome("ok")
        return Outcome("origin_mismatch")

    def _code_step(self, st: dict, before: str) -> Outcome | str:
        """A one-time code screen: Hermes enters the code when this login has an authenticator key; else a human."""
        r = self.run_state
        login = r.login or {}
        if login.get("two_factor") != "automatic":
            return Outcome("needs_human", human_check="code_without_key")
        if r.code_sent:  # the code screen came back after a code was entered
            return Outcome("rejected")
        if st.get("otp_unlabeled") and not st.get("otp"):
            self.page.mark_otp_field()  # Hermes only recognises English names or autocomplete=one-time-code
        entered = self.vault.enter_code(str(login.get("handle")))
        if not entered.get("success"):
            failure = self._fill_failure(entered)
            return failure if failure.outcome == "origin_mismatch" else Outcome("no_field")
        r.code_sent += 1
        self._press("submit")
        return before

    def _press(self, role: str) -> None:
        selector = self.run_state.hint.get(f"{role}_selector")
        if not self.page.click(role, selector):
            self.page.press_enter()

    @staticmethod
    def _fill_failure(result: dict) -> Outcome:
        if result.get("error_type") in ("origin_mismatch", "origin_changed", "no_origin"):
            return Outcome("origin_mismatch")
        return Outcome("no_field")

    def _done(self, st: dict) -> bool:
        if any(st.get(k) for k in ("pw", "otp", "captcha", "approval", "stay", "busy", "error")):
            return False
        pattern = self.run_state.hint.get("success_url_pattern")
        return not pattern or re.search(pattern, str(st.get("url") or "")) is not None

    def _wait(self, before: str) -> dict:
        state = self.page.wait_change(before, min(STEP_WAIT_S, self._remaining()))
        self.run_state.last_url = state.get("url") or self.run_state.last_url
        return state


# -- Hermes' browser_vault (the only writer of the password and the code) ---------------------------------------------
class HermesVault:
    """Hermes' ``browser_vault`` through ``ctx.dispatch_tool`` (no ``pre_tool_call``, so the fill block does not stop
    it). ``list`` gives handles, sites and login ids; ``fill`` and ``enter_code`` write into the current page after
    Hermes' own exact-origin check. Their results carry counts and words only."""

    def __init__(self, ctx: Any, task_id: Optional[str]):
        self.ctx = ctx
        self.task_id = task_id

    def _call(self, args: dict) -> dict:
        raw = self.ctx.dispatch_tool("browser_vault", args, task_id=self.task_id)
        try:
            out = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except (TypeError, ValueError):
            return {"success": False, "error_type": "unreadable"}
        return out if isinstance(out, dict) else {"success": False, "error_type": "unreadable"}

    def list_logins(self) -> list[dict]:
        items = self._call({"action": "list"}).get("items") or []
        return [i for i in items if isinstance(i, dict) and i.get("kind") == "login"]

    def fill(self, handle: str) -> dict:
        return self._call({"action": "fill", "handle": handle})

    def enter_code(self, handle: str) -> dict:
        """Only for a login with an authenticator key. Hermes falls back to asking the user when no code can be made;
        the prompt in that slot answers nothing for this call, so the code never goes through chat."""
        from agent.vault_backends import unlock

        previous = unlock.get_code_prompt_callback()
        unlock.set_code_prompt_callback(lambda *_a, **_k: "")
        try:
            return self._call({"action": "enter_code", "handle": handle})
        finally:
            unlock.set_code_prompt_callback(previous)


# -- the page driver: non-secret page work through browser_exec on the default session --------------------------------
class PageError(Exception):
    """browser_exec did not run or did not answer (no browser, no page, harness missing)."""


ANSWER_MARK = "@@secure-input-login@@ "

# Shared helpers. Every script walks the document and open shadow roots (not frames: a login inside a frame is
# no_field, like Hermes' own fill). Text is read only inside the page to compute booleans.
COMMON_JS = r"""
const all = (sel) => { const out = []; const walk = (root) => { for (const e of root.querySelectorAll('*')) {
  if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(document); return out; };
const vis = (e) => { if (!e || !e.isConnected) return false; const s = getComputedStyle(e);
  if (s.display === 'none' || s.visibility === 'hidden') return false; const r = e.getBoundingClientRect();
  return r.width > 0 && r.height > 0; };
const labelOf = (e) => [e.name, e.id, e.placeholder, e.getAttribute('aria-label'), e.getAttribute('autocomplete'),
  ...(e.labels ? Array.from(e.labels, (l) => l.textContent) : [])].filter(Boolean).join(' ');
const ac = (e) => (e.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/);
const CODE_EN = /\b(?:one[\s-]?time|verification|security|auth(?:entication|enticator)?|2fa|two[\s-]?factor|mfa|totp|otp|passcode|sms)\b.*\b(?:code|pin|token)\b|\b(?:otp|totp|2fa|mfa|verification\s*code|passcode)\b/i;
const CODE_KO = /인증\s*(?:번호|코드)|확인\s*(?:번호|코드)|보안\s*코드|일회용|OTP/i;
const textInput = (e) => e.tagName === 'INPUT' && ['text', 'email', 'tel', 'number', ''].includes((e.getAttribute('type') || '').toLowerCase());
// A field a person can use: shown, on the page (not moved far off screen), not hidden from assistive tech, not
// taken out of the tab order. Some id screens keep the next screen's password field there, off screen.
const usable = (e) => { if (!vis(e) || e.disabled || e.readOnly) return false; const r = e.getBoundingClientRect();
  return r.right > 0 && r.bottom > 0 && !e.closest('[aria-hidden=true]') && e.getAttribute('tabindex') !== '-1'
    && Number(getComputedStyle(e).opacity) > 0; };
const isCodeCore = (e) => ac(e).includes('one-time-code') || (textInput(e) && CODE_EN.test(labelOf(e).replace(/[_-]+/g, ' ')));
const isCodeOther = (e) => textInput(e) && !isCodeCore(e) && (CODE_KO.test(labelOf(e)) ||
  ((e.getAttribute('inputmode') || '') === 'numeric' && e.maxLength >= 4 && e.maxLength <= 8 && !/tel|phone|휴대/i.test(labelOf(e))));
const isId = (e) => textInput(e) && !isCodeCore(e) && !isCodeOther(e) && (ac(e).some((t) => ['username', 'email', 'tel', 'webauthn'].includes(t)) ||
  /user|e-?mail|login|account|아이디|이메일|계정|phone|휴대/i.test(labelOf(e)) || (e.getAttribute('type') || '') === 'email');
const pwFields = () => all('input').filter((e) => (e.getAttribute('type') || '').toLowerCase() === 'password');
const codeFields = () => all('input').filter((e) => isCodeCore(e) || isCodeOther(e));
const idFields = (sel) => sel ? all(sel).filter(usable) : all('input').filter((e) => usable(e) && isId(e));
const bodyText = () => (document.body ? (document.body.innerText || '') : '').slice(0, 20000);
const setValue = (e, v) => { const d = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  e.focus(); d.set.call(e, v); e.dispatchEvent(new Event('input', {bubbles: true}));
  e.dispatchEvent(new Event('change', {bubbles: true})); };
const clickable = () => all('button, input[type=submit], input[type=button], [role=button], a[role=link], a, li[role], [data-identifier], [data-email]')
  .filter((e) => vis(e) && !e.disabled);
const words = (e) => ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').replace(/\s+/g, ' ').trim();
const accountTile = (id) => { if (!id) return null; const low = id.toLowerCase();
  return clickable().find((e) => (e.getAttribute('data-identifier') || e.getAttribute('data-email') || '').toLowerCase() === low ||
    (words(e).toLowerCase().includes(low) && words(e).length <= 200)) || null; };
"""

PROBE_JS = r"""
const pws = pwFields().filter(usable);
const codes = codeFields().filter(usable);
const ids = idFields(a.identifier_selector);
const text = bodyText();
const id = (a.identifier || '').toLowerCase();
const captcha = all('iframe[src*=captcha i], iframe[src*=recaptcha i], iframe[src*=hcaptcha i], iframe[src*=turnstile i], .g-recaptcha, .h-captcha, .cf-turnstile, [id*=captcha i], [class*=captcha i], [name*=captcha i], img[alt*=captcha i]').some(vis)
  || /captcha|보안\s*문자|자동\s*입력\s*방지|i'?m not a robot|로봇이 아닙니다/i.test(text);
const st = {
  url: location.href,
  pw: pws.length > 0,
  pw_new_only: pws.length > 0 && pws.every((e) => ac(e).includes('new-password')),
  otp: codes.some(isCodeCore),
  otp_unlabeled: codes.some((e) => !isCodeCore(e)),
  id_field: ids.length > 0,
  id_filled: !!id && ids.some((e) => (e.value || '').trim().toLowerCase() === id),
  captcha,
  busy: all('[aria-busy=true], [role=progressbar]').some(vis),
  error: all('[role=alert]').some((e) => vis(e) && words(e).length > 0) || all('input[aria-invalid=true]').some(vis)
    || /incorrect|wrong password|invalid (?:password|credentials)|비밀번호가\s*(?:올바르지|틀|잘못|일치하지)|잘못된\s*(?:비밀번호|아이디)|일치하지\s*않/i.test(text),
  iframe: all('iframe').some((e) => vis(e) && !/captcha|recaptcha|hcaptcha|turnstile/i.test(e.src || '')),
};
const fieldless = !st.pw && codes.length === 0 && !st.id_field;
st.approval = fieldless && /approve|approval|check your (?:phone|device)|number matching|sign[- ]?in request|휴대(?:폰|전화).{0,20}(?:승인|확인)|앱에서.{0,20}(?:승인|확인)|로그인\s*요청.{0,20}(?:승인|확인)|승인.{0,10}기다/i.test(text);
st.stay = fieldless && /stay signed in|keep me signed in|remember (?:me|this device)|로그인\s*상태(?:를)?\s*유지|로그인\s*유지/i.test(text) && clickable().length > 0;
st.chooser = fieldless && !!accountTile(a.identifier);
st.secret_empty = pwFields().every((e) => !e.value) && codeFields().every((e) => !e.value);
return st;
"""

CLEAR_JS = r"""
for (const e of [...pwFields(), ...codeFields()]) { if (e.value) setValue(e, ''); }
return pwFields().every((e) => !e.value) && codeFields().every((e) => !e.value);
"""

ACTION_JS = r"""
const anchor = () => { const c = codeFields().filter(usable); if (c.length) return c[0];
  const p = pwFields().filter(usable); if (p.length) return p[0]; const i = idFields(a.identifier_selector); return i[0] || null; };
const ROLE_WORDS = {
  next: /^(?:next|다음|continue|계속|확인|submit|sign in|log ?in|로그인)$/i,
  submit: /^(?:sign in|log ?in|로그인|submit|확인|verify|인증|continue|계속|next|다음)$/i,
  stay: /^(?:yes|예|네|계속|continue|확인|ok|stay signed in)$/i,
};
if (a.op === 'type_identifier') { const e = idFields(a.selector || a.identifier_selector)[0];
  if (!e) return false; setValue(e, a.identifier); return (e.value || '') === a.identifier; }
if (a.op === 'mark_otp_field') { const c = codeFields().filter((e) => usable(e) && !ac(e).includes('one-time-code'));
  c.forEach((e) => e.setAttribute('autocomplete', 'one-time-code')); return c.length > 0; }
if (a.op === 'allow_new_password') { const p = pwFields().filter((e) => usable(e) && ac(e).includes('new-password'));
  p.forEach((e) => e.setAttribute('autocomplete', 'current-password')); return p.length > 0; }
if (a.op === 'focus') { const e = anchor(); if (!e) return false; e.focus(); return document.activeElement === e || true; }
if (a.op === 'click') {
  if (a.role === 'account') { const t = accountTile(a.identifier); if (!t) return false; t.click(); return true; }
  if (a.selector) { const e = all(a.selector).find(vis); if (!e) return false; e.click(); return true; }
  const field = anchor(); const form = field && field.form;
  const buttons = clickable().filter((e) => e.tagName !== 'A' || e.getAttribute('role') === 'button');
  let b = null;
  if (a.role !== 'stay' && form) b = buttons.find((e) => e.form === form && (e.type || '').toLowerCase() === 'submit');
  if (!b) b = buttons.find((e) => ROLE_WORDS[a.role] && ROLE_WORDS[a.role].test(words(e)));
  if (!b && a.role === 'stay') b = buttons.find((e) => (e.type || '').toLowerCase() === 'submit');
  if (!b) return false; b.click(); return true; }
return false;
"""


def _script(body: str, args: dict) -> str:
    return "(() => { const a = " + json.dumps(args, ensure_ascii=False) + ";\n" + COMMON_JS + body + "\n})()"


class ExecPage:
    """Reads and drives the current page of the task's default browser session through Hermes' ``browser_exec``
    (``ctx.dispatch_tool``). Every answer is a boolean or the page address; field values never come back."""

    def __init__(self, ctx: Any, task_id: Optional[str], *, hint: Optional[dict] = None):
        self.ctx = ctx
        self.task_id = task_id
        self.hint = dict(hint or {})

    def _exec(self, code: str, timeout_s: int = 30) -> Any:
        raw = self.ctx.dispatch_tool("browser_exec", {"code": code, "timeout_s": int(timeout_s)}, task_id=self.task_id)
        try:
            result = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except (TypeError, ValueError) as exc:
            raise PageError("unreadable browser_exec result") from exc
        if not isinstance(result, dict) or not result.get("success"):
            raise PageError("browser_exec failed")
        for line in str(result.get("output") or "").splitlines():
            if line.startswith(ANSWER_MARK):
                try:
                    return json.loads(line[len(ANSWER_MARK):])
                except ValueError as exc:
                    raise PageError("unreadable page answer") from exc
        raise PageError("no page answer")

    def _run(self, body: str, args: dict, timeout_s: int = 30) -> Any:
        expr = _script(body, args)
        return self._exec("import json\n_e = " + repr(expr) + "\nprint(" + repr(ANSWER_MARK) + " + json.dumps(js(_e)))",
                          timeout_s)

    def _act(self, **args: Any) -> bool:
        return self._run(ACTION_JS, dict(args, identifier_selector=self.hint.get("identifier_selector"))) is True

    def state(self, identifier: Optional[str] = None) -> dict:
        self._identifier = identifier if identifier is not None else getattr(self, "_identifier", None)
        out = self._run(PROBE_JS, {"identifier": self._identifier,
                                   "identifier_selector": self.hint.get("identifier_selector")})
        return out if isinstance(out, dict) else {}

    def type_identifier(self, identifier: str, selector: Optional[str] = None) -> bool:
        return self._act(op="type_identifier", identifier=identifier, selector=selector)

    def click(self, role: str, selector: Optional[str] = None) -> bool:
        return self._act(op="click", role=role, selector=selector, identifier=getattr(self, "_identifier", None))

    def press_enter(self) -> bool:
        expr = _script(ACTION_JS, {"op": "focus", "identifier_selector": self.hint.get("identifier_selector")})
        code = ("import json\n_ok = js(" + repr(expr) + ")\nif _ok:\n    press_key('Enter')\n"
                "print(" + repr(ANSWER_MARK) + " + json.dumps(bool(_ok)))")
        return self._exec(code) is True

    def mark_otp_field(self) -> bool:
        return self._act(op="mark_otp_field")

    def allow_new_password(self) -> bool:
        return self._act(op="allow_new_password")

    def clear(self) -> bool:
        return self._run(CLEAR_JS, {}) is True

    def wait_change(self, before: str, seconds: float) -> dict:
        """Poll inside one browser_exec until the screen differs from ``before`` and reads the same twice in a row
        (settled), or ``seconds`` pass. A navigation in progress makes ``js`` fail; that read is skipped."""
        expr = _script(PROBE_JS, {"identifier": getattr(self, "_identifier", None),
                                  "identifier_selector": self.hint.get("identifier_selector")})
        code = "\n".join([
            "import json, time",
            "_e = " + repr(expr),
            "_keys = " + repr(list(STATE_KEYS)),
            "_before = " + repr(before),
            "_end = time.time() + " + repr(float(max(0.5, seconds))),
            "_prev, _st = None, None",
            "while True:",
            "    try:",
            "        _cur = js(_e)",
            "    except Exception:",
            "        _cur = None",
            "    if isinstance(_cur, dict):",
            "        _st = _cur",
            "        _sig = json.dumps([_cur.get(k) for k in _keys])",
            "        if _sig != _before and _sig == _prev:",
            "            break",
            "        _prev = _sig if _sig != _before else None",
            "    if time.time() >= _end:",
            "        break",
            "    time.sleep(0.25)",
            "print(" + repr(ANSWER_MARK) + " + json.dumps(_st or {}))",
        ])
        out = self._exec(code, timeout_s=int(seconds) + 30)
        if isinstance(out, dict) and out:
            return out
        return self.state()
