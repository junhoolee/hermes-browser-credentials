"""TEAM.md independent acceptance contract through existing ASGI + real product crypto.

Run with unittest, not pytest: legacy conftest snapshots other profiles and forbids
our mandatory scratch. No guard is loaded/changed. NativeFixture is ONLY the
sanctioned native_factory OS boundary, not evidence of live AX/authentication.
"""
from __future__ import annotations
import base64
import contextlib
import hashlib
import importlib.util
import inspect
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('QA_REPO', Path(__file__).resolve().parents[1])).resolve()
QA = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
if os.environ.get('QA_HERMES_SOURCE'):
    sys.path.append(os.environ['QA_HERMES_SOURCE'])
from starlette.testclient import TestClient
from browser_credentials.config import SECURITY_HEADERS
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec, SpecError, resolve_keychain

PUBLIC = 'PUBLIC-TEAM-QA-NOT-A-PASSWORD'
LEGACY = ('api_key', 'login', 'otp_code', 'secret', 'keychain_password',
          'keychain_unlock', 'bitwarden_unlock', 'aside_unlock')
NATIVE = 'macos_login_password'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6GQAAAABJRU5ErkJggg==')


def node(action, **data):
    proc = subprocess.run(['node', '--disable-warning=ExperimentalWarning', str(QA/'product_crypto.cjs')],
        input=json.dumps(dict(root=str(ROOT), action=action, **data)), text=True, capture_output=True, timeout=15)
    if proc.returncode:
        raise RuntimeError('HARNESS_TS_ERROR: '+proc.stderr)
    return json.loads(proc.stdout)


def spec_dict(root, kind, **over):
    d = dict(kind=kind, purpose='PUBLIC QA one-time input', label='PUBLIC QA fixture',
             requester=dict(type='user', profile='default', platform='qa', session_key='qa-session', user_id='qa-user'),
             target_profile='default', profile_editable=False, hermes_root=str(root),
             env_var='PUBLIC_QA_KEY' if kind=='api_key' else None,
             origin='https://public-qa.invalid' if kind=='login' else None,
             site='public-qa.invalid' if kind=='otp_code' else None)
    if kind=='secret':
        d['keychain']=resolve_keychain(kind,'qa-fixture')
    if kind=='aside_unlock':
        d['aside']=dict(choices=[dict(id='1234abcd', profiles=['qa'], account='qa@public.invalid',sync=False)],selected='1234abcd')
    d.update(over)
    return d


def native_spec(root, **over):
    """Only fixture adapter may change when private descriptor serialization is agreed.

    Optional QA_NATIVE_SPEC_ADAPTER is a reviewed fixture-only Python file exposing
    make_spec(data). It must return a real RequestSpec via the delivered product
    factory, never mutate validation/config globals or return a fabricated spec.
    """
    data=spec_dict(root,NATIVE,**over)
    adapter=os.environ.get('QA_NATIVE_SPEC_ADAPTER')
    if not adapter:
        return RequestSpec.from_dict(data)
    s=importlib.util.spec_from_file_location('qa_native_spec_adapter',adapter)
    assert s is not None and s.loader is not None
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
    result=m.make_spec(data)
    assert isinstance(result,RequestSpec), 'HARNESS_ADAPTER_NOT_REQUEST_SPEC'
    assert result.kind==NATIVE and result.hermes_root==str(root), 'HARNESS_ADAPTER_SCOPE_CHANGED'
    return result


class NativeFixture:
    """Deterministic OS boundary, records counts/confirmation, NEVER saves a value."""
    def __init__(self, status='input_delivered'):
        self.status=status;self.calls=[];self.closed=0;self.current=True;self.used=False
        self.meta=dict(app_name='PUBLIC QA owned app',preview_id='public-preview-qa',
                       preview_sha256=hashlib.sha256(PNG).hexdigest(),preview_path='api/native-preview')
    def preview_metadata(self): return dict(self.meta)
    def preview_bytes(self): return PNG
    def preflight(self): return self.current and not self.used
    def consume(self,password,confirmation):
        self.calls.append(dict(password_matched=password==PUBLIC,confirmation=dict(confirmation),same_window=self.current))
        if self.used or not self.current: return dict(status='denied',provenance='human_confirmed_window')
        self.used=True
        return dict(status=self.status,provenance='human_confirmed_window')
    def close(self):
        if not self.closed: self.closed=1


class Harness:
    def __init__(self, root, kind, *, native=None, spec=None):
        self.root=root;self.root.mkdir(parents=True)
        (root/'profiles/worker').mkdir(parents=True)
        self.native=native;self.factory_calls=[];self.store_calls=[];self.terminal=[];self.now=[10.0]
        self.spec=spec or RequestSpec.from_dict(spec_dict(root,kind))
        self.token='public-qa-token';self.request_id='public-qa-request'
        def store(home,req):
            # Existing legacy modes use a deterministic storage transport only.
            # New native mode must not even call it, including create preflight.
            self.store_calls.append(dict(phase=req.get('phase'),kind=req.get('kind'),home=str(home)))
            if kind==NATIVE: raise AssertionError('NATIVE_STORAGE_FORBIDDEN')
            if kind in ('keychain_password','keychain_unlock'):
                return dict(keychain_file=dict(ok=True,action='password_changed' if kind=='keychain_password' else 'unlocked',
                            password_state='changed',exists=True,lock_after_seconds=300))
            return dict(preflight={s:dict(available=True,reason=None,exists=False) for s in req.get('stores',[])},
                        stores={s:dict(saved=True,replaced=False,error=None,item_id='public-fixture') for s in req.get('stores',[])},
                        done=dict(ok=True),timed_out=False)
        def factory(descriptor, *, requester, request_id, clock=time.monotonic):
            self.factory_calls.append(dict(descriptor=descriptor,requester=dict(requester),request_id=request_id))
            return native
        args=dict(token=self.token,request_id=self.request_id,static_dir=ROOT/'browser_credentials/static',public_host='qa.invalid',
                  port=45678,clock=lambda:self.now[0],store=store,profiles=['default','worker'],masked_check=lambda:None,
                  on_terminal=lambda status,meta,code:self.terminal.append((status,meta,code)))
        if native is not None:
            if 'native_factory' not in inspect.signature(ServerContext).parameters:
                raise AssertionError('BASELINE_PRODUCT_MISSING: ServerContext.native_factory')
            args['native_factory']=factory
        self.ctx=ServerContext(self.spec,**args)
        self.ctx.run_create_preflight()
        self.http=TestClient(create_app(self.ctx),base_url='http://127.0.0.1:45678')
        self.base='/'+self.token+'/'
    def post(self,name,body,**kwargs):
        return self.http.post(self.base+'api/'+name,json=body,**kwargs)
    def open(self):
        response=self.post('open',{})
        assert response.status_code==200, 'OPEN_FAILED: '+response.text
        self.opened=response.json()
        if self.native is not None:
            # Positive/rejection payload controls must pass the real preview-GET
            # prerequisite first. Missing-preview/HEAD controls are separately
            # kept in backend_tests and the default-adapter joined tests.
            preview=self.http.get(self.base+self.opened['target']['native']['preview_path'])
            assert preview.status_code==200 and preview.content==PNG, 'PREVIEW_GET_FAILED'
        return self.opened
    def envelope(self,plain): return node('encrypt',open=self.opened,plain=plain)
    def submit(self,plain): return self.post('submit',self.envelope(plain))
    def plain(self,**over):
        p=dict(kind=NATIVE,password=PUBLIC,preview_id=self.native.meta['preview_id'],
               preview_sha256=self.native.meta['preview_sha256'],human_confirmed=True)
        p.update(over);return p
    def close(self):
        if not self.ctx.lc.is_terminal:self.ctx.abort('cancelled','qa_cleanup')
        self.http.close()
    @contextlib.contextmanager
    def loopback(self):
        import uvicorn
        sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(16)
        port=sock.getsockname()[1];self.ctx.allowed_origins.add('http://127.0.0.1:'+str(port))
        server=uvicorn.Server(uvicorn.Config(create_app(self.ctx),log_level='critical',access_log=False,
                                            server_header=False,lifespan='off',ws='none',timeout_graceful_shutdown=1))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        deadline=time.monotonic()+5
        while not server.started and thread.is_alive() and time.monotonic()<deadline:time.sleep(.01)
        if not server.started:raise RuntimeError('HARNESS_OWN_LOOPBACK_NOT_READY')
        try:yield f'http://127.0.0.1:{port}'+self.base
        finally:
            server.should_exit=True;thread.join(5);sock.close()
            if thread.is_alive():raise RuntimeError('HARNESS_OWN_LOOPBACK_NOT_STOPPED')
    def generated_dom(self, *, submit=False):
        with self.loopback() as url:
            p=subprocess.run(['node',str(QA/'generated_product_dom.cjs')],input=json.dumps(dict(url=url,submit=submit,publicValue=PUBLIC)),
                text=True,capture_output=True,timeout=20)
        assert p.returncode==0, 'HARNESS_GENERATED_UI: '+p.stderr
        assert PUBLIC not in p.stdout+p.stderr, 'MODEL_PLAINTEXT_EXPOSURE'
        return json.loads(p.stdout)


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='reuse-team-qa-',dir=os.environ['TMPDIR']);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'HOME':str(self.root),'HERMES_HOME':str(self.root/'unused'),
                                       'BROWSER_CREDENTIALS_ASIDE_BIN':str(self.root/'no-aside')})
        self.env.start();self.addCleanup(self.env.stop)
        self.index=0
    def harness(self,kind=NATIVE,status='input_delivered'):
        self.index+=1;root=self.root/str(self.index)
        native=NativeFixture(status) if kind==NATIVE else None
        if native:
            try:s=native_spec(root)
            except SpecError as e:self.fail('BASELINE_PRODUCT_MISSING_OR_SPEC_INPUT_REQUIRED: '+str(e))
        else:s=None
        if kind=='api_key':
            try:
                from hermes_cli.config import validate_env_var_name_for_write
            except ImportError as exc:
                self.fail('HARNESS_DEPENDENCY_MISSING: real Hermes env-name validator import: '+str(exc))
        h=Harness(root,kind,native=native,spec=s);self.addCleanup(h.close);return h
    def assert_private(self,h,*wire):
        self.assertNotIn(PUBLIC,repr(wire)+repr(h.terminal)+repr(h.ctx)+repr(h.spec))
        self.assertFalse(h.store_calls,'native reached storage transport')
        for p in h.root.rglob('*'):
            if p.is_file():
                self.assertNotIn(PUBLIC.encode(),p.read_bytes(),str(p))
                self.assertNotIn(PNG,p.read_bytes(),'pre-input PNG persisted')
        for name in ('.env','vault','secure-input/placements.json'):
            self.assertFalse((h.root/name).exists(),name)
        self.assertFalse((h.root/'profiles/worker/logs/secure-input.jsonl').exists(),'foreign profile audit')
    def test_native_open_preview_headers_same_request(self):
        h=self.harness();o=h.open()
        self.assertEqual(o['v'],2);self.assertEqual(o['kind'],NATIVE)
        self.assertEqual(o['target']['native'],h.native.meta)
        self.assertIs(o['target']['profile_editable'],False);self.assertEqual(o['target']['stores'],[])
        self.assertTrue(node('isopen',open=o)['accepted'],'actual UI api.ts rejected native open')
        preview=h.http.get(h.base+o['target']['native']['preview_path'])
        self.assertEqual(preview.status_code,200);self.assertEqual(preview.content,PNG)
        self.assertEqual(preview.headers['content-type'].split(';')[0],'image/png')
        for k,v in SECURITY_HEADERS.items():self.assertEqual(preview.headers.get(k),v)
        self.assertEqual(len(h.factory_calls),1)
        self.assertEqual(h.factory_calls[0]['requester'],h.spec.requester)
        self.assertEqual(h.factory_calls[0]['request_id'],h.request_id)
        self.assertEqual(h.http.get('/wrong/api/native-preview').status_code,404)
        self.assert_private(h,o)
    def test_native_origin_media_token_scope_does_not_consume_open(self):
        h=self.harness()
        self.assertEqual(h.post('open',{},headers={'Origin':'https://evil.invalid'}).status_code,403)
        self.assertEqual(h.http.post(h.base+'api/open',content='{}',headers={'Content-Type':'text/plain'}).status_code,415)
        self.assertEqual(h.http.post('/wrong/api/open',json={}).status_code,404)
        self.assertEqual(h.post('open',{'pad':'x'*65536}).status_code,413)
        self.assertEqual(h.ctx.lc.state,'created');self.assertEqual(h.native.calls,[])
        h.open();self.assert_private(h)
    def test_native_success_once_same_window_no_model_plaintext(self):
        h=self.harness();h.open();wire=h.envelope(h.plain())
        r=h.post('submit',wire);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['result']['status'],'delivered')
        self.assertEqual(r.json()['result']['storage']['type'],'native_window')
        self.assertEqual(len(h.native.calls),1);self.assertTrue(h.native.calls[0]['password_matched'])
        self.assertTrue(h.native.calls[0]['same_window']);self.assertIs(h.native.calls[0]['confirmation']['human_confirmed'],True)
        self.assertEqual(h.native.closed,1);self.assertTrue(h.ctx.lc.is_terminal)
        self.assertGreaterEqual(h.post('submit',wire).status_code,400)
        self.assertGreaterEqual(h.submit(h.plain()).status_code,400)
        self.assertGreaterEqual(h.post('open',{}).status_code,400)
        self.assertEqual(len(h.native.calls),1)
        self.assertEqual(len(h.terminal),1);self.assertIsNone(h.terminal[0][2])
        self.assert_private(h,wire,r.json())
    def test_native_cleanup_unknown_terminal_nonexposure_no_retry(self):
        h=self.harness(status='input_cleanup_unknown');h.open();wire=h.envelope(h.plain());r=h.post('submit',wire)
        self.assertGreaterEqual(r.status_code,400);b=r.json()
        self.assertTrue(b.get('result_unknown') is True or b.get('error_code')=='result_unknown',b)
        self.assertNotIn('입력하지 않았',r.text);self.assertNotIn('저장하지 않았',r.text)
        self.assertTrue(h.ctx.lc.is_terminal);self.assertEqual(h.native.closed,1)
        self.assertIsNone(h.terminal[0][2]);self.assert_private(h,wire,b)
        self.assertGreaterEqual(h.submit(h.plain()).status_code,400);self.assertEqual(len(h.native.calls),1)
    def test_native_cancel_correct_sid_is_final_no_delivery(self):
        h=self.harness();o=h.open()
        self.assertEqual(h.post('cancel',{'sid':'A'*43}).status_code,403)
        self.assertEqual(h.native.calls,[])
        self.assertEqual(h.post('cancel',{'sid':o['sid']}).json()['result']['status'],'cancelled')
        self.assertGreaterEqual(h.submit(h.plain()).status_code,400)
        self.assertEqual(h.native.calls,[]);self.assertEqual(h.native.closed,1);self.assert_private(h)
    def test_native_open_expiry_closes_without_delivery(self):
        h=self.harness();h.now[0]+=h.ctx.lc.open_ttl+1;h.ctx.tick()
        self.assertEqual(h.post('open',{}).status_code,410);self.assertEqual(h.native.calls,[])
        self.assertEqual(h.native.closed,1);self.assert_private(h)
    def test_native_submit_expiry_closes_without_delivery(self):
        h=self.harness();h.open();h.now[0]+=h.ctx.lc.submit_ttl+1
        self.assertEqual(h.submit(h.plain()).status_code,410);self.assertEqual(h.native.calls,[])
        self.assertEqual(h.native.closed,1);self.assert_private(h)
    def test_native_bad_sid_ciphertext_aad_replay_do_not_deliver(self):
        h=self.harness();h.open();wire=h.envelope(h.plain());wrong=dict(wire,sid='A'*43)
        self.assertEqual(h.post('submit',wrong).status_code,403)
        bad=h.envelope(h.plain());ct=bytearray(base64.urlsafe_b64decode(bad['ciphertext']+'=='));ct[0]^=1
        bad['ciphertext']=base64.urlsafe_b64encode(ct).decode().rstrip('=')
        self.assertEqual(h.post('submit',bad).json()['error_code'],'decrypt_failed')
        self.assertEqual(h.post('submit',bad).json()['error_code'],'replayed')
        o=dict(h.opened,request_id='wrong-public-request')
        other=node('encrypt',open=o,plain=h.plain());self.assertEqual(h.post('submit',other).json()['error_code'],'decrypt_failed')
        self.assertEqual(h.native.calls,[]);self.assert_private(h,wrong,bad,other)
    def test_native_stale_target_never_delivers(self):
        h=self.harness();h.open();h.native.current=False
        r=h.submit(h.plain());self.assertGreaterEqual(r.status_code,400)
        self.assertFalse(any(c['same_window'] for c in h.native.calls));self.assert_private(h,r.json())
    def test_native_generated_react_screenshot_form_and_no_store_picker(self):
        h=self.harness();ui=h.generated_dom()
        self.assertTrue(ui['form_present']);self.assertEqual(ui['password_fields'],1)
        self.assertIn(h.native.meta['app_name'],ui['text'])
        self.assertTrue(any('api/native-preview' in p for p in ui['previews']))
        self.assertEqual(ui['selects'],0);self.assertEqual(ui['open_count'],1)
        self.assertFalse(ui['storage']);self.assertEqual(ui['errors'],[]);self.assert_private(h,ui)
    def test_native_requester_profile_scope_is_immutable(self):
        self.harness()  # A missing kind is not a passing refusal test.
        for changes in (dict(profile_editable=True), dict(target_profile='worker')):
            with self.subTest(changes=changes):
                with self.assertRaises(SpecError):native_spec(self.root/'invalid-spec',**changes)
    def test_native_generated_react_success_targeted_once(self):
        h=self.harness();ui=h.generated_dom(submit=True)
        self.assertEqual(ui['submit_count'],1);self.assertFalse(ui['form_present'])
        self.assertEqual(len(h.native.calls),1);self.assertTrue(h.native.calls[0]['password_matched'])
        self.assertTrue(h.native.calls[0]['same_window']);self.assertEqual(h.native.closed,1)
        self.assertFalse(ui['plaintext_on_wire']);self.assertFalse(ui['storage']);self.assertEqual(ui['errors'],[])
        self.assertNotIn('인증에 성공했습니다',ui['text']);self.assert_private(h,ui)
    def test_native_generated_react_submit_cleanup_unknown_truth(self):
        h=self.harness(status='input_cleanup_unknown');ui=h.generated_dom(submit=True)
        self.assertEqual(ui['submit_count'],1);self.assertFalse(ui['form_present'])
        self.assertNotIn('입력하지 않았',ui['text']);self.assertNotIn('인증에 성공했습니다',ui['text'])
        self.assertIn('확인',ui['text']);self.assertIn('재시도',ui['text'])
        self.assertFalse(ui['plaintext_on_wire']);self.assertFalse(ui['storage']);self.assertEqual(ui['errors'],[])
        self.assertEqual(len(h.native.calls),1);self.assert_private(h,ui)


def legacy_plain(kind):
    if kind in ('api_key','secret'):return dict(kind=kind,target_profile='default',value=PUBLIC,stores=['env' if kind=='api_key' else 'keychain'])
    if kind=='login':return dict(kind=kind,target_profile='default',identifier_type='username',identifier='public-user',password=PUBLIC,otp_secret='',stores=['hermes_vault'])
    if kind=='otp_code':return dict(kind=kind,code=PUBLIC)
    if kind=='keychain_password':return dict(kind=kind,target_profile='default',new_password=PUBLIC,current_password=PUBLIC)
    if kind=='keychain_unlock':return dict(kind=kind,target_profile='default',password=PUBLIC)
    if kind=='aside_unlock':return dict(kind=kind,password=PUBLIC,aside_vault='1234abcd')
    return dict(kind=kind,password=PUBLIC)


def add_cases():
    # Separate IDs preserve exact population, instead of hiding parameters inside one pass.
    for kind in LEGACY:
        def control(self,kind=kind):
            h=self.harness(kind);o=h.open()
            self.assertTrue(node('isopen',open=o)['accepted'])
            wire=h.envelope(legacy_plain(kind));self.assertNotIn(PUBLIC,json.dumps(wire))
            r=h.post('submit',wire);self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()['result']['status'],'delivered' if kind in ('otp_code','bitwarden_unlock','aside_unlock') else 'saved')
            self.assertNotIn(PUBLIC,r.text)
            self.assertGreaterEqual(h.post('submit',wire).status_code,400)
        setattr(Acceptance,'test_legacy_'+kind+'_real_product_crypto_control',control)
        def boundaries(self,kind=kind):
            h=self.harness(kind)
            self.assertEqual(h.post('open',{},headers={'Origin':'https://evil.invalid'}).status_code,403)
            self.assertEqual(h.ctx.lc.state,'created')
            index=h.http.get(h.base)
            self.assertEqual(index.status_code,200)
            for k,v in SECURITY_HEADERS.items():self.assertEqual(index.headers.get(k),v)
            h.open();self.assertEqual(h.post('open',{}).status_code,410)
            plain=legacy_plain(kind);plain['target_profile']='worker'
            bad=h.envelope(plain);self.assertEqual(h.post('submit',bad).json()['error_code'],'invalid_payload')
            self.assertEqual(h.post('submit',bad).json()['error_code'],'replayed')
            cancel=self.harness(kind);o=cancel.open()
            self.assertEqual(cancel.post('cancel',{'sid':o['sid']}).json()['result']['status'],'cancelled')
            self.assertGreaterEqual(cancel.submit(legacy_plain(kind)).status_code,400)
            self.assertEqual(len(cancel.terminal),1)
            expiry=self.harness(kind);expiry.open();expiry.now[0]+=expiry.ctx.lc.submit_ttl+1
            self.assertEqual(expiry.submit(legacy_plain(kind)).status_code,410)
            unopened=self.harness(kind);unopened.now[0]+=unopened.ctx.lc.open_ttl+1
            self.assertEqual(unopened.post('open',{}).status_code,410)
        setattr(Acceptance,'test_legacy_'+kind+'_header_origin_profile_cancel_expiry_replay',boundaries)
        def generated(self,kind=kind):
            h=self.harness(kind);ui=h.generated_dom()
            self.assertTrue(ui['form_present']);self.assertEqual(ui['open_count'],1);self.assertEqual(ui['errors'],[])
        setattr(Acceptance,'test_legacy_'+kind+'_generated_react_control',generated)
    invalid={
        'preview_id':dict(preview_id='wrong-public-preview'),
        'preview_sha':dict(preview_sha256='0'*64),
        'confirmation_false':dict(human_confirmed=False),
        'confirmation_integer':dict(human_confirmed=1),
        'confirmation_float':dict(human_confirmed=1.0),
        'confirmation_string':dict(human_confirmed='true'),
        'profile_scope':dict(target_profile='worker'),
        'store_injection':dict(stores=['keychain']),
        'pid_injection':dict(pid=4242),
        'window_injection':dict(window_id='other-public-window'),
        'empty_password':dict(password=''),
        'oversize_password':dict(password='x'*1025),
        'linebreak_password':dict(password='a\nb'),
    }
    for name,changes in invalid.items():
        def denied(self,changes=changes):
            h=self.harness();h.open();r=h.submit(h.plain(**changes))
            self.assertGreaterEqual(r.status_code,400,r.text)
            self.assertEqual(h.native.calls,[]);self.assert_private(h,r.json())
        setattr(Acceptance,'test_native_reject_'+name,denied)
    def missing_confirmation(self):
        h=self.harness();h.open();plain=h.plain();del plain['human_confirmed'];r=h.submit(plain)
        self.assertGreaterEqual(r.status_code,400);self.assertEqual(h.native.calls,[]);self.assert_private(h,r.json())
    setattr(Acceptance,'test_native_reject_missing_confirmation',missing_confirmation)
add_cases()

if __name__=='__main__':unittest.main(verbosity=2)
