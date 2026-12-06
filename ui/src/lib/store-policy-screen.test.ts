// The login page under the setting enabled_stores (docs/protocol.md 11.14, requirement 6-2): the store rows the
// server sends (the open answers of the plugin, mirrored in e2e/fixtures.json B7, B8, B9 and B4) and what the
// request summary draws from them.
//   (가) enabled_stores [aside_vault]: one Aside vault row, on and fixed (one vault account, or two with none picked).
//   (나) the login command's page (requester user), no setting: the Hermes vault row and the Aside vault row.
//   (다) the agent's login request, no setting: the same two rows (unchanged from the baseline).
// Names and values are fake: profiles Work, Personal, Lab; vault accounts *@example.invalid.
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { RequestSummary } from '@/components/RequestSummary'
import { chosenStores, initialSelection, offWarning, profileMatters, type StoreSelection } from '@/components/StoreList'
import { STORES } from './copy'
import { initialVault } from './unlock'
import type { AsideChoice, OpenResponse, StoreRow } from './types'

const ORIGIN = 'https://admin.example.invalid'
const WORK: AsideChoice = { id: 'a1b2c3d4', profiles: ['Work', 'Personal'], account: 'user@example.invalid', sync: false, count: 0 }
const LAB: AsideChoice = { id: '0e1f2a3b', profiles: ['Lab'], account: 'lab@example.invalid', sync: true, count: 0 }

const row = (store: 'hermes_vault' | 'aside_vault', o: Partial<StoreRow>): StoreRow => ({
  store,
  selected: false,
  fixed: false,
  by: null,
  reason: null,
  needed: false,
  scope: store === 'aside_vault' ? 'mac' : 'profile',
  ident: ORIGIN,
  available: true,
  unavailable_reason: null,
  exists: null,
  overwrite_allowed: false,
  ...o,
})

const ASIDE_FIXED = row('aside_vault', { selected: true, fixed: true, by: 'default' })
const VAULT_ON = row('hermes_vault', { selected: true, by: 'default' })
const ASIDE_OFF = row('aside_vault', {})

function loginOpen(requester: 'agent' | 'user', stores: StoreRow[], choices: AsideChoice[], selected: string | null): OpenResponse {
  const profile = requester === 'agent' ? 'worker' : 'default'
  return {
    v: 2,
    request_id: 'r',
    kind: 'login',
    purpose: requester === 'agent' ? '관리자 페이지를 점검하려면 로그인 정보가 필요합니다' : `${ORIGIN} 로그인 정보를 직접 등록합니다`,
    label: requester === 'agent' ? '예시 관리자' : 'admin.example.invalid',
    requester: { type: requester, profile },
    target: {
      profile,
      profiles: ['default', 'worker', 'sage'],
      profile_editable: true,
      env_var: null,
      origin: ORIGIN,
      site: null,
      overwrite: false,
      existing_identifiers: [],
      stores,
      aside: { choices, selected, overwrite: false },
    },
    server_public_key: 'k',
    sid: 's',
    submit_deadline_s: 300,
    opened_at: '2026-12-06T00:00:00Z',
  } as OpenResponse
}

const GA_ONE = loginOpen('agent', [ASIDE_FIXED], [WORK], WORK.id)
const GA_TWO = loginOpen('agent', [ASIDE_FIXED], [WORK, LAB], null)
const NA = loginOpen('user', [VAULT_ON, ASIDE_OFF], [WORK, LAB], null)
const DA = loginOpen('agent', [VAULT_ON, ASIDE_OFF], [WORK], WORK.id)

/** The request summary as the page draws it, with the selection and vault the page holds. */
function markup(open: OpenResponse, selection: StoreSelection = initialSelection(open), vault = initialVault(open.target.aside)) {
  return renderToStaticMarkup(
    createElement(RequestSummary, {
      open,
      profile: open.target.profile,
      stores: {
        selection,
        onToggle: () => {},
        disabled: false,
        noneError: false,
        failed: {},
        blocked: [],
        vault: { value: vault, onChange: () => {}, error: false },
      },
    }),
  )
}

/** The <li> of one store row. */
const rowsOf = (html: string) => html.match(/<li class="relative" data-testid="store-[a-z_]+"[^>]*>/g) ?? []
const rowHtml = (html: string, store: string) => {
  const start = html.indexOf(`data-testid="store-${store}"`)
  return start < 0 ? '' : html.slice(start, html.indexOf('</li>', start))
}
const visibleText = (html: string) => html.replace(/<wbr\s*\/?>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

describe('(가) enabled_stores [aside_vault]: one Aside vault row, on and fixed', () => {
  it('one row, on and fixed; the send carries only the Aside vault; the profile does not matter', () => {
    const html = markup(GA_ONE)
    expect(rowsOf(html)).toEqual(['<li class="relative" data-testid="store-aside_vault" data-on="true" data-fixed="true">'])
    expect(chosenStores(GA_ONE, initialSelection(GA_ONE))).toEqual(['aside_vault'])
    expect(profileMatters(GA_ONE, initialSelection(GA_ONE))).toBe(false)
  })

  it('a turn-off reaching the page state leaves the row on and still sent', () => {
    // What a click or a key would do if it got through: the selection says off.
    const off: StoreSelection = { ...initialSelection(GA_ONE), aside_vault: false }
    const html = markup(GA_ONE, off)
    expect(rowsOf(html)).toEqual(['<li class="relative" data-testid="store-aside_vault" data-on="true" data-fixed="true">'])
    expect(chosenStores(GA_ONE, off)).toEqual(['aside_vault'])
    expect(offWarning(GA_ONE, ASIDE_FIXED, false)).toBeNull()
  })

  it('nothing on the row reads as off or switchable: a disabled box drawn at full strength and 끌 수 없음', () => {
    const r = rowHtml(markup(GA_ONE), 'aside_vault')
    expect(r).toMatch(/<button[^>]*role="checkbox"[^>]*aria-checked="true"[^>]*disabled=""/)
    expect(r).toContain('disabled:opacity-100')
    expect(r).toContain('끌 수 없음')
    expect(visibleText(r)).not.toMatch(/꺼짐|켜짐/)
    expect(r).not.toContain('border-dashed')
    // The list one cannot change has no "choose" line.
    expect(markup(GA_ONE)).not.toContain(STORES.choose)
  })

  it('one vault account: its name under 넣을 금고, no choice', () => {
    const r = rowHtml(markup(GA_ONE), 'aside_vault')
    expect(r).toContain('data-testid="aside-vault-fixed"')
    expect(visibleText(r)).toContain('넣을 금고 Work, Personal (user@example.invalid)')
    expect(r).not.toContain('<select')
  })

  it('two vault accounts: the choice shows, nothing picked yet', () => {
    expect(initialVault(GA_TWO.target.aside)).toBe('')
    const r = rowHtml(markup(GA_TWO), 'aside_vault')
    expect(r).toContain('data-testid="aside-vault-choice"')
    expect(r).toMatch(/<select[^>]*aria-required="true"/)
    expect(visibleText(r)).toContain('금고를 고르세요')
    expect(visibleText(r)).toContain('Lab (lab@example.invalid)')
  })
})

describe('(나) the login command page: the Hermes vault row and the Aside vault row', () => {
  it('two rows that switch, Hermes vault on and Aside off; the choice comes with the Aside row on', () => {
    const html = markup(NA)
    expect(rowsOf(html)).toEqual([
      '<li class="relative" data-testid="store-hermes_vault" data-on="true" data-fixed="false">',
      '<li class="relative" data-testid="store-aside_vault" data-on="false" data-fixed="false">',
    ])
    expect(html).toContain(STORES.choose)
    expect(rowHtml(html, 'aside_vault')).not.toContain('<select')
    const on = { ...initialSelection(NA), aside_vault: true }
    expect(rowHtml(markup(NA, on), 'aside_vault')).toContain('data-testid="aside-vault-choice"')
    expect(chosenStores(NA, on)).toEqual(['hermes_vault', 'aside_vault'])
  })
})

describe('(다) the agent login request without the setting: unchanged', () => {
  it('the same two rows as the baseline; the store list is drawn the same as on the command page', () => {
    const html = markup(DA)
    expect(rowsOf(html)).toEqual([
      '<li class="relative" data-testid="store-hermes_vault" data-on="true" data-fixed="false">',
      '<li class="relative" data-testid="store-aside_vault" data-on="false" data-fixed="false">',
    ])
    const list = (h: string) => h.slice(h.indexOf('data-testid="store-list"'))
    // Only the requester line differs above the list; the list itself (rows, states, captions) is the same.
    expect(list(html).replace(/_r_[0-9a-z]+_/g, '')).toBe(list(markup(loginOpen('agent', [VAULT_ON, ASIDE_OFF], [WORK, LAB], null))).replace(/_r_[0-9a-z]+_/g, ''))
    expect(visibleText(rowHtml(html, 'aside_vault'))).toContain('꺼짐')
  })
})
