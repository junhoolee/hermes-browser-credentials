"""The ``vault_unlock`` audit line (docs/protocol.md 11.8, 11.9, 12): one line per ``browser_credentials_unlock`` end
(target bitwarden or aside), for both targets and the two commands, and ``unlocked_via`` on the Aside vault save line.

Fakes only: the fake ``aside`` of ``helpers.fake_aside``, the fake ``bw`` of ``helpers.fake_bw`` and a fake
``security``. No test starts the real Aside, runs the real ``bw`` or reads the real keychain.
"""

from __future__ import annotations

import json

import pytest

from browser_credentials import vault_unlock
from test_aside_vault_store import PWM_A as PWM_STORE_A
from test_aside_vault_store import fake  # noqa: F401  (fixture reuse)
from test_plugin import env  # noqa: F401  (fixture reuse)
from test_vault_unlock_aside import ID_A, ID_B, finish, run_tool, submit, world  # noqa: F401
from test_vault_unlock_bitwarden import bw  # noqa: F401
from test_vault_unlock_bitwarden import finish as bw_finish
from test_vault_unlock_bitwarden import run_tool as bw_run_tool
from test_vault_unlock_bitwarden import submit_password

DETAIL_KEYS = {"target", "vault", "via", "result", "reason"}


def unlock_lines(hermes_root) -> list:
    out = []
    for p in hermes_root.rglob("secure-input.jsonl"):
        for line in p.read_text().splitlines():
            rec = json.loads(line)
            if rec["event"] == "vault_unlock":
                out.append(rec)
    return out


def all_audit_text(hermes_root) -> str:
    return "".join(p.read_text() for p in hermes_root.rglob("secure-input.jsonl"))


def assert_no_values(hermes_root, values, *more):
    text = all_audit_text(hermes_root)
    for v in values:
        assert v not in text
    for needle in more:
        assert needle not in text


# --- (1) Aside, opened with the keychain value ---------------------------------------------------------------

def test_aside_keychain_unlock_writes_one_line(world, hermes_root):
    world.one_vault()
    world.keychain()
    world.settings["aside_password_keychain_item"] = "example-aside-password"
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "unlocked" and res["via"] == "keychain"
    lines = unlock_lines(hermes_root)
    assert len(lines) == 1
    rec = lines[0]
    assert set(rec["detail"]) == DETAIL_KEYS
    assert rec["detail"] == {"target": "aside", "vault": ID_A, "via": "keychain", "result": "unlocked",
                             "reason": None}
    assert rec["request_id"] is None and rec["path_fp"] is None
    assert rec["kind"] == "aside_unlock" and rec["storage"] == {"type": "aside"} and rec["stores"] == []
    assert rec["target_profile"] == "default" and rec["requester"]["type"] == "agent"
    assert_no_values(hermes_root, world.secrets(), "a@example.invalid", "example-pwm-account-a-0001",
                     "example-aside-item", "example-aside-password")


# --- (2) Aside, opened with the link ---------------------------------------------------------------------------

def test_aside_link_unlock_writes_one_line_with_the_request_id(world, hermes_root):
    world.one_vault()
    svc = world.svc()
    t, box = run_tool(svc)
    h, _c = submit(svc, world.password_a)
    res = finish(t, box)
    assert res["status"] == "unlocked" and res["via"] == "link"
    lines = unlock_lines(hermes_root)
    assert len(lines) == 1
    rec = lines[0]
    assert rec["request_id"] == h.request_id
    assert rec["detail"] == {"target": "aside", "vault": ID_A, "via": "link", "result": "unlocked", "reason": None}
    assert_no_values(hermes_root, world.secrets(), "a@example.invalid")


def test_aside_link_unlock_of_the_second_vault_names_the_chosen_one(world, hermes_root):
    world.two_vaults()
    svc = world.svc()
    t, box = run_tool(svc)
    submit(svc, world.password_b, ID_B)
    res = finish(t, box)
    assert res["status"] == "unlocked"
    (rec,) = unlock_lines(hermes_root)
    assert rec["detail"]["vault"] == ID_B and rec["detail"]["via"] == "link"


def test_aside_wrong_link_value_is_one_unlock_failed_line(world, hermes_root):
    world.one_vault()
    svc = world.svc()
    t, box = run_tool(svc)
    wrong = "not-" + world.password_a
    submit(svc, wrong)
    res = finish(t, box)
    assert res["status"] == "unlock_failed"
    (rec,) = unlock_lines(hermes_root)
    assert rec["detail"] == {"target": "aside", "vault": ID_A, "via": "link", "result": "unlock_failed",
                             "reason": "aside_rejected"}
    assert_no_values(hermes_root, world.secrets() + (wrong,))


# --- (3) already open ----------------------------------------------------------------------------------------

def test_aside_already_unlocked_writes_one_line_without_a_request(world, hermes_root):
    world.one_vault(locked=False)
    svc = world.svc()
    res = finish(*run_tool(svc))
    assert res["status"] == "already_unlocked"
    (rec,) = unlock_lines(hermes_root)
    assert rec["request_id"] is None
    assert rec["detail"] == {"target": "aside", "vault": ID_A, "via": None, "result": "already_unlocked",
                             "reason": None}


def test_aside_refusal_before_any_vault_screen_still_writes_a_line(world, hermes_root):
    world.one_vault()
    svc = world.svc()
    res = finish(*run_tool(svc, {"target": "aside", "aside_vault": "NOT-HEX"}))
    assert res["status"] == "failed" and res["reason"] == "unknown_vault"
    (rec,) = unlock_lines(hermes_root)
    assert rec["detail"] == {"target": "aside", "vault": None, "via": None, "result": "failed",
                             "reason": "unknown_vault"}


# --- (4) Bitwarden -------------------------------------------------------------------------------------------

def test_bitwarden_unlock_writes_one_line(bw, hermes_root):
    world = bw()
    svc = world.svc()
    t, box = bw_run_tool(svc)
    h = submit_password(svc, world.password)
    res = bw_finish(t, box)
    assert res["status"] == "unlocked"
    (rec,) = unlock_lines(hermes_root)
    assert rec["request_id"] == h.request_id
    assert rec["kind"] == "bitwarden_unlock" and rec["storage"] == {"type": "bitwarden"}
    assert rec["detail"] == {"target": "bitwarden", "vault": None, "via": "link", "result": "unlocked",
                             "reason": None}
    assert_no_values(hermes_root, world.secrets())


def test_bitwarden_wrong_password_writes_one_unlock_failed_line(bw, hermes_root):
    world = bw()
    svc = world.svc()
    t, box = bw_run_tool(svc)
    wrong = "not-" + world.password
    submit_password(svc, wrong)
    res = bw_finish(t, box)
    assert res["status"] == "unlock_failed"
    (rec,) = unlock_lines(hermes_root)
    assert rec["detail"] == {"target": "bitwarden", "vault": None, "via": "link", "result": "unlock_failed",
                             "reason": "bw_rejected"}
    assert_no_values(hermes_root, world.secrets() + (wrong,))


def test_bitwarden_already_unlocked_writes_a_line_without_a_link(bw, hermes_root):
    from agent.vault_backends import unlock
    world = bw()
    unlock.store_session_token("bitwarden", "FAKE-TOKEN", unlock.begin_unlock("bitwarden"))
    svc = world.svc()
    res = bw_finish(*bw_run_tool(svc))
    assert res["status"] == "already_unlocked"
    (rec,) = unlock_lines(hermes_root)
    assert rec["request_id"] is None
    assert rec["detail"] == {"target": "bitwarden", "vault": None, "via": None, "result": "already_unlocked",
                             "reason": None}
    assert "FAKE-TOKEN" not in all_audit_text(hermes_root)


# --- the commands --------------------------------------------------------------------------------------------

def test_aside_unlock_command_writes_one_line_with_the_user_requester(world, hermes_root):
    import time
    world.one_vault(locked=False)
    svc = world.svc()
    svc.command("aside-unlock", session_key="example-session", platform="slack")
    deadline = time.monotonic() + 30
    while not unlock_lines(hermes_root) and time.monotonic() < deadline:
        time.sleep(0.05)
    (rec,) = unlock_lines(hermes_root)
    assert rec["requester"]["type"] == "user"
    assert rec["detail"]["target"] == "aside" and rec["detail"]["result"] == "already_unlocked"


# --- an audit write failure changes nothing ------------------------------------------------------------------

def test_audit_write_failure_leaves_the_tool_result(world, hermes_root, monkeypatch):
    from browser_credentials import audit
    world.one_vault(locked=False)
    svc = world.svc()
    expected = finish(*run_tool(svc))

    def broken(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(audit, "append_jsonl", broken)
    got = finish(*run_tool(svc))
    assert got == expected
    assert len(unlock_lines(hermes_root)) == 1  # only the first call's line


def test_unknown_target_writes_no_line(world, hermes_root):
    svc = world.svc()
    res = json.loads(vault_unlock.tool_vault_unlock(svc, {"target": "lastpass"}))
    assert res["reason"] == "unknown_target"
    assert unlock_lines(hermes_root) == []


# --- (5) a save that opened the vault with the keychain value ------------------------------------------------

def test_store_row_says_the_keychain_opened_the_vault(fake, tmp_path, monkeypatch):
    from browser_credentials.stores import aside_vault
    from test_aside_vault_store import req, row_of, values
    fake.set_locked(PWM_STORE_A, True)
    monkeypatch.setattr(aside_vault, "keychain_value", lambda item: "example-aside-unlock-pw")
    item = {"service": "example-aside-item", "account": "example-aside-item"}
    row = row_of(aside_vault.save(req(tmp_path, values(), keychain=item)))
    assert row["saved"] is True and row["unlocked_via"] == "keychain"


@pytest.mark.parametrize("locked, value", [(False, None), (True, "wrong-aside-password")])
def test_store_row_has_no_unlock_when_the_keychain_did_not_open_it(fake, tmp_path, monkeypatch, locked, value):
    from browser_credentials.stores import aside_vault
    from test_aside_vault_store import req, row_of, values
    fake.set_locked(PWM_STORE_A, locked)
    monkeypatch.setattr(aside_vault, "keychain_value", lambda item: value)
    item = {"service": "example-aside-item", "account": "example-aside-item"}
    row = row_of(aside_vault.save(req(tmp_path, values(), keychain=item)))
    assert "unlocked_via" in row and row["unlocked_via"] is None


def test_save_audit_line_carries_unlocked_via_and_the_page_and_tool_do_not(spec_dict, static_dir, canary,
                                                                          hermes_root):
    from browser_credentials.notify import result_text
    from test_aside_vault_requests import ORIGIN, AsideStorage, harness, login_plain
    from test_aside_vault_requests import ID_A as RID_A
    row = {"saved": True, "replaced": False, "error": None, "origin": ORIGIN, "vault": RID_A,
           "profiles": ["example-profile-a"], "otp_saved": None, "cache_cleaned": True, "residue": False,
           "unlocked_via": "keychain"}
    h = harness(spec_dict, static_dir, AsideStorage(rows={"aside_vault": row}))
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=RID_A), auto_stores=False)
    assert r.status_code == 200, r.text
    assert "unlocked_via" not in r.text  # the page's answer
    saved = [json.loads(x) for p in hermes_root.rglob("secure-input.jsonl") for x in p.read_text().splitlines()]
    saved = [x for x in saved if x["event"] == "saved"]
    assert len(saved) == 1
    aside_rows = [s for s in saved[0]["detail"]["stores"] if s["store"] == "aside_vault"]
    assert aside_rows == [{"store": "aside_vault", "saved": True, "replaced": False, "error": None,
                           "unlocked_via": "keychain"}]
    hv_rows = [s for s in saved[0]["detail"]["stores"] if s["store"] == "hermes_vault"]
    assert "unlocked_via" not in hv_rows[0]
    assert canary not in all_audit_text(hermes_root)
    # the parent's consumers make no new sentence of it
    status, meta, _ = h.terminal[0]
    text = result_text(_login_card(), status, meta)
    assert "keychain" not in text and "키체인" not in text


def test_tool_result_rows_leave_out_unlocked_via(hermes_root):
    from test_aside_vault_requests import _arow, _outcome, svc_of
    svc = svc_of(hermes_root)
    plain = json.loads(svc.result(kind="login", label="admin", target_profile="default",
                                  origin=_arow()["origin"], outcome=_outcome([_arow()])))
    with_via = json.loads(svc.result(kind="login", label="admin", target_profile="default",
                                     origin=_arow()["origin"], outcome=_outcome([_arow(unlocked_via="keychain")])))
    assert with_via == plain
    assert "unlocked_via" not in json.dumps(with_via)


def _login_card():
    from browser_credentials.notify import LinkCard
    from test_aside_vault_requests import ORIGIN
    return LinkCard(kind="login", label="admin", purpose="example", target_profile="default",
                    url="https://fake-host.example-tailnet.ts.net/T/", origin=ORIGIN, profile_editable=False)
