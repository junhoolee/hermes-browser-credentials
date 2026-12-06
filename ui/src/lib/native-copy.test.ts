import { describe, expect, it } from 'vitest'
import { doneText, endText, requestBand } from './copy'
import { isDeliveredKind, type OpenResponse, type SubmitResult } from './types'
import { nativePeer } from '../../e2e/native-contract-peer'

describe('native truthful outcomes, existing copy route', () => {
  it('uses delivered/non-storage mode and names Mac login password in the band', () => {
    expect(isDeliveredKind('macos_login_password')).toBe(true)
    expect(requestBand('macos_login_password')).toContain('Mac 로그인 비밀번호')
  })

  it('labels delivery to the captured app without claiming authentication', async () => {
    const { open } = await nativePeer()
    const text = doneText(open as OpenResponse, { status: 'delivered', storage: { type: 'native_window' }, label: 'Fixture' } as SubmitResult, '')
    expect(text.heading).toBe('전달했습니다')
    expect(text.rows.some(r => r.value === open.target.native!.app_name)).toBe(true)
    expect(text.lines.some(s => s.includes('인증 성공') && s.includes('아닙니다'))).toBe(true)
    expect(text.lines.join(' ')).not.toContain('코드')
    expect(text.lines.join(' ')).not.toContain('곧바로 로그인')
  })

  it('renders cleanup-unconfirmed possible input as terminal unknown, never no-input or retry advice', () => {
    const text = endText('result_unknown', { type: 'agent', profile: 'owner1' }, { native: true } as any)
    expect(text.heading).toContain('입력 결과')
    expect(text.lines.join(' ')).toContain('입력이 이미 이루어졌을 수 있습니다')
    expect(text.lines.join(' ')).toContain('정리는 확인되지 않았습니다')
    expect(text.lines.join(' ')).toContain('다시 보내거나 자동 재시도하지 마세요')
    expect(text.lines.join(' ')).not.toContain('입력하지 않았습니다')
    expect(text.lines.join(' ')).not.toContain('다시 요청')
  })
})
