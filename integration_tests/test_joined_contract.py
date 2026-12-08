"""Joined contract tests, public sentinels only; not security/live-auth approval.

Real private RequestSpec -> stdin/config parser -> existing ASGI/crypto -> default
real NativeDelivery -> existing MacAXBackend -> owned PublicProbe OS seam.
The deliberately failing launcher control is an executable contract counterexample.
"""
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time
from unittest.mock import patch
from contextlib import closing

import httpx
import pytest
from starlette.testclient import TestClient
from native_adapter_tests.test_native_delivery import PublicProbe, descriptor, PUBLIC, png
try:
    from browser_credentials import native_delivery
except ImportError:
    native_delivery = None  # Immutable base prerequisite; per-ID BLOCKED, never fake adapter.
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec, SpecError

ROOT = Path(os.environ['QA_REPO'])
sys.path.insert(0, str(ROOT/'tests'))
from helpers.fake_tailscale import FakeTailscale
from browser_credentials.serve import ServeManager


def make_spec(root, request_id='public-integration', *, real_time=False):
    d = descriptor()
    d['request_id'] = request_id
    if real_time:
        d['captured_at'] = time.monotonic()
        d['expires_at'] = d['captured_at'] + 60
    s = RequestSpec.for_native(descriptor=d, requester=d['requester'], purpose='PUBLIC integration only',
                              label='Aside Daemon', hermes_root=str(root))
    return s, d


def encrypt(opened, plain):
    p = subprocess.run(['node', str(ROOT/'qa/product_crypto.cjs')],
                       input=json.dumps(dict(action='encrypt', root=str(ROOT), open=opened, plain=plain)),
                       capture_output=True, text=True, timeout=15)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def plaintext(opened):
    n = opened['target']['native']
    return dict(kind='macos_login_password', password=PUBLIC, preview_id=n['preview_id'],
                preview_sha256=n['preview_sha256'], human_confirmed=True)


def context(root, probe, now=None):
    now = now or [11.0]
    spec, captured = make_spec(root)
    # Producer copy is frozen; a later caller mutation must not retarget the request.
    cfg = json.loads(json.dumps(spec.to_server_config(captured['request_id'])))
    captured['window_id'] = 777
    parsed = RequestSpec.from_server_config(cfg, request_id='public-integration')
    stores, terminal = [], []
    def store(*args):
        stores.append(True)
        raise AssertionError('native_storage_forbidden')
    with patch.object(native_delivery, 'AXProbe', return_value=probe):
        ctx = ServerContext(parsed, token='integration-token', request_id='public-integration',
                            static_dir=ROOT/'browser_credentials/static', public_host='integration.invalid',port=45678,
                            clock=lambda: now[0], store=store, profiles=['owner1'], masked_check=lambda:None,
                            on_terminal=lambda *args:terminal.append(args))
        ctx.run_create_preflight()
    assert not ctx.lc.is_terminal
    assert ctx.spec.native_descriptor('public-integration')['window_id'] == 99
    return ctx, stores, terminal


def assert_private(root, ctx, probe, stores, terminal, *wire):
    assert not stores
    assert ctx.key is None and ctx.lc.is_terminal
    assert ctx._native_delivery is ctx._native_png is ctx._native_metadata is None
    assert probe.closed_count == 1 and not probe.refs
    assert PUBLIC not in repr(wire)+repr(terminal)+repr(ctx)
    assert 'AXValue' not in probe.queries and 'AXNumberOfCharacters' not in probe.queries
    for p in root.rglob('*'):
        if p.is_file():
            assert PUBLIC.encode() not in p.read_bytes()
            assert png() not in p.read_bytes()
    assert not list(root.rglob('.env')) and not list(root.rglob('vault'))


def validate_task_scratch():
    """Require an explicit canonical owner-only task root and its fixed tmp child."""
    task = Path(os.environ['QA_TASK_ROOT'])
    scratch = Path(os.environ['TMPDIR'])
    assert task.is_absolute() and task == task.resolve(strict=True), 'canonical absolute task root required'
    assert len(task.parts) >= 3 and task != Path.home(), 'dedicated task root required'
    assert scratch.is_absolute() and scratch == task / 'tmp', 'TMPDIR must be the task tmp child'
    assert scratch == scratch.resolve(strict=True), 'symlink scratch forbidden'
    for directory in (task, scratch):
        st = directory.stat()
        assert directory.is_dir() and st.st_uid == os.getuid(), 'owned task directory required'
        assert st.st_mode & 0o077 == 0, 'owner-only task directory required'
    return scratch


@pytest.fixture(autouse=True)
def lease_scope(tmp_path, monkeypatch):
    if native_delivery is None or not hasattr(RequestSpec, 'for_native'):
        pytest.skip('BLOCKED: immutable baseline lacks real native adapter/private RequestSpec factory')
    # Each owned test uses its private subdirectory under mandatory scratch.
    scratch = validate_task_scratch()
    assert tmp_path == tmp_path.resolve(strict=True) and tmp_path != scratch
    assert tmp_path.is_relative_to(scratch), 'test directory must stay in task scratch'
    st = tmp_path.stat()
    assert st.st_uid == os.getuid() and st.st_mode & 0o077 == 0, 'private test directory required'
    monkeypatch.setenv('TMPDIR',str(tmp_path))
    monkeypatch.setenv('BROWSER_CREDENTIALS_HERMES_AGENT_DIR',str(tmp_path))


@pytest.mark.parametrize('mode',['delivered','clear_false','clear_raise','lost_after_write','lost_after_press'])
def test_real_adapter_webcrypto_same_asgi_terminal_no_store(tmp_path, mode):
    probe = PublicProbe()
    if mode.startswith('clear_'):probe.clear = False if mode=='clear_false' else 'raise'
    if mode.startswith('lost_'):
        stage = 'write' if mode=='lost_after_write' else 'press'
        def after(actual):
            if actual == stage:probe.changed='field'
        probe.after = after
    ctx, stores, terminal = context(tmp_path, probe)
    try:
        with closing(TestClient(create_app(ctx),base_url='http://127.0.0.1:45678')) as http:
            base=ctx.prefix
            o=http.post(base+'api/open',json={}).json()
            assert o['target']['stores']==[] and o['target']['profiles']==[] and not o['target']['profile_editable']
            preview=http.get(base+'api/native-preview')
            assert preview.content==png() and preview.headers['cache-control']=='no-store'
            assert hashlib.sha256(preview.content).hexdigest()==o['target']['native']['preview_sha256']
            wire=encrypt(o,plaintext(o));assert PUBLIC not in json.dumps(wire)
            r=http.post(base+'api/submit',json=wire)
            if mode=='delivered':
                assert r.status_code==200 and r.json()['result']['status']=='delivered'
                assert r.json()['result']['storage']=={'type':'native_window'}
                assert probe.calls==[('write',102),('press',103),('clear',102)]
            else:
                assert r.status_code==422 and r.json()['error_code']=='result_unknown'
                assert r.json()['native_status']=='input_cleanup_unknown'
                assert '입력하지 않았' not in r.text
                if mode.startswith('lost_'):assert ('clear',102) not in probe.calls
            before=list(probe.calls)
            assert http.post(base+'api/submit',json=wire).status_code==409
            assert http.get(base+'api/native-preview').status_code==410
            assert probe.calls==before and len(terminal)==1 and terminal[0][2] is None
        assert_private(tmp_path,ctx,probe,stores,terminal,r.text,wire)
    finally:
        if not ctx.lc.is_terminal:ctx.abort('cancelled','fixture_cleanup')


@pytest.mark.parametrize('ending',['cancel','capture_expiry','target_revoked'])
def test_real_adapter_cancel_expiry_revoke_no_input(tmp_path, ending):
    probe=PublicProbe();now=[11.0];ctx,stores,terminal=context(tmp_path,probe,now)
    with closing(TestClient(create_app(ctx),base_url='http://127.0.0.1:45678')) as http:
        o=http.post(ctx.prefix+'api/open',json={}).json()
        assert http.get(ctx.prefix+'api/native-preview').status_code==200
        if ending=='cancel':
            assert http.post(ctx.prefix+'api/cancel',json={'sid':o['sid']}).status_code==200
        else:
            if ending=='capture_expiry':
                now[0]=71.0
                ctx.tick()
            else:
                probe.changed='field'
                # Revalidation is request-driven; tick only supervises timeouts.
                r=http.post(ctx.prefix+'api/submit',json=encrypt(o,plaintext(o)))
                assert r.status_code>=400
            assert ctx.lc.is_terminal
        assert probe.calls==[]
    assert_private(tmp_path,ctx,probe,stores,terminal)


@pytest.mark.parametrize('kind',['human_confirmed','preview_id','store','no_preview'])
def test_actual_adapter_rejects_payload_without_consumption(tmp_path,kind):
    probe=PublicProbe();ctx,stores,terminal=context(tmp_path,probe)
    try:
        with closing(TestClient(create_app(ctx),base_url='http://127.0.0.1:45678')) as http:
            o=http.post(ctx.prefix+'api/open',json={}).json();p=plaintext(o)
            if kind!='no_preview':assert http.get(ctx.prefix+'api/native-preview').status_code==200
            if kind=='human_confirmed':p['human_confirmed']=1
            if kind=='preview_id':p['preview_id']='wrong-public-preview'
            if kind=='store':p['stores']=['keychain']
            r=http.post(ctx.prefix+'api/submit',json=encrypt(o,p))
            assert r.status_code>=400 and not probe.calls and not stores
            ctx.abort('cancelled','fixture_cleanup')
        assert_private(tmp_path,ctx,probe,stores,terminal,r.text)
    finally:
        if not ctx.lc.is_terminal:ctx.abort('cancelled','fixture_cleanup')


def child_wrapper(root):
    wrapper=root/'owned-python'
    child=Path(__file__).with_name('real_adapter_child.py')
    wrapper.write_text(f'#!{sys.executable}\nimport runpy\nrunpy.run_path({str(child)!r},run_name="__main__")\n')
    wrapper.chmod(0o700)
    return wrapper


@pytest.mark.parametrize('clear',['true','false'])
def test_real_server_stdin_default_factory_child_no_plaintext_ipc(tmp_path,monkeypatch,clear):
    # Manual request-ID aligned stdin is a successful joined CONTROL, not a launcher fix.
    from browser_credentials.launcher import RequestHandle
    monkeypatch.setenv('INTEGRATION_CLEAR',clear)
    root=tmp_path/'home';root.mkdir();(root/'profiles/owner1').mkdir(parents=True)
    spec,d=make_spec(root,real_time=True)
    cfg=spec.to_server_config(d['request_id'])
    ts=FakeTailscale(tmp_path/'fake-ts',dns_name='integration.invalid')
    cfg.update(token='integration-token',request_id=d['request_id'],static_dir=str(ROOT/'browser_credentials/static'),
               public_host='integration.invalid',tailscale_bin=str(ts.bin),parent_pid=os.getpid(),
               python=sys.executable,ttls={'open':30,'submit':30},funnel=False,https_port=443)
    proc=subprocess.Popen([str(child_wrapper(tmp_path)),'-P','-m','browser_credentials.server'],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=ROOT,env=os.environ.copy())
    active=root/'secure-input/active/public-integration.json'
    handle=RequestHandle(spec,proc,'integration-token',d['request_id'],'integration.invalid',active,
                         ServeManager(bin=str(ts.bin)),open_s=30,submit_s=30,funnel=False,https_port=443)
    try:
        proc.stdin.write((json.dumps(cfg)+'\n').encode());proc.stdin.flush();cfg.clear()
        assert handle._ready.wait(6) and handle.port is not None
        with httpx.Client(base_url=handle.local_url,timeout=10) as http:
            o=http.post('api/open',json={}).json()
            assert http.get('api/native-preview').content==png()
            wire=encrypt(o,plaintext(o))
            r=http.post('api/submit',json=wire)
        result=handle.wait(timeout=10)
        assert handle.returncode==0
        assert result.status==('delivered' if clear=='true' else 'failed')
        if clear=='false':assert result.meta['reason']=='result_unknown' and r.json()['error_code']=='result_unknown'
        assert result.code is None and result.meta['storage']=={'type':'native_window'}
        assert [e['event'] for e in handle.events]==['ready','done']
        exposed=json.dumps(handle.events)+handle.stderr_text+repr(result)+r.text
        assert PUBLIC not in exposed and 'preview_png_b64' not in exposed and 'process_birth' not in exposed
        summary=json.loads(next(x.removeprefix('INTEGRATION_BOUNDARY ') for x in handle.stderr_text.splitlines() if x.startswith('INTEGRATION_BOUNDARY ')))
        assert summary['probe_count']==1 and summary['store_count']==0 and summary['closed']==[1] and summary['refs_empty']
        assert summary['calls']==[[['write',102],['press',103],['clear',102]]]
        for p in root.rglob('*'):
            if p.is_file():assert PUBLIC.encode() not in p.read_bytes() and png() not in p.read_bytes()
    finally:
        handle.cancel()
        assert proc.poll() is not None


def test_launcher_prebound_descriptor_should_reach_ready(tmp_path):
    """Expected ordinary joined success; currently FAILS before OS input: request ID mismatch."""
    from browser_credentials.launcher import start_request
    root=tmp_path/'home';root.mkdir();(root/'profiles/owner1').mkdir(parents=True)
    spec,d=make_spec(root,real_time=True)
    ts=FakeTailscale(tmp_path/'fake-ts',dns_name='integration.invalid')
    handle=start_request(spec,static_dir=ROOT/'browser_credentials/static',serve=ServeManager(bin=str(ts.bin)),
                         python=str(child_wrapper(tmp_path)))
    try:
        assert handle.port is not None
        assert handle.request_id==d['request_id']
    finally:handle.cancel()
