"""Native private entry policy/card controls; no real accounts or UI."""
import json
import os
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from native_adapter_tests.test_native_delivery import descriptor, REQUESTER
from browser_credentials.plugin import BrowserCredentials
from browser_credentials.spec import RequestSpec, SpecError
from browser_credentials.notify import _lines, build_blocks


def captured():
    d = descriptor()
    d.update(request_id=uuid.uuid4().hex, captured_at=time.monotonic(), expires_at=time.monotonic()+50)
    return d


def plugin(tmp_path, monkeypatch, setting=None, cron=None):
    (tmp_path/'profiles/owner1').mkdir(parents=True, exist_ok=True)
    for key, val in [('PLATFORM','fixture'),('KEY','public-session'),('USER_ID','public-user')]:
        monkeypatch.setenv('HERMES_SESSION_'+key,val)
    ctx = SimpleNamespace(profile_name='owner1', current_cron_execution=lambda:cron)
    p = BrowserCredentials(ctx, hermes_root=lambda:str(tmp_path),
                    settings=lambda key, default: setting if key == 'enabled_stores' else default)
    return p


@pytest.mark.parametrize('setting,reason', [(['hermes_vault'],'store_disabled'),([], 'config_error'),('bad','config_error')])
def test_native_private_entry_denies_policy_before_capture(tmp_path,monkeypatch,setting,reason):
    p = plugin(tmp_path,monkeypatch,setting)
    with patch.object(p,'_run_blocking', side_effect=AssertionError('must not launch')):
        result = json.loads(p.native_password_prompt(captured(),purpose='PUBLIC Aside unlock',label='Aside Daemon'))
    assert result['status'] == 'failed' and result['reason'] == reason and result['stores'] == []


def test_native_private_entry_rejects_cron_without_removing_metadata(tmp_path,monkeypatch):
    p = plugin(tmp_path,monkeypatch,['aside_vault'], SimpleNamespace(job_id='public-cron',job_name='PUBLIC'))
    assert 'cron' in p.requester('agent')
    with patch.object(p,'_run_blocking', side_effect=AssertionError('must not launch')):
        result = json.loads(p.native_password_prompt(captured(),purpose='PUBLIC Aside unlock',label='Aside Daemon'))
    assert result['reason'] == 'native_human_session_required'
    assert p.requester('agent')['cron']['id'] == 'public-cron'


def test_native_default_capture_entry_uses_single_preissued_id(tmp_path,monkeypatch):
    from browser_credentials import native_capture
    p = plugin(tmp_path,monkeypatch,['aside_vault'])
    observed = []
    def capture(*,requester,request_id):
        d = captured()
        d.update(requester=requester,request_id=request_id)
        observed.append(request_id)
        return d
    def run(spec):
        assert spec.native_request_id() == observed[0]
        assert spec.requester == REQUESTER
        return p._native_result(label=spec.label,target_profile=spec.target_profile)
    with patch.object(native_capture,'capture_aside',side_effect=capture),patch.object(p,'_run_blocking',side_effect=run):
        r = json.loads(p.native_password_prompt(purpose='PUBLIC Aside unlock',label='Aside Daemon',aside_account_checked=True))
    assert len(observed) == 1 and len(observed[0]) == 32 and r['stores'] == []
    with patch.object(native_capture,'capture_aside',side_effect=AssertionError('must not capture')):
        denied = json.loads(p.native_password_prompt(purpose='PUBLIC',label='Aside Daemon'))
    assert denied['reason'] == 'native_account_check_required'


def test_native_first_link_card_is_app_single_window_nonstore(tmp_path,monkeypatch):
    p = plugin(tmp_path,monkeypatch,['aside_vault'])
    spec = RequestSpec.for_native(descriptor=captured(),requester=REQUESTER, purpose='PUBLIC Aside unlock',
                                 label='Human request',hermes_root=str(tmp_path))
    card = p._card(spec,'https://fixture.invalid/browser-credentials/public/')
    text = '\n'.join(_lines(card))
    assert 'Aside Daemon' in text and '단일 창' in text and '저장: 하지 않음' in text
    assert all(x not in text for x in ('사이트: None','저장될 프로필','preview_png_b64','process_birth'))
    blocks = build_blocks(card)
    button = blocks[-1]['elements'][0]
    assert button['url'] == card.url and button['action_id'] == 'browser_credentials_open'


def test_wrong_request_id_does_not_claim_or_rewrite_descriptor(tmp_path):
    d = captured()
    spec = RequestSpec.for_native(descriptor=d,requester=REQUESTER,purpose='PUBLIC',label='Aside Daemon',hermes_root=str(tmp_path))
    with pytest.raises(SpecError):spec.to_server_config('wrong-id')
    cfg = spec.to_server_config(d['request_id'])
    assert cfg['native_request']['descriptor'] == d
    with pytest.raises(SpecError):RequestSpec.from_server_config(cfg,request_id='wrong-id')
    with pytest.raises(SpecError):spec.to_server_config(d['request_id'])


def test_capture_request_id_must_be_safe_before_any_active_record(tmp_path):
    d = captured();d['request_id'] = '../../public-outside'
    with pytest.raises(SpecError):
        RequestSpec.for_native(descriptor=d,requester=REQUESTER,purpose='PUBLIC',label='Aside Daemon',hermes_root=str(tmp_path))
