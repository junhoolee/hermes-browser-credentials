"""start_request with the request's time limits and the Funnel mode (real child server, fake ``tailscale``)."""

import json
import logging
import os
import time
from pathlib import Path

import pytest

from conftest import FAKE_DNS
from helpers.browser_client import BrowserClient
from helpers.fake_tailscale import FakeTailscale
from browser_credentials.launcher import StartError, new_token, start_request, sweep_stale
from browser_credentials.serve import ServeManager
from browser_credentials.spec import RequestSpec
from browser_credentials.timeouts import Timeouts


def active_records(root: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(root.rglob("secure-input/active/*.json"))]


@pytest.fixture
def launcher(spec_dict, static_dir, tmp_path):
    handles = []

    def _start(ts, **kw):
        spec = RequestSpec.from_dict(spec_dict())
        h = start_request(spec, static_dir=static_dir, serve=ServeManager(bin=str(ts.bin)), **kw)
        handles.append(h)
        return h

    yield _start
    for h in handles:
        h.cancel(grace=1.0)


def token_of(h) -> str:
    return h.url.rstrip("/").rsplit("/", 1)[1]


# -- time limits ----------------------------------------------------------------------------------

def test_default_limits_reach_the_handle_the_record_and_the_page(launcher, fake_tailscale, hermes_root):
    h = launcher(fake_tailscale)
    assert (h.open_s, h.submit_s, h.funnel) == (60, 300, False)
    rec = active_records(hermes_root)[0]
    assert rec["stale_after_s"] == 60 + 300 + 120 and rec["funnel"] is False
    assert BrowserClient(h.local_url).open().json()["submit_deadline_s"] == 300


def test_set_limits_reach_the_handle_the_record_and_the_page(launcher, fake_tailscale, hermes_root):
    h = launcher(fake_tailscale, timeouts=Timeouts(open_s=90, submit_s=600))
    assert (h.open_s, h.submit_s) == (90, 600)
    assert active_records(hermes_root)[0]["stale_after_s"] == 90 + 600 + 120
    assert BrowserClient(h.local_url).open().json()["submit_deadline_s"] == 600


def test_test_ttls_override_only_their_keys(launcher, fake_tailscale):
    h = launcher(fake_tailscale, timeouts=Timeouts(open_s=90, submit_s=600), _test_ttls={"open": 1})
    assert (h.open_s, h.submit_s) == (1, 600)
    assert h.wait(timeout=15).status == "expired"


# -- Funnel ---------------------------------------------------------------------------------------

def test_funnel_off_calls_exactly_todays_commands(launcher, fake_tailscale):
    h = launcher(fake_tailscale)
    tok = token_of(h)
    h.cancel()
    port = h.port
    adds_and_offs = [c for c in fake_tailscale.calls() if "--set-path" in c]
    assert adds_and_offs[0] == ["serve", "--bg", "--https=10000", "--set-path", f"/{tok}",
                                f"http://127.0.0.1:{port}/{tok}"]
    assert set(map(tuple, adds_and_offs[1:])) == {("serve", "--https=10000", "--set-path", f"/{tok}", "off")}
    assert all(c[0] != "funnel" for c in fake_tailscale.calls())


def test_funnel_on_adds_with_funnel_and_removes_with_serve_off(launcher, fake_tailscale, hermes_root):
    h = launcher(fake_tailscale, funnel=True)
    tok = token_of(h)
    assert h.funnel is True and active_records(hermes_root)[0]["funnel"] is True
    assert fake_tailscale.add_calls(tok) == [["funnel", "--bg", "--https=10000", "--set-path", f"/{tok}",
                                              f"http://127.0.0.1:{h.port}/{tok}"]]
    assert fake_tailscale.serve_config()["AllowFunnel"] == {"10000": True}
    h.cancel()
    assert fake_tailscale.off_calls(tok)
    assert fake_tailscale.serve_config() == {"Web": {}, "AllowFunnel": {}}
    assert not [c for c in fake_tailscale.calls() if c[0] == "funnel" and c[-1] == "off"]


def test_funnel_without_permission_starts_nothing(launcher, tmp_path, hermes_root):
    ts = FakeTailscale(tmp_path / "ts-nocaps", dns_name=FAKE_DNS, funnel_mode="no_caps")
    with pytest.raises(StartError) as ei:
        launcher(ts, funnel=True)
    assert ei.value.code == "funnel_not_allowed"
    assert active_records(hermes_root) == []
    assert not [c for c in ts.calls() if "--set-path" in c]  # no path was ever added, not even with serve


def test_funnel_refused_by_the_cli_is_reported_and_cleaned(launcher, tmp_path, hermes_root):
    ts = FakeTailscale(tmp_path / "ts-refuse", dns_name=FAKE_DNS, funnel_mode="refuse")
    with pytest.raises(StartError) as ei:
        launcher(ts, funnel=True)
    assert ei.value.code == "funnel_not_allowed"
    assert active_records(hermes_root) == []
    assert not [c for c in ts.calls() if c[0] == "serve" and "--set-path" in c and c[-1] != "off"]


def test_funnel_and_serve_requests_never_share_port_443(launcher, fake_tailscale, hermes_root):
    a = launcher(fake_tailscale, funnel=True)
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale)  # a serve add would make the funnel request's port tailnet-only
    assert ei.value.code == "funnel_mode_conflict"
    a.cancel()
    b = launcher(fake_tailscale)
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, funnel=True)  # a funnel add would put the serve request on the internet
    assert ei.value.code == "funnel_mode_conflict"
    b.cancel()


def test_concurrent_funnel_requests_clean_up_in_order(launcher, fake_tailscale):
    """Two Funnel requests share port 443: the first one ending leaves the port public for the second; the last
    one ending leaves nothing. A Funnel flag this plugin did not set (port 8443) is never touched."""
    other = {"Web": {"8443": {"/": "http://127.0.0.1:3101"}}, "AllowFunnel": {"8443": True}}
    fake_tailscale.seed(other)
    a = launcher(fake_tailscale, funnel=True)
    b = launcher(fake_tailscale, funnel=True)
    assert set(fake_tailscale.serve_config()["Web"]["10000"]) == {f"/{token_of(a)}", f"/{token_of(b)}"}
    a.cancel()
    cfg = fake_tailscale.serve_config()
    assert set(cfg["Web"]["10000"]) == {f"/{token_of(b)}"} and cfg["AllowFunnel"] == {"10000": True, "8443": True}
    b.cancel()
    assert fake_tailscale.serve_config() == other
    assert all("--https=8443" not in c for c in fake_tailscale.calls())


# -- Funnel and Serve paths this plugin did not make (review round 1) ------------------------------

FUNNEL_LEFT_LOG = ("browser-credentials: port 10000 still has Tailscale Funnel on after the last request (another Serve path "
                   "was added to it); that path is open to the internet")


def test_funnel_refuses_a_port_443_with_a_foreign_serve_path(launcher, fake_tailscale, hermes_root):
    seeded = {"Web": {"10000": {"/app": "http://127.0.0.1:3000"}}, "AllowFunnel": {}}
    fake_tailscale.seed(seeded)
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, funnel=True)
    assert ei.value.code == "funnel_port_in_use"
    assert not [c for c in fake_tailscale.calls() if "--set-path" in c]  # no tailscale setting was changed
    assert fake_tailscale.serve_config() == seeded
    assert active_records(hermes_root) == []


def test_funnel_passes_when_port_443_has_only_other_funnel_requests(launcher, fake_tailscale):
    a = launcher(fake_tailscale, funnel=True)
    b = launcher(fake_tailscale, funnel=True)  # a's path on 443 belongs to a live browser-credentials request
    assert set(fake_tailscale.serve_config()["Web"]["10000"]) == {f"/{token_of(a)}", f"/{token_of(b)}"}


def test_funnel_passes_when_only_other_ports_have_paths(launcher, fake_tailscale):
    fake_tailscale.seed({"Web": {"8443": {"/": "http://127.0.0.1:3101"}, "9443": {"/": "http://127.0.0.1:9119"}},
                         "AllowFunnel": {"8443": True}})
    h = launcher(fake_tailscale, funnel=True)
    assert fake_tailscale.add_calls(token_of(h))


@pytest.mark.parametrize("mode", ["exit_1", "not_json"])
def test_funnel_with_an_unreadable_serve_status_starts_nothing(launcher, tmp_path, hermes_root, mode):
    ts = FakeTailscale(tmp_path / f"ts-{mode}", dns_name=FAKE_DNS, serve_status_mode=mode)
    with pytest.raises(StartError) as ei:
        launcher(ts, funnel=True)
    assert ei.value.code is None
    assert not [c for c in ts.calls() if "--set-path" in c]
    assert active_records(hermes_root) == []


def test_serve_mode_reads_serve_status_once_before_adding(launcher, fake_tailscale):
    """0.6.0: a Serve request also reads ``serve status --json`` once, before its path is added (the port may be
    taken, docs/protocol.md 7); it still never reads it after the request (no Funnel left-on check)."""
    h = launcher(fake_tailscale)
    h.cancel()
    calls = fake_tailscale.calls()
    reads = [i for i, c in enumerate(calls) if c[:3] == ["serve", "status", "--json"]]
    add = next(i for i, c in enumerate(calls) if "--set-path" in c)
    assert len(reads) == 1 and reads[0] < add
    assert h.funnel_left_on is False


def test_funnel_left_on_by_a_path_added_during_the_request_is_reported(launcher, fake_tailscale, caplog):
    h = launcher(fake_tailscale, funnel=True)
    cfg = fake_tailscale.serve_config()
    cfg["Web"]["10000"]["/app"] = "http://127.0.0.1:3000"  # someone adds a Serve path while the request runs
    fake_tailscale.seed(cfg)
    with caplog.at_level(logging.WARNING, logger="browser_credentials.launcher"):
        h.cancel()
    assert h.funnel_left_on is True
    assert [r.getMessage() for r in caplog.records].count(FUNNEL_LEFT_LOG) == 1
    assert not [c for c in fake_tailscale.calls() if c[0] == "funnel" and c[-1] == "off"]  # nothing switched off
    assert fake_tailscale.serve_config()["AllowFunnel"] == {"10000": True}


def test_funnel_gone_after_the_last_request_reports_nothing(launcher, fake_tailscale, caplog):
    h = launcher(fake_tailscale, funnel=True)
    with caplog.at_level(logging.WARNING, logger="browser_credentials.launcher"):
        h.cancel()
    assert h.funnel_left_on is False
    assert FUNNEL_LEFT_LOG not in caplog.text


def test_funnel_left_on_is_checked_only_after_the_last_funnel_request(launcher, fake_tailscale, caplog):
    a = launcher(fake_tailscale, funnel=True)
    b = launcher(fake_tailscale, funnel=True)
    with caplog.at_level(logging.WARNING, logger="browser_credentials.launcher"):
        a.cancel()  # b still holds port 443 open: Funnel staying on is expected
    assert a.funnel_left_on is False and FUNNEL_LEFT_LOG not in caplog.text
    b.cancel()
    assert b.funnel_left_on is False


# -- sweeping -------------------------------------------------------------------------------------

def _record(d: Path, name: str, age_s: float, **extra) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.json"
    p.write_text(json.dumps({"token": new_token(), "pid": os.getpid(), "port": 1, "request_id": name,
                             "created_at": time.time() - age_s, **extra}))
    return p


def test_sweep_uses_each_records_own_stale_limit(hermes_root, fake_tailscale):
    d = hermes_root / "profiles" / "worker" / "secure-input" / "active"
    long_one = _record(d, "long", 600, stale_after_s=810)  # a request made with open 90, submit 600
    old_style = _record(d, "old", 500)  # written before stale_after_s existed: 480 s
    too_long = _record(d, "huge", 4400, stale_after_s=999999)  # cut to 600 + 3600 + 120
    n = sweep_stale(str(hermes_root), serve=ServeManager(bin=str(fake_tailscale.bin)))
    assert n == 2 and long_one.exists() and not old_style.exists() and not too_long.exists()
