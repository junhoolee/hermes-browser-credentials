// @vitest-environment jsdom
// Actual new React form source + real WebCrypto; DOM image load is explicitly simulated.
// The shared existing FormActions is a presentation slot here, not a tested full-App build.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createElement as h, act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { webcrypto } from 'node:crypto'
import { nativePeer } from '../e2e/native-contract-peer'
import { imageAllowed, imgSources } from './preview-policy'
import { encryptSubmission } from '../src/lib/crypto'
import type { OpenResponse, Plaintext } from '../src/lib/types'

const modules = import.meta.glob('../src/components/NativePasswordForm.tsx')
let root: Root
let host: HTMLDivElement
let fetcher: ReturnType<typeof vi.fn>
let firstImage: HTMLImageElement | null
let onSend: ReturnType<typeof vi.fn>
let onCancel: ReturnType<typeof vi.fn>
let peer: Awaited<ReturnType<typeof nativePeer>>
let deadline: number
let Component: any
let api: typeof import('../src/lib/api')
let transport: { open: number; preview: number; submit: number; cancel: number }
const envelopes: unknown[] = []

beforeEach(async () => {
  ;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true
  vi.stubGlobal('crypto', webcrypto)
  peer = await nativePeer()
  deadline = Date.now() + 60_000
  firstImage = null
  URL.createObjectURL = vi.fn(() => 'blob:contract-preview')
  URL.revokeObjectURL = vi.fn()
  transport = { open: 0, preview: 0, submit: 0, cancel: 0 }
  const bound = structuredClone(peer.open.target.native!)
  fetcher = vi.fn(async (url: string, opts: RequestInit) => {
    if (url === './api/open') { transport.open++; return Response.json(peer.open) }
    if (url === './api/native-preview') { transport.preview++; return new Response(peer.png, { headers: { 'Content-Type': 'image/png' } }) }
    if (url === './api/cancel') { transport.cancel++; return Response.json({ ok: true }) }
    if (url !== './api/submit') throw new Error('unexpected offline route')
    transport.submit++
    const clear = await peer.decrypt(JSON.parse(String(opts.body)))
    const valid = transport.submit === 1 && clear.kind === 'macos_login_password' &&
      clear.preview_id === bound.preview_id && clear.preview_sha256 === bound.preview_sha256 && clear.human_confirmed === true &&
      Object.keys(clear).sort().join(',') === 'human_confirmed,kind,password,preview_id,preview_sha256'
    clear.password = ''
    if (!valid) return Response.json({ error_code: 'replayed' }, { status: 409 })
    return Response.json({ ok: true, result: { status: 'delivered', storage: { type: 'native_window' }, label: 'Fixture' } })
  })
  vi.stubGlobal('fetch', fetcher)
  vi.resetModules()
  api = await import('../src/lib/api')
  envelopes.length = 0
  onSend = vi.fn(async (pt: Plaintext) => {
    const envelope = await encryptSubmission(peer.open, pt)
    envelopes.push(envelope)
    await api.submitRequest(envelope)
    return true
  })
  onCancel = vi.fn(async () => { await api.cancelRequest(peer.open.sid) })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  const generated = process.env.BROWSER_CREDENTIALS_NATIVE_GENERATED
  const load = modules['../src/components/NativePasswordForm.tsx']
  Component = generated ? (await import(/* @vite-ignore */ generated)).NativePasswordForm
    : load ? (await load() as any).NativePasswordForm : () => null
})

afterEach(async () => {
  vi.restoreAllMocks()
  await act(async () => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

async function render(open: OpenResponse = peer.open) {
  await act(async () => root.render(h(Component, { open, deadline, sending: false, blocked: false, onSend, onCancel,
    // Same action callback contract consumed by the existing FormActions wrapper in CredentialForms.
    renderActions: ({ blocked, onCancel, submitLabel }: any) => h('div', null,
      h('button', { type: 'submit', disabled: blocked, 'data-testid': 'submit' }, submitLabel),
      h('button', { type: 'button', onClick: onCancel, 'data-testid': 'cancel' }, '요청 거절하기')),
  })))
  await act(async () => { await new Promise(r => setTimeout(r, 20)) })
  firstImage ??= host.querySelector('img')
}

async function imageLoaded() {
  const image = host.querySelector('img')!
  expect(!!image).toBe(true)
  Object.defineProperties(image, { complete: { value: true, configurable: true }, naturalWidth: { value: 1, configurable: true } })
  await act(async () => image.dispatchEvent(new Event('load')))
}

async function submit() {
  await act(async () => {
    host.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await onSend.mock.results.at(-1)?.value
  })
}

describe('native form actual rendered source / offline contract', () => {
  it('renders exact verified PNG bytes allowed by unchanged product CSP (policy/DOM fixture, not browser)', async () => {
    expect(imgSources).toEqual(["'self'", 'data:'])
    expect(imageAllowed('blob:https://contract.invalid/fixture')).toBe(false)
    await render()
    const src = host.querySelector('img')!.getAttribute('src')!
    expect(imageAllowed(src), `existing img-src blocks current native preview scheme ${src.split(':')[0]}`).toBe(true)
    expect(src.startsWith('data:image/png;base64,')).toBe(true)
    const displayed = Uint8Array.from(atob(src.split(',')[1]), x => x.charCodeAt(0))
    expect(Array.from(displayed)).toEqual(Array.from(peer.png))
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', displayed)), x => x.toString(16).padStart(2, '0')).join('')
    expect(digest).toBe(peer.open.target.native!.preview_sha256)
    expect(host.querySelector('input')).toBeNull() // fetched != loaded/human-reviewed
    await imageLoaded()
    expect(host.querySelector('input[type=password]')).not.toBeNull()
  })

  // Post-implementation acceptance matrix; not claimed as additional feature-slice RED evidence.
  it.each(['digest mismatch', 'missing metadata', 'HTTP expired', 'network failure', 'wrong MIME', 'non-PNG bytes'])('never collects or submits after %s', async mode => {
    if (mode === 'digest mismatch') peer.open.target.native!.preview_sha256 = '0'.repeat(64)
    if (mode === 'missing metadata') delete peer.open.target.native
    if (mode === 'HTTP expired') fetcher.mockImplementation(async () => new Response('', { status: 410 }))
    if (mode === 'network failure') fetcher.mockImplementation(async () => { throw new Error('fixture offline') })
    if (mode === 'wrong MIME') fetcher.mockImplementation(async () => new Response(peer.png, { headers: { 'Content-Type': 'text/html' } }))
    if (mode === 'non-PNG bytes') fetcher.mockImplementation(async () => new Response('not a PNG', { headers: { 'Content-Type': 'image/png' } }))
    await render()
    expect(host.querySelector('input')).toBeNull()
    await submit()
    expect(onSend.mock.calls.length).toBe(0)
    expect(URL.createObjectURL).not.toHaveBeenCalled()
    expect(host.textContent?.includes('비밀번호를 받지 않습니다')).toBe(true)
  })

  it('does not treat fetched bytes as a loaded image or allow a programmatic submit', async () => {
    await render()
    expect(!!host.querySelector('img')).toBe(true)
    await submit()
    expect(host.querySelector('input')).toBeNull()
    expect(onSend.mock.calls.length).toBe(0)
    const image = host.querySelector('img')!
    await act(async () => image.dispatchEvent(new Event('error')))
    expect(host.querySelector('input')).toBeNull()
    expect(firstImage?.hasAttribute('src')).toBe(false)
  })

  it('cancels with input and verified data URI cleanup and no submission or replay', async () => {
    await render()
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input')!
    input.value = 'public-fixture-only'
    await act(async () => host.querySelector<HTMLButtonElement>('[data-testid=cancel]')!.click())
    expect(input.value.length).toBe(0)
    expect(onCancel.mock.calls.length).toBe(1)
    expect(transport.cancel).toBe(1)
    expect(transport.submit).toBe(0)
    expect(firstImage?.hasAttribute('src')).toBe(false)
    await submit()
    expect(onSend.mock.calls.length).toBe(0)
  })

  it('clears the detached input and removes its verified image source on unmount', async () => {
    await render()
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input')!
    input.value = 'public-fixture-only'
    await act(async () => root.unmount())
    expect(input.value.length).toBe(0)
    expect(firstImage?.hasAttribute('src')).toBe(false)
    expect(onSend.mock.calls.length).toBe(0)
  })

  it('does not reuse a loaded preview across request/preview identity changes', async () => {
    await render()
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input')!
    input.value = 'public-fixture-only'
    const next = structuredClone(peer.open)
    next.request_id = 'other-request'
    next.sid = peer.open.sid.split('').reverse().join('')
    next.target.native!.preview_id = 'other-preview'
    await render(next)
    expect(input.value.length).toBe(0)
    expect(host.querySelector('input')).toBeNull()
    await submit()
    expect(onSend.mock.calls.length).toBe(0)
    expect(firstImage?.hasAttribute('src')).toBe(false)
  })

  it('does not retry after its onSend callback returns false (outer terminal handoff)', async () => {
    onSend.mockImplementation(async () => false)
    await render()
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input')!
    input.value = 'public-fixture-only'
    await submit()
    await submit()
    expect(onSend.mock.calls.length).toBe(1)
    expect(input.value.length).toBe(0)
    expect(host.querySelector('input')).toBeNull()
    expect(host.querySelector<HTMLButtonElement>('[data-testid=submit]')!.disabled).toBe(true)
  })

  it('refuses a load event for an image source other than the digest-verified data URI', async () => {
    await render()
    host.querySelector('img')!.setAttribute('src', './unverified-image.png')
    await imageLoaded()
    expect(host.querySelector('input')).toBeNull()
    await submit()
    expect(onSend.mock.calls.length).toBe(0)
  })

  it('rejects an in-place preview identity mismatch at submit instead of encrypting unseen metadata', async () => {
    onSend.mockImplementation(async () => false)
    await render()
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input')!
    input.value = 'public-fixture-only'
    peer.open.target.native!.preview_id = 'not-the-viewed-preview'
    await submit()
    expect(onSend.mock.calls.length).toBe(0)
    expect(input.value.length).toBe(0)
    expect(firstImage?.hasAttribute('src')).toBe(false)
  })

  it('the existing submit API exposes fixture replay rejection without a second form submission', async () => {
    await render()
    await imageLoaded()
    host.querySelector<HTMLInputElement>('input')!.value = 'public-fixture-only'
    await submit()
    await expect(api.submitRequest(envelopes[0] as any)).rejects.toMatchObject({ code: 'replayed', status: 409 })
    expect(transport.submit).toBe(2) // second request is the intentional fixture replay probe, never another input.
    await submit()
    expect(onSend.mock.calls.length).toBe(1)
    expect(host.querySelector('input')).toBeNull()
  })

  it('rechecks expiry at human submit even before the timer callback runs', async () => {
    await render()
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input[type=password]')!
    input.value = 'public-fixture-only'
    vi.spyOn(Date, 'now').mockReturnValue(deadline + 1)
    await submit()
    expect(onSend).not.toHaveBeenCalled()
    expect(input.value.length).toBe(0)
    expect(host.querySelector('input[type=password]')).toBeNull()
  })

  it('collects only after the verified app-labelled image loads, then encrypts once as human confirmation', async () => {
    const opened = await api.openRequest()
    expect(await api.openRequest()).toBe(opened)
    await render(opened)
    expect(host.textContent?.includes('계약 Fixture 앱')).toBe(true)
    expect(host.querySelector('input[type=password]')).toBeNull()
    expect(host.querySelector<HTMLButtonElement>('[data-testid=submit]')?.disabled).toBe(true)
    await imageLoaded()
    const input = host.querySelector<HTMLInputElement>('input[type=password]')!
    expect(!!input).toBe(true)
    const value = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(24))))
    input.value = value
    expect(host.querySelectorAll('input[type=password]').length).toBe(1)
    expect(host.querySelector('select')).toBeNull()
    expect(host.textContent?.includes('Mac 로그인 비밀번호, 저장하지 않고 이 창에 한 번 전달')).toBe(true)
    await submit()
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(input.value.length).toBe(0)
    expect(firstImage?.hasAttribute('src')).toBe(false)
    const clear = await peer.decrypt(envelopes[0] as any)
    expect(clear.password === value).toBe(true)
    expect(clear.human_confirmed).toBe(true)
    expect(clear.preview_id === peer.open.target.native!.preview_id).toBe(true)
    expect(clear.preview_sha256 === peer.open.target.native!.preview_sha256).toBe(true)
    expect(Object.keys(clear).sort()).toEqual(['human_confirmed', 'kind', 'password', 'preview_id', 'preview_sha256'])
    expect(JSON.stringify(envelopes).includes(value)).toBe(false)
    await submit()
    expect(onSend).toHaveBeenCalledTimes(1)
    expect(transport).toEqual({ open: 1, preview: 1, submit: 1, cancel: 0 })
    expect(fetcher).toHaveBeenCalledWith('./api/native-preview', expect.objectContaining({ cache: 'no-store', credentials: 'same-origin' }))
  })
})
