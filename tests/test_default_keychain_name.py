"""The name of the Mac's default keychain for an allow-list item (docs/protocol.md 3.1 ``target.keychain``, 8.4).

An allow-list item (``listed: true``) is written to the default keychain ``security default-keychain`` names. The
page shows that keychain's name under the same caption as the plugin's own file: ``default_keychain`` is the file
name of that path without a trailing ``.keychain-db`` or ``.keychain``. It is ``None`` when the path could not be
read, for the plugin's own item and for a keychain item without a name. No name is ever assumed.
"""

from __future__ import annotations

import pytest

from browser_credentials.stores import keychain

from test_store_keychain import FILE_FIELDS, fake, kc_kw, req  # noqa: F401 - ``fake`` is the fixture

SVC = "example-like"


def listed_req(value=None):
    return req(value, service=SVC, account=SVC, listed=True)


@pytest.mark.parametrize("path,name", [
    ("/tmp/k/other.keychain-db", "other"),
    ("/tmp/k/legacy.keychain", "legacy"),
    ("/tmp/k/plain-file", "plain-file"),
])
def test_listed_preflight_names_the_default_keychain(fake, path, name):
    fake.set(default_keychain=path)
    res = keychain.preflight(listed_req(), **kc_kw(fake))
    assert res["available"] is True
    assert res["default_keychain"] == name


# --- storage process + real keychain module (only ``security`` replaced) ---------------------------------------

from browser_credentials import storage  # noqa: E402

from test_integration_keychain import python, save_req, sec  # noqa: E402,F401 - fixtures


@pytest.mark.parametrize("path,name", [("/tmp/k/other.keychain-db", "other"), ("/tmp/k/legacy.keychain", "legacy")])
def test_storage_check_line_and_save_row_carry_the_default_keychain_name(python, sec, hermes_root, canary,
                                                                         path, name):
    sec.set(default_keychain=path)
    out = storage.run_storage(str(python), hermes_root, save_req(canary, service=SVC, account=SVC, listed=True))
    assert out["preflight"]["keychain"]["default_keychain"] == name
    row = out["stores"]["keychain"]
    assert row["saved"] is True
    assert row["default_keychain"] == name
    assert row["keychain_file"] is None


# --- reading the default keychain fails: no name -----------------------------------------------------------------

@pytest.mark.parametrize("how", ["rc", "empty", "timeout"])
def test_listed_preflight_without_a_readable_default_keychain_has_no_name(fake, monkeypatch, how):
    if how == "rc":
        fake.set(default_rc=50)
    elif how == "empty":
        fake.set(default_keychain="")
    else:
        monkeypatch.setattr(keychain, "_run", lambda *a, **k: {"rc": None, "out": b"", "timeout": True})
    res = keychain.preflight(listed_req(), **kc_kw(fake))
    assert res["available"] is False
    assert res.get("default_keychain") is None


def test_own_item_preflight_and_save_have_no_default_keychain_name(fake):
    res = keychain.preflight(req(), **kc_kw(fake))
    assert res["available"] is True and res.get("default_keychain") is None
    row = keychain.save(req("fake-value-1"), **kc_kw(fake))
    assert row["saved"] is True
    assert row["default_keychain"] is None
    assert row["keychain_file"] == FILE_FIELDS["keychain_file"]


def test_listed_save_names_the_keychain_its_preflight_read(fake):
    fake.set(default_keychain="/tmp/k/other.keychain-db")
    assert keychain.preflight(listed_req(), **kc_kw(fake))["available"] is True
    row = keychain.save(listed_req("fake-value-2"), **kc_kw(fake))
    assert row["saved"] is True
    assert row["default_keychain"] == "other" and row["keychain_file"] is None


# --- server: the open answer's target.keychain.default_keychain -----------------------------------------------

from test_server_stores import FakeStorage, harness  # noqa: E402


def test_open_answer_names_the_default_keychain_of_a_listed_item(spec_dict, static_dir):
    store = FakeStorage(preflight={"keychain": {"exists": True, "default_keychain": "other"}})
    h = harness(spec_dict, static_dir, kind="secret", store=store)
    h.ctx.run_create_preflight()
    kc = h.client.open().json()["target"]["keychain"]
    assert kc["listed"] is True
    assert kc["default_keychain"] == "other"
    assert kc["keychain_file"] is None


@pytest.mark.parametrize("line", [{}, {"default_keychain": None}, {"default_keychain": ""},
                                  {"available": False, "reason": "keychain_unavailable", "exists": None}])
def test_open_answer_of_a_listed_item_without_a_name_is_null(spec_dict, static_dir, line):
    h = harness(spec_dict, static_dir, kind="secret", store=FakeStorage(preflight={"keychain": line}))
    h.ctx.run_create_preflight()
    assert h.client.open().json()["target"]["keychain"]["default_keychain"] is None


def test_open_answer_of_the_own_item_and_of_an_unnamed_item_is_null(spec_dict, static_dir):
    named = {"keychain": {"default_keychain": "other"}}
    own = harness(spec_dict, static_dir, store=FakeStorage(preflight=named))
    own.ctx.run_create_preflight()
    kc = own.client.open().json()["target"]["keychain"]
    assert kc["listed"] is False and kc["default_keychain"] is None and kc["keychain_file"] == "hermes-default"
    unnamed = harness(spec_dict, static_dir, env_var="_PRIVATE_KEY", stores=None, store=FakeStorage(preflight=named))
    unnamed.ctx.run_create_preflight()
    kc = unnamed.client.open().json()["target"]["keychain"]
    assert kc["id"] is None and kc["default_keychain"] is None and kc["keychain_file"] is None


# --- the name goes to the page only: never to the tool result, the audit log or Slack -----------------------------

import json  # noqa: E402

from helpers.browser_client import BrowserClient  # noqa: E402
from browser_credentials.notify import SlackNotifier, SlackTarget, TextNotifier  # noqa: E402
from browser_credentials.plugin import BrowserCredentials  # noqa: E402
from browser_credentials.serve import ServeManager  # noqa: E402

from test_integration_keychain import settings_with  # noqa: E402
from test_plugin import FakeCtx, FakeSlack, live_handle, run_bg  # noqa: E402

NAME = "kc-name-canary-7f3a"
ALLOW = [{"id": "example-vault-password", "service": SVC, "account": SVC, "label": "Example Vault 비밀번호",
          "used_by": "Example Vault 자동 잠금 해제 스크립트"}]


def test_default_keychain_name_reaches_the_page_and_nothing_else(hermes_root, static_dir, fake_tailscale, python,
                                                                 sec, canary, monkeypatch):
    sec.set(default_keychain=f"/tmp/k/{NAME}.keychain-db")
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "slack")
    monkeypatch.setenv("HERMES_SESSION_KEY", "agent:main:slack:thread:C1:1795.1")
    monkeypatch.setenv("HERMES_SESSION_USER_ID", "U123")
    ctx, slack = FakeCtx("default"), FakeSlack()
    svc = BrowserCredentials(ctx, notifier_factory=lambda c: SlackNotifier(SlackTarget("C1", "1795.1", slack),
                                                                   TextNotifier(c.post_message)),
                      hermes_root=lambda: str(hermes_root), settings=settings_with(ALLOW),
                      start_kwargs={"static_dir": static_dir, "python": str(python),
                                    "serve": ServeManager(bin=str(fake_tailscale.bin))})
    try:
        t, box = run_bg(svc.tool_request, {"kind": "secret", "purpose": "통합 시험", "label": "시험 비밀값",
                                           "keychain_item": "example-vault-password"})
        c = BrowserClient(live_handle(svc).local_url, timeout=60.0)
        opened = c.open()
        assert opened.status_code == 200, opened.text
        kc = opened.json()["target"]["keychain"]
        assert kc["listed"] is True and kc["default_keychain"] == NAME and kc["keychain_file"] is None
        r = c.submit({"kind": "secret", "target_profile": "default", "value": canary})
        assert r.status_code == 200, r.text
        (row,) = r.json()["result"]["stores"]
        assert row["default_keychain"] == NAME
        t.join(60)
        tool = box["r"]
        assert json.loads(tool)["status"] == "saved"
    finally:
        svc.cancel_all()
    audit = (hermes_root / "logs" / "secure-input.jsonl").read_text()
    slack_text = json.dumps(slack.calls, ensure_ascii=False) + json.dumps(ctx.posts, ensure_ascii=False)
    for where in (tool, audit, slack_text):
        assert NAME not in where
        assert "default_keychain" not in where


# --- docs/protocol.md --------------------------------------------------------------------------------------------

from test_protocol_doc import section, table_rows  # noqa: E402


def test_protocol_3_1_example_and_text_name_the_default_keychain():
    s31 = section("### 3.1")
    assert '"keychain_file": null, "default_keychain": "login"' in s31
    assert "`target.keychain.default_keychain`" in s31
    assert "`security default-keychain`" in s31
    assert "`.keychain-db`" in s31 and "`.keychain`" in s31


def test_protocol_result_row_table_and_check_line_carry_default_keychain():
    rows = {r[0]: r for r in table_rows(section("### 3.2"))}
    assert "`default_keychain`" in rows and rows["`default_keychain`"][1] == "`keychain`"
    s83 = section("### 8.3")
    assert "`default_keychain`" in s83
    assert "`default_keychain`" in section("### 8.4")


def test_protocol_tool_row_keys_still_leave_default_keychain_out():
    from test_protocol_doc import DOC

    (line,) = [ln for ln in DOC.splitlines() if "plugin.TOOL_ROW_KEYS" in ln and "가운데 있는 칸만 남긴" in ln]
    assert "`keychain_created` 가운데" in line and "default_keychain" not in line


def test_protocol_page_table_follows_the_screen_copy_decisions():
    """docs/protocol.md "화면이 보여 줄 것" says what the page says after the screen copy decisions of 2026-11-30."""
    page = section("## 화면이 보여 줄 것")
    rows = [ln for ln in page.splitlines() if ln.startswith("| ")]
    locked = next(r for r in rows if "`keychain_locked`" in r and r.startswith("| API 키, 비밀번호 |"))
    assert "Hermes에게 키체인 잠금 해제를 요청하거나, 키체인 저장을 끄고 다시 보내세요" in locked
    created = next(r for r in rows if "`keychain_created`가 참" in r)
    assert "이 장비를 여러 사람이 쓰면 Hermes에게 키체인 비밀번호를 바꿔 달라고 하세요" in created
    otp = next(r for r in rows if r.startswith("| 사이트 로그인 | 2차 인증 키 칸 |"))
    assert "비워 두고" not in otp
    for r in rows:
        assert "/browser-credentials" not in r, r
