import { describe, expect, it } from 'vitest'

import { ApiError, isOpenResponse } from './api'

describe('ApiError.openDeadlineS (the open window of a 410 expired reply, protocol 3.1)', () => {
  it('carries a positive whole number of seconds', () => {
    expect(new ApiError(410, 'expired', undefined, { open_deadline_s: 90 }).openDeadlineS).toBe(90)
  })

  it('treats anything else as absent: an older server, or another path', () => {
    for (const v of [undefined, null, 0, -5, 1.5, '90', true]) {
      expect(new ApiError(410, 'expired', undefined, { open_deadline_s: v }).openDeadlineS, String(v)).toBeUndefined()
    }
    expect(new ApiError(410, 'expired').openDeadlineS).toBeUndefined()
  })
})

describe('isOpenResponse: target.keychain.default_keychain is optional (protocol 3.1)', () => {
  const base = (keychain: Record<string, unknown> | undefined) => ({
    v: 2,
    request_id: 'r',
    kind: 'secret',
    purpose: 'p',
    label: 'l',
    requester: { type: 'agent', profile: 'default' },
    target: { profile: 'default', profiles: ['default'], stores: [], ...(keychain ? { keychain } : {}) },
    server_public_key: 'k',
    sid: 's',
    submit_deadline_s: 300,
  })
  const kc = { id: 'x', service: 'x', account: 'x', listed: true, new_item: false, label: null, used_by: null }

  it('opens an answer of an older server without the field, and with null or a name', () => {
    expect(isOpenResponse(base(kc))).toBe(true)
    expect(isOpenResponse(base({ ...kc, default_keychain: null }))).toBe(true)
    expect(isOpenResponse(base({ ...kc, default_keychain: 'other' }))).toBe(true)
    expect(isOpenResponse(base(undefined))).toBe(true)
  })

  it('refuses a default_keychain that is neither a string nor null', () => {
    for (const v of [1, true, ['login'], { name: 'login' }]) {
      expect(isOpenResponse(base({ ...kc, default_keychain: v })), JSON.stringify(v)).toBe(false)
    }
  })
})
