"""Seam 3: one list. ``/browser-credentials list`` shows, together and filtered by ``enabled_stores``: (가) each login's last
use and uses of the last 30 days, (나) where it may be used and "approval needed", (다) the remaining sessions, and
(라) the refused attempts on top. A login in a store outside the setting appears in none of them; a wrong setting
makes the whole list the setting-error answer.

Fakes only: fake login backends, a fake Aside folder, the fake ``security``. Sites are ``*.example.invalid`` and
``127.0.0.1``.
"""

from __future__ import annotations

import pytest

from browser_credentials import inventory, scope, usage
from browser_credentials.plugin import BrowserCredentials
from test_inventory import FakeBackend, default_probe, meta, sec  # noqa: F401  (sec is a fixture)
from test_plugin import FakeCtx
from test_sessions import CANARY_VALUE, NOW, chrome_us

HIDDEN_SITE = "https://127.0.0.1:8443"  # a Hermes vault login: outside [aside_vault, bitwarden]
SHOWN_SITE = "https://bw.example.invalid"  # a Bitwarden login: inside


@pytest.fixture
def world(sec, hermes_root, tmp_path, monkeypatch):  # noqa: F811
    from helpers.fake_aside import make_fake_aside
    from browser_credentials import plugin as plugin_mod
    f = make_fake_aside(tmp_path / "aside")
    f.add_profile(0, profile_id="example-profile-0", profile_path="Default", label="example_main", vault="example-v0")
    f.add_item("example-v0", title="example item", user="example-user", password="***", host="app.example.invalid")
    for host in ("127.0.0.1", "bw.example.invalid", "app.example.invalid"):
        f.add_cookie("Default", host, expires_utc=chrome_us(NOW + 86400), value=CANARY_VALUE)
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "UEXAMPLE1")
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(sec.kc_dir))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(sec.path))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", default_probe("unlocked", sec))
    hidden = meta(HIDDEN_SITE, "hidden-user@example.invalid")
    shown = meta(SHOWN_SITE, "shown-user@example.invalid")
    monkeypatch.setattr(inventory, "core_backends", lambda: [FakeBackend("local", [hidden]),
                                                             FakeBackend("bitwarden", [shown])])

    def build(settings):
        svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root),
                          settings=lambda k, d: settings.get(k, d))
        items = {"hidden": {"handle": hidden.id, "backend": "local", "origin": HIDDEN_SITE, "kind": "login",
                            "identifier": hidden.identifier},
                 "shown": {"handle": shown.id, "backend": "bitwarden", "origin": SHOWN_SITE, "kind": "login",
                           "identifier": shown.identifier}}
        for item in items.values():
            usage.record(svc, item=item, outcome="ok", via="login_tool", requester=svc.requester("agent"))
        usage.record(svc, item=items["hidden"], outcome="refused", via="login_tool", requester=svc.requester("agent"),
                     reason="store_disabled")
        user = {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}
        scope.save(svc.hermes_root(), "default", {"version": 1, "logins": {
            scope.login_key(i): dict(scope.new_entry(i), allow=[user], approval_required=(n == "shown"))
            for n, i in items.items()}})
        return svc

    return build


def test_the_list_has_the_four_parts_and_nothing_of_a_store_outside_the_setting(world):
    svc = world({"enabled_stores": ["aside_vault", "bitwarden"]})
    text = svc.command("list", platform="slack")
    head = text.split("\n\n")[0]
    assert "거절된 시도 1건" in head  # (라) on top
    assert "bw.example.invalid" in text and "sh***@example.invalid" in text
    assert "최근 30일 1회" in text  # (가)
    assert "승인 필요" in text  # (나)
    assert "남은 세션" in text and "app.example.invalid" in text  # (다): the Aside vault item's site
    assert "127.0.0.1" not in text and "hi***" not in text  # the Hermes vault login nowhere
    assert CANARY_VALUE not in text


def test_a_wrong_setting_makes_the_whole_list_the_setting_error(world):
    svc = world({"enabled_stores": "aside_vault"})
    text = svc.command("list", platform="slack")
    assert "설정 오류" in text and "`enabled_stores`" in text
    for part in ("거절된 시도", "최근 30일", "승인 필요", "남은 세션", "bw.example.invalid"):
        assert part not in text
