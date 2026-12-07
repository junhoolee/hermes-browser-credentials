import { describe, expect, it } from 'vitest'
import { isOpenResponse } from './api'

// TEAM.md wire fixture only: NOT the unmerged Python backend or authentication.
export function nativeOpen() {
  return {
    v: 2, kind: 'macos_login_password', request_id: 'offline-native-request',
    purpose: '합성 앱 창 확인', label: '오프라인 계약 fixture',
    requester: { type: 'agent', profile: 'owner1' },
    target: { profile: 'owner1', profiles: ['owner1'], profile_editable: false,
      stores: [], env_var: null, origin: null, site: null,
      native: { app_name: '계약 Fixture 앱', preview_id: 'offline-preview',
        preview_sha256: 'a'.repeat(64), preview_path: 'api/native-preview' } },
    server_public_key: '', sid: '', submit_deadline_s: 60, opened_at: 'fixture',
  }
}

describe('TEAM native open contract (offline)', () => {
  it('accepts the fixed-target native mode on the existing v2 open route', () => {
    expect(isOpenResponse(nativeOpen())).toBe(true)
  })

  it.each([
    ['missing metadata', (o: any) => { delete o.target.native }],
    ['missing image path', (o: any) => { delete o.target.native.preview_path }],
    ['external image', (o: any) => { o.target.native.preview_path = 'https://example.invalid/image' }],
    ['wrong digest', (o: any) => { o.target.native.preview_sha256 = 'wrong' }],
    ['missing preview id', (o: any) => { o.target.native.preview_id = '' }],
    ['missing app label', (o: any) => { o.target.native.app_name = ' ' }],
    ['storage injection', (o: any) => { o.target.stores = [{ store: 'env' }] }],
    ['profile chooser', (o: any) => { o.target.profile_editable = true }],
    ['expired', (o: any) => { o.submit_deadline_s = 0 }],
    ['nonfinite deadline', (o: any) => { o.submit_deadline_s = Infinity }],
  ])('refuses secret collection for %s', (_name, mutate) => {
    const o = nativeOpen()
    mutate(o)
    expect(isOpenResponse(o)).toBe(false)
  })
})
