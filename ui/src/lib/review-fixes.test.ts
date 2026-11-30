import { describe, expect, it } from 'vitest'

import { END_HEADING, endText, FORM, KEYCHAIN_FILE, NEW_LINK, NEW_LINK_AGENT, reasonText, TIMER } from './copy'
import type { Requester } from './copy'

// Card t_e5f5a534: the screen texts the UI review (t_98e46d26) asked to change.

const AGENT: Requester = { type: 'agent', profile: 'worker' }

describe('wrong password (L4): one sentence that fits both password fields', () => {
  it('names no particular field', () => {
    expect(reasonText('wrong_password')).toBe('비밀번호가 맞지 않습니다. 다시 입력해 주세요.')
  })
})

describe('an end screen before the request was opened (M2)', () => {
  it('says only where to ask for a new link', () => {
    expect(endText('unusable').lines).toEqual([NEW_LINK])
  })
  it('after the request was opened it still says the typed value is gone', () => {
    expect(endText('unusable', AGENT).lines).toEqual(['입력한 값은 지웠습니다.', NEW_LINK_AGENT])
  })
})

describe('expired without the open window (L2)', () => {
  it('does not repeat the heading', () => {
    expect(endText('expired', undefined, {}).lines).toEqual([NEW_LINK])
  })
  it('with the window it names it', () => {
    expect(endText('expired', undefined, { openDeadlineS: 90 }).lines).toEqual(['링크는 만든 뒤 1분 30초 안에 열어야 합니다.', NEW_LINK])
  })
})

describe('the spoken clock (L1) leaves out a zero unit', () => {
  it.each([
    [0, 45, '남은 시간 45초'],
    [1, 0, '남은 시간 1분'],
    [1, 30, '남은 시간 1분 30초'],
    [60, 0, '남은 시간 60분'],
    [0, 0, '남은 시간 0초'],
  ])('%i min %i s', (m, s, text) => {
    expect(TIMER.spoken(m, s)).toBe(text)
  })
})

describe('the keychain password help (M4, screen copy decisions 2026-11-30)', () => {
  it('says the new password is not kept, and no longer says going back to the profile name', () => {
    expect(KEYCHAIN_FILE.newHelp).toEqual([
      '한글과 앞뒤 공백은 쓸 수 없습니다.',
      '여기 넣는 새 비밀번호는 Hermes가 어디에도 적어 두지 않습니다. 잊으면 이 키체인에 든 값을 꺼낼 수 없습니다.',
    ])
    expect(KEYCHAIN_FILE.newHelp.join(' ')).not.toContain('비밀번호를 프로필 이름으로 되돌리면')
    expect(KEYCHAIN_FILE.newHelp.join(' ')).not.toContain('바꾼 비밀번호')
  })
})

describe('one name for the machine running Hermes (L3)', () => {
  it('connection texts', () => {
    expect(FORM.networkError).toBe('Hermes 구동중인 장비에 연결하지 못했습니다. 연결을 확인하고 다시 보내세요.')
    expect(END_HEADING.unreachable).toBe('Hermes 구동중인 장비에 연결하지 못했습니다')
  })
})

// L5 (a blocked row has no turned-off warning) is checked on the built page: e2e/review-fixes.spec.ts.
