"""Actual private caller -> capture -> launcher -> child -> default adapter.

Only public synthetic pixels/input, fake Tailscale and the OS observation seam.
No real account, UI or password, no native_factory or delivery replacement.
"""
import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from critical_tests.test_native_entry import plugin
from critical_tests.test_native_path import CaptureProbe
from native_adapter_tests.test_native_delivery import PUBLIC, png
from integration_tests.test_joined_contract import child_wrapper, encrypt, plaintext, FakeTailscale
from browser_credentials import native_capture
from browser_credentials.notify import fallback_text
from browser_credentials.serve import ServeManager


@pytest.mark.parametrize('clear', ['true', 'false'])
def test_private_default_capture_real_child_first_card_and_terminal_truth(tmp_path, monkeypatch, clear):
    monkeypatch.setenv('INTEGRATION_CLEAR', clear)
    monkeypatch.setenv('TMPDIR', str(tmp_path))
    monkeypatch.setenv('BROWSER_CREDENTIALS_HERMES_AGENT_DIR', str(tmp_path))
    p = plugin(tmp_path/'home', monkeypatch, ['aside_vault'])
    ts = FakeTailscale(tmp_path/'fake-ts', dns_name='integration.invalid')
    p._start_kwargs = dict(serve=ServeManager(bin=str(ts.bin)), python=str(child_wrapper(tmp_path)))
    p._tool_deadline = lambda: None
    messages = []
    handles = []

    class Notifier:
        def post_link(self, card):
            messages.append(fallback_text(card))
            h = next(iter(p._live.values()))
            handles.append(h)
            with httpx.Client(base_url=h.local_url, timeout=10) as http:
                opened = http.post('api/open', json={}).json()
                assert http.get('api/native-preview').content == png()
                r = http.post('api/submit', json=encrypt(opened, plaintext(opened)))
                assert r.status_code == (200 if clear == 'true' else 422)
            return SimpleNamespace(ok=True)
        def update(self, ref, text):
            messages.append(text)
        def update_link(self, *args):
            pytest.fail('native must never become a retryable store attempt')

    p._notifier_factory = lambda ctx: Notifier()
    probe = CaptureProbe()
    with patch.object(native_capture, 'AXProbe', return_value=probe), \
         patch.object(native_capture, '_renderer_pids', return_value=[4242]), \
         patch.object(native_capture, '_capture_png', return_value=png()):
        result = json.loads(p.native_password_prompt(purpose='PUBLIC Aside unlock', label='Aside Daemon',
                                                   aside_account_checked=True))
    assert len(handles) == 1 and handles[0]._proc.poll() == 0 and not p._live
    assert probe.closed_count == 1 and not probe.calls
    assert len(messages) == 2
    assert 'Aside Daemon' in messages[0] and '저장: 하지 않음' in messages[0] and '단일 창' in messages[0]
    assert '인증 완료' in messages[1] and '일회용 코드' not in messages[1]
    assert result['authentication_verified'] is False and result['stores'] == []
    assert result['native_status'] == ('input_delivered' if clear == 'true' else 'input_cleanup_unknown')
    if clear == 'false':
        assert '재시도' in messages[1] and result['reason'] == 'result_unknown'
    else:
        assert '저장하지' in messages[1] and result['status'] == 'delivered'
    assert PUBLIC not in json.dumps(result) + repr(messages) + repr(handles[0].events)
    assert handles[0].wait().code is None
