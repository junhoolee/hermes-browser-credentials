"""``browser_credentials.store_policy``: reading the setting ``enabled_stores`` and the rules built on it
(docs/protocol.md 1.4 and 11.14). No Hermes state is touched; the app names come from the core when it imports."""

from __future__ import annotations

import pytest

from browser_credentials import store_policy as sp


# --- read_policy: three answers ---------------------------------------------------------------------------------

def test_no_setting_is_unset_and_allows_everything():
    p = sp.read_policy(None)
    assert p.state == "unset" and p.names is None and p.reason is None
    assert all(sp.allows(p, n) for n in ("env", "hermes_vault", "aside_vault", "keychain", "bitwarden"))


def test_a_list_of_known_names_is_ok():
    p = sp.read_policy(["aside_vault"])
    assert p.state == "ok" and p.names == frozenset({"aside_vault"}) and p.reason is None
    assert sp.allows(p, "aside_vault") and not sp.allows(p, "hermes_vault") and not sp.allows(p, "bitwarden")


def test_app_names_from_the_core_are_accepted():
    assert {"bitwarden", "onepassword"} <= set(sp.app_names())
    p = sp.read_policy(["hermes_vault", "bitwarden"])
    assert p.state == "ok" and p.names == frozenset({"hermes_vault", "bitwarden"})


@pytest.mark.parametrize("raw, reason", [
    (["aside_vault", "example-unknown-store"], "unknown_name"),
    (["local"], "unknown_name"),  # the core's own name of its vault is not a setting value
    ([1], "unknown_name"),
    ([], "empty"),
    ("aside_vault", "not_a_list"),
    ({"aside_vault": True}, "not_a_list"),
    (True, "not_a_list"),
])
def test_a_wrong_setting_is_an_error_that_allows_nothing(raw, reason):
    p = sp.read_policy(raw)
    assert p.state == "error" and p.reason == reason and p.names is None
    assert not any(sp.allows(p, n) for n in ("env", "hermes_vault", "aside_vault", "keychain", "bitwarden"))


# --- the rows of a request (spec.offered_stores, build_store_rows, RequestSpec) -----------------------------------

def test_offered_stores_keep_only_the_enabled_ones():
    from browser_credentials.spec import offered_stores
    assert offered_stores("login", aside=True) == ("hermes_vault", "aside_vault")
    assert offered_stores("login", aside=True, enabled=("aside_vault",)) == ("aside_vault",)
    assert offered_stores("login", aside=False, enabled=("aside_vault",)) == ()
    assert offered_stores("api_key", enabled=("aside_vault",)) == ()
    assert offered_stores("api_key", enabled=("keychain", "aside_vault")) == ("keychain",)


def test_one_enabled_row_is_selected_and_fixed_even_when_it_is_not_the_kind_default():
    from browser_credentials.spec import build_store_rows
    assert build_store_rows("login", None, aside=True, enabled=("aside_vault",)) == [
        {"store": "aside_vault", "selected": True, "fixed": True, "by": "default", "reason": None, "needed": False}]
    assert build_store_rows("api_key", None, enabled=("keychain",)) == [
        {"store": "keychain", "selected": True, "fixed": True, "by": "default", "reason": None, "needed": False}]


def test_naming_a_store_outside_the_setting_is_refused_by_the_rows():
    from browser_credentials.spec import SpecError, build_store_rows
    with pytest.raises(SpecError) as exc:
        build_store_rows("login", [{"store": "hermes_vault"}], aside=True, enabled=("aside_vault",))
    assert exc.value.reason == "this profile does not use that store"


def test_spec_carries_the_enabled_stores_to_the_server(spec_dict):
    from browser_credentials.spec import RequestSpec, SpecError
    from test_aside_vault_requests import CHOICE_A, ORIGIN
    data = spec_dict(kind="login", origin=ORIGIN, aside={"choices": [dict(CHOICE_A)], "selected": CHOICE_A["id"]},
                     stores=None, enabled_stores=["aside_vault"])
    spec = RequestSpec.from_dict(data)
    assert [(r["store"], r["selected"], r["fixed"]) for r in spec.stores] == [("aside_vault", True, True)]
    again = RequestSpec.from_dict(spec.to_dict())
    assert again.stores == spec.stores and again.enabled_stores == ["aside_vault"]
    with pytest.raises(SpecError):  # the rows must be the enabled ones, not every store of the kind
        RequestSpec.from_dict(dict(spec.to_dict(), enabled_stores=None))
    for bad in (["example-unknown-store"], "aside_vault", ["aside_vault", "aside_vault"]):
        with pytest.raises(SpecError):
            RequestSpec.from_dict(dict(spec.to_dict(), enabled_stores=bad))


def test_the_documented_config_set_example_gives_a_list():
    """docs/protocol.md 1.4: ``hermes config set ...enabled_stores '["aside_vault"]'`` stores a real list."""
    from hermes_cli.config import _coerce_config_set_value
    key = "plugins.entries.browser-credentials.settings.enabled_stores"
    assert _coerce_config_set_value(key, '["aside_vault"]') == ["aside_vault"]
    assert sp.read_policy(_coerce_config_set_value(key, '["aside_vault"]')).state == "ok"


def test_protocol_doc_names_every_public_function_of_store_policy():
    from pathlib import Path
    doc = (Path(__file__).resolve().parent.parent / "docs" / "protocol.md").read_text(encoding="utf-8")
    for name in ("read_policy", "app_names", "plugin_stores", "kind_enabled", "core_vault_block", "KNOWN_APPS",
                 "KIND_NEEDS", "config_error_text", "DISABLED_TEXT", "OUTSIDE_TEXT", "NO_ASIDE_TEXT",
                 "CORE_BLOCK_TEXT"):
        assert f"store_policy.{name}" in doc, name
    assert "### 11.14 저장 위치 제한" in doc and "틀리면 닫힌다" in doc
