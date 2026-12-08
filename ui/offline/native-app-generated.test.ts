// Execute the REAL npm run build App entry, NOT a component slice.
// In-memory wire-contract peer only: no ASGI/native adapter/authentication/browser.
// jsdom does not decode PNG or enforce CSP; policy check + image events are explicit fixtures.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { createHash, webcrypto } from 'node:crypto'
import { JSDOM, VirtualConsole } from 'jsdom'
import { nativePeer } from '../e2e/native-contract-peer'
import { imageAllowed, imgSources } from './preview-policy'
import { FORM } from '../src/lib/copy'

const STATIC_DIR = '../browser_credentials/static' // in a variable: see preview-policy.ts
const html = readFileSync(`${STATIC_DIR}/index.html`, 'utf8')
const entry = html.match(/<script\b[^>]*\bsrc="(\.\/assets\/[^"/]+\.js)"/)?.[1]
if (!entry) throw new Error('full App entry missing: run npm run build')
const bundle = readFileSync(`${STATIC_DIR}/${entry}`, 'utf8')

type Mode = 'delivered' | 'cleanup_unknown' | 'replayed' | 'lost_reply' | 'wrong_storage' | 'retryable_error'
type Preview = 'ok' | 'digest' | 'missing' | 'expired' | 'network' | 'mime' | 'non_png'
async function waitFor(test: () => boolean, what: string) {
  for (let i = 0; i < 150; i++) {
    if (test()) return
    await new Promise(r => setTimeout(r, 10))
  }
  throw new Error(`full built App DOM fixture timed out: ${what}`)
}
async function app(mode: Mode = 'delivered', preview: Preview = 'ok') {
  const peer = await nativePeer()
  if (preview === 'digest') peer.open.target.native!.preview_sha256 = '0'.repeat(64)
  if (preview === 'missing') delete peer.open.target.native
  const errors: boolean[] = []
  const vc = new VirtualConsole()
  vc.on('jsdomError', () => errors.push(true))
  vc.on('error', () => errors.push(true))
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
    url: 'https://contract.invalid/owned-token/', runScripts: 'outside-only', pretendToBeVisual: true, virtualConsole: vc,
  })
  const win = dom.window
  Object.defineProperty(win, 'crypto', { value: webcrypto })
  Object.assign(win, { TextEncoder, TextDecoder })
  const counts = { open: 0, preview: 0, submit: 0, cancel: 0 }
  const value = Buffer.from(webcrypto.getRandomValues(new Uint8Array(24))).toString('base64') // public synthetic, never logged
  let envelopeOnly = false
  let plainCorrect = false
  let body: unknown
  let previewSignal: AbortSignal | undefined
  ;(win as any).fetch = async (url: string, opts: RequestInit) => {
    if (url === './api/open') { counts.open++; return Response.json(peer.open) }
    if (url === './api/cancel') {
      counts.cancel++
      expect(JSON.parse(String(opts.body))).toEqual({ sid: peer.open.sid })
      return Response.json({ ok: true })
    }
    if (url === './api/native-preview') {
      counts.preview++
      expect(opts).toMatchObject({ cache: 'no-store', credentials: 'same-origin', redirect: 'error', referrerPolicy: 'no-referrer' })
      previewSignal = opts.signal ?? undefined
      if (preview === 'expired') return new Response('', { status: 410 })
      if (preview === 'network') throw new Error('synthetic unavailable')
      return new Response(preview === 'non_png' ? 'not PNG' : peer.png, {
        headers: { 'Content-Type': preview === 'mime' ? 'text/html' : 'image/png' },
      })
    }
    if (url !== './api/submit') throw new Error('unexpected fixture route')
    counts.submit++
    body = JSON.parse(String(opts.body))
    envelopeOnly = Object.keys(body as object).sort().join(',') === 'ciphertext,client_public_key,iv,sid,v' && !JSON.stringify(body).includes(value)
    const clear = await peer.decrypt(body as any)
    plainCorrect = Object.keys(clear).sort().join(',') === 'human_confirmed,kind,password,preview_id,preview_sha256' &&
      clear.kind === 'macos_login_password' && clear.password === value && clear.human_confirmed === true &&
      clear.preview_id === peer.open.target.native!.preview_id && clear.preview_sha256 === peer.open.target.native!.preview_sha256
    clear.password = ''
    if (mode === 'lost_reply') throw new Error('synthetic reply loss after accepted envelope')
    if (mode === 'cleanup_unknown') return Response.json({ error_code: 'result_unknown', native_status: 'input_cleanup_unknown', result_unknown: true }, { status: 422 })
    if (mode === 'replayed') return Response.json({ error_code: 'replayed' }, { status: 409 })
    if (mode === 'retryable_error') return Response.json({ error_code: 'wrong_password' }, { status: 422 })
    return Response.json({ ok: true, result: { status: 'delivered', storage: { type: mode === 'wrong_storage' ? 'keychain' : 'native_window' }, label: 'Fixture' } })
  }
  win.eval(bundle) // only fixed generated product bytes, not untrusted data
  const doc = win.document
  await waitFor(() => !!doc.querySelector('[data-testid=credential-form],[data-testid=end-screen]'), 'form or rejected open')
  const form = doc.querySelector('form')
  const submit = () => form?.dispatchEvent(new win.Event('submit', { bubbles: true, cancelable: true }))
  const image = async () => {
    await waitFor(() => !!doc.querySelector('img'), 'verified PNG URL')
    return doc.querySelector('img')!
  }
  const loaded = async () => {
    const img = await image()
    expect(imageAllowed(img.getAttribute('src')!)).toBe(true)
    Object.defineProperties(img, { complete: { value: true, configurable: true }, naturalWidth: { value: 1, configurable: true } })
    img.dispatchEvent(new win.Event('load'))
    await waitFor(() => !!doc.querySelector('input[type=password]'), 'password only after simulated load')
    const input = doc.querySelector<HTMLInputElement>('input[type=password]')!
    input.value = value
    return { img, input }
  }
  const noSecretDOM = () => {
    expect(doc.querySelector('input[type=password]')).toBeNull()
    expect(doc.documentElement.outerHTML.includes(value)).toBe(false)
    expect(win.localStorage.length).toBe(0)
    expect(win.sessionStorage.length).toBe(0)
  }
  return { dom, win, doc, peer, counts, errors, form, submit, image, loaded, noSecretDOM,
    transport: () => ({ envelopeOnly, plainCorrect, body, aborted: previewSignal?.aborted }) }
}

describe('REAL full built App native path / offline DOM + wire-contract fixture', () => {
  it('verifies exact displayed PNG/digest under unchanged CSP, then sends once and announces delivery, not auth', async () => {
    const a = await app()
    try {
      const img = await a.image()
      expect(imgSources).toEqual(["'self'", 'data:'])
      const src = img.getAttribute('src')!
      expect(src.startsWith('data:image/png;base64,')).toBe(true)
      const bytes = Buffer.from(src.split(',')[1], 'base64')
      expect(bytes.equals(Buffer.from(a.peer.png))).toBe(true)
      expect(createHash('sha256').update(bytes).digest('hex')).toBe(a.peer.open.target.native!.preview_sha256)
      expect(a.doc.body.textContent).toContain('계약 Fixture 앱')
      expect(a.doc.body.textContent).toContain('Mac 로그인 비밀번호, 저장하지 않고 이 창에 한 번 전달')
      expect(a.doc.querySelector('input')).toBeNull()
      expect(a.doc.querySelector('select,[data-testid=store-list]')).toBeNull()
      a.submit()
      expect(a.counts.submit).toBe(0)
      const { input } = await a.loaded()
      a.submit()
      a.submit()
      await waitFor(() => !!a.doc.querySelector('[data-testid=done-screen]'), 'native delivered')
      expect(a.counts).toEqual({ open: 1, preview: 1, submit: 1, cancel: 0 })
      expect(a.transport()).toMatchObject({ envelopeOnly: true, plainCorrect: true, aborted: true })
      expect(input.value.length).toBe(0)
      expect(img.hasAttribute('src')).toBe(false)
      a.noSecretDOM()
      expect(a.doc.querySelector('h1')!.textContent).toBe('전달했습니다')
      expect(a.doc.querySelector('[data-testid=done-screen]')!.textContent).toContain('인증 성공이나 잠금 해제를 확인한 결과는 아닙니다.')
      expect(a.doc.querySelector('[data-testid=live]')!.textContent).toBe(a.doc.querySelector('h1')!.textContent)
      a.submit()
      await new Promise(r => setTimeout(r, 30))
      expect(a.counts.submit).toBe(1)
      expect(a.errors).toEqual([])
    } finally { a.dom.window.close() }
  })

  it.each<Mode>(['cleanup_unknown', 'replayed', 'lost_reply', 'wrong_storage', 'retryable_error'])('ends %s as terminal unknown, no no-input claim or automatic retry', async mode => {
    const a = await app(mode)
    try {
      const { input, img } = await a.loaded()
      a.submit()
      await waitFor(() => !!a.doc.querySelector('[data-testid=end-screen]'), 'terminal native unknown')
      const end = a.doc.querySelector('[data-testid=end-screen]')!
      expect(end.getAttribute('data-reason')).toBe('result_unknown')
      expect(end.textContent).toContain('입력이 이미 이루어졌을 수 있습니다')
      expect(end.textContent).toContain('입력 칸 정리는 확인되지 않았습니다')
      expect(end.textContent).toContain('자동 재시도하지 마세요')
      expect(end.textContent).not.toMatch(/아무 값도 보내지|보내지 않았|입력하지 않았|다시 보낼 수/)
      expect(a.doc.querySelector('[data-testid=live]')!.textContent).toBe('입력 결과를 확인하지 못했습니다')
      expect(input.value.length).toBe(0)
      expect(img.hasAttribute('src')).toBe(false)
      a.noSecretDOM()
      a.submit()
      await new Promise(r => setTimeout(r, 30))
      expect(a.counts).toEqual({ open: 1, preview: 1, submit: 1, cancel: 0 })
      expect(a.transport()).toMatchObject({ envelopeOnly: true, plainCorrect: true, aborted: true })
      expect(a.errors).toEqual([])
    } finally { a.dom.window.close() }
  })

  it('preserves the existing reject confirmation and cancels without a submit; removes password and image', async () => {
    const a = await app()
    try {
      const { input, img } = await a.loaded()
      const button = (text: string) => Array.from(a.doc.querySelectorAll('button')).find(b => b.textContent === text)!
      button(FORM.cancel).click()
      await waitFor(() => !!button(FORM.cancelYes), 'original reject confirmation')
      expect(a.counts.cancel).toBe(0)
      button(FORM.cancelNo).click()
      await waitFor(() => !!button(FORM.cancel), 'return from reject confirmation')
      expect(a.doc.querySelector('input[type=password]')).toBe(input)
      button(FORM.cancel).click()
      await waitFor(() => !!button(FORM.cancelYes), 'confirm reject')
      button(FORM.cancelYes).click()
      await waitFor(() => !!a.doc.querySelector('[data-testid=end-screen]'), 'cancelled')
      expect(a.doc.querySelector('[data-testid=end-screen]')!.getAttribute('data-reason')).toBe('cancelled')
      expect(a.counts).toEqual({ open: 1, preview: 1, submit: 0, cancel: 1 })
      expect(input.value.length).toBe(0)
      expect(img.hasAttribute('src')).toBe(false)
      a.noSecretDOM()
      a.submit()
      expect(a.counts.submit).toBe(0)
      expect(a.errors).toEqual([])
    } finally { a.dom.window.close() }
  })

  it.each<Preview>(['digest', 'missing', 'expired', 'network', 'mime', 'non_png'])('never collects a password or submits for preview %s', async preview => {
    const a = await app('delivered', preview)
    try {
      if (preview === 'missing') {
        // api.openRequest rejects missing native metadata before App can render any form.
        expect(a.doc.querySelector('[data-testid=end-screen]')!.getAttribute('data-reason')).toBe('unusable')
        expect(a.doc.querySelector('form')).toBeNull()
      } else await waitFor(() => a.doc.body.textContent!.includes('비밀번호를 받지 않습니다'), 'preview refused')
      a.noSecretDOM()
      expect(a.doc.querySelector('img')).toBeNull()
      a.submit()
      expect(a.counts.submit).toBe(0)
      expect(a.counts.preview).toBe(preview === 'missing' ? 0 : 1)
      expect(a.errors).toEqual([])
    } finally { a.dom.window.close() }
  })

  it.each(['source', 'incomplete', 'zero_width', 'expired'])('revalidates %s at human submit and cleans without encrypting', async failure => {
    const a = await app()
    try {
      const { input, img } = await a.loaded()
      if (failure === 'source') img.setAttribute('src', 'data:image/png;base64,dW52ZXJpZmllZA==')
      if (failure === 'incomplete') Object.defineProperty(img, 'complete', { value: false, configurable: true })
      if (failure === 'zero_width') Object.defineProperty(img, 'naturalWidth', { value: 0, configurable: true })
      if (failure === 'expired') a.win.Date.now = () => Date.now() + 61_000
      a.submit()
      await waitFor(() => !a.doc.querySelector('input[type=password]'), 'revalidation refusal')
      expect(a.counts.submit).toBe(0)
      expect(input.value.length).toBe(0)
      expect(img.hasAttribute('src')).toBe(false)
      a.noSecretDOM()
      expect(a.errors).toEqual([])
    } finally { a.dom.window.close() }
  })

  it('handles image decoding failure without accepting a synthetic load or retrying a fetch', async () => {
    const a = await app()
    try {
      const img = await a.image()
      img.dispatchEvent(new a.win.Event('error'))
      await waitFor(() => a.doc.body.textContent!.includes('비밀번호를 받지 않습니다'), 'image error')
      img.dispatchEvent(new a.win.Event('load'))
      a.submit()
      a.noSecretDOM()
      expect(a.counts).toEqual({ open: 1, preview: 1, submit: 0, cancel: 0 })
      expect(img.hasAttribute('src')).toBe(false)
      expect(a.errors).toEqual([])
    } finally { a.dom.window.close() }
  })
})
