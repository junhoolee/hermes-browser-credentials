"""The server's side of requirement 7-7 to 7-9 (docs/protocol.md 6.3, 11): a failed submit that leaves the request
open gives the parent one ``attempt_failed`` line; a failure the page cannot fix ends the request at once (422
``store_failed``); the end result carries every failed attempt in order.

In-process ``ServerContext`` with a stand-in storage process (no real store, no Aside). Values are fake.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from helpers.browser_client import BrowserClient
from browser_credentials.config import MAX_SUBMIT_ATTEMPTS
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec, build_store_rows
from test_aside_vault_requests import CHOICE_A, ID_A, ORIGIN, AsideStorage, login_plain
from test_server_app import HOST, PORT, FakeClock


class Harness:
    def __init__(self, spec, static_dir, store, clock=None):
        self.clock = clock or FakeClock()
        self.terminal, self.attempts = [], []
        self.token = "T" + os.urandom(24).hex()
        self.ctx = ServerContext(spec, token=self.token, request_id=os.urandom(16).hex(), static_dir=static_dir,
                                 public_host=HOST, port=PORT, clock=self.clock, store=store,
                                 on_terminal=lambda status, meta, code: self.terminal.append((status, meta, code)),
                                 on_attempt=self.attempts.append)
        self.http = TestClient(create_app(self.ctx), base_url=f"http://127.0.0.1:{PORT}")
        self.client = BrowserClient(f"http://127.0.0.1:{PORT}/{self.token}/", client=self.http)


class Storage(AsideStorage):
    """``AsideStorage`` that, like the real storage process, writes nothing once a check line says unusable."""

    def __call__(self, home, request):
        got = super().__call__(home, request)
        if request["phase"] == "save" and any(not p["available"] for p in got["preflight"].values()):
            return dict(got, stores={}, done={"event": "done", "ok": False, "error": "store_unavailable"})
        return got


def login_spec(spec_dict, *, enabled=None, choices=(CHOICE_A,)):
    rows = build_store_rows("login", None, aside=True, enabled=enabled)
    extra = {"enabled_stores": list(enabled)} if enabled else {}
    return RequestSpec.from_dict(spec_dict(kind="login", origin=ORIGIN, stores=rows,
                                           aside={"choices": [dict(c) for c in choices], "selected": ID_A},
                                           **extra))


def aside_row(error, saved=False):
    return {"saved": saved, "replaced": False, "error": error, "vault": ID_A, "profiles": ["example-profile-a"]}


# --- (ㄴ) a store-side failure with nothing else to use ends the request at once ---------------------------------

@pytest.mark.parametrize("word", ["vault_locked", "vault_state_unknown", "aside_not_found", "no_vault_account",
                                  "unknown_vault"])
def test_aside_only_request_ends_when_the_save_finds_a_store_side_problem(spec_dict, static_dir, canary, word):
    h = Harness(login_spec(spec_dict, enabled=["aside_vault"]), static_dir, Storage(rows={"aside_vault":
                                                                                               aside_row(word)}))
    h.ctx.run_create_preflight()
    assert h.client.open().status_code == 200
    r = h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 422 and r.json()["error_code"] == "store_failed", r.text
    assert r.json()["stores"] == [{"store": "aside_vault", "reason": word}]
    assert h.ctx.lc.state == "failed" and h.ctx.lc.detail == word
    (status, meta, _code), = h.terminal
    assert status == "failed" and meta["reason"] == word
    assert meta["attempts"] == [{"attempt": 1, "error_code": "store_failed",
                                 "stores": [{"store": "aside_vault", "error": word}]}]
    assert h.attempts == []  # the end line carries it; no attempt line for an ended request
    assert canary not in json.dumps([r.json(), h.terminal], ensure_ascii=False)


def test_aside_only_request_ends_when_the_check_before_writing_finds_aside_not_running(spec_dict, static_dir,
                                                                                       canary):
    store = Storage(pre={"aside_vault": {"available": False, "reason": "aside_not_running"}})
    h = Harness(login_spec(spec_dict, enabled=["aside_vault"]), static_dir, store)
    assert h.client.open().status_code == 200
    r = h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 422 and r.json()["error_code"] == "store_failed", r.text
    (status, meta, _code), = h.terminal
    assert status == "failed" and meta["reason"] == "aside_not_running"
    assert meta["attempts"][0]["stores"] == [{"store": "aside_vault", "error": "aside_not_running"}]


# --- (ㄱ) the page can fix it: stays open, one attempt line --------------------------------------------------------

def test_a_store_that_cannot_be_used_while_another_can_stays_open_with_one_attempt_line(spec_dict, static_dir,
                                                                                        canary):
    store = Storage(pre={"aside_vault": {"available": False, "reason": "aside_not_running"}})
    h = Harness(login_spec(spec_dict), static_dir, store)
    h.ctx.run_create_preflight()
    store.pre = {"aside_vault": {"available": False, "reason": "aside_not_running"}}
    assert h.client.open().status_code == 200
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 422 and r.json()["error_code"] == "store_unavailable", r.text
    assert h.ctx.lc.state == "opened" and h.terminal == []
    assert h.attempts == [{"event": "attempt_failed", "attempt": 1, "error_code": "store_unavailable",
                           "stores": [{"store": "aside_vault", "error": "aside_not_running"}], "failures": 0,
                           "left": MAX_SUBMIT_ATTEMPTS, "retryable": True}]


def test_aside_only_but_busy_stays_open(spec_dict, static_dir, canary):
    h = Harness(login_spec(spec_dict, enabled=["aside_vault"]), static_dir,
                Storage(rows={"aside_vault": aside_row("busy")}))
    h.client.open()
    r = h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 422 and r.json()["error_code"] == "storage_failed"
    assert h.ctx.lc.state == "opened" and h.terminal == []
    assert [(a["error_code"], a["stores"], a["failures"], a["left"]) for a in h.attempts] == [
        ("storage_failed", [{"store": "aside_vault", "error": "busy"}], 1, MAX_SUBMIT_ATTEMPTS - 1)]


def test_a_rejected_payload_gives_an_attempt_line_without_stores(spec_dict, static_dir):
    h = Harness(login_spec(spec_dict), static_dir, Storage())
    h.client.open()
    r = h.client.post("api/submit", {"v": 2, "sid": h.client.opened["sid"], "client_public_key": "AA", "iv": "AA",
                                     "ciphertext": "AA"})
    assert r.status_code == 400
    assert h.attempts == [{"event": "attempt_failed", "attempt": 1, "error_code": "invalid_payload", "stores": [],
                           "failures": 1, "left": MAX_SUBMIT_ATTEMPTS - 1, "retryable": True}]


# --- 7-9: every failed attempt, in order, in the end result -------------------------------------------------------

def test_the_fifth_failure_ends_with_all_five_attempts(spec_dict, static_dir, canary):
    h = Harness(login_spec(spec_dict, enabled=["aside_vault"]), static_dir,
                Storage(rows={"aside_vault": aside_row("busy")}))
    h.client.open()
    for _ in range(MAX_SUBMIT_ATTEMPTS):
        r = h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 429
    (status, meta, _code), = h.terminal
    assert status == "failed" and meta["reason"] == "too_many_attempts"
    assert [a["attempt"] for a in meta["attempts"]] == [1, 2, 3, 4, 5]
    assert all(a["stores"] == [{"store": "aside_vault", "error": "busy"}] for a in meta["attempts"])
    assert len(h.attempts) == MAX_SUBMIT_ATTEMPTS - 1


def test_an_expired_request_still_carries_its_failed_attempts(spec_dict, static_dir, canary):
    h = Harness(login_spec(spec_dict, enabled=["aside_vault"]), static_dir,
                Storage(rows={"aside_vault": aside_row("deadline")}))
    h.client.open()
    h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    h.clock.advance(10_000)
    assert h.ctx.tick() is True
    (status, meta, _code), = h.terminal
    assert status == "expired" and meta["reason"] == "window_passed_after_failed_save"
    assert meta["attempts"] == [{"attempt": 1, "error_code": "storage_failed",
                                 "stores": [{"store": "aside_vault", "error": "deadline"}]}]


def test_the_deadline_watcher_cannot_report_between_a_refusal_and_its_attempt(spec_dict, static_dir, monkeypatch):
    """A refusal before saving (here a payload that does not parse) and the watcher's end race: the watcher's tick
    lands right after the failure was counted. The end report must still carry that attempt."""
    import threading
    h = Harness(login_spec(spec_dict), static_dir, Storage())
    h.client.open()
    real = h.ctx.lc.record_failure
    ticker: list = []

    def record_then_tick(code):
        out = real(code)
        h.clock.advance(10_000)  # past every window: the next tick ends the request
        t = threading.Thread(target=h.ctx.tick, daemon=True)
        t.start()
        t.join(0.5)  # the tick runs now unless the failure holds the end lock
        ticker.append(t)
        return out

    monkeypatch.setattr(h.ctx.lc, "record_failure", record_then_tick)
    h.client.post("api/submit", {"v": 2, "sid": h.client.opened["sid"], "client_public_key": "AA", "iv": "AA",
                                 "ciphertext": "AA"})
    ticker[0].join(5)
    (status, meta, _code), = h.terminal
    assert status == "expired"
    assert meta.get("attempts") == [{"attempt": 1, "error_code": "invalid_payload", "stores": []}]


def test_a_request_without_failures_has_no_attempts_field(spec_dict, static_dir, canary):
    h = Harness(login_spec(spec_dict), static_dir, Storage())
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault"]), auto_stores=False)
    assert r.status_code == 200
    (status, meta, _code), = h.terminal
    assert status == "saved" and "attempts" not in meta


# --- keychain-file kinds: the file changed or went away cannot be fixed on the page ---------------------------------

class KeychainFileStore:
    def __init__(self, line):
        self.line = line

    def __call__(self, home, request):
        if request["phase"] == "inspect":
            return {"keychain_file": {"exists": True, "password_state": "changed"}}
        return {"keychain_file": dict(self.line)}


def unlock_spec(spec_dict):
    return RequestSpec.from_dict(spec_dict(kind="keychain_unlock", env_var=None, profile_editable=False, stores=[]))


@pytest.mark.parametrize("error, ends", [("keychain_missing", True), ("keychain_state_changed", True),
                                         ("wrong_password", False)])
def test_keychain_unlock_failures(spec_dict, static_dir, error, ends):
    h = Harness(unlock_spec(spec_dict), static_dir, KeychainFileStore({"ok": False, "error": error}))
    h.client.open()
    r = h.client.submit({"kind": "keychain_unlock", "target_profile": "default", "password": "example-pw-0001"})
    if ends:  # the page keeps its own answer (it stops offering to send); the request ends for the parent
        assert r.status_code == 422 and r.json()["error_code"] == "store_unavailable", r.text
        assert r.json()["reason"] == error
        (status, meta, _code), = h.terminal
        assert status == "failed" and meta["reason"] == error and h.attempts == []
        assert meta["attempts"] == [{"attempt": 1, "error_code": "store_unavailable", "stores": []}]
    else:
        assert r.status_code == 422 and r.json()["error_code"] == "wrong_password"
        assert h.terminal == [] and h.attempts[0]["error_code"] == "wrong_password"


# --- every place that sends a request back to opened tells the parent ------------------------------------------------

def test_every_failed_log_line_of_an_open_request_goes_through_one_method():
    src = (Path(__file__).resolve().parent.parent / "browser_credentials" / "server.py").read_text()
    defs = [(m.start(), m.group(1)) for m in re.finditer(r"def (\w+)\(", src)]

    def owner(pos):
        return max((d for d in defs if d[0] < pos), key=lambda d: d[0])[1]

    calls = [owner(m.start()) for m in re.finditer(r'audit\.write\("failed"', src)]
    # the attempt method (which also tells the parent) and the second submit while saving (left out on purpose:
    # the first submit's own result follows; docs/protocol.md 6.3)
    assert sorted(calls) == ["_attempt_failed", "saving_refusal"]
    # every counted failure goes through fail(), which goes through the attempt method
    fail_body = src[src.index("    def fail("):src.index("    # -- payload validation")]
    assert "self._attempt_failed(" in fail_body
