"""Synthetic tool replies/non-UI owned children only, never actual Cua."""
import base64
import hashlib
import importlib.util
import subprocess
import sys
import pytest
from native_adapter_tests.test_native_delivery import png
from browser_credentials.native_consumer import NativeDenied


def test_worker_uses_only_public_exact_capture_api():
    assert importlib.util.find_spec('browser_credentials.native_capture_worker') is not None, 'public tool worker missing'
    from browser_credentials.native_capture_worker import produce
    calls = []
    def tool(args, **kw):
        calls.append((args, kw))
        return {'_multimodal':True, 'content':[{'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(png()).decode()}}]}
    request = dict(v=1, pid=4242, window_id=99, request_id='1'*32)
    result = produce(request, tool=tool)
    assert calls == [(dict(action='capture', mode='vision', pid=4242, window_id=99), {'session_id':'native-preview-'+'1'*32})]
    assert all(result[k] == v for k,v in request.items())
    assert result['sha256'] == hashlib.sha256(png()).hexdigest()
    assert base64.b64decode(result['png_b64']) == png()


@pytest.mark.parametrize('body', ['denied','path','jpeg','empty','duplicate'])
def test_worker_refuses_non_inline_png(body):
    from browser_credentials.native_capture_worker import produce
    payload = dict(error='PUBLIC denied')
    image = {'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(png()).decode()}}
    if body == 'path': payload = dict(screenshot_path='/private/unsafe.png')
    if body == 'jpeg': payload = {'_multimodal':True, 'content':[{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,AA=='}}]}
    if body == 'empty': payload = {'_multimodal':True,'content':[]}
    if body == 'duplicate': payload = {'_multimodal':True,'content':[image,image]}
    with pytest.raises(NativeDenied):
        produce(dict(v=1,pid=4242,window_id=99,request_id='1'*32), tool=lambda *a,**k:payload)


@pytest.mark.parametrize('mode', ['ok','partial','no_newline','overlong','no_eof','bad_json','exit_error'])
def test_bounded_transport_complete_frame_and_owned_cleanup(tmp_path, monkeypatch, mode):
    from browser_credentials import native_capture_adapter as adapter
    assert hasattr(adapter, '_spawn'), 'bounded owned transport missing'
    code = tmp_path/'public_child.py'
    actions = {
        'ok': "sys.stdout.write('{}\\n'); sys.stdout.flush()",
        'partial': "sys.stdout.write('{'); sys.stdout.flush(); time.sleep(10)",
        'no_newline': "sys.stdout.write('{}'); sys.stdout.flush()",
        'overlong': "sys.stdout.write('X'*4096); sys.stdout.flush()",
        'no_eof': "sys.stdout.write('{}\\n'); sys.stdout.flush(); time.sleep(10)",
        'bad_json': "sys.stdout.write('bad\\n')",
        'exit_error': "sys.stdout.write('{}\\n'); sys.exit(1)",
    }
    code.write_text('import sys,time,signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nsys.stdin.read()\n'+actions[mode]+'\n')
    children = []
    def spawn():
        child = subprocess.Popen([sys.executable, str(code)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        children.append(child)
        return child
    monkeypatch.setattr(adapter, '_spawn', spawn)
    monkeypatch.setattr(adapter, 'TIMEOUT', .2)
    monkeypatch.setattr(adapter, 'MAX_FRAME', 1024)
    if mode == 'ok': assert adapter._exchange(dict(v=1,pid=4242,window_id=99,request_id='1'*32)) == {}
    else:
        with pytest.raises(NativeDenied): adapter._exchange(dict(v=1,pid=4242,window_id=99,request_id='1'*32))
    assert len(children) == 1 and children[0].poll() is not None
