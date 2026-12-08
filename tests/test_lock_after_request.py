"""A store locked after the link was made ends the request at the failed submit (docs/protocol.md 6.3).

The request is made while the store is open, so the create-time check finds it usable, and the request has another
usable row. The store is then locked (``browser_credentials_lock`` for Bitwarden and the profile keychain, the fake
Aside state for the Aside vault) and the page sends the value to that store only. The submit fails with the lock
word, the request ends ``failed`` at once, the waiting tool returns with the word and what to do next, and the Slack
link message gets its result once. A store-side word that is not a lock keeps the old rule: the request stays open.

Real ``start_request`` + real server and storage processes + the fake ``tailscale``, a fake Slack Web API, the fake
``bw`` (``helpers.fake_bw``), the fake Aside (``helpers.fake_aside``) and, for the keychain, the real
``/usr/bin/security`` on a throwaway ``hermes-browser-credentials-test-*`` file in the temporary keychain folder.
Every value is a fake made per test.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

from helpers.browser_client import BrowserClient
from helpers.fake_aside import make_fake_aside
from browser_credentials import attempts as attempts_mod
from browser_credentials import plugin as plugin_mod
from browser_credentials import vault_tools
from browser_credentials.stores import keychain_file as kf
from test_bitwarden_precheck import core_session, login_args  # noqa: F401  (fixture reuse)
from test_plugin import env, live_handle, run_bg  # noqa: F401  (fixture reuse)
from test_store_bitwarden import ORIGIN, OTP, PASSWORD, SESSION, USER, BwWorld

NOTICE_LIMIT_S = 5.0
SECURITY = "/usr/bin/security"
on_mac = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                            reason="the real macOS security tool only")
PWM_A = "browser-credentials-test-pwm-account-a"
KC_NEW = "browser-credentials-test-kc-pass-7f3a"
KC_VALUE = "browser-credentials-test-api-value-" + "c0" * 8


# --- shared checks ----------------------------------------------------------------------------------------------

def updates(svc) -> list:
    return [kw for method, kw in svc.fake_slack.calls if method == "chat_update"]


def submit_and_wait(t, c, body):
    """Submit, then wait at most NOTICE_LIMIT_S for the tool. Returns ``(answer, seconds to the tool's return)``."""
    r = c.submit(body)
    failed_at = time.monotonic()
    t.join(NOTICE_LIMIT_S)
    return r, time.monotonic() - failed_at


def assert_ended_at_once(svc, t, box, c, r, returned_s, word, target, body):
    assert r.status_code == 422, r.text
    answer = r.json()
    assert answer["error_code"] == "store_failed", answer
    assert [s["reason"] for s in answer["stores"]] == [word]
    assert not t.is_alive(), f"the tool did not return within {NOTICE_LIMIT_S} s of the failed submit"
    assert returned_s < NOTICE_LIMIT_S
    res = json.loads(box["r"])
    assert res["success"] is False and res["status"] == "failed" and res["reason"] == word, res
    for needle in ("browser_credentials_unlock", f"`{target}`", "새 요청"):
        assert needle in res["note"], (needle, res["note"])
    assert res["attempts"][-1]["error_code"] == "store_failed"
    # the page: the request is over, a second submit from the same page is not saved (the server has stopped, or it
    # answers that the request is over)
    try:
        again = c.submit(body)
    except httpx.TransportError:
        again = None
    assert again is None or (again.status_code != 200 and again.json().get("ok") is not True), again.text
    # Slack: no attempt line for this submit, the result once, and it says what was locked
    ups = updates(svc)
    assert len(ups) == 1, ups
    text = json.dumps(ups[0], ensure_ascii=False)
    assert word in text and "잠겨" in text, text
    assert not any(b.get("type") == "actions" for b in ups[0].get("blocks") or [])  # the button is gone
    return res


def leaks(texts, values) -> int:
    return sum(t.count(v) for t in texts for v in values if v)


def home_files_text(root: Path) -> list:
    out = []
    for p in root.rglob("*"):
        if p.is_file():
            try:
                out.append(p.read_bytes().decode("utf-8", "replace"))
            except OSError:
                pass
    return out


def audit_lines(root: Path) -> list:
    return [line for p in root.rglob("secure-input.jsonl") for line in p.read_text().splitlines()]


# --- 1. Bitwarden -----------------------------------------------------------------------------------------------

def bw_body(stores=("bitwarden",)):
    return {"kind": "login", "target_profile": "default", "identifier_type": "email", "identifier": USER,
            "password": PASSWORD, "otp_secret": OTP, "stores": list(stores)}


def test_bitwarden_locked_after_the_link_ends_the_request_at_the_submit(env, tmp_path, monkeypatch, core_session,  # noqa: F811
                                                                        hermes_root, caplog):
    caplog.set_level(logging.DEBUG)
    world = BwWorld(tmp_path, monkeypatch)
    core_session()
    svc = env()
    t, box = run_bg(svc.tool_request, login_args(origin=ORIGIN, stores=[{"store": "hermes_vault"},
                                                                          {"store": "bitwarden"}]))
    h = live_handle(svc)
    locked = json.loads(vault_tools.tool_lock(svc, {"target": "bitwarden"}))
    assert locked["status"] == "locked" and locked["state_after"] == "locked"
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    r, returned_s = submit_and_wait(t, c, bw_body())
    res = assert_ended_at_once(svc, t, box, c, r, returned_s, "bitwarden_locked", "bitwarden", bw_body())
    assert [c_["argv"][0] for c_ in world.fake.calls() if c_["argv"][0] in ("create", "edit")] == []
    assert world.fake.items() == []
    lines = audit_lines(hermes_root)
    ends = [json.loads(x) for x in lines if json.loads(x).get("event") == "failed"]
    assert ends and ends[-1]["detail"]["reason"] == "bitwarden_locked" and "final" not in ends[-1]["detail"]
    sent = [box["r"], json.dumps(svc.fake_slack.calls, ensure_ascii=False), caplog.text, *lines,
            *home_files_text(hermes_root)]
    assert leaks(sent, (PASSWORD, OTP, SESSION)) == 0
    assert world.leaks_in_args() == 0
    print(f"MEASURE bitwarden failed_submit_to_tool_return_s={returned_s:.3f} reason={res['reason']}")


def test_a_store_side_word_that_is_not_a_lock_keeps_the_request_open(env, tmp_path, monkeypatch, core_session,  # noqa: F811
                                                                     hermes_root):
    world = BwWorld(tmp_path, monkeypatch)
    core_session()
    svc = env()
    t, box = run_bg(svc.tool_request, login_args(origin=ORIGIN, stores=[{"store": "hermes_vault"},
                                                                          {"store": "bitwarden"}]))
    h = live_handle(svc)
    world.fake.bin.unlink()  # bw is gone after the link was made: bw_not_found
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    r = c.submit(bw_body())
    assert r.status_code == 422, r.text
    assert r.json()["error_code"] in ("store_unavailable", "storage_failed"), r.text
    assert "bw_not_found" in r.text
    t.join(1.0)
    assert t.is_alive()  # the request stays open: the user can turn Bitwarden off and send to the Hermes vault
    ups = updates(svc)
    assert ups and any(b.get("type") == "actions" for b in ups[-1]["blocks"])  # the button stays
    r2 = c.submit(bw_body(stores=("hermes_vault",)))
    assert r2.status_code == 200, r2.text
    t.join(30)
    res = json.loads(box["r"])
    assert res["status"] == "saved"
    assert [a["stores"] for a in res["attempts"]] == [[{"store": "bitwarden", "error": "bw_not_found"}]]
    assert world.fake.items() == []


# --- 2. the profile keychain --------------------------------------------------------------------------------------

def _search_list() -> bytes:
    return subprocess.run([SECURITY, "list-keychains", "-d", "user"], capture_output=True, timeout=10).stdout


@pytest.fixture
def changed_keychain(hermes_root, child_keychain_dir, monkeypatch):
    """A ``hermes-browser-credentials-test-*`` file in the temporary keychain folder whose password is no longer the
    profile name (the plugin cannot open it by itself), open; deleted at the end."""
    before = _search_list()
    profile = f"browser-credentials-test-{uuid.uuid4().hex[:8]}"
    home = hermes_root / "profiles" / profile
    home.mkdir(parents=True)
    kw = {"security_path": SECURITY, "keychain_dir": str(child_keychain_dir)}
    path = kf.path_for(profile, keychain_dir=str(child_keychain_dir))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", SECURITY)
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", kf.framework_lock_state)
    try:
        assert kf.ensure(profile, home, 300, create=True, **kw)["ok"] is True
        assert kf.set_password(profile, home, profile, KC_NEW, lock_after_seconds=300, **kw)["ok"] is True
        assert kf.framework_lock_state(str(path)) == "unlocked"
        yield profile, path
    finally:
        if path.exists():
            subprocess.run([SECURITY, "delete-keychain", str(path)], capture_output=True, timeout=10)
        assert not path.exists()
        assert _search_list() == before


@on_mac
def test_profile_keychain_locked_after_the_link_ends_the_request_at_the_submit(env, changed_keychain,  # noqa: F811
                                                                               hermes_root, caplog):
    caplog.set_level(logging.DEBUG)
    profile, path = changed_keychain
    svc = env(profile=profile)
    t, box = run_bg(svc.tool_request, {"kind": "api_key", "purpose": "시험용 키", "label": "browser-credentials-test-key",
                                       "env_var": "EXAMPLE_TEST_API_KEY",
                                       "keychain_item": "browser-credentials-test-key",
                                       "stores": [{"store": "env"}, {"store": "keychain"}]})
    h = live_handle(svc)
    locked = json.loads(vault_tools.tool_lock(svc, {"target": "keychain"}))
    assert locked["status"] == "locked" and locked["state_after"] == "locked", locked
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    body = {"kind": "api_key", "target_profile": profile, "value": KC_VALUE, "stores": ["keychain"]}
    r, returned_s = submit_and_wait(t, c, body)
    res = assert_ended_at_once(svc, t, box, c, r, returned_s, "keychain_locked", "keychain", body)
    assert kf.framework_lock_state(str(path)) == "locked"
    assert not (hermes_root / "profiles" / profile / ".env").exists()  # the env row was off: nothing written
    sent = [box["r"], json.dumps(svc.fake_slack.calls, ensure_ascii=False), caplog.text,
            *audit_lines(hermes_root), *home_files_text(hermes_root)]
    assert leaks(sent, (KC_VALUE, KC_NEW)) == 0
    print(f"MEASURE keychain failed_submit_to_tool_return_s={returned_s:.3f} reason={res['reason']}")


# --- 3. the Aside vault -----------------------------------------------------------------------------------------

@pytest.fixture
def fake_aside(tmp_path, monkeypatch):
    f = make_fake_aside(tmp_path / "aside")
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    f.add_profile(0, profile_id="example-profile-id-0", profile_path="Default", label="example-profile-a",
                  vault=PWM_A, email="vault-a@example.invalid", sync=False, password="browser-credentials-test-aside")
    return f


def test_aside_vault_locked_after_the_link_ends_the_request_at_the_submit(env, fake_aside, hermes_root,  # noqa: F811
                                                                          canary, caplog):
    import hashlib

    caplog.set_level(logging.DEBUG)
    vault_id = hashlib.sha256(PWM_A.encode()).hexdigest()[:8]
    svc = env()
    t, box = run_bg(svc.tool_request, login_args(origin=ORIGIN, stores=[{"store": "hermes_vault"},
                                                                          {"store": "aside_vault"}],
                                                 aside_vault=vault_id))
    h = live_handle(svc)
    fake_aside.set_locked(PWM_A, True)  # locked after the link was made
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    body = {"kind": "login", "target_profile": "default", "identifier_type": "email", "identifier": USER,
            "password": canary, "otp_secret": "", "stores": ["aside_vault"], "aside_vault": vault_id}
    r, returned_s = submit_and_wait(t, c, body)
    res = assert_ended_at_once(svc, t, box, c, r, returned_s, "vault_locked", "aside", body)
    sent = [box["r"], json.dumps(svc.fake_slack.calls, ensure_ascii=False), caplog.text,
            *audit_lines(hermes_root), *home_files_text(hermes_root)]
    assert leaks(sent, (canary,)) == 0
    print(f"MEASURE aside failed_submit_to_tool_return_s={returned_s:.3f} reason={res['reason']}")


# --- the rule itself ----------------------------------------------------------------------------------------------

def test_lock_words_are_the_three_lock_words():
    assert attempts_mod.LOCK_WORDS == frozenset(("bitwarden_locked", "keychain_locked", "vault_locked"))
    assert attempts_mod.LOCK_WORDS <= attempts_mod.STORE_SIDE_WORDS


ROWS = [{"store": "hermes_vault"}, {"store": "bitwarden"}]


@pytest.mark.parametrize("word", ["bitwarden_locked", "keychain_locked", "vault_locked"])
def test_a_lock_word_ends_the_request_even_with_another_usable_row(word):
    failed = [{"store": "bitwarden", "error": word}]
    assert attempts_mod.ends_request(failed, ROWS, {"hermes_vault": True, "bitwarden": True}) == word


def test_the_end_reason_is_the_first_lock_word_among_the_failed_rows():
    failed = [{"store": "aside_vault", "error": "aside_not_running"}, {"store": "bitwarden", "error": "bitwarden_locked"}]
    rows = [{"store": "hermes_vault"}, {"store": "aside_vault"}, {"store": "bitwarden"}]
    assert attempts_mod.ends_request(failed, rows, {"hermes_vault": True}) == "bitwarden_locked"


def test_a_lock_word_with_a_row_that_is_not_store_side_stays_open():
    failed = [{"store": "aside_vault", "error": "busy"}, {"store": "bitwarden", "error": "bitwarden_locked"}]
    assert attempts_mod.ends_request(failed, ROWS, {"hermes_vault": True}) is None


def _end_paragraph() -> str:
    doc = (Path(__file__).resolve().parent.parent / "docs" / "protocol.md").read_text()
    start = doc.index("**끝낼지 열어 둘지")
    return doc[start:doc.index("- (ㄱ)", start)]


def test_the_doc_paragraph_names_every_store_side_word_and_the_lock_rule():
    text = _end_paragraph()
    words = set(re.findall(r"`([a-z_]+)`", text.split("저장 위치 쪽 낱말은", 1)[1].split("(`attempts.STORE_SIDE_WORDS`)")[0]))
    assert words == set(attempts_mod.STORE_SIDE_WORDS)
    lock = text.split("잠김 낱말은", 1)[1].split("(`attempts.LOCK_WORDS`)")[0]
    assert set(re.findall(r"`([a-z_]+)`", lock)) == set(attempts_mod.LOCK_WORDS)
    assert "쓸 수 있는 다른 줄이 있어도" in text and "첫 잠김 낱말" in text


def test_store_side_words_without_a_lock_keep_the_old_rule():
    failed = [{"store": "bitwarden", "error": "bw_not_found"}]
    assert attempts_mod.ends_request(failed, ROWS, {"hermes_vault": True, "bitwarden": True}) is None
    assert attempts_mod.ends_request(failed, ROWS, {"hermes_vault": False, "bitwarden": True}) == "bw_not_found"
