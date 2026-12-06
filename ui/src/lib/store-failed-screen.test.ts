// The end screen of a submit a store-side failure ended (protocol 3.4 store_failed, 6.3; requirement 7-8): the
// server ended the request, so the page closes the form and says why, store by store, with the existing reason
// sentences. No new sentence besides the heading.
import { describe, expect, it } from 'vitest'

import { END_HEADING, endReasonFor, endText, NEW_LINK_AGENT, NEW_LINK_USER, REASON_TEXT } from './copy'

const AGENT = { type: 'agent', profile: 'default' } as const
const USER = { type: 'user', profile: 'default' } as const

describe('store_failed end screen', () => {
  it('is its own end reason', () => {
    expect(endReasonFor('store_failed')).toBe('store_failed')
    expect(END_HEADING.store_failed).toBe('저장하지 못했습니다')
  })

  it('names each store with its reason, then the cleared fields and how to ask again', () => {
    const got = endText('store_failed', AGENT, { failedStores: [{ store: 'aside_vault', reason: 'vault_locked' }] })
    expect(got.heading).toBe('저장하지 못했습니다')
    expect(got.lines).toEqual([`Aside 금고: ${REASON_TEXT.vault_locked}`, '입력한 값은 지웠습니다.', NEW_LINK_AGENT])
  })

  it('without stores (a keychain that changed) keeps only the last two lines', () => {
    expect(endText('store_failed', USER).lines).toEqual(['입력한 값은 지웠습니다.', NEW_LINK_USER])
  })
})
