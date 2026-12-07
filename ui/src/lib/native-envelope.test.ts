import { describe, expect, it } from 'vitest'
import { nativePlain } from './native'
import { encryptSubmission } from './crypto'
import { b64urlEncode } from './b64'
import { nativePeer as peer } from '../../e2e/native-contract-peer'

// Same independent fixture peer as rendered tests; no duplicate production crypto.
describe('native submission uses existing encryptSubmission', () => {
  it.each([1, 0, false, 'true', null, undefined])('rejects nonliteral human confirmation %s', async (flag) => {
    const server = await peer()
    expect(() => nativePlain(server.open, 'public-fixture-only', flag)).toThrow()
  })

  it('refuses missing metadata and empty or control-containing input without echoing it', async () => {
    const server = await peer()
    for (const password of ['', 'line\nbreak', 'nul\u0000value', 'x'.repeat(1025)]) {
      expect(() => nativePlain(server.open, password, true)).toThrow('native_confirmation_invalid')
    }
    delete server.open.target.native
    expect(() => nativePlain(server.open, 'public-fixture-only', true)).toThrow('native_confirmation_invalid')
  })

  it('binds the exact preview and literal human true inside the real envelope, with no stores/profile', async () => {
    const server = await peer()
    const password = b64urlEncode(crypto.getRandomValues(new Uint8Array(24)))
    const pt = nativePlain(server.open, password, true)
    const body = await encryptSubmission(server.open, pt)
    const clear = await server.decrypt(body)
    expect(clear.password === password).toBe(true)
    expect(clear.human_confirmed).toBe(true)
    expect(clear.preview_id).toBe('preview-once')
    expect(clear.preview_sha256).toBe(server.open.target.native!.preview_sha256)
    expect(Object.keys(clear).sort()).toEqual(['human_confirmed', 'kind', 'password', 'preview_id', 'preview_sha256'])
    expect(JSON.stringify(body).includes(password)).toBe(false)
    await expect(server.decrypt(body, 'another-request')).rejects.toThrow()
  })
})
