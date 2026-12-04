// The open reply of the two unlock kinds and of a login with the Aside vault row (docs/protocol.md 2, 3.1).
import { describe, expect, it } from 'vitest'

import { isOpenResponse } from './api'

const VAULT = { id: 'a1b2c3d4', profiles: ['Work', 'Personal'], account: 'user@example.invalid', sync: false }

const reply = (kind: string, target: Record<string, unknown> = {}) => ({
  v: 2,
  request_id: 'r',
  kind,
  purpose: 'p',
  label: 'l',
  requester: { type: 'agent', profile: 'default' },
  target: { profile: 'default', profiles: ['default'], stores: [], ...target },
  server_public_key: 'k',
  sid: 's',
  submit_deadline_s: 300,
})

const asideRow = { store: 'aside_vault', selected: false, fixed: false, available: true }

describe('isOpenResponse: the unlock kinds and the Aside field', () => {
  it('opens bitwarden_unlock', () => {
    expect(isOpenResponse(reply('bitwarden_unlock'))).toBe(true)
  })

  it('opens aside_unlock only with its vault accounts', () => {
    expect(isOpenResponse(reply('aside_unlock', { aside: { choices: [VAULT], selected: VAULT.id } }))).toBe(true)
    expect(isOpenResponse(reply('aside_unlock'))).toBe(false)
    expect(isOpenResponse(reply('aside_unlock', { aside: { choices: [], selected: null } }))).toBe(false)
    expect(isOpenResponse(reply('aside_unlock', { aside: { choices: [{ ...VAULT, id: 7 }], selected: null } }))).toBe(false)
    expect(isOpenResponse(reply('aside_unlock', { aside: { choices: [{ ...VAULT, profiles: 'Work' }], selected: null } }))).toBe(false)
  })

  it('a login with the Aside row needs the Aside field; one without either opens as before', () => {
    const aside = { choices: [{ ...VAULT, count: 0 }], selected: VAULT.id, overwrite: false }
    expect(isOpenResponse(reply('login', { stores: [asideRow], aside }))).toBe(true)
    expect(isOpenResponse(reply('login', { stores: [asideRow] }))).toBe(false)
    expect(isOpenResponse(reply('login', { stores: [] }))).toBe(true)
  })
})
