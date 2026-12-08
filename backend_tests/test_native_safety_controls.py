"""Post-implementation regression matrix (not additional historical RED evidence)."""
import json
import sys
from contextlib import closing
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from test_native_product import (DESCRIPTOR, OwnedDelivery, REQUESTER, make_context, native_spec,
                                 plain_for, encrypt_submission, ServerContext, create_app)
from browser_credentials.spec import RequestSpec, SpecError


@pytest.mark.parametrize("change", [
    {"human_confirmed": False}, {"human_confirmed": 1}, {"human_confirmed": 1.0},
    {"human_confirmed": "true"}, {"human_confirmed": None}, {"preview_id": "other"},
    {"preview_sha256": "0" * 64}, {"stores": []}, {"stores": ["keychain"]},
    {"target_profile": "other"}, {"pid": 1}, {"window_id": "other"},
])
def test_native_confirmation_and_no_selector_matrix(tmp_path, change):
    delivery = OwnedDelivery()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        client.get(ctx.prefix + "api/native-preview")
        plain = plain_for(opened)
        plain.update(change)
        response = client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened, plain))
        assert response.status_code == 400
        assert delivery.consumes == 0 and storage == []
        client.post(ctx.prefix + "api/cancel", json={"sid": opened["sid"]})
    assert ctx.key is None and delivery.closes == 1


@pytest.mark.parametrize("fetch", [None, "HEAD"])
def test_native_submission_requires_request_preview_get(tmp_path, fetch):
    delivery = OwnedDelivery()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        if fetch:
            assert client.head(ctx.prefix + "api/native-preview").status_code == 200
        response = client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened, plain_for(opened)))
        assert response.status_code == 400 and delivery.consumes == 0
        client.post(ctx.prefix + "api/cancel", json={"sid": opened["sid"]})
    assert ctx.key is None and storage == []


@pytest.mark.parametrize("ending", ["cancel", "expiry", "revoke", "five_failures"])
def test_native_terminal_routes_close_and_dispose_without_storage(tmp_path, ending):
    delivery = OwnedDelivery()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        client.get(ctx.prefix + "api/native-preview")
        if ending == "cancel":
            assert client.post(ctx.prefix + "api/cancel", json={"sid": opened["sid"]}).status_code == 200
        elif ending == "expiry":
            ctx.lc.opened_at -= 1000
            ctx.tick()
        elif ending == "revoke":
            delivery.live = False
            response = client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened, plain_for(opened)))
            assert response.status_code == 410
        else:
            for _ in range(5):
                client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened, {"kind": "wrong"}))
        assert client.get(ctx.prefix + "api/native-preview").status_code == 410
        assert client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened, plain_for(opened))).status_code in (409, 410, 429)
    assert ctx.key is None and len(reports) == 1 and delivery.consumes == 0 and delivery.closes == 1
    assert storage == []


@pytest.mark.parametrize("problem", ["preflight_false", "preflight_one", "sha_mismatch", "png_invalid"])
def test_native_create_refusal_never_storage(tmp_path, problem):
    class InvalidDelivery(OwnedDelivery):
        def preflight(self):
            return 1 if problem == "preflight_one" else problem != "preflight_false"
        def preview_metadata(self):
            value = super().preview_metadata()
            if problem == "sha_mismatch":
                value["preview_sha256"] = "0" * 64
            return value
        def preview_bytes(self):
            return b"not-png" if problem == "png_invalid" else super().preview_bytes()
    delivery = InvalidDelivery()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    assert ctx.lc.state == "failed" and ctx.lc.detail == "native_denied"
    assert delivery.closes == 1 and delivery.consumes == 0 and ctx.key is None and storage == []


def test_default_factory_dispatch_uses_real_module_name_not_denial_stub(tmp_path, monkeypatch):
    delivery = OwnedDelivery()
    captured = []
    def prepare(descriptor, *, requester, request_id, clock):
        captured.append((descriptor, requester, request_id))
        return delivery
    # No ServerContext native_factory injection: exercise the actual default import boundary.
    monkeypatch.setitem(sys.modules, "browser_credentials.native_delivery", SimpleNamespace(prepare_native_delivery=prepare))
    bound = dict(DESCRIPTOR, request_id="default-dispatch")
    spec = RequestSpec.from_server_config(native_spec(tmp_path, bound).to_server_config("default-dispatch"),
                                         request_id="default-dispatch")
    ctx = ServerContext(spec, token="owned", request_id="default-dispatch", static_dir=tmp_path,
                        public_host="owned.invalid", port=1234)
    ctx.run_create_preflight()
    assert captured == [(bound, REQUESTER, "default-dispatch")]
    assert ctx.lc.state == "created"
    ctx.abort("cancelled", "test_end")
    assert delivery.closes == 1


@pytest.mark.parametrize("tamper", ["request_id", "requester", "expired", "nan", "boolean_expiry", "profile", "stores", "editable"])
def test_private_parser_rejects_scope_and_lifetime_tampering(tmp_path, tamper):
    cfg = native_spec(tmp_path).to_server_config("owned-request")
    if tamper == "request_id":
        cfg["native_request"]["request_id"] = "other"
    elif tamper == "requester":
        cfg["native_request"]["requester"]["session_key"] = "other"
    elif tamper == "expired":
        cfg["native_request"]["expires_at"] = 0
    elif tamper == "nan":
        cfg["native_request"]["expires_at"] = float("nan")
    elif tamper == "boolean_expiry":
        cfg["native_request"]["expires_at"] = True
    elif tamper == "profile":
        cfg["spec"]["target_profile"] = "other"
    elif tamper == "stores":
        cfg["spec"]["stores"] = [{"store": "env"}]
    else:
        cfg["spec"]["profile_editable"] = True
    with pytest.raises(SpecError):
        RequestSpec.from_server_config(cfg, request_id="owned-request")


@pytest.mark.parametrize("kind,fields,plain", [
    ("api_key", {"env_var": "OWNED_API_KEY"}, {"value": "legacy-synthetic", "stores": ["env"]}),
    ("login", {"origin": "https://owned.invalid"}, {"identifier_type": "username", "identifier": "owned",
      "password": "legacy-synthetic", "otp_secret": "", "stores": ["hermes_vault"]}),
    ("secret", {"keychain": {"id": "owned", "service": "hermes-secure-input.owned", "account": "hermes-secure-input",
      "listed": False, "label": None, "used_by": None}}, {"value": "legacy-synthetic", "stores": ["keychain"]}),
])
def test_legacy_storage_controls_keep_existing_encrypted_dispatch(tmp_path, kind, fields, plain, monkeypatch):
    # Synthetic recording storage boundary, no real env/vault/keychain or other profile.
    # The Hermes-core env policy is deliberately unavailable here: stub only this owned name,
    # and classify this as backend dispatch coverage, not a real env writer test.
    if kind == "api_key":
        def owned_name_only(name):
            if name != "OWNED_API_KEY":
                raise ValueError("test name refused")
        monkeypatch.setattr("browser_credentials.spec.check_env_var_name", owned_name_only)
    spec = RequestSpec(kind=kind, purpose="legacy control", label="legacy", requester=REQUESTER,
                       target_profile="default", profile_editable=True, hermes_root=str(tmp_path), **fields)
    assert RequestSpec.from_server_config(spec.to_server_config("legacy"), request_id="legacy").kind == kind
    seen = []
    def store(home, request):
        seen.append(request.copy())
        names = request["stores"]
        pre = {s: {"available": True, "exists": False, "reason": None} for s in names}
        return {"preflight": pre, "stores": {s: {"saved": True, "replaced": False, "error": None,
                "env_var": "OWNED_API_KEY", "origin": "https://owned.invalid", "item_id": "owned-item"}
                for s in names}, "done": {"ok": True}, "timed_out": False}
    ctx = ServerContext(spec, token="legacy-token", request_id="legacy", static_dir=tmp_path,
                        public_host="owned.invalid", port=1234, store=store, masked_check=lambda: None)
    ctx.run_create_preflight()
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        assert "native" not in opened["target"]
        response = client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened,
                               dict(kind=kind, target_profile="default", **plain)))
        assert response.status_code == 200, response.text
        assert response.json()["result"]["status"] == "saved"
    assert [r["phase"] for r in seen] == ["preflight", "save"]
    assert ctx.lc.state == "saved"


@pytest.mark.parametrize("kind", ["otp_code", "bitwarden_unlock", "aside_unlock"])
def test_legacy_delivered_controls_still_deliver_only_existing_parent_modes(tmp_path, kind):
    aside = {"choices": [{"id": "12345678", "profiles": ["fixture"], "account": "", "sync": False}],
             "selected": "12345678"} if kind == "aside_unlock" else None
    spec = RequestSpec(kind=kind, purpose="legacy control", label="legacy", requester=REQUESTER,
                       target_profile="default", profile_editable=False, hermes_root=str(tmp_path),
                       site="owned.invalid" if kind == "otp_code" else None, aside=aside)
    reports = []
    ctx = ServerContext(spec, token="legacy-token", request_id="legacy", static_dir=tmp_path,
                        public_host="owned.invalid", port=1234, on_terminal=lambda *args: reports.append(args))
    plain = {"kind": kind, "code" if kind == "otp_code" else "password": "legacy-synthetic"}
    if kind == "aside_unlock":
        plain["aside_vault"] = "12345678"
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        response = client.post(ctx.prefix + "api/submit", json=encrypt_submission(opened, plain))
        assert response.status_code == 200 and ctx.lc.state == "delivered"
    assert reports[0][2] == "legacy-synthetic"
