"""Public pixels only. Real producer -> private entry; no Cua/UI calls."""
import base64
import hashlib
import json
import time
from unittest.mock import patch

from critical_tests.test_native_entry import plugin
from critical_tests.test_native_path import CaptureProbe
from native_adapter_tests.test_native_delivery import png
from browser_credentials import native_capture


def test_private_entry_selects_official_hermes_capture_without_pixel_monkeypatch(tmp_path, monkeypatch):
    p = plugin(tmp_path/'home', monkeypatch, ['aside_vault'])
    probe = CaptureProbe()
    calls = []
    def exchange(request):
        calls.append(dict(request))
        return dict(request, started_at=time.monotonic(), finished_at=time.monotonic(),
                    png_b64=base64.b64encode(png()).decode(), sha256=hashlib.sha256(png()).hexdigest())
    def launch(spec):
        d = spec.native_descriptor(calls[0]['request_id'])
        assert d['request_id'] == calls[0]['request_id']
        assert d['preview_sha256'] == hashlib.sha256(png()).hexdigest()
        assert base64.b64decode(d['preview_png_b64']) == png()
        return p._native_result(label=spec.label, target_profile=spec.target_profile)
    # Only OS observation and transport are synthetic. capture_aside and plugin are real.
    import importlib.util
    assert importlib.util.find_spec('browser_credentials.native_capture_adapter') is not None, 'official capture adapter missing'
    from browser_credentials import native_capture_adapter
    with patch.object(native_capture, 'AXProbe', return_value=probe), \
         patch.object(native_capture, '_renderer_pids', return_value=[4242]), \
         patch.object(native_capture_adapter, '_exchange', side_effect=exchange), \
         patch.object(p, '_run_blocking', side_effect=launch):
        out = json.loads(p.native_password_prompt(purpose='PUBLIC control', label='Aside Daemon',
                         aside_account_checked=True, capture_backend='hermes'))
    assert out['authentication_verified'] is False
    assert len(calls) == 1 and calls[0]['pid'] == 4242 and calls[0]['window_id'] == 99
    assert probe.closed_count == 1 and not probe.refs and not probe.calls


import pytest

@pytest.mark.parametrize('problem', ['pid','window_id','request_id','stale','future','digest','path','oversized','invalid','failure','timeout','changed_field','changed_cancel','changed_uid','changed_birth','changed_session','expired'])
def test_capture_receipt_or_target_failure_never_launches(tmp_path, monkeypatch, problem):
    from browser_credentials import native_capture_adapter as adapter
    p = plugin(tmp_path/'home', monkeypatch, ['aside_vault'])
    probe = CaptureProbe()
    calls = []
    def exchange(request):
        calls.append(request)
        now = time.monotonic()
        r = dict(request, started_at=now, finished_at=now,
                 png_b64=base64.b64encode(png()).decode(), sha256=hashlib.sha256(png()).hexdigest())
        if problem in ('pid','window_id'): r[problem] += 1
        elif problem == 'request_id': r[problem] = '0'*32
        elif problem == 'stale': r['started_at'] -= 100
        elif problem == 'future': r['finished_at'] += 100
        elif problem == 'digest': r['sha256'] = '0'*64
        elif problem == 'path': r.pop('png_b64'); r['screenshot_path'] = '/private/unsafe.png'
        elif problem == 'oversized': r['png_b64'] = 'A'*(12*1024*1024)
        elif problem == 'invalid': r['png_b64'] = base64.b64encode(b'not png').decode()
        elif problem == 'failure': r = dict(error='PUBLIC refusal')
        elif problem == 'timeout': raise TimeoutError('PUBLIC timeout')
        elif problem.startswith('changed_'):
            field = problem.removeprefix('changed_')
            old = probe.inspect_human_window
            key = {'uid':'uid','birth':'process_birth','session':'session_id','field':'refs','cancel':'cancel_ref'}[field]
            def drift(d):
                row = old(d)
                if key == 'refs': row[key] = (101, 999, 103)
                elif key == 'cancel_ref': row[key] = 999
                elif key == 'uid': row[key] += 1
                else: row[key] = 'changed'
                return row
            probe.inspect_human_window = drift
        return r
    with patch.object(native_capture, 'AXProbe', return_value=probe), \
         patch.object(native_capture, '_renderer_pids', return_value=[4242]), \
         patch.object(adapter, '_exchange', side_effect=exchange), \
         patch.object(p, '_run_blocking', side_effect=AssertionError('must not launch')):
        if problem == 'expired':
            moments = iter([time.monotonic()-61, time.monotonic()])
            from browser_credentials.native_consumer import NativeDenied
            with pytest.raises(NativeDenied):
                native_capture.capture_aside(requester=p._native_requester(), request_id='1'*32,
                    clock=lambda:next(moments), capture_backend='hermes')
        else:
            out = json.loads(p.native_password_prompt(purpose='PUBLIC control', label='Aside Daemon',
                             aside_account_checked=True, capture_backend='hermes'))
            assert out['status'] == 'failed' and out['authentication_verified'] is False
    assert len(calls) == 1 and probe.closed_count == 1 and not probe.refs and not probe.calls
    assert not any(k in probe.queries for k in ('AXValue','AXNumberOfCharacters'))
