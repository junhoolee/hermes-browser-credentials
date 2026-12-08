// The 2026-11-28 copy review of the input page (shorter text, "덮어씁니다", "요청 거절", the 2FA key field),
// the time sentences built from the request's own deadlines, and the removed Tailscale account screen.
// Facts come from docs/protocol.md, "화면이 보여 줄 것" and 13.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

import {
  A12,
  doneText,
  END_HEADING,
  endReasonFor,
  endText,
  FORM,
  KIND_NAME,
  reasonText,
  requestBand,
  ROUTE,
  STORES,
  TIMER,
} from './copy'
import { warnAt } from './duration'
import type { OpenResponse, StoreResult, SubmitResult } from './types'

const SRC = path.resolve(import.meta.dirname, '..')
const REMOVED = JSON.parse(readFileSync(path.resolve(SRC, '../e2e/removed-copy.json'), 'utf8')) as { everywhere: string[]; done: string[] }

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = path.join(dir, n)
    if (statSync(p).isDirectory()) return sourceFiles(p)
    return /\.(ts|tsx)$/.test(n) && !/\.test\.ts$/.test(n) ? [p] : []
  })
}

const AGENT = { type: 'agent', profile: 'default' } as const
const USER = { type: 'user', profile: 'default' } as const

function apiOpen(over: Partial<OpenResponse['target']> = {}): OpenResponse {
  return {
    v: 2,
    request_id: 'r',
    kind: 'api_key',
    purpose: 'p',
    label: 'Exa API 키',
    requester: AGENT,
    target: {
      profile: 'default',
      profiles: ['default', 'worker'],
      profile_editable: true,
      env_var: 'EXA_API_KEY',
      origin: null,
      site: null,
      overwrite: true,
      stores: [],
      ...over,
    },
    server_public_key: 'k',
    sid: 's',
    submit_deadline_s: 300,
    opened_at: '2026-11-28T00:00:00+09:00',
  }
}

const envSaved = (replaced: boolean): StoreResult => ({ store: 'env', saved: true, replaced, error: null, env_var: 'EXA_API_KEY', profile: 'default' })

describe('removed sentences', () => {
  it('no source file of the page says any of them', () => {
    const hits: string[] = []
    for (const f of sourceFiles(SRC)) {
      const text = readFileSync(f, 'utf8')
      for (const s of REMOVED.everywhere) if (text.includes(s)) hits.push(`${path.relative(SRC, f)}: ${s}`)
    }
    expect(hits).toEqual([])
  })
})

describe('first screen (API key)', () => {
  it('the route keeps its three steps without the heading and the step 1 lines', () => {
    expect(ROUTE).not.toHaveProperty('heading')
    expect(ROUTE.encrypt.body).toEqual([])
    expect(ROUTE.transfer.title).toBe('Hermes 구동중인 장비로 바로 전송')
    expect(ROUTE.transfer.body).toEqual(['값은 Slack을 거치지 않습니다.'])
  })

  it('the store list asks the user to choose', () => {
    expect(STORES.choose).toBe('저장할 곳을 선택하세요.')
  })

  it('the reject button and its whole flow say 거절', () => {
    expect(FORM.cancel).toBe('요청 거절')
    expect(FORM.cancelConfirm).toBe('요청을 거절할까요? 이 링크는 다시 열 수 없습니다.')
    expect(FORM.cancelYes).toBe('요청 거절하기')
    expect(END_HEADING.cancelled).toBe('요청을 거절했습니다')
    for (const r of [AGENT, USER]) {
      const lines = endText('cancelled', r).lines.join(' ')
      expect(lines).not.toContain('취소')
      // Screen copy decisions 2026-11-30: the Slack and AI-model lines of the cancelled screen are gone.
      expect(lines).not.toContain('Slack 대화에도 거절 결과가 표시됩니다.')
      expect(lines).not.toContain('요청한 AI 모델에도 거절했다고 전달됩니다.')
    }
  })
})

describe('overwrite sentences (protocol 13, 화면이 보여 줄 것)', () => {
  it('keychain and .env say 덮어씁니다 plainly', () => {
    expect(A12.overwrite).toBe('이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.')
    expect(STORES.envExists).toBe('이 변수에는 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.')
  })

  it('a store the server would not overwrite has its own reason sentence', () => {
    expect(reasonText('would_overwrite')).toBe('이미 값이 있어 저장하지 않았습니다.')
    expect(reasonText('otp_keep_failed')).toContain('예전 2차 인증 키를 옮기지 못해 저장하지 않았습니다.')
    // Screen copy decisions 2026-11-30: words instead of the command.
    expect(reasonText('keychain_locked')).toBe(
      '키체인이 잠겨 있고 비밀번호가 바뀌어 Hermes가 스스로 열 수 없습니다. Hermes에게 키체인 잠금 해제를 요청하거나, 키체인 저장을 끄고 다시 보내세요.',
    )
  })

  it('the done screen says 덮어썼습니다 for a replaced value', () => {
    const r: SubmitResult = { status: 'saved', partial: false, stores: [envSaved(true)], storage: { type: 'env' }, label: 'Exa API 키' }
    const t = doneText(apiOpen(), r, 'default')
    expect(t.stores?.[0].statusText).toBe('덮어썼습니다.')
    expect(doneText(apiOpen(), { ...r, stores: [envSaved(false)] }, 'default').stores?.[0].statusText).toBe('저장했습니다.')
  })
})

describe('second and fifth screens (password)', () => {
  it('the value rule is one short line', () => {
    expect(FORM.secretHelp).toBe('한글과 앞뒤 공백은 쓸 수 없습니다.')
    expect(FORM).not.toHaveProperty('savingNext')
  })
})

describe('third screen (done)', () => {
  it('ends with the close line only', () => {
    const r: SubmitResult = { status: 'saved', partial: false, stores: [envSaved(false)], storage: { type: 'env' }, label: 'Exa API 키' }
    for (const req of [AGENT, USER]) {
      const t = doneText({ ...apiOpen(), requester: req }, r, 'default')
      expect(t.lines).toEqual(['이 창을 닫아도 됩니다.'])
      for (const s of [...REMOVED.everywhere, ...REMOVED.done]) expect(JSON.stringify(t)).not.toContain(s)
    }
  })

  it('a keychain save that made the profile keychain says so, with its first password', () => {
    const kc: StoreResult = {
      store: 'keychain',
      saved: true,
      replaced: false,
      error: null,
      service: 'hermes-secure-input.exa-api-key',
      account: 'hermes-secure-input',
      listed: false,
      new_item: true,
      keychain_file: 'hermes-default',
      keychain_created: true,
    }
    const t = doneText(apiOpen(), { status: 'saved', partial: false, stores: [kc], storage: { type: 'keychain' }, label: 'x' }, 'default')
    const row = t.stores?.[0]
    expect(row?.idents).toContainEqual({ term: '키체인 이름', value: 'hermes-default' })
    expect(row?.notes.join(' ')).toContain('키체인 `hermes-default`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다.')
    expect(row?.notes).toContain('이 장비를 여러 사람이 쓰면 Hermes에게 키체인 비밀번호를 바꿔 달라고 하세요.')
    expect(row?.notes.join(' ')).not.toContain('/browser-credentials')
  })
})

describe('fourth screen (site login): 2차 인증 키', () => {
  it('the field is named 2차 인증 키(선택) and its explanation says what goes in, and what does not', () => {
    expect(FORM.otpSecretLabel).toBe('2차 인증 키(선택)')
    const info = FORM.otpSecretInfo.join(' ')
    expect(info).toContain('QR 코드')
    expect(info).toContain('6자리 인증번호가 아닙니다')
    expect(info).toContain('Hermes가 6자리 번호를 직접 만들어')
    // Screen copy decisions 2026-11-30: the line about an empty field on an overwrite is gone; four lines stay.
    expect(FORM.otpSecretInfo).toHaveLength(4)
    expect(info).not.toContain('비워 두고 같은 아이디의 로그인을 덮어쓰면')
    expect(FORM.otpSecretInfoButton).toBe('2차 인증 키 설명')
  })
})

describe('time sentences use the request deadlines', () => {
  it('submit time passed: the submit window of this request', () => {
    const say = (s: number) => endText('deadline_passed', AGENT, { submitDeadlineS: s }).lines[0]
    expect(say(300)).toBe('값은 링크를 연 뒤 5분 안에 보내야 합니다.')
    expect(say(90)).toBe('값은 링크를 연 뒤 1분 30초 안에 보내야 합니다.')
    expect(say(600)).toBe('값은 링크를 연 뒤 10분 안에 보내야 합니다.')
    expect(say(60)).toBe('값은 링크를 연 뒤 60초 안에 보내야 합니다.')
  })

  it('expired: the open window from the reply, or only where to ask again', () => {
    expect(endText('expired', undefined, { openDeadlineS: 60 }).lines).toEqual(['링크는 만든 뒤 60초 안에 열어야 합니다.', '링크를 받은 Slack 대화에서 다시 요청하세요.'])
    expect(endText('expired', undefined, { openDeadlineS: 90 }).lines[0]).toBe('링크는 만든 뒤 1분 30초 안에 열어야 합니다.')
    expect(endText('expired', undefined, { openDeadlineS: 600 }).lines[0]).toBe('링크는 만든 뒤 10분 안에 열어야 합니다.')
    expect(endText('expired').lines).toEqual(['링크를 받은 Slack 대화에서 다시 요청하세요.'])
  })

  it('the time-left warning names the time it comes at', () => {
    expect(TIMER.warn(warnAt(300))).toBe('남은 시간이 60초입니다.')
    expect(TIMER.warn(warnAt(90))).toBe('남은 시간이 45초입니다.')
  })
})

describe('a 403 from api/open has no screen of its own', () => {
  it('an error code the page does not know goes to the general end screen', () => {
    expect(endReasonFor('some_unknown_code')).toBe('unusable')
  })
  it('the end screens are exactly these', () => {
    expect(Object.keys(END_HEADING).sort()).toEqual([
      'already_opened', 'already_submitted', 'cancelled', 'deadline_passed', 'expired', 'result_unknown',
      'store_failed', 'too_many_attempts', 'unreachable', 'unusable',
    ])
  })
})

describe('keychain password kinds', () => {
  it('have a name and a band', () => {
    expect(KIND_NAME.keychain_password).toBe('키체인 비밀번호')
    expect(requestBand('keychain_unlock')).toBe('키체인 비밀번호 입력 요청')
  })

  it('the done screen says what was done to which keychain', () => {
    const o = { ...apiOpen(), kind: 'keychain_password' as const }
    const r = (action: 'password_changed' | 'unlocked'): SubmitResult => ({
      status: 'saved',
      partial: false,
      stores: [],
      storage: { type: 'keychain_file', keychain_file: 'hermes-default', action, profile: 'default' },
      label: '키체인 hermes-default',
    })
    const changed = doneText(o, r('password_changed'), 'default')
    expect(changed.heading).toBe('비밀번호를 바꿨습니다')
    expect(changed.rows).toEqual([{ term: '키체인 이름', value: 'hermes-default', ident: true }])
    expect(changed.lines).toEqual(['이 창을 닫아도 됩니다.'])
    expect(doneText({ ...o, kind: 'keychain_unlock' }, r('unlocked'), 'default').heading).toBe('잠금을 풀었습니다')
  })
})
