// bitwarden_unlock, aside_unlock and the login's Aside vault row (docs/protocol.md 2, 3.1, 4).
// The plaintexts are built here, in one place, so a test can check each has exactly its protocol fields.

import type { LoginOutput } from './schemas'
import type { AsideChoice, AsideTarget, OpenResponse, Plaintext, StoreName } from './types'

/**
 * How a vault account reads on screen: its profile names joined with commas, then the vault account in parentheses
 * ("Work, Personal (user@example.invalid)"; protocol 2: profiles sharing one vault account are already one choice).
 * With no account only the names show; with no names only the account shows, without parentheses. The 8-digit id is
 * never shown.
 */
export function vaultLabel(c: Pick<AsideChoice, 'profiles' | 'account'>): string {
  const names = c.profiles.filter(Boolean).join(', ')
  if (!names) return c.account
  return c.account ? `${names} (${c.account})` : names
}

/** Two or more vault accounts: the page shows a choice. One: only its name. */
export function vaultNeedsChoice(aside: AsideTarget | undefined): boolean {
  return (aside?.choices.length ?? 0) >= 2
}

/**
 * The vault id the page starts with: the server's `selected`, else the only vault account, else none (with two or
 * more and nothing selected the user must pick one before sending).
 */
export function initialVault(aside: AsideTarget | undefined): string {
  if (!aside) return ''
  const ids = aside.choices.map((c) => c.id)
  if (aside.selected && ids.includes(aside.selected)) return aside.selected
  return ids.length === 1 ? ids[0] : ''
}

/** The choice of an id, for the done screen (the result line has the id only). */
export function choiceById(open: OpenResponse, id: string | null | undefined): AsideChoice | undefined {
  return id ? open.target.aside?.choices.find((c) => c.id === id) : undefined
}

/**
 * The Aside overwrite note (protocol 3.1 `target.aside.overwrite`, 6.5): the server lets the Aside row overwrite only
 * when the request allows it and the chosen vault account has an item for the site (`count` 1 or more).
 */
export function asideOverwriteShown(open: OpenResponse, vault: string): boolean {
  const aside = open.target.aside
  if (!aside?.overwrite) return false
  const count = choiceById(open, vault)?.count
  return typeof count === 'number' && count >= 1
}

export const bitwardenPlain = (password: string): Plaintext => ({ kind: 'bitwarden_unlock', password })

export const asidePlain = (password: string, vault: string): Plaintext => ({ kind: 'aside_unlock', password, aside_vault: vault })

/** A login's plaintext: `aside_vault` exactly when the Aside row is on (protocol 4). */
export function loginPlain(v: LoginOutput, stores: StoreName[], vault: string): Extract<Plaintext, { kind: 'login' }> {
  const pt: Extract<Plaintext, { kind: 'login' }> = {
    kind: 'login',
    target_profile: v.target_profile,
    identifier_type: v.identifier_type,
    identifier: v.identifier,
    password: v.password,
    otp_secret: v.otp_secret,
    stores,
  }
  if (stores.includes('aside_vault')) pt.aside_vault = vault
  return pt
}
