import { describe, expect, it } from 'vitest'

import { plainText, REASON_TEXT, reasonText } from './copy'

// Security review 3: N-3 (keychain_acl_denied). R3-5 (the page said what the AI model receives for a keychain
// item) went with the 2026-11-28 copy review, which removed those sentences.

describe('N-3: keychain_acl_denied names the access list and the "allow all programs" case', () => {
  const text = REASON_TEXT.keychain_acl_denied

  it('names /usr/bin/security in code font and the allow-all case', () => {
    expect(text).toBe(
      "이 키체인 항목의 접근 허용 목록에 `/usr/bin/security`가 없어서 Hermes가 이 항목의 값을 바꾸지 않습니다. 접근 설정이 '모든 프로그램 허용'인 항목의 값도 Hermes는 바꾸지 않습니다.",
    )
    expect(reasonText('keychain_acl_denied')).toBe(text)
  })

  it('reads without backticks in plain text', () => {
    expect(plainText(text)).toContain('접근 허용 목록에 /usr/bin/security가 없어서')
  })
})
