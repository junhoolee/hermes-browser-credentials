"""The six must-pass cases of requirement 7-8 (docs/protocol.md 6.3) that ``test_attempt_server.py`` does not walk to
their end: a failure the page can fix stays open with one ``attempt_failed`` line, and the next right submit saves;
a request with another store that saved ends ``partial`` as before.

Cases 1 (Aside-only, locked before the save) and 5 (the fifth failure) are in ``test_attempt_server.py`` and
``test_attempt_notice.py``. In-process server, stand-in storage process, fake values only.
"""

from __future__ import annotations

import json

from browser_credentials.config import MAX_SUBMIT_ATTEMPTS
from test_aside_vault_requests import ID_A, login_plain
from test_attempt_server import Harness, KeychainFileStore, Storage, aside_row, login_spec, unlock_spec


def test_case2_hermes_vault_and_a_locked_aside_vault_still_end_partial(spec_dict, static_dir, canary):
    h = Harness(login_spec(spec_dict), static_dir, Storage(rows={"aside_vault": aside_row("vault_locked")}))
    h.ctx.run_create_preflight()
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 200, r.text
    (status, meta, _code), = h.terminal
    assert status == "saved" and meta["partial"] is True
    assert {x["store"]: x["saved"] for x in meta["stores"]} == {"hermes_vault": True, "aside_vault": False}
    assert h.attempts == [] and "attempts" not in meta


class SeqKeychainFileStore(KeychainFileStore):
    """One ``keychain_file`` line per save, in order."""

    def __init__(self, lines):
        super().__init__(lines[0])
        self.lines = list(lines)

    def __call__(self, home, request):
        if request["phase"] != "inspect":
            self.line = self.lines.pop(0)
        return super().__call__(home, request)


def test_case3_wrong_keychain_password_stays_open_then_the_right_one_saves(spec_dict, static_dir):
    store = SeqKeychainFileStore([{"ok": False, "error": "wrong_password"},
                                  {"ok": True, "action": "unlocked", "password_state": "changed",
                                   "lock_after_seconds": 300}])
    h = Harness(unlock_spec(spec_dict), static_dir, store)
    h.client.open()
    body = {"kind": "keychain_unlock", "target_profile": "default", "password": "example-pw-0001"}
    r = h.client.submit(body)
    assert r.status_code == 422 and r.json()["error_code"] == "wrong_password"
    assert h.terminal == [] and h.ctx.lc.state == "opened"
    assert [(a["attempt"], a["error_code"], a["left"]) for a in h.attempts] == [
        (1, "wrong_password", MAX_SUBMIT_ATTEMPTS - 1)]
    r = h.client.submit(dict(body, password="example-pw-0002"))
    assert r.status_code == 200, r.text
    (status, meta, _code), = h.terminal
    assert status == "saved"
    assert meta["attempts"] == [{"attempt": 1, "error_code": "wrong_password", "stores": []}]


class MaskedOnceStorage(Storage):
    """The storage process finds a masked value once, then saves."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.masked = True

    def __call__(self, home, request):
        got = super().__call__(home, request)
        if request["phase"] == "save" and self.masked:
            self.masked = False
            return dict(got, stores={}, done={"event": "done", "ok": False, "error": "masked_value"})
        return got


def test_case4_a_masked_value_stays_open_then_a_real_value_saves(spec_dict, static_dir, canary):
    h = Harness(login_spec(spec_dict), static_dir, MaskedOnceStorage())
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault"]), auto_stores=False)
    assert r.status_code == 422 and r.json()["error_code"] == "masked_value"
    assert h.terminal == [] and h.ctx.lc.state == "opened"
    assert [(a["attempt"], a["error_code"], a["retryable"]) for a in h.attempts] == [(1, "masked_value", True)]
    r = h.client.submit(login_plain(canary, ["hermes_vault"]), auto_stores=False)
    assert r.status_code == 200, r.text
    (status, meta, _code), = h.terminal
    assert status == "saved" and [a["error_code"] for a in meta["attempts"]] == ["masked_value"]
    assert canary not in json.dumps([h.attempts, h.terminal], ensure_ascii=False)


def test_case6_an_unusable_store_stays_open_then_turning_it_off_saves(spec_dict, static_dir, canary):
    store = Storage()
    h = Harness(login_spec(spec_dict), static_dir, store)
    h.ctx.run_create_preflight()  # both usable when the link was made
    h.client.open()
    store.pre = {"aside_vault": {"available": False, "reason": "aside_not_running"}}  # Aside quits afterwards
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 422 and r.json()["error_code"] == "store_unavailable", r.text
    assert h.terminal == [] and h.ctx.lc.state == "opened"
    assert [a["stores"] for a in h.attempts] == [[{"store": "aside_vault", "error": "aside_not_running"}]]
    r = h.client.submit(login_plain(canary, ["hermes_vault"]), auto_stores=False)
    assert r.status_code == 200, r.text
    (status, meta, _code), = h.terminal
    assert status == "saved"
    assert meta["attempts"] == [{"attempt": 1, "error_code": "store_unavailable",
                                 "stores": [{"store": "aside_vault", "error": "aside_not_running"}]}]
