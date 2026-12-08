// Offline wire-contract fixture only. No Python backend, ASGI, AX or authentication.
import { b64urlDecode, b64urlEncode } from '../src/lib/b64'
import type { OpenResponse } from '../src/lib/types'
import type { SubmitBody } from '../src/lib/crypto'

export async function nativePeer() {
  const c = crypto.subtle
  const pair = await c.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits'])
  // Public synthetic PNG (1x1), never a native screenshot.
  const png = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2n0kAAAAASUVORK5CYII='), x => x.charCodeAt(0))
  const sha256 = Array.from(new Uint8Array(await c.digest('SHA-256', png)), x => x.toString(16).padStart(2, '0')).join('')
  const open: OpenResponse = {
    v: 2, request_id: 'native-contract', kind: 'macos_login_password', purpose: '오프라인 계약 fixture', label: 'Fixture',
    requester: { type: 'agent', profile: 'owner1' }, opened_at: 'fixture', submit_deadline_s: 60,
    sid: b64urlEncode(crypto.getRandomValues(new Uint8Array(32))),
    server_public_key: b64urlEncode(new Uint8Array(await c.exportKey('raw', pair.publicKey))),
    target: { profile: 'owner1', profiles: ['owner1'], profile_editable: false, stores: [], env_var: null, origin: null, site: null,
      native: { app_name: '계약 Fixture 앱', preview_id: 'preview-once', preview_sha256: sha256, preview_path: 'api/native-preview' } },
  }
  return { open, png, async decrypt(body: SubmitBody, requestId = open.request_id) {
    const pub = await c.importKey('raw', b64urlDecode(body.client_public_key), { name: 'ECDH', namedCurve: 'P-256' }, false, [])
    const ikm = await c.importKey('raw', await c.deriveBits({ name: 'ECDH', public: pub }, pair.privateKey, 256), 'HKDF', false, ['deriveKey'])
    const key = await c.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: b64urlDecode(body.sid),
      info: new TextEncoder().encode('hermes-browser-credentials/v1/submit') }, ikm, { name: 'AES-GCM', length: 256 }, false, ['decrypt'])
    return JSON.parse(new TextDecoder().decode(await c.decrypt({ name: 'AES-GCM', iv: b64urlDecode(body.iv),
      additionalData: new TextEncoder().encode(requestId), tagLength: 128 }, key, b64urlDecode(body.ciphertext))))
  } }
}
