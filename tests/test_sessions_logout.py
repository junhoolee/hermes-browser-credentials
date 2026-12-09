"""``/browser-credentials logout <site>`` (docs/protocol.md 11.15): the Aside statement, the rule it carries, the command.

Fakes only: the fake ``aside`` (tests/helpers/fake_aside.py) removes rows of its Chromium-shaped ``Cookies`` file
the way the real statement removes cookies in the browser; cookie files are temp files. Sites are
``example.invalid`` and ``127.0.0.1``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from browser_credentials import aside, sessions

from test_sessions import NOW, chrome_us

LIVE = chrome_us(NOW + 86400 * 3650)  # far in the future: live whatever the test clock


# --- 1. the statement ----------------------------------------------------------------------------------------

def test_statement_is_one_line_with_its_head_and_closes_its_own_tab():
    line = sessions.logout_statement("example.invalid")
    assert "\n" not in line
    assert line.startswith('/*hsi:{"op": "cookies_delete", "host": "example.invalid"}*/ ')
    assert "openTab('about:blank')" in line and "finally { try { if (v) await v.close(); } catch (e) {} }" in line
    assert "Storage.getCookies" in line and "Network.deleteCookies" in line
    assert "clearBrowserCookies" not in line and "exit" not in line.split("*/", 1)[1].split()


def test_statement_host_is_json_quoted():
    with pytest.raises(sessions.SiteError):
        sessions.logout_statement('example.invalid"; alert(1); "')


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_statement_rule_is_the_python_rule():
    """The table of tests/test_sessions.py::test_cookie_matches_site, run through the statement's own function."""
    import test_sessions
    marks = [m for m in test_sessions.test_cookie_matches_site.pytestmark if m.name == "parametrize"]
    cases = marks[0].args[1]
    assert len(cases) >= 10
    prog = sessions.match_js() + "\nconst cases = " + json.dumps(cases) + ";\n" \
        "console.log(JSON.stringify(cases.map(([k, s]) => __matchFor(s)(k))));"
    out = subprocess.run([str(NODE), "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [hit for _k, _s, hit in cases]


# --- 2. removing in the fake Aside ---------------------------------------------------------------------------

@pytest.fixture
def fake(tmp_path, monkeypatch):
    from helpers.fake_aside import make_fake_aside
    f = make_fake_aside(tmp_path / "aside")
    f.add_profile(0, profile_id="example-profile-0", profile_path="Default", label="example-main", vault="example-v0")
    f.add_profile(1, profile_id="example-profile-1", profile_path="Profile 1", label="example-work", vault=None)
    for host in (".example.invalid", "app.example.invalid", "example.invalid", "other.invalid", "127.0.0.1"):
        f.add_cookie("Default", host, expires_utc=LIVE)
    f.add_cookie("Default", "example.invalid", expires_utc=0)
    f.add_cookie("Profile 1", "example.invalid", expires_utc=LIVE)
    f.add_cookie("Profile 1", "other.invalid", expires_utc=LIVE)
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    return f


def test_removal_count_is_the_list_count_and_other_sites_stay(fake, tmp_path):
    listed = sessions.aside_cookies(["example.invalid"])["sites"][0]["profiles"]
    before_other = [h for h in fake.cookie_hosts("Default") + fake.cookie_hosts("Profile 1") if h == "other.invalid"]
    got = sessions.remove_aside_cookies("example.invalid", lock_path=tmp_path / "aside.lock")
    assert got["status"] == "ok"
    assert [(p["profile"], p["status"], p["deleted"]) for p in got["profiles"]] == [
        ("example-main", "ok", listed[0]["count"]), ("example-work", "ok", listed[1]["count"])]
    assert got["deleted"] == 5
    assert [p["count"] for p in sessions.aside_cookies(["example.invalid"])["sites"][0]["profiles"]] == [0, 0]
    after_other = [h for h in fake.cookie_hosts("Default") + fake.cookie_hosts("Profile 1") if h == "other.invalid"]
    assert after_other == before_other and "127.0.0.1" in fake.cookie_hosts("Default")
    calls = fake.repl_calls()
    assert [c["op"] for c in calls] == ["cookies_delete", "cookies_delete"]
    assert all(c["stdin_lines"] == 1 and c["exit_line"] is False for c in calls)


def test_a_statement_that_does_not_finish_cleanly_is_not_counted(fake, tmp_path, monkeypatch):
    fake.set_mode(1, "error")
    got = sessions.remove_aside_cookies("example.invalid", lock_path=tmp_path / "aside.lock")
    assert got["status"] == "partial"
    assert got["profiles"][1] == {"profile": "example-work", "status": "failed", "deleted": None, "parents": None}
    monkeypatch.setattr(aside, "STATEMENT_TIMEOUT_S", 0.5)
    fake.set_mode(0, "hang", hang_s=3)
    fake.set_mode(1, "ok")
    got = sessions.remove_aside_cookies("example.invalid", lock_path=tmp_path / "aside.lock")
    assert got["profiles"][0]["status"] == "failed" and got["profiles"][1]["status"] == "ok"


# --- 3. the command ------------------------------------------------------------------------------------------

def test_logout_command_parses_a_site_and_confirm():
    from browser_credentials.command import USAGE, CommandError, parse_command
    assert "/browser-credentials logout <사이트> [--confirm]" in USAGE
    cmd = parse_command("logout https://example.invalid/login")
    assert cmd.action == "logout" and cmd.site == "example.invalid" and cmd.confirm is False
    assert parse_command("logout 127.0.0.1:8443 --confirm").confirm is True
    for bad in ("logout", "logout a b", "logout example", "logout example.invalid --profile x",
                "logout example.invalid --confirm --confirm"):
        with pytest.raises(CommandError):
            parse_command(bad)


@pytest.fixture
def svc(fake, tmp_path, monkeypatch):
    from browser_credentials import inventory
    from browser_credentials import plugin as plugin_mod
    from test_inventory import FakeBackend, meta
    from test_plugin import FakeCtx
    fake.add_item("example-v0", title="example item", user="example-user", password="x", host="example.invalid")
    local = FakeBackend("local", [meta("https://example.invalid", "example-user@example.com"),
                                  meta("https://other.invalid", "example-user@example.com")])
    monkeypatch.setattr(inventory, "core_backends", lambda: [local])
    root = tmp_path / "hermes"
    root.mkdir()
    settings: dict = {}
    s = plugin_mod.BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(root),
                               settings=lambda k, d: settings.get(k, d), check_store=lambda h, r: {})
    s.test_settings, s.test_root = settings, root
    return s


def audit(root):
    p = root / "logs" / "secure-input.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_logout_removes_the_listed_cookies_and_says_how_many(svc, fake):
    listed = json.loads(svc.tool_inventory({"site": "example.invalid"}))["sessions"]["aside"]["sites"][0]
    assert [p["count"] for p in listed["profiles"]] == [4, 1]
    text = svc.command("logout example.invalid", platform="slack")
    assert text.splitlines()[0] == "`example.invalid` 세션 지우기 결과입니다."
    assert "- Aside 브라우저: 쿠키 5개를 지웠습니다(`example-main` 4개, `example-work` 1개)." in text
    assert ("이 사이트에 저장된 로그인이 아직 2개 남아 있습니다(Hermes vault 1개, Aside 금고 1개). "
            "이 명령은 저장된 로그인을 지우지 않습니다.") in text
    after = json.loads(svc.tool_inventory({"site": "example.invalid"}))["sessions"]["aside"]
    # no live cookie is left in any profile: the site is counted but no longer listed (docs/protocol.md 11.15)
    assert after["sites"] == [] and after["sites_checked"] == 1
    assert fake.cookie_hosts("Profile 1") == ["other.invalid"]
    lines = [ln for ln in audit(svc.test_root) if ln["event"] == "session_logout"]
    assert len(lines) == 1
    line = lines[0]
    assert line["kind"] == "session_logout" and line["requester"]["type"] == "user"
    assert line["detail"] == {"site": "example.invalid", "aside_status": "ok", "aside_cookies": 5,
                              "session_files": 0}
    from browser_credentials.audit import AUDIT_FIELDS
    assert tuple(line) == AUDIT_FIELDS


def test_logout_with_the_setting_off_removes_no_aside_cookie(svc, fake):
    svc.test_settings["aside_cookie_logout"] = False
    text = svc.command("logout example.invalid", platform="slack")
    assert text.splitlines()[0] == "`example.invalid` 세션 지우기 결과입니다."  # nothing was removed: no 지웠습니다
    assert "- Aside 브라우저: 설정 aside_cookie_logout이 꺼져 있어 지우지 않았습니다." in text
    assert fake.repl_calls() == []
    assert "example.invalid" in fake.cookie_hosts("Profile 1")


def test_logout_of_a_site_with_a_cookie_file_only_shows_first_then_moves_it_to_the_trash(svc, fake, tmp_path):
    kept = tmp_path / "files" / "example_session.json"
    kept.parent.mkdir()
    kept.write_text("hermes-secure-input-test-cookie-file-canary")
    svc.test_settings["session_files"] = [{"id": "example-a", "path": str(kept), "site": "example.invalid",
                                           "jobs": ["example_job"]}]
    before = fake.cookie_hosts("Default")
    text = svc.command("logout example.invalid", platform="slack")
    assert text.splitlines()[0] == "아직 아무것도 지우지 않았습니다. `--confirm`을 붙여 다시 부르면 아래를 지웁니다."
    assert "- Aside 브라우저 쿠키 5개(`example-main` 4개, `example-work` 1개)" in text
    assert "- 쿠키 파일 `example_session.json`: 휴지통으로 옮깁니다. 이 파일을 쓰는 예약 작업 `example_job`이(가) " \
           "다시 로그인할 때까지 멈춥니다." in text
    assert "!browser-credentials logout example.invalid --confirm" in text
    assert kept.exists() and fake.cookie_hosts("Default") == before and fake.repl_calls() == []
    assert [ln for ln in audit(svc.test_root) if ln["event"] == "session_logout"] == []
    trash = tmp_path / "trash"
    svc.trash_dir = trash
    text = svc.command("logout example.invalid --confirm", platform="slack")
    assert not kept.exists() and (trash / "example_session.json").read_text().endswith("canary")
    assert "- 쿠키 파일: `example_session.json`을(를) 휴지통으로 옮겼습니다. 예약 작업 `example_job`은(는) " \
           "다시 로그인할 때까지 멈춥니다." in text
    line = [ln for ln in audit(svc.test_root) if ln["event"] == "session_logout"][0]
    assert line["detail"]["session_files"] == 1 and "example_session" not in json.dumps(line)


def test_moving_to_the_trash_never_overwrites(tmp_path):
    trash = tmp_path / "trash"
    trash.mkdir()
    (trash / "example.json").write_text("old")
    src = tmp_path / "example.json"
    src.write_text("new")
    dest = sessions.move_to_trash(src, trash)
    assert dest != trash / "example.json" and dest.read_text() == "new" and (trash / "example.json").read_text() == "old"


def test_logout_answer_survives_the_slack_adapter_formatting(svc, tmp_path):
    from plugins.platforms.slack.adapter import SlackAdapter
    kept = tmp_path / "example_session_file.json"
    kept.write_text("x")
    svc.test_settings["session_files"] = [{"id": "example-a", "path": str(kept), "site": "example.invalid",
                                           "jobs": ["example_job_name"]}]
    for raw in ("logout example.invalid", "logout example.invalid --confirm"):
        svc.trash_dir = tmp_path / "trash"
        sent = SlackAdapter.__new__(SlackAdapter).format_message(svc.command(raw, platform="slack"))
        for shown in ("`example.invalid`", "`example_session_file.json`", "`example_job_name`"):
            assert shown in sent, (raw, shown)


def test_no_agent_tool_can_log_out():
    """docs/protocol.md 11.15: logout is a user command only; no registered tool has a session or logout argument."""
    from browser_credentials import plugin as plugin_mod

    class Ctx:
        profile_name = "default"
        plugin_id = "browser-credentials"
        tools: list = []

        def register_tool(self, **kw):
            self.tools.append(kw)

        def __getattr__(self, name):
            return lambda *a, **k: None

    ctx = Ctx()
    plugin_mod.register(ctx)
    text = json.dumps([t["schema"] for t in ctx.tools]).lower()
    assert ctx.tools and "logout" not in text and "cookie" not in text
    assert not any("session" in t["name"] for t in ctx.tools)


def test_marks_need_rc_zero_one_done_one_deleted_and_nothing_left(monkeypatch):
    def run(marks, rc=0, timed_out=False):
        monkeypatch.setattr(aside, "run_statement", lambda cli, line, **kw: {"marks": marks, "rc": rc,
                                                                               "timed_out": timed_out})
        return sessions._remove_in(sessions.BrowserProfile("p", "Default", "u0"), "example.invalid")
    ok = {"DELETED": ["2"], "LEFT": ["0"], "DONE": ["ok"]}
    assert run(ok) == {"profile": "p", "status": "ok", "deleted": 2, "parents": {}}
    assert run(ok, rc=1)["status"] == "failed"
    assert run(ok, timed_out=True)["status"] == "failed"
    assert run(dict(ok, DONE=["ok", "ok"]))["status"] == "failed"
    assert run(dict(ok, ERR=["err"]))["status"] == "failed"
    assert run(dict(ok, DELETED=["?"]))["status"] == "failed"
    assert run(dict(ok, LEFT=["1"])) == {"profile": "p", "status": "left", "deleted": 2, "parents": {}}


# --- 4. parent-domain cookies are named in the answer (operator decision 2026-12-06) -------------------------
#
# The wide rule stays: ``logout app.example.invalid`` also removes ``.example.invalid`` cookies. The answer (and the
# preview before ``--confirm``) says how many of them, under which parent domain, and that other sites of that
# domain may need a new login. No line when there are none.

PARENT_LINE_DONE = ("- 상위 도메인 쿠키: `example.invalid` 1개도 지웠습니다. "
                    "같은 도메인의 다른 사이트도 다시 로그인해야 할 수 있습니다.")
PARENT_LINE_PREVIEW = ("- 이 가운데 상위 도메인 쿠키: `example.invalid` 1개. "
                       "같은 도메인의 다른 사이트도 다시 로그인해야 할 수 있습니다.")


@pytest.mark.parametrize("site,parents", [
    ("example.invalid", []),
    ("app.example.invalid", ["example.invalid"]),
    ("a.b.example.invalid", ["b.example.invalid", "example.invalid"]),
    ("127.0.0.1", []),
])
def test_parent_domains_of_a_site(site, parents):
    assert sessions.parent_domains(site) == parents


@pytest.mark.parametrize("host_key,site,parent", [
    (".example.invalid", "app.example.invalid", "example.invalid"),
    ("example.invalid", "app.example.invalid", None),       # not a domain cookie: not sent, not matched
    ("app.example.invalid", "app.example.invalid", None),
    (".app.example.invalid", "app.example.invalid", None),  # the site's own domain cookie is not a parent's
    ("x.app.example.invalid", "app.example.invalid", None),
    (".b.example.invalid", "a.b.example.invalid", "b.example.invalid"),
    (".EXAMPLE.INVALID.", "app.example.invalid", "example.invalid"),
    (".invalid", "app.example.invalid", None),
    (".other.invalid", "app.example.invalid", None),
])
def test_parent_of_a_cookie(host_key, site, parent):
    assert sessions.parent_of(host_key, site) == parent
    if parent is not None:
        assert sessions.cookie_matches(host_key, site)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_statement_parent_rule_is_the_python_rule():
    cases = [m for m in test_parent_of_a_cookie.pytestmark if m.name == "parametrize"][0].args[1]
    prog = sessions.match_js() + "\nconst cases = " + json.dumps(
        [[k, s, sessions.parent_domains(s)] for k, s, _p in cases]) + ";\n" \
        "console.log(JSON.stringify(cases.map(([k, s, ps]) => __parentAt(ps)(k))));"
    out = subprocess.run([str(NODE), "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    want = [sessions.parent_domains(s).index(p) if p else -1 for _k, s, p in cases]
    assert json.loads(out.stdout) == want


def test_statement_prints_one_parent_mark_per_parent_domain():
    line = sessions.logout_statement("a.b.example.invalid")
    assert '["b.example.invalid", "example.invalid"]' in line and "'M_PARENT:'" in line


def test_removal_counts_parent_domain_cookies(fake, tmp_path):
    got = sessions.remove_aside_cookies("app.example.invalid", lock_path=tmp_path / "aside.lock")
    assert got["status"] == "ok" and got["deleted"] == 2
    assert got["parents"] == {"example.invalid": 1}
    assert got["profiles"][0]["parents"] == {"example.invalid": 1}
    assert got["profiles"][1]["parents"] == {}
    assert sessions.remove_aside_cookies("example.invalid", lock_path=tmp_path / "aside.lock")["parents"] == {}


def test_parent_marks_need_one_number_for_every_parent_domain(monkeypatch):
    def run(marks):
        monkeypatch.setattr(aside, "run_statement", lambda cli, line, **kw: {"marks": marks, "rc": 0,
                                                                               "timed_out": False})
        return sessions._remove_in(sessions.BrowserProfile("p", "Default", "u0"), "a.b.example.invalid")
    ok = {"DELETED": ["3"], "LEFT": ["0"], "DONE": ["ok"], "PARENT": ["0_1", "1_2"]}
    assert run(ok) == {"profile": "p", "status": "ok", "deleted": 3,
                       "parents": {"b.example.invalid": 1, "example.invalid": 2}}
    assert run(dict(ok, PARENT=["0_1", "1_0"]))["parents"] == {"b.example.invalid": 1}
    for bad in (["0_1"], ["0_1", "0_2"], ["0_1", "1_2", "2_0"], ["0_1", "?"], []):
        assert run(dict(ok, PARENT=bad))["status"] == "failed", bad
    assert run({k: v for k, v in ok.items() if k != "PARENT"})["status"] == "failed"


def test_logout_answer_names_parent_domain_cookies(svc, fake):
    text = svc.command("logout app.example.invalid", platform="slack")
    assert "- Aside 브라우저: 쿠키 2개를 지웠습니다(`example-main` 2개, `example-work` 0개)." in text
    assert PARENT_LINE_DONE in text.splitlines()


def test_logout_answer_has_no_parent_line_without_parent_domain_cookies(svc, fake):
    text = svc.command("logout example.invalid", platform="slack")
    assert "상위 도메인" not in text


def test_logout_preview_names_parent_domain_cookies(svc, fake, tmp_path):
    kept = tmp_path / "example_app_session.json"
    kept.write_text("x")
    svc.test_settings["session_files"] = [{"id": "example-a", "path": str(kept), "site": "app.example.invalid"}]
    text = svc.command("logout app.example.invalid", platform="slack")
    assert "- Aside 브라우저 쿠키 2개(`example-main` 2개, `example-work` 0개)" in text
    assert PARENT_LINE_PREVIEW in text.splitlines()
    assert fake.repl_calls() == []
    svc.test_settings["session_files"][0]["site"] = "example.invalid"
    text = svc.command("logout example.invalid", platform="slack")
    assert text.startswith("아직 아무것도 지우지 않았습니다.") and "상위 도메인" not in text


def test_parent_line_survives_the_slack_adapter_formatting(svc, fake, tmp_path):
    from plugins.platforms.slack.adapter import SlackAdapter
    fmt = SlackAdapter.__new__(SlackAdapter).format_message
    kept = tmp_path / "example_app_session.json"
    kept.write_text("x")
    svc.test_settings["session_files"] = [{"id": "example-a", "path": str(kept), "site": "app.example.invalid"}]
    assert PARENT_LINE_PREVIEW in fmt(svc.command("logout app.example.invalid", platform="slack")).splitlines()
    svc.trash_dir = tmp_path / "trash"
    assert PARENT_LINE_DONE in fmt(svc.command("logout app.example.invalid --confirm", platform="slack")).splitlines()
