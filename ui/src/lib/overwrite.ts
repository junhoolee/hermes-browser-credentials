// Overwrite facts of the open reply (docs/protocol.md 3.1, 6.5, "화면이 보여 줄 것").
// `exists`, `overwrite_allowed` and `existing_identifiers` describe the requesting profile. When the user picks
// another profile the page says nothing from them; the server checks that profile before writing and answers
// 422 store_unavailable (would_overwrite) if it finds a value there.

import { A12, STORES } from './copy'
import type { OpenResponse, StoreName, StoreRow } from './types'

type Selection = Record<StoreName, boolean>

/** True when the row's `exists` speaks about the profile the value goes to now. */
function existsApplies(open: OpenResponse, row: StoreRow, profile: string): boolean {
  // An allow-list keychain item is in the login keychain, the same whatever the profile.
  if (row.store === 'keychain' && open.target.keychain?.listed === true) return true
  return profile === open.target.profile
}

const isOn = (row: StoreRow, sel: Selection) => row.fixed || sel[row.store]

/**
 * One warning per turned-on store whose target has a value the request may overwrite, in row order. A store the
 * open reply marks unavailable, or the last send answered unavailable (`failed`), gets none: the page will not
 * write it, and its row and the alert box already say so (UI re-review N1).
 */
export function overwriteWarnings(
  open: OpenResponse,
  sel: Selection,
  profile: string,
  failed: Partial<Record<StoreName, string>> = {},
): { store: StoreName; text: string }[] {
  return open.target.stores
    .filter((r) => r.store !== 'hermes_vault' && isOn(r, sel) && r.exists === true && r.overwrite_allowed !== false)
    .filter((r) => r.available !== false && !failed[r.store])
    .filter((r) => existsApplies(open, r, profile))
    .filter((r) => r.store !== 'keychain' || !!(open.target.keychain?.service ?? r.ident))
    .map((r) => ({ store: r.store, text: r.store === 'env' ? STORES.envExists : A12.overwrite }))
}

/** Stores whose target has a value the request does not allow to overwrite: they cannot be turned on. */
export function blockedStores(open: OpenResponse, profile: string): StoreName[] {
  return open.target.stores
    .filter((r) => r.store !== 'hermes_vault' && r.exists === true && r.overwrite_allowed === false)
    .filter((r) => existsApplies(open, r, profile))
    .map((r) => r.store)
}

/** The typed login id against the ids already saved for the site (trimmed, case sensitive). */
export function loginIdState(open: OpenResponse, identifier: string, profile: string): 'none' | 'overwrite' | 'blocked' {
  if (profile !== open.target.profile) return 'none'
  const id = identifier.trim()
  if (!id || !(open.target.existing_identifiers ?? []).includes(id)) return 'none'
  return open.target.overwrite === true ? 'overwrite' : 'blocked'
}
