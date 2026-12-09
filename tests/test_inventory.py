"""The saved-credential inventory (docs/protocol.md 11.10): ``browser_credentials_inventory`` and ``/browser-credentials list``.

Everything runs on fakes: a temp ``HERMES_HOME`` tree, a fake ``security``, fake Hermes login backends, a fake Aside
folder with its own sqlite index, and a fake storage process. Item, site and account names use only ``example-*`` and
``hermes-secure-input-test-*``; profile names are Hermes' ``default`` and generic words as in the other test files.
"""

from __future__ import annotations

import re

import pytest

from browser_credentials import inventory
from browser_credentials.stores import keychain_file

from test_store_keychain import Fake

SVC = "hermes-secure-input.hermes-secure-input-test-key"
FIXED = "hermes-secure-input"
TMP = "hermes-secure-input.tmp.0123456789ab"


@pytest.fixture
def sec(tmp_path):
    """The fake ``security`` with ``default``'s profile home at ``sec.home`` (the Hermes root)."""
    (tmp_path / "sec").mkdir()
    return Fake(tmp_path / "sec")


def deps_for(sec, **over) -> "inventory.Deps":
    kw = dict(profile="default", hermes_root=str(sec.home), security_path=str(sec.path),
              keychain_dir=str(sec.kc_dir), lock_probe=sec.lock_probe)
    kw.update(over)
    return inventory.Deps(**kw)


def dumps(sec) -> list:
    return [c["argv"] for c in sec.calls() if c["argv"][:1] == ["dump-keychain"]]


# --- 1. masking -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, masked", [
    ("example-user@example.com", "ex***@example.com"),
    ("le@example.com", "***@example.com"),
    ("l@example.com", "***@example.com"),
    ("example-user", "ex***"),
    ("ab", "***"),
    ("a", "***"),
    ("+821012345678", "+8***"),
    ("010-1234-5678", "01***"),
    ("홍길동", "홍길***"),
    ("홍길", "***"),
    ("例子用户@example.com", "例子***@example.com"),
    ("  example-user  ", "ex***"),
])
def test_mask_keeps_two_characters_and_three_stars(raw, masked):
    assert inventory.mask_identifier(raw) == masked


def test_mask_star_count_does_not_show_the_length():
    short, long = inventory.mask_identifier("abc"), inventory.mask_identifier("abcdefghijklmnopqrstuvwxyz")
    assert short == "ab***" and long == "ab***"


@pytest.mark.parametrize("raw, masked", [
    ("@example-handle", "@e***"),  # nothing before the @: not an e-mail, the plain rule
    ("@", "***"),
    ("@@x", "@@***"),
    ("a@", "***@"),
    ("ab@example.com", "***@example.com"),
    ("abc@example.com", "ab***@example.com"),
    ("ab", "***"),
    ("a", "***"),
])
def test_mask_of_an_id_that_starts_with_at_shows_two_characters_only(raw, masked):
    assert inventory.mask_identifier(raw) == masked
    assert inventory.mask_identifier(masked) == masked


@pytest.mark.parametrize("raw", [None, "", "   ", 7, ["x"]])
def test_mask_of_an_empty_or_non_string_identifier_is_none(raw):
    assert inventory.mask_identifier(raw) is None


@pytest.mark.parametrize("raw", ["example-user@example.com", "le@example.com", "ab", "example-user"])
def test_mask_is_idempotent(raw):
    once = inventory.mask_identifier(raw)
    assert inventory.mask_identifier(once) == once


# --- 2. one allow-list filter on the way out ----------------------------------------------------------------

VALUE_KEYS = ("password", "value", "secret", "otp_secret", "encrypted_data", "label", "handle", "id", "token")
CANARY = "hermes-secure-input-test-CANARY-value"


def _dirty_raw() -> dict:
    """A raw result whose collectors mixed value fields in everywhere."""
    dirty = {k: CANARY for k in VALUE_KEYS}
    return {
        "success": True, "profile": "default", "filters": {"stores": None, "site": None, **dirty},
        "stores": [
            {"store": "hermes_vault", "status": "ok", "reason": None, "count": 1, **dirty,
             "items": [{"site": "https://example-shop.com", "identifier": "example-user@example.com",
                        "identifier_type": "email", "has_otp": True, "saved_at": "2026-12-01T10:00:00+09:00",
                        **dirty}]},
            {"store": "env", "status": "ok", "reason": None, "count": 1,
             "items": [{"env_var": "EXAMPLE_API_KEY", "saved_by_plugin": True, **dirty}]},
            {"store": "keychain_file", "name": "hermes-default", "status": "ok", "reason": None, "count": 2,
             "tmp_left": 0, **dirty,
             "items": [{"service": "hermes-secure-input.example-key", "account": "hermes-secure-input",
                        "listed": False, **dirty},
                       {"service": "hermes-secure-input.example-other", "account": "example-person",
                        "listed": False}]},
            {"store": "keychain_default", "name": "login", "status": "ok", "reason": None, "count": 1,
             "other_items_count": 3, "tmp_left": 1, **dirty,
             "items": [{"service": "example-service", "account": "example-person@example.com", "listed": True}]},
            {"store": "aside_vault", "vault": "0a1b2c3d", "profiles": ["Example"], "status": "ok", "reason": None,
             "count": 1, "identifier_visible": False, **dirty, "items": [{"site": "example-shop.com", **dirty}]},
            {"store": "bitwarden", "status": "locked", "reason": "vault_locked", "count": None, "items": [], **dirty},
        ],
        "other_profiles": [{"profile": "example-other", **dirty,
                            "stores": [{"store": "hermes_vault", "count": 1, **dirty},
                                       {"store": "keychain_file", "exists": True, "count": None, **dirty}]}],
        "totals": {"counted": 6, "uncounted_stores": ["bitwarden"], **dirty},
        "note": "example note", **dirty,
    }


def _walk(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)
    else:
        yield obj


def test_public_drops_every_field_outside_the_allow_list():
    out = inventory.public(_dirty_raw())
    found = set(_walk(out))
    assert CANARY not in found
    assert not set(VALUE_KEYS) & found
    assert set(out) == {"success", "profile", "filters", "stores", "other_profiles", "totals", "note", "usage",
                        "sessions"}  # sessions: docs/protocol.md 11.15, its own allow lists (test_sessions_list.py)
    for row in out["stores"]:
        for item in row["items"]:
            assert set(item) <= set(inventory.ITEM_FIELDS)
    assert len(inventory.ITEM_FIELDS) == 13  # 10, last_used and uses_30d (11.12), usable (11.13)


def test_public_masks_ids_and_non_plugin_keychain_accounts():
    out = inventory.public(_dirty_raw())
    rows = {r["store"]: r for r in out["stores"]}
    assert rows["hermes_vault"]["items"][0]["identifier"] == "ex***@example.com"
    kf = rows["keychain_file"]["items"]
    assert kf[0]["account"] == "hermes-secure-input" and kf[1]["account"] == "ex***"
    assert rows["keychain_default"]["items"][0]["account"] == "ex***@example.com"
    assert "example-user" not in str(out) and "example-person" not in str(out)


def test_public_keeps_the_fixed_row_fields():
    out = inventory.public(_dirty_raw())
    rows = {r["store"]: r for r in out["stores"]}
    assert set(rows["hermes_vault"]) == {"store", "status", "reason", "count", "items"}
    assert set(rows["keychain_file"]) == {"store", "name", "status", "reason", "count", "locked", "tmp_left",
                                          "items"}
    assert set(rows["keychain_default"]) == {"store", "name", "status", "reason", "count", "locked",
                                             "other_items_count", "tmp_left", "items"}
    assert set(rows["aside_vault"]) == {"store", "vault", "profiles", "status", "reason", "count",
                                        "identifier_visible", "items"}
    assert out["other_profiles"] == [{"profile": "example-other",
                                      "stores": [{"store": "hermes_vault", "count": 1},
                                                 {"store": "keychain_file", "exists": True, "count": None}]}]
    assert out["totals"] == {"counted": 6, "uncounted_stores": ["bitwarden"]}
    assert out["filters"] == {"stores": None, "site": None}


@pytest.mark.parametrize("site, shown", [
    ("https://example-user:example-pass@example.com/login", "https://example.com/login"),
    ("https://example-user@example.com", "https://example.com"),
    ("https://example.com", "https://example.com"),
    ("example.com", "example.com"),
])
def test_public_drops_the_user_part_of_a_site_address(site, shown):
    """A login backend plugin that keeps ``https://user@host`` would show the login id unmasked in ``site``."""
    out = inventory.public({"stores": [{"store": "example-backend", "status": "ok", "count": 1,
                                        "items": [{"site": site}]}]})
    assert out["stores"][0]["items"][0]["site"] == shown
    assert "example-user" not in str(out) and "example-pass" not in str(out)


def test_public_drops_non_scalar_values_in_allowed_fields():
    raw = _dirty_raw()
    raw["stores"][0]["items"][0]["site"] = {"password": CANARY}
    raw["stores"][0]["items"][0]["has_otp"] = [CANARY]
    out = inventory.public(raw)
    item = out["stores"][0]["items"][0]
    assert item["site"] is None and item["has_otp"] is None and CANARY not in str(out)


# --- 3. this profile's keychain file ------------------------------------------------------------------------

def state_file(home):
    p = home / "secure-input" / "keychain-state.json"
    return p.read_bytes() if p.exists() else None


@pytest.mark.parametrize("password_state", ["changed", "initial", None])
def test_a_locked_keychain_file_is_counted_by_name_and_never_opened(sec, password_state):
    """Locked or not, whatever its password: only the valueless dump. No unlock try, no state file written."""
    p = sec.make_keychain("default", password="example-changed" if password_state == "changed" else None,
                          locked=True)
    sec.add_item(SVC, FIXED, "v", kc=p)
    sec.add_item("hermes-secure-input.example-two", "example-person", "v", kc=p)
    sec.add_item(TMP, FIXED, "v", kc=p)
    if password_state:
        keychain_file.write_state(sec.home, "default", password_state)
    before = state_file(sec.home)
    row = inventory.collect_keychain_file(deps_for(sec))
    assert row["status"] == "ok" and row["reason"] is None and row["count"] == 2 and row["tmp_left"] == 1
    assert row["locked"] is True  # a note only, never "count unknown"
    assert sorted(i["service"] for i in row["items"]) == ["hermes-secure-input.example-two", SVC]
    assert all(i["listed"] is False for i in row["items"])
    assert [c["argv"] for c in sec.calls()] == [["dump-keychain", p]]  # no option: attributes only
    assert sec.file(p)["locked"] is True and state_file(sec.home) == before


def test_an_open_keychain_file_gives_the_same_names_and_count(sec):
    p = sec.make_keychain("default", password="example-changed", locked=False)
    sec.add_item(SVC, FIXED, "v", kc=p)
    keychain_file.write_state(sec.home, "default", "changed")
    row = inventory.collect_keychain_file(deps_for(sec))
    assert row["status"] == "ok" and row["count"] == 1 and row["tmp_left"] == 0 and row["locked"] is False
    sec.set_file(p, locked=True)
    locked = inventory.collect_keychain_file(deps_for(sec))
    assert locked["items"] == row["items"] and locked["count"] == 1 and locked["locked"] is True


def test_missing_keychain_file_is_not_set_up_with_zero(sec):
    row = inventory.collect_keychain_file(deps_for(sec))
    assert row["status"] == "not_set_up" and row["count"] == 0 and row["reason"] is None
    assert sec.calls() == []


def test_unknown_lock_state_of_the_keychain_file_still_counts_it(sec):
    p = sec.make_keychain("default", locked=False)
    sec.add_item(SVC, FIXED, "v", kc=p)
    row = inventory.collect_keychain_file(deps_for(sec, lock_probe=lambda path: None))
    assert row["status"] == "ok" and row["count"] == 1 and row["locked"] is None


def test_a_keychain_file_whose_dump_fails_is_unavailable(sec):
    p = sec.make_keychain("default", locked=True)
    sec.add_item(SVC, FIXED, "v", kc=p)
    sec.set(dump_rc=1)
    row = inventory.collect_keychain_file(deps_for(sec))
    assert row["status"] == "unavailable" and row["reason"] == "keychain_unavailable" and row["count"] is None
    assert [c["argv"][0] for c in sec.calls()] == ["dump-keychain"]


# --- 4. the default (login) keychain ------------------------------------------------------------------------

OTHER_APP = "example-other-program-service"
ALLOW = [{"id": "example-allowed", "label": "Example", "used_by": "example script", "service": "example-allowed-svc",
          "account": "example-person@example.com"}]


def default_probe(state, sec=None):
    """The lock probe: ``state`` for the fake's default keychain, the fake's own answer for a keychain file."""
    from test_store_keychain import DEFAULT_KC

    return lambda path: state if path == DEFAULT_KC else (sec.lock_probe(path) if sec else "missing")


def test_default_keychain_names_only_plugin_and_allow_list_items(sec):
    sec.add_item(SVC, FIXED, "v")
    sec.add_item(TMP, FIXED, "v")
    sec.add_item("example-allowed-svc", "example-person@example.com", "v")
    sec.add_item(OTHER_APP, "example-other-account", "v")
    sec.add_item(OTHER_APP + "-2", "example-other-account", "v")
    row = inventory.collect_keychain_default(deps_for(sec, lock_probe=default_probe("unlocked"), allow_list=ALLOW))
    assert row["store"] == "keychain_default" and row["name"] == "login" and row["status"] == "ok"
    assert row["count"] == 2 and row["other_items_count"] == 2 and row["tmp_left"] == 1
    by = {i["service"]: i for i in row["items"]}
    assert by[SVC]["listed"] is False and by["example-allowed-svc"]["listed"] is True
    assert OTHER_APP not in str(row) and "example-other-account" not in str(row)
    assert dumps(sec) == [["dump-keychain", "/Users/fake/Library/Keychains/login.keychain-db"]]


KEY_RECORDS = (  # dump-keychain also lists keys and certificates: no svce/acct, a numeric class
    'keychain: "/Users/fake/Library/Keychains/login.keychain-db"\nversion: 512\nclass: 0x0000000F \nattributes:\n'
    '    0x00000000 <uint32>=0x0000000F \n    0x00000001 <blob>="example-private-key"\n'
    'keychain: "/Users/fake/Library/Keychains/login.keychain-db"\nversion: 512\nclass: 0x00000010 \nattributes:\n'
    '    0x00000000 <uint32>=0x00000010 \n    0x00000001 <blob>="example-public-key"\n'
    'keychain: "/Users/fake/Library/Keychains/login.keychain-db"\nversion: 512\nclass: 0x80001000 \nattributes:\n'
    '    "alis"<blob>="example-certificate"\n')
INET_RECORD = (
    'keychain: "/Users/fake/Library/Keychains/login.keychain-db"\nversion: 512\nclass: "inet"\nattributes:\n'
    '    "acct"<blob>="example-web-account"\n    "srvr"<blob>="example-web.example.com"\n')


def test_default_keychain_other_items_count_only_password_items(sec):
    """Keys and certificates are not "items of other programs": only genp and inet records are counted."""
    sec.add_item(SVC, FIXED, "v")
    sec.add_item(OTHER_APP, "example-other-account", "v")
    sec.set(dump_extra=KEY_RECORDS + INET_RECORD)
    row = inventory.collect_keychain_default(deps_for(sec, lock_probe=default_probe("unlocked")))
    assert row["status"] == "ok" and row["count"] == 1
    assert row["other_items_count"] == 2  # the genp of another program and the inet, not the three key records


def test_locked_default_keychain_is_counted_by_name_and_never_opened(sec):
    sec.add_item(SVC, FIXED, "v")
    sec.add_item(OTHER_APP, "example-other-account", "v")
    unlocked = inventory.collect_keychain_default(deps_for(sec, lock_probe=default_probe("unlocked")))
    sec.reset_log()
    row = inventory.collect_keychain_default(deps_for(sec, lock_probe=default_probe("locked")))
    assert row["status"] == "ok" and row["reason"] is None and row["count"] == 1 and row["locked"] is True
    assert row["other_items_count"] == 1 and row["items"] == unlocked["items"] and unlocked["locked"] is False
    assert [c["argv"] for c in sec.calls()] == [["default-keychain"],
                                                ["dump-keychain", "/Users/fake/Library/Keychains/login.keychain-db"]]


def test_default_keychain_whose_dump_fails_is_unavailable(sec):
    sec.set(dump_rc=1)
    row = inventory.collect_keychain_default(deps_for(sec, lock_probe=default_probe("locked")))
    assert row["status"] == "unavailable" and row["reason"] == "keychain_unavailable" and row["count"] is None


def test_default_keychain_that_cannot_be_found_is_unavailable(sec):
    sec.set(default_rc=1)
    row = inventory.collect_keychain_default(deps_for(sec, lock_probe=default_probe("unlocked")))
    assert row["status"] == "unavailable" and row["reason"] == "keychain_unavailable" and dumps(sec) == []


# --- 5. this profile's .env ---------------------------------------------------------------------------------

def write_env(home, text):
    home.mkdir(parents=True, exist_ok=True)
    (home / ".env").write_text(text)


def record_placement(root, env_var, profile):
    from browser_credentials.stores import placements
    placements.record(root, f"api_key|{env_var}", [{"store": "env", "saved": True, "profile": profile,
                                                     "env_var": env_var}], when="2026-12-01T10:00:00+09:00")


ENV_TEXT = ("# example comment\n"
            f"EXAMPLE_API_KEY={CANARY}\n"
            "EXAMPLE_SETTING=plain-setting\n"
            "EXAMPLE_EMPTY_TOKEN=\n"
            "EXAMPLE_QUOTED_SECRET=\"\"\n"
            f"export EXAMPLE_PLUGIN_VAR=\"{CANARY}\"\n"
            f"EXAMPLE_SPACED_PASSWORD = {CANARY}\n"
            "not a line\n")


def test_env_counts_secret_names_and_plugin_names_with_a_value(sec):
    write_env(sec.home, ENV_TEXT)
    record_placement(sec.home, "EXAMPLE_PLUGIN_VAR", "default")
    record_placement(sec.home, "EXAMPLE_API_KEY", "example-other")  # saved by the plugin, but in another profile
    row = inventory.collect_env(deps_for(sec))
    assert row["status"] == "ok" and row["count"] == 3
    assert row["items"] == [{"env_var": "EXAMPLE_API_KEY", "saved_by_plugin": False},
                            {"env_var": "EXAMPLE_PLUGIN_VAR", "saved_by_plugin": True},
                            {"env_var": "EXAMPLE_SPACED_PASSWORD", "saved_by_plugin": False}]
    assert CANARY not in str(row) and "plain-setting" not in str(row)


def test_env_without_a_file_is_zero(sec):
    row = inventory.collect_env(deps_for(sec))
    assert row["status"] == "ok" and row["count"] == 0 and row["items"] == []


# --- 10. Hermes login backends ------------------------------------------------------------------------------

class FakeBackend:
    def __init__(self, name, items=(), *, needs_unlock=False, unlocked=True, raises=False):
        self.name, self.display_name, self.prefix = name, name.title(), name + ":"
        self.needs_unlock, self._unlocked, self._items, self._raises = needs_unlock, unlocked, list(items), raises
        self.calls = []

    def is_unlocked(self):
        self.calls.append("is_unlocked")
        return self._unlocked

    def list_items(self):
        self.calls.append("list_items")
        if self._raises:
            raise RuntimeError(f"backend failure {CANARY}")
        return list(self._items)

    def unlock(self, master):
        self.calls.append("unlock")

    def resolve_password(self, handle):
        self.calls.append("resolve_password")
        return CANARY


def meta(origin, identifier, kind="login", has_otp=False, label="example label", **kw):
    from agent.vault_store import VaultItemMeta
    return VaultItemMeta(id="vault_" + str(abs(hash(f"{origin}{identifier}"))), kind=kind, label=label, origin=origin,
                         created_at="2026-12-01T01:00:00+00:00", identifier_type="email", identifier=identifier,
                         has_otp=has_otp, **kw)


def test_hermes_vault_lists_logins_with_masked_ids_and_no_label_or_handle(sec):
    local = FakeBackend("local", [meta("https://example-shop.com", "example-user@example.com", has_otp=True,
                                       label="example-user@example.com login"),
                                  meta("https://admin.example.com", "example-admin"),
                                  meta(None, "", kind="payment")])
    rows = inventory.collect_backends(deps_for(sec, backends=lambda: [local]))
    assert len(rows) == 1 and rows[0]["store"] == "hermes_vault" and rows[0]["status"] == "ok"
    assert rows[0]["count"] == 2
    out = inventory.public({"stores": rows})["stores"][0]
    assert out["items"][0] == {"site": "https://example-shop.com", "identifier": "ex***@example.com",
                               "identifier_type": "email", "has_otp": True, "saved_at": "2026-12-01T01:00:00+00:00"}
    assert "example-user" not in str(out) and "vault_" not in str(out) and "login" not in str(out["items"])


def test_locked_backend_is_locked_with_unknown_count_and_is_never_opened(sec):
    bw = FakeBackend("bitwarden", [meta("https://example.com", "x")], needs_unlock=True, unlocked=False)
    rows = inventory.collect_backends(deps_for(sec, backends=lambda: [FakeBackend("local"), bw]))
    assert rows[1] == {"store": "bitwarden", "status": "locked", "reason": "vault_locked", "count": None, "items": []}
    assert "unlock" not in bw.calls and "list_items" not in bw.calls and "resolve_password" not in bw.calls


def test_a_backend_that_raises_is_unavailable_and_its_text_is_dropped(sec):
    rows = inventory.collect_backends(deps_for(sec, backends=lambda: [FakeBackend("onepassword", raises=True)]))
    assert rows == [{"store": "onepassword", "status": "unavailable", "reason": "internal_error", "count": None,
                     "items": []}]


# --- 9. the Aside vault -------------------------------------------------------------------------------------

@pytest.fixture
def aside(tmp_path, monkeypatch):
    from helpers.fake_aside import make_fake_aside
    fake = make_fake_aside(tmp_path / "aside")
    for k, v in fake.env().items():
        monkeypatch.setenv(k, v)
    return fake


def with_states(fake, vault, states: dict):
    """Give the fake vault index the ``state`` column of the real file (measured: ``active``) and set it."""
    import sqlite3
    db = fake.home / "password-manager" / "accounts" / vault / "vault.encrypted.db"
    con = sqlite3.connect(str(db))
    if "state" not in [r[1] for r in con.execute("pragma table_info(items)")]:
        con.execute("alter table items add column state text default 'active'")
    for iid, state in states.items():
        con.execute("update items set state = ? where id = ?", (state, iid))
    con.commit()
    con.close()


def snapshot(folder):
    """The fake Aside folders (its own call log and state file aside)."""
    return sorted((str(p.relative_to(folder)), p.stat().st_size) for p in folder.rglob("*")
                  if p.is_file() and p.name not in ("calls.jsonl", "state.json"))


def test_aside_vault_counts_live_items_and_their_sites_read_only(sec, aside, monkeypatch):
    aside.add_profile(0, profile_id="p0", profile_path="Profile 0", label="Example", vault="example-vault-a",
                      email="example-person@example.com")
    a = aside.add_item("example-vault-a", title="t", user="example-user", password="pw", host="example-shop.com")
    aside.add_item("example-vault-a", title="t", user="example-user2", password="pw", host="login.example.com")
    gone = aside.add_item("example-vault-a", title="t", user="example-old", password="pw", host="example-gone.com")
    with_states(aside, "example-vault-a", {gone: "deleted", a: "active"})
    import sqlite3
    real, uris = sqlite3.connect, []
    monkeypatch.setattr(inventory.sqlite3, "connect", lambda target, **kw: uris.append((target, kw)) or real(target, **kw))
    before = snapshot(aside.folder)
    rows = inventory.collect_aside(deps_for(sec))
    assert snapshot(aside.folder) == before
    assert len(rows) == 1
    row = rows[0]
    from browser_credentials.aside import vault_id
    assert row["vault"] == vault_id("example-vault-a") and row["profiles"] == ["Example"]
    assert row["status"] == "ok" and row["count"] == 2 and row["identifier_visible"] is False
    assert sorted(i["site"] for i in row["items"]) == ["example-shop.com", "login.example.com"]
    # No -wal file beside the index (the app is not running): opened immutable, so no side file is made.
    assert not list(aside.folder.rglob("*.db-wal"))
    assert uris and all("immutable=1" in u and kw.get("uri") is True for u, kw in uris)
    assert aside.repl_calls() == []  # no vault screen
    assert "example-person" not in str(row) and "example-vault-a" not in str(row) and "example-user" not in str(row)


def wal_index(folder, n_items):
    """A WAL-mode index like the real file (``items`` with ``state``, ``url_index``), checkpointed and closed: no
    ``-wal`` or ``-shm`` file is left beside it."""
    import sqlite3
    folder.mkdir(parents=True, exist_ok=True)
    db = folder / "vault.encrypted.db"
    con = sqlite3.connect(str(db))
    assert con.execute("pragma journal_mode=wal").fetchone()[0] == "wal"
    con.execute("create table items (id text primary key, state text, encrypted_data blob)")
    con.execute("create table url_index (item_id text, domain text)")
    for i in range(n_items):
        con.execute("insert into items values (?, 'active', x'00')", (f"example-item-{i}",))
        con.execute("insert into url_index values (?, ?)", (f"example-item-{i}", f"example-{i}.example.com"))
    con.commit()
    con.execute("pragma wal_checkpoint(truncate)")
    con.close()
    return db


def files_of(folder):
    return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in folder.iterdir())


def test_aside_index_without_its_side_files_makes_no_file(tmp_path):
    folder = tmp_path / "example-vault-folder"
    wal_index(folder, 3)
    assert [p.name for p in folder.iterdir()] == ["vault.encrypted.db"]  # the app is not running
    before, dir_mtime = files_of(folder), folder.stat().st_mtime_ns
    assert inventory.aside_index(str(folder)) == (3, ["example-0.example.com", "example-1.example.com",
                                                      "example-2.example.com"])
    assert inventory.aside_index(str(folder), "example-1.example.com") == (1, ["example-1.example.com"])
    assert files_of(folder) == before and folder.stat().st_mtime_ns == dir_mtime


def test_aside_index_with_a_live_write_ahead_log_counts_the_newest_rows(tmp_path):
    import sqlite3
    folder = tmp_path / "example-vault-folder"
    db = wal_index(folder, 2)
    app = sqlite3.connect(str(db))  # the running app: its writes sit in the -wal file, not checkpointed
    app.execute("pragma wal_autocheckpoint=0")
    app.execute("insert into items values ('example-item-new', 'active', x'00')")
    app.execute("insert into url_index values ('example-item-new', 'example-new.example.com')")
    app.commit()
    try:
        assert (folder / "vault.encrypted.db-wal").is_file()
        names = sorted(p.name for p in folder.iterdir())
        got = inventory.aside_index(str(folder))
        assert got is not None and got[0] == 3 and "example-new.example.com" in got[1]
        assert sorted(p.name for p in folder.iterdir()) == names
    finally:
        app.close()


def test_aside_index_without_a_state_column_counts_every_row(sec, aside):
    aside.add_profile(0, profile_id="p0", profile_path="Profile 0", label="Example", vault="example-vault-a")
    aside.add_item("example-vault-a", title="t", user="u", password="pw", host="example-shop.com")
    rows = inventory.collect_aside(deps_for(sec))
    assert rows[0]["count"] == 1 and rows[0]["items"] == [{"site": "example-shop.com"}]


def test_aside_not_usable_is_one_not_set_up_row(sec, aside, monkeypatch):
    rows = inventory.collect_aside(deps_for(sec))
    assert rows == [{"store": "aside_vault", "vault": None, "profiles": [], "identifier_visible": False,
                     "status": "not_set_up", "reason": "no_vault_account", "count": 0, "items": []}]
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_BIN", str(aside.folder / "missing-aside"))
    assert inventory.collect_aside(deps_for(sec))[0]["reason"] == "aside_not_found"
    off = inventory.collect_aside(deps_for(sec, aside_enabled=False))[0]
    assert off["status"] == "not_set_up" and off["reason"] == "aside_vault_disabled" and off["count"] == 0


def test_aside_switched_off_is_zero_and_not_an_uncounted_store():
    """A store the person switched off is not "count unknown": like aside_not_found, 0 and out of the uncounted."""
    row = inventory.collect_aside(inventory.Deps(profile="x", hermes_root="/nonexistent", aside_enabled=False))
    assert row == [{"store": "aside_vault", "vault": None, "profiles": [], "identifier_visible": False,
                    "status": "not_set_up", "reason": "aside_vault_disabled", "count": 0, "items": []}]
    out = inventory.build(inventory.Deps(profile="x", hermes_root="/nonexistent", aside_enabled=False),
                          stores=["aside_vault"])
    assert out["totals"] == {"counted": 0, "uncounted_stores": []}
    lines = inventory.slack_text(out, prefix="!").splitlines()
    assert lines[1] == "합계 0개(아래 저장소 줄의 개수를 더한 값)", lines[1]
    assert lines[2] == "Aside 금고 없음", lines[2]
    assert "[Aside 금고] 설정에서 꺼져 있어 보지 않았습니다" in lines


# --- 5. other profiles: counts only -------------------------------------------------------------------------

def add_logins(home, *ids, origin="https://admin.example.com"):
    import sys
    from browser_credentials.storage import hermes_agent_dir
    if str(hermes_agent_dir()) not in sys.path:
        sys.path.append(str(hermes_agent_dir()))
    from agent.vault_store import VaultStore
    vault = VaultStore(base_dir=home / "vault")
    for i in ids:
        vault.add_item(kind="login", label="example", origin=origin,
                       secret={"identifier_type": "email", "identifier": i, "password": CANARY})
    return vault


def test_storage_count_phase_says_only_how_many_logins(hermes_root):
    import json
    import subprocess
    import sys
    from browser_credentials.storage import PLUGIN_ROOT, _child_env, run_storage
    home = hermes_root / "profiles" / "worker"
    add_logins(home, "example-a@example.com", "example-b@example.com", origin="https://example-shop.com")
    request = {"phase": "count", "kind": "inventory", "stores": [], "request_id": "0" * 32, "profile": "worker"}
    raw = run_storage(sys.executable, home, request)
    assert raw["count"] == {"hermes_vault": {"available": True, "reason": None, "count": 2}}
    from browser_credentials import storage
    request = dict(request, keychain_dir=storage.child_keychain_dir())  # never ~/Library/Keychains (conftest)
    out = subprocess.run([sys.executable, "-P", "-m", "browser_credentials.storage"], input=json.dumps(request),
                         capture_output=True, text=True, env=_child_env(home), cwd=str(PLUGIN_ROOT), timeout=60).stdout
    assert "example-a" not in out and "example-shop" not in out and CANARY not in out
    empty = hermes_root / "profiles" / "example-empty"
    empty.mkdir()
    assert run_storage(sys.executable, empty, request)["count"]["hermes_vault"]["count"] == 0
    assert not (empty / "vault").exists()


def tree(folder):
    return sorted((str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns)
                  for p in folder.rglob("*") if p.is_file())


def test_other_profiles_give_counts_only_and_their_keychain_file_is_never_touched(sec, hermes_root):
    import sys
    from browser_credentials.storage import run_storage
    other = hermes_root / "profiles" / "worker"
    add_logins(other, "example-a@example.com")
    write_env(other, f"EXAMPLE_API_KEY={CANARY}\nEXAMPLE_OTHER_TOKEN={CANARY}\nEXAMPLE_SETTING=x\n")
    p = sec.make_keychain("worker", password="example-changed", locked=True)
    sec.add_item(SVC, FIXED, "v", kc=p)
    probes = []
    deps = deps_for(sec, hermes_root=str(hermes_root), lock_probe=lambda path: probes.append(path) or "locked",
                    check_store=lambda home, req: run_storage(sys.executable, home, req))
    before = tree(other)
    out = inventory.collect_other_profiles(deps)
    assert tree(other) == before and not (other / "secure-input").exists()
    assert out == [{"profile": "worker", "stores": [{"store": "hermes_vault", "count": 1}, {"store": "env", "count": 2},
                                                     {"store": "keychain_file", "exists": True, "count": None}]}]
    assert sec.calls() == [] and probes == []
    assert "example-a" not in str(out) and "EXAMPLE_API_KEY" not in str(out)


# --- the whole collection: filters, totals, time limits -----------------------------------------------------

def full_deps(sec, hermes_root, backends, **over):
    kw = dict(hermes_root=str(hermes_root), lock_probe=default_probe("unlocked", sec), backends=lambda: backends,
              check_store=lambda home, req: {"count": {"hermes_vault": {"available": True, "reason": None,
                                                                         "count": 1}}})
    kw.update(over)
    return deps_for(sec, **kw)


def test_build_collects_every_store_and_totals_only_this_profile(sec, hermes_root):
    write_env(hermes_root, f"EXAMPLE_API_KEY={CANARY}\n")
    sec.add_item(SVC, FIXED, "v")
    sec.add_item(OTHER_APP, "x", "v")
    local = FakeBackend("local", [meta("https://example-shop.com", "example-user@example.com")])
    bw = FakeBackend("bitwarden", needs_unlock=True, unlocked=False)
    out = inventory.build(full_deps(sec, hermes_root, [local, bw]))
    assert out["success"] is True and out["profile"] == "default"
    names = [r["store"] for r in out["stores"]]
    assert names == ["hermes_vault", "bitwarden", "env", "keychain_file", "keychain_default", "aside_vault"]
    rows = {r["store"]: r for r in out["stores"]}
    assert rows["keychain_default"]["count"] == 1 and rows["keychain_default"]["other_items_count"] == 1
    assert out["totals"] == {"counted": 3, "uncounted_stores": ["bitwarden"]}  # vault 1 + env 1 + keychain 1
    assert [p["profile"] for p in out["other_profiles"]] == ["worker"]
    assert out["note"] == " ".join([inventory.NOTE, inventory.VAULT_LOCKED_NOTE, inventory.KEYCHAIN_NOTE])
    assert out == inventory.public(out)


def test_a_locked_profile_keychain_is_counted_and_left_temp_items_are_in_the_note(sec, hermes_root):
    p = sec.make_keychain("default", password="example-changed", locked=True)
    sec.add_item(SVC, FIXED, "v", kc=p)
    keychain_file.write_state(hermes_root, "default", "changed")
    sec.add_item(TMP, FIXED, "v")
    out = inventory.build(full_deps(sec, hermes_root, [FakeBackend("local")], keychain_dir=str(sec.kc_dir)))
    assert out["note"] == " ".join([inventory.NOTE, inventory.KEYCHAIN_NOTE, inventory.TMP_LEFT_NOTE])
    assert "keychain_file" not in out["totals"]["uncounted_stores"]
    row = next(r for r in out["stores"] if r["store"] == "keychain_file")
    assert row["status"] == "ok" and row["count"] == 1 and row["locked"] is True
    assert not hasattr(inventory, "KEYCHAIN_LOCKED_NOTE")
    assert not [c for c in sec.calls() if c["argv"][:1] == ["-i"] or "unlock-keychain" in c["argv"]]
    assert "사이트 주소" in inventory.KEYCHAIN_NOTE and "아이디" in inventory.KEYCHAIN_NOTE
    text = inventory.slack_text(out, prefix="!")
    head = next(ln for ln in text.splitlines() if ln.startswith("[프로필 키체인"))
    assert head == "[프로필 키체인 hermes-default] 1개, 잠겨 있어 열지 않고 이름만 읽었습니다", head
    assert "keychain-unlock" not in text and "건수 모름" not in head


def test_a_store_that_hangs_or_raises_leaves_the_rest(sec, hermes_root, monkeypatch):
    import time
    monkeypatch.setattr(inventory, "STORE_TIMEOUT_S", 0.3)
    monkeypatch.setattr(inventory, "TOTAL_TIMEOUT_S", 0.6)

    class Slow(FakeBackend):
        def list_items(self):
            time.sleep(2)
            return []

    def boom(deps):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(inventory, "collect_env", boom)
    started = time.monotonic()
    out = inventory.build(full_deps(sec, hermes_root, [FakeBackend("local"), Slow("bitwarden")]))
    assert time.monotonic() - started < 1.5
    rows = {r["store"]: r for r in out["stores"]}
    assert out["success"] is True and rows["hermes_vault"]["status"] == "ok"
    assert rows["bitwarden"] == {"store": "bitwarden", "status": "unavailable", "reason": "store_timeout",
                                 "count": None, "items": []}
    assert rows["env"]["status"] == "unavailable" and rows["env"]["reason"] == "internal_error"
    assert CANARY not in str(out)


def test_site_keeps_the_host_and_its_subdomains_and_drops_siteless_stores(sec, hermes_root, aside):
    aside.add_profile(0, profile_id="p0", profile_path="Profile 0", label="Example", vault="example-vault-a")
    aside.add_item("example-vault-a", title="t", user="u", password="pw", host="login.example.com")
    aside.add_item("example-vault-a", title="t", user="u", password="pw", host="notexample.com")
    local = FakeBackend("local", [meta("https://example.com", "example-a"), meta("https://admin.example.com", "ex-b"),
                                  meta("https://badexample.com", "example-c"), meta("https://example.org", "ex-d")])
    for site in ("example.com", "https://EXAMPLE.com/login?x=1", "EXAMPLE.COM."):
        out = inventory.build(full_deps(sec, hermes_root, [local]), site=site)
        assert out["success"] is True and out["filters"]["site"] == "example.com", site
        assert [r["store"] for r in out["stores"]] == ["hermes_vault", "aside_vault"]
        rows = {r["store"]: r for r in out["stores"]}
        assert sorted(i["site"] for i in rows["hermes_vault"]["items"]) == ["https://admin.example.com",
                                                                            "https://example.com"]
        assert rows["hermes_vault"]["count"] == 2
        assert rows["aside_vault"]["items"] == [{"site": "login.example.com"}] and rows["aside_vault"]["count"] == 1
        assert out["other_profiles"] == [] and out["totals"]["counted"] == 3


def test_site_that_leaves_every_chosen_store_out_says_why(sec, hermes_root):
    out = inventory.build(full_deps(sec, hermes_root, [FakeBackend("local")]), stores=["keychain"],
                          site="example.com")
    assert out["success"] is True and out["stores"] == []
    text = inventory.slack_text(out, prefix="!")
    assert inventory.SITE_LEFT_OUT_KO in text.splitlines(), text
    assert ".env" in inventory.SITE_LEFT_OUT_KO and "키체인" in inventory.SITE_LEFT_OUT_KO
    full = inventory.slack_text(inventory.build(full_deps(sec, hermes_root, [FakeBackend("local")]),
                                                site="example.com"), prefix="!")
    assert inventory.SITE_LEFT_OUT_KO not in full  # a row is left: nothing to explain


def test_stores_picks_rows_and_keychain_means_both_keychains(sec, hermes_root):
    out = inventory.build(full_deps(sec, hermes_root, [FakeBackend("local")]), stores=["keychain"])
    assert [r["store"] for r in out["stores"]] == ["keychain_file", "keychain_default"]
    assert out["filters"]["stores"] == ["keychain"]
    assert out["other_profiles"] == [{"profile": "worker",
                                      "stores": [{"store": "keychain_file", "exists": False, "count": None}]}]


@pytest.mark.parametrize("stores, site", [(["example-unknown"], None), ("env", None), ([3], None),
                                          (None, "ftp://example.com"), (None, "not a host"), (None, 7),
                                          (["local"], None)])
def test_unknown_arguments_read_nothing(sec, hermes_root, stores, site):
    local = FakeBackend("local", [meta("https://example.com", "example-a")])
    calls = []
    out = inventory.build(full_deps(sec, hermes_root, [local],
                                    check_store=lambda h, r: calls.append(r) or {}), stores=stores, site=site)
    assert out["success"] is False and out["stores"] == [] and out["other_profiles"] == []
    assert out["note"] == inventory.ARGS_NOTE
    assert local.calls == [] and sec.calls() == [] and calls == []


# --- 8. the Slack text (the command's answer) ---------------------------------------------------------------

FORBIDDEN = ("\u00b7", "\u2014", "\u2192")  # middle dot, em dash, arrow


def sample(n_sites=1) -> dict:
    raw = _dirty_raw()
    raw["stores"][0]["items"] = [{"site": f"https://example-{i}.example.com", "identifier": "example-user@example.com",
                                  "identifier_type": "email", "has_otp": i == 0} for i in range(n_sites)]
    raw["stores"][0]["count"] = n_sites
    return inventory.public(raw)


def test_slack_text_sums_up_first_then_each_store_then_other_profiles():
    text = inventory.slack_text(sample(), prefix="!")
    lines = text.splitlines()
    assert lines[0].startswith("저장된 자격증명") and "합계 6개" in text
    assert "ex***@example.com" in text and "https://example-0.example.com" in text
    assert "[Bitwarden] 잠김, 건수 모름" in text and "!browser-credentials bitwarden-unlock" in text
    assert "- `EXAMPLE_API_KEY` (이 플러그인이 저장)" in lines and "hermes-secure-input.example-key" in text
    assert "다른 프로그램 항목 3개" in text and "0a1b2c3d" in text and "example-shop.com" in text
    other = [ln for ln in lines if ln.startswith("다른 프로필")]
    assert other and "example-other" in other[0] and lines.index(other[0]) > lines.index("[.env] 1개")
    # The result's note speaks to the agent ("사용자에게 ... 알리세요", tool names): the person gets NOTE only.
    assert lines[-1] == inventory.NOTE and "example note" not in text and "browser_credentials_" not in text
    for bad in (CANARY, "example-user@", "example-person", *FORBIDDEN, *VALUE_KEYS[:5]):
        assert bad not in text, bad


def test_slack_text_names_the_uncounted_stores_as_their_rows_do():
    raw = sample()
    raw["stores"].append({"store": "aside_vault", "vault": "5e6f7a8b", "profiles": ["example-work"],
                          "status": "unavailable", "reason": "store_timeout", "count": None,
                          "identifier_visible": False, "items": []})
    raw["totals"]["uncounted_stores"] = ["bitwarden", "aside_vault"]
    line = inventory.slack_text(raw, prefix="!").splitlines()[1]
    assert line.endswith("건수를 모르는 저장소: Bitwarden, Aside 금고 5e6f7a8b(example-work)"), line
    assert "합계 6개(아래 저장소 줄의 개수를 더한 값)" in line


def test_slack_text_says_what_the_total_leaves_out():
    text = inventory.slack_text(sample(), prefix="!")
    assert "다른 프로그램 항목 3개는 이름을 보이지 않고 합계에 넣지 않습니다" in text
    assert "남은 임시 키체인 항목 1개(합계에 넣지 않음): browser-credentials README의" in text
    assert "다른 프로필(건수만, 합계에 넣지 않음): example-other" in text


def test_slack_text_says_to_list_again_after_opening_and_what_a_timeout_is():
    raw = sample()
    raw["stores"].append({"store": "aside_vault", "vault": "5e6f7a8b", "profiles": [], "status": "unavailable",
                          "reason": "store_timeout", "count": None, "identifier_visible": False, "items": []})
    text = inventory.slack_text(raw, prefix="!")
    assert "[Bitwarden] 잠김, 건수 모름. !browser-credentials bitwarden-unlock으로 연 뒤 다시 조회하세요" in text
    assert "[Aside 금고 5e6f7a8b] 확인하지 못했습니다(사유 store_timeout, 20초 안에 답이 없음). 다시 조회해 보세요" in text


def test_slack_text_says_why_an_aside_count_differs_from_its_sites():
    text = inventory.slack_text(sample(), prefix="!")
    head = next(ln for ln in text.splitlines() if ln.startswith("[Aside 금고"))
    assert "곳(한 사이트에 항목이 여럿이거나 주소 없는 항목이 있으면 항목 수와 다릅니다)" in head, head


def test_slack_text_uses_the_slash_prefix_outside_slack():
    assert "/browser-credentials bitwarden-unlock" in inventory.slack_text(sample(), prefix="/")


def test_slack_text_folds_a_long_store():
    text = inventory.slack_text(sample(50), prefix="!")
    shown = [ln for ln in text.splitlines() if ln.startswith("- https://example-")]
    # A login backend lists logins, counted in 개 like its head line; only the Aside vault lists sites (곳).
    assert len(shown) == inventory.FOLD_AFTER and f"- 외 {50 - inventory.FOLD_AFTER}개" in text.splitlines()


def test_slack_text_stays_inside_one_slack_message():
    raw = sample(3000)
    raw["stores"] = [dict(raw["stores"][0], store=f"example-backend-{i}") for i in range(40)]
    big = [dict(r, site="https://" + "x" * 200 + ".example.com") for r in raw["stores"][0]["items"]]
    raw["stores"][0]["items"] = big
    text = inventory.slack_text(raw, prefix="!")
    assert len(text) <= inventory.TEXT_LIMIT


def _slack_format(text: str) -> str:
    """The text as Hermes' Slack adapter sends it (gateway reply path: _format_chunks -> format_message)."""
    from plugins.platforms.slack.adapter import SlackAdapter
    return SlackAdapter.__new__(SlackAdapter).format_message(text)


def test_masked_ids_and_names_survive_the_slack_adapter_formatting():
    raw = _dirty_raw()
    raw["stores"][0]["items"] = [
        {"site": "https://example-a.example.com", "identifier": "example-user@example.com", "identifier_type": "email"},
        {"site": "https://example-b.example.com", "identifier": "le@example.com", "identifier_type": "email"},
        {"site": "https://example-c.example.com", "identifier": "example-login", "identifier_type": "username"},
        {"site": "https://example-d.example.com", "identifier": "a`bcdef@example.com", "identifier_type": "email"}]
    for row in raw["stores"]:
        if row["store"] == "env":
            row["items"] = [{"env_var": "EXAMPLE_API_KEY_ONE", "saved_by_plugin": True},
                            {"env_var": "EXAMPLE_OTHER_TOKEN", "saved_by_plugin": False}]
            row["count"] = 2
        if row["store"] == "keychain_default":
            row["items"] = [{"service": "example_allowed_service", "account": "example-person", "listed": True},
                            {"service": "hermes-secure-input.example_key", "account": "hermes-secure-input",
                             "listed": False}]
    text = inventory.slack_text(inventory.public(raw), prefix="!")
    sent = _slack_format(text)
    assert "_*_" not in sent and "*_" not in sent and "_*" not in sent
    for shown in ("`ex***@example.com`", "`***@example.com`", "`ex***`", "`a***@example.com`",
                  "`EXAMPLE_API_KEY_ONE`", "`EXAMPLE_OTHER_TOKEN`", "`example_allowed_service`", "`ex***`",
                  "`hermes-secure-input.example_key`", "`hermes-secure-input`"):
        assert shown in sent, shown
    assert sent.count("`") % 2 == 0


def test_summary_line_has_short_states_and_the_open_command_only_in_the_block_head():
    text = inventory.slack_text(sample(), prefix="!")
    lines = text.splitlines()
    summary = lines[2]
    assert "Bitwarden 잠김" in summary and "열려면" not in summary and "건수 모름" not in summary
    assert "." not in summary.replace(".env", "")
    head = next(ln for ln in lines if ln.startswith("[Bitwarden]"))
    assert "!browser-credentials bitwarden-unlock" in head
    assert sum("bitwarden-unlock" in ln for ln in lines) == 1


def test_text_limit_is_the_slack_adapter_message_length():
    import re
    from browser_credentials.storage import hermes_agent_dir
    src = (hermes_agent_dir() / "plugins" / "platforms" / "slack" / "adapter.py").read_text()
    assert int(re.search(r"MAX_MESSAGE_LENGTH = (\d+)", src).group(1)) == inventory.TEXT_LIMIT


# --- 4.1 the command line -----------------------------------------------------------------------------------

def test_list_command_parses_stores_and_site():
    from browser_credentials.command import USAGE, parse_command
    assert "/browser-credentials list [--store <이름>]... [--site <호스트>]" in USAGE
    cmd = parse_command("list")
    assert cmd.action == "list" and cmd.stores == () and cmd.site is None
    cmd = parse_command("list --store keychain --store env --site https://example.com/login")
    assert cmd.stores == ("keychain", "env") and cmd.site == "https://example.com/login"


@pytest.mark.parametrize("raw", ["list example", "list --store", "list --site a --site b", "list --profile x",
                                 "list --purpose x"])
def test_list_command_takes_only_store_and_site(raw):
    from browser_credentials.command import CommandError, parse_command
    with pytest.raises(CommandError):
        parse_command(raw)


# --- 4.1 the tool, the command and the audit line -----------------------------------------------------------

@pytest.fixture
def svc(sec, hermes_root, monkeypatch):
    from browser_credentials import plugin as plugin_mod
    from test_plugin import FakeCtx
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(sec.kc_dir))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_SECURITY", str(sec.path))
    monkeypatch.setattr(plugin_mod, "LOCK_PROBE", default_probe("unlocked", sec))
    backends = [FakeBackend("local", [meta("https://example-shop.com", "example-user@example.com")]),
                FakeBackend("bitwarden", needs_unlock=True, unlocked=False)]
    monkeypatch.setattr(inventory, "core_backends", lambda: backends)
    s = plugin_mod.BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root),
                               check_store=lambda home, req: {"count": {"hermes_vault": {
                                   "available": True, "reason": None, "count": 1}}})
    s.backends = backends
    return s


def audit_lines(hermes_root, profile="default"):
    import json
    p = hermes_root / ("" if profile == "default" else f"profiles/{profile}") / "logs" / "secure-input.jsonl"
    return [json.loads(ln) for ln in p.read_text().splitlines()] if p.exists() else []


def test_tool_returns_the_public_result_and_logs_counts_only(svc, hermes_root):
    import json
    out = json.loads(svc.tool_inventory({}))
    assert out["success"] is True and out["profile"] == "default"
    assert out == inventory.public(out)
    assert out["stores"][0]["items"][0]["identifier"] == "ex***@example.com"
    lines = audit_lines(hermes_root)
    assert len(lines) == 1 and lines[0]["event"] == "inventory" and lines[0]["kind"] == "inventory"
    line = lines[0]
    assert line["request_id"] is None and line["path_fp"] is None and line["stores"] == []
    assert line["storage"] == {"type": "inventory"} and line["requester"]["type"] == "agent"
    detail = line["detail"]
    assert set(detail) == {"entry", "filtered", "stores", "other_profiles"}  # card 4.4: these four only
    assert detail["entry"] == "tool" and detail["filtered"] is False
    assert {"store": "hermes_vault", "status": "ok", "count": 1} in detail["stores"]
    assert {"store": "bitwarden", "status": "locked", "count": None} in detail["stores"]
    assert {"store": "aside_vault", "status": "not_set_up", "count": 0, "vault": None} in detail["stores"]
    assert detail["other_profiles"] == [{"profile": "worker", "stores": [
        {"store": "hermes_vault", "count": 1}, {"store": "env", "count": 0},
        {"store": "keychain_file", "exists": False, "count": None}]}]
    text = json.dumps(lines)
    assert "example-shop" not in text and "ex***" not in text and "example-user" not in text


def test_log_line_never_carries_the_site_argument_or_names(svc, hermes_root, sec):
    import json
    write_env(hermes_root, f"EXAMPLE_API_KEY={CANARY}\n")
    sec.add_item(SVC, FIXED, "v")
    svc.tool_inventory({"site": "https://example-shop.com/login"})
    svc.command("list --store env --store keychain", platform="slack")
    lines = audit_lines(hermes_root)
    assert [ln["detail"]["entry"] for ln in lines] == ["tool", "command"]
    assert [ln["detail"]["filtered"] for ln in lines] == [True, True]
    text = json.dumps(lines)
    for bad in ("example-shop", "EXAMPLE_API_KEY", SVC, "ex***", CANARY, "example-user", "/login"):
        assert bad not in text, bad


def test_tool_refuses_unknown_arguments_and_logs_the_refusal(svc, hermes_root):
    import json
    out = json.loads(svc.tool_inventory({"stores": ["example-unknown"]}))
    assert out["success"] is False and out["note"] == inventory.ARGS_NOTE
    assert svc.backends[0].calls == []
    assert audit_lines(hermes_root)[0]["detail"] == {"entry": "tool", "filtered": True, "stores": [],
                                                    "other_profiles": []}
    out = json.loads(svc.tool_inventory({"stores": ["env"], "example_extra": 1}))
    assert out["success"] is False


def test_list_command_answers_with_the_slack_text(svc, hermes_root):
    text = svc.command("list", platform="slack")
    assert text.startswith("저장된 자격증명 목록(프로필 default)") and "!browser-credentials bitwarden-unlock" in text
    assert "/browser-credentials bitwarden-unlock" in svc.command("list --store bitwarden", platform="cli")
    assert svc.command("list --store example-unknown", platform="slack") == inventory.ARGS_NOTE
    assert "ex***@example.com" in svc.command("list --site example-shop.com", platform="slack")
    assert [ln["requester"]["type"] for ln in audit_lines(hermes_root)] == ["user"] * 4


def test_inventory_schema_and_registration():
    from pathlib import Path
    from browser_credentials import plugin as plugin_mod
    schema = plugin_mod.INVENTORY_SCHEMA
    assert schema["name"] == "browser_credentials_inventory"
    props = schema["parameters"]["properties"]
    assert set(props) == {"stores", "site"} and schema["parameters"].get("required", []) == []
    assert props["stores"]["type"] == "array" and props["stores"]["items"]["type"] == "string"
    d = schema["description"]
    for phrase in ("how many", "never carries a value", "masked", "browser_credentials_login", "gives no handles",
                   "never asks anyone for a password", "never opens a store", "locked or not",
                   "no site address or login id", "browser_credentials_unlock (target bitwarden)",
                   "wrap each masked login id in backticks"):
        assert phrase in d, phrase
    # The list no longer opens the first-password keychain file: both keychain rows are read without opening.
    # Signing in goes through browser_credentials_login, not core browser_vault list (skills/saved-credentials).
    for gone in ("while its password is still the first one", "opens by itself", "target keychain",
                 "browser_vault action=list"):
        assert gone not in d, gone
    root = Path(plugin_mod.__file__).resolve().parent.parent
    text = (root / "plugin.yaml").read_text()
    assert "  - browser_credentials_inventory\n" in text and "version: 0.9.1" in text
    assert "describes version 0.9.1 of the plugin" in (root / "README.md").read_text()
    assert "플러그인 0.9.1판" in (root / "README.ko.md").read_text()
    assert "browser_credentials_inventory" in (root / "scripts" / "plugin_load_check.py").read_text()


# --- 11. no path that reads a value -------------------------------------------------------------------------

def test_the_collecting_code_has_no_value_reading_call():
    import ast
    from pathlib import Path
    from browser_credentials import storage
    src = Path(inventory.__file__).read_text()
    count_phase = ast.get_source_segment(Path(storage.__file__).read_text(), next(
        n for n in ast.parse(Path(storage.__file__).read_text()).body
        if isinstance(n, ast.FunctionDef) and n.name == "_run_count"))
    for text in (src, count_phase):
        strings = [n.value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        argv_words = {s for s in strings if s.startswith("-") and len(s) <= 3}
        assert argv_words & {"-w", "-g", "-d", "-r"} == set()
        assert "find-generic-password" not in text and "find-internet-password" not in text
        for word in ("resolve_password", "get_secret", "reveal", "decrypt", "\"bw\"", "'bw'", "bw get", "bw list",
                     "select encrypted_data", "encrypted_data from", "otp_secret"):
            assert word not in text, word
    assert re.search(r"\bselect\b[^\"]*encrypted_data", src, flags=re.I) is None
    dump_calls = re.findall(r"\[\s*\"dump-keychain\"[^\]]*\]", src)
    assert dump_calls and all(c.replace(" ", "") in ('["dump-keychain",path]', '["dump-keychain"]') for c in dump_calls)
