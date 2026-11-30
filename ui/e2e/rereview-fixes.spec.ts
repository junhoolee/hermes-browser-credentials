// Card t_1e589903: the two fixes from the second UI review (t_817d101b N1, t_c15bc6bb F3) on the built page.

import { expect, test, type Page } from '@playwright/test'
import { mockServer, PAGE_PATH } from './harness.ts'

const UNAVAILABLE = {
  status: 422,
  body: { ok: false, error_code: 'store_unavailable', message: 'x', stores: [{ store: 'keychain', reason: 'keychain_acl_denied' }] },
}

test.describe('no overwrite warning for a store the send found unavailable (N1)', () => {
  test('.env and keychain both have a value, the keychain is answered unavailable', async ({ page }) => {
    await mockServer(page, 'A2', { submitReplies: [UNAVAILABLE] })
    await page.goto(PAGE_PATH)
    const notes = page.getByTestId('send-notes')
    await expect(notes.locator('p')).toHaveCount(2)
    await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-apikey-n1')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('store-alert')).toBeVisible()
    const texts = await notes.locator('p').allInnerTexts()
    expect(texts.filter((t) => t.trim().startsWith('Mac 키체인:'))).toHaveLength(0)
    expect(texts.filter((t) => t.trim().startsWith('설정 파일(.env):'))).toHaveLength(1)
  })
})

/** The text of each line box an element's text falls on, in order (one Range per character). */
async function lines(page: Page, testId: string, text: string): Promise<string[]> {
  const el = page.getByTestId(testId).filter({ hasText: text }).first()
  await expect(el).toBeVisible()
  return el.evaluate((node) => {
    const out: { top: number; text: string }[] = []
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT)
    for (let t = walker.nextNode(); t; t = walker.nextNode()) {
      const s = t.textContent ?? ''
      for (let i = 0; i < s.length; i++) {
        const r = document.createRange()
        r.setStart(t, i)
        r.setEnd(t, i + 1)
        const rect = [...r.getClientRects()].find((x) => x.width > 0) ?? r.getBoundingClientRect()
        const last = out[out.length - 1]
        if (last && Math.abs(last.top - rect.top) < 2) last.text += s[i]
        else out.push({ top: rect.top, text: s[i] })
      }
    }
    return out.map((l) => l.text)
  })
}

const ITEM = 'hermes-secure-input.exa-api-key'
const SEPARATORS = ['.', '-', '_', '/', '@']

test.describe('a long identifier breaks only after a separator (F3)', () => {
  test('keychain item name on the form', async ({ page }, info) => {
    await mockServer(page, 'A2')
    await page.goto(PAGE_PATH)
    const got = await lines(page, 'store-ident', ITEM)
    expect(got.join('')).toBe(ITEM)
    if (info.project.name.endsWith('desktop')) expect(got).toHaveLength(1)
    for (const l of got.slice(0, -1)) expect(SEPARATORS).toContain(l.at(-1))
  })

  test('keychain item name on the done screen', async ({ page }, info) => {
    await mockServer(page, 'A2')
    await page.goto(PAGE_PATH)
    await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-apikey-f3')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    const dd = page.getByTestId('done-screen').locator('dd', { hasText: ITEM }).first()
    await dd.evaluate((n) => n.setAttribute('data-testid', 'f3-done-ident'))
    const got = await lines(page, 'f3-done-ident', ITEM)
    expect(got.join('')).toBe(ITEM)
    if (info.project.name.endsWith('desktop')) expect(got).toHaveLength(1)
    for (const l of got.slice(0, -1)) expect(SEPARATORS).toContain(l.at(-1))
  })

  test('the identifier text is the name itself, with no invisible characters', async ({ page }) => {
    await mockServer(page, 'A2')
    await page.goto(PAGE_PATH)
    const el = page.getByTestId('store-ident').filter({ hasText: ITEM }).first()
    expect(await el.textContent()).toBe(ITEM)
    expect((await el.innerText()).replace(/\n/g, '')).toBe(ITEM)
    await expect(el).toHaveAttribute('translate', 'no')
  })
})
