"""F1/F2 regressions: real server/default adapter/WebCrypto, public OS seam only."""
from contextlib import closing

import time
import uuid
from unittest.mock import patch

import pytest

from starlette.testclient import TestClient
from native_adapter_tests.test_native_delivery import PublicProbe, descriptor, REQUESTER
from integration_tests.test_joined_contract import encrypt, plaintext, assert_private, ROOT
from browser_credentials import native_delivery
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec


def exercise(root, monkeypatch, *, wrapper_s: float = 60, capture_s: float = 60,
             after=None, ttls=None, before=None):
    monkeypatch.setenv('TMPDIR', str(root))
    now = time.monotonic()
    request_id = uuid.uuid4().hex
    d = descriptor() | dict(request_id=request_id, captured_at=now, expires_at=now+capture_s)
    spec = RequestSpec.for_native(descriptor=d, requester=REQUESTER, purpose='PUBLIC boundary',
                                  label='Aside Daemon', hermes_root=str(root))
    cfg = spec.to_server_config(request_id)
    cfg['native_request']['expires_at'] = now+wrapper_s
    parsed = RequestSpec.from_server_config(cfg, request_id=request_id)
    probe, stores, terminal = PublicProbe(), [], []
    def forbid_store(*args):
        stores.append(True)
        raise AssertionError('native_storage_forbidden')
    with patch.object(native_delivery, 'AXProbe', return_value=probe):
        ctx = ServerContext(parsed, token='boundary-public', request_id=request_id,
                            static_dir=ROOT/'browser_credentials/static', public_host='boundary.invalid', port=45678,
                            store=forbid_store, profiles=[], ttls=ttls,
                            on_terminal=lambda *a: terminal.append(a))
        ctx.run_create_preflight()
    probe.after = lambda stage: after(stage, ctx, probe) if after else None
    try:
        with closing(TestClient(create_app(ctx), base_url='http://127.0.0.1:45678')) as http:
            opened = http.post(ctx.prefix+'api/open', json={}).json()
            assert http.get(ctx.prefix+'api/native-preview').status_code == 200
            wire = encrypt(opened, plaintext(opened))
            if before: before(ctx, probe)
            response = http.post(ctx.prefix+'api/submit', json=wire)
            calls = list(probe.calls)
            assert http.post(ctx.prefix+'api/submit', json=wire).status_code == 409
            assert probe.calls == calls and len(terminal) == 1
        assert_private(root, ctx, probe, stores, terminal, response.text, wire)
        return response, calls, ctx
    finally:
        if not ctx.lc.is_terminal: ctx.abort('cancelled', 'fixture_cleanup')


def test_wrapper_expiry_during_write_tick_prevents_press(tmp_path, monkeypatch):
    def after(stage, ctx, probe):
        if stage == 'write':
            time.sleep(max(0, ctx.spec._native.expires_at-time.monotonic()+0.03))
            ctx.tick()
    response, calls, ctx = exercise(tmp_path, monkeypatch, wrapper_s=1.5, after=after)
    assert calls == [('write', 102), ('clear', 102)]
    assert response.status_code == 422 and response.json()['error_code'] == 'result_unknown'
    assert response.json()['native_status'] == 'input_cleanup_unknown'
    assert ctx.lc.detail == 'result_unknown'


def test_press_effect_then_error_is_unknown_despite_successful_clear(tmp_path, monkeypatch):
    def after(stage, ctx, probe):
        if stage == 'press':
            raise RuntimeError('PUBLIC lost response after action')
    response, calls, ctx = exercise(tmp_path, monkeypatch, after=after)
    assert calls == [('write', 102), ('press', 103), ('clear', 102)]
    assert response.status_code == 422
    assert response.json()['error_code'] == 'result_unknown'
    assert response.json()['result_unknown'] is True
    assert response.json()['native_status'] == 'input_cleanup_unknown'
    assert ctx.lc.detail == 'result_unknown'


@pytest.mark.parametrize('stage', ['write', 'press'])
def test_effect_with_negative_ax_ack_is_not_confirmed_denial(tmp_path, monkeypatch, stage):
    def before(ctx, probe):
        if stage == 'press':
            probe.press_ok = False
        else:
            original = probe.write
            def lost_ack(ref, value):
                acknowledged = original(ref, value)
                return False if value else acknowledged
            probe.write = lost_ack
    response, calls, ctx = exercise(tmp_path, monkeypatch, before=before)
    assert calls == [('write', 102)] + ([('press', 103)] if stage == 'press' else []) + [('clear', 102)]
    assert response.status_code == 422 and response.json()['error_code'] == 'result_unknown'
    assert response.json()['result_unknown'] is True


@pytest.mark.parametrize('boundary', ['capture', 'submit', 'abort', 'scope', 'cleanup_failure'])
def test_write_boundary_never_presses_after_expiry_or_revocation(tmp_path, monkeypatch, boundary):
    def after(stage, ctx, probe):
        if stage != 'write': return
        if boundary == 'abort':
            ctx.abort('cancelled', 'public_parent_gone')
        elif boundary == 'scope':
            ctx.spec.requester['session_key'] = 'public-revoked-scope'
        else:
            deadline = (ctx.lc.opened_at+ctx.lc.submit_ttl if boundary == 'submit'
                        else ctx.spec._native.expires_at if boundary == 'cleanup_failure'
                        else ctx.spec.native_descriptor(ctx.request_id)['expires_at'])
            time.sleep(max(0, deadline-time.monotonic()+0.03))
            ctx.tick()
            if boundary == 'cleanup_failure': probe.clear = False
    response, calls, ctx = exercise(tmp_path, monkeypatch, after=after,
                                    wrapper_s=1.5 if boundary == 'cleanup_failure' else 60,
                                    capture_s=1.5 if boundary == 'capture' else 60,
                                    ttls={'submit': 1} if boundary == 'submit' else None)
    assert calls == [('write', 102), ('clear', 102)]
    assert response.status_code == 422 and response.json()['error_code'] == 'result_unknown'
    assert response.json()['result_unknown'] is True


def test_wrapper_expiry_in_final_os_recheck_denies_before_write(tmp_path, monkeypatch):
    def before(ctx, probe):
        original = probe.console
        def console():
            if ctx.lc.state == 'saving' and ctx.lc.deferred is None:
                time.sleep(max(0, ctx.spec._native.expires_at-time.monotonic()+0.03))
                ctx.tick()
            return original()
        probe.console = console
    response, calls, ctx = exercise(tmp_path, monkeypatch, before=before, wrapper_s=1.5)
    assert calls == []
    assert response.status_code == 422 and response.json()['error_code'] == 'native_denied'
    assert response.json()['result_unknown'] is False
