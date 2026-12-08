"""The server for keychain_password and keychain_unlock (card t_b2b7eeb8 6.1-6.3, 6.6; section 9 tests 1, 4, 5, 7, 8,
12): the open answer, the submit checks, the saving state and the result, with a fake storage function.
"""

from __future__ import annotations

import json
import threading

import pytest

from browser_credentials.spec import RequestSpec
from test_lifecycle import FakeClock
from test_server_app import Harness
from test_server_stores import audit

NEW = "srv-New-password1"
CURRENT = "srv-Current-pass2"


class FakeKC:
    """Stands in for ``run_storage`` for the two kinds. ``inspect``: the create-time line; ``results``: the save lines
    in order (the last repeats; ``None`` = no line); ``during``: called inside a save before it answers."""

    def __init__(self, inspect=None, results=None, timed_out=False, during=None):
        self.inspect = inspect if inspect is not None else {"exists": True, "password_state": "initial",
                                                             "locked": False, "opened": False, "error": None}
        self.results = list(results or [{"ok": True, "error": None, "action": "password_changed",
                                         "password_state": "changed"}])
        self.timed_out = timed_out
        self.during = during
        self.calls: list[dict] = []
        self.secrets_seen: list[dict] = []

    def __call__(self, home, request):
        self.secrets_seen.append({k: request.get(k) for k in ("new_password", "current_password", "password")
                                  if k in request})
        self.calls.append({k: v for k, v in request.items() if k not in ("new_password", "current_password",
                                                                          "password")})
        if request["phase"] == "inspect":
            return {"preflight": {}, "stores": {}, "done": {"event": "done", "ok": True}, "timed_out": False,
                    "keychain_file": dict(self.inspect)}
        if self.during is not None:
            self.during()
        res = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        raw = {"preflight": {}, "stores": {}, "done": None if self.timed_out else {"event": "done", "ok": True},
               "timed_out": self.timed_out}
        if res is not None:
            raw["keychain_file"] = dict(res)
        return raw


def kc_spec(spec_dict, kind="keychain_password", **over):
    d = spec_dict(kind="api_key")
    d.update(kind=kind, env_var=None, profile_editable=False, purpose="키체인 비밀번호를 바꿉니다",
             label="키체인 hermes-default")
    d.update(over)
    return RequestSpec.from_dict(d)


def make(spec_dict, static_dir, kind="keychain_password", store=None, clock=None, **over):
    h = Harness(kc_spec(spec_dict, kind, **over), static_dir, clock=clock, store=store or FakeKC())
    h.ctx.profiles = ["default", "worker"]
    h.ctx.run_create_preflight()
    return h


def pw(new=NEW, current=None, profile="default", **extra):
    d = {"kind": "keychain_password", "target_profile": profile, "new_password": new}
    if current is not None:
        d["current_password"] = current
    d.update(extra)
    return d


def ul(password=CURRENT, profile="default", **extra):
    return dict({"kind": "keychain_unlock", "target_profile": profile, "password": password}, **extra)


# ---- the open answer ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("inspect,exists,needs", [
    ({"exists": True, "password_state": "initial", "locked": False, "opened": False, "error": None}, True, False),
    ({"exists": True, "password_state": "changed", "locked": True, "opened": False, "error": "keychain_locked"},
     True, True),
    ({"exists": False, "password_state": None, "locked": None, "opened": False, "error": None}, False, False),
])
def test_keychain_password_open_answer(spec_dict, static_dir, inspect, exists, needs):
    store = FakeKC(inspect=inspect)
    h = make(spec_dict, static_dir, store=store)
    (call,) = store.calls
    assert call == {"phase": "inspect", "kind": "keychain_password", "stores": [], "request_id": h.ctx.request_id,
                    "profile": "default", "keychain_lock_after_seconds": 300}
    body = h.client.open().json()
    assert body["kind"] == "keychain_password"
    t = body["target"]
    assert t["stores"] == [] and t["profile"] == "default" and t["profile_editable"] is False
    assert t["keychain_file"] == {"name": "hermes-default", "exists": exists, "needs_current": needs}
    assert "keychain" not in t


def test_keychain_unlock_open_answer_makes_no_storage_call(spec_dict, static_dir):
    store = FakeKC()
    h = make(spec_dict, static_dir, kind="keychain_unlock", store=store)
    assert store.calls == []
    body = h.client.open().json()
    assert body["kind"] == "keychain_unlock" and body["target"]["stores"] == []
    assert body["target"]["keychain_file"] == {"name": "hermes-default", "exists": True, "needs_current": True}


# ---- keychain_password submits -------------------------------------------------------------------------------

def test_initial_change_without_the_current_password(spec_dict, static_dir, hermes_root):
    store = FakeKC()
    h = make(spec_dict, static_dir, store=store)
    h.client.open()
    r = h.client.submit(pw())
    assert r.status_code == 200, r.text
    storage = {"type": "keychain_file", "keychain_file": "hermes-default", "action": "password_changed",
               "profile": "default"}
    assert r.json() == {"ok": True, "result": {"status": "saved", "partial": False, "stores": [], "storage": storage,
                                               "label": "키체인 hermes-default"}}
    save = store.calls[-1]
    assert save["phase"] == "save" and save["kind"] == "keychain_password" and save["stores"] == []
    assert save["expected"] == {"exists": True, "needs_current": False} and save["profile"] == "default"
    assert store.secrets_seen[-1] == {"new_password": NEW}
    (status, meta, code) = h.terminal[0]
    assert status == "saved" and meta["storage"] == storage and code is None
    assert meta["keychain_file"] == {"name": "hermes-default", "password_state": "changed"}


def test_changed_change_sends_the_current_password(spec_dict, static_dir):
    store = FakeKC(inspect={"exists": True, "password_state": "changed", "locked": False, "opened": False,
                            "error": None})
    h = make(spec_dict, static_dir, store=store)
    h.client.open()
    assert h.client.submit(pw(current=CURRENT)).status_code == 200
    assert store.secrets_seen[-1] == {"new_password": NEW, "current_password": CURRENT}
    assert store.calls[-1]["expected"] == {"exists": True, "needs_current": True}


@pytest.mark.parametrize("state,plain", [
    ("initial", pw(current=CURRENT)),                      # current_password where none is asked
    ("changed", pw()),                                     # no current_password where it is asked
    ("initial", pw(new=" leading")),                       # the keychain password rule
    ("initial", pw(new="한글비밀번호")),
    ("initial", pw(new="x" * 1025)),
    ("initial", pw(new="")),
    ("initial", pw(profile="worker")),                     # another profile (it is in the list)
    ("initial", pw(stores=[])),                            # unknown fields
    ("initial", pw(env_var="X")),
    ("initial", pw(confirm_password=NEW)),                 # the confirmation box stays on the page
])
def test_bad_keychain_password_submits_are_invalid_payload_and_count(spec_dict, static_dir, state, plain):
    store = FakeKC(inspect={"exists": True, "password_state": state, "locked": False, "opened": False,
                            "error": None})
    h = make(spec_dict, static_dir, store=store)
    h.client.open()
    r = h.client.submit(plain, auto_stores=False)
    assert r.status_code == 400 and r.json()["error_code"] == "invalid_payload"
    assert h.ctx.lc.failures == 1 and h.ctx.lc.state == "opened"
    assert [c["phase"] for c in store.calls] == ["inspect"]


def test_a_wrong_current_password_counts_and_goes_back_to_opened(spec_dict, static_dir, hermes_root):
    store = FakeKC(inspect={"exists": True, "password_state": "changed", "locked": True, "opened": False,
                            "error": "keychain_locked"},
                   results=[{"ok": False, "error": "wrong_password", "action": None, "password_state": None}])
    h = make(spec_dict, static_dir, store=store)
    h.client.open()
    for attempt in range(1, 5):
        r = h.client.submit(pw(current="nope"))
        assert r.status_code == 422
        assert r.json() == {"ok": False, "error_code": "wrong_password",
                            "message": "비밀번호가 맞지 않습니다. 다시 입력해 주세요."}
        assert h.ctx.lc.failures == attempt and h.ctx.lc.state == "opened"
    r = h.client.submit(pw(current="nope"))
    assert r.status_code == 429 and r.json()["error_code"] == "too_many_attempts"
    assert h.terminal[0][0] == "failed" and h.terminal[0][1]["reason"] == "too_many_attempts"
    lines = audit(hermes_root)
    wrong = [x for x in lines if x["event"] == "failed" and x["detail"].get("error_code") == "wrong_password"]
    assert [x["detail"]["final"] for x in wrong] == [False, False, False, False, True]


@pytest.mark.parametrize("kind,word", [("keychain_password", "keychain_state_changed"),
                                       ("keychain_unlock", "keychain_missing")])
def test_a_changed_or_missing_file_is_store_unavailable_and_does_not_count(spec_dict, static_dir, kind, word):
    store = FakeKC(results=[{"ok": False, "error": word, "action": None, "password_state": None}])
    h = make(spec_dict, static_dir, kind=kind, store=store)
    h.client.open()
    r = h.client.submit(pw() if kind == "keychain_password" else ul())
    assert r.status_code == 422
    assert r.json() == {"ok": False, "error_code": "store_unavailable",
                        "message": "지금 쓸 수 없는 저장 위치가 있어 아무 데도 저장하지 않았습니다.", "stores": [],
                        "reason": word}
    # Requirement 7-8 (docs/protocol.md 6.3): sending again cannot help, so the request ends at once with the word
    # as its end reason (it used to stay opened until the submit window passed). Still not counted as a failure.
    assert h.ctx.lc.failures == 0 and h.ctx.lc.state == "failed" and h.ctx.lc.detail == word
    assert [t[0] for t in h.terminal] == ["failed"] and h.terminal[0][1]["reason"] == word


@pytest.mark.parametrize("raw_kw,reason", [({"results": [None]}, "no_result"),
                                           ({"results": [None], "timed_out": True}, "store_timeout"),
                                           ({"results": [{"ok": False, "error": "keychain_timeout", "action": None,
                                                          "password_state": None}]}, "store_timeout")])
def test_an_unknown_result_ends_failed(spec_dict, static_dir, raw_kw, reason):
    h = make(spec_dict, static_dir, store=FakeKC(**raw_kw))
    h.client.open()
    r = h.client.submit(pw())
    assert r.status_code == 422
    assert r.json() == {"ok": False, "error_code": "storage_failed", "message": "값을 저장하지 못했습니다. 다시 시도해 주세요.",
                        "result_unknown": True, "stores": []}
    assert h.terminal[0][0] == "failed" and h.terminal[0][1]["reason"] == reason


def test_another_failure_counts_and_says_nothing_was_changed(spec_dict, static_dir):
    h = make(spec_dict, static_dir, store=FakeKC(results=[{"ok": False, "error": "keychain_unavailable",
                                                           "action": None, "password_state": None}]))
    h.client.open()
    r = h.client.submit(pw())
    assert r.status_code == 422 and r.json()["error_code"] == "storage_failed"
    assert r.json()["result_unknown"] is False and r.json()["stores"] == []
    assert h.ctx.lc.failures == 1 and h.ctx.lc.state == "opened"


# ---- keychain_unlock submits ---------------------------------------------------------------------------------

def test_unlock_with_the_right_password(spec_dict, static_dir):
    store = FakeKC(results=[{"ok": True, "error": None, "action": "unlocked", "password_state": "changed"}])
    h = make(spec_dict, static_dir, kind="keychain_unlock", store=store)
    h.client.open()
    r = h.client.submit(ul())
    assert r.status_code == 200
    assert r.json()["result"]["storage"] == {"type": "keychain_file", "keychain_file": "hermes-default",
                                             "action": "unlocked", "profile": "default"}
    assert store.secrets_seen[-1] == {"password": CURRENT}
    assert store.calls[-1]["kind"] == "keychain_unlock" and "expected" not in store.calls[-1]


def test_unlock_with_a_wrong_password(spec_dict, static_dir):
    store = FakeKC(results=[{"ok": False, "error": "wrong_password", "action": None, "password_state": None}])
    h = make(spec_dict, static_dir, kind="keychain_unlock", store=store)
    h.client.open()
    r = h.client.submit(ul("nope"))
    assert r.status_code == 422 and r.json()["error_code"] == "wrong_password" and h.ctx.lc.failures == 1


@pytest.mark.parametrize("plain", [ul(" x"), ul("한글"), ul(profile="worker"), ul(new_password=NEW),
                                   {"kind": "keychain_unlock", "target_profile": "default"}])
def test_bad_unlock_submits_are_invalid_payload(spec_dict, static_dir, plain):
    h = make(spec_dict, static_dir, kind="keychain_unlock")
    h.client.open()
    r = h.client.submit(plain, auto_stores=False)
    assert r.status_code == 400 and r.json()["error_code"] == "invalid_payload" and h.ctx.lc.failures == 1


# ---- the saving state (test 12) ------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["keychain_password", "keychain_unlock"])
def test_saving_refuses_a_second_submit_and_a_cancel_and_keeps_the_result_past_the_window(spec_dict, static_dir,
                                                                                          kind):
    clock = FakeClock()
    entered, release = threading.Event(), threading.Event()

    def during():
        entered.set()
        assert release.wait(10)

    action = "password_changed" if kind == "keychain_password" else "unlocked"
    store = FakeKC(results=[{"ok": True, "error": None, "action": action, "password_state": "changed"}],
                   during=during)
    h = make(spec_dict, static_dir, kind=kind, store=store, clock=clock)
    h.client.open()
    plain = pw() if kind == "keychain_password" else ul()
    first: dict = {}
    t = threading.Thread(target=lambda: first.setdefault("r", h.client.submit(plain)))
    t.start()
    assert entered.wait(10)
    assert h.ctx.lc.state == "saving"
    second = h.client.submit(plain)
    assert second.status_code == 409 and second.json()["error_code"] == "saving_in_progress"
    cancel = h.client.cancel()
    assert cancel.status_code == 409 and cancel.json()["error_code"] == "saving_in_progress"
    clock.advance(h.ctx.lc.submit_ttl + 5)
    h.ctx.tick()
    assert h.ctx.lc.state == "saving"
    release.set()
    t.join(10)
    assert first["r"].status_code == 200 and first["r"].json()["result"]["storage"]["action"] == action
    assert h.terminal[0][0] == "saved" and h.ctx.lc.failures == 0


# ---- the log (6.6) and no password anywhere (test 8) ---------------------------------------------------------

def test_the_log_names_the_keychain_file_and_never_a_password(spec_dict, static_dir, hermes_root):
    store = FakeKC(inspect={"exists": True, "password_state": "changed", "locked": False, "opened": False,
                            "error": None},
                   results=[{"ok": False, "error": "wrong_password", "action": None, "password_state": None},
                            {"ok": True, "error": None, "action": "password_changed", "password_state": "changed"}])
    h = make(spec_dict, static_dir, store=store)
    h.client.open()
    h.client.submit(pw(current="bad-current-9"))
    r = h.client.submit(pw(current=CURRENT))
    assert r.status_code == 200
    lines = audit(hermes_root)
    assert {x["event"] for x in lines} >= {"opened", "submitted", "saving", "failed", "saved"}
    for x in lines:
        assert x["storage"] == {"type": "keychain_file", "keychain_file": "hermes-default"} and x["stores"] == []
    text = json.dumps(lines, ensure_ascii=False) + json.dumps(h.terminal, ensure_ascii=False) + r.text
    for p in (NEW, CURRENT, "bad-current-9"):
        assert p not in text
    for n in (len(NEW), len(CURRENT)):
        assert f"\"length\": {n}" not in text
    saved = [x for x in lines if x["event"] == "saved"][0]
    assert saved["detail"]["action"] == "password_changed"


@pytest.mark.parametrize("line_value,meta_value", [(45, 45), (0, 0), (None, None), ("45", None), (True, None)])
def test_unlock_meta_carries_the_time_the_file_has(spec_dict, static_dir, line_value, meta_value):
    store = FakeKC(results=[{"ok": True, "error": None, "action": "unlocked", "password_state": "changed",
                             "lock_after_seconds": line_value}])
    h = make(spec_dict, static_dir, kind="keychain_unlock", store=store)
    h.client.open()
    assert h.client.submit(ul()).status_code == 200
    (status, meta, code) = h.terminal[0]
    assert meta["keychain_file"] == {"name": "hermes-default", "password_state": "changed",
                                     "lock_after_seconds": meta_value}
