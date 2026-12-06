import { useEffect, useId } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'

import { FormActions, ProfileField, SECRET_ATTRS, TextField, useInfoToggle, type SendNote } from '@/components/form-parts'
import { FieldLegend, FieldSet } from '@/components/ui/field'
import { VaultChoice } from '@/components/VaultChoice'
import { NativePasswordForm } from '@/components/NativePasswordForm'
import { FORM, KEYCHAIN_FILE, LOGIN_EXISTS, REASON_TEXT, UNLOCK, type StoreAlert } from '@/lib/copy'
import { loginIdState } from '@/lib/overwrite'
import {
  asideUnlockSchema,
  bitwardenUnlockSchema,
  UNLOCK_PASSWORD_TOO_LONG,
  type AsideUnlockInput,
  type AsideUnlockOutput,
  type BitwardenUnlockInput,
  type BitwardenUnlockOutput,
  apiKeySchema,
  keychainPasswordSchema,
  keychainUnlockSchema,
  loginSchema,
  otpSchema,
  secretSchema,
  type ApiKeyInput,
  type ApiKeyOutput,
  type KeychainPasswordInput,
  type KeychainPasswordOutput,
  type KeychainUnlockInput,
  type KeychainUnlockOutput,
  type LoginInput,
  type LoginOutput,
  type OtpInput,
  type OtpOutput,
  type SecretInput,
  type SecretOutput,
} from '@/lib/schemas'
import type { IdentifierType, OpenResponse, Plaintext, StoreName } from '@/lib/types'
import { asidePlain, bitwardenPlain, initialVault, loginPlain } from '@/lib/unlock'
import { cn } from '@/lib/utils'

export type FormProps = {
  open: OpenResponse
  deadline: number
  sending: boolean
  formError: string | null
  /** Encrypts and submits. Resolves true when the server saved the value. */
  onSend: (pt: Plaintext) => Promise<boolean>
  onCancel: () => void
  onProfileChange: (p: string) => void
  /** Stores turned on in the storage list, in row order (A.7 `stores`). Empty for one-time codes. */
  stores: StoreName[]
  /** False when no turned-on store is kept per profile, so the profile choice would change nothing (plan 2.5). */
  showProfile: boolean
  /** Called instead of sending when every store is off. */
  onNoStores: () => void
  /** True while a saved kind is being stored (plan 5.7). */
  saving: boolean
  storeAlert: StoreAlert | null
  /** Sentences for right above the send button that the page as a whole decides (overwrite warnings). */
  notes: SendNote[]
  /** True when the page cannot send as it is. */
  blocked: boolean
  /** Goes up by one on every 422 wrong_password, so the keychain forms clear the password field and say why. */
  wrongPassword: number
  /** Goes up by one on every 400 invalid_payload of an unlock kind, so its password field says why (protocol 화면이 보여 줄 것). */
  invalidPassword: number
  /** login with the Aside row: the vault id chosen in that row ('' for none yet). */
  asideVault: string
  /** login: called instead of sending when the Aside row is on and no vault is chosen. */
  onNoVault: () => void
}

function defaultProfile(open: OpenResponse) {
  return open.target.profiles.includes(open.target.profile) ? open.target.profile : (open.target.profiles[0] ?? open.target.profile)
}

function FormFrame({ children, onSubmit }: { children: React.ReactNode; onSubmit: React.FormEventHandler }) {
  return (
    <form noValidate onSubmit={onSubmit} className="flex flex-col gap-6" aria-labelledby="form-heading" data-testid="credential-form">
      <h2 id="form-heading" className="sr-only">
        {FORM.heading}
      </h2>
      {children}
    </form>
  )
}

function Actions(p: FormProps & { extraNotes?: SendNote[]; extraBlock?: boolean; submitLabel?: string }) {
  return (
    <FormActions
      sending={p.sending}
      formError={p.formError}
      onCancel={p.onCancel}
      saving={p.saving}
      storeAlert={p.storeAlert}
      notes={[...p.notes, ...(p.extraNotes ?? [])]}
      blocked={p.blocked || !!p.extraBlock}
      submitLabel={p.submitLabel}
    />
  )
}

export function MacosLoginPasswordForm(p: FormProps) {
  return <NativePasswordForm {...p} renderActions={({ blocked, onCancel, submitLabel }) =>
    <Actions {...p} onCancel={onCancel} extraBlock={blocked} submitLabel={submitLabel} />} />
}

export function ApiKeyForm(p: FormProps) {
  const blank: ApiKeyInput = { target_profile: defaultProfile(p.open), value: '' }
  const form = useForm<ApiKeyInput, unknown, ApiKeyOutput>({ resolver: zodResolver(apiKeySchema), defaultValues: blank })
  const profile = form.watch('target_profile')
  useEffect(() => p.onProfileChange(profile), [profile]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = form.handleSubmit(async (v) => {
    if (!p.stores.length) return p.onNoStores()
    const ok = await p.onSend({ kind: 'api_key', target_profile: v.target_profile, value: v.value, stores: p.stores })
    if (ok) form.reset({ ...blank, value: '' })
  })

  return (
    <FormFrame onSubmit={submit}>
      {/* Hidden, not removed, when only the keychain is on: the choice comes back if .env is turned on again. */}
      <div hidden={!p.showProfile}>
        <ProfileField
          profiles={p.open.target.profiles}
          editable={p.open.target.profile_editable}
          fixedValue={blank.target_profile}
          reg={form.register('target_profile')}
          selected={profile}
          requesterProfile={p.open.requester.profile}
          agentRequest={p.open.requester.type === 'agent'}
        />
      </div>
      <TextField
        label={FORM.apiKeyLabel}
        help={FORM.apiKeyHelp}
        error={form.formState.errors.value?.message}
        reg={form.register('value')}
        secret
        inputProps={{ ...SECRET_ATTRS, 'aria-required': true, readOnly: p.saving }}
      />
      <Actions {...p} />
    </FormFrame>
  )
}

/** A password kept only in the Mac keychain (kind `secret`, plan 3.1): typed twice and compared here. */
export function SecretForm(p: FormProps) {
  const blank: SecretInput = { value: '', confirm: '' }
  const form = useForm<SecretInput, unknown, SecretOutput>({ resolver: zodResolver(secretSchema), defaultValues: blank })
  const errors = form.formState.errors

  const submit = form.handleSubmit(async (v) => {
    if (!p.stores.length) return p.onNoStores()
    // No profile choice on this screen: the requested profile only names the log (A.7).
    const ok = await p.onSend({ kind: 'secret', target_profile: p.open.target.profile, value: v.value, stores: p.stores })
    if (ok) form.reset(blank)
  })

  return (
    <FormFrame onSubmit={submit}>
      <TextField
        label={FORM.secretLabel}
        help={FORM.secretHelp}
        error={errors.value?.message}
        reg={form.register('value')}
        secret
        inputProps={{ ...SECRET_ATTRS, 'aria-required': true, maxLength: 1024, readOnly: p.saving }}
      />
      <TextField
        label={FORM.secretConfirmLabel}
        error={errors.confirm?.message}
        reg={form.register('confirm')}
        secret
        inputProps={{ ...SECRET_ATTRS, 'aria-required': true, maxLength: 1024, readOnly: p.saving }}
      />
      <Actions {...p} />
    </FormFrame>
  )
}

const ID_TYPES: IdentifierType[] = ['email', 'username', 'phone']
const ID_INPUT: Record<IdentifierType, React.ComponentProps<'input'>> = {
  email: { type: 'email', inputMode: 'email' },
  username: { type: 'text' },
  phone: { type: 'tel', inputMode: 'tel' },
}

export function LoginForm(p: FormProps) {
  const blank: LoginInput = {
    target_profile: defaultProfile(p.open),
    identifier_type: 'email',
    identifier: '',
    password: '',
    otp_secret: '',
  }
  const form = useForm<LoginInput, unknown, LoginOutput>({ resolver: zodResolver(loginSchema), defaultValues: blank })
  const profile = form.watch('target_profile')
  const idType = form.watch('identifier_type')
  const identifier = form.watch('identifier')
  useEffect(() => p.onProfileChange(profile), [profile]) // eslint-disable-line react-hooks/exhaustive-deps

  const errors = form.formState.errors
  const otpInfo = useInfoToggle({ label: FORM.otpSecretInfoButton, lines: FORM.otpSecretInfo, id: `${useId()}-otp-info` })

  // An id already saved for this site (protocol 3.1 existing_identifiers): overwrite it when the request allows, else
  // refuse. Those ids are Hermes vault logins, so they speak only while the Hermes vault row is on.
  const toVault = p.stores.includes('hermes_vault')
  const idState = toVault ? loginIdState(p.open, identifier ?? '', profile) : 'none'
  const idNotes: SendNote[] =
    idState === 'overwrite'
      ? [{ testId: 'login-overwrite', text: LOGIN_EXISTS.overwrite }]
      : idState === 'blocked'
        ? [{ testId: 'login-blocked', text: LOGIN_EXISTS.blocked(p.open.requester), block: true }]
        : []

  const submit = form.handleSubmit(async (v) => {
    if (!p.stores.length) return p.onNoStores()
    if (p.stores.includes('aside_vault') && !p.asideVault) return p.onNoVault()
    if (p.stores.includes('hermes_vault') && loginIdState(p.open, v.identifier, v.target_profile) === 'blocked') return
    const ok = await p.onSend(loginPlain(v, p.stores, p.asideVault))
    if (ok) form.reset(blank)
  })

  const profileField = (
    <ProfileField
      profiles={p.open.target.profiles}
      editable={p.open.target.profile_editable}
      fixedValue={blank.target_profile}
      reg={form.register('target_profile')}
      selected={profile}
      requesterProfile={p.open.requester.profile}
      agentRequest={p.open.requester.type === 'agent'}
    />
  )

  return (
    <FormFrame onSubmit={submit}>
      {/* With the Aside row: hidden, not removed, while only the Aside vault is on, which is the Mac's and not a
          profile's (protocol 3.1 scope). Without it the form is as it was. */}
      {p.open.target.aside ? <div hidden={!p.showProfile}>{profileField}</div> : profileField}

      <FieldSet className="gap-2">
        <FieldLegend className="mb-1 text-base font-semibold text-ink">{FORM.idTypeLegend}</FieldLegend>
        <div className="grid grid-cols-3 gap-0 overflow-hidden rounded-md border border-input">
          {ID_TYPES.map((t, i) => (
            <label
              key={t}
              className={cn(
                'relative flex min-h-12 cursor-pointer items-center justify-center px-2 text-sm font-medium text-ink',
                'hover:not-has-checked:bg-route-soft has-checked:bg-route has-checked:text-primary-foreground',
                'has-focus-visible:outline-3 has-focus-visible:-outline-offset-3 has-focus-visible:outline-ring',
                i > 0 && 'border-l border-input',
              )}
            >
              <input type="radio" value={t} className="sr-only" {...form.register('identifier_type')} />
              {FORM.idTypes[t]}
            </label>
          ))}
        </div>
      </FieldSet>

      <TextField
        label={FORM.idLabel[idType]}
        help={FORM.idHelp[idType]}
        error={errors.identifier?.message}
        reg={form.register('identifier')}
        inputProps={{ ...ID_INPUT[idType], autoComplete: 'off', autoCapitalize: 'none', autoCorrect: 'off', spellCheck: false, 'aria-required': true, readOnly: p.saving }}
      />

      <TextField
        label={FORM.passwordLabel}
        help={FORM.passwordHelp}
        error={errors.password?.message}
        reg={form.register('password')}
        secret
        inputProps={{ ...SECRET_ATTRS, 'aria-required': true, readOnly: p.saving }}
      />

      {/* Always shown (copy review 2026-11-28); the button next to the label says what goes in. */}
      <TextField
        label={FORM.otpSecretLabel}
        labelEnd={otpInfo.button}
        aboveInput={otpInfo.panel}
        error={errors.otp_secret?.message}
        reg={form.register('otp_secret')}
        secret
        inputProps={{ ...SECRET_ATTRS, readOnly: p.saving }}
      />

      <Actions {...p} extraNotes={idNotes} extraBlock={idState === 'blocked'} />
    </FormFrame>
  )
}

export function OtpForm(p: FormProps) {
  const blank: OtpInput = { code: '' }
  const form = useForm<OtpInput, unknown, OtpOutput>({ resolver: zodResolver(otpSchema), defaultValues: blank })
  const submit = form.handleSubmit(async (v) => {
    const ok = await p.onSend({ kind: 'otp_code', code: v.code })
    if (ok) form.reset(blank)
  })
  return (
    <FormFrame onSubmit={submit}>
      <TextField
        label={FORM.otpLabel}
        help={
          <>
            <span className="block">{FORM.otpHelp}</span>
            <span className="block">{FORM.otpHelpExpiry}</span>
          </>
        }
        error={form.formState.errors.code?.message}
        reg={form.register('code')}
        inputProps={{
          type: 'text',
          inputMode: 'numeric',
          autoComplete: 'one-time-code',
          autoCapitalize: 'none',
          autoCorrect: 'off',
          spellCheck: false,
          maxLength: 24,
          'aria-required': true,
          className: 'tracking-[0.2em]',
        }}
      />
      <FormActions sending={p.sending} formError={p.formError} onCancel={p.onCancel} />
    </FormFrame>
  )
}

/** After a 422 wrong_password: empty the password field and say why next to it (protocol 화면이 보여 줄 것). */
function useWrongPassword(n: number, clear: () => void) {
  useEffect(() => {
    if (n > 0) clear()
  }, [n]) // eslint-disable-line react-hooks/exhaustive-deps
}

const KEYCHAIN_ATTRS = { ...SECRET_ATTRS, 'aria-required': true, maxLength: 1024 } as const

/** keychain_password (protocol 8.6): the new password twice, and the current one when the keychain needs it. */
export function KeychainPasswordForm(p: FormProps) {
  const needsCurrent = p.open.target.keychain_file?.needs_current === true
  const blank: KeychainPasswordInput = { needs_current: needsCurrent, current: '', next: '', confirm: '' }
  const form = useForm<KeychainPasswordInput, unknown, KeychainPasswordOutput>({
    resolver: zodResolver(keychainPasswordSchema),
    defaultValues: blank,
  })
  const errors = form.formState.errors
  useWrongPassword(p.wrongPassword, () => {
    form.setValue('current', '')
    form.setError('current', { type: 'server', message: REASON_TEXT.wrong_password }, { shouldFocus: true })
  })

  const submit = form.handleSubmit(async (v) => {
    const ok = await p.onSend({
      kind: 'keychain_password',
      target_profile: p.open.target.profile,
      new_password: v.next,
      ...(needsCurrent ? { current_password: v.current } : {}),
    })
    if (ok) form.reset(blank)
  })

  return (
    <FormFrame onSubmit={submit}>
      {needsCurrent && (
        <TextField
          label={KEYCHAIN_FILE.currentLabel}
          error={errors.current?.message}
          reg={form.register('current')}
          secret
          inputProps={{ ...KEYCHAIN_ATTRS, readOnly: p.saving }}
        />
      )}
      <TextField
        label={KEYCHAIN_FILE.newLabel}
        help={KEYCHAIN_FILE.newHelp.map((l) => (
          <span key={l} className="block">
            {l}
          </span>
        ))}
        error={errors.next?.message}
        reg={form.register('next')}
        secret
        inputProps={{ ...KEYCHAIN_ATTRS, readOnly: p.saving }}
      />
      <TextField
        label={KEYCHAIN_FILE.confirmLabel}
        error={errors.confirm?.message}
        reg={form.register('confirm')}
        secret
        inputProps={{ ...KEYCHAIN_ATTRS, readOnly: p.saving }}
      />
      <Actions {...p} />
    </FormFrame>
  )
}

/** After a 400 invalid_payload of an unlock kind: the password field says it is too long or has a line break. */
function useInvalidPassword(n: number, mark: () => void) {
  useEffect(() => {
    if (n > 0) mark()
  }, [n]) // eslint-disable-line react-hooks/exhaustive-deps
}

/** The one password field of an unlock kind: masked, no confirmation, no letter rule, sent exactly as typed. */
const UNLOCK_ATTRS = { ...SECRET_ATTRS, 'aria-required': true } as const

/** bitwarden_unlock (protocol 2, 4): the master password, once. Nothing is stored. */
export function BitwardenUnlockForm(p: FormProps) {
  const blank: BitwardenUnlockInput = { password: '' }
  const form = useForm<BitwardenUnlockInput, unknown, BitwardenUnlockOutput>({ resolver: zodResolver(bitwardenUnlockSchema), defaultValues: blank })
  useInvalidPassword(p.invalidPassword, () =>
    form.setError('password', { type: 'server', message: UNLOCK_PASSWORD_TOO_LONG }, { shouldFocus: true }),
  )
  const submit = form.handleSubmit(async (v) => {
    const ok = await p.onSend(bitwardenPlain(v.password))
    if (ok) form.reset(blank)
  })
  return (
    <FormFrame onSubmit={submit}>
      <TextField
        label={UNLOCK.passwordLabel.bitwarden_unlock}
        help={UNLOCK.notKept.bitwarden_unlock}
        error={form.formState.errors.password?.message}
        reg={form.register('password')}
        secret
        inputProps={UNLOCK_ATTRS}
      />
      <Actions {...p} />
    </FormFrame>
  )
}

/**
 * aside_unlock (protocol 2, 4): the vault account to open and the Aside password. Two or more locked vault accounts:
 * a choice, nothing picked unless the server picked one, and no send before one is picked. One: its name only.
 */
export function AsideUnlockForm(p: FormProps) {
  const aside = p.open.target.aside
  const blank: AsideUnlockInput = { aside_vault: initialVault(aside), password: '' }
  const form = useForm<AsideUnlockInput, unknown, AsideUnlockOutput>({ resolver: zodResolver(asideUnlockSchema), defaultValues: blank })
  const vault = form.watch('aside_vault')
  const errors = form.formState.errors
  useInvalidPassword(p.invalidPassword, () =>
    form.setError('password', { type: 'server', message: UNLOCK_PASSWORD_TOO_LONG }, { shouldFocus: true }),
  )
  const submit = form.handleSubmit(async (v) => {
    const ok = await p.onSend(asidePlain(v.password, v.aside_vault))
    if (ok) form.reset(blank)
  })
  return (
    <FormFrame onSubmit={submit}>
      {/* One vault: no choice; its name is under the title (RequestSummary), as the keychain unlock names its keychain. */}
      {aside && aside.choices.length > 1 && (
        <VaultChoice
          choices={aside.choices}
          value={vault}
          error={errors.aside_vault?.message}
          variant="field"
          selectProps={{ ...form.register('aside_vault'), disabled: p.sending }}
        />
      )}
      <TextField
        label={UNLOCK.passwordLabel.aside_unlock}
        help={UNLOCK.notKept.aside_unlock}
        error={errors.password?.message}
        reg={form.register('password')}
        secret
        inputProps={UNLOCK_ATTRS}
      />
      <Actions {...p} />
    </FormFrame>
  )
}

/** keychain_unlock (protocol 8.6): the keychain password, once. */
export function KeychainUnlockForm(p: FormProps) {
  const blank: KeychainUnlockInput = { password: '' }
  const form = useForm<KeychainUnlockInput, unknown, KeychainUnlockOutput>({ resolver: zodResolver(keychainUnlockSchema), defaultValues: blank })
  useWrongPassword(p.wrongPassword, () => {
    form.setValue('password', '')
    form.setError('password', { type: 'server', message: REASON_TEXT.wrong_password }, { shouldFocus: true })
  })

  const submit = form.handleSubmit(async (v) => {
    const ok = await p.onSend({ kind: 'keychain_unlock', target_profile: p.open.target.profile, password: v.password })
    if (ok) form.reset(blank)
  })

  return (
    <FormFrame onSubmit={submit}>
      <TextField
        label={KEYCHAIN_FILE.passwordLabel}
        error={form.formState.errors.password?.message}
        reg={form.register('password')}
        secret
        inputProps={{ ...KEYCHAIN_ATTRS, readOnly: p.saving }}
      />
      <Actions {...p} />
    </FormFrame>
  )
}
