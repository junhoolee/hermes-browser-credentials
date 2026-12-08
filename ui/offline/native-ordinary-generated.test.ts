// Offline execution of the served static bundle. Check its recorded hash before calling this candidate evidence.
// UI-build handoff runs this against the real full Vite candidate App alongside native-app-generated.test.ts.
// Exercises real shipped React/forms/crypto in jsdom, no browser or external network.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { JSDOM, VirtualConsole } from 'jsdom'
import { webcrypto } from 'node:crypto'
import { nativePeer } from '../e2e/native-contract-peer'
import { SCENARIOS, successFor } from '../e2e/fake-v2.mjs'

const indexURL = new URL('../../browser_credentials/static/index.html', import.meta.url)
const index = readFileSync(indexURL, 'utf8')
const entry = index.match(/<script\b[^>]*\bsrc="(\.\/assets\/[^"/]+\.js)"/)?.[1]
if (!entry) throw new Error('served static entry missing')
const bundle = readFileSync(new URL(entry, indexURL), 'utf8')
const controls = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'] as const
async function waitFor(test: () => boolean) {
  for (let i = 0; i < 100; i++) { if (test()) return; await new Promise(r => setTimeout(r, 10)) }
  throw new Error('offline generated control timed out')
}

async function generated(name: string) {
  const peer = await nativePeer()
  const scenario = structuredClone((SCENARIOS as any)[name])
  const open = { ...peer.open, ...scenario, v: 2, request_id: peer.open.request_id, sid: peer.open.sid,
    server_public_key: peer.open.server_public_key, submit_deadline_s: 60 }
  const errors: boolean[] = []
  const virtualConsole = new VirtualConsole()
  virtualConsole.on('jsdomError', () => errors.push(true))
  virtualConsole.on('error', () => errors.push(true))
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
    url: 'https://contract.invalid/owned-token/', runScripts: 'outside-only', pretendToBeVisual: true, virtualConsole,
  })
  const win = dom.window
  Object.defineProperty(win, 'crypto', { value: webcrypto })
  ;(win as any).TextEncoder = TextEncoder
  ;(win as any).TextDecoder = TextDecoder
  const counts = { open: 0, submit: 0, cancel: 0, plaintextCorrect: false, envelopeOnly: false }
  const pending: Promise<unknown>[] = []
  ;(win as any).fetch = async (url: string, opts: any) => {
    if (url === './api/open') { counts.open++; return Response.json(open) }
    if (url === './api/cancel') { counts.cancel++; return Response.json({ ok: true }) }
    if (url !== './api/submit') throw new Error('unexpected offline route')
    counts.submit++
    const body = JSON.parse(opts.body)
    counts.envelopeOnly = Object.keys(body).sort().join(',') === 'ciphertext,client_public_key,iv,sid,v'
    const task = peer.decrypt(body)
    pending.push(task)
    const pt = await task
    counts.plaintextCorrect = pt.kind === 'otp_code' && pt.code === '123456'
    return Response.json(successFor(scenario, pt.stores ?? [], pt.target_profile ?? ''))
  }
  win.eval(bundle)
  return { dom, win, counts, errors, pending }
}

describe('served static bundle ordinary controls (artifact hash determines baseline/candidate)', () => {
  it.each(controls)('renders original mode %s without a native form or script error', async name => {
    const { dom, counts, errors } = await generated(name)
    try {
      await waitFor(() => !!dom.window.document.querySelector('[data-testid=credential-form]'))
      expect(counts.open).toBe(1)
      expect(dom.window.document.querySelector('[data-testid=native-preview]')).toBeNull()
      expect(errors.length).toBe(0)
    } finally { dom.window.close() }
  })

  it('ordinary OTP control submits one real encrypted envelope and reaches delivered', async () => {
    const { dom, win, counts, errors, pending } = await generated('C')
    try {
      await waitFor(() => !!win.document.querySelector('input[name=code]'))
      const field = win.document.querySelector<HTMLInputElement>('input[name=code]')!
      const setter = Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value')!.set!
      setter.call(field, '123456') // Public fixture code, not a live authentication code.
      field.dispatchEvent(new win.Event('input', { bubbles: true }))
      field.dispatchEvent(new win.Event('change', { bubbles: true }))
      win.document.querySelector<HTMLFormElement>('form')!.dispatchEvent(new win.Event('submit', { bubbles: true, cancelable: true }))
      await waitFor(() => !!win.document.querySelector('[data-testid=done-screen]'))
      await Promise.all(pending)
      expect(counts.submit).toBe(1)
      expect(counts.plaintextCorrect).toBe(true)
      expect(counts.envelopeOnly).toBe(true)
      expect(counts.cancel).toBe(0)
      // Original shipped OTP unmounts the field before RHF reset; it does NOT clear detached nodes.
      // This baseline behavior is recorded separately, not changed or claimed as native cleanup.
      expect(field.isConnected).toBe(false)
      expect(errors.length).toBe(0)
    } finally { dom.window.close() }
  })
})
