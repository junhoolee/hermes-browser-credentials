"""A scripted login page and a fake Hermes vault for ``secure_input.login_flow`` unit tests.

The page is a small state machine of screens. Each screen says which kinds of field it shows and which screen an
action leads to. It answers the same calls the real page driver (``login_flow.ExecPage``) answers, with booleans only.
The fake vault stands in for Hermes' ``browser_vault`` list, fill and enter_code. A fake clock makes the time limit
testable without waiting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

SCREEN_FLAGS = ("id_field", "pw", "pw_new_only", "otp", "otp_unlabeled", "captcha", "approval", "error", "stay",
                "chooser", "busy", "iframe")


@dataclass
class Screen:
    url: str
    flags: set = field(default_factory=set)
    on_next: Optional[str] = None  # after the identifier screen's next button / Enter
    on_submit: Optional[str] = None  # after the password submit (button or Enter)
    on_code: Optional[str] = None  # after the code is entered and submitted
    on_stay: Optional[str] = None
    on_account: Optional[str] = None
    enter_only: bool = False  # no button: only Enter submits
    submit_when: Optional[Callable[["FakePage"], Optional[str]]] = None  # override on_submit by page state
    keeps_secret: bool = True  # the previous screen's password field stays in the page (hidden)
    id_prefilled: bool = False


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += max(0.0, s)


class FakePage:
    def __init__(self, screens: dict, start: str, clock: FakeClock):
        self.screens = screens
        self.name = start
        self.clock = clock
        self.pending: Optional[str] = None
        self.typed: list = []
        self.clicks: list = []
        self.enters = 0
        self.pw_value = ""  # stands in for the password field's value (the fake vault writes a marker)
        self.otp_value = ""
        self.id_value = ""
        self.marked_otp = False
        self.new_password_allowed = False
        self.cleared = 0
        self.clear_answers: list = []  # answers of clear() in order: True, False or "raise"; then True
        self.calls: list = []
        self.broken: Optional[str] = None  # raise on this call name

    # -- what the flow sees ---------------------------------------------------------------------------------
    @property
    def screen(self) -> Screen:
        return self.screens[self.name]

    def _check(self, name):
        self.calls.append(name)
        if self.broken == name:
            raise RuntimeError("fake page failure")

    def state(self, identifier: Optional[str] = None) -> dict:
        self._check("state")
        s = self.screen
        st: dict = {k: (k in s.flags) for k in SCREEN_FLAGS}
        st["url"] = s.url
        st["id_filled"] = bool(self.id_value) or s.id_prefilled
        st["otp"] = st["otp"] or (st["otp_unlabeled"] and self.marked_otp)
        st["secret_empty"] = not self.pw_value and not self.otp_value
        return st

    def type_identifier(self, identifier: str, selector: Optional[str] = None) -> bool:
        self._check("type_identifier")
        if "id_field" not in self.screen.flags:
            return False
        self.typed.append((self.name, identifier, selector))
        self.id_value = identifier
        return True

    def click(self, role: str, selector: Optional[str] = None) -> bool:
        self._check("click")
        s = self.screen
        self.clicks.append((self.name, role, selector))
        if s.enter_only:
            return False
        return self._act(role)

    def press_enter(self) -> bool:
        self._check("press_enter")
        self.enters += 1
        return self._act("enter")

    def _act(self, role: str) -> bool:
        s = self.screen
        if role in ("next", "enter") and "id_field" in s.flags and "pw" not in s.flags and s.on_next:
            self.pending = s.on_next
            return True
        if role in ("submit", "enter") and "pw" in s.flags:
            if "pw_new_only" in s.flags and not self.pw_value:
                return True
            nxt = s.submit_when(self) if s.submit_when else s.on_submit
            self.pending = nxt
            return True
        if role in ("submit", "enter") and self.state()["otp"]:
            self.pending = s.on_code
            return True
        if role == "stay" and s.on_stay:
            self.pending = s.on_stay
            return True
        if role == "account" and s.on_account:
            self.pending = s.on_account
            return True
        return role in ("submit", "next")

    def mark_otp_field(self) -> bool:
        self._check("mark_otp_field")
        if "otp_unlabeled" in self.screen.flags:
            self.marked_otp = True
            return True
        return False

    def allow_new_password(self) -> bool:
        self._check("allow_new_password")
        if "pw_new_only" in self.screen.flags:
            self.new_password_allowed = True
            return True
        return False

    def wait_change(self, before: str, seconds: float) -> dict:
        self._check("wait_change")
        if self.pending is not None:
            self.name, self.pending = self.pending, None
            if not self.screen.keeps_secret:
                self.pw_value = ""
            self.clock.sleep(0.5)
        else:
            self.clock.sleep(seconds)
        return self.state()

    def clear(self) -> bool:
        self._check("clear")
        self.cleared += 1
        answer = self.clear_answers.pop(0) if self.clear_answers else True
        if answer == "raise":
            raise RuntimeError("fake clear failure")
        if answer:
            self.pw_value = ""
            self.otp_value = ""
        return bool(answer)


class FakeVault:
    """Hermes' browser_vault as the flow uses it: list, fill (the password), enter_code (a saved key's code)."""

    def __init__(self, page: FakePage, items: list, password_marker: str = "FAKE-PW", code_marker: str = "FAKE-CODE"):
        self.page = page
        self.items = items
        self.fills: list = []
        self.codes: list = []
        self.password_marker = password_marker
        self.code_marker = code_marker
        self.fill_result: Optional[dict] = None

    def list_logins(self) -> list:
        return [dict(i) for i in self.items]

    def fill(self, handle: str) -> dict:
        self.fills.append(handle)
        if self.fill_result is not None:
            return self.fill_result
        s = self.page.screen
        item = next(i for i in self.items if i["handle"] == handle)
        origins = [item["origin"]] + list(item.get("allowed_origins") or [])
        page_origin = "/".join(s.url.split("/")[:3])
        if page_origin not in origins:
            return {"success": False, "error_type": "origin_mismatch", "error": "Refused: origin"}
        if "pw" not in s.flags or ("pw_new_only" in s.flags and not self.page.new_password_allowed):
            return {"success": False, "error": "No login form fields were found on the current page."}
        self.page.pw_value = self.password_marker
        return {"success": True, "filled_fields": 1, "kind": "login", "origin": page_origin}

    def enter_code(self, handle: str) -> dict:
        self.codes.append(handle)
        st = self.page.state()
        if not st["otp"]:
            return {"success": False, "error_type": "no_code_field"}
        self.page.otp_value = self.code_marker
        return {"success": True, "filled_fields": 1, "source": "local"}


def item(handle: str, origin: str, identifier: str = "example-user@example.invalid", *, otp: bool = False,
         allowed: Any = None) -> dict:
    out = {"handle": handle, "backend": "local", "kind": "login", "label": "example", "origin": origin,
           "identifier": identifier, "identifier_type": "email", "available": True}
    if otp:
        out["two_factor"] = "automatic"
    if allowed:
        out["allowed_origins"] = list(allowed)
    return out
