"""Bounded product backend tests: synthetic input only; no real-home fixtures/AX."""
import hashlib
from contextlib import closing
import json
import time
from pathlib import Path

import pytest

from browser_credentials.spec import RequestSpec, SpecError

REQUESTER = {"type": "agent", "profile": "default", "platform": "test",
             "session_key": "owned-session", "user_id": "owned-user"}
PNG = b"\x89PNG\r\n\x1a\n" + b"owned-pre-input-fixture"
# Factory-boundary fixture, NOT a real OS descriptor. Keep the producer's ID and
# absolute capture expiry required by the joined contract; only OwnedDelivery
# accepts the synthetic renderer below. Real adapter controls live in critical_tests.
DESCRIPTOR = {"request_id": "owned-request", "expires_at": time.monotonic() + 60,
              "app_name": "Aside Daemon", "preview_png_b64": "synthetic-only",
              "renderer": {"pid": 12345, "window": "owned-window", "signature": "fixture"}}


import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from helpers.browser_client import encrypt_submission
from starlette.testclient import TestClient
from browser_credentials.server import ServerContext, create_app


class OwnedDelivery:
    def __init__(self):
        self.consumes = self.writes = self.presses = self.clears = self.closes = 0
        self.live = True

    def preview_metadata(self):
        return {"app_name": "Owned test app", "preview_id": "owned-preview",
                "preview_sha256": hashlib.sha256(PNG).hexdigest(), "preview_path": "api/native-preview"}

    def preview_bytes(self):
        return PNG

    def preflight(self):
        return self.live

    def consume(self, password, confirmation, *, deadline, authorized):
        assert time.monotonic() < deadline and authorized() is True
        assert password == "synthetic-native-canary"
        assert confirmation == {k: v for k, v in dict(self.preview_metadata(), human_confirmed=True).items()
                                if k in ("preview_id", "preview_sha256", "human_confirmed")}
        self.consumes += 1
        self.writes += 1
        self.presses += 1
        self.clears += 1
        return {"status": "input_delivered", "provenance": "human_confirmed_window"}

    def close(self):
        self.closes += 1


def make_context(tmp_path, delivery):
    request_id = "owned-request"
    cfg = native_spec(tmp_path).to_server_config(request_id)
    spec = RequestSpec.from_server_config(json.loads(json.dumps(cfg)), request_id=request_id)
    factory_calls, reports, storage = [], [], []

    def factory(descriptor, *, requester, request_id, clock):
        factory_calls.append((descriptor, requester, request_id))
        return delivery

    def store(*args):
        storage.append(True)
        raise AssertionError("native mode must never dispatch storage")

    ctx = ServerContext(spec, token="owned-token", request_id=request_id, static_dir=tmp_path,
                        public_host="owned.invalid", port=1234, native_factory=factory, store=store,
                        on_terminal=lambda *args: reports.append(args))
    ctx.run_create_preflight()
    return ctx, factory_calls, reports, storage


def plain_for(opened, **over):
    native = opened["target"]["native"]
    return dict(kind="macos_login_password", password="synthetic-native-canary",
                preview_id=native["preview_id"], preview_sha256=native["preview_sha256"],
                human_confirmed=True, **over)


def test_existing_asgi_encrypted_native_delivery_never_uses_storage_or_parent_secret(tmp_path, capsys):
    delivery = OwnedDelivery()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    with closing(TestClient(create_app(ctx))) as client:
        base = ctx.prefix
        assert client.get(base + "api/native-preview").status_code == 410
        opened = client.post(base + "api/open", json={}).json()
        assert opened["kind"] == "macos_login_password"
        assert opened["target"]["stores"] == []
        assert opened["target"]["profile_editable"] is False
        assert opened["target"]["profiles"] == []
        preview = client.get(base + "api/native-preview")
        assert preview.status_code == 200 and preview.content == PNG
        assert preview.headers["cache-control"] == "no-store"
        assert preview.headers["content-type"] == "image/png"
        envelope = encrypt_submission(opened, plain_for(opened))
        response = client.post(base + "api/submit", json=envelope)
        assert response.status_code == 200, response.text
        assert response.json()["result"]["status"] == "delivered"
        assert response.json()["result"]["storage"]["type"] == "native_window"
        assert response.json()["result"]["native_status"] == "input_delivered"
        assert client.post(base + "api/submit", json=envelope).status_code == 409
        assert client.get(base + "api/native-preview").status_code == 410
    assert delivery.consumes == delivery.writes == delivery.presses == delivery.clears == delivery.closes == 1
    assert calls == [(DESCRIPTOR, REQUESTER, "owned-request")]
    assert storage == [] and ctx.lc.state == "delivered" and ctx.key is None
    assert len(reports) == 1 and reports[0][2] is None
    audit = (tmp_path / "logs" / "secure-input.jsonl").read_text()
    assert '"type": "native_window"' in audit
    assert '"provenance": "human_confirmed_window"' in audit
    assert "synthetic-native-canary" not in audit + repr(reports) + response.text + repr(capsys.readouterr())


def native_spec(tmp_path, descriptor=None):
    return RequestSpec.for_native(descriptor=descriptor or DESCRIPTOR, purpose="Owned input test",
                                  label="Owned test app", requester=dict(REQUESTER), hermes_root=str(tmp_path))


@pytest.mark.parametrize("outcome", ["input_cleanup_unknown", "exception", "malformed", "authenticated"])
def test_native_ambiguous_consumption_is_terminal_unknown_never_retry(tmp_path, outcome, capsys):
    class Ambiguous(OwnedDelivery):
        def consume(self, password, confirmation, *, deadline, authorized):
            assert time.monotonic() < deadline and authorized() is True
            self.consumes += 1
            self.writes += 1
            if outcome == "exception":
                raise RuntimeError(password)
            if outcome == "malformed":
                return {"password": password, "status": "input_delivered", "provenance": "origin-bound-ax"}
            return {"status": outcome, "provenance": "human_confirmed_window"}

    delivery = Ambiguous()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        client.get(ctx.prefix + "api/native-preview")
        envelope = encrypt_submission(opened, plain_for(opened))
        response = client.post(ctx.prefix + "api/submit", json=envelope)
        assert response.status_code == 422, response.text
        assert response.json()["error_code"] == "result_unknown"
        assert response.json()["native_status"] == "input_cleanup_unknown"
        assert client.post(ctx.prefix + "api/submit", json=envelope).status_code == 409
        assert client.post(ctx.prefix + "api/cancel", json={"sid": opened["sid"]}).status_code == 410
    assert ctx.lc.state == "failed" and ctx.lc.detail == "result_unknown"
    assert ctx.key is None and delivery.consumes == delivery.writes == delivery.closes == 1
    assert len(reports) == 1 and reports[0][1]["reason"] == "result_unknown" and reports[0][2] is None
    assert storage == []
    audit = (tmp_path / "logs" / "secure-input.jsonl").read_text()
    assert "synthetic-native-canary" not in audit + repr(reports) + response.text + repr(capsys.readouterr())


@pytest.mark.parametrize("mode,expected", [("input_delivered", "delivered"), ("input_cleanup_unknown", "failed"),
                                           ("exception", "failed"), ("denied", "failed")])
def test_real_launcher_child_loopback_encrypted_native_only_sanitized_done(tmp_path, monkeypatch, mode, expected):
    from helpers.browser_client import BrowserClient
    from helpers.fake_tailscale import FakeTailscale
    from browser_credentials.launcher import start_request
    from browser_credentials.serve import ServeManager
    monkeypatch.setenv("BROWSER_CREDENTIALS_HERMES_AGENT_DIR", str(tmp_path))
    root = tmp_path / "hermes"
    root.mkdir()
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>owned test</title>")
    wrapper = tmp_path / "owned-python"
    child = Path(__file__).with_name("owned_server_child.py")
    wrapper.write_text(f"#!{sys.executable}\nimport runpy\nrunpy.run_path({str(child)!r}, run_name='__main__')\n")
    wrapper.chmod(0o700)
    ts = FakeTailscale(tmp_path / "fake-ts", dns_name="owned.invalid")
    descriptor = dict(DESCRIPTOR, fixture_result=mode)
    handle = start_request(native_spec(root, descriptor), static_dir=static, serve=ServeManager(bin=str(ts.bin)),
                           python=str(wrapper))
    try:
        client = BrowserClient(handle.local_url)
        opened = client.open().json()
        assert client.get("api/native-preview").content == PNG
        response = client.submit(plain_for(opened), auto_stores=False)
        outcome = handle.wait(timeout=10)
        assert outcome.status == expected and outcome.code is None
        assert outcome.meta["storage"] == {"type": "native_window"}
        if mode in ("input_cleanup_unknown", "exception"):
            assert outcome.meta["reason"] == "result_unknown"
            assert response.json()["error_code"] == "result_unknown"
        assert response.status_code == (200 if expected == "delivered" else 422)
        assert handle.returncode == 0
        assert [e["event"] for e in handle.events] == ["ready", "done"]
        exposed = json.dumps(handle.events) + handle.stderr_text + repr(outcome) + response.text
        for path in tmp_path.rglob("*"):
            if path.is_file():
                exposed += path.read_text(errors="replace")
        assert "synthetic-native-canary" not in exposed
        assert "owned-window" not in json.dumps(handle.events)
        assert not (root / ".env").exists() and not list(root.rglob("vault"))
        assert not list(root.rglob("active/*.json"))
    finally:
        handle.cancel()


def loopback_options(tmp_path, monkeypatch):
    from helpers.fake_tailscale import FakeTailscale
    from browser_credentials.serve import ServeManager
    monkeypatch.setenv("BROWSER_CREDENTIALS_HERMES_AGENT_DIR", str(tmp_path))
    root = tmp_path / "hermes"
    root.mkdir()
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>owned test</title>")
    wrapper = tmp_path / "owned-python"
    child = Path(__file__).with_name("owned_server_child.py")
    wrapper.write_text(f"#!{sys.executable}\nimport runpy\nrunpy.run_path({str(child)!r}, run_name='__main__')\n")
    wrapper.chmod(0o700)
    ts = FakeTailscale(tmp_path / "fake-ts", dns_name="owned.invalid")
    return root, dict(static_dir=static, serve=ServeManager(bin=str(ts.bin)), python=str(wrapper))


@pytest.mark.parametrize("mode,expected", [("input_delivered", "delivered"), ("input_cleanup_unknown", "failed")])
def test_private_plugin_entry_joins_real_launcher_server_and_model_safe_result(tmp_path, monkeypatch, mode, expected):
    from types import SimpleNamespace
    from helpers.browser_client import BrowserClient
    from browser_credentials.launcher import start_request
    from browser_credentials.plugin import BrowserCredentials, build_request_schema
    root, options = loopback_options(tmp_path, monkeypatch)
    for key, value in [("PLATFORM", "test"), ("KEY", "owned-session"), ("USER_ID", "owned-user")]:
        monkeypatch.setenv("HERMES_SESSION_" + key, value)
    handles, notifications = [], []

    def start(spec, **kwargs):
        handle = start_request(spec, **kwargs)
        handles.append(handle)
        return handle

    class Notifier:
        def post_link(self, card):
            client = BrowserClient(handles[-1].local_url)
            opened = client.open().json()
            client.get("api/native-preview")
            response = client.submit(plain_for(opened), auto_stores=False)
            assert response.status_code == (200 if expected == "delivered" else 422)
            return "owned-ref"

        def update(self, ref, text):
            notifications.append(text)

    plugin = BrowserCredentials(SimpleNamespace(profile_name="default"), start=start, start_kwargs=options,
                         notifier_factory=lambda ctx: Notifier(), hermes_root=lambda: str(root),
                         settings=lambda key, default: default, tool_deadline=lambda: None)
    result = json.loads(plugin.native_password_prompt(dict(DESCRIPTOR, fixture_result=mode),
                                                     purpose="Owned native input", label="Owned test app", aside_account_checked=True))
    assert result["status"] == expected
    assert result["storage"]["type"] == "native_window" and result["stores"] == []
    assert result["native_status"] == mode
    assert result["authentication_verified"] is False
    assert "인증 완료" in result["note"]
    assert result["success"] is (expected == "delivered")
    if expected == "failed":
        assert result["error_code"] == "result_unknown"
        assert "재시도" in result["note"]
    assert len(handles) == 1 and len(notifications) == 1
    assert "synthetic-native-canary" not in json.dumps(result) + repr(notifications)
    assert "macos_login_password" not in json.dumps(build_request_schema())
    refused = json.loads(plugin.tool_request({"kind": "macos_login_password", "purpose": "x", "label": "x",
                                              "native_descriptor": DESCRIPTOR}))
    assert refused["success"] is False and len(handles) == 1


def test_native_child_exit_is_terminal_unknown_not_safe_denial(tmp_path, monkeypatch):
    from helpers.browser_client import BrowserClient
    from browser_credentials.launcher import start_request
    root, options = loopback_options(tmp_path, monkeypatch)
    handle = start_request(native_spec(root), **options)
    try:
        client = BrowserClient(handle.local_url)
        client.open()
        handle._proc.kill()  # only the task-owned synthetic server child
        outcome = handle.wait(timeout=10)
        assert outcome.status == "failed" and outcome.code is None
        assert outcome.meta["reason"] == "result_unknown"
        assert outcome.meta["native_status"] == "input_cleanup_unknown"
        assert outcome.meta["storage"] == {"type": "native_window"}
        audit = (root / "logs" / "secure-input.jsonl").read_text()
        assert '"reason": "result_unknown"' in audit
        assert not list(root.rglob("active/*.json"))
    finally:
        handle.cancel()


def test_native_private_entry_expired_capability_is_sanitized_not_retried(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from browser_credentials.plugin import BrowserCredentials
    calls = []
    def start(spec, **kwargs):
        calls.append(True)
        raise SpecError("native_request", "scope or lifetime mismatch")
    for key, value in [("PLATFORM", "test"), ("KEY", "owned-session"), ("USER_ID", "owned-user")]:
        monkeypatch.setenv("HERMES_SESSION_" + key, value)
    plugin = BrowserCredentials(SimpleNamespace(profile_name="default"), start=start, hermes_root=lambda: str(tmp_path),
                         settings=lambda key, default: default)
    result = json.loads(plugin.native_password_prompt(DESCRIPTOR, purpose="owned", label="owned", aside_account_checked=True))
    assert result["success"] is False and result["status"] == "failed"
    assert result["error_code"] == "native_denied"
    assert result["stores"] == [] and calls == [True]


def test_existing_ui_webcrypto_over_real_loopback_and_server_child(tmp_path, monkeypatch):
    import subprocess
    from browser_credentials.launcher import start_request
    root, options = loopback_options(tmp_path, monkeypatch)
    handle = start_request(native_spec(root), **options)
    try:
        probe = subprocess.run(["node", "--disable-warning=ExperimentalWarning",
                                str(Path(__file__).with_name("public_webcrypto_client.mjs")), handle.local_url],
                               capture_output=True, text=True, timeout=15)
        assert probe.returncode == 0, probe.stderr
        assert json.loads(probe.stdout) == {"status": "delivered", "native_status": "input_delivered",
                                           "storage_type": "native_window", "webcrypto": True}
        outcome = handle.wait(timeout=10)
        assert outcome.status == "delivered" and outcome.code is None and handle.returncode == 0
        assert "synthetic-native-canary" not in probe.stdout + probe.stderr + handle.stderr_text + json.dumps(handle.events)
        assert not (root / ".env").exists() and not list(root.rglob("vault"))
    finally:
        handle.cancel()


def test_native_deadline_is_truthful_and_expiry_ticks_without_another_submit(tmp_path):
    delivery = OwnedDelivery()
    ctx, calls, reports, storage = make_context(tmp_path, delivery)
    ctx.spec._native.expires_at = time.monotonic() + 4
    with closing(TestClient(create_app(ctx))) as client:
        opened = client.post(ctx.prefix + "api/open", json={}).json()
        assert 0 < opened["submit_deadline_s"] <= 4
        ctx.spec._native.expires_at = time.monotonic() - 1
        ctx.tick()
        assert ctx.lc.state == "expired" and ctx.lc.detail == "native_window_passed"
        assert ctx.key is None and delivery.closes == 1 and storage == [] and delivery.consumes == 0


def test_private_descriptor_roundtrip_is_scoped_immutable_and_one_shot(tmp_path):
    source = json.loads(json.dumps(DESCRIPTOR))
    spec = native_spec(tmp_path, source)
    source["renderer"]["pid"] = 1
    public = spec.to_dict()
    assert "native" not in json.dumps(public)
    assert "owned-window" not in repr(spec)
    cfg = spec.to_server_config("owned-request")
    assert cfg["native_request"]["descriptor"] == DESCRIPTOR
    assert cfg["native_request"]["request_id"] == "owned-request"
    restored = RequestSpec.from_server_config(cfg, request_id="owned-request")
    assert restored.kind == "macos_login_password"
    assert restored.stores == [] and restored.profile_editable is False
    assert restored.target_profile == REQUESTER["profile"]
    with pytest.raises(SpecError):
        spec.to_server_config("second-request")
    with pytest.raises(SpecError):
        RequestSpec.from_server_config(cfg, request_id="different-request")
    with pytest.raises(SpecError):
        RequestSpec.from_dict(public)
    with pytest.raises(SpecError):
        RequestSpec.from_dict(dict(public, native_descriptor=DESCRIPTOR))
