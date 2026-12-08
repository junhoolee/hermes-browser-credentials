"""Card "overwrite check" 6.3: the server overwrites only what the page was told about.

In-process tests drive the ASGI app with ``FakeStorage`` (``tests/test_server_stores.py``) and read the overwrite
permission the server puts into the storage request. The end-to-end tests run the real storage process: ``.env`` and
the vault in a temp profile home, the real keychain module bound to a fake ``security`` (never the real keychain).
"""

from __future__ import annotations

import json
import os
import sys

import pytest
from starlette.testclient import TestClient

from helpers.browser_client import BrowserClient
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec, resolve_keychain
from test_server_stores import ALLOW, FakeStorage, harness, plain

PERMIT_NONE = {"env": False, "keychain": False, "login_identifiers": []}


def save_calls(h):
    return [c for c in h.ctx.store.calls if c["phase"] == "save"]


# --- /api/open: target.overwrite, stores[].overwrite_allowed, hermes_vault exists, existing_identifiers --------

@pytest.mark.parametrize("overwrite", [False, True])
def test_open_says_overwrite_and_which_rows_may_be_overwritten(spec_dict, static_dir, overwrite):
    h = harness(spec_dict, static_dir, overwrite=overwrite,
                store=FakeStorage(preflight={"env": {"exists": True}, "keychain": {"exists": False}}))
    h.ctx.run_create_preflight()
    t = h.client.open().json()["target"]
    assert t["overwrite"] is overwrite
    assert [(r["store"], r["exists"], r["overwrite_allowed"]) for r in t["stores"]] == [
        ("env", True, overwrite), ("keychain", False, False)]
    assert "existing_identifiers" not in t


def test_open_unknown_exists_is_never_overwrite_allowed(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, overwrite=True, store=FakeStorage(preflight={"env": {"exists": None}}))
    h.ctx.run_create_preflight()
    rows = h.client.open().json()["target"]["stores"]
    assert [(r["exists"], r["overwrite_allowed"]) for r in rows] == [(None, False), (False, False)]


def login_store(ids):
    return FakeStorage(preflight={"hermes_vault": {"exists": bool(ids), "identifiers": list(ids)}})


@pytest.mark.parametrize("overwrite", [False, True])
def test_open_login_has_exists_and_the_existing_ids(spec_dict, static_dir, overwrite):
    h = harness(spec_dict, static_dir, kind="login", overwrite=overwrite,
                store=login_store(["a@example.com", "b@example.com"]))
    h.ctx.run_create_preflight()
    t = h.client.open().json()["target"]
    (row,) = t["stores"]
    assert (row["store"], row["exists"], row["overwrite_allowed"]) == ("hermes_vault", True, False)
    assert t["overwrite"] is overwrite and t["existing_identifiers"] == ["a@example.com", "b@example.com"]


def test_open_login_without_logins_has_an_empty_id_list(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, kind="login", store=login_store([]))
    h.ctx.run_create_preflight()
    t = h.client.open().json()["target"]
    assert t["stores"][0]["exists"] is False and t["existing_identifiers"] == []


def test_open_login_before_the_check_ran_has_unknown_exists(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, kind="login", store=login_store(["a@example.com"]))
    t = h.client.open().json()["target"]
    assert t["stores"][0]["exists"] is None and t["existing_identifiers"] == []


def test_login_ids_never_reach_the_log(spec_dict, static_dir, hermes_root):
    h = harness(spec_dict, static_dir, kind="login", store=login_store(["secret-id@example.com"]))
    h.ctx.run_create_preflight()
    assert h.client.open().status_code == 200
    log = (hermes_root / "logs" / "secure-input.jsonl").read_text()
    assert "secret-id@example.com" not in log


# --- the permission in the storage request -----------------------------------------------------------------------

def test_permission_follows_overwrite_and_the_create_time_check(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, overwrite=True,
                store=FakeStorage(preflight={"env": {"exists": True}, "keychain": {"exists": True}}))
    h.ctx.run_create_preflight()
    h.client.open()
    assert h.client.submit(plain()).status_code == 200
    (call,) = save_calls(h)
    assert call["overwrite"] == {"env": True, "keychain": True, "login_identifiers": []}


def test_no_overwrite_permits_nothing(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, store=FakeStorage(preflight={"env": {"exists": True},
                                                                    "keychain": {"exists": True}}))
    h.ctx.run_create_preflight()
    h.client.open()
    h.client.submit(plain())
    assert save_calls(h)[0]["overwrite"] == PERMIT_NONE


def test_a_value_that_appeared_after_the_link_was_made_is_not_permitted(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, overwrite=True,
                store=FakeStorage(preflight={"env": {"exists": False}, "keychain": {"exists": None}}))
    h.ctx.run_create_preflight()
    h.client.open()
    h.client.submit(plain())
    assert save_calls(h)[0]["overwrite"] == PERMIT_NONE


def test_another_profile_on_the_page_is_not_permitted(spec_dict, static_dir):
    h = harness(spec_dict, static_dir, overwrite=True,
                store=FakeStorage(preflight={"env": {"exists": True}, "keychain": {"exists": True}}))
    h.ctx.run_create_preflight()
    h.client.open()
    h.client.submit(plain(profile="worker"))
    assert save_calls(h)[0]["overwrite"] == PERMIT_NONE


@pytest.mark.parametrize("overwrite,ids", [(True, ["a@example.com", "b@example.com"]), (False, [])])
def test_login_permission_is_the_create_time_ids(spec_dict, static_dir, overwrite, ids):
    h = harness(spec_dict, static_dir, kind="login", overwrite=overwrite,
                store=login_store(["a@example.com", "b@example.com"]))
    h.ctx.run_create_preflight()
    h.client.open()
    h.client.submit(plain(kind="login", stores=("hermes_vault",), identifier_type="email",
                          identifier="a@example.com", password="pw", otp_secret=""))
    assert save_calls(h)[0]["overwrite"] == {"env": False, "keychain": False, "login_identifiers": ids}


class Sequence(FakeStorage):
    """``FakeStorage`` whose save rows change per save (``rows_per_save``: one rows dict per save)."""

    def __init__(self, rows_per_save, **kw):
        super().__init__(**kw)
        self.rows_per_save = list(rows_per_save)

    def __call__(self, home, request):
        if request["phase"] == "save":
            self.rows = self.rows_per_save.pop(0)
        return super().__call__(home, request)


def test_a_keychain_item_an_earlier_failed_save_made_may_be_written_again(spec_dict, static_dir):
    failed = {"saved": False, "replaced": None, "error": "keychain_verify_failed", "main_touched": False,
              "main_created": True, "new_item": True}
    store = Sequence([{"keychain": failed}, {"keychain": {"saved": True, "replaced": True, "error": None}}],
                     preflight={"keychain": {"exists": False}})
    h = harness(spec_dict, static_dir, kind="secret", keychain_item="test-made", store=store)
    h.ctx.run_create_preflight()
    h.client.open()
    first = h.client.submit(plain(kind="secret", stores=("keychain",)))
    assert first.status_code == 422
    second = h.client.submit(plain(kind="secret", stores=("keychain",)))
    assert second.status_code == 200, second.text
    a, b = save_calls(h)
    assert a["overwrite"] == PERMIT_NONE
    assert b["overwrite"] == {"env": False, "keychain": True, "login_identifiers": []}


# --- 422 store_unavailable with reason would_overwrite -------------------------------------------------------------

def test_would_overwrite_is_422_store_unavailable_not_a_failure_and_the_request_stays_open(spec_dict, static_dir):
    store = FakeStorage(preflight={"env": {"available": False, "reason": "would_overwrite", "exists": True}})
    h = harness(spec_dict, static_dir, store=store)
    h.client.open()
    r = h.client.submit(plain())
    assert r.status_code == 422
    assert r.json()["error_code"] == "store_unavailable"
    assert r.json()["stores"] == [{"store": "env", "reason": "would_overwrite"}]
    assert h.ctx.lc.state == "opened" and h.ctx.lc.failures == 0


# --- end to end: the real storage process -------------------------------------------------------------------------

def real_ctx(spec, static_dir, python=sys.executable):
    ctx = ServerContext(spec, token="T" + os.urandom(24).hex(), request_id=os.urandom(16).hex(),
                        static_dir=static_dir, public_host="h.example.ts.net", port=1, python=str(python))
    ctx.run_create_preflight()
    http = TestClient(create_app(ctx), base_url="http://127.0.0.1:1")
    client = BrowserClient(f"http://127.0.0.1:1/{ctx.token}/", client=http)
    assert client.open().status_code == 200
    return ctx, client


def test_env_value_that_appeared_after_the_link_is_kept_byte_for_byte(spec_dict, static_dir, hermes_root, canary):
    ctx, client = real_ctx(RequestSpec.from_dict(spec_dict(overwrite=True)), static_dir)
    before = b"EXA_API_KEY=old\n"
    (hermes_root / ".env").write_bytes(before)
    r = client.submit({"kind": "api_key", "target_profile": "default", "value": canary})
    assert r.status_code == 422 and r.json()["stores"] == [{"store": "env", "reason": "would_overwrite"}]
    assert (hermes_root / ".env").read_bytes() == before


def test_env_value_in_the_profile_chosen_on_the_page_is_kept(spec_dict, static_dir, hermes_root, canary):
    (hermes_root / ".env").write_text("EXA_API_KEY=default-old\n")
    worker = hermes_root / "profiles" / "worker" / ".env"
    worker.write_bytes(b"EXA_API_KEY=worker-old\n")
    ctx, client = real_ctx(RequestSpec.from_dict(spec_dict(overwrite=True)), static_dir)
    assert ctx.store_status["env"]["exists"] is True  # the requested profile has it: the page said so
    r = client.submit({"kind": "api_key", "target_profile": "worker", "value": canary})
    assert r.status_code == 422 and r.json()["stores"] == [{"store": "env", "reason": "would_overwrite"}]
    assert worker.read_bytes() == b"EXA_API_KEY=worker-old\n"


def test_env_value_the_page_named_is_overwritten(spec_dict, static_dir, hermes_root, canary):
    (hermes_root / ".env").write_text("EXA_API_KEY=old\n")
    ctx, client = real_ctx(RequestSpec.from_dict(spec_dict(overwrite=True)), static_dir)
    r = client.submit({"kind": "api_key", "target_profile": "default", "value": canary})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["stores"][0]["replaced"] is True
    assert canary in (hermes_root / ".env").read_text()


def test_keychain_item_that_appeared_after_the_link_is_kept(spec_dict, static_dir, tmp_path, canary, hermes_root):
    """Also the overwrite rule in the profile's keychain file (card 10, test 9)."""
    from test_integration_keychain import real_module_python
    from test_store_keychain import Fake, with_profile_file

    (tmp_path / "sec").mkdir()
    sec = with_profile_file(Fake(tmp_path / "sec"), hermes_root)
    python = real_module_python(tmp_path / "py", sec.path, sec)
    spec = RequestSpec.from_dict(spec_dict(kind="secret", profile_editable=False, env_var=None, overwrite=True,
                                           keychain=resolve_keychain("secret", "test-late", allow=ALLOW)))
    ctx, client = real_ctx(spec, static_dir, python)
    sec.add_item("hermes-secure-input.test-late", "hermes-secure-input", "old-value")
    r = client.submit({"kind": "secret", "target_profile": "default", "value": canary, "stores": ["keychain"]})
    assert r.status_code == 422 and r.json()["stores"] == [{"store": "keychain", "reason": "would_overwrite"}]
    assert sec.value_of("hermes-secure-input.test-late", "hermes-secure-input") == "old-value"


def test_login_that_appeared_after_the_link_is_kept(spec_dict, static_dir, hermes_root):
    from test_login_replace import pw
    from test_overwrite_stores import add_login

    sys.path.insert(0, str(__import__("browser_credentials.storage", fromlist=["x"]).hermes_agent_dir()))
    from agent.vault_store import VaultStore

    home = hermes_root / "profiles" / "worker"
    spec = RequestSpec.from_dict(spec_dict(kind="login", target_profile="worker", overwrite=True))
    ctx, client = real_ctx(spec, static_dir)
    vault = VaultStore(base_dir=home / "vault")
    first = pw()
    old = add_login(vault, "me@example.com", password=first)
    r = client.submit({"kind": "login", "target_profile": "worker", "identifier_type": "email",
                       "identifier": "me@example.com", "password": pw(), "otp_secret": "",
                       "stores": ["hermes_vault"]})
    assert r.status_code == 422 and r.json()["stores"] == [{"store": "hermes_vault", "reason": "would_overwrite"}]
    assert [m.id for m in vault.list_items()] == [old.id]
    assert vault.resolve_secret(old.id)["password"] == first
    assert "me@example.com" not in json.dumps(r.json())
