"""The ``aside_vault`` store of ``login`` requests: constants, the spec, the plugin's request and check tools, the
server's open answer and submit checks (docs/protocol.md 1.1, 2, 3, 4, 11.1, 11.2).

Aside is the fake of ``helpers.fake_aside`` (``BROWSER_CREDENTIALS_ASIDE_*``); no test starts the real Aside.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from helpers.fake_aside import make_fake_aside
from browser_credentials import config
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.spec import RequestSpec, SpecError
from test_plugin import FakeCtx

PWM_A = "example-pwm-account-a-0001"
PWM_B = "example-pwm-account-b-0002"
ID_A = hashlib.sha256(PWM_A.encode()).hexdigest()[:8]
ID_B = hashlib.sha256(PWM_B.encode()).hexdigest()[:8]
CHOICE_A = {"id": ID_A, "profiles": ["example-profile-a"], "account": "a@example.invalid", "sync": False, "count": 0}
CHOICE_B = {"id": ID_B, "profiles": ["example-profile-b"], "account": "b@example.invalid", "sync": True,
            "count": None}
ORIGIN = "https://admin.example.invalid"


def rows(*on, aside=True):
    names = ("hermes_vault", "aside_vault") if aside else ("hermes_vault",)
    return [{"store": n, "selected": n in on, "fixed": not aside,
             "by": ("default" if n == "hermes_vault" else "agent") if n in on else None,
             "reason": None, "needed": False} for n in names]


def login_spec(spec_dict, choices=(CHOICE_A,), selected="auto", stores=None, **over):
    sel = (choices[0]["id"] if len(choices) == 1 else None) if selected == "auto" else selected
    base = dict(kind="login", origin=ORIGIN, aside={"choices": [dict(c) for c in choices], "selected": sel},
                stores=stores if stores is not None else rows("hermes_vault"))
    base.update(over)
    return spec_dict(**base)


# --- test 14 (constants): store names and the time limits ------------------------------------------------------

def test_store_names_and_kind_stores():
    assert config.STORE_NAMES == ("env", "hermes_vault", "aside_vault", "bitwarden", "keychain")
    assert config.KIND_STORES["login"] == ("hermes_vault", "aside_vault", "bitwarden")
    assert config.KIND_DEFAULT_STORES["login"] == ("hermes_vault",)
    assert config.STORE_TIMEOUT_S["aside_vault"] == 120.0


def test_login_store_time_is_the_base_without_the_aside_row_and_adds_120_with_it():
    assert config.kind_store_timeout_s("login") == 30.0
    assert config.kind_store_timeout_s("login", ("hermes_vault",)) == 30.0
    assert config.kind_store_timeout_s("login", ("hermes_vault", "aside_vault")) == 150.0
    assert config.kind_store_timeout_s("api_key") == 30.0 and config.kind_store_timeout_s("secret") == 20.0


def test_parent_wait_and_cancel_wait_add_120_s_only_with_the_aside_row():
    from browser_credentials.launcher import cancel_grace_s
    from browser_credentials.plugin import parent_wait_s
    assert parent_wait_s("login") == 400.0 and cancel_grace_s("login") == 35.0
    assert parent_wait_s("login", stores=("hermes_vault",)) == 400.0
    assert parent_wait_s("login", stores=("hermes_vault", "aside_vault")) == 520.0
    assert cancel_grace_s("login", ("hermes_vault", "aside_vault")) == 155.0


# --- the spec ------------------------------------------------------------------------------------------------

def test_login_spec_without_aside_is_the_old_one(spec_dict):
    spec = RequestSpec.from_dict(spec_dict(kind="login"))
    assert spec.stores == [{"store": "hermes_vault", "selected": True, "fixed": True, "by": "default",
                            "reason": None, "needed": False}]
    assert spec.aside is None


def test_login_spec_with_aside_has_two_free_rows(spec_dict):
    spec = RequestSpec.from_dict(login_spec(spec_dict, choices=(CHOICE_A, CHOICE_B)))
    assert [r["store"] for r in spec.stores] == ["hermes_vault", "aside_vault"]
    assert all(r["fixed"] is False for r in spec.stores)
    assert spec.aside["selected"] is None and spec.aside_ids() == [ID_A, ID_B]


@pytest.mark.parametrize("over", [
    {"aside": None},  # an aside row without the field
    {"stores": rows("hermes_vault", aside=False)},  # the field without the row
    {"aside": {"choices": [dict(CHOICE_A, count=-1)], "selected": ID_A}},
    {"aside": {"choices": [dict(CHOICE_A, count="1")], "selected": ID_A}},
    {"aside": {"choices": [dict(CHOICE_A, count=True)], "selected": ID_A}},
    {"aside": {"choices": [{k: v for k, v in CHOICE_A.items() if k != "count"}], "selected": ID_A}},
    {"stores": [dict(r, fixed=True) for r in rows("hermes_vault")]},
    {"stores": rows()},  # nothing selected
])
def test_login_aside_rule_breaks_are_refused(spec_dict, over):
    with pytest.raises(SpecError):
        RequestSpec.from_dict(login_spec(spec_dict, **over))


def test_aside_keychain_is_only_for_listed_choices(spec_dict):
    item = {"service": "example-aside-item", "account": "example-aside-item"}
    spec = RequestSpec.from_dict(login_spec(spec_dict, aside_keychain={ID_A: item}))
    assert spec.aside_keychain == {ID_A: item}
    for bad in ({ID_B: item}, {ID_A: {"service": "x"}}, {ID_A: dict(item, value="no")}, [item]):
        with pytest.raises(SpecError):
            RequestSpec.from_dict(login_spec(spec_dict, aside_keychain=bad))
    with pytest.raises(SpecError):  # a login without the aside row has none
        RequestSpec.from_dict(spec_dict(kind="login", aside_keychain={ID_A: item}))


# --- the storage process' per-store request ----------------------------------------------------------------

def test_store_request_gives_the_aside_module_only_its_fields():
    from browser_credentials.storage import store_request
    req = {"phase": "save", "kind": "login", "stores": ["hermes_vault", "aside_vault"], "label": "L",
           "origin": ORIGIN, "aside_vault": ID_A, "aside_lock": "/tmp/x.lock",
           "aside_keychain": {"service": "s", "account": "a"}, "identifier_type": "email", "identifier": "i",
           "password": "p", "otp_secret": "o", "env_var": "NOPE",
           "overwrite": {"env": False, "keychain": False, "login_identifiers": ["i"], "aside_vault": True}}
    assert store_request("aside_vault", req) == {
        "label": "L", "origin": ORIGIN, "aside_vault": ID_A, "lock_path": "/tmp/x.lock",
        "aside_keychain": {"service": "s", "account": "a"}, "identifier_type": "email", "identifier": "i",
        "password": "p", "otp_secret": "o", "overwrite": True}
    pre = store_request("aside_vault", dict(req, phase="preflight"))
    assert set(pre) == {"label", "origin", "aside_vault", "lock_path", "aside_keychain"}
    assert store_request("hermes_vault", req)["overwrite_identifiers"] == ["i"]


def test_aside_row_alone_is_120_s_and_both_150_s():
    from browser_credentials.storage import request_timeout
    assert request_timeout({"phase": "save", "kind": "login", "stores": ["aside_vault"]}) == 120.0
    assert request_timeout({"phase": "save", "kind": "login", "stores": ["hermes_vault", "aside_vault"]}) == 150.0
    assert request_timeout({"phase": "save", "kind": "login", "stores": ["hermes_vault"]}) == 30.0


# --- the server: open answer, submit check, save request -----------------------------------------------------

class AsideStorage:
    """Stands in for ``run_storage`` with the aside_vault store."""

    def __init__(self, rows=None, timed_out=False, pre=None):
        self.rows = rows if rows is not None else {}
        self.timed_out = timed_out
        self.pre = pre or {}
        self.calls = []

    def __call__(self, home, request):
        self.calls.append({k: v for k, v in request.items()
                           if k not in ("password", "identifier", "otp_secret", "value")})
        chosen = request["stores"]
        pre = {s: dict({"available": True, "reason": None, "exists": None if s == "aside_vault" else False},
                       **self.pre.get(s, {})) for s in chosen}
        if request["phase"] == "preflight":
            return {"preflight": pre, "stores": {}, "done": {"event": "done", "ok": True}, "timed_out": False}
        got = {}
        for s in chosen:
            if s in self.rows:
                got[s] = dict(self.rows[s])
            elif s == "hermes_vault" and "hermes_vault" not in self.rows and not self.timed_out:
                got[s] = {"saved": True, "replaced": False, "error": None, "origin": ORIGIN, "item_id": "item-1"}
        return {"preflight": pre, "stores": got, "done": None if self.timed_out else {"event": "done", "ok": True},
                "timed_out": self.timed_out}


def harness(spec_dict, static_dir, store, **kw):
    from test_server_app import Harness
    return Harness(RequestSpec.from_dict(login_spec(spec_dict, **kw)), static_dir, store=store)


def login_plain(canary, stores, **extra):
    d = {"kind": "login", "target_profile": "default", "identifier_type": "email",
         "identifier": "me@example.invalid", "password": canary, "stores": list(stores)}
    d.update(extra)
    return d


def test_open_answer_has_the_aside_row_and_choices(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, AsideStorage(), choices=(dict(CHOICE_A, count=1), CHOICE_B),
                stores=rows("hermes_vault", "aside_vault"))
    h.ctx.run_create_preflight()
    t = h.client.open().json()["target"]
    assert [(r["store"], r["selected"], r["fixed"], r["ident"], r["exists"]) for r in t["stores"]] == [
        ("hermes_vault", True, False, ORIGIN, False), ("aside_vault", True, False, ORIGIN, None)]
    assert t["aside"]["choices"][0]["account"] == "a@example.invalid" and t["aside"]["selected"] is None
    assert t["aside"]["overwrite"] is False


def test_open_answer_says_overwrite_only_with_overwrite_and_a_counted_item(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, AsideStorage(), choices=(dict(CHOICE_A, count=1),), overwrite=True)
    h.ctx.run_create_preflight()
    assert h.client.open().json()["target"]["aside"]["overwrite"] is True
    h2 = harness(spec_dict, static_dir, AsideStorage(), choices=(dict(CHOICE_A, count=0),), overwrite=True)
    h2.ctx.run_create_preflight()
    assert h2.client.open().json()["target"]["aside"]["overwrite"] is False


@pytest.mark.parametrize("stores, extra", [
    (["hermes_vault", "aside_vault"], {}),  # the aside row on without aside_vault
    (["hermes_vault", "aside_vault"], {"aside_vault": "0badc0de"}),  # outside the choices
    (["hermes_vault"], {"aside_vault": ID_A}),  # the row off with aside_vault
    (["aside_vault"], {"aside_vault": 7}),
])
def test_submit_aside_vault_rule_breaks_are_invalid_payload(spec_dict, static_dir, canary, stores, extra):
    fake = AsideStorage()
    h = harness(spec_dict, static_dir, fake, choices=(CHOICE_A, CHOICE_B))
    h.client.open()
    r = h.client.submit(login_plain(canary, stores, **extra), auto_stores=False)
    assert r.status_code == 400 and r.json()["error_code"] == "invalid_payload"
    assert [c["phase"] for c in fake.calls] == []


def test_submit_with_aside_sends_the_chosen_vault_and_the_permission(spec_dict, static_dir, canary):
    item = {"service": "example-aside-item", "account": "example-aside-item"}
    rows_ = {"aside_vault": {"saved": True, "replaced": True, "error": None, "origin": ORIGIN, "vault": ID_B,
                             "profiles": ["example-profile-b"], "otp_saved": None, "cache_cleaned": True,
                             "residue": False}}
    fake = AsideStorage(rows=rows_)
    h = harness(spec_dict, static_dir, fake, choices=(CHOICE_A, dict(CHOICE_B, count=2)), overwrite=True,
                aside_keychain={ID_B: item})
    h.ctx.run_create_preflight()
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_B), auto_stores=False)
    assert r.status_code == 200, r.text
    save = fake.calls[-1]
    assert save["stores"] == ["hermes_vault", "aside_vault"] and save["aside_vault"] == ID_B
    assert save["aside_keychain"] == item and save["aside_lock"].endswith("secure-input/aside.lock")
    assert save["overwrite"]["aside_vault"] is True
    status, meta, _ = h.terminal[0]
    got = {x["store"]: x for x in meta["stores"]}
    assert got["aside_vault"]["saved"] is True and got["aside_vault"]["vault"] == ID_B
    assert canary not in json.dumps(fake.calls) and "b@example.invalid" not in json.dumps(meta)


def test_no_overwrite_permission_for_a_vault_without_a_counted_item(spec_dict, static_dir, canary):
    fake = AsideStorage(rows={"aside_vault": {"saved": True, "replaced": False, "error": None}})
    h = harness(spec_dict, static_dir, fake, choices=(dict(CHOICE_A, count=0), dict(CHOICE_B, count=1)),
                overwrite=True)
    h.ctx.run_create_preflight()
    h.client.open()
    h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert fake.calls[-1]["overwrite"]["aside_vault"] is False


# --- 9. the storage process gave no aside row: the server decides from the audit log --------------------------

def test_server_recovers_the_aside_row_when_the_storage_process_died(spec_dict, static_dir, canary, monkeypatch):
    from browser_credentials.stores import aside_vault
    seen = []

    def recover(req, since):
        seen.append({k: req.get(k) for k in ("origin", "label", "aside_vault")})
        assert req["password"] == canary
        return {"saved": True, "replaced": False, "error": None, "vault": ID_A, "profiles": ["example-profile-a"],
                "otp_saved": None, "cache_cleaned": True, "residue": False}

    monkeypatch.setattr(aside_vault, "recover", recover)
    fake = AsideStorage(rows={"hermes_vault": {"saved": True, "replaced": False, "error": None, "origin": ORIGIN,
                                               "item_id": "item-1"}}, timed_out=True)
    h = harness(spec_dict, static_dir, fake)
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_A), auto_stores=False)
    assert r.status_code == 200, r.text
    assert seen == [{"origin": ORIGIN, "label": "Example login", "aside_vault": ID_A}] or \
        seen[0]["aside_vault"] == ID_A
    status, meta, _ = h.terminal[0]
    row = next(x for x in meta["stores"] if x["store"] == "aside_vault")
    assert status == "saved" and row["saved"] is True and row["cache_cleaned"] is True


def test_server_recover_failure_is_unknown(spec_dict, static_dir, canary, monkeypatch):
    from browser_credentials.stores import aside_vault

    def boom(req, since):
        raise RuntimeError("x")

    monkeypatch.setattr(aside_vault, "recover", boom)
    fake = AsideStorage(timed_out=True)
    h = harness(spec_dict, static_dir, fake)
    h.client.open()
    h.client.submit(login_plain(canary, ["aside_vault"], aside_vault=ID_A), auto_stores=False)
    status, meta, _ = h.terminal[0]
    row = next(x for x in meta["stores"] if x["store"] == "aside_vault")
    assert row["saved"] is None and row["error"] == "store_timeout"


class PreWriteStop(AsideStorage):
    """The storage process' own answer when its check before writing refused the save (storage.py ``_run``): the
    Hermes vault already has the id and there is no overwrite, or the value looks masked. Nothing was written and
    no Aside statement ran."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def __call__(self, home, request):
        got = super().__call__(home, request)
        if request["phase"] != "save":
            return got
        pre = dict(got["preflight"])
        if self.error == "store_unavailable":
            pre["hermes_vault"] = {"available": False, "reason": "exists", "exists": True}
            return {"preflight": pre, "stores": {}, "timed_out": False,
                    "done": {"event": "done", "ok": False, "error": "store_unavailable"}}
        return {"preflight": {}, "stores": {}, "timed_out": False,
                "done": {"event": "done", "ok": False, "error": self.error}}


@pytest.mark.parametrize("error, code", [("store_unavailable", "store_unavailable"), ("masked_value", "masked_value")])
def test_a_stop_before_writing_with_the_aside_row_is_not_a_late_aside_verdict(spec_dict, static_dir, canary, tmp_path,
                                                                             monkeypatch, error, code):
    """F1: the storage process said it stopped before writing. The server answers at once like without the Aside
    row: no late audit-log read, no vault screen, the request stays open (store_unavailable does not count)."""
    import time

    from browser_credentials.stores import aside_vault
    fake = make_fake(tmp_path, monkeypatch, two_vaults=False)
    monkeypatch.setattr(aside_vault, "AUDIT_WAIT_S", 6.0)
    real_recover, recovered = aside_vault.recover, []
    monkeypatch.setattr(aside_vault, "recover", lambda req, since: recovered.append(1) or real_recover(req, since))
    store = PreWriteStop(error)
    h = harness(spec_dict, static_dir, store)
    h.client.open()
    t0 = time.monotonic()
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_A), auto_stores=False)
    took = time.monotonic() - t0
    assert r.status_code == 422 and r.json()["error_code"] == code, r.text
    assert took < 5.0
    assert recovered == [] and fake.repl_calls() == []
    assert h.ctx.lc.state == "opened" and not h.terminal
    if error == "store_unavailable":
        assert h.ctx.lc.failures == 0


def test_placements_record_the_aside_vault_by_its_vault_id(hermes_root):
    from browser_credentials.stores import placements
    key = placements.key_for("login", origin=ORIGIN)
    rows_ = [{"store": "aside_vault", "saved": True, "vault": ID_A, "origin": ORIGIN, "profiles": ["p"]},
             {"store": "aside_vault", "saved": True, "vault": ID_A, "origin": ORIGIN}]
    placements.record(str(hermes_root), key, rows_, when="2026-12-03T00:00:00+09:00")
    got = placements.load(str(hermes_root))[key]["aside_vault"]
    assert [{k: p[k] for k in ("vault", "origin")} for p in got] == [{"vault": ID_A, "origin": ORIGIN}]
    assert "profiles" not in json.dumps(got)


# --- 13. both stores: results per store ------------------------------------------------------------------------

@pytest.mark.parametrize("hv, av, status", [
    (True, True, "saved"), (True, False, "saved"), (False, True, "saved")])
def test_both_stores_report_per_store(spec_dict, static_dir, canary, hv, av, status):
    rows_ = {"hermes_vault": {"saved": hv, "replaced": False, "error": None if hv else "vault_write_failed",
                              "origin": ORIGIN, "item_id": "item-1" if hv else None},
             "aside_vault": {"saved": av, "replaced": False, "error": None if av else "exists", "vault": ID_A}}
    h = harness(spec_dict, static_dir, AsideStorage(rows=rows_))
    h.client.open()
    r = h.client.submit(login_plain(canary, ["hermes_vault", "aside_vault"], aside_vault=ID_A), auto_stores=False)
    body = r.json()
    assert body["ok"] is True and body["result"]["partial"] is (not (hv and av))
    assert {x["store"]: x["saved"] for x in body["result"]["stores"]} == {"hermes_vault": hv, "aside_vault": av}


def test_aside_unlock_choices_still_have_no_count(spec_dict):
    with pytest.raises(SpecError):
        RequestSpec.from_dict(spec_dict(kind="aside_unlock", profile_editable=False,
                                        aside={"choices": [CHOICE_A], "selected": ID_A}))


# === the plugin: offer, agent arguments, check tool, result sentences (docs/protocol.md 2.1, 11.1, 11.2, 13) ===

HOST = "admin.example.invalid"
LOGIN = {"kind": "login", "purpose": "관리자 로그인", "label": "admin", "origin": f"https://{HOST}"}
EMAILS = ("vault-a@example.invalid", "vault-b@example.invalid")
ALLOW = [{"id": "example-aside-pw", "service": "example-aside-item", "account": "example-aside-item",
          "label": "Aside 비밀번호", "used_by": "Aside 금고 잠금 해제"}]


class CheckStore:
    def __init__(self, aside_available=True):
        self.calls = []
        self.aside_available = aside_available

    def __call__(self, home, request):
        self.calls.append(dict(request))
        pre = {}
        for s in request["stores"]:
            if s == "aside_vault":
                pre[s] = {"available": self.aside_available,
                          "reason": None if self.aside_available else "aside_not_running", "exists": None}
            else:
                pre[s] = {"available": True, "reason": None, "exists": False, "identifiers": []}
        return {"preflight": pre, "stores": {}, "done": {"event": "done", "ok": True}, "timed_out": False}


def make_fake(tmp_path, monkeypatch, *, two_vaults=True, shared=False):
    f = make_fake_aside(tmp_path / "aside")
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    f.add_profile(0, profile_id="example-profile-id-0", profile_path="Default", label="example-profile-a",
                  vault=PWM_A, email=EMAILS[0], sync=False)
    if shared:  # a second browser profile on the same vault account
        f.add_profile(2, profile_id="example-profile-id-2", profile_path="Profile 2", label="example-profile-c",
                      vault=PWM_A)
    if two_vaults:
        f.add_profile(1, profile_id="example-profile-id-1", profile_path="Profile 1", label="example-profile-b",
                      vault=PWM_B, email=EMAILS[1], sync=True)
    return f


def svc_of(hermes_root, settings=None, store=None):
    s = dict(settings or {})
    started = []

    def start(spec, **kw):
        started.append(spec)
        raise RuntimeError("no server in this test")

    svc = BrowserCredentials(FakeCtx(), hermes_root=lambda: str(hermes_root), settings=lambda k, d: s.get(k, d),
                      check_store=store or CheckStore(), start=start)
    svc.started = started
    return svc


def spec_of(svc, args):
    spec, note, _info = svc._spec_from_args(dict(LOGIN, **args), purpose=LOGIN["purpose"], label="admin",
                                            request=True)
    return spec, note


# --- 1. a machine without the Aside vault: the login request is the old one ---------------------------------

@pytest.mark.parametrize("how", ["no_bin", "no_vault", "setting_off"])
def test_without_aside_the_login_spec_is_unchanged(hermes_root, tmp_path, monkeypatch, how):
    settings = {}
    if how != "no_bin":
        f = make_fake(tmp_path, monkeypatch)
        if how == "no_vault":
            f.remove_files()
        else:
            settings["aside_vault_enabled"] = False
    svc = svc_of(hermes_root, settings)
    spec, note = spec_of(svc, {})
    assert note is None and spec.aside is None and spec.aside_keychain is None
    assert spec.stores == [{"store": "hermes_vault", "selected": True, "fixed": True, "by": "default",
                            "reason": None, "needed": False}]


@pytest.mark.parametrize("how, word", [("no_bin", "aside_not_found"), ("no_vault", "no_vault_account"),
                                       ("setting_off", "aside_vault_disabled")])
def test_without_aside_naming_the_store_makes_no_request(hermes_root, tmp_path, monkeypatch, how, word):
    settings = {}
    if how != "no_bin":
        f = make_fake(tmp_path, monkeypatch)
        if how == "no_vault":
            f.remove_files()
        else:
            settings["aside_vault_enabled"] = False
    svc = svc_of(hermes_root, settings)
    out = json.loads(svc.tool_request(dict(LOGIN, stores=[{"store": "aside_vault", "reason": "Aside에서 씁니다"}])))
    assert out["success"] is False and word in out["note"] and svc.started == []
    out = json.loads(svc.tool_request(dict(LOGIN, aside_vault=ID_A)))
    assert out["success"] is False and word in out["note"] and svc.started == []


# --- 2. a machine with the Aside vault ------------------------------------------------------------------------

def test_with_aside_two_rows_default_hermes_vault_only(hermes_root, tmp_path, monkeypatch):
    f = make_fake(tmp_path, monkeypatch)
    f.add_item(PWM_A, title="t", user="someone@example.invalid", password="pw-1", host=HOST)
    svc = svc_of(hermes_root, {"keychain_items": ALLOW, "aside_password_keychain_item": {ID_B: "example-aside-pw"}})
    spec, note = spec_of(svc, {})
    assert note is None
    assert [(r["store"], r["selected"], r["fixed"]) for r in spec.stores] == [
        ("hermes_vault", True, False), ("aside_vault", False, False)]
    choices = spec.aside["choices"]
    assert [(c["id"], c["profiles"], c["account"], c["sync"], c["count"]) for c in choices] == [
        (ID_A, ["example-profile-a"], EMAILS[0], False, 1), (ID_B, ["example-profile-b"], EMAILS[1], True, 0)]
    assert spec.aside["selected"] is None
    assert spec.aside_keychain == {ID_B: {"service": "example-aside-item", "account": "example-aside-item"}}
    assert f.repl_calls() == []  # no vault screen while the request is made


def test_agent_turns_aside_on_and_picks_the_vault(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root)
    spec, note = spec_of(svc, {"stores": [{"store": "aside_vault", "reason": "Aside 브라우저에서 씁니다"}],
                               "aside_vault": ID_B})
    assert note is None and spec.aside["selected"] == ID_B
    assert [(r["store"], r["selected"], r["by"]) for r in spec.stores] == [
        ("hermes_vault", False, None), ("aside_vault", True, "agent")]


def test_unknown_vault_argument_makes_no_request(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root)
    out = json.loads(svc.tool_request(dict(LOGIN, aside_vault="0badc0de")))
    assert out["success"] is False and "unknown_vault" in out["note"] and svc.started == []


def test_one_vault_account_is_selected_and_shared_profiles_are_one_choice(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch, two_vaults=False, shared=True)
    spec, _ = spec_of(svc_of(hermes_root), {})
    (choice,) = spec.aside["choices"]
    assert choice["id"] == ID_A and choice["profiles"] == ["example-profile-a", "example-profile-c"]
    assert spec.aside["selected"] == ID_A


def test_request_schema_names_the_aside_vault_argument():
    from browser_credentials.plugin import REQUEST_DESCRIPTION, build_request_schema
    props = build_request_schema()["parameters"]["properties"]
    assert props["aside_vault"]["type"] == "string" and "browser_credentials_check" in props["aside_vault"]["description"]
    assert "login -> hermes_vault (default) and aside_vault" in REQUEST_DESCRIPTION
    assert "hermes_vault only" not in REQUEST_DESCRIPTION


# --- 15. the check tool ---------------------------------------------------------------------------------------

def test_check_tool_gives_counts_without_e_mail_or_id_and_opens_no_vault_screen(hermes_root, tmp_path, monkeypatch):
    f = make_fake(tmp_path, monkeypatch)
    f.add_item(PWM_A, title="t", user="secret-user@example.invalid", password="pw-1", host=HOST)
    store = CheckStore()
    svc = svc_of(hermes_root, store=store)
    out = json.loads(svc.tool_check({"kind": "login", "origin": LOGIN["origin"]}))
    aside_part = out["aside_vault"]
    assert aside_part == {"available": True, "reason": None, "vaults": [
        # state: requirement 7-5; null here because the Aside row is offered but off (7-6: no vault screen read)
        {"id": ID_A, "profiles": ["example-profile-a"], "sync": False, "count": 1, "state": None},
        {"id": ID_B, "profiles": ["example-profile-b"], "sync": True, "count": 0, "state": None}]}
    assert [r["store"] for r in out["stores"]] == ["hermes_vault", "aside_vault"]
    text = json.dumps(out)
    for needle in EMAILS + (PWM_A, PWM_B, "secret-user@example.invalid"):
        assert needle not in text
    assert f.repl_calls() == []


def test_check_tool_says_why_aside_is_not_usable(hermes_root, tmp_path, monkeypatch):
    make_fake(tmp_path, monkeypatch)
    svc = svc_of(hermes_root, store=CheckStore(aside_available=False))
    out = json.loads(svc.tool_check({"kind": "login", "origin": LOGIN["origin"]}))
    assert out["aside_vault"]["available"] is False and out["aside_vault"]["reason"] == "aside_not_running"
    svc2 = svc_of(hermes_root, {"aside_vault_enabled": False})
    out2 = json.loads(svc2.tool_check({"kind": "login", "origin": LOGIN["origin"]}))
    assert out2["aside_vault"] == {"available": False, "reason": "aside_vault_disabled", "vaults": []}
    assert [r["store"] for r in out2["stores"]] == ["hermes_vault"]


# --- result sentences (docs/protocol.md 13) --------------------------------------------------------------------

def _outcome(rows, status="saved", partial=False):
    from browser_credentials.launcher import Outcome
    return Outcome(status=status, meta={"stores": rows, "partial": partial, "target_profile": "default"})


def _arow(**kw):
    base = {"store": "aside_vault", "saved": True, "replaced": False, "error": None, "origin": LOGIN["origin"],
            "vault": ID_A, "profiles": ["example-profile-a"], "otp_saved": None, "cache_cleaned": True,
            "residue": False}
    base.update(kw)
    return base


@pytest.mark.parametrize("row, words", [
    (_arow(), ["ASIDE_SAVED_NOTE"]),
    (_arow(replaced=True), ["ASIDE_REPLACED_NOTE"]),
    (_arow(otp_saved=False), ["ASIDE_SAVED_NOTE", "ASIDE_OTP_NOT_SAVED_NOTE"]),
    (_arow(saved=False, error="exists"), ["ASIDE_EXISTS_NOTE"]),
    (_arow(saved=False, error="ambiguous"), ["ASIDE_AMBIGUOUS_NOTE"]),
    (_arow(saved=False, error="vault_locked"), ["ASIDE_LOCKED_NOTE"]),
    (_arow(saved=None, error="unknown"), ["ASIDE_UNKNOWN_NOTE"]),
    (_arow(saved=None, error="wrong_vault"), ["ASIDE_WRONG_VAULT_NOTE"]),
    (_arow(cache_cleaned=False), ["ASIDE_SAVED_NOTE", "ASIDE_CACHE_NOTE"]),
])
def test_result_note_aside_sentences(hermes_root, row, words):
    from browser_credentials import notify
    svc = svc_of(hermes_root)
    hv = {"store": "hermes_vault", "saved": True, "replaced": False, "error": None, "origin": LOGIN["origin"],
          "item_id": "item-1", "profile": "default"}
    out = json.loads(svc.result(kind="login", label="admin", target_profile="default", origin=LOGIN["origin"],
                                outcome=_outcome([hv, row], partial=row["saved"] is not True)))
    for w in words:
        sentence = getattr(notify, w)
        assert sentence.format(vault=ID_A, profiles="example-profile-a") in out["note"]
    assert any(r["store"] == "aside_vault" for r in out["stores"])
    for needle in EMAILS + (PWM_A,):
        assert needle not in json.dumps(out)
