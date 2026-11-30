// Field rules of the keychain file screens and of the 2FA key field (docs/protocol.md 1.3, 1.5, 4).
import { describe, expect, it } from 'vitest'

import { keychainPasswordSchema, keychainUnlockSchema, loginSchema } from './schemas'

const base = { target_profile: 'default', identifier_type: 'email', identifier: 'admin@example.com', password: 'pw', otp_secret: '' } as const

describe('2차 인증 키 field', () => {
  it('takes an otpauth://totp address as typed (Hermes reads its secret), and a base32 key without spaces or dashes', () => {
    const url = 'otpauth://totp/Example:admin?secret=JBSWY3DPEHPK3PXP&issuer=Example'
    expect(loginSchema.safeParse({ ...base, otp_secret: `  ${url} ` }).data?.otp_secret).toBe(url)
    expect(loginSchema.safeParse({ ...base, otp_secret: 'jbsw-y3dp ehpk-3pxp' }).data?.otp_secret).toBe('JBSWY3DPEHPK3PXP')
  })

  it('refuses a counter-based otpauth://hotp address and other text', () => {
    expect(loginSchema.safeParse({ ...base, otp_secret: 'otpauth://hotp/x?secret=JBSWY3DPEHPK3PXP' }).success).toBe(false)
    expect(loginSchema.safeParse({ ...base, otp_secret: '123456!' }).success).toBe(false)
  })
})

describe('keychain password change', () => {
  const ok = { needs_current: false, current: '', next: 'new pass-1', confirm: 'new pass-1' }

  it('sends when the two new fields match and follow the keychain value rule', () => {
    expect(keychainPasswordSchema.safeParse(ok).success).toBe(true)
  })

  it('refuses two new fields that differ, with the message on the confirm field', () => {
    const r = keychainPasswordSchema.safeParse({ ...ok, confirm: 'other' })
    expect(r.success).toBe(false)
    expect(r.error?.issues.map((i) => i.path.join('.'))).toEqual(['confirm'])
  })

  it('refuses Korean letters and spaces at either end', () => {
    for (const next of ['한글비번', ' lead', 'trail ']) {
      expect(keychainPasswordSchema.safeParse({ ...ok, next, confirm: next }).success, next).toBe(false)
    }
  })

  it('asks for the current password only when the keychain needs it', () => {
    expect(keychainPasswordSchema.safeParse({ ...ok, needs_current: true }).success).toBe(false)
    expect(keychainPasswordSchema.safeParse({ ...ok, needs_current: true, current: 'old-pass' }).success).toBe(true)
  })
})

describe('keychain unlock', () => {
  it('takes one password that follows the keychain value rule', () => {
    expect(keychainUnlockSchema.safeParse({ password: 'pass-1' }).success).toBe(true)
    expect(keychainUnlockSchema.safeParse({ password: '' }).success).toBe(false)
    expect(keychainUnlockSchema.safeParse({ password: '비번' }).success).toBe(false)
  })
})
