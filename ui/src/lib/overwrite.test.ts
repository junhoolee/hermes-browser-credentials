// When the page warns that a send overwrites a value, and when it refuses to send (docs/protocol.md 3.1, 6.5,
// "화면이 보여 줄 것"). The facts the open reply gives are about the requesting profile only.
import { describe, expect, it } from 'vitest'

import { A12, STORES } from './copy'
import { blockedStores, loginIdState, overwriteWarnings } from './overwrite'
import type { OpenResponse, StoreRow } from './types'

const row = (o: Partial<StoreRow>): StoreRow => ({
  store: 'env',
  selected: true,
  fixed: false,
  by: 'default',
  reason: null,
  needed: false,
  scope: 'profile',
  ident: 'EXA_API_KEY',
  available: true,
  unavailable_reason: null,
  exists: false,
  overwrite_allowed: false,
  ...o,
})

function open(rows: StoreRow[], over: Partial<OpenResponse['target']> = {}, kind: OpenResponse['kind'] = 'api_key'): OpenResponse {
  return {
    kind,
    requester: { type: 'agent', profile: 'default' },
    target: {
      profile: 'default',
      profiles: ['default', 'worker'],
      profile_editable: true,
      env_var: 'EXA_API_KEY',
      origin: 'https://admin.example.com',
      site: null,
      stores: rows,
      keychain: { id: 'exa', service: 'hermes-secure-input.exa', account: 'hermes-secure-input', listed: false, new_item: false, label: null, used_by: null, keychain_file: 'hermes-default' },
      ...over,
    },
  } as unknown as OpenResponse
}

const ON = { env: true, hermes_vault: false, aside_vault: false, bitwarden: false, keychain: true }

describe('overwriteWarnings', () => {
  const both = [
    row({ store: 'env', exists: true, overwrite_allowed: true }),
    row({ store: 'keychain', scope: 'mac', ident: 'hermes-secure-input.exa', exists: true, overwrite_allowed: true }),
  ]

  it('says 덮어씁니다 for each turned-on store that has a value and may be overwritten', () => {
    expect(overwriteWarnings(open(both), ON, 'default')).toEqual([
      { store: 'env', text: STORES.envExists },
      { store: 'keychain', text: A12.overwrite },
    ])
  })

  it('says nothing for a store that is off or has no value', () => {
    expect(overwriteWarnings(open(both), { ...ON, keychain: false }, 'default').map((w) => w.store)).toEqual(['env'])
    expect(overwriteWarnings(open([row({ exists: false })]), ON, 'default')).toEqual([])
    expect(overwriteWarnings(open([row({ exists: null })]), ON, 'default')).toEqual([])
  })

  it('says nothing for another profile than the requesting one: the server checks that one itself', () => {
    expect(overwriteWarnings(open(both), ON, 'worker')).toEqual([])
  })

  // UI re-review N1: the alert box already says the page will not write a store the send found unusable.
  it('says nothing for a store the last send answered unavailable, and keeps the other store warning', () => {
    expect(overwriteWarnings(open(both), ON, 'default', { keychain: 'keychain_acl_denied' })).toEqual([
      { store: 'env', text: STORES.envExists },
    ])
  })

  it('says nothing for a store the open reply marks unavailable', () => {
    const off = [both[0], { ...both[1], available: false, unavailable_reason: 'keychain_locked' }]
    expect(overwriteWarnings(open(off), ON, 'default').map((w) => w.store)).toEqual(['env'])
  })

  it('an allow-list item lives in the login keychain, so its warning stays whatever profile is chosen', () => {
    const listed = open([row({ store: 'keychain', scope: 'mac', exists: true, overwrite_allowed: true, fixed: true })], {
      keychain: { id: 'v', service: 'example-unlock-item', account: 'example-unlock-item', listed: true, new_item: false, label: 'x', used_by: 'y', keychain_file: null },
    })
    expect(overwriteWarnings(listed, { env: false, hermes_vault: false, aside_vault: false, bitwarden: false, keychain: false }, 'worker')).toEqual([{ store: 'keychain', text: A12.overwrite }])
  })
})

describe('blockedStores', () => {
  it('a store that has a value the request may not overwrite is blocked', () => {
    const o = open([row({ store: 'env', exists: true, overwrite_allowed: false }), row({ store: 'keychain', scope: 'mac', exists: false })])
    expect(blockedStores(o, 'default')).toEqual(['env'])
    expect(blockedStores(o, 'worker')).toEqual([])
  })
})

describe('loginIdState', () => {
  const login = (overwrite: boolean) =>
    open([row({ store: 'hermes_vault', fixed: true, exists: true })], { overwrite, existing_identifiers: ['admin@example.com', 'ops'] }, 'login')

  it('an id already saved for this site: overwrite when the request allows it, blocked when not', () => {
    expect(loginIdState(login(true), 'admin@example.com', 'default')).toBe('overwrite')
    expect(loginIdState(login(false), 'admin@example.com', 'default')).toBe('blocked')
  })

  it('compares after trimming, case sensitive, and only for the requesting profile', () => {
    expect(loginIdState(login(false), '  ops ', 'default')).toBe('blocked')
    expect(loginIdState(login(false), 'Admin@example.com', 'default')).toBe('none')
    expect(loginIdState(login(false), 'new@example.com', 'default')).toBe('none')
    expect(loginIdState(login(false), 'admin@example.com', 'worker')).toBe('none')
    expect(loginIdState(open([], {}, 'login'), 'admin@example.com', 'default')).toBe('none')
  })
})
