// UI review of the unlock screens and the login's Aside row (9 recommendations): the copy-level fixes.
import { describe, expect, it } from 'vitest'

import { ASIDE, doneText, KIND_NAME, requestBand, UNLOCK } from './copy'
import { asideUnlockSchema, bitwardenUnlockSchema, UNLOCK_PASSWORD_TOO_LONG } from './schemas'
import type { OpenResponse, StoreResult, SubmitResult } from './types'

const AGENT = { type: 'agent', profile: 'worker' } as const
const WORK = { id: 'a1b2c3d4', profiles: ['Work', 'Personal'], account: 'user@example.invalid', sync: false, count: 1 }
const ORIGIN = 'https://admin.example.invalid'

function loginOpen(): OpenResponse {
  return {
    kind: 'login',
    label: '예시 관리자',
    requester: AGENT,
    target: {
      profile: 'worker',
      profiles: ['worker'],
      profile_editable: false,
      env_var: null,
      origin: ORIGIN,
      site: null,
      stores: [],
      aside: { choices: [WORK], selected: WORK.id, overwrite: true },
    },
  } as unknown as OpenResponse
}

const vaultRow = (o: Partial<StoreResult> = {}): StoreResult => ({
  store: 'hermes_vault',
  saved: true,
  replaced: false,
  error: null,
  origin: ORIGIN,
  profile: 'worker',
  ...o,
})

const asideRow = (o: Partial<StoreResult> = {}): StoreResult => ({
  store: 'aside_vault',
  saved: true,
  replaced: false,
  error: null,
  origin: ORIGIN,
  vault: WORK.id,
  profiles: WORK.profiles,
  otp_saved: false,
  cache_cleaned: true,
  residue: false,
  ...o,
})

const result = (rows: StoreResult[]): SubmitResult => ({
  status: 'saved',
  partial: rows.some((r) => r.saved !== true),
  stores: rows,
  storage: { type: 'vault' },
  label: '예시 관리자',
})

const lines = (rows: StoreResult[], otp = true) => doneText(loginOpen(), result(rows), 'worker', otp).lines

const OLD_KEY_LINE = '2차 인증 키도 같은 항목에 저장했습니다.'
const VAULT_KEY_LINE = '2차 인증 키도 Hermes 암호화 저장소(vault)에 저장했습니다.'
const ONE_ITEM_LINE = '아이디와 비밀번호를 한 항목으로 저장했습니다.'
const RETRY_PREFIX = '저장하지 못한 곳에만 다시 넣으려면'

describe('3: the vault choice inside the login Aside row is named 넣을 금고', () => {
  it('the row caption differs from the unlock caption, which stays Aside 금고', () => {
    expect(ASIDE.rowVaultLabel).toBe('넣을 금고')
    expect(UNLOCK.vaultLabel).toBe('Aside 금고')
  })
})

describe('5: the 2FA key line names the Hermes vault when the result has an Aside line', () => {
  it('vault saved and the Aside line present: the line names the vault', () => {
    const l = lines([vaultRow(), asideRow({ replaced: true })])
    expect(l).toContain(VAULT_KEY_LINE)
    expect(l).not.toContain(OLD_KEY_LINE)
  })

  it('vault off (only the Aside line): no 2FA key line, even when Aside put the key in', () => {
    expect(lines([asideRow({ otp_saved: false })]).join(' ')).not.toContain('2차 인증 키도')
    expect(lines([asideRow({ otp_saved: true })]).join(' ')).not.toContain('2차 인증 키도')
  })

  it('vault failed with the Aside line: no 2FA key line', () => {
    expect(lines([vaultRow({ saved: false, error: 'vault_rejected' }), asideRow()]).join(' ')).not.toContain('2차 인증 키도')
  })

  it('no Aside line: the sentence is the base one', () => {
    expect(lines([vaultRow()])).toContain(OLD_KEY_LINE)
  })
})

describe('reader test: the one-item line is left out when the result has an Aside line', () => {
  it('both saved, Aside not written, Aside unknown: no one-item line', () => {
    expect(lines([vaultRow(), asideRow()], false)).not.toContain(ONE_ITEM_LINE)
    expect(lines([vaultRow(), asideRow({ saved: false, replaced: null, error: 'exists' })], false)).not.toContain(ONE_ITEM_LINE)
    expect(lines([vaultRow(), asideRow({ saved: null, replaced: null, error: 'unknown' })], false)).not.toContain(ONE_ITEM_LINE)
  })

  it('no Aside line: the base line stays', () => {
    expect(lines([vaultRow()], false)).toContain(ONE_ITEM_LINE)
  })
})

describe('6: the common re-request line is left out when the Aside box already says what to do', () => {
  for (const error of ['exists', 'ambiguous', 'vault_locked', 'wrong_vault']) {
    it(`only the Aside vault failed with ${error}`, () => {
      const saved = error === 'wrong_vault' ? null : false
      const l = lines([vaultRow(), asideRow({ saved, replaced: null, error })])
      expect(l.join(' ')).not.toContain(RETRY_PREFIX)
    })
  }

  it('the Aside save is not known (unknown): no re-request line', () => {
    const l = lines([vaultRow(), asideRow({ saved: null, replaced: null, error: 'unknown' })])
    expect(l.join(' ')).not.toContain(RETRY_PREFIX)
  })

  it('the Aside box says no next step (busy): the re-request line stays', () => {
    const l = lines([vaultRow(), asideRow({ saved: false, replaced: null, error: 'busy' })])
    expect(l.join(' ')).toContain(RETRY_PREFIX)
  })

  it('the Hermes vault failed: the re-request line stays', () => {
    const l = lines([vaultRow({ saved: false, error: 'vault_rejected' }), asideRow({ saved: false, replaced: null, error: 'exists' })])
    expect(l.join(' ')).toContain(RETRY_PREFIX)
  })
})

describe('7: the done screen of the unlock kinds names the password, not the request label', () => {
  const delivered = (type: 'bitwarden' | 'aside'): SubmitResult => ({ status: 'delivered', storage: { type, profile: 'worker' }, label: '요청 이름표' })
  const open = (kind: OpenResponse['kind']) => ({ ...loginOpen(), kind, label: '요청 이름표' }) as OpenResponse

  it('aside_unlock: Aside 비밀번호', () => {
    expect(doneText(open('aside_unlock'), delivered('aside'), '').rows).toEqual([{ term: '전달한 항목', value: 'Aside 비밀번호' }])
  })

  it('bitwarden_unlock: Bitwarden 마스터 비밀번호', () => {
    expect(doneText(open('bitwarden_unlock'), delivered('bitwarden'), '').rows).toEqual([
      { term: '전달한 항목', value: 'Bitwarden 마스터 비밀번호' },
    ])
  })
})

describe('8: the Bitwarden band is short enough to keep the timer on its line', () => {
  it('band and kind name', () => {
    expect(requestBand('bitwarden_unlock')).toBe('Bitwarden 비밀번호 요청')
    expect(KIND_NAME.bitwarden_unlock).toBe('Bitwarden 마스터 비밀번호')
    expect(requestBand('aside_unlock')).toBe('Aside 비밀번호 입력 요청')
    expect(requestBand('keychain_unlock')).toBe('키체인 비밀번호 입력 요청')
  })
})

describe('9: the length error of the unlock password says only the length', () => {
  it('the sentence', () => {
    expect(UNLOCK_PASSWORD_TOO_LONG).toBe('비밀번호는 1,024자까지 넣을 수 있습니다.')
  })

  it('a line break is left to the server: the page does not refuse it', () => {
    expect(bitwardenUnlockSchema.safeParse({ password: 'a\nb' }).success).toBe(true)
    expect(asideUnlockSchema.safeParse({ password: 'a\nb', aside_vault: WORK.id }).success).toBe(true)
  })
})
