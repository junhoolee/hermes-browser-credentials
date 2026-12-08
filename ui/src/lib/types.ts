// Shapes from protocol version 2 (docs/protocol.md 3 and 4; docs/plans/storage-targets-plan.md, appendix A.6-A.8).
// Field names must match the server exactly.

export type Kind =
  | 'api_key'
  | 'login'
  | 'otp_code'
  | 'secret'
  | 'keychain_password'
  | 'keychain_unlock'
  | 'bitwarden_unlock'
  | 'aside_unlock'
  | 'macos_login_password'
export type IdentifierType = 'email' | 'username' | 'phone'

/** Kinds that touch only the requesting profile's keychain file (protocol 8.6): no store rows, no profile choice. */
export const KEYCHAIN_FILE_KINDS = ['keychain_password', 'keychain_unlock'] as const
export type KeychainFileKind = (typeof KEYCHAIN_FILE_KINDS)[number]
export const isKeychainFileKind = (k: Kind): k is KeychainFileKind => (KEYCHAIN_FILE_KINDS as readonly string[]).includes(k)

/**
 * Kinds that hand a password to Hermes once to open a vault (protocol 2, 3.2): nothing is stored, the end state is
 * `delivered`, and there is no store row and no profile choice.
 */
export const UNLOCK_KINDS = ['bitwarden_unlock', 'aside_unlock'] as const
export type UnlockKind = (typeof UNLOCK_KINDS)[number]
export const isUnlockKind = (k: Kind): k is UnlockKind => (UNLOCK_KINDS as readonly string[]).includes(k)

/** Kinds whose value is handed over once and never stored: the page shows no saving state for them. */
export const isDeliveredKind = (k: Kind) => k === 'otp_code' || k === 'macos_login_password' || isUnlockKind(k)

/** Store names in STORE_NAMES order (A.1): the row order on screen and the order the server writes in. */
export const STORE_NAMES = ['env', 'hermes_vault', 'aside_vault', 'bitwarden', 'keychain'] as const
export type StoreName = (typeof STORE_NAMES)[number]

/** One row of target.stores in api/open (A.6). */
export type StoreRow = {
  store: StoreName
  selected: boolean
  fixed: boolean
  by: 'agent' | 'history' | 'default' | null
  reason: string | null
  needed: boolean
  scope: 'profile' | 'mac'
  ident: string | null
  available: boolean
  unavailable_reason: string | null
  exists: boolean | null
  /** True when `exists` is true and the request allows an overwrite (protocol 3.1). Only env and keychain rows. */
  overwrite_allowed?: boolean
}

/** target.keychain in api/open (A.6). Present only when target.stores has a keychain row. */
export type KeychainTarget = {
  id: string | null
  service: string | null
  account: string | null
  listed: boolean
  new_item: boolean
  label: string | null
  used_by: string | null
  /** The profile keychain file `hermes-<profile>` of a plugin-owned item; null for an allow-list item (protocol 3.1). */
  keychain_file?: string | null
  /**
   * The name of the Mac's default keychain an allow-list item is written to, e.g. `login` on a Mac whose default
   * keychain was not changed; null or missing when the server did not read it (protocol 3.1).
   */
  default_keychain?: string | null
}

/**
 * One Aside vault account of target.aside (protocol 2): the browser profiles linked to it and its account (an e-mail
 * as a rule). `id` is 8 hex digits the page sends back and never shows. `count` (login only): the vault's items for
 * this site, null when the server could not read it.
 */
export type AsideChoice = { id: string; profiles: string[]; account: string; sync: boolean; count?: number | null }

/**
 * target.aside of aside_unlock and of a login with the aside_vault row (protocol 3.1). `overwrite` (login only): the
 * request allows an overwrite and some vault account has an item for the site.
 */
export type AsideTarget = { choices: AsideChoice[]; selected: string | null; overwrite?: boolean }

/** target.keychain_file of keychain_password and keychain_unlock (protocol 3.1). */
export type KeychainFileTarget = { name: string; exists: boolean; needs_current: boolean }

export type NativeTarget = {
  app_name: string
  preview_id: string
  preview_sha256: string
  preview_path: 'api/native-preview'
}

export type OpenResponse = {
  v: 2
  request_id: string
  kind: Kind
  purpose: string
  label: string
  requester: { type: 'agent' | 'user'; profile: string }
  target: {
    profile: string
    profiles: string[]
    profile_editable: boolean
    env_var: string | null
    origin: string | null
    site: string | null
    /** Every store the kind can use, in STORE_NAMES order. Empty for otp_code and the keychain file and unlock kinds. */
    stores: StoreRow[]
    keychain?: KeychainTarget
    /** The request allows overwriting a value that was there when the link was made (protocol 3.1, 6.5). */
    overwrite?: boolean
    /** login only: ids already saved for this site in the requesting profile (protocol 3.1). */
    existing_identifiers?: string[]
    keychain_file?: KeychainFileTarget
    /** aside_unlock, and a login with the aside_vault row (protocol 3.1). */
    aside?: AsideTarget
    /** Captured pre-input PNG and app label, immutable for this request. */
    native?: NativeTarget
  }
  server_public_key: string
  sid: string
  submit_deadline_s: number
  opened_at: string
}

/** One store result line (A.8). Fields beyond the common four depend on the store. */
export type StoreResult = {
  store: StoreName
  saved: boolean | null
  replaced: boolean | null
  error: string | null
  env_var?: string
  profile?: string
  origin?: string
  item_id?: string
  service?: string
  account?: string
  listed?: boolean
  new_item?: boolean
  tmp_left?: boolean | null
  main_touched?: boolean | null
  /** Keychain: the main write ran on an item that was not there before (RC-1). */
  main_created?: boolean | null
  /** Keychain: the profile keychain file written, `hermes-<profile>`; null for an allow-list item. */
  keychain_file?: string | null
  /** Keychain: this save made the profile keychain file (its first password is the profile name). */
  keychain_created?: boolean
  /** Keychain: the default keychain's name an allow-list item was written to; null otherwise (protocol 3.2). */
  default_keychain?: string | null
  /** Aside vault (protocol 3.2): the vault id (8 hex digits, never shown) and the profiles linked to it. */
  vault?: string | null
  profiles?: string[] | null
  /** Aside vault: the 2FA key went in (true), was sent and not put in (false), was not sent (null). */
  otp_saved?: boolean | null
  /** Aside vault: the cache clean-up found nothing left (true) or could not remove every file (false). */
  cache_cleaned?: boolean | null
  /** Bitwarden (contract 6-1): the `bw sync` after the write; `failed` is not a failed save. */
  sync?: 'ok' | 'failed' | null
  /** Aside vault: a new value was found in the profile's Sessions folder (not removed). */
  residue?: boolean | null
}

export type SubmitResult = {
  status: 'saved' | 'delivered'
  /** Saved kinds only (A.8): true when at least one store saved and another did not. */
  partial?: boolean
  /** Saved kinds only (A.8): the stores turned on for this submit, in STORE_NAMES order. */
  stores?: StoreResult[]
  storage: {
    /** `bitwarden` and `aside`: the password of an unlock kind was handed over (protocol 3.2). */
    type: 'vault' | 'env' | 'keychain' | 'browser_page' | 'keychain_file' | 'aside_vault' | 'bitwarden' | 'aside' | 'native_window'
    profile?: string
    origin?: string
    env_var?: string
    item_id?: string | null
    service?: string
    account?: string
    /** keychain_password, keychain_unlock: the keychain file and what was done to it (protocol 3.2). */
    keychain_file?: string
    action?: 'password_changed' | 'unlocked'
  }
  label: string
}

export type Plaintext =
  | { kind: 'api_key'; target_profile: string; value: string; stores: StoreName[] }
  | {
      kind: 'login'
      target_profile: string
      identifier_type: IdentifierType
      identifier: string
      password: string
      otp_secret: string
      stores: StoreName[]
      /** The chosen Aside vault id, exactly when `stores` has aside_vault (protocol 4). */
      aside_vault?: string
    }
  | { kind: 'secret'; target_profile: string; value: string; stores: StoreName[] }
  | { kind: 'otp_code'; code: string }
  /** `current_password` only when the open reply said `needs_current` (protocol 4). */
  | { kind: 'keychain_password'; target_profile: string; new_password: string; current_password?: string }
  | { kind: 'keychain_unlock'; target_profile: string; password: string }
  /** Exactly these fields (protocol 4): no target_profile, no stores. */
  | { kind: 'bitwarden_unlock'; password: string }
  | { kind: 'aside_unlock'; password: string; aside_vault: string }
  | { kind: 'macos_login_password'; password: string; preview_id: string; preview_sha256: string; human_confirmed: true }

/** Error codes after which the same page may submit again (new key pair, new iv). */
export const RETRYABLE = new Set(['decrypt_failed', 'invalid_payload', 'storage_failed', 'masked_value', 'store_unavailable', 'wrong_password'])

/** One entry of the 422 store_unavailable reply (A.8). */
export type UnavailableStore = { store: StoreName; reason: string }

export type EndReason =
  | 'already_opened'
  | 'expired'
  | 'deadline_passed'
  | 'cancelled'
  | 'too_many_attempts'
  | 'already_submitted'
  | 'unusable'
  | 'unreachable'
  /** Saving started but the page cannot tell how it ended: the reply was lost, or the server said result_unknown. */
  | 'result_unknown'
  /** 422 store_failed (protocol 3.4, 6.3): every store it went to failed on the store's side; the request ended. */
  | 'store_failed'
