"""Preflight is source/shape-only: never invoke a real desktop provider."""
import pytest
from browser_credentials import native_capture_worker as worker
from browser_credentials.native_consumer import NativeDenied

@pytest.mark.parametrize('backend', ['noop','missing',None])
def test_worker_rejects_non_cua_before_tool_call(backend):
    assert hasattr(worker,'require_runtime'), 'Cua-only preflight missing'
    with pytest.raises(NativeDenied):
        worker.require_runtime({'parameters':{'properties':{'pid':{},'window_id':{}}}}, backend)


def test_worker_requires_both_exact_target_fields():
    assert hasattr(worker,'require_runtime'), 'exact-target preflight missing'
    for properties in ({},{'pid':{}},{'window_id':{}}):
        with pytest.raises(NativeDenied): worker.require_runtime({'parameters':{'properties':properties}}, 'cua')
    worker.require_runtime({'parameters':{'properties':{'pid':{},'window_id':{}}}}, 'cua')


def test_spawn_does_not_forward_credentials_or_overrides(monkeypatch):
    from browser_credentials import native_capture_adapter as adapter
    monkeypatch.setenv('PUBLIC_SECRET_SENTINEL','PUBLIC-not-a-secret')
    monkeypatch.setenv('HERMES_CUA_DRIVER_CMD','arbitrary command')
    calls=[]
    monkeypatch.setattr(adapter.subprocess,'Popen',lambda argv,**kw:calls.append((argv,kw)))
    adapter._spawn()
    argv,kw=calls[0]
    assert argv[1:] == ['-m','browser_credentials.native_capture_worker']
    assert not kw.get('shell')
    assert 'PUBLIC_SECRET_SENTINEL' not in kw['env'] and 'HERMES_CUA_DRIVER_CMD' not in kw['env']
    assert kw['env']['HERMES_DISABLE_LAZY_INSTALLS'] == '1'


def test_real_fixed_worker_transport_to_private_prompt_with_public_fake_provider(tmp_path, monkeypatch):
    import base64
    import hashlib
    import json
    from unittest.mock import patch
    from critical_tests.test_native_entry import plugin
    from critical_tests.test_native_path import CaptureProbe
    from native_adapter_tests.test_native_delivery import png
    from browser_credentials import native_capture
    fixture = tmp_path/'provider'
    for pkg in ('tools','tools/computer_use','plugins','plugins/computer_use'):
        folder = fixture/pkg
        folder.mkdir(parents=True,exist_ok=True)
        (folder/'__init__.py').write_text('')
    (fixture/'plugins/computer_use/__init__.py').write_text("def configured_backend_name(): return 'cua'\n")
    (fixture/'tools/computer_use/schema.py').write_text("COMPUTER_USE_SCHEMA={'parameters':{'properties':{'pid':{},'window_id':{}}}}\n")
    count = tmp_path/'calls.json'
    data_uri = 'data:image/png;base64,'+base64.b64encode(png()).decode()
    (fixture/'tools/computer_use/tool.py').write_text(
        'import json\nfrom pathlib import Path\n'
        'def handle_computer_use(args,**kw):\n'
        "    assert args == dict(action='capture',mode='vision',pid=4242,window_id=99)\n"
        '    Path('+repr(str(count))+').write_text(json.dumps([args,kw]))\n'
        '    return '+repr({'_multimodal':True,'content':[{'type':'image_url','image_url':{'url':data_uri}}]})+'\n'
        'def release_computer_use_session(session_id): return True\n')
    monkeypatch.syspath_prepend(str(fixture))
    p = plugin(tmp_path/'home',monkeypatch,['aside_vault'])
    probe = CaptureProbe()
    seen=[]
    def launch(spec):
        seen.append(spec.native_descriptor(spec.native_request_id()))
        return p._native_result(label=spec.label,target_profile=spec.target_profile)
    with patch.object(native_capture,'AXProbe',return_value=probe), \
         patch.object(native_capture,'_renderer_pids',return_value=[4242]), \
         patch.object(p,'_run_blocking',side_effect=launch):
        result=json.loads(p.native_password_prompt(purpose='PUBLIC',label='Aside Daemon',
                         aside_account_checked=True,capture_backend='hermes'))
    assert len(seen)==1 and seen[0]['preview_sha256']==hashlib.sha256(png()).hexdigest()
    calls=json.loads(count.read_text())
    assert calls[0]['pid']==4242 and calls[0]['window_id']==99
    assert calls[1]['session_id']=='native-preview-'+seen[0]['request_id']
    assert result['authentication_verified'] is False and probe.closed_count==1 and not probe.calls
