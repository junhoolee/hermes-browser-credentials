import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { NATIVE } from '@/lib/copy'
import { nativePlain, nativeTargetOk } from '@/lib/native'
import type { OpenResponse, Plaintext } from '@/lib/types'

export type NativeActions = { blocked: boolean; onCancel: () => void; submitLabel: string }

type Props = {
  open: OpenResponse
  deadline: number
  sending: boolean
  blocked: boolean
  onSend: (pt: Plaintext) => Promise<boolean>
  onCancel: () => void
  /** The existing FormActions, provided by CredentialForms: no separate approval screen. */
  renderActions: (state: NativeActions) => ReactNode
}

/** Native mode of the existing credential form. No secret React state or storage. */
export function NativePasswordForm(p: Props) {
  const n = p.open.target.native
  const identity = () => JSON.stringify([p.open.request_id, p.open.sid, p.open.kind, p.open.target.native,
    p.open.target.profile_editable, p.open.target.stores, p.deadline])
  const key = identity()
  const [preview, setPreview] = useState<{ key: string; url: string } | null>(null)
  const [loaded, setLoaded] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempted, setAttempted] = useState(false)
  const [error, setError] = useState(false)
  const input = useRef<HTMLInputElement | null>(null)
  const image = useRef<HTMLImageElement | null>(null)
  const abort = useRef<AbortController | null>(null)
  const used = useRef(false)

  const release = useCallback(() => {
    if (input.current) input.current.value = ''
    abort.current?.abort()
    image.current?.removeAttribute('src')
    setPreview(null)
    setLoaded(null)
  }, [])

  const inputRef = useCallback((node: HTMLInputElement | null) => {
    if (input.current && input.current !== node) input.current.value = ''
    input.current = node
  }, [])

  const imageRef = useCallback((node: HTMLImageElement | null) => {
    if (image.current && image.current !== node) image.current.removeAttribute('src')
    image.current = node
  }, [])

  useEffect(() => {
    let live = true
    const controller = new AbortController()
    abort.current = controller
    setLoaded(null)
    setFailed(false)
    if (used.current || !nativeTargetOk(n) || p.open.kind !== 'macos_login_password' ||
      p.open.target.profile_editable !== false || p.open.target.stores.length !== 0 ||
      !Number.isFinite(p.deadline) || Date.now() >= p.deadline) {
      setFailed(true)
      return () => { live = false; controller.abort() }
    }
    const timer = window.setTimeout(() => {
      if (!live) return
      release()
      setFailed(true)
    }, p.deadline - Date.now())
    void (async () => {
      try {
        const response = await fetch(`./${n.preview_path}`, { method: 'GET', cache: 'no-store',
          credentials: 'same-origin', referrerPolicy: 'no-referrer', redirect: 'error', signal: controller.signal })
        if (!response.ok || response.headers.get('Content-Type')?.split(';')[0].trim() !== 'image/png') throw new Error('preview')
        const bytes = new Uint8Array(await response.arrayBuffer())
        const signature = [137, 80, 78, 71, 13, 10, 26, 10]
        if (!signature.every((b, i) => bytes[i] === b)) throw new Error('preview')
        const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('')
        if (digest !== n.preview_sha256) throw new Error('preview')
        if (!live || controller.signal.aborted || Date.now() >= p.deadline || used.current) return
        if (identity() !== key) throw new Error('preview')
        // Preserve existing img-src 'self' data:. Encode the exact digest-verified bytes, not a refetch.
        let binary = ''
        for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
        const url = `data:image/png;base64,${btoa(binary)}`
        setPreview({ key, url })
      } catch {
        if (live && !controller.signal.aborted) {
          release()
          setFailed(true)
        }
      }
    })()
    return () => {
      live = false
      controller.abort()
      window.clearTimeout(timer)
      if (input.current) input.current.value = ''
      image.current?.removeAttribute('src')
    }
  }, [key, release]) // key contains all request/preview identity and deadline fields

  const ready = !failed && !attempted && !p.sending && !p.blocked && preview?.key === key && loaded === key && Date.now() < p.deadline
  const cancel = () => {
    if (used.current || p.sending) return
    used.current = true
    setAttempted(true)
    release()
    p.onCancel()
  }

  return (
    <form noValidate className="flex flex-col gap-6" aria-labelledby="form-heading" data-testid="credential-form"
      onSubmit={async e => {
        e.preventDefault()
        if (Date.now() >= p.deadline || identity() !== key) { release(); setFailed(true); return }
        if (!ready || used.current) return
        if (!image.current?.complete || !image.current.naturalWidth || image.current.getAttribute('src') !== preview?.url) {
          release(); setFailed(true); return
        }
        let pt: Extract<Plaintext, { kind: 'macos_login_password' }>
        try { pt = nativePlain(p.open, input.current?.value ?? '', true) }
        catch { setError(true); return }
        used.current = true
        setAttempted(true)
        release()
        try { await p.onSend(pt) }
        finally { pt.password = '' }
      }}>
      <h2 id="form-heading" className="text-xl font-semibold text-ink">{NATIVE.title}</h2>
      <figure className="flex flex-col gap-3" data-testid="native-preview">
        <figcaption className="text-base font-semibold text-ink">{NATIVE.appLabel}: <span translate="no">{n?.app_name}</span></figcaption>
        <p className="text-sm text-ink">{NATIVE.review}</p>
        {preview?.key === key && <img ref={imageRef} src={preview.url} alt={`${n?.app_name ?? ''} ${NATIVE.imageAlt}`}
          className="h-auto max-w-full rounded-md border border-line" referrerPolicy="no-referrer"
          onLoad={e => {
            if (image.current !== e.currentTarget) return
            if (e.currentTarget.getAttribute('src') !== preview.url) { release(); setFailed(true); return }
            if (!used.current && e.currentTarget.complete && e.currentTarget.naturalWidth > 0 &&
              preview.key === key && identity() === key && Date.now() < p.deadline) setLoaded(key)
          }}
          onError={() => { release(); setFailed(true) }} />}
        {!loaded && !failed && !attempted && <p role="status" className="text-sm text-ink-muted">{NATIVE.loading}</p>}
        {failed && <p role="alert" className="text-sm text-seal">{NATIVE.previewFailed}</p>}
      </figure>
      <p className="text-sm text-ink">{NATIVE.notStored}</p>
      {ready && <label className="flex flex-col gap-2 text-base font-semibold text-ink">
        {NATIVE.passwordLabel}
        <input ref={inputRef} type="password" name="password" autoComplete="off" autoCapitalize="none"
          autoCorrect="off" spellCheck={false} maxLength={1024} aria-required="true" aria-describedby="native-confirmation"
          className="h-12 rounded-md border border-input bg-sheet px-3 text-base" />
      </label>}
      {error && <p role="alert" className="text-sm text-seal">{NATIVE.passwordInvalid}</p>}
      <p id="native-confirmation" className="text-sm font-medium text-ink">{NATIVE.confirmation}</p>
      {p.renderActions({ blocked: !ready, onCancel: cancel, submitLabel: NATIVE.submit })}
    </form>
  )
}
