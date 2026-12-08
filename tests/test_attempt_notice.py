"""A failed submit reaches Slack and the agent at once (docs/protocol.md 6.3, 11; requirement 7-7 to 7-10).

Real ``start_request`` + real server and storage processes + the fake ``tailscale`` + the fake Aside
(tests/helpers/fake_aside.py) + a fake Slack Web API that records every payload. Every value is a fake made per test.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time

import pytest

from helpers.browser_client import BrowserClient
from helpers.fake_aside import make_fake_aside
from browser_credentials.notify import SlackNotifier, SlackTarget, TextNotifier
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.serve import ServeManager
from test_plugin import FakeCtx, FakeSlack, live_handle, run_bg


def make_plugin(hermes_root, static_dir, ts, settings=None):
    """A plugin with fixed ``settings``, a fake Slack thread (``svc.fake_slack_calls()``) and the fake tailscale."""
    values = dict(settings or {})
    slack = FakeSlack()
    svc = BrowserCredentials(
        FakeCtx(), notifier_factory=lambda c: SlackNotifier(SlackTarget("C1", "1795.1", slack),
                                                            TextNotifier(c.post_message)),
        hermes_root=lambda: str(hermes_root), settings=lambda key, default: values.get(key, default),
        start_kwargs={"static_dir": static_dir, "serve": ServeManager(bin=str(ts.bin))})
    svc.fake_slack_calls = lambda: list(slack.calls)
    return svc

PWM_A = "example-pwm-account-a-0001"
PWM_B = "example-pwm-account-b-0002"
ID_A = hashlib.sha256(PWM_A.encode()).hexdigest()[:8]
ID_B = hashlib.sha256(PWM_B.encode()).hexdigest()[:8]
ORIGIN = "https://admin.example.invalid"
LOGIN = {"kind": "login", "purpose": "관리 화면 로그인", "label": "admin", "origin": ORIGIN}
NOTICE_LIMIT_S = 5.0


@pytest.fixture
def fake_aside(tmp_path, monkeypatch):
    f = make_fake_aside(tmp_path / "aside")
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    f.add_profile(0, profile_id="example-profile-id-0", profile_path="Default", label="example-profile-a",
                  vault=PWM_A, email="vault-a@example.invalid", sync=False, password="example-aside-pw-a")
    return f


def login_plain(password, *, stores=("aside_vault",), vault=ID_A):
    d = {"kind": "login", "target_profile": "default", "identifier_type": "email",
         "identifier": "user-" + secrets.token_hex(3) + "@example.invalid", "password": password,
         "otp_secret": "", "stores": list(stores)}
    if "aside_vault" in stores:
        d["aside_vault"] = vault
    return d


def test_aside_only_request_ends_at_once_when_the_vault_locked_before_the_save(hermes_root, static_dir,
                                                                               fake_tailscale, fake_aside, canary):
    svc = make_plugin(hermes_root, static_dir, fake_tailscale, {"enabled_stores": ["aside_vault"]})
    t, box = run_bg(svc.tool_request, dict(LOGIN))
    h = live_handle(svc)
    fake_aside.set_locked(PWM_A, True)  # locked after the link was made
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    r = c.submit(login_plain(canary))
    failed_at = time.monotonic()
    assert r.status_code == 422, r.text
    t.join(NOTICE_LIMIT_S)
    returned_s = time.monotonic() - failed_at
    assert not t.is_alive(), "the tool call did not come back within 5 s of the failed save"
    res = json.loads(box["r"])
    assert res["status"] == "failed" and res["reason"] == "vault_locked"
    assert "`browser_credentials_unlock`" in res["note"]  # what to do next (7-8)
    assert returned_s < NOTICE_LIMIT_S
    assert slack_updates(svc), "the link message was not changed"  # finish() edits it before the tool returns
    print(f"MEASURE failed_save_to_tool_return_s={returned_s:.3f} (link message edited before the return)")


def slack_updates(svc):
    return [kw for method, kw in svc.fake_slack_calls() if method == "chat_update"]


def wait_for(cond, limit=NOTICE_LIMIT_S):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        got = cond()
        if got:
            return got
        time.sleep(0.05)
    return cond()


def test_a_store_that_cannot_be_used_keeps_the_page_open_and_marks_the_link_message(hermes_root, static_dir,
                                                                                    fake_tailscale, fake_aside,
                                                                                    canary):
    svc = make_plugin(hermes_root, static_dir, fake_tailscale)
    t, box = run_bg(svc.tool_request, dict(LOGIN, stores=[{"store": "hermes_vault"}, {"store": "aside_vault"}],
                                           aside_vault=ID_A))
    h = live_handle(svc)
    fake_aside.set_running(False)  # the Aside app went away after the link was made
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    r = c.submit(login_plain(canary, stores=("hermes_vault", "aside_vault")))
    assert r.status_code == 422 and r.json()["error_code"] == "store_unavailable", r.text
    failed_at = time.monotonic()
    updates = wait_for(lambda: slack_updates(svc))
    print(f"MEASURE failed_submit_to_link_update_s={time.monotonic() - failed_at:.3f}")
    assert updates, "the link message was not changed within 5 s of the failed submit"
    blocks = updates[-1]["blocks"]
    assert any(b["type"] == "actions" for b in blocks)  # the page is still open: the button stays
    assert "aside_not_running" in json.dumps(blocks, ensure_ascii=False)
    assert t.is_alive()  # the request stays open: the user can turn the Aside vault off and send again
    r2 = c.submit(login_plain(canary, stores=("hermes_vault",)))
    assert r2.status_code == 200, r2.text
    t.join(30)
    res = json.loads(box["r"])
    assert res["status"] == "saved"
    sent = json.dumps([svc.fake_slack_calls(), box["r"]], ensure_ascii=False)
    assert canary not in sent
