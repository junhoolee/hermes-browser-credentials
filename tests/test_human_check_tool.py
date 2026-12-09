"""Second-factor steps handed to the user with a screenshot (contract 6-4).

(가) ``browser_credentials_enter_code``: one screenshot message, then the code link card under it.
(나) ``browser_credentials_human_check`` ``device_approval``: screenshot + the agent's line; ``wait_for_page_change``.
(다) ``browser_credentials_human_check`` ``captcha``: screenshot + the agent's line; ``wait_for_chat_reply``.

The plugin takes the screenshot through ``browser_exec`` (faked here, or a real headless Chromium for the fixture
pages) and posts it through a fake Slack client; nothing reaches a real Slack.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import stat
import threading
from pathlib import Path

import pytest

from browser_credentials import human_check
from browser_credentials.notify import LinkCard, build_blocks
from helpers.browser_client import BrowserClient
from test_otp_flow import FakeAdapter, page, run_enter_code  # noqa: F401  (fixture reuse)
from test_plugin import FakeSlack, env, everything_sent, live_handle  # noqa: F401  (fixture reuse)
from test_screen_capture import FIXTURES, FakeExec, HeadlessExec, PageSite, find_chrome

NOTE_REPLY = ("사용자에게 물었습니다. 이 턴을 끝내고 사용자의 답을 기다리세요. 답이 오면 그 글자를 화면의 칸에 넣고 "
              "제출하세요. 캡차 답은 비밀이 아닙니다.")
NOTE_PAGE = ("사용자에게 물었습니다. 화면 주소와 상태를 10초 간격으로 12번까지 다시 확인하세요. 화면이 넘어가면 이어서 "
             "진행하세요. 2분 안에 넘어가지 않으면 사용자에게 승인했는지 채팅으로 묻고 답을 기다리세요.")
NOTE_NOT_SLACK = "이 대화에는 플러그인이 그림을 올릴 수 없습니다. `capture_file`의 그림을 답글에 첨부하세요."
CODE_COMMENT = "코드를 요구하는 화면입니다."
CONTEXT_BLOCK = {"type": "context", "elements": [{"type": "plain_text", "text": "바로 위 화면 캡처를 보고 코드를 입력하세요.",
                                                  "emoji": False}]}
Q_APPROVE = "휴대폰 앱에 보이는 숫자 42를 눌러 승인해 주세요."
Q_CAPTCHA = "화면 캡처의 그림에 보이는 글자를 채팅으로 답해 주세요."

# build_blocks of this card without the capture field, frozen letter for letter. It was the base commit's (aeaaf6b)
# title + one plain_text paragraph + button; the Slack readability change made it a header, one bullet list with
# one item per fact (bold label, two spaces, the value), the bold time limit and the button, with the same words
# (docs/protocol.md 13).
BASE_CARD = LinkCard(kind="otp_code", label="login.example.invalid 일회용 코드",
                     purpose="login.example.invalid 로그인 도중 사이트가 일회용 코드를 요구했습니다",
                     target_profile="default", url="https://fake-host.example-tailnet.ts.net:10000/abc/",
                     site="login.example.invalid", profile_editable=False)
BASE_BLOCKS = json.loads(
    '[{"type": "header", "text": {"type": "plain_text", "text": "자격증명 입력 요청: 일회용 코드", "emoji": false}}, '
    '{"type": "rich_text", "elements": [{"type": "rich_text_list", "style": "bullet", "indent": 0, "elements": ['
    '{"type": "rich_text_section", "elements": [{"type": "text", "text": "이름표", "style": {"bold": true}}, '
    '{"type": "text", "text": "  login.example.invalid 일회용 코드"}]}, '
    '{"type": "rich_text_section", "elements": [{"type": "text", "text": "목적", "style": {"bold": true}}, '
    '{"type": "text", "text": "  login.example.invalid 로그인 도중 사이트가 일회용 코드를 요구했습니다"}]}, '
    '{"type": "rich_text_section", "elements": [{"type": "text", "text": "사이트", "style": {"bold": true}}, '
    '{"type": "text", "text": "  login.example.invalid"}]}, '
    '{"type": "rich_text_section", "elements": [{"type": "text", "text": "저장", "style": {"bold": true}}, '
    '{"type": "text", "text": "  하지 않음(코드는 로그인 페이지에 바로 입력됩니다)"}]}]}]}, '
    '{"type": "section", "text": {"type": "mrkdwn", "text": "*60초 안에 열어야 하고 한 번만 열 수 있습니다.* 연 뒤 5분 안에 '
    '제출하세요."}}, {"type": "actions", "elements": [{"type": "button", "text": {"type": "plain_text", "text": '
    '"입력 페이지 열기"}, "url": "https://fake-host.example-tailnet.ts.net:10000/abc/", "action_id": '
    '"browser_credentials_open", "style": "primary"}]}]')


@pytest.fixture
def uploads(monkeypatch):
    """Every ``files_upload_v2`` the fake Slack gets: (file, the file existed then, its first bytes)."""
    seen: list = []
    real = FakeSlack.__call__

    def call(self, method, kwargs):
        if method == "files_upload_v2":
            p = Path(kwargs["file"])
            seen.append((kwargs["file"], p.is_file(), p.read_bytes()[:8] if p.is_file() else b""))
        return real(self, method, kwargs)

    monkeypatch.setattr(FakeSlack, "__call__", call)
    return seen


def wire(svc, exec_):
    """``svc.ctx.dispatch_tool``: ``browser_exec`` goes to ``exec_``; every other tool to Hermes' registry."""
    real = svc.ctx.dispatch_tool

    def dispatch(name, args, **kw):
        if name == "browser_exec":
            svc.ctx.dispatched.append((name, dict(args), dict(kw)))
            return exec_(args, task_id=kw.get("task_id"))
        return real(name, args, **kw)

    svc.ctx.dispatch_tool = dispatch
    return exec_


def captures(svc) -> Path:
    return Path(svc.hermes_root()) / "secure-input" / "captures"


def ask(svc, check, question, **extra) -> dict:
    return json.loads(human_check.handle(svc, {"check": check, "question": question, **extra}, task_id="task-h"))


def submit_code(svc, code):
    h = live_handle(svc)
    c = BrowserClient(h.local_url)
    assert c.open().status_code == 200
    assert c.submit({"kind": "otp_code", "code": code}).status_code == 200
    return h


# -- (가) the code link ---------------------------------------------------------------------------------------------------

def test_enter_code_posts_capture_before_link(env, page, uploads, canary):  # noqa: F811
    svc = env()
    exec_ = wire(svc, FakeExec())
    t, box = run_enter_code(svc, FakeAdapter())
    submit_code(svc, canary)
    t.join(30)
    res = json.loads(box["result"])
    assert res["success"] is True and res["capture"] == "attached" and "capture_file" not in res
    methods = [m for m, _ in svc.fake_slack.calls]
    assert methods[:2] == ["files_upload_v2", "chat_postMessage"]
    up = svc.fake_slack.calls[0][1]
    assert up == {"channel": "C1", "thread_ts": "1795.1", "file": up["file"], "filename": "screen.png",
                  "initial_comment": CODE_COMMENT}
    assert uploads == [(up["file"], True, screen_capture_png_head())]
    blocks = svc.fake_slack.calls[1][1]["blocks"]
    assert blocks[-2] == CONTEXT_BLOCK and blocks[-1]["type"] == "actions"
    assert exec_.calls[0][1] == "task-otp"  # the screenshot is of the task's own page


def screen_capture_png_head() -> bytes:
    return b"\x89PNG\r\n\x1a\n"


def test_code_link_card_has_capture_context_block():
    assert build_blocks(BASE_CARD) == BASE_BLOCKS  # no capture: the base card, letter for letter
    with_capture = build_blocks(dataclasses.replace(BASE_CARD, capture=True))
    assert with_capture == BASE_BLOCKS[:-1] + [CONTEXT_BLOCK] + BASE_BLOCKS[-1:]


@pytest.mark.parametrize("exec_,word", [(FakeExec(fail=True), "failed"), (FakeExec(plain=True), "skipped_plain_secret")],
                         ids=["browser_failed", "plain_password"])
def test_no_capture_block_when_capture_failed(env, page, uploads, canary, exec_, word):  # noqa: F811
    svc = env()
    wire(svc, exec_)
    t, box = run_enter_code(svc, FakeAdapter())
    submit_code(svc, canary)
    t.join(30)
    res = json.loads(box["result"])
    assert res["success"] is True and res["capture"] == word
    assert uploads == [] and [m for m, _ in svc.fake_slack.calls][:1] == ["chat_postMessage"]
    blocks = svc.fake_slack.calls[0][1]["blocks"]
    # Slack readability change: header + one bullet list + time limit + button (was: section, section, actions).
    assert [b["type"] for b in blocks] == ["header", "rich_text", "section", "actions"]
    assert not any(b == CONTEXT_BLOCK for b in blocks)
    assert list(captures(svc).glob("*.png")) == []


def test_enter_code_in_a_text_conversation_gives_the_capture_file(env, page, canary):  # noqa: F811
    svc = env(slack=False)
    wire(svc, FakeExec())
    t, box = run_enter_code(svc, FakeAdapter())
    submit_code(svc, canary)
    t.join(30)
    res = json.loads(box["result"])
    assert res["capture"] == "file"
    path = Path(res["capture_file"])
    assert path.is_absolute() and path.parent == captures(svc) and path.is_file()
    assert svc.fake_slack.calls == [] and len(svc.ctx.posts) == 1  # only the link message


def test_the_core_code_prompt_alone_takes_no_capture(env):  # noqa: F811
    """Hermes' own ``browser_vault enter_code`` reaching ``code_prompt`` (no task known): no screenshot."""
    svc = env()
    exec_ = wire(svc, FakeExec())
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("code", svc.code_prompt("login.example.invalid:443")),
                         daemon=True)
    t.start()
    live_handle(svc)
    svc.cancel_all()
    t.join(30)
    assert box["code"] == "" and exec_.calls == []
    assert [m for m, _ in svc.fake_slack.calls][:1] == ["chat_postMessage"]


# -- (나), (다) browser_credentials_human_check ----------------------------------------------------------------------------

def test_human_check_device_approval_next_action(env, uploads):  # noqa: F811
    svc = env()
    exec_ = wire(svc, FakeExec())
    res = ask(svc, "device_approval", Q_APPROVE)
    assert res == {"success": True, "status": "asked", "check": "device_approval", "capture": "attached",
                   "next_action": "wait_for_page_change", "note": NOTE_PAGE, "browser_credentials": {"request_id": None}}
    [(method, kw)] = svc.fake_slack.calls
    assert method == "files_upload_v2"
    assert kw == {"channel": "C1", "thread_ts": "1795.1", "file": kw["file"], "filename": "screen.png",
                  "initial_comment": Q_APPROVE}
    assert exec_.calls[0][1] == "task-h"


def test_human_check_captcha_next_action(env, uploads):  # noqa: F811
    svc = env()
    wire(svc, FakeExec())
    res = ask(svc, "captcha", Q_CAPTCHA)
    assert res == {"success": True, "status": "asked", "check": "captcha", "capture": "attached",
                   "next_action": "wait_for_chat_reply", "note": NOTE_REPLY, "browser_credentials": {"request_id": None}}
    other = ask(svc, "other", Q_CAPTCHA)
    assert other["next_action"] == "wait_for_chat_reply" and other["note"] == NOTE_REPLY
    assert [m for m, _ in svc.fake_slack.calls] == ["files_upload_v2", "files_upload_v2"]


def test_human_check_bad_question(env):  # noqa: F811
    svc = env()
    exec_ = wire(svc, FakeExec())
    for q in ("", "   ", "가" * 301, None):
        res = ask(svc, "captcha", q)
        assert res["success"] is False and res["status"] == "not_asked" and res["reason"] == "bad_question"
        assert res["browser_credentials"] == {"request_id": None} and res["check"] == "captcha"
    assert exec_.calls == [] and svc.fake_slack.calls == [] and svc.ctx.posts == []
    assert ask(svc, "captcha", "가" * 300)["status"] == "asked"


def test_human_check_without_capture_posts_the_question_alone(env, uploads):  # noqa: F811
    svc = env()
    wire(svc, FakeExec(plain=True))
    res = ask(svc, "captcha", Q_CAPTCHA)
    assert res["status"] == "asked" and res["capture"] == "skipped_plain_secret" and res["note"] == NOTE_REPLY
    assert svc.fake_slack.calls == [("chat_postMessage", {"channel": "C1", "thread_ts": "1795.1", "text": Q_CAPTCHA,
                                                          "mrkdwn": False, "parse": "none"})]
    svc2 = env()
    wire(svc2, FakeExec(fail=True))
    assert ask(svc2, "device_approval", Q_APPROVE)["capture"] == "failed"
    assert [m for m, _ in svc2.fake_slack.calls] == ["chat_postMessage"] and uploads == []


def test_human_check_escapes_slack_markup_in_the_question(env, uploads):  # noqa: F811
    svc = env()
    wire(svc, FakeExec())
    ask(svc, "other", "<!channel> & <https://example.invalid|여기>를 확인해 주세요")
    assert svc.fake_slack.calls[0][1]["initial_comment"] == \
        "&lt;!channel&gt; &amp; &lt;https://example.invalid|여기&gt;를 확인해 주세요"


def test_capture_file_removed_after_upload(env, uploads):  # noqa: F811
    svc = env()
    wire(svc, FakeExec())
    ask(svc, "device_approval", Q_APPROVE)
    [(path, existed, head)] = uploads
    assert existed and head == screen_capture_png_head()
    assert Path(path).parent == captures(svc) and not Path(path).exists()
    assert list(captures(svc).glob("*.png")) == []


def test_non_slack_returns_capture_file(env):  # noqa: F811
    svc = env(slack=False)
    wire(svc, FakeExec())
    res = ask(svc, "device_approval", Q_APPROVE)
    assert res["status"] == "asked" and res["capture"] == "file" and res["next_action"] == "wait_for_page_change"
    assert res["note"] == NOTE_PAGE + " " + NOTE_NOT_SLACK
    path = Path(res["capture_file"])
    assert path.is_absolute() and path.parent == captures(svc) and path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert svc.ctx.posts == [Q_APPROVE] and svc.fake_slack.calls == []


def test_human_check_with_no_channel_is_not_asked(env):  # noqa: F811
    svc = env(slack=False, post_ok=False)
    wire(svc, FakeExec())
    res = ask(svc, "captcha", Q_CAPTCHA)
    assert res["success"] is False and res["status"] == "not_asked" and res["reason"] == "no_channel"
    assert list(captures(svc).glob("*.png")) == []


@pytest.mark.parametrize("stores,reason", [(["keychain"], "store_disabled"), ("keychain", "config_error")])
def test_human_check_follows_enabled_stores(env, stores, reason):  # noqa: F811
    svc = env(settings=lambda key, default: stores if key == "enabled_stores" else default)
    exec_ = wire(svc, FakeExec())
    res = ask(svc, "captcha", Q_CAPTCHA)
    assert res["status"] == "not_asked" and res["reason"] == reason and res["note"]
    assert exec_.calls == [] and svc.fake_slack.calls == []


def test_upload_args_and_blocks_hold_no_values(env, page, uploads, canary, caplog):  # noqa: F811
    """A fake password sits (masked) on the page and a fake code goes through the link: neither reaches Slack,
    the results, the files the plugin wrote, or the log."""
    caplog.set_level(logging.DEBUG)
    password = "browser-credentials-test-" + canary
    site = PageSite()
    chrome = find_chrome()
    try:
        site.set(f'<!doctype html><html><body><input type="password" data-bc-secret="1" value="{password}"></body></html>')
        svc = env()
        exec_ = HeadlessExec(site, chrome, Path(svc.hermes_root()).parent / "chrome") if chrome else FakeExec()
        wire(svc, exec_)
        t, box = run_enter_code(svc, FakeAdapter())
        submit_code(svc, canary)
        t.join(30)
        results = [box["result"], human_check.handle(svc, {"check": "captcha", "question": Q_CAPTCHA}, task_id="t"),
                   human_check.handle(svc, {"check": "device_approval", "question": Q_APPROVE}, task_id="t")]
    finally:
        site.stop()
    assert json.loads(box["result"])["capture"] == "attached" and len(uploads) == 3
    sent = everything_sent(svc, results) + json.dumps(svc.ctx.dispatched, ensure_ascii=False)
    written = "".join(p.read_text(errors="replace") for p in Path(svc.hermes_root()).rglob("*")
                      if p.is_file() and p.suffix != ".png")
    logged = "\n".join(r.getMessage() for r in caplog.records)
    entered = canary.replace("-", "")
    for value in (password, canary, entered):
        assert sent.count(value) == 0 and written.count(value) == 0 and logged.count(value) == 0


# -- the fake sites, two languages ------------------------------------------------------------------------------------------

def _normalized(svc, results: list) -> dict:
    calls = []
    for method, kw in svc.fake_slack.calls:
        kw = dict(kw)
        if "file" in kw:
            kw["file"] = "<file>"
        if "blocks" in kw:
            kw["blocks"] = [b["type"] for b in kw["blocks"]]
            kw["text"] = "<text>"
        calls.append((method, kw))
    out = []
    for raw in results:
        r = json.loads(raw)
        r.get("browser_credentials", {}).pop("request_id", None)
        out.append(r)
    return {"slack": calls, "results": out}


def test_three_fixture_sites_two_languages_same_result(env, page, uploads, canary):  # noqa: F811
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no headless Chromium on this machine")
    by_lang = {}
    for lang in ("ja", "de"):
        site = PageSite()
        try:
            svc = env()
            exec_ = wire(svc, HeadlessExec(site, chrome, Path(svc.hermes_root()).parent / f"chrome-{lang}"))
            site.set((FIXTURES / f"code_no_key.{lang}.html").read_text(encoding="utf-8"))
            t, box = run_enter_code(svc, FakeAdapter())
            submit_code(svc, canary)
            t.join(30)
            results = [box["result"]]
            site.set((FIXTURES / f"device_approval.{lang}.html").read_text(encoding="utf-8"))
            results.append(human_check.handle(svc, {"check": "device_approval", "question": Q_APPROVE}, task_id="t"))
            site.set((FIXTURES / f"captcha.{lang}.html").read_text(encoding="utf-8"))
            results.append(human_check.handle(svc, {"check": "captcha", "question": Q_CAPTCHA}, task_id="t"))
        finally:
            site.stop()
        assert len(exec_.shots) == 3
        by_lang[lang] = _normalized(svc, results)
    assert by_lang["ja"] == by_lang["de"]
    words = [(r.get("capture"), r.get("next_action")) for r in by_lang["ja"]["results"]]
    assert words == [("attached", None), ("attached", "wait_for_page_change"), ("attached", "wait_for_chat_reply")]


@pytest.mark.parametrize("lang", ["ja", "de"])
def test_fixture_pages_reach_done_by_structure_only(lang, tmp_path):
    """Each page's end works through attributes and structure alone (no text is read)."""
    chrome = find_chrome()
    if not chrome:
        pytest.skip("no headless Chromium on this machine")
    vis = "(() => { const d = document.getElementById('done'); return !d.hidden && d.getClientRects().length > 0; })"
    steps = {
        "code_no_key": ("(() => { const i = document.querySelector('form input[autocomplete=one-time-code]"
                        "[inputmode=numeric][maxlength=\"6\"]'); i.value = '123456';"
                        " document.querySelector('form button[type=submit]').click(); return " + vis + "(); })()"),
        "device_approval": ("(() => { const ok = /^\\d{2}$/.test(document.querySelector('[data-number]').getAttribute"
                            "('data-number') || '42') && document.querySelectorAll('input').length === 0;"
                            " window.__approve(); return ok && " + vis + "(); })()"),
        "captcha": ("(() => { const box = document.querySelector('.g-recaptcha'); const ok = !!box.querySelector"
                    "('img[data-captcha]'); box.querySelector('input[name=answer]').value = '7Kq2';"
                    " box.querySelector('button[type=submit]').click(); return ok && " + vis + "(); })()"),
    }
    site = PageSite()
    try:
        exec_ = HeadlessExec(site, chrome, tmp_path / "chrome")
        for name, expr in steps.items():
            text = (FIXTURES / f"{name}.{lang}.html").read_text(encoding="utf-8")
            assert re.search(r'<html lang="' + lang + '"', text)
            site.set(text)
            assert exec_.js(expr) is True, name
    finally:
        site.stop()


# -- the tool as registered -------------------------------------------------------------------------------------------------

def test_the_tool_schema_is_the_contract_schema():
    assert human_check.SCHEMA["name"] == "browser_credentials_human_check"
    params = human_check.SCHEMA["parameters"]
    assert params["required"] == ["check", "question"]
    assert params["properties"]["check"]["enum"] == ["device_approval", "captcha", "other"]
    assert params["properties"]["target"]["enum"] == ["browser", "preview"]
    d = human_check.SCHEMA["description"]
    assert d.startswith("Hand a second-factor step to the user instead of stopping")
    assert "never ask for a code or a password in chat" in d
    assert d.endswith("로그인이 사람 확인에서 막히면 중단하지 말고 이 도구로 사용자에게 넘긴다.")


def test_register_adds_the_tool_and_sweeps_captures_at_unload(hermes_root, monkeypatch):
    import os
    import time

    from browser_credentials import plugin as plugin_mod
    from test_keychain_requests_plugin import Ctx

    class UnloadCtx(Ctx):
        def __init__(self):
            super().__init__()
            self.unload: list = []

        def on_unload(self, fn):
            self.unload.append(fn)

    monkeypatch.setattr(plugin_mod, "sweep_stale", lambda root: 0)
    monkeypatch.setattr(plugin_mod, "_default_hermes_root", lambda: str(hermes_root))
    ctx = UnloadCtx()
    plugin_mod.register(ctx)
    assert list(ctx.tools)[-1] == "browser_credentials_human_check"
    assert ctx.tools["browser_credentials_human_check"][0] == human_check.SCHEMA
    folder = hermes_root / "secure-input" / "captures"
    folder.mkdir(parents=True)
    old = folder / ("d" * 32 + ".png")
    old.write_bytes(b"x")
    past = time.time() - 700
    os.utime(old, (past, past))
    for fn in ctx.unload:
        fn()
    assert not old.exists()
