"""The setting ``https_port``: the Tailscale HTTPS port the link opens on (default 10000), read per request."""

import json
import logging
import threading
import time

import pytest

from conftest import FAKE_DNS
from helpers.fake_tailscale import FakeTailscale
from browser_credentials import timeouts as timeouts_mod
from browser_credentials.launcher import Outcome, StartError, new_token, start_request, sweep_stale
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.serve import ServeManager
from browser_credentials.spec import RequestSpec

ARGS = {"kind": "api_key", "purpose": "검색 도구 키 등록", "label": "Exa 키", "env_var": "EXA_API_KEY"}


@pytest.fixture(autouse=True)
def _fresh_warnings():
    timeouts_mod._reset_warnings()
    yield
    timeouts_mod._reset_warnings()


@pytest.fixture
def launcher(spec_dict, static_dir):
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


def set_path_calls(ts) -> list:
    return [c for c in ts.calls() if "--set-path" in c]


# -- 1. the setting -------------------------------------------------------------------------------

def test_unset_https_port_is_10000_without_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts_mod.parse_https_port(None) == 10000
    assert caplog.records == []


@pytest.mark.parametrize("value", [1, 443, 8444, 10000, 65535])
def test_an_integer_from_1_to_65535_is_used(value, caplog):
    with caplog.at_level(logging.WARNING):
        assert timeouts_mod.parse_https_port(value) == value
    assert caplog.records == []


@pytest.mark.parametrize("value", [0, 70000, -1, "abc", "8444", True, False, 8444.0, [443]])
def test_a_refused_https_port_is_10000_with_one_warning_naming_the_setting(value, caplog):
    with caplog.at_level(logging.WARNING, logger="browser_credentials.timeouts"):
        assert timeouts_mod.parse_https_port(value) == 10000
        assert timeouts_mod.parse_https_port(value) == 10000
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1 and "https_port" in lines[0]
    if isinstance(value, str):
        assert value not in lines[0]


def test_no_setting_adds_and_removes_on_port_10000(launcher, fake_tailscale):
    h = launcher(fake_tailscale)
    tok = token_of(h)
    h.cancel()
    calls = set_path_calls(fake_tailscale)
    assert calls[0] == ["serve", "--bg", "--https=10000", "--set-path", f"/{tok}", f"http://127.0.0.1:{h.port}/{tok}"]
    assert {tuple(c) for c in calls[1:]} == {("serve", "--https=10000", "--set-path", f"/{tok}", "off")}
    assert h.https_port == 10000


@pytest.mark.parametrize("port", [8444, 443])
def test_a_set_port_adds_and_removes_on_that_port(launcher, fake_tailscale, port):
    h = launcher(fake_tailscale, https_port=port)
    tok = token_of(h)
    h.cancel()
    calls = set_path_calls(fake_tailscale)
    assert calls[0][:3] == ["serve", "--bg", f"--https={port}"]
    assert {tuple(c) for c in calls[1:]} == {("serve", f"--https={port}", "--set-path", f"/{tok}", "off")}
    assert all(f"--https={port}" in c for c in calls)


class _Handle:
    def __init__(self, spec, kw):
        self.spec, self.kw = spec, kw
        t = kw.get("timeouts") or timeouts_mod.Timeouts()
        self.open_s, self.submit_s, self.funnel = t.open_s, t.submit_s, kw.get("funnel") is True
        self.https_port = kw.get("https_port")
        self.request_id = "r" * 32
        self.url = "https://example.invalid/x/"

    def wait(self, timeout=None, heartbeat=None):
        return Outcome(status="expired", meta={"reason": "open_window_passed"})

    def cancel(self, *a, **kw):
        return Outcome(status="cancelled", meta={"reason": "parent_gone"})


class _Notifier:
    def __init__(self):
        self.cards = []

    def post_link(self, card):
        self.cards.append(card)
        return "ref"

    def update(self, ref, text):
        pass


class _Ctx:
    plugin_id = "browser-credentials"
    profile_name = "default"


def _plugin(hermes_root, monkeypatch, settings, start):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")
    note = _Notifier()
    return BrowserCredentials(_Ctx(), start=start, notifier_factory=lambda c: note, hermes_root=lambda: str(hermes_root),
                       interrupted=lambda: False, settings=lambda key, default: settings.get(key, default),
                       tool_deadline=lambda: None, human_wait=lambda: None), note


def test_the_plugin_reads_https_port_for_each_request(hermes_root, monkeypatch):
    settings, made = {}, []

    def start(spec, **kw):
        made.append(_Handle(spec, kw))
        return made[-1]

    svc, _note = _plugin(hermes_root, monkeypatch, settings, start)
    svc.tool_request(dict(ARGS))
    settings["https_port"] = 8444  # no restart: the next request reads it
    svc.tool_request(dict(ARGS))
    settings["https_port"] = "abc"
    svc.tool_request(dict(ARGS))
    assert [h.kw["https_port"] for h in made] == [10000, 8444, 10000]


# -- 2. each request keeps the port it used --------------------------------------------------------

def active_records(root) -> list:
    return [json.loads(p.read_text()) for p in sorted(root.rglob("secure-input/active/*.json"))]


def _dead_record(root, name: str, **extra):
    d = root / "profiles" / "worker" / "secure-input" / "active"
    d.mkdir(parents=True, exist_ok=True)
    tok = new_token()
    (d / f"{name}.json").write_text(json.dumps({"token": tok, "pid": 999999999, "port": 1, "request_id": name,
                                                "created_at": time.time(), **extra}))
    return tok


def test_the_active_record_carries_the_requests_port(launcher, fake_tailscale, hermes_root):
    launcher(fake_tailscale, https_port=8444)
    assert active_records(hermes_root)[0]["https_port"] == 8444


def test_a_setting_changed_mid_request_leaves_no_path_behind(launcher, fake_tailscale):
    a = launcher(fake_tailscale)  # setting unset: 10000
    b = launcher(fake_tailscale, https_port=8444)  # the setting changed before b
    ta, tb = token_of(a), token_of(b)
    assert set(fake_tailscale.serve_config()["Web"]) == {"10000", "8444"}
    a.cancel()
    assert {tuple(c) for c in fake_tailscale.off_calls(ta)} == {("serve", "--https=10000", "--set-path", f"/{ta}", "off")}
    b.cancel()
    assert {tuple(c) for c in fake_tailscale.off_calls(tb)} == {("serve", "--https=8444", "--set-path", f"/{tb}", "off")}
    assert fake_tailscale.serve_config() == {"Web": {}, "AllowFunnel": {}}


def test_sweep_removes_each_stale_path_on_its_recorded_port(hermes_root, fake_tailscale):
    t8444 = _dead_record(hermes_root, "a", https_port=8444)
    t10000 = _dead_record(hermes_root, "b", https_port=10000)
    legacy = _dead_record(hermes_root, "c")  # written by 0.5.x, which always used 443
    assert sweep_stale(str(hermes_root), serve=ServeManager(bin=str(fake_tailscale.bin))) == 3
    assert fake_tailscale.off_calls(t8444) == [["serve", "--https=8444", "--set-path", f"/{t8444}", "off"]]
    assert fake_tailscale.off_calls(t10000) == [["serve", "--https=10000", "--set-path", f"/{t10000}", "off"]]
    assert fake_tailscale.off_calls(legacy) == [["serve", "--https=443", "--set-path", f"/{legacy}", "off"]]


def test_funnel_mode_conflict_is_checked_only_among_requests_on_the_same_port(launcher, fake_tailscale):
    a = launcher(fake_tailscale, funnel=True)  # Funnel on 10000
    b = launcher(fake_tailscale, https_port=8444)  # a Serve request on another port does not touch 10000
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale)  # Serve on 10000 would make a's link tailnet-only
    assert ei.value.code == "funnel_mode_conflict"
    assert fake_tailscale.serve_config()["AllowFunnel"] == {"10000": True}
    assert set(fake_tailscale.serve_config()["Web"]["8444"]) == {f"/{token_of(b)}"}
    a.cancel()
    b.cancel()


# -- 3. the Funnel checks use the set port ----------------------------------------------------------

class _CapsRunner:
    def __init__(self, ports: str):
        self.caps = {"funnel": None, "https": None, f"https://tailscale.com/cap/funnel-ports?ports={ports}": None}

    def __call__(self, argv):
        import subprocess
        return subprocess.CompletedProcess(argv, 0, json.dumps({"Self": {"DNSName": "box.", "CapMap": self.caps}}), "")


@pytest.mark.parametrize("port", [443, 8443, 10000])
def test_check_funnel_passes_for_a_listed_port(port):
    ServeManager(bin="/x/tailscale", runner=_CapsRunner("443,8443,10000")).check_funnel(port)


def test_check_funnel_refuses_an_unlisted_port_and_names_it():
    from browser_credentials.serve import FunnelNotAllowed
    with pytest.raises(FunnelNotAllowed) as ei:
        ServeManager(bin="/x/tailscale", runner=_CapsRunner("443,8443,10000")).check_funnel(8444)
    assert "8444" in str(ei.value)
    with pytest.raises(FunnelNotAllowed):
        ServeManager(bin="/x/tailscale", runner=_CapsRunner("443")).check_funnel(10000)


def test_funnel_on_an_unlisted_port_starts_nothing(launcher, fake_tailscale, hermes_root):
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, funnel=True, https_port=8444)  # the fake lists 443, 8443 and 10000
    assert ei.value.code == "funnel_not_allowed" and ei.value.port == 8444
    assert set_path_calls(fake_tailscale) == [] and active_records(hermes_root) == []


def test_funnel_port_in_use_looks_only_at_the_set_port(launcher, fake_tailscale):
    fake_tailscale.seed({"Web": {"443": {"/app": "http://127.0.0.1:3000"}}, "AllowFunnel": {}})
    h = launcher(fake_tailscale, funnel=True)  # a foreign path on 443 does not matter for 10000
    assert fake_tailscale.add_calls(token_of(h))
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, funnel=True, https_port=443)
    assert ei.value.code == "funnel_port_in_use" and ei.value.port == 443


def test_funnel_left_on_looks_only_at_the_requests_port(launcher, fake_tailscale, caplog):
    fake_tailscale.seed({"Web": {"8443": {"/": "http://127.0.0.1:3101"}}, "AllowFunnel": {"8443": True}})
    h = launcher(fake_tailscale, funnel=True)
    with caplog.at_level(logging.WARNING, logger="browser_credentials.launcher"):
        h.cancel()
    assert h.funnel_left_on is False  # port 8443's Funnel is someone else's and is not this request's port
    assert fake_tailscale.serve_config()["AllowFunnel"] == {"8443": True}


def test_funnel_left_on_log_names_the_requests_port(launcher, fake_tailscale, caplog):
    h = launcher(fake_tailscale, funnel=True, https_port=443)
    cfg = fake_tailscale.serve_config()
    cfg["Web"]["443"]["/app"] = "http://127.0.0.1:3000"
    fake_tailscale.seed(cfg)
    with caplog.at_level(logging.WARNING, logger="browser_credentials.launcher"):
        h.cancel()
    assert h.funnel_left_on is True
    assert any(r.getMessage().startswith("browser-credentials: port 443 still has Tailscale Funnel on")
               for r in caplog.records)


FUNNEL_PORTS_FACT = "Funnel은 보통 443, 8443, 10000번 포트만 열 수 있습니다"


@pytest.mark.parametrize("port", [8444, 10000])
def test_start_error_notes_name_the_port(port):
    from browser_credentials.plugin import _start_failure_text
    text = _start_failure_text(StartError("x", code="funnel_not_allowed", port=port))
    assert f"{port}번 포트" in text and FUNNEL_PORTS_FACT in text and "443번 포트" not in text.replace(
        FUNNEL_PORTS_FACT, "")
    text = _start_failure_text(StartError("x", code="funnel_port_in_use", port=port))
    assert f"이 기기의 {port}번 포트에" in text


def test_funnel_left_on_note_names_the_requests_port(hermes_root, monkeypatch):
    def start(spec, **kw):
        h = _Handle(spec, kw)
        h.funnel_left_on = True
        return h

    svc, _note = _plugin(hermes_root, monkeypatch, {"use_funnel": True, "https_port": 8443}, start)
    note = json.loads(svc.tool_request(dict(ARGS)))["note"]
    assert "이 기기의 8443번 포트에 다른 Tailscale Serve 경로가 남아 있어" in note


# -- 4. a port that something else already uses ------------------------------------------------------

def write_calls(ts) -> list:
    """Every tailscale command that would change the Serve configuration."""
    return [c for c in ts.calls() if c and c[0] in ("serve", "funnel") and c[1:3] != ["status", "--json"]
            and c[1:2] != ["status"]]


def test_serve_shares_a_port_with_foreign_https_paths_when_funnel_is_off(launcher, fake_tailscale):
    fake_tailscale.seed({"Web": {"10000": {"/app": "http://127.0.0.1:3000"}}, "AllowFunnel": {}})
    h = launcher(fake_tailscale)
    assert set(fake_tailscale.serve_config()["Web"]["10000"]) == {"/app", f"/{token_of(h)}"}
    h.cancel()
    assert fake_tailscale.serve_config() == {"Web": {"10000": {"/app": "http://127.0.0.1:3000"}}, "AllowFunnel": {}}


def test_funnel_refuses_a_port_with_foreign_https_paths(launcher, fake_tailscale):
    seeded = {"Web": {"10000": {"/app": "http://127.0.0.1:3000"}}, "AllowFunnel": {}}
    fake_tailscale.seed(seeded)
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, funnel=True)
    assert ei.value.code == "funnel_port_in_use"
    assert write_calls(fake_tailscale) == [] and fake_tailscale.serve_config() == seeded


def test_serve_refuses_a_port_whose_funnel_someone_else_switched_on(launcher, fake_tailscale, hermes_root):
    seeded = {"Web": {"8443": {"/": "http://127.0.0.1:3101"}}, "AllowFunnel": {"8443": True}}
    fake_tailscale.seed(seeded)
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, https_port=8443)  # a serve add would switch that Funnel off
    assert (ei.value.code, ei.value.port) == ("port_funnel_on", 8443)
    assert write_calls(fake_tailscale) == [] and fake_tailscale.serve_config() == seeded
    assert active_records(hermes_root) == []


@pytest.mark.parametrize("funnel", [False, True])
def test_a_port_used_by_a_tcp_forward_is_refused(launcher, fake_tailscale, hermes_root, funnel):
    seeded = {"Web": {}, "AllowFunnel": {}, "TCP": {"10000": {"TCPForward": "127.0.0.1:9"}}}
    fake_tailscale.seed(seeded)
    with pytest.raises(StartError) as ei:
        launcher(fake_tailscale, funnel=funnel)
    assert (ei.value.code, ei.value.port) == ("port_in_use", 10000)
    assert write_calls(fake_tailscale) == [] and fake_tailscale.serve_config() == seeded
    assert active_records(hermes_root) == []


def test_other_ports_in_use_do_not_matter(launcher, fake_tailscale):
    fake_tailscale.seed({"Web": {"8443": {"/": "http://127.0.0.1:3101"}, "9443": {"/": "http://127.0.0.1:9119"}},
                         "AllowFunnel": {"8443": True}, "TCP": {"10001": {"TCPForward": "127.0.0.1:9"}}})
    h = launcher(fake_tailscale)
    assert fake_tailscale.add_calls(token_of(h))
    assert all("--https=8443" not in c and "--https=9443" not in c for c in fake_tailscale.calls())


@pytest.mark.parametrize("mode", ["exit_1", "not_json"])
def test_serve_with_an_unreadable_serve_status_starts_nothing(launcher, tmp_path, hermes_root, mode):
    ts = FakeTailscale(tmp_path / f"ts-{mode}", dns_name=FAKE_DNS, serve_status_mode=mode)
    with pytest.raises(StartError) as ei:
        launcher(ts)
    assert ei.value.code is None
    assert write_calls(ts) == [] and active_records(hermes_root) == []


@pytest.mark.parametrize("code,reason", [("port_funnel_on", "Funnel"), ("port_in_use", "TCP")])
def test_the_new_refusals_have_a_korean_note_with_port_reason_and_setting(code, reason):
    from browser_credentials.plugin import START_ERROR_NOTES, _start_failure_text
    assert code in START_ERROR_NOTES
    text = _start_failure_text(StartError("x", code=code, port=8443))
    assert f"사유 {code}" in text and "8443번 포트" in text and reason in text and "https_port" in text
    assert "요청을 만들지 않았습니다" in text


# -- 5. the link address -------------------------------------------------------------------------------

@pytest.mark.parametrize("port,url", [(10000, "https://box.example.ts.net:10000/TOKEN123/"),
                                      (8444, "https://box.example.ts.net:8444/TOKEN123/"),
                                      (443, "https://box.example.ts.net/TOKEN123/")])
def test_link_url_has_the_port_except_443(port, url):
    from browser_credentials.serve import link_origin, link_url
    assert link_url("box.example.ts.net", port, "TOKEN123") == url
    assert url.startswith(link_origin("box.example.ts.net", port) + "/")


@pytest.mark.parametrize("port,shown", [(None, ":10000"), (8444, ":8444"), (443, "")])
def test_the_handle_and_the_servers_ready_line_give_the_same_link(launcher, fake_tailscale, port, shown):
    h = launcher(fake_tailscale, **({} if port is None else {"https_port": port}))
    assert h.url == f"https://{FAKE_DNS}{shown}/{token_of(h)}/"
    assert ":443" not in h.url
    ready = [e for e in h.events if e.get("event") == "ready"]
    assert ready and ready[0]["url"] == h.url


@pytest.mark.parametrize("port", [10000, 443])
def test_the_page_accepts_its_own_origin_only(launcher, fake_tailscale, port):
    from helpers.browser_client import BrowserClient
    h = launcher(fake_tailscale, https_port=port)
    own = f"https://{FAKE_DNS}" + ("" if port == 443 else f":{port}")
    other = f"https://{FAKE_DNS}:8444"
    assert BrowserClient(h.local_url, origin=other).open().json().get("error_code") == "bad_origin"
    assert BrowserClient(h.local_url, origin=own).open().status_code == 200


def test_the_slack_link_is_the_handles_url(hermes_root, monkeypatch):
    def start(spec, **kw):
        h = _Handle(spec, kw)
        h.url = f"https://{FAKE_DNS}:10000/TOKEN123/"
        return h

    svc, note = _plugin(hermes_root, monkeypatch, {}, start)
    svc.tool_request(dict(ARGS))
    from browser_credentials.notify import fallback_text
    assert note.cards[0].url == f"https://{FAKE_DNS}:10000/TOKEN123/"
    assert f"https://{FAKE_DNS}:10000/TOKEN123/" in fallback_text(note.cards[0])
