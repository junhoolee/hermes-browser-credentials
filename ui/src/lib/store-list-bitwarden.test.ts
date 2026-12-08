// The login page's Bitwarden row (contract 6-1 card 3): the same row part as the Aside vault row (StoreList), its
// name `Bitwarden`, its one description line, the on/off switch and no vault choice. Names and values are fake.
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { RequestSummary } from '@/components/RequestSummary'
import { chosenStores, initialSelection, type StoreSelection } from '@/components/StoreList'
import { STORE_NAME, STORES } from './copy'
import { STORE_NAMES, type OpenResponse, type StoreRow } from './types'

const ORIGIN = 'https://login.example.invalid'

const row = (store: 'hermes_vault' | 'bitwarden', o: Partial<StoreRow> = {}): StoreRow => ({
  store,
  selected: false,
  fixed: false,
  by: null,
  reason: null,
  needed: false,
  scope: store === 'bitwarden' ? 'mac' : 'profile',
  ident: ORIGIN,
  available: true,
  unavailable_reason: null,
  exists: null,
  overwrite_allowed: false,
  ...o,
})

function loginOpen(stores: StoreRow[]): OpenResponse {
  return {
    v: 2,
    request_id: 'r',
    kind: 'login',
    purpose: '관리자 페이지를 점검하려면 로그인 정보가 필요합니다',
    label: 'browser-credentials-test-login',
    requester: { type: 'agent', profile: 'default' },
    target: {
      profile: 'default',
      profiles: ['default'],
      profile_editable: true,
      env_var: null,
      origin: ORIGIN,
      site: null,
      overwrite: false,
      existing_identifiers: [],
      stores,
    },
    server_public_key: 'k',
    sid: 's',
    submit_deadline_s: 300,
    opened_at: '2026-12-07T00:00:00Z',
  } as OpenResponse
}

const VAULT_ON = row('hermes_vault', { selected: true, by: 'default' })
const BW_OFF = row('bitwarden')
const BW_ON = row('bitwarden', { selected: true, by: 'agent' })

function markup(open: OpenResponse, selection: StoreSelection = initialSelection(open)) {
  return renderToStaticMarkup(
    createElement(RequestSummary, {
      open,
      profile: open.target.profile,
      stores: { selection, onToggle: () => {}, disabled: false, noneError: false, failed: {}, blocked: [] },
    }),
  )
}

/** The markup of one store row (its <li>). */
function rowHtml(html: string, store: string): string {
  const start = html.indexOf(`data-testid="store-${store}"`)
  expect(start).toBeGreaterThan(-1)
  const end = html.indexOf('</li>', start)
  return html.slice(start, end)
}

describe('the bitwarden store name', () => {
  it('sits after the Aside vault, before the keychain, as on the server', () => {
    expect(STORE_NAMES).toEqual(['env', 'hermes_vault', 'aside_vault', 'bitwarden', 'keychain'])
  })
  it('is named Bitwarden with one description line', () => {
    expect(STORE_NAME.bitwarden).toBe('Bitwarden')
    expect(STORES.description.bitwarden).toBe('Bitwarden 금고의 로그인 항목으로 저장합니다')
  })
})

describe('the Bitwarden row', () => {
  it('starts off when the server did not preselect it and is sent only when on', () => {
    const open = loginOpen([VAULT_ON, BW_OFF])
    const sel = initialSelection(open)
    expect(sel.bitwarden).toBe(false)
    expect(chosenStores(open, sel)).toEqual(['hermes_vault'])
    expect(chosenStores(open, { ...sel, bitwarden: true })).toEqual(['hermes_vault', 'bitwarden'])
  })

  it('starts on when the agent chose it', () => {
    const open = loginOpen([row('hermes_vault'), BW_ON])
    expect(initialSelection(open).bitwarden).toBe(true)
    expect(chosenStores(open, initialSelection(open))).toEqual(['bitwarden'])
  })

  it('shows its name, its description, its state and its site, and no vault choice', () => {
    const open = loginOpen([VAULT_ON, BW_OFF])
    const off = rowHtml(markup(open), 'bitwarden')
    expect(off).toContain('data-on="false"')
    expect(off).toContain('>Bitwarden<')
    expect(off).toContain('Bitwarden 금고의 로그인 항목으로 저장합니다')
    expect(off).toContain('꺼짐')
    expect(off.replace(/<wbr\/>/g, '')).toContain('data-testid="store-ident">https://login.example.invalid<')
    expect(off).not.toContain('<select')
    const on = rowHtml(markup(open, { ...initialSelection(open), bitwarden: true }), 'bitwarden')
    expect(on).toContain('data-on="true"')
    expect(on).toContain('켜짐')
    expect(on).not.toContain('<select')
  })

  it('uses the same switch as the other rows (a checkbox that can be turned on and off)', () => {
    const html = rowHtml(markup(loginOpen([VAULT_ON, BW_OFF])), 'bitwarden')
    expect(html).toContain('role="checkbox"')
    expect(html).not.toMatch(/role="checkbox"[^>]*disabled=""/)
  })
})
