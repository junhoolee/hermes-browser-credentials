"""Task-local/private loopback UI for a preflighted native one-shot session.

No route publishes this via Funnel/Serve; no access/body logging. HTTPS delivery
by a hosting plugin must independently pin its authenticated proxy/origin. This
listener intentionally accepts only its exact loopback Host and Origin.
"""
from __future__ import annotations
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .native_consumer import NativeDenied


class NativeLink:
    def __init__(self, session):
        self.session = session
        self.token = secrets.token_urlsafe(32)
        self.prefix = "/" + self.token + "/"
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def reply(self, status, body, media="application/json"):
                data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", media + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store, max-age=0")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def valid(self):
                return self.headers.get("Host") == owner.host and self.path.startswith(owner.prefix)

            def do_GET(self):
                if not self.valid():
                    return self.reply(404, {"status": "rejected"})
                name = self.path[len(owner.prefix):]
                if name not in ("", "client.js"):
                    return self.reply(404, {"status": "rejected"})
                if not owner.session.page_allowed():
                    return self.reply(410, {"status": "rejected"})
                return self.reply(200, PAGE if not name else CLIENT_JS,
                                  "text/html" if not name else "text/javascript")

            def do_POST(self):
                if not self.valid() or self.headers.get("Origin") != owner.origin:
                    return self.reply(403, {"status": "rejected"})
                name = self.path[len(owner.prefix):]
                if name not in ("api/open", "api/submit", "api/cancel"):
                    return self.reply(404, {"status": "rejected"})
                if (self.headers.get("Content-Type") != "application/json"
                        or self.headers.get("Transfer-Encoding") is not None):
                    return self.reply(415, {"status": "rejected"})
                try:
                    size = int(self.headers.get("Content-Length", "-1"))
                    if not 0 <= size <= 16384:
                        return self.reply(413, {"status": "rejected"})
                    self.connection.settimeout(3)
                    body = json.loads(self.rfile.read(size))
                    if type(body) is not dict:
                        raise ValueError
                    if name == "api/open":
                        result = owner.session.open()
                    elif name == "api/submit":
                        result = owner.session.submit(body)
                    else:
                        result = owner.session.cancel(body.get("sid"))
                    return self.reply(200 if result.get("status") not in ("denied", "rejected") else 409, result)
                except Exception:
                    return self.reply(409, {"status": "rejected"})

        class Server(ThreadingHTTPServer):
            def service_actions(self):
                owner.session.tick()

        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.host = "127.0.0.1:" + str(self.server.server_address[1])
        self.origin = "http://" + self.host
        self.url = self.origin + self.prefix
        self.thread = None

    def __repr__(self):
        return f"NativeLink(request_id={self.session.request_id})"

    def __enter__(self):
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        with self.session.lock:
            if not self.session.lc.is_terminal:
                self.session.lc.abort("cancelled", "owner_closed")
                self.session._finish("cancelled")


PAGE = '''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Mac 로그인 비밀번호 — 일회용 입력</title>
<style>body{font:18px system-ui;max-width:36em;margin:3em auto;padding:1em}input,button{font:inherit;padding:.6em;margin:.5em 0}</style>
<h1>Mac 로그인 비밀번호</h1><p>금고 비밀번호가 아닙니다. 저장하지 않고 검증된 현재 Mac 인증창에 한 번만 입력합니다.</p>
<p id="target"></p><form id="form"><label for="password">Mac 로그인 비밀번호</label><br><input id="password" type="password" autocomplete="off" disabled required maxlength="1024"><br><button id="send" disabled>이 인증창에 한 번 입력</button></form><button id="cancel">취소</button><p id="status" role="status"></p><script src="client.js"></script></html>'''

# Browser WebCrypto, identical ECDH/HKDF/AES-GCM envelope to crypto.ServerKey.
CLIENT_JS = r'''
const enc = new TextEncoder();
const b64 = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/=/g,'').replace(/\+/g,'-').replace(/\//g,'_');
const unb64 = s => Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-s.length%4)%4)),c=>c.charCodeAt(0));
async function sealNative(opened, password) {
  const keys = await crypto.subtle.generateKey({name:'ECDH',namedCurve:'P-256'},true,['deriveBits']);
  const peer = await crypto.subtle.importKey('raw',unb64(opened.server_public_key),{name:'ECDH',namedCurve:'P-256'},false,[]);
  const bits = await crypto.subtle.deriveBits({name:'ECDH',public:peer},keys.privateKey,256);
  const material = await crypto.subtle.importKey('raw',bits,'HKDF',false,['deriveKey']);
  const key = await crypto.subtle.deriveKey({name:'HKDF',hash:'SHA-256',salt:unb64(opened.sid),info:enc.encode('hermes-browser-credentials/v1/submit')},material,{name:'AES-GCM',length:256},false,['encrypt']);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  let plain = enc.encode(JSON.stringify({kind:'macos_login_password',operation_id:opened.operation_id,context_id:opened.context_id,profile:opened.profile,vault_id:opened.vault_id,password}));
  password = null;
  try {
    const ciphertext = await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:enc.encode('native-login-once:'+opened.request_id)},key,plain);
    return {v:1,sid:opened.sid,client_public_key:b64(await crypto.subtle.exportKey('raw',keys.publicKey)),iv:b64(iv),ciphertext:b64(ciphertext)};
  } finally { plain.fill(0); plain = null; }
}
async function runNativePage() {
  const field = document.getElementById('password'), send = document.getElementById('send'), status = document.getElementById('status');
  const post = async (name, data) => { const r = await fetch('api/'+name,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),cache:'no-store',credentials:'omit'}); const b=await r.json(); if(!r.ok)throw Error('stopped');return b; };
  let opened;
  try { opened = await post('open',{}); document.getElementById('target').textContent=opened.label; field.disabled=send.disabled=false; }
  catch { status.textContent='안전한 대상을 확인하지 못했거나 만료되었습니다.'; return; }
  document.getElementById('form').onsubmit = async e => {
    e.preventDefault(); send.disabled=field.disabled=true; let value=field.value; field.value='';
    try { const body=await sealNative(opened,value); value=null; const result=await post('submit',body); status.textContent=result.status==='input_delivered'?'입력 전달 완료. 인증 성공 여부는 별도로 확인합니다.':result.status==='input_cleanup_unknown'?'입력 또는 정리 결과를 확인하지 못했습니다. 입력되었을 수 있으므로 자동으로 재시도하지 않습니다.':'입력하지 않았습니다.'; }
    catch { status.textContent='입력 결과를 확인하지 못했습니다. 자동으로 재시도하지 않습니다.'; }
    finally { value=null; field.value=''; }
  };
  document.getElementById('cancel').onclick = async () => { field.value=''; field.disabled=send.disabled=true; try { await post('cancel',{sid:opened.sid}); status.textContent='취소되었습니다.'; } catch { status.textContent='취소 결과를 확인하지 못했습니다. 입력하지 말고 페이지를 닫아 주세요.'; } };
  window.addEventListener('pagehide',()=>{field.value='';});
}
if (typeof document !== 'undefined') runNativePage();
'''
