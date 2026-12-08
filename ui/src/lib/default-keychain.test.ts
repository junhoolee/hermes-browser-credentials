// An allow-list keychain item names the Mac's default keychain (docs/protocol.md 3.1 target.keychain.default_keychain)
// in the place and under the caption the plugin's own item names its keychain file: "키체인 이름".
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { StoreList } from '@/components/StoreList'
import { doneText, STORES } from './copy'
import type { KeychainTarget, OpenResponse, StoreResult, SubmitResult } from './types'

const listed = (extra: Partial<KeychainTarget> & Record<string, unknown> = {}): KeychainTarget => ({
  id: 'example-vault-password',
  service: 'example-unlock-item',
  account: 'example-unlock-item',
  listed: true,
  new_item: false,
  label: 'Example Vault 비밀번호',
  used_by: 'Example Vault 자동 잠금 해제 스크립트',
  keychain_file: null,
  ...extra,
})

const openWith = (keychain: KeychainTarget): OpenResponse => ({
  v: 2,
  request_id: 'r',
  kind: 'secret',
  purpose: 'p',
  label: 'Example Vault 비밀번호',
  requester: { type: 'agent', profile: 'default' },
  target: {
    profile: 'default',
    profiles: ['default'],
    profile_editable: false,
    env_var: null,
    origin: null,
    site: null,
    stores: [
      {
        store: 'keychain',
        selected: true,
        fixed: true,
        by: 'agent',
        reason: null,
        needed: true,
        scope: 'mac',
        ident: 'example-unlock-item',
        available: true,
        unavailable_reason: null,
        exists: true,
        overwrite_allowed: false,
      },
    ],
    keychain,
  },
  server_public_key: 'k',
  sid: 's',
  submit_deadline_s: 300,
  opened_at: '2026-11-30T00:00:00Z',
})

const inputMarkup = (open: OpenResponse) =>
  renderToStaticMarkup(
    createElement(StoreList, {
      open,
      profile: 'default',
      selection: { env: false, hermes_vault: false, aside_vault: false, bitwarden: false, keychain: true },
      onToggle: () => {},
      disabled: false,
      noneError: false,
      failed: {},
      blocked: [],
      labelledBy: 'l',
    }),
  )

const savedRow = (extra: Partial<StoreResult> & Record<string, unknown> = {}): StoreResult => ({
  store: 'keychain',
  saved: true,
  replaced: true,
  error: null,
  service: 'example-unlock-item',
  account: 'example-unlock-item',
  listed: true,
  new_item: false,
  tmp_left: false,
  main_touched: true,
  main_created: false,
  keychain_file: null,
  keychain_created: false,
  ...extra,
})

const saved = (row: StoreResult): SubmitResult => ({
  status: 'saved',
  partial: false,
  stores: [row],
  storage: { type: 'keychain', service: row.service, account: row.account },
  label: 'Example Vault 비밀번호',
})

const doneIdents = (open: OpenResponse, row: StoreResult) => doneText(open, saved(row), 'default').stores?.[0].idents ?? []

describe('input screen: the keychain name of an allow-list item', () => {
  it('shows "키체인 이름" and the default keychain name', () => {
    const html = inputMarkup(openWith(listed({ default_keychain: 'other' })))
    expect(html).toContain('data-testid="store-keychain-file"')
    expect(html).toContain(`>${STORES.keychainFileCaption}<`)
    expect(html).toMatch(/data-testid="store-keychain-file">other</)
  })

  it.each([
    ['null', { default_keychain: null }],
    ['an empty string', { default_keychain: '' }],
    ['no field (an older server)', {}],
  ])('shows no keychain name line for %s', (_what, extra) => {
    const html = inputMarkup(openWith(listed(extra)))
    expect(html).not.toContain('store-keychain-file')
    expect(html).not.toContain(`>${STORES.keychainFileCaption}<`)
  })

  it('the plugin-owned item still shows hermes-<profile>, never the default keychain', () => {
    const own = listed({ listed: false, keychain_file: 'hermes-default', default_keychain: 'other' })
    const html = inputMarkup(openWith(own))
    expect(html).toMatch(/data-testid="store-keychain-file">hermes-<wbr\/>default</)
    expect(html).not.toMatch(/>other</)
  })
})

describe('saved screen: the keychain name of an allow-list item', () => {
  const caption = STORES.keychainFileCaption

  it('names the default keychain of the result row first', () => {
    const idents = doneIdents(openWith(listed({ default_keychain: 'from-open' })), savedRow({ default_keychain: 'other' }))
    expect(idents[0]).toEqual({ term: caption, value: 'other' })
  })

  it('falls back to the open answer when the row has none', () => {
    const idents = doneIdents(openWith(listed({ default_keychain: 'other' })), savedRow({ default_keychain: null }))
    expect(idents[0]).toEqual({ term: caption, value: 'other' })
  })

  it('has no keychain name line when neither names it', () => {
    const idents = doneIdents(openWith(listed()), savedRow())
    expect(idents.map((i) => i.term)).not.toContain(caption)
  })
})
