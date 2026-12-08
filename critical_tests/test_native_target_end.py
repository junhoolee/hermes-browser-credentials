"""Exact target lifetime, real server/crypto/default adapter; public OS seam only."""
from contextlib import closing

import pytest

from starlette.testclient import TestClient
from native_adapter_tests.test_native_delivery import PublicProbe
from integration_tests.test_joined_contract import context, encrypt, plaintext, assert_private
from browser_credentials import native_delivery
from browser_credentials.server import create_app


class EndingProbe(PublicProbe):
    def __init__(self):
        super().__init__()
        self.ended = False
        self.end_queries = []
        setattr(self.ax, 'AXUIElementCopyAttributeValue', self.retained_attribute)

    def retained_attribute(self, ref, key, out):
        # Public raw OS rc seam; execute real bridge classification and policy.
        assert ref == 101 and self.text(key) == 'AXRole'
        self.end_queries.append((ref, 'AXRole'))
        return -25202 if self.ended else 0

    def array_attr(self, ref, key):
        if self.ended and (ref, key) == (100, 'AXWindows'):
            self.queries.append(key)
            return []
        return super().array_attr(ref, key)


def run_end(root, monkeypatch, after=None, before=None, now=None):
    monkeypatch.setenv('TMPDIR', str(root))
    probe = EndingProbe()
    ctx, stores, terminal = context(root, probe, now=now)
    if before: before(ctx, probe)
    def effect(stage):
        if stage == 'press': probe.ended = True
        if after: after(stage, ctx, probe)
    probe.after = effect
    with closing(TestClient(create_app(ctx), base_url='http://127.0.0.1:45678')) as http:
        opened = http.post(ctx.prefix+'api/open', json={}).json()
        assert http.get(ctx.prefix+'api/native-preview').status_code == 200
        wire = encrypt(opened, plaintext(opened))
        response = http.post(ctx.prefix+'api/submit', json=wire)
        calls = list(probe.calls)
        assert http.post(ctx.prefix+'api/submit', json=wire).status_code == 409
        assert probe.calls == calls and len(terminal) == 1
    assert_private(root, ctx, probe, stores, terminal, response.text, wire)
    return response, probe, ctx, terminal


def test_acknowledged_press_with_proven_original_destruction_delivers_without_false_clear(tmp_path, monkeypatch):
    response, probe, ctx, terminal = run_end(tmp_path, monkeypatch)
    assert response.status_code == 200, response.json()
    result = response.json()['result']
    assert result['status'] == 'delivered' and result['native_status'] == 'input_delivered'
    assert result['native_cleanup'] == 'original_target_destroyed'
    assert result.get('authentication_verified', False) is False
    assert 'cleared' not in result
    assert probe.calls == [('write', 102), ('press', 103)]
    assert probe.end_queries == [(101, 'AXRole')]
    assert terminal[0][1]['native_cleanup'] == 'original_target_destroyed'
    assert ctx.lc.state == 'delivered'


def test_target_destruction_does_not_override_request_revocation(tmp_path, monkeypatch):
    def after(stage, ctx, probe):
        if stage == 'press':
            ctx.spec.requester['session_key'] = 'PUBLIC-revoked'
    response, probe, ctx, terminal = run_end(tmp_path, monkeypatch, after)
    assert response.status_code == 422
    assert response.json()['error_code'] == 'result_unknown'
    assert probe.calls == [('write', 102), ('press', 103)]


@pytest.mark.parametrize('case', ['F2_raise', 'F2_false', 'absent_only', 'query_error',
    'permission', 'console', 'birth', 'uid', 'code', 'pid', 'replacement', 'restored',
    'partial_write', 'expiry', 'cancel', 'release_error', 'no_value', 'unsupported',
    'null_success', 'malformed_rc', 'proof_query_error', 'proof_identity_change',
    'race_replacement', 'race_restored', 'clock_during_proof', 'revoke_during_proof', 'proof_truthy'])
def test_destruction_negative_matrix_is_unknown_without_retry(tmp_path, monkeypatch, case):
    now = [11.0]
    def after(stage, ctx, probe):
        if stage == 'write' and case in ('partial_write', 'restored'):
            if case == 'partial_write':
                probe.ended = True
                raise RuntimeError('PUBLIC partial input response lost')
            probe.changed = 'field'
        if stage != 'press': return
        if case == 'F2_raise': raise RuntimeError('PUBLIC lost press response')
        if case == 'F2_false': probe.press_ok = False
        if case == 'absent_only': probe.ax.AXUIElementCopyAttributeValue = lambda *a: -25204
        if case == 'query_error':
            probe.array_attr = lambda *a: (_ for _ in ()).throw(RuntimeError('PUBLIC query error'))
        if case == 'permission': probe.trusted = lambda: False
        if case == 'console': probe.console = lambda: 'c'*64
        if case in ('birth', 'uid', 'code', 'pid'):
            original = probe.process_identity
            key = dict(birth='process_birth', uid='uid', code='code_identity', pid='pid')[case]
            probe.process_identity = lambda pid: original(pid) | {key: 0 if case in ('uid','pid') else 'changed'}
        if case == 'replacement':
            original = probe.array_attr
            probe.array_attr = lambda ref, key: [105] if key == 'AXWindows' else original(ref, key)
        if case == 'expiry': now[0] = 71.0
        if case == 'cancel': ctx.abort('cancelled', 'PUBLIC cancel')
        if case == 'release_error':
            original = probe.close
            def close():
                original()
                raise RuntimeError('PUBLIC release error')
            probe.close = close
        rc = dict(no_value=-25212, unsupported=-25205, null_success=0, malformed_rc=True)
        if case in rc: probe.ax.AXUIElementCopyAttributeValue = lambda *a: rc[case]
        if case == 'proof_query_error':
            def failed(*a): raise RuntimeError('PUBLIC retained query failed')
            probe.ax.AXUIElementCopyAttributeValue = failed
        if case == 'proof_identity_change':
            original = probe.retained_attribute
            def change(*args):
                result = original(*args)
                probe.console = lambda: 'c'*64
                return result
            probe.ax.AXUIElementCopyAttributeValue = change
        if case == 'proof_truthy': probe.original_window_destroyed = lambda *a: 1
        if case in ('race_replacement', 'race_restored', 'clock_during_proof', 'revoke_during_proof'):
            original = probe.retained_attribute
            def race(*args):
                result = original(*args)
                if case == 'race_replacement':
                    probe.array_attr = lambda ref, key: [105] if key == 'AXWindows' else []
                if case == 'race_restored': probe.ended = False
                if case == 'clock_during_proof': now[0] = 71.0
                if case == 'revoke_during_proof': ctx.abort('cancelled', 'PUBLIC revoked in proof')
                return result
            probe.ax.AXUIElementCopyAttributeValue = race
    def before(ctx, probe):
        if case == 'restored':
            original = probe.inspect_human_window
            def inspect(binding):
                if probe.changed:
                    try: return original(binding)
                    finally: probe.changed = None
                return original(binding)
            probe.inspect_human_window = inspect
    response, probe, ctx, terminal = run_end(tmp_path, monkeypatch, after, before, now)
    assert response.status_code == 422, response.json()
    assert response.json()['error_code'] == 'result_unknown'
    assert response.json()['native_status'] == 'input_cleanup_unknown'
    assert 'native_cleanup' not in response.json()
    assert probe.calls == [('write', 102)] + ([] if case in ('partial_write', 'restored') else [('press', 103)])
    if case.startswith('F2') or case in ('partial_write', 'restored'):
        assert probe.end_queries == []


@pytest.mark.parametrize('field', ['write_acknowledged', 'press_acknowledged', 'original_target_destroyed'])
@pytest.mark.parametrize('bad', [1, 1.0, False, None, 'true', 'missing', 'extra'])
def test_private_destruction_receipt_requires_exact_keys_and_boolean_true(tmp_path, monkeypatch, field, bad):
    def before(ctx, probe):
        original = ctx._native_delivery.consume
        def corrupt(*args, **kwargs):
            result = original(*args, **kwargs)
            assert result['status'] == 'input_delivered_target_destroyed'
            if bad == 'missing': result.pop(field)
            elif bad == 'extra': result['extra'] = True
            else: result[field] = bad
            return result
        ctx._native_delivery.consume = corrupt
    response, probe, ctx, terminal = run_end(tmp_path, monkeypatch, before=before)
    assert response.status_code == 422 and response.json()['error_code'] == 'result_unknown'
    assert probe.calls == [('write', 102), ('press', 103)]
    assert 'native_cleanup' not in response.json()


@pytest.mark.parametrize('stage', ['write', 'press'])
@pytest.mark.parametrize('ack', [1, 1.0, None, 'true'])
def test_nonboolean_action_ack_never_uses_destruction_receipt(tmp_path, monkeypatch, stage, ack):
    def before(ctx, probe):
        original = getattr(probe, stage)
        def nonboolean(*args):
            original(*args)
            return ack
        setattr(probe, stage, nonboolean)
    response, probe, ctx, terminal = run_end(tmp_path, monkeypatch, before=before)
    assert response.status_code == 422 and response.json()['error_code'] == 'result_unknown'
    assert probe.end_queries == []
    assert 'native_cleanup' not in response.json()
