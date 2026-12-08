"""The Bitwarden row of login requests before any link (contract 6-1 card 3): whether the page offers it, the
refusals before a server starts (``bitwarden_locked``, ``bw_not_found``, ``bitwarden_backend_off``) and the check
tool's ``bitwarden`` row (a count, never a login id or an item id).

The session key is Hermes' own (``agent.vault_backends.unlock``), set in this process the way the core's unlock
sets it. ``bw`` is the fake of ``helpers.fake_bw``.
"""

from __future__ import annotations

import json

import pytest

from helpers.fake_bw import login_item
from browser_credentials import bitwarden_precheck
from test_plugin import env  # noqa: F401  (fixture reuse)
from test_store_bitwarden import ORIGIN, SESSION, BwWorld

LOCKED_NOTE = ("Bitwarden 금고가 잠겨 있어 링크를 만들지 않았습니다. `browser_credentials_unlock`을 `target` "
               "`bitwarden`으로 불러 금고를 연 뒤 다시 요청하세요.")


@pytest.fixture
def core_session():
    """Puts the fake session key in Hermes' own token store for this profile, as the core's unlock does."""
    from agent.vault_backends import unlock

    def put(token=SESSION):
        assert unlock.store_session_token("bitwarden", token)
    yield put
    unlock.lock("bitwarden")


@pytest.fixture
def world(tmp_path, monkeypatch):
    return BwWorld(tmp_path, monkeypatch)


def login_args(**over) -> dict:
    args = {"kind": "login", "purpose": "관리자 페이지 점검", "label": "browser-credentials-test-login", "origin": ORIGIN}
    args.update(over)
    return args


def refused_before_link(svc, hermes_root, fake_tailscale, res) -> None:
    assert res["success"] is False and res["request_id"] is None
    assert svc.ctx.posts == [] and svc.fake_slack.calls == []
    assert not list(hermes_root.rglob("secure-input/active/*.json"))
    assert not any(c and c[0] == "serve" for c in fake_tailscale.calls())


def test_bitwarden_precheck_words_and_note():
    assert (bitwarden_precheck.LOCKED, bitwarden_precheck.NOT_FOUND, bitwarden_precheck.BACKEND_OFF) == \
        ("bitwarden_locked", "bw_not_found", "bitwarden_backend_off")
    assert bitwarden_precheck.NOTES["bitwarden_locked"] == LOCKED_NOTE
    assert set(bitwarden_precheck.NOTES) == {"bitwarden_locked", "bw_not_found", "bitwarden_backend_off"}


# --- refusals before the link -----------------------------------------------------------------------------

def test_bitwarden_locked_refuses_before_link(env, world, hermes_root, fake_tailscale):  # noqa: F811
    svc = env()
    res = json.loads(svc.tool_request(login_args(stores=[{"store": "bitwarden"}])))
    refused_before_link(svc, hermes_root, fake_tailscale, res)
    assert res["error_code"] == "bitwarden_locked" and res["note"] == LOCKED_NOTE
    assert world.fake.calls() == []


def test_bw_not_found_refuses_before_link(env, world, hermes_root, fake_tailscale, core_session, monkeypatch):  # noqa: F811
    core_session()
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    svc = env()
    res = json.loads(svc.tool_request(login_args(stores=[{"store": "bitwarden"}])))
    refused_before_link(svc, hermes_root, fake_tailscale, res)
    assert res["error_code"] == "bw_not_found" and res["note"] == bitwarden_precheck.NOTES["bw_not_found"]


def test_backend_off_refuses_before_link(env, world, hermes_root, fake_tailscale, core_session, monkeypatch):  # noqa: F811
    core_session()
    monkeypatch.setattr(bitwarden_precheck, "backend_off", lambda: True)
    svc = env()
    res = json.loads(svc.tool_request(login_args(stores=[{"store": "bitwarden"}])))
    refused_before_link(svc, hermes_root, fake_tailscale, res)
    assert res["error_code"] == "bitwarden_backend_off"
    assert res["note"] == bitwarden_precheck.NOTES["bitwarden_backend_off"]


def test_backend_off_reads_the_core_setting(tmp_path, monkeypatch):
    home = tmp_path / "home-off"
    home.mkdir()
    (home / "config.yaml").write_text("vault:\n  bitwarden:\n    enabled: false\n")
    monkeypatch.setenv("HERMES_HOME", str(home))
    assert bitwarden_precheck.backend_off() is True
    (home / "config.yaml").write_text("vault:\n  bitwarden:\n    binary_path: ''\n")
    import os
    os.utime(home / "config.yaml", (1, 1))
    assert bitwarden_precheck.backend_off() is False


def test_only_bitwarden_in_the_setting_refuses_when_locked(world, hermes_root, static_dir, fake_tailscale):
    from test_plugin import make_plugin
    svc = make_plugin(hermes_root, static_dir, fake_tailscale, settings={"enabled_stores": ["bitwarden"]})
    res = json.loads(svc.tool_request(login_args()))
    assert res["success"] is False and res["error_code"] == "bitwarden_locked" and res["note"] == LOCKED_NOTE
    assert svc.ctx.posts == []


# --- whether the page offers the row ----------------------------------------------------------------------

def _rows(svc, **over):
    spec, note, _info = svc._spec_from_args(login_args(**over), purpose="p", label="l", request=True)
    assert note is None, note
    return [(r["store"], r["selected"]) for r in spec.stores]


def test_bitwarden_row_not_offered_when_locked_and_not_chosen(env, world):  # noqa: F811
    svc = env()
    assert _rows(svc) == [("hermes_vault", True)]
    assert world.fake.calls() == []


def test_bitwarden_row_offered_off_when_open_and_not_chosen(env, world, core_session):  # noqa: F811
    core_session()
    svc = env()
    assert _rows(svc) == [("hermes_vault", True), ("bitwarden", False)]
    assert _rows(svc, stores=[{"store": "bitwarden"}]) == [("hermes_vault", False), ("bitwarden", True)]


def test_bitwarden_row_not_offered_without_bw_or_with_the_backend_off(env, world, core_session, monkeypatch):  # noqa: F811
    core_session()
    svc = env()
    monkeypatch.setattr(bitwarden_precheck, "backend_off", lambda: True)
    assert _rows(svc) == [("hermes_vault", True)]
    monkeypatch.setattr(bitwarden_precheck, "backend_off", lambda: False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert _rows(svc) == [("hermes_vault", True)]


def test_a_setting_without_bitwarden_never_offers_it(world, hermes_root, static_dir, fake_tailscale, core_session):
    from test_plugin import make_plugin
    core_session()
    svc = make_plugin(hermes_root, static_dir, fake_tailscale, settings={"enabled_stores": ["hermes_vault"]})
    assert _rows(svc) == [("hermes_vault", True)]


# --- the check tool -----------------------------------------------------------------------------------------

def test_check_tool_reports_bitwarden_count_without_ids(env, world, core_session):  # noqa: F811
    core_session()
    world.fake.add_item(login_item("first", ORIGIN, "browser-credentials-test-one@example.invalid", "pw-one"))
    world.fake.add_item(login_item("second", ORIGIN + "/login", "browser-credentials-test-two@example.invalid",
                                   "pw-two"))
    world.fake.add_item(login_item("elsewhere", "https://other.example.invalid", "browser-credentials-test-three",
                                   "pw-three"))
    svc = env()
    raw = svc.tool_check({"kind": "login", "origin": ORIGIN})
    out = json.loads(raw)
    line = {"store": "bitwarden", "available": True, "reason": None, "exists": True, "count": 2}
    assert out["bitwarden"] == line
    row = next(r for r in out["stores"] if r["store"] == "bitwarden")  # the offered row says the same
    assert {k: row[k] for k in line} == line
    for secret in ("browser-credentials-test-one", "browser-credentials-test-two", "browser-credentials-test-1",
                   "browser-credentials-test-2", "pw-one", "pw-two", SESSION):
        assert secret not in raw
    assert all(not a or a[0] not in ("create", "edit") for a in world.fake.item_commands())


def test_check_tool_reports_a_locked_bitwarden_without_calling_bw(env, world):  # noqa: F811
    svc = env()
    out = json.loads(svc.tool_check({"kind": "login", "origin": ORIGIN}))
    assert out["bitwarden"] == {"store": "bitwarden", "available": False, "reason": "bitwarden_locked",
                                "exists": None, "count": None}
    assert [r["store"] for r in out["stores"]] == ["hermes_vault"]  # the page would not offer the row
    assert world.fake.calls() == []


def test_check_tool_zero_logins_is_exists_false(env, world, core_session):  # noqa: F811
    core_session()
    svc = env()
    line = json.loads(svc.tool_check({"kind": "login", "origin": ORIGIN}))["bitwarden"]
    assert line["available"] is True and line["exists"] is False and line["count"] == 0


def test_check_tool_has_no_bitwarden_line_where_the_setting_leaves_it_out(world, hermes_root, static_dir,
                                                                          fake_tailscale):
    from test_plugin import make_plugin
    svc = make_plugin(hermes_root, static_dir, fake_tailscale, settings={"enabled_stores": ["hermes_vault"]})
    assert "bitwarden" not in json.loads(svc.tool_check({"kind": "login", "origin": ORIGIN}))
