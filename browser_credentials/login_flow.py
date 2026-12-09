"""``browser_credentials_login``: log in with a saved login in one tool call (docs/protocol.md 13).

The agent opens the site's login page first, then calls the tool with ``site`` or ``handle``. On the task's default
browser session's current page the tool types the saved login id, moves past an id-only screen, has Hermes fill the
password and submits. When the next screen asks for a one-time code and the login has an authenticator key, Hermes
enters the code and the tool submits it. Then the tool stops with ``submitted``: whether the site signed the user in
is for the agent to judge from the screen. The tool does not judge it and does not empty any field of the page.

Where values go:

- The password and the one-time code are written only by Hermes' own ``browser_vault`` (``fill``, ``enter_code``)
  through ``ctx.dispatch_tool``: its exact-origin check (``_bound_page_origin``) and its redaction registration stay
  Hermes'. This module never reads a password or a code and holds none in a variable.
- The login id is not a secret; it is typed into the page by the page driver. Results and log lines show it masked.
- Page work that is not a secret (read the screen, type the id, press buttons, wait) runs through
  ``browser_exec`` on the default session (:class:`ExecPage`). The page answers with booleans and the page address only;
  no screen text, no field value and no screenshot comes back.

Every end goes through :meth:`LoginFlow._exit` (the one exit): it builds the result and calls :data:`EXIT_HOOKS`.
Once the password was filled in a call, that call ends ``submitted`` whatever happens next (time limit, error, step
cap); ``submitted`` comes from no other call. :func:`authorize` is the one gate every login passes before Hermes is
asked to fill anything.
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

OUTCOMES = ("submitted", "no_login", "ambiguous", "origin_mismatch", "no_field", "needs_human", "refused", "timeout")
# A screen is read by its structure only, so a wait for an approval on a phone (known only by its words) is "unknown".
HUMAN_CHECKS = ("captcha", "code_without_key", "unknown")
REFUSE_REASONS = ("scope", "approval_denied", "approval_timeout", "store_disabled", "config_error")

SETTING_HINTS = "login_hints"
# success_url_pattern (0.7.0) is still accepted so an old setting keeps its site entry, but nothing reads it.
HINT_FIELDS = ("identifier_selector", "next_selector", "submit_selector", "success_url_pattern", "allow_new_password")
HINT_TEXT_MAX = 200

STATE_KEYS = ("url", "id_field", "id_filled", "pw", "pw_new_only", "otp", "otp_unlabeled", "captcha", "error", "chooser",
              "busy", "iframe")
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
    is then never called). ``gate``: the plugin's :class:`browser_credentials.scope.Gate` (where the login may be used and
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
    """``login_hints``: ``{origin: {identifier_selector, next_selector, submit_selector, allow_new_password}}``
    (``success_url_pattern`` of 0.7.0 is accepted and not used). An entry with a wrong field is left out whole; the
    log line names its number and the field, never its text."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        log.warning("browser-credentials: setting %s is not a table of sites; ignored", SETTING_HINTS)
        return {}
    out: dict = {}
    for index, (origin, entry) in enumerate(value.items(), start=1):
        bad = _bad_hint_field(origin, entry)
        if bad is not None:
            log.warning("browser-credentials: %s item %d left out (field %s)", SETTING_HINTS, index, bad)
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
            log.warning("browser-credentials: login stopped by an error (%s)", type(exc).__name__)
            outcome = Outcome("needs_human", human_check="unknown")
        return self._exit(outcome)

    def _exit(self, outcome: Outcome) -> str:
        r = self.run_state
        # The password was filled in this call: whatever ended the call, the end is submitted (and only then).
        if r.password_sent:
            outcome = Outcome("submitted")
        elif outcome.outcome == "submitted":
            outcome = Outcome("needs_human", human_check="unknown")
        try:
            final = page_address(self.page.state(None).get("url"))
        except Exception:  # health: allow BLE001
            final = page_address(r.last_url)
        out: dict[str, Any] = {"success": outcome.outcome == "submitted", "outcome": outcome.outcome, "final_url": final}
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
                  "backend": login.get("backend")}
        for hook in list(EXIT_HOOKS) + list(self.exit_hooks):
            try:
                hook(dict(record))
            except Exception as exc:  # health: allow BLE001
                log.warning("browser-credentials: login exit hook failed (%s)", type(exc).__name__)
        return json.dumps(out, ensure_ascii=False)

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
        while True:  # ends by an outcome, by the step cap, by the time limit (_remaining raises) or by the password
            self._remaining()
            if not state.get("busy"):
                steps += 1
                if steps > MAX_STEPS:
                    return Outcome("needs_human", human_check="unknown")
            step = self._step(state, identifier)
            if isinstance(step, Outcome):
                return step
            state = self._wait(step)
            if r.password_sent:
                return self._after_password(state)

    def _after_password(self, st: dict) -> Outcome:
        """The password was filled and submitted; ``st`` is the screen after one wait. Wait while it loads, enter the
        code once when it asks for one on the saved host and the login has an authenticator key, then stop. Nothing on
        this screen is judged: an error, a box, a password field again are for the agent to read."""
        r = self.run_state
        login = r.login or {}
        while st.get("busy"):
            st = self._wait(signature(st))
        on_saved_host = _host(origin_of(st.get("url"))) in {_host(o) for o in login_origins(login)}
        if (on_saved_host and (st.get("otp") or st.get("otp_unlabeled")) and login.get("two_factor") == "automatic"
                and not r.code_sent):
            if st.get("otp_unlabeled") and not st.get("otp"):
                self.page.mark_otp_field()  # Hermes only recognises English names or autocomplete=one-time-code
            entered = self.vault.enter_code(str(login.get("handle")))
            if entered.get("success"):
                r.code_sent += 1
                self._press("submit")
                self._wait(signature(st))
        return Outcome("submitted")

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
        if st.get("id_field"):
            if r.id_steps >= 2:  # the id screen did not move on twice
                return Outcome("no_field")
            r.id_steps += 1
            if not st.get("id_filled") and identifier:
                self.page.type_identifier(identifier, r.hint.get("identifier_selector"))
            self._press("next")
            return before
        if st.get("chooser"):
            if not self.page.click("account", None):
                return Outcome("no_field")
            return before
        if st.get("iframe"):  # the fields are inside a frame: not supported, like Hermes' own fill
            return Outcome("no_field")
        # No field, no account tile, no captcha: what the screen waits for (an approval on a phone, a notice) is
        # only in its words, which the tool does not read.
        return Outcome("needs_human", human_check="unknown")

    @staticmethod
    def _foreign_step(st: dict) -> Outcome:
        """Before the password the page moved to a host the login was not saved for: nothing is typed, filled or
        pressed there."""
        if st.get("captcha"):
            return Outcome("needs_human", human_check="captcha")
        return Outcome("origin_mismatch")

    def _code_step(self, st: dict, before: str) -> Outcome | str:
        """A one-time code screen before the password: Hermes enters the code when this login has an authenticator
        key; else a human."""
        r = self.run_state
        login = r.login or {}
        if login.get("two_factor") != "automatic":
            return Outcome("needs_human", human_check="code_without_key")
        if r.code_sent:  # the code screen came back after a code was entered
            return Outcome("needs_human", human_check="unknown")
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


ANSWER_MARK = "@@browser-credentials-login@@ "

# Shared helpers. Every script walks the document and open shadow roots (not frames: a login inside a frame is
# no_field, like Hermes' own fill). Fields and buttons are found by structure only: type, autocomplete, inputmode,
# maxlength, pattern, role, form and DOM order, and as a last resort the words of a field's name and id attributes.
# No visible or read-aloud text of the page picks an element, so a page in any language reads the same.
COMMON_JS = r"""
const all = (sel) => { const out = []; const walk = (root) => { for (const e of root.querySelectorAll('*')) {
  if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(document); return out; };
const vis = (e) => { if (!e || !e.isConnected) return false; const s = getComputedStyle(e);
  if (s.display === 'none' || s.visibility === 'hidden') return false; const r = e.getBoundingClientRect();
  return r.width > 0 && r.height > 0; };
// The lower-case words of a field's name and id (split at every non letter/digit and at lower-to-upper case).
const nameOf = (e) => [e.getAttribute('name'), e.id].filter(Boolean).join(' ').replace(/([a-z0-9])([A-Z])/g, '$1 $2')
  .toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
const named = (e, list) => nameOf(e).some((w) => list.includes(w));
const ac = (e) => (e.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/);
const textInput = (e) => e.tagName === 'INPUT' && ['text', 'email', 'tel', 'number', ''].includes((e.getAttribute('type') || '').toLowerCase());
// A field a person can use: shown, on the page (not moved far off screen), not hidden from assistive tech, not
// taken out of the tab order. Some id screens keep the next screen's password field there, off screen.
const usable = (e) => { if (!vis(e) || e.disabled || e.readOnly) return false; const r = e.getBoundingClientRect();
  return r.right > 0 && r.bottom > 0 && !e.closest('[aria-hidden=true]') && e.getAttribute('tabindex') !== '-1'
    && Number(getComputedStyle(e).opacity) > 0; };
const isPhone = (e) => (e.getAttribute('type') || '').toLowerCase() === 'tel' || ac(e).some((t) => t.startsWith('tel'))
  || named(e, ['tel', 'phone', 'mobile']);
const DIGITS_ONLY = /^\^?(?:(?:\\d|\[0-9\])(?:\{\d+(?:,\d*)?\}|[*+?])?)+\$?$/;
const isCodeCore = (e) => ac(e).includes('one-time-code');
const isCodeOther = (e) => textInput(e) && !isCodeCore(e) && !isPhone(e) && (
  ((e.getAttribute('inputmode') || '') === 'numeric' && e.maxLength >= 4 && e.maxLength <= 8)
  || DIGITS_ONLY.test(e.getAttribute('pattern') || '')
  || (e.maxLength === 1 && !!e.parentElement
      && Array.from(e.parentElement.children).filter((x) => textInput(x) && x.maxLength === 1).length >= 4)
  || named(e, ['otp', 'totp', 'mfa', '2fa', 'passcode', 'verification']));
const isCode = (e) => isCodeCore(e) || isCodeOther(e);
const after = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
const submits = (form) => all('button, input').some((x) => x.form === form && (x.type || '').toLowerCase() === 'submit');
// The id field by its place: right before the form's one password field, or the one text field of a form that has a
// submit button and no password field.
const idByPlace = (e) => { const form = e.form; if (!form) return false;
  const pws = all('input').filter((x) => x.form === form && (x.getAttribute('type') || '').toLowerCase() === 'password' && usable(x));
  const texts = all('input').filter((x) => x.form === form && textInput(x) && usable(x) && !isCode(x));
  if (pws.length === 1) { const before = texts.filter((x) => after(x, pws[0])); return before[before.length - 1] === e; }
  return pws.length === 0 && texts.length === 1 && texts[0] === e && submits(form); };
const isId = (e) => textInput(e) && !isCode(e) && (ac(e).some((t) => ['username', 'email', 'tel', 'webauthn'].includes(t))
  || (e.getAttribute('type') || '').toLowerCase() === 'email' || idByPlace(e)
  || named(e, ['user', 'username', 'userid', 'login', 'loginid', 'email', 'mail', 'account', 'identifier', 'phone', 'tel', 'mobile']));
const pwFields = () => all('input').filter((e) => (e.getAttribute('type') || '').toLowerCase() === 'password');
const codeFields = () => all('input').filter(isCode);
const idFields = (sel) => sel ? all(sel).filter(usable) : all('input').filter((e) => usable(e) && isId(e));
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
// The human-check capture knows a password field by this mark, also after a page turned it into a text field.
pwFields().forEach((e) => e.setAttribute('data-bc-secret', '1'));
const pws = pwFields().filter(usable);
const codes = codeFields().filter(usable);
const ids = idFields(a.identifier_selector);
const id = (a.identifier || '').toLowerCase();
// A captcha by the attributes its widgets carry; one known only by its words is not seen (then: needs_human unknown).
const captcha = all('iframe[src*=captcha i], iframe[src*=recaptcha i], iframe[src*=hcaptcha i], iframe[src*=turnstile i], .g-recaptcha, .h-captcha, .cf-turnstile, [id*=captcha i], [class*=captcha i], [name*=captcha i]').some(vis);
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
  error: all('[role=alert]').some((e) => vis(e) && words(e).length > 0) || all('input[aria-invalid=true]').some(vis),
  iframe: all('iframe').some((e) => vis(e) && !/captcha|recaptcha|hcaptcha|turnstile/i.test(e.src || '')),
};
const fieldless = !st.pw && codes.length === 0 && !st.id_field;
st.chooser = fieldless && !!accountTile(a.identifier);
st.secret_empty = pwFields().every((e) => !e.value) && codeFields().every((e) => !e.value);
return st;
"""

ACTION_JS = r"""
const anchor = () => { const c = codeFields().filter(usable); if (c.length) return c[0];
  const p = pwFields().filter(usable); if (p.length) return p[0]; const i = idFields(a.identifier_selector); return i[0] || null; };
// A button by its place: the submit button of the field's form, else, inside the field's nearest ancestor that holds
// pressable elements, the only one or the first after the field. No button is chosen by its words.
const PRESS = 'button, input[type=submit], input[type=button], [role=button]';
const pressable = (e) => vis(e) && !e.disabled && e.tagName !== 'A' && (e.getAttribute('type') || '').toLowerCase() !== 'reset'
  && !e.hasAttribute('aria-haspopup') && !e.closest('[aria-hidden=true]');
const buttonFor = (field) => { const form = field.form;
  const own = form ? all(PRESS).find((e) => pressable(e) && e.form === form && (e.type || '').toLowerCase() === 'submit') : null;
  if (own) return own;
  for (let p = field.parentElement; p; p = p.parentElement) {
    const inside = Array.from(p.querySelectorAll(PRESS)).filter(pressable);
    if (inside.length === 1) return inside[0];
    if (inside.length > 1) return inside.find((e) => after(field, e)) || null; }
  return null; };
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
  const field = anchor(); const b = field ? buttonFor(field) : null;
  if (!b) return false; b.click(); return true; }
return false;
"""


# A code field the structure does not name (no autocomplete, inputmode, pattern or code-like name; only a label in
# some language). ``browser_credentials_enter_code`` asks this script for the fields a code could go into: shown,
# usable, empty text-like inputs that are not a phone or e-mail field, numbered in DOM order. With ``badges`` each
# gets a red outline and a number next to it, so the page's screenshot shows which box is which; the numbers are
# digits, not words, so they read the same in every language. Nothing here reads a label or a field's value.
CODE_PICK_JS = r"""
const BADGE = 'data-bc-field-badge', CAND = 'data-bc-code-candidate', OUTLINE = 'data-bc-outline';
const clear = () => { all('[' + BADGE + ']').forEach((e) => e.remove());
  all('[' + CAND + ']').forEach((e) => { e.removeAttribute(CAND);
    if (e.hasAttribute(OUTLINE)) { e.style.outline = e.getAttribute(OUTLINE); e.removeAttribute(OUTLINE); } }); };
if (a.op === 'clear') { clear(); return true; }
if (a.op === 'mark') { const e = all('[' + CAND + '="' + String(Number(a.field)) + '"]').find(usable);
  if (!e) return false; e.setAttribute('autocomplete', 'one-time-code'); return true; }
clear();
const kind = (e) => (e.getAttribute('type') || '').toLowerCase();
const cands = all('input').filter((e) => usable(e) && textInput(e) && kind(e) !== 'email' && !isPhone(e)
  && !(e.value || '') && !ac(e).some((t) => ['username', 'email', 'webauthn'].includes(t)));
cands.forEach((e, i) => { e.setAttribute(CAND, String(i + 1));
  if (!a.badges) return;
  e.setAttribute(OUTLINE, e.style.outline || ''); e.style.outline = '3px solid #d00000';
  const r = e.getBoundingClientRect(); const b = document.createElement('div'); b.setAttribute(BADGE, String(i + 1));
  b.appendChild(document.createTextNode(String(i + 1)));
  // inside the empty field at its right end, so the words around the field stay readable in the screenshot
  b.style.cssText = 'position:absolute;z-index:2147483647;pointer-events:none;background:#d00000;color:#fff;'
    + 'font:bold 14px/18px sans-serif;min-width:18px;padding:1px 5px;border-radius:10px;text-align:center;'
    + 'left:' + Math.max(0, r.right + window.scrollX - 34) + 'px;top:' + (r.top + window.scrollY + Math.max(0, (r.height - 20) / 2)) + 'px';
  document.body.appendChild(b); });
return cands.length;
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

    def code_candidates(self, badges: bool = True) -> int:
        """Number the empty text fields a code could go into (:data:`CODE_PICK_JS`); returns how many."""
        n = self._run(CODE_PICK_JS, {"op": "number", "badges": bool(badges)})
        return n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else 0

    def mark_code_candidate(self, field: int) -> bool:
        """Give field number ``field`` of the last numbering ``autocomplete=one-time-code`` so Hermes writes there."""
        return self._run(CODE_PICK_JS, {"op": "mark", "field": int(field)}) is True

    def clear_code_candidates(self) -> bool:
        return self._run(CODE_PICK_JS, {"op": "clear"}) is True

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
