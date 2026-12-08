"""The plugin reads the time-limit and Funnel settings per request and words everything from the handle."""

import json
import logging
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import FAKE_DNS
from helpers.fake_tailscale import FakeTailscale
from browser_credentials import plugin as plugin_mod
from browser_credentials import timeouts as timeouts_mod
from browser_credentials.launcher import Outcome, StartError
from browser_credentials.notify import FUNNEL_TEXT
from browser_credentials.plugin import BrowserCredentials, parent_wait_s
from browser_credentials.serve import ServeManager

ARGS = {"kind": "api_key", "purpose": "검색 도구 키 등록", "label": "Exa 키", "env_var": "EXA_API_KEY"}


@pytest.fixture(autouse=True)
def _fresh_warnings():
    timeouts_mod._reset_warnings()
    yield
    timeouts_mod._reset_warnings()


class FakeCtx:
    plugin_id = "browser-credentials"
    profile_name = "default"


class Notifier:
    def __init__(self):
        self.cards, self.updates = [], []

    def post_link(self, card):
        self.cards.append(card)
        return "ref"

    def update(self, ref, text):
        self.updates.append(text)


class ScriptedHandle:
    """A request that ends with ``outcome`` once ``release`` is set; carries what start_request was given."""

    def __init__(self, spec, kw):
        self.spec, self.kw = spec, kw
        t = kw.get("timeouts") or timeouts_mod.Timeouts()
        self.open_s, self.submit_s, self.funnel = t.open_s, t.submit_s, kw.get("funnel") is True
        self.request_id = "r" * 32
        self.url = "https://example.invalid/x/"
        self.release = threading.Event()
        self.outcome = Outcome(status="expired", meta={"reason": "open_window_passed"})
        self.wait_timeouts = []

    def wait(self, timeout=None, heartbeat=None):
        self.wait_timeouts.append(timeout)
        if self.release.wait(min(timeout or 0.05, 0.05)):
            return self.outcome
        raise TimeoutError

    def cancel(self, *a, **kw):
        return Outcome(status="cancelled", meta={"reason": "parent_gone"})


@pytest.fixture
def plugin(hermes_root, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")

    def make(settings, deadline=lambda: None, start=None):
        made = []

        def scripted(spec, **kw):
            h = ScriptedHandle(spec, kw)
            made.append(h)
            return h

        note = Notifier()
        svc = BrowserCredentials(FakeCtx(), start=start or scripted, notifier_factory=lambda c: note,
                          hermes_root=lambda: str(hermes_root), interrupted=lambda: False,
                          settings=lambda key, default: settings.get(key, default), tool_deadline=deadline,
                          human_wait=lambda: None)  # the deadline-only comparison; the sum is tested below
        return svc, note, made

    return make


def run_tool(svc, made, outcome=None):
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("r", svc.tool_request(dict(ARGS))), daemon=True)
    t.start()
    end = time.monotonic() + 10
    while not made and time.monotonic() < end:
        time.sleep(0.01)
    return t, box


# -- the wait --------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind,store_s", [("api_key", 10 + 20), ("login", 30), ("secret", 20), ("otp_code", 0)])
def test_parent_wait_default_and_set(kind, store_s):
    assert parent_wait_s(kind) == 60 + 300 + 10 + store_s
    assert parent_wait_s(kind, 60, 300) == 60 + 300 + 10 + store_s
    assert parent_wait_s(kind, 90, 600) == 90 + 600 + 10 + store_s


def test_settings_reach_start_and_the_wait(plugin):
    svc, note, made = plugin({"open_timeout_seconds": 90, "submit_timeout_seconds": 600})
    t, box = run_tool(svc, made)
    (h,) = made
    assert h.kw["timeouts"] == timeouts_mod.Timeouts(90, 600) and h.kw["funnel"] is False
    assert svc.budget(h.spec.kind, h) == 90 + 600 + 10 + 30
    h.release.set()
    t.join(10)


def test_no_settings_start_with_the_defaults(plugin):
    svc, note, made = plugin({})
    t, box = run_tool(svc, made)
    (h,) = made
    assert h.kw["timeouts"] == timeouts_mod.Timeouts(60, 300) and h.kw["funnel"] is False
    h.release.set()
    t.join(10)
    assert note.cards[0].open_s == 60 and note.cards[0].submit_s == 300
    assert note.updates == ["만료: 60초 안에 열리지 않았습니다 (API 키 'Exa 키')"]
    assert json.loads(box["r"])["note"] == "사용자가 60초 안에 링크를 열지 않았습니다. 다시 필요하면 사용자에게 알리고 새 요청을 만드세요."


def test_texts_keep_the_first_values_when_settings_change_mid_request(plugin):
    settings = {"open_timeout_seconds": 90, "submit_timeout_seconds": 600}
    svc, note, made = plugin(settings)
    t, box = run_tool(svc, made)
    (h,) = made
    settings.update(open_timeout_seconds=20, submit_timeout_seconds=60)
    h.release.set()
    t.join(10)
    assert note.updates == ["만료: 1분 30초 안에 열리지 않았습니다 (API 키 'Exa 키')"]
    assert json.loads(box["r"])["note"].startswith("사용자가 1분 30초 안에 링크를 열지 않았습니다.")
    assert svc.budget(h.spec.kind, h) == 90 + 600 + 10 + 30


def test_submit_expiry_note_uses_the_request_value(plugin):
    svc, note, made = plugin({"submit_timeout_seconds": 600})
    t, box = run_tool(svc, made)
    (h,) = made
    h.outcome = Outcome(status="expired", meta={"reason": "submit_window_passed"})
    h.release.set()
    t.join(10)
    assert note.updates == ["만료: 연 뒤 10분 안에 제출되지 않았습니다 (API 키 'Exa 키')"]
    assert json.loads(box["r"])["note"].startswith("사용자가 연 뒤 10분 안에 제출하지 않았습니다.")


def test_bad_setting_warns_once_across_requests(plugin, caplog):
    svc, note, made = plugin({"open_timeout_seconds": "90"})
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            t, box = run_tool(svc, made)
            made[-1].release.set()
            t.join(10)
    assert made[0].kw["timeouts"].open_s == 60
    lines = [r.getMessage() for r in caplog.records if "open_timeout_seconds" in r.getMessage()]
    assert lines == ["browser-credentials: setting open_timeout_seconds is not an integer from 15 to 600 (got str); using 60"]


# -- Hermes' tool deadline -------------------------------------------------------------------------

def _deadline_lines(caplog):
    return [r.getMessage() for r in caplog.records if "tool call deadline" in r.getMessage()]


def test_wait_longer_than_the_tool_deadline_logs_one_line(plugin, caplog):
    svc, note, made = plugin({"open_timeout_seconds": 90, "submit_timeout_seconds": 600}, deadline=lambda: 420.0)
    with caplog.at_level(logging.WARNING):
        t, box = run_tool(svc, made)
        made[0].release.set()
        t.join(10)
    assert _deadline_lines(caplog) == [
        "browser-credentials: the wait for this request (730 s) is longer than Hermes's tool call deadline (420 s); "
        "raise timeouts.tools.sequential_call or lower the plugin's timeouts"]


@pytest.mark.parametrize("deadline", [lambda: 420.0, lambda: None, lambda: 0, lambda: -1])
def test_no_deadline_line_when_the_wait_fits_or_there_is_no_deadline(plugin, caplog, deadline):
    settings = {} if deadline() == 420.0 else {"submit_timeout_seconds": 3600}
    svc, note, made = plugin(settings, deadline=deadline)
    with caplog.at_level(logging.WARNING):
        t, box = run_tool(svc, made)
        made[0].release.set()
        t.join(10)
    assert _deadline_lines(caplog) == []


def test_deadline_lookup_failure_is_silent(plugin, caplog):
    def broken():
        raise ImportError("no agent")
    svc, note, made = plugin({"submit_timeout_seconds": 3600}, deadline=broken)
    with caplog.at_level(logging.WARNING):
        t, box = run_tool(svc, made)
        made[0].release.set()
        t.join(10)
    assert _deadline_lines(caplog) == []


def test_command_path_never_logs_the_deadline_line(plugin, caplog):
    svc, note, made = plugin({"submit_timeout_seconds": 3600}, deadline=lambda: 420.0)
    with caplog.at_level(logging.WARNING):
        assert "입력 링크를 보냈습니다" in svc.command("key EXA_API_KEY")
        made[0].release.set()
    assert _deadline_lines(caplog) == []
    assert made[0].kw["timeouts"].submit_s == 3600


def test_default_tool_deadline_reads_hermes():
    got = plugin_mod._hermes_tool_deadline()
    assert got is None or got > 0


# -- the time Hermes really cuts the call off: deadline + approvals.timeout + 60 (README "Hermes의 도구 호출 시한") ---

def _warn_lines(caplog, wait_s, deadline, human_wait):
    svc = BrowserCredentials(FakeCtx(), wait_budget_s=wait_s, tool_deadline=deadline, human_wait=human_wait,
                      settings=lambda key, default: default)
    handle = SimpleNamespace(spec=SimpleNamespace(kind="login", stores=None))
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        svc.warn_tool_deadline(handle)
    return [r.getMessage() for r in caplog.records if "browser-credentials: the wait for this request" in r.getMessage()]


def test_aside_login_wait_fits_the_real_cut_off_with_default_settings(caplog):
    assert parent_wait_s("login", stores=("hermes_vault", "aside_vault")) == 520
    assert _warn_lines(caplog, 520.0, lambda: 420.0, lambda: 360.0) == []
    assert _warn_lines(caplog, 780.0, lambda: 420.0, lambda: 360.0) == []


def test_wait_longer_than_the_real_cut_off_logs_one_line(caplog):
    assert _warn_lines(caplog, 781.0, lambda: 420.0, lambda: 360.0) == [
        "browser-credentials: the wait for this request (781 s) is longer than the time Hermes cuts a tool call off "
        "(780 s: tool call deadline 420 s + approvals.timeout + 60 s); raise timeouts.tools.sequential_call or "
        "lower the plugin's timeouts"]


@pytest.mark.parametrize("human_wait", [lambda: None, lambda: (_ for _ in ()).throw(ImportError("no agent"))])
def test_unreadable_approval_timeout_keeps_the_deadline_alone(caplog, human_wait):
    assert _warn_lines(caplog, 520.0, lambda: 420.0, human_wait) == [
        "browser-credentials: the wait for this request (520 s) is longer than Hermes's tool call deadline (420 s); "
        "raise timeouts.tools.sequential_call or lower the plugin's timeouts"]
    assert _warn_lines(caplog, 400.0, lambda: 420.0, human_wait) == []


def test_default_human_wait_reads_hermes_approvals_timeout_plus_60():
    got = plugin_mod._hermes_human_wait_ceiling()
    assert got is None or got >= 60
    from tools.approval_context import _get_approval_timeout
    assert got == float(_get_approval_timeout()) + 60


# -- Funnel ----------------------------------------------------------------------------------------

def test_use_funnel_reaches_start_slack_and_the_result(plugin):
    svc, note, made = plugin({"use_funnel": True})
    t, box = run_tool(svc, made)
    made[0].outcome = Outcome(status="cancelled", meta={"reason": "user_cancelled"})
    made[0].release.set()
    t.join(10)
    assert made[0].kw["funnel"] is True and note.cards[0].funnel is True
    assert plugin_mod.FUNNEL_NOTE in json.loads(box["r"])["note"]


def test_funnel_off_result_has_no_funnel_sentence(plugin):
    svc, note, made = plugin({})
    t, box = run_tool(svc, made)
    made[0].release.set()
    t.join(10)
    assert plugin_mod.FUNNEL_NOTE not in box["r"] and note.cards[0].funnel is False


def test_use_funnel_other_value_is_off_with_a_warning(plugin, caplog):
    svc, note, made = plugin({"use_funnel": "yes"})
    with caplog.at_level(logging.WARNING):
        t, box = run_tool(svc, made)
        made[0].release.set()
        t.join(10)
    assert made[0].kw["funnel"] is False
    assert "browser-credentials: setting use_funnel is not true or false (got str); using false" in caplog.text


@pytest.mark.parametrize("code,needle", [("funnel_not_allowed", "funnel 권한"),
                                         ("funnel_mode_conflict", "Funnel")])
def test_funnel_start_errors_reach_the_agent_with_their_code(plugin, code, needle):
    def refuse(spec, **kw):
        raise StartError("x", code=code)
    svc, note, made = plugin({"use_funnel": True}, start=refuse)
    res = json.loads(svc.tool_request(dict(ARGS)))
    assert res["status"] == "failed" and res["success"] is False
    assert f"사유 {code}" in res["note"] and needle in res["note"] and "요청을 만들지 않았습니다" in res["note"]
    assert note.cards == []
    answer = svc.command("key EXA_API_KEY")
    assert f"사유 {code}" in answer and needle in answer


def test_funnel_without_permission_end_to_end(hermes_root, static_dir, tmp_path, monkeypatch):
    """Real start_request, fake tailscale without the funnel node attribute: no link, the code in the result."""
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    ts = FakeTailscale(tmp_path / "ts-nocaps", dns_name=FAKE_DNS, funnel_mode="no_caps")
    note = Notifier()
    svc = BrowserCredentials(FakeCtx(), notifier_factory=lambda c: note, hermes_root=lambda: str(hermes_root),
                      settings=lambda key, default: True if key == "use_funnel" else default,
                      start_kwargs={"static_dir": static_dir, "serve": ServeManager(bin=str(ts.bin))})
    res = json.loads(svc.tool_request(dict(ARGS)))
    assert "사유 funnel_not_allowed" in res["note"] and note.cards == []
    assert not [c for c in ts.calls() if "--set-path" in c]


def test_link_message_says_internet_only_with_funnel(plugin):
    svc, note, made = plugin({"use_funnel": True})
    t, box = run_tool(svc, made)
    made[0].release.set()
    t.join(10)
    from browser_credentials.notify import fallback_text
    assert FUNNEL_TEXT in fallback_text(note.cards[0])


def test_handles_without_limits_fall_back_to_the_defaults():
    h = SimpleNamespace(spec=SimpleNamespace(kind="secret"))
    svc = BrowserCredentials(FakeCtx())
    assert svc.budget("secret", h) == parent_wait_s("secret")


# -- Funnel and Serve paths this plugin did not make (review round 1) ------------------------------

PORT_IN_USE_TEXT = ("입력 페이지를 띄우지 못했습니다(사유 funnel_port_in_use). 이 기기의 10000번 포트에 이 플러그인이 만들지 않은 "
                    "Tailscale Serve 경로가 있어 Funnel로 열지 않았습니다. Funnel은 포트 전체를 인터넷에 열기 때문에 그 경로도 함께 "
                    "공개됩니다. 요청을 만들지 않았습니다.")
LEFT_ON_TEXT = ("이 기기의 10000번 포트에 다른 Tailscale Serve 경로가 남아 있어 Funnel이 꺼지지 않았습니다. 그 경로는 인터넷에서 "
                "열립니다. 사용자에게 알리세요.")


def test_funnel_port_in_use_reaches_the_agent_and_the_command_word_for_word(plugin):
    def refuse(spec, **kw):
        raise StartError("x", code="funnel_port_in_use")
    svc, note, made = plugin({"use_funnel": True}, start=refuse)
    res = json.loads(svc.tool_request(dict(ARGS)))
    assert res["status"] == "failed" and res["note"] == PORT_IN_USE_TEXT
    assert plugin_mod.START_ERROR_NOTES["funnel_port_in_use"].format(port=10000) == PORT_IN_USE_TEXT
    assert note.cards == []
    assert PORT_IN_USE_TEXT in svc.command("key EXA_API_KEY")


def test_funnel_left_on_adds_its_sentence_at_the_end_of_the_note(plugin):
    svc, note, made = plugin({"use_funnel": True})
    t, box = run_tool(svc, made)
    made[0].outcome = Outcome(status="cancelled", meta={"reason": "user_cancelled"})
    made[0].funnel_left_on = True
    made[0].release.set()
    t.join(10)
    got = json.loads(box["r"])["note"]
    assert got.endswith(LEFT_ON_TEXT) and plugin_mod.FUNNEL_LEFT_ON_NOTE.format(port=10000) == LEFT_ON_TEXT
    assert got.count(LEFT_ON_TEXT) == 1


def test_funnel_not_left_on_has_no_left_on_sentence(plugin):
    svc, note, made = plugin({"use_funnel": True})
    t, box = run_tool(svc, made)
    made[0].funnel_left_on = False
    made[0].release.set()
    t.join(10)
    assert LEFT_ON_TEXT not in box["r"]


def test_funnel_port_in_use_end_to_end(hermes_root, static_dir, tmp_path, monkeypatch):
    """Real start_request, fake tailscale with a Serve path on 10000 that this plugin did not make."""
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    ts = FakeTailscale(tmp_path / "ts-10000", dns_name=FAKE_DNS)
    ts.seed({"Web": {"10000": {"/app": "http://127.0.0.1:3000"}}, "AllowFunnel": {}})
    note = Notifier()
    svc = BrowserCredentials(FakeCtx(), notifier_factory=lambda c: note, hermes_root=lambda: str(hermes_root),
                      settings=lambda key, default: True if key == "use_funnel" else default,
                      start_kwargs={"static_dir": static_dir, "serve": ServeManager(bin=str(ts.bin))})
    res = json.loads(svc.tool_request(dict(ARGS)))
    assert res["note"] == PORT_IN_USE_TEXT and note.cards == []
    assert not [c for c in ts.calls() if "--set-path" in c]
