// Screen copy of bitwarden_unlock, aside_unlock and the login's Aside vault row (docs/protocol.md 10, 13,
// 화면이 보여 줄 것; screen copy rules: one line per fact, no command or tool name, a subject on every "not stored").
import { describe, expect, it } from 'vitest'

import { ASIDE, doneText, endText, KIND_NAME, REASON_TEXT, reasonText, requestBand, STORE_NAME, STORES, UNLOCK } from './copy'
import type { OpenResponse, StoreResult, SubmitResult } from './types'

const AGENT = { type: 'agent', profile: 'worker' } as const
const WORK = { id: 'a1b2c3d4', profiles: ['Work', 'Personal'], account: 'user@example.invalid', sync: false, count: 1 }

const ASIDE_WORDS = [
  'aside_not_found', 'no_vault_account', 'unknown_vault', 'aside_not_running', 'busy', 'vault_locked',
  'vault_state_unknown', 'exists', 'ambiguous', 'deadline', 'unknown', 'wrong_vault',
]

/** Command lines, option flags, tool and argument names of the plugin and of Hermes: none may reach the screen. */
const TOOLISH = /browser_credentials_|\/browser-credentials|browser-credentials |--[a-z]|browser_vault|overwrite=|target=|\bbw\b|\baside (repl|host)|aside_vault|`aside`/

function allNewCopy(): string {
  return JSON.stringify([UNLOCK, ASIDE, ASIDE_WORDS.map((w) => REASON_TEXT[w]), STORE_NAME.aside_vault, KIND_NAME])
}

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
      origin: 'https://admin.example.invalid',
      site: null,
      stores: [],
      aside: { choices: [WORK], selected: WORK.id, overwrite: true },
    },
  } as unknown as OpenResponse
}

const asideRow = (o: Partial<StoreResult>): StoreResult => ({
  store: 'aside_vault',
  saved: true,
  replaced: false,
  error: null,
  origin: 'https://admin.example.invalid',
  vault: WORK.id,
  profiles: WORK.profiles,
  otp_saved: null,
  cache_cleaned: true,
  residue: false,
  ...o,
})

const saved = (rows: StoreResult[]): SubmitResult => ({
  status: 'saved',
  partial: rows.some((r) => r.saved !== true),
  stores: rows,
  storage: { type: 'aside_vault' },
  label: '예시 관리자',
})

const asideDone = (o: Partial<StoreResult>, withOtp = false) => doneText(loginOpen(), saved([asideRow(o)]), 'worker', withOtp).stores![0]

describe('names and titles', () => {
  it('the two unlock kinds have a band and a title', () => {
    expect(requestBand('bitwarden_unlock')).toBe('Bitwarden 비밀번호 요청')
    expect(requestBand('aside_unlock')).toBe('Aside 비밀번호 입력 요청')
    expect(UNLOCK.title.bitwarden_unlock).toBe('Bitwarden 잠금 해제')
    expect(UNLOCK.title.aside_unlock).toBe('Aside 금고 잠금 해제')
    expect(UNLOCK.passwordLabel.bitwarden_unlock).toBe('마스터 비밀번호')
    expect(UNLOCK.passwordLabel.aside_unlock).toBe('Aside 비밀번호')
    expect(UNLOCK.vaultLabel).toBe('Aside 금고')
  })

  it('the Aside vault row is called Aside 금고, its target is the site address', () => {
    expect(STORE_NAME.aside_vault).toBe('Aside 금고')
    expect(STORES.identCaption.aside_vault).toBe('사이트 주소')
  })
})

describe('screen copy rules', () => {
  it('no command, option or tool name in any new sentence', () => {
    expect(allNewCopy()).not.toMatch(TOOLISH)
  })

  it('says who does not keep the password, never a sentence without a subject', () => {
    for (const k of ['bitwarden_unlock', 'aside_unlock'] as const) {
      expect(UNLOCK.notKept[k]).toMatch(/^Hermes는 이 비밀번호를 어디에도 적어 두지 않고 .+ 잠금 해제에만 씁니다\.$/)
    }
    expect(allNewCopy()).not.toMatch(/저장되지 않습니다|저장하지 않습니다\./)
  })

  it('the password fields carry no letter rule', () => {
    expect(JSON.stringify(UNLOCK)).not.toContain('한글')
    expect(JSON.stringify(UNLOCK)).not.toContain('공백')
  })

  it('the Aside overwrite warning says 덮어씁니다, named after its store', () => {
    expect(ASIDE.overwrite).toBe('Aside 금고: 같은 아이디의 로그인이 있으면 덮어씁니다.')
  })
})

describe('store failure words of the Aside vault (docs/protocol.md 10)', () => {
  it('every word has its own sentence', () => {
    for (const w of ASIDE_WORDS) expect(REASON_TEXT[w], w).toBeTruthy()
    expect(new Set(ASIDE_WORDS.map((w) => reasonText(w))).size).toBe(ASIDE_WORDS.length)
  })

  it('a locked vault points at Hermes for the unlock', () => {
    expect(REASON_TEXT.vault_locked).toBe('Aside 금고가 잠겨 있어 쓰지 않았습니다. Hermes에게 Aside 금고 잠금 해제를 요청하세요.')
  })

  it('the app not running reads as one line', () => {
    expect(REASON_TEXT.aside_not_running).toBe('Aside 앱이 떠 있지 않습니다.')
  })
})

describe('done screen of a login with the Aside row', () => {
  it('names the vault by its profiles and account, never by its id', () => {
    const d = asideDone({})
    expect(d.name).toBe('Aside 금고')
    expect(d.idents).toEqual([
      { term: '사이트 주소', value: 'https://admin.example.invalid' },
      { term: 'Aside 금고', value: 'Work, Personal (user@example.invalid)' },
    ])
    expect(JSON.stringify(d)).not.toContain(WORK.id)
  })

  it('saved and replaced', () => {
    expect(asideDone({}).statusText).toBe('저장했습니다.')
    expect(asideDone({ replaced: true }).statusText).toBe('같은 아이디 항목의 비밀번호를 덮어썼습니다.')
  })

  it('a 2FA key that did not go in, a cache file not removed, a value left in a session file', () => {
    expect(asideDone({ otp_saved: false }, true).notes).toContain('Aside 금고에는 2차 인증 키를 넣지 않았습니다.')
    expect(asideDone({ otp_saved: null }).notes).toEqual([])
    expect(asideDone({ cache_cleaned: false }).notes).toContain('Aside 브라우저 캐시에서 이번 저장이 남긴 파일을 지우지 못했습니다.')
    expect(asideDone({ residue: true }).notes).toContain('Aside 브라우저의 세션 파일에 이번에 넣은 값이 남아 있을 수 있습니다.')
  })

  it('not written: an existing id, two ids, a locked vault', () => {
    const exists = asideDone({ saved: false, replaced: null, error: 'exists' })
    expect(exists.status).toBe('failed')
    expect(exists.notes[0]).toBe(REASON_TEXT.exists)
    expect(asideDone({ saved: false, replaced: null, error: 'ambiguous' }).notes[0]).toBe(REASON_TEXT.ambiguous)
    expect(asideDone({ saved: false, replaced: null, error: 'vault_locked' }).notes[0]).toContain('Hermes에게 Aside 금고 잠금 해제를 요청하세요')
  })

  it('not known whether it saved: says so and where to look', () => {
    const d = asideDone({ saved: null, replaced: null, error: 'unknown' })
    expect(d.status).toBe('unknown')
    expect(d.statusText).toBe('저장했는지 확인하지 못했습니다.')
    expect(d.notes[0]).toBe('Aside 금고에서 직접 확인하세요.')
  })

  it('the 2FA line under the stores is said only when some store put the key in', () => {
    const vaultOnly = doneText(loginOpen(), saved([asideRow({ otp_saved: false })]), 'worker', true)
    expect(vaultOnly.lines.join(' ')).not.toContain('2차 인증 키도')
    const both = doneText(
      loginOpen(),
      saved([{ store: 'hermes_vault', saved: true, replaced: false, error: null, origin: 'https://admin.example.invalid', profile: 'worker' }, asideRow({ otp_saved: false })]),
      'worker',
      true,
    )
    expect(both.lines).toContain('2차 인증 키도 Hermes 암호화 저장소(vault)에 저장했습니다.')
  })
})

describe('the unlock kinds after the send', () => {
  const delivered = (type: 'bitwarden' | 'aside'): SubmitResult => ({ status: 'delivered', storage: { type, profile: 'worker' }, label: 'x' })
  const open = (kind: OpenResponse['kind']) => ({ ...loginOpen(), kind }) as OpenResponse

  it('the done screen says the password went to Hermes, not that the vault opened', () => {
    for (const [kind, type] of [['bitwarden_unlock', 'bitwarden'], ['aside_unlock', 'aside']] as const) {
      const t = doneText(open(kind), delivered(type), '')
      expect(t.heading).toBe('전달했습니다')
      expect(t.lines).toEqual(['비밀번호를 Hermes에 넘겼습니다.', '잠금 해제 결과는 Slack 대화에서 알려 드립니다.', '이 창을 닫아도 됩니다.'])
      expect(JSON.stringify(t)).not.toMatch(/풀었|열었|열렸/)
    }
  })

  it('a rejected request after a refused send says the password was not used', () => {
    expect(endText('cancelled', AGENT, { sent: true, unlock: true }).lines[0]).toBe('보낸 비밀번호는 잠금 해제에 쓰지 않았습니다.')
    expect(endText('cancelled', AGENT, { unlock: true }).lines[0]).toBe('아무 값도 보내지 않았습니다.')
  })
})
