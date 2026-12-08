"""The profile keychain file through the server, the plugin and the texts (docs/protocol.md 1.4, 3.1, 3.2, 10, 11).

Card t_1646e362 6.2, 6.5, 6.7 and section 10 tests 7 and 8. Fake storage and fake ``security`` only.
"""

from __future__ import annotations

import json
import logging

import pytest

from browser_credentials import config, notify, timeouts
from browser_credentials import plugin as plugin_mod
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.stores import keychain_file as kf
from test_plugin import FakeCtx
from test_server_stores import FakeStorage, harness, plain

OWN = "hermes-secure-input.exa-api-key"


# ---- 7. the setting keychain_lock_after_seconds ----------------------------------------------------------

@pytest.mark.parametrize("value,expected,warned", [
    (300, 300, False), (0, 0, False), (30, 30, False), (86400, 86400, False), (None, 300, False),
    (29, 300, True), (86401, 300, True), (True, 300, True), ("300", 300, True), (90.0, 300, True)])
def test_lock_after_setting(value, expected, warned, caplog):
    timeouts._reset_warnings()
    with caplog.at_level(logging.WARNING, logger="browser_credentials.timeouts"):
        assert timeouts.parse_keychain_lock_after(value) == expected
    lines = [r.getMessage() for r in caplog.records]
    assert bool(lines) is warned
    if warned:
        assert lines == [f"browser-credentials: setting keychain_lock_after_seconds is not 0 or an integer from 30 to 86400 "
                         f"(got {timeouts._shown(value)}); using 300"]


def test_setting_name_and_range_constants():
    assert timeouts.SETTING_KEYCHAIN_LOCK_AFTER == "keychain_lock_after_seconds"
    assert (kf.LOCK_AFTER_DEFAULT_S, kf.LOCK_AFTER_MIN_S, kf.LOCK_AFTER_MAX_S) == (300, 30, 86400)


def test_the_setting_is_read_for_every_request_and_passed_to_the_launcher(hermes_root):
    seen = {"v": 120}
    made = []

    def start(spec, **kw):
        made.append(kw)
        raise RuntimeError("stop here")

    svc = BrowserCredentials(FakeCtx(), start=start, hermes_root=lambda: str(hermes_root),
                      settings=lambda key, default: seen["v"] if key == "keychain_lock_after_seconds" else default)
    spec = svc.build_spec(kind="secret", purpose="p", label="l", requester=svc.requester("agent"),
                          target_profile=None, keychain_item="example-item")
    for v in (120, 0, 5):
        seen["v"] = v
        with pytest.raises(RuntimeError):
            svc.launch(spec)
    assert [k["keychain_lock_after_s"] for k in made] == [120, 0, 300]


# ---- the server: what the storage process is told ---------------------------------------------------------

def test_create_check_names_the_profile_and_the_lock_setting(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, store=FakeStorage())
    h.ctx.keychain_lock_after_s = 60
    h.ctx.run_create_preflight()
    (call,) = h.ctx.store.calls
    assert call["profile"] == "default" and call["keychain_lock_after_seconds"] == 60


def test_save_names_the_profile_of_the_submit(spec_dict, static_dir, hermes_root):
    (hermes_root / "profiles" / "work").mkdir(parents=True, exist_ok=True)
    h = harness(spec_dict, static_dir, store=FakeStorage(), profile_editable=True)
    h.ctx.profiles = ["default", "work"]
    h.ctx.run_create_preflight()
    assert h.client.open().status_code == 200
    r = h.client.submit(plain(profile="work"))
    assert r.status_code == 200, r.text
    save = [c for c in h.ctx.store.calls if c["phase"] == "save"][0]
    assert save["profile"] == "work" and save["keychain_lock_after_seconds"] == 300


@pytest.mark.parametrize("value,expected", [(60, 60), (0, 0), ("x", 300), (True, 300), (10, 300)])
def test_server_checks_the_lock_setting_it_gets(spec_dict, static_dir, value, expected):
    from browser_credentials.server import ServerContext
    from test_server_stores import spec_of

    ctx = ServerContext(spec_of(spec_dict), token="T" * 20, request_id="r" * 32, static_dir=static_dir,
                        public_host="h.example", port=1, keychain_lock_after_s=value)
    assert ctx.keychain_lock_after_s == expected


# ---- /api/open: target.keychain.keychain_file ----------------------------------------------------------------

def test_open_names_the_profile_file_of_the_plugins_own_item(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, store=FakeStorage())
    h.ctx.run_create_preflight()
    kc = h.client.open().json()["target"]["keychain"]
    assert kc["service"] == OWN and kc["keychain_file"] == "hermes-default"


def test_open_has_no_file_for_an_allow_list_item(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, kind="secret", store=FakeStorage())
    h.ctx.run_create_preflight()
    kc = h.client.open().json()["target"]["keychain"]
    assert kc["listed"] is True and kc["keychain_file"] is None


# ---- the submit answer and the parent's rows -----------------------------------------------------------------

def test_submit_answer_rows_carry_the_file_fields(spec_dict, static_dir):
    rows = {"env": {"saved": True, "replaced": False, "error": None},
            "keychain": {"saved": True, "replaced": False, "error": None, "keychain_file": "hermes-default",
                         "keychain_created": True}}
    h = harness(spec_dict, static_dir, store=FakeStorage(rows=rows))
    h.ctx.run_create_preflight()
    assert h.client.open().status_code == 200
    r = h.client.submit(plain())
    kc = [s for s in r.json()["result"]["stores"] if s["store"] == "keychain"][0]
    assert kc["keychain_file"] == "hermes-default" and kc["keychain_created"] is True


def test_a_locked_keychain_at_the_create_check_reaches_the_end_report(spec_dict, static_dir):
    store = FakeStorage(preflight={"keychain": {"available": False, "reason": "keychain_locked", "exists": True}})
    h = harness(spec_dict, static_dir, kind="secret", store=store, keychain_item="own-secret")
    h.ctx.run_create_preflight()
    h.ctx.abort("cancelled", "parent_gone")
    (_status, meta, _code), = h.terminal
    assert meta["unavailable_reasons"] == ["keychain_locked"]


def test_a_locked_keychain_at_the_submit_reaches_the_end_report(spec_dict, static_dir):
    store = FakeStorage()
    h = harness(spec_dict, static_dir, kind="secret", store=store, keychain_item="own-secret")
    h.ctx.run_create_preflight()
    assert h.client.open().status_code == 200
    store.preflight = {"keychain": {"available": False, "reason": "keychain_locked", "exists": None}}
    r = h.client.submit(plain(kind="secret", stores=("keychain",)))
    assert r.status_code == 422 and r.json()["stores"] == [{"store": "keychain", "reason": "keychain_locked"}]
    h.ctx.abort("cancelled", "parent_gone")
    assert h.terminal[0][1]["unavailable_reasons"] == ["keychain_locked"]


# ---- the plugin: rows and sentences -------------------------------------------------------------------------

def test_tool_rows_keep_the_file_fields():
    assert "keychain_file" in plugin_mod.TOOL_ROW_KEYS and "keychain_created" in plugin_mod.TOOL_ROW_KEYS


def _saved(svc, row, kind="secret", **meta):
    from browser_credentials.launcher import Outcome
    out = Outcome(status="saved", meta={"stores": [row], "partial": False, "target_profile": "default", **meta})
    return json.loads(svc.result(kind=kind, label="l", target_profile="default", outcome=out))


def own_row(**over):
    row = {"store": "keychain", "saved": True, "replaced": False, "error": None, "service": OWN,
           "account": "hermes-secure-input", "listed": False, "new_item": False, "tmp_left": False,
           "main_touched": False, "main_created": True, "keychain_file": "hermes-default", "keychain_created": False}
    row.update(over)
    return row


READ = ("이 항목을 읽는 명령은 `security find-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input "
        "-w ~/Library/Keychains/hermes-default.keychain-db`입니다.")


def test_saved_note_names_the_keychain_file_and_the_read_command(hermes_root):
    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root))
    res = _saved(svc, own_row())
    assert res["note"].startswith("값은 Mac 키체인 `hermes-default`의 항목(service `hermes-secure-input.exa-api-key`, "
                                  "account `hermes-secure-input`)에 저장했습니다. " + READ)
    assert "새로 만들었습니다" not in res["note"]
    assert res["stores"][0]["keychain_file"] == "hermes-default" and res["stores"][0]["keychain_created"] is False


def test_saved_note_of_a_new_file_says_the_first_password(hermes_root):
    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root))
    res = _saved(svc, own_row(keychain_created=True))
    assert ("키체인 `hermes-default`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다. 이 장비를 여러 사람이 쓰면 "
            "비밀번호를 바꾸라고 사용자에게 알리세요.") in res["note"]


def test_listed_saved_note_is_unchanged(hermes_root):
    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root))
    row = own_row(service="example-like", account="example-like", listed=True, keychain_file=None)
    res = _saved(svc, row)
    assert "hermes-default" not in res["note"] and "security find-generic-password" not in res["note"]


LOCKED = ("키체인 `hermes-default`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. browser_credentials_unlock을 "
          "target `keychain`으로 먼저 불러 사용자에게 비밀번호를 받아 연 뒤 다시 요청하세요.")  # card t_b2b7eeb8 6.4


def test_locked_note_after_a_failed_row(hermes_root):
    from browser_credentials.launcher import Outcome
    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root))
    row = own_row(saved=False, error="keychain_locked", main_created=False)
    out = Outcome(status="failed", meta={"stores": [row], "reason": "storage_failed", "target_profile": "default"})
    res = json.loads(svc.result(kind="secret", label="l", target_profile="default", outcome=out))
    assert LOCKED in res["note"]
    assert res["stores"][0]["error"] == "keychain_locked"


def test_locked_note_after_an_unavailable_store(hermes_root):
    from browser_credentials.launcher import Outcome
    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root))
    out = Outcome(status="expired", meta={"reason": "open_window_passed", "unavailable_reasons": ["keychain_locked"],
                                          "target_profile": "default"})
    res = json.loads(svc.result(kind="secret", label="l", target_profile="default", outcome=out))
    assert res["note"].endswith(LOCKED)


def test_new_error_words_and_gloss():
    for word in ("keychain_locked", "keychain_create_failed", "keychain_password_unsupported"):
        assert word in notify.STORE_ERROR_WORDS
    assert notify.ERROR_WORD_GLOSS["keychain_locked"] == "키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없음"


# ---- 8. the check tool's keychain_file ------------------------------------------------------------------------

def _check(hermes_root, tmp_path, monkeypatch, target, session="default"):
    from test_store_keychain import Fake

    (tmp_path / "f").mkdir()
    fake = Fake(tmp_path / "f")
    fake.make_keychain(target)
    home = hermes_root if target == "default" else hermes_root / "profiles" / target
    home.mkdir(parents=True, exist_ok=True)
    kf.write_state(home, target, "changed")
    fake.set_file(fake.kc_path(target), locked=True)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(fake.kc_dir))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", fake.lock_probe)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(fake.path))
    svc = BrowserCredentials(FakeCtx(session), hermes_root=lambda: str(hermes_root),
                      check_store=lambda home, req: {"preflight": {}})
    return json.loads(svc.tool_check({"kind": "api_key", "env_var": "EXA_API_KEY", "target_profile": target}))


def test_check_of_the_session_profile_has_four_keychain_fields(hermes_root, tmp_path, monkeypatch):
    res = _check(hermes_root, tmp_path, monkeypatch, "default")
    assert res["keychain_file"] == {"name": "hermes-default", "exists": True, "password_state": "changed",
                                    "locked": True}


def test_check_of_another_profile_has_name_and_exists_only(hermes_root, tmp_path, monkeypatch):
    res = _check(hermes_root, tmp_path, monkeypatch, "work")
    assert res["keychain_file"] == {"name": "hermes-work", "exists": True}


def _chain_check(hermes_root, tmp_path, monkeypatch, target, password, *, item=True):
    """``browser_credentials_check`` through ``check_rows``, ``storage.store_request`` and the real keychain module on the
    fake ``security`` (in this process): what another profile's check does to that profile's file."""
    from browser_credentials import storage
    from browser_credentials.stores import keychain
    from test_store_keychain import Fake

    (tmp_path / "f").mkdir()
    fake = Fake(tmp_path / "f")
    p = fake.make_keychain(target, password=password, locked=True)
    if item:
        fake.add_item(OWN, "hermes-secure-input", "old-fake", kc=p)
    home = hermes_root if target == "default" else hermes_root / "profiles" / target
    home.mkdir(parents=True, exist_ok=True)
    probes, sent = [], []

    def probe(path):
        probes.append(path)
        return fake.lock_probe(path)

    def check_store(home_dir, req):
        sent.append(dict(req))
        monkeypatch.setenv("HERMES_HOME", str(home_dir))
        lines = {}
        for store in req["stores"]:
            if store == "keychain":
                lines[store] = keychain.preflight(storage.store_request(store, req), security_path=str(fake.path),
                                                  keychain_dir=str(fake.kc_dir), lock_probe=probe)
        return {"preflight": lines}

    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(fake.kc_dir))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", probe)
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(fake.path))
    svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root), check_store=check_store)
    res = json.loads(svc.tool_check({"kind": "secret", "keychain_item": "exa-api-key", "target_profile": target}))
    return res, fake, p, home, probes, sent


@pytest.mark.parametrize("password", ["work", "changed-fake"])      # locked initial, locked changed
@pytest.mark.parametrize("item", [True, False])
def test_check_of_another_profile_never_opens_or_probes_its_file(hermes_root, tmp_path, monkeypatch, password, item):
    res, fake, p, home, probes, sent = _chain_check(hermes_root, tmp_path, monkeypatch, "work", password, item=item)
    assert sent[0]["keychain_exists_only"] is True
    (row,) = [r for r in res["stores"] if r["store"] == "keychain"]
    assert row["available"] is True and row["unavailable_reason"] is None and row["exists"] is item
    assert res["keychain_file"] == {"name": "hermes-work", "exists": True}
    assert [c["argv"] for c in fake.calls()] == [["find-generic-password", "-s", OWN, "-a", "hermes-secure-input", p]]
    assert probes == []
    assert not (home / kf.STATE_DIR / kf.STATE_FILE).exists()
    assert fake.file(p)["locked"] is True


def test_check_of_the_session_profile_still_opens_a_locked_initial_file(hermes_root, tmp_path, monkeypatch):
    res, fake, p, home, probes, sent = _chain_check(hermes_root, tmp_path, monkeypatch, "default", "default")
    assert sent[0]["keychain_exists_only"] is False
    assert fake.calls()[0]["stdin"].startswith("unlock-keychain")
    assert probes != [] and kf.read_state(home, "default") == "initial"
    assert res["keychain_file"]["password_state"] == "initial"


def test_request_path_and_server_do_not_set_exists_only(hermes_root, spec_dict, static_dir):
    h = harness(spec_dict, static_dir, store=FakeStorage())
    h.ctx.run_create_preflight()
    assert "keychain_exists_only" not in h.ctx.store.calls[0]
    sent = []
    svc = BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root),
                      check_store=lambda home, req: sent.append(req) or {"preflight": {}})
    spec = svc.build_spec(kind="secret", purpose="p", label="l", requester=svc.requester("agent"),
                          target_profile=None, keychain_item="exa-api-key")
    svc.overwrite_hits(spec, svc.check_rows(spec)[0])
    assert "keychain_exists_only" not in sent[0]


def test_check_of_a_login_has_no_keychain_file(hermes_root):
    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root), check_store=lambda home, req: {"preflight": {}})
    res = json.loads(svc.tool_check({"kind": "login", "origin": "https://example.com"}))
    assert "keychain_file" not in res


# ---- the keychain store's security calls and time limit ----------------------------------------------------

def test_keychain_store_time_limit_is_the_store_budget_not_calls_times_five():
    """docs/protocol.md 8.4: 20 s is the whole keychain store's budget (as in 0.2), not calls x 5 s; past it the
    storage process ends and the result is ``store_timeout``."""
    from browser_credentials.stores import keychain
    assert config.STORE_TIMEOUT_S["keychain"] == 20.0
    assert not hasattr(config, "KEYCHAIN_MAX_CALLS_PER_SAVE")
    assert kf.CALL_TIMEOUT_S == keychain.CALL_TIMEOUT_S


def _count(tmp_path, *, file, locked=False, state="initial", item=False, listed=False, relock=False):
    """``security`` calls of one storage process' save (check, then save) with the fake ``security``."""
    from browser_credentials.stores import keychain
    from test_store_keychain import ACCT, SVC, kc_kw, make_fake, req

    fake = make_fake(tmp_path)
    svc, acct = ("example-like", "example-like") if listed else (SVC, ACCT)
    if not file:
        fake.load()
        fake.state["files"].clear()
        fake.write_state()
        __import__("pathlib").Path(fake.unlisted_kc).unlink()
        (fake.home / "secure-input" / "keychain-state.json").unlink()
    else:
        fake.set_file(fake.unlisted_kc, locked=locked)
        kf.write_state(fake.home, "tprof", state)
    if item:
        fake.add_item(svc, acct, "old", kc=None if listed else fake.unlisted_kc)
    fake.reset_log()
    r = req("new-fake", service=svc, account=acct, listed=listed)
    keychain.preflight(r, **kc_kw(fake))
    if relock:
        fake.set_file(fake.unlisted_kc, locked=True)
    keychain.save(r, **kc_kw(fake))
    return len(fake.calls())


@pytest.mark.parametrize("case,calls", [
    (dict(file=False), 4),                                            # create, settings, add, find (new file)
    (dict(file=True), 4),                                             # find; find, add, find
    (dict(file=True, item=True), 9),                                  # find, dump; 7
    (dict(file=True, locked=True, item=True), 11),                    # unlock, settings, find, dump; 7
    (dict(file=True, locked=True, item=True, relock=True), 13),       # ... and locked again before the save
    (dict(file=True, listed=True, item=True), 10),                    # default-keychain, find, dump; 7
])
def test_security_calls_of_one_save(tmp_path, case, calls):
    assert _count(tmp_path, **case) == calls
