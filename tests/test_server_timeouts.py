"""The server applies the request's own time limits from its config's ``ttls`` (card 5.2-5, 5.3)."""

import os

import pytest
from starlette.testclient import TestClient

from helpers.browser_client import BrowserClient
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec
from test_lifecycle import FakeClock

PORT = 45679
HOST = "box.tailnet.ts.net"


class Harness:
    def __init__(self, spec, static_dir, ttls):
        self.clock = FakeClock()
        self.token = "T" + os.urandom(24).hex()
        self.ctx = ServerContext(spec, token=self.token, request_id=os.urandom(16).hex(), static_dir=static_dir,
                                 public_host=HOST, port=PORT, clock=self.clock, ttls=ttls)
        self.http = TestClient(create_app(self.ctx), base_url=f"http://127.0.0.1:{PORT}")
        self.client = BrowserClient(f"http://127.0.0.1:{PORT}/{self.token}/", client=self.http)


@pytest.fixture
def make(spec_dict, static_dir):
    return lambda ttls=None: Harness(RequestSpec.from_dict(spec_dict()), static_dir, ttls)


def test_open_setting_20s_opens_at_20_and_expires_after(make):
    h = make({"open": 20, "submit": 300})
    h.clock.advance(20)
    assert h.client.open().status_code == 200
    h2 = make({"open": 20, "submit": 300})
    h2.clock.advance(20.5)
    r = h2.client.open()
    assert r.status_code == 410 and r.json()["error_code"] == "expired"


def test_submit_setting_90s_reaches_the_page_and_the_window(make, canary):
    h = make({"open": 60, "submit": 90})
    r = h.client.open()
    assert r.json()["submit_deadline_s"] == 90
    h.clock.advance(90)
    assert h.client.submit({"kind": "api_key", "target_profile": "default", "value": canary}).status_code == 200
    h2 = make({"open": 60, "submit": 90})
    h2.client.open()
    h2.clock.advance(90.5)
    r = h2.client.submit({"kind": "api_key", "target_profile": "default", "value": canary})
    assert r.status_code == 410 and r.json()["error_code"] == "deadline_passed"


def test_expired_body_carries_the_open_deadline(make):
    h = make({"open": 45, "submit": 300})
    h.clock.advance(46)
    body = h.client.open().json()
    assert body["error_code"] == "expired" and body["open_deadline_s"] == 45
    assert set(body) == {"ok", "error_code", "message", "open_deadline_s"}


def test_expired_body_default_open_deadline(make):
    h = make()
    h.clock.advance(61)
    assert h.client.open().json()["open_deadline_s"] == 60


def test_other_error_bodies_unchanged(make):
    h = make({"open": 45, "submit": 300})
    h.client.open()
    body = h.client.post("api/open", {}).json()
    assert body["error_code"] == "already_opened" and set(body) == {"ok", "error_code", "message"}


def test_ttls_above_the_maximum_are_cut_to_it(make):
    h = make({"open": 10000, "submit": 10000})
    assert (h.ctx.lc.open_ttl, h.ctx.lc.submit_ttl) == (600, 3600)


@pytest.mark.parametrize("bad", [0, -5, True, False, "30", None, [1]])
def test_bad_ttls_use_the_defaults(make, bad):
    h = make({"open": bad, "submit": bad})
    assert (h.ctx.lc.open_ttl, h.ctx.lc.submit_ttl) == (60, 300)


def test_short_test_ttls_still_allowed(make):
    h = make({"open": 1, "submit": 2})
    assert (h.ctx.lc.open_ttl, h.ctx.lc.submit_ttl) == (1, 2)
