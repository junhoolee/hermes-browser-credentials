import type { NativeTarget, OpenResponse, Plaintext } from './types'

/** The frozen TEAM.md target: no web-selected window, store, profile or URL. */
export function nativeTargetOk(value: unknown): value is NativeTarget {
  if (!value || typeof value !== 'object') return false
  const n = value as Record<string, unknown>
  return typeof n.app_name === 'string' && !!n.app_name.trim() &&
    typeof n.preview_id === 'string' && !!n.preview_id.trim() &&
    typeof n.preview_sha256 === 'string' && /^[a-f0-9]{64}$/.test(n.preview_sha256) &&
    n.preview_path === 'api/native-preview'
}

/** Only called after the request-bound image's load event and human submit. */
export function nativePlain(open: OpenResponse, password: string, confirmed: unknown): Extract<Plaintext, { kind: 'macos_login_password' }> {
  const n = open.target.native
  if (open.kind !== 'macos_login_password' || !nativeTargetOk(n) || confirmed !== true ||
    typeof password !== 'string' || !password.length || password.length > 1024 || /[\r\n\u0000]/.test(password)) {
    throw new Error('native_confirmation_invalid')
  }
  return { kind: 'macos_login_password', password, preview_id: n.preview_id, preview_sha256: n.preview_sha256, human_confirmed: true }
}
