"""The "남은 세션" block of ``/browser-credentials list`` and of ``browser_credentials_inventory`` (docs/protocol.md 11.15).

Fakes only: fake Hermes login backends, a fake Aside folder with Chromium-shaped ``Cookies`` files, fake cookie
files. Sites are ``example.invalid`` and ``127.0.0.1``.
"""

from __future__ import annotations

import os

import pytest

from browser_credentials import inventory, sessions

from test_inventory import FakeBackend, meta
from test_sessions import CANARY_VALUE, NOW, chrome_us

FILE_CANARY = "hermes-secure-input-test-cookie-file-canary"


@pytest.fixture
def world(tmp_path, monkeypatch):
    from helpers.fake_aside import make_fake_aside
    f = make_fake_aside(tmp_path / "aside")
    f.add_profile(0, profile_id="example-profile-0", profile_path="Default", label="example_main", vault="example-v0")
    f.add_profile(1, profile_id="example-profile-1", profile_path="Profile 1", label="example-work", vault=None)
    f.add_item("example-v0", title="example item", user="example-user", password="x", host="app.example.invalid")
    for host in (".example.invalid", "app.example.invalid", "127.0.0.1", "other.invalid"):
        f.add_cookie("Default", host, expires_utc=chrome_us(NOW + 86400), value=CANARY_VALUE)
    f.add_cookie("Profile 1", "127.0.0.1", expires_utc=0, value=CANARY_VALUE)
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    kept = tmp_path / "files" / "example_session.json"
    kept.parent.mkdir()
    kept.write_text(FILE_CANARY)
    os.utime(kept, (NOW, NOW))
    files = sessions.parse_session_files([{"id": "example-a", "path": str(kept), "site": "example.invalid",
                                           "jobs": ["example_job"]}])
    local = FakeBackend("local", [meta("https://127.0.0.1:8443", "example-user@example.com")])
    deps = inventory.Deps(profile="default", hermes_root=str(tmp_path / "hermes"), security_path=str(tmp_path / "no"),
                          keychain_dir=str(tmp_path / "no-kc"), lock_probe=lambda p: "missing",
                          backends=lambda: [local], session_files=files, browser_kept=lambda: False,
                          sessions_now=NOW, enabled=frozenset({"hermes_vault", "aside_vault"}))
    return f, deps


def test_list_result_carries_the_sessions_block_for_the_saved_login_sites(world):
    _f, deps = world
    out = inventory.build(deps)
    block = out["sessions"]
    assert out == inventory.public(out)
    sites = {s["site"]: [p["count"] for p in s["profiles"]] for s in block["aside"]["sites"]}
    # Hermes vault's 127.0.0.1 login and the Aside vault's app.example.invalid item; a profile with no live cookie
    # for a site is left out of that site (example-work has none for app.example.invalid)
    assert sites == {"127.0.0.1": [1, 1], "app.example.invalid": [2]}
    assert block["aside"]["sites_checked"] == 2 and block["aside"]["unreadable_profiles"] == []
    assert block["files"] == [{"id": "example-a", "name": "example_session.json", "site": "example.invalid",
                               "jobs": ["example_job"], "status": "ok", "saved_at": sessions.local_text(NOW)}]
    assert block["hermes_browser_kept"] is False
    text = repr(out)
    assert CANARY_VALUE not in text and FILE_CANARY not in text


def test_list_leaves_out_empty_rows_and_names_an_unreadable_profile_once(world):
    f, deps = world
    f.cookie_db("Profile 1").write_bytes(b"not a sqlite file")
    deps.backends = lambda: [FakeBackend("local", [meta("https://127.0.0.1:8443", "example-user@example.com"),
                                                   meta("https://nothing.invalid", "example-user@example.com")])]
    out = inventory.build(deps)
    a = out["sessions"]["aside"]
    assert out == inventory.public(out)
    # nothing.invalid has no live cookie in any profile: counted, not listed; example-work is named once, not per site
    assert [s["site"] for s in a["sites"]] == ["127.0.0.1", "app.example.invalid"]
    assert a["sites_checked"] == 3
    assert a["unreadable_profiles"] == ["example-work"]
    assert all(p["status"] == "ok" and p["count"] for s in a["sites"] for p in s["profiles"])
    text = inventory.slack_text(out, prefix="!")
    assert "[Aside 브라우저] 로그인이 저장된 사이트 3곳 중 세션이 남은 곳 2곳" in text
    assert "- 쿠키 파일을 읽지 못한 브라우저 프로필 1개: `example-work`" in text
    assert "확인 못 함" not in text


def test_logout_preview_still_reads_every_profile(world):
    # the list view is the list's only; aside_cookies (the logout preview's source) keeps one row per profile
    got = sessions.aside_cookies(["app.example.invalid"], now=NOW)
    assert [p["profile"] for p in got["sites"][0]["profiles"]] == ["example_main", "example-work"]
    assert [p["count"] for p in got["sites"][0]["profiles"]] == [2, 0]


def test_site_filter_keeps_only_that_site(world):
    _f, deps = world
    out = inventory.build(deps, site="127.0.0.1")
    assert [s["site"] for s in out["sessions"]["aside"]["sites"]] == ["127.0.0.1"]
    assert out["sessions"]["files"] == []


def test_public_drops_fields_outside_the_allow_list():
    raw = {"success": True, "profile": "default", "stores": [], "sessions": {
        "aside": {"status": "ok", "reason": None, "x": CANARY_VALUE, "sites_checked": 4,
                  "unreadable_profiles": ["q", 7, {"v": CANARY_VALUE}], "sites": [
            {"site": "example.invalid", "x": 1, "profiles": [{"profile": "p", "status": "ok", "count": 1,
                                                             "no_expiry": 0, "latest_expiry": None,
                                                             "value": CANARY_VALUE}]}]},
        "files": [{"id": "example-a", "name": "n", "site": "example.invalid", "jobs": ["j"], "status": "ok",
                   "saved_at": None, "path": "/secret/path"}],
        "hermes_browser_kept": True, "extra": CANARY_VALUE}}
    out = inventory.public(raw)["sessions"]
    assert CANARY_VALUE not in repr(out) and "/secret/path" not in repr(out)
    assert out["aside"]["sites"][0]["profiles"][0] == {"profile": "p", "status": "ok", "count": 1, "no_expiry": 0,
                                                       "latest_expiry": None}
    assert out["aside"]["sites_checked"] == 4 and out["aside"]["unreadable_profiles"] == ["q"]
    assert inventory.public({"success": True})["sessions"] is None


def test_slack_text_shows_the_sessions_block(world):
    _f, deps = world
    text = inventory.slack_text(inventory.build(deps), prefix="!")
    assert "남은 세션" in text
    assert "[Aside 브라우저] 로그인이 저장된 사이트 2곳 중 세션이 남은 곳 2곳" in text
    assert ("- `127.0.0.1`: `example_main` 1개(가장 늦은 만료 " + sessions.expiry_text(chrome_us(NOW + 86400))
            + "), `example-work` 1개(만료 없는 세션 쿠키 1개)") in text
    assert "- `example_session.json`: 사이트 `example.invalid`, 저장 " + sessions.local_text(NOW) \
        + ", 쓰는 예약 작업 `example_job`" in text
    assert "사이트의 세션을 지우려면 `!browser-credentials logout <사이트>`" in text
    assert "보관되도록" not in text


def test_slack_text_says_when_the_hermes_browser_keeps_cookies_and_when_aside_is_missing(world, monkeypatch, tmp_path):
    _f, deps = world
    deps.browser_kept = lambda: True
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_HOME", str(tmp_path / "none"))
    text = inventory.slack_text(inventory.build(deps), prefix="!")
    assert "[Hermes 브라우저] 고정 프로필 폴더를 쓰도록 설정되어 쿠키가 보관됩니다" in text
    assert "[Aside 브라우저] Aside가 없습니다" in text


def test_plugin_reads_session_files_and_the_hermes_browser_setting(world, tmp_path, monkeypatch):
    import json
    from browser_credentials import plugin as plugin_mod
    from test_plugin import FakeCtx
    kept = tmp_path / "files" / "example_session.json"
    settings = {"session_files": [{"id": "example-a", "path": str(kept), "site": "example.invalid",
                                   "jobs": ["example_job"]}, {"id": "BAD"}]}
    monkeypatch.setattr(inventory, "core_backends", lambda: [])
    monkeypatch.setattr(sessions, "hermes_browser_kept", lambda: True)
    root = tmp_path / "hermes"
    root.mkdir()
    svc = plugin_mod.BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(root),
                                 settings=lambda k, d: settings.get(k, d), check_store=lambda h, r: {})
    out = json.loads(svc.tool_inventory({}))
    assert [f["id"] for f in out["sessions"]["files"]] == ["example-a"]
    assert out["sessions"]["hermes_browser_kept"] is True


def test_hermes_browser_kept_follows_the_core_setting(monkeypatch):
    import types
    mod = types.ModuleType("tools.browser_session_cloud")
    monkeypatch.setitem(__import__("sys").modules, "tools.browser_session_cloud", mod)
    mod.user_data_dir = lambda: "/tmp/example-kept-profile"
    assert sessions.hermes_browser_kept() is True
    mod.user_data_dir = lambda: ""
    assert sessions.hermes_browser_kept() is False
    mod.user_data_dir = lambda: (_ for _ in ()).throw(RuntimeError("x"))
    assert sessions.hermes_browser_kept() is None


def test_sessions_text_survives_the_slack_adapter_formatting(world):
    from plugins.platforms.slack.adapter import SlackAdapter
    _f, deps = world
    text = inventory.slack_text(inventory.build(deps), prefix="!")
    sent = SlackAdapter.__new__(SlackAdapter).format_message(text)
    for shown in ("`127.0.0.1`", "`example_main`", "`example_session.json`", "`example.invalid`", "`example_job`",
                  "`!browser-credentials logout <사이트>`"):
        assert shown in sent, shown
    assert "&lt;" not in sent
