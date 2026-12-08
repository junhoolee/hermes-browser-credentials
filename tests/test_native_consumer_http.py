"""Actual loopback HTTP tests (not live native UI). PUBLIC sentinel only."""
import json
import urllib.request
import urllib.error
import unittest
from browser_credentials import native_auth
from test_native_consumer import BoundBackend, scope, envelope, PUBLIC



def _node_env(case):
    """linkedom for the DOM fixture comes from ui/node_modules (npm ci in ui) or NODE_PATH."""
    import os
    from test_aside_native_auth import NODE_DEPS, NODE_PATHS
    if not NODE_DEPS:
        case.skipTest("linkedom not installed: run npm ci in ui")
    return {**os.environ, "NODE_PATH": os.pathsep.join(NODE_PATHS)}

class NativeHTTPTests(unittest.TestCase):
    def test_generated_webcrypto_submits_over_real_http_to_native_policy(self):
        import subprocess
        import shutil
        from browser_credentials.native_http import NativeLink, CLIENT_JS
        from browser_credentials.native_ax import MacAXBackend
        from test_native_consumer_ax import Origin, Probe
        probe = Probe()
        session = native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=probe), capability="native-login-once")
        with NativeLink(session) as link:
            script = "const crypto = require('node:crypto').webcrypto;\n" + CLIENT_JS + "\n" + '''
(async()=>{
 const base=JSON.parse(process.argv[2]);
 const post=async(name,data)=>{const r=await fetch(base.url+'api/'+name,{method:'POST',headers:{Origin:base.origin,'Content-Type':'application/json'},body:JSON.stringify(data)});return {http:r.status,body:await r.json()};};
 const opened=await post('open',{});
 const body=await sealNative(opened.body,'PUBLIC-NATIVE-CONSUMER-SENTINEL');
 const result=await post('submit',body);
 console.log(JSON.stringify(result));
})().catch(()=>{process.exitCode=1;});
'''
            proc = subprocess.run([shutil.which("node"), "-", json.dumps(dict(url=link.url, origin=link.origin))],
                                  input=script, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, "generated client failed")
            result = json.loads(proc.stdout)
            self.assertEqual(result["body"]["status"], "input_delivered")
            self.assertEqual(probe.writes, [("field-ref", PUBLIC), ("field-ref", "")])
            self.assertNotIn(PUBLIC, proc.stdout + proc.stderr + repr(session.audit))

    def test_stale_target_never_receives_a_secret_entry_page(self):
        from browser_credentials.native_http import NativeLink
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
        backend.target = None
        with NativeLink(session) as link:
            with self.assertRaises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(link.url, timeout=5)
            self.assertEqual(failure.exception.code, 410)
            self.assertNotIn(b'type="password"', failure.exception.read())
            failure.exception.close()
        self.assertIsNone(session.key)
        self.assertEqual(backend.writes, [])

    def test_idle_http_service_expires_without_a_client_request(self):
        import time
        from browser_credentials.native_http import NativeLink
        backend = BoundBackend()
        now = [10.0]
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once", clock=lambda: now[0], ttl=1)
        with NativeLink(session):
            now[0] = 12.0
            deadline = time.monotonic() + 2
            while session.key is not None and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertIsNone(session.key)
            self.assertTrue(backend.closed)
            self.assertEqual(session.lc.state, "expired")

    def test_generated_page_dom_handler_encrypts_and_clears_input(self):
        import subprocess
        import shutil
        from pathlib import Path
        from browser_credentials.native_http import NativeLink, PAGE, CLIENT_JS
        from browser_credentials.native_ax import MacAXBackend
        from test_native_consumer_ax import Origin, Probe
        probe = Probe()
        session = native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=probe), capability="native-login-once")
        with NativeLink(session) as link:
            proc = subprocess.run([shutil.which("node"), str(Path(__file__).parent/'helpers/native_consumer_browser.cjs')], env=_node_env(self),
                input=json.dumps(dict(page=PAGE, script=CLIENT_JS, url=link.url, origin=link.origin)), text=True,
                capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertTrue(result["field_empty"])
            self.assertTrue(result["field_disabled"])
            self.assertFalse(result["plaintext_on_wire"])
            self.assertIn("입력 전달 완료", result["message"])
            self.assertEqual(probe.writes, [("field-ref", PUBLIC), ("field-ref", "")])
            self.assertNotIn(PUBLIC, proc.stdout+proc.stderr+repr(session.audit))

    def test_http_rejects_bad_origin_host_media_and_token_without_opening(self):
        from browser_credentials.native_http import NativeLink
        backend=BoundBackend()
        session=native_auth.prepare_native(scope(),backend=backend,capability="native-login-once")
        with NativeLink(session) as link:
            cases=[({},403),({'Origin':'https://wrong.invalid'},403),
                   ({'Origin':link.origin,'Host':'wrong.invalid'},403),
                   ({'Origin':link.origin,'Content-Type':'text/plain'},415)]
            for headers,expected in cases:
                with self.subTest(headers=headers):
                    request=urllib.request.Request(link.url+'api/open',data=b'{}',headers={'Content-Type':'application/json',**headers})
                    with self.assertRaises(urllib.error.HTTPError) as failure:
                        urllib.request.urlopen(request,timeout=5)
                    self.assertEqual(failure.exception.code,expected);failure.exception.close()
            request=urllib.request.Request(link.origin+'/wrong-token/api/open',data=b'{}',headers={'Content-Type':'application/json','Origin':link.origin})
            with self.assertRaises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(request,timeout=5)
            self.assertEqual(failure.exception.code,403);failure.exception.close()
            self.assertEqual(session.lc.state,'created')
            self.assertEqual(backend.writes,[])

    def test_generated_cancel_failure_is_not_reported_as_confirmed_cancellation(self):
        import subprocess
        import shutil
        from pathlib import Path
        from browser_credentials.native_http import NativeLink, PAGE, CLIENT_JS
        backend=BoundBackend()
        session=native_auth.prepare_native(scope(),backend=backend,capability="native-login-once")
        with NativeLink(session) as link:
            proc=subprocess.run([shutil.which('node'),str(Path(__file__).parent/'helpers/native_consumer_browser.cjs')],env=_node_env(self),
                input=json.dumps(dict(page=PAGE,script=CLIENT_JS,url=link.url,origin=link.origin,failCancel=True)),
                capture_output=True,text=True,timeout=15)
            self.assertEqual(proc.returncode,0,'cancel failure escaped generated page')
            result=json.loads(proc.stdout)
            self.assertIn('확인하지 못',result['message'])
            self.assertTrue(result['field_empty'])
            self.assertEqual(backend.writes,[])

    def test_loopback_http_open_encrypt_submit_delivers_once(self):
        from browser_credentials.native_http import NativeLink
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
        with NativeLink(session) as link:
            def post(name, data):
                request = urllib.request.Request(link.url + "api/" + name, data=json.dumps(data).encode(),
                    headers={"Origin": link.origin, "Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=5) as response:
                    return json.load(response)
            with urllib.request.urlopen(link.url, timeout=5) as response:
                page = response.read().decode()
                self.assertIn("Mac 로그인 비밀번호", page)
                self.assertIn("no-store", response.headers["Cache-Control"])
            opened = post("open", {})
            result = post("submit", envelope(session, opened))
            self.assertEqual(result["status"], "input_delivered")
            self.assertEqual(backend.writes, [PUBLIC])
            self.assertNotIn(PUBLIC, json.dumps(result))
            self.assertNotIn(PUBLIC, repr(session.audit))
        self.assertTrue(backend.closed)


if __name__ == "__main__":
    unittest.main()
