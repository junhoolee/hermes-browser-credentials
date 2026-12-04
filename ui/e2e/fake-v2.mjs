// Protocol 2 reply shapes for the fake servers (plan appendix A.6 and A.8), shared by the screen-test
// mock (e2e/harness.ts) and the static test server (e2e/server.mjs). Scenario bodies live in fixtures.json.

import { readFileSync } from 'node:fs'

export const SCENARIOS = JSON.parse(readFileSync(new URL('./fixtures.json', import.meta.url), 'utf8'))

const ORDER = ['env', 'hermes_vault', 'aside_vault', 'keychain']

/** One store result line (A.8) for a store that saved. */
export function savedLine(s, store, profile) {
  const t = s.target
  const row = t.stores.find((r) => r.store === store)
  if (store === 'env') {
    return { store, saved: true, replaced: row?.exists === true, error: null, env_var: t.env_var, profile }
  }
  if (store === 'hermes_vault') {
    return { store, saved: true, replaced: false, error: null, origin: t.origin, item_id: 'item_01', profile }
  }
  if (store === 'aside_vault') {
    // docs/protocol.md 3.2: the vault id and its profiles; `vault` is filled from the plaintext by successFor.
    const c = t.aside?.choices?.[0]
    return { store, saved: true, replaced: false, error: null, origin: t.origin, vault: c?.id ?? null, profiles: c?.profiles ?? [], otp_saved: null, cache_cleaned: true, residue: false }
  }
  return {
    store,
    saved: true,
    replaced: row?.exists === true,
    error: null,
    service: t.keychain?.service ?? null,
    account: t.keychain?.account ?? null,
    listed: t.keychain?.listed ?? false,
    new_item: t.keychain?.new_item ?? false,
    // docs/protocol.md 3.1: a plugin-owned item always names the profile's keychain file
    keychain_file: t.keychain?.listed ? null : `hermes-${profile}`,
    // docs/protocol.md 3.2: an allow-list item names the default keychain the server read (null when it did not)
    default_keychain: t.keychain?.listed ? (t.keychain?.default_keychain ?? null) : null,
    tmp_left: false,
    main_touched: true,
  }
}

/** The `storage` object (A.8, plan 5.3): the first saved store in env, hermes_vault, keychain order. */
export function storageFor(s, lines) {
  const first = ORDER.map((n) => lines.find((l) => l.store === n && l.saved === true)).find(Boolean)
  if (!first) return { type: 'env' }
  if (first.store === 'env') return { type: 'env', env_var: first.env_var, profile: first.profile, origin: null, item_id: null }
  if (first.store === 'hermes_vault') return { type: 'vault', profile: first.profile, origin: first.origin, item_id: first.item_id }
  if (first.store === 'aside_vault') return { type: 'aside_vault', origin: first.origin, vault: first.vault, env_var: null, item_id: null }
  return { type: 'keychain', service: first.service, account: first.account, origin: null, item_id: null }
}

/**
 * The 200 reply of api/submit for a scenario (A.8). `stores` are the names the page turned on; `lines`
 * may replace individual result lines (for a partial save).
 */
export function successFor(s, stores, profile, lines = {}, vault = null) {
  if (s.kind === 'bitwarden_unlock' || s.kind === 'aside_unlock') {
    // docs/protocol.md 3.2: the password went to the parent once; the page learns nothing about the unlock.
    const type = s.kind === 'bitwarden_unlock' ? 'bitwarden' : 'aside'
    return { ok: true, result: { status: 'delivered', storage: { type, profile: s.target.profile, origin: null, env_var: null, item_id: null }, label: s.label } }
  }
  if (s.kind === 'otp_code') {
    return { ok: true, result: { status: 'delivered', storage: { type: 'browser_page', origin: 'https://accounts.example.com' }, label: s.label } }
  }
  if (s.kind === 'keychain_password' || s.kind === 'keychain_unlock') {
    // docs/protocol.md 3.2: no store lines; storage names the keychain file and what was done.
    const action = s.kind === 'keychain_password' ? 'password_changed' : 'unlocked'
    const storage = { type: 'keychain_file', keychain_file: s.target.keychain_file.name, action, profile: s.target.profile }
    return { ok: true, result: { status: 'saved', partial: false, stores: [], storage, label: s.label } }
  }
  const out = ORDER.filter((n) => stores.includes(n)).map((n) => {
    const line = savedLine(s, n, profile)
    if (n === 'aside_vault' && vault) {
      const c = s.target.aside?.choices?.find((x) => x.id === vault)
      Object.assign(line, { vault, profiles: c?.profiles ?? [] })
    }
    return { ...line, ...(lines[n] ?? {}) }
  })
  const saved = out.filter((l) => l.saved === true).length
  return {
    ok: true,
    result: { status: 'saved', partial: saved > 0 && saved < out.length, stores: out, storage: storageFor(s, out), label: s.label },
  }
}
