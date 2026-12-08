// bitwarden_unlock, aside_unlock and the login's Aside vault row (docs/protocol.md 2, 3.1, 4, 화면이 보여 줄 것).
import { describe, expect, it } from 'vitest'

import { initialSelection, chosenStores } from '@/components/StoreList'
import { asideUnlockSchema, bitwardenUnlockSchema } from './schemas'
import { asidePlain, bitwardenPlain, initialVault, loginPlain, vaultLabel, vaultNeedsChoice } from './unlock'
import { STORE_NAMES, type OpenResponse, type StoreRow } from './types'

const WORK = { id: 'a1b2c3d4', profiles: ['Work', 'Personal'], account: 'user@example.invalid', sync: false }
const SOLO = { id: '0f0f0f0f', profiles: ['Solo'], account: 'solo@example.invalid', sync: true }

const row = (store: StoreRow['store'], o: Partial<StoreRow> = {}): StoreRow => ({
  store,
  selected: store === 'hermes_vault',
  fixed: false,
  by: store === 'hermes_vault' ? 'default' : null,
  reason: null,
  needed: false,
  scope: store === 'aside_vault' ? 'mac' : 'profile',
  ident: 'https://admin.example.invalid',
  available: true,
  unavailable_reason: null,
  exists: null,
  ...o,
})

function loginOpen(choices = [WORK], selected: string | null = null): OpenResponse {
  return {
    kind: 'login',
    target: {
      profile: 'worker',
      profiles: ['worker'],
      profile_editable: false,
      origin: 'https://admin.example.invalid',
      stores: [row('hermes_vault'), row('aside_vault')],
      aside: { choices: choices.map((c) => ({ ...c, count: 1 })), selected, overwrite: false },
    },
  } as unknown as OpenResponse
}

describe('types and the open reply', () => {
  it('the Aside vault and Bitwarden rows sit between Hermes vault and the keychain', () => {
    expect(STORE_NAMES).toEqual(['env', 'hermes_vault', 'aside_vault', 'bitwarden', 'keychain'])
  })

  it('a login with an Aside row starts as the server pre-selected it, and sends only the rows turned on', () => {
    const o = loginOpen()
    const sel = initialSelection(o)
    expect(sel.hermes_vault).toBe(true)
    expect(sel.aside_vault).toBe(false)
    expect(chosenStores(o, { ...sel, aside_vault: true })).toEqual(['hermes_vault', 'aside_vault'])
    expect(chosenStores(o, { ...sel, hermes_vault: false, aside_vault: true })).toEqual(['aside_vault'])
  })
})

describe('the vault choice', () => {
  it('names a vault by its profiles joined with commas, then the vault account in parentheses', () => {
    expect(vaultLabel(WORK)).toBe('Work, Personal (user@example.invalid)')
    expect(vaultLabel({ ...WORK, account: '' })).toBe('Work, Personal')
    expect(vaultLabel({ ...WORK, profiles: [] })).toBe('user@example.invalid')
  })

  it('never shows the vault id', () => {
    expect(vaultLabel(WORK)).not.toContain(WORK.id)
  })

  it('one vault: no choice, its id is sent; two: nothing picked unless the server picked one', () => {
    expect(vaultNeedsChoice({ choices: [WORK], selected: WORK.id })).toBe(false)
    expect(initialVault({ choices: [WORK], selected: WORK.id })).toBe(WORK.id)
    expect(initialVault({ choices: [WORK], selected: null })).toBe(WORK.id)
    expect(vaultNeedsChoice({ choices: [WORK, SOLO], selected: null })).toBe(true)
    expect(initialVault({ choices: [WORK, SOLO], selected: null })).toBe('')
    expect(initialVault({ choices: [WORK, SOLO], selected: SOLO.id })).toBe(SOLO.id)
    expect(initialVault(undefined)).toBe('')
  })
})

describe('form schemas', () => {
  it('bitwarden_unlock keeps the password exactly as typed, spaces at either end included', () => {
    const r = bitwardenUnlockSchema.safeParse({ password: '  pw with spaces  ' })
    expect(r.success && r.data.password).toBe('  pw with spaces  ')
  })

  it('aside_unlock keeps the password exactly as typed', () => {
    const r = asideUnlockSchema.safeParse({ password: ' x ', aside_vault: WORK.id })
    expect(r.success && r.data.password).toBe(' x ')
  })

  it('aside_unlock with two vaults cannot be sent before one is picked', () => {
    const r = asideUnlockSchema.safeParse({ password: 'pw', aside_vault: '' })
    expect(r.success).toBe(false)
    expect(r.error?.issues[0]?.path).toEqual(['aside_vault'])
    expect(r.error?.issues[0]?.message).toBe('Aside 금고를 고르세요.')
  })

  it('an empty password or one over 1,024 characters is refused with one line next to the field', () => {
    for (const schema of [bitwardenUnlockSchema, asideUnlockSchema]) {
      const empty = schema.safeParse({ password: '', aside_vault: WORK.id })
      expect(empty.success).toBe(false)
      const long = schema.safeParse({ password: 'x'.repeat(1025), aside_vault: WORK.id })
      expect(long.success).toBe(false)
      expect(long.error?.issues[0]?.message).toBe('비밀번호는 1,024자까지 넣을 수 있습니다.')
      expect(schema.safeParse({ password: 'x'.repeat(1024), aside_vault: WORK.id }).success).toBe(true)
    }
  })

  it('the password fields carry no letter rule (no ASCII, no space rule)', () => {
    expect(bitwardenUnlockSchema.safeParse({ password: '한글 비밀번호 ' }).success).toBe(true)
    expect(asideUnlockSchema.safeParse({ password: '한글 ', aside_vault: WORK.id }).success).toBe(true)
  })
})

describe('what is sent (docs/protocol.md 4)', () => {
  it('bitwarden_unlock sends kind and password only', () => {
    expect(bitwardenPlain('  pw  ')).toEqual({ kind: 'bitwarden_unlock', password: '  pw  ' })
    expect(Object.keys(bitwardenPlain('x')).sort()).toEqual(['kind', 'password'])
  })

  it('aside_unlock sends kind, password and the chosen vault id only', () => {
    expect(asidePlain(' pw ', WORK.id)).toEqual({ kind: 'aside_unlock', password: ' pw ', aside_vault: WORK.id })
    expect(Object.keys(asidePlain('x', WORK.id)).sort()).toEqual(['aside_vault', 'kind', 'password'])
  })

  const v = {
    target_profile: 'worker',
    identifier_type: 'email' as const,
    identifier: 'user@example.invalid',
    password: ' pw ',
    otp_secret: '',
  }

  it('a login sends aside_vault only when the Aside row is on', () => {
    const off = loginPlain(v, ['hermes_vault'], WORK.id)
    expect(off).not.toHaveProperty('aside_vault')
    expect(off.stores).toEqual(['hermes_vault'])
    const on = loginPlain(v, ['hermes_vault', 'aside_vault'], WORK.id)
    expect(on).toMatchObject({ stores: ['hermes_vault', 'aside_vault'], aside_vault: WORK.id, password: ' pw ' })
    const asideOnly = loginPlain(v, ['aside_vault'], SOLO.id)
    expect(asideOnly).toMatchObject({ stores: ['aside_vault'], aside_vault: SOLO.id })
  })

  it('a login without the Aside row sends the same fields as before', () => {
    expect(Object.keys(loginPlain(v, ['hermes_vault'], '')).sort()).toEqual(
      ['identifier', 'identifier_type', 'kind', 'otp_secret', 'password', 'stores', 'target_profile'],
    )
  })
})
