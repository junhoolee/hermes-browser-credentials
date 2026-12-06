// The login page under the setting enabled_stores (docs/protocol.md 11.11, requirement 6-2), with the open answers
// the server gives at the plugin side (fixtures B7, B8, B9 mirror them):
//   (가) a profile with enabled_stores: [aside_vault]: one Aside vault row, on and fixed; one vault account (B7)
//        or two (B8, none picked yet).
//   (나) the login command's page (requester user) on a profile without the setting: the Hermes vault row and the
//        Aside vault row, with the vault choice (B9).
//   (다) the agent's login request on a profile without the setting: unchanged (B4, the baseline capture).
// Names and values are fake: profiles Work, Personal, Lab; vault accounts *@example.invalid; site admin.example.invalid.

import { expect, test, type Page } from '@playwright/test'
import { mockServer, PAGE_PATH, type Mock, type MockOptions, type Scenario } from './harness.ts'

const WORK = 'a1b2c3d4'
const WORK_LABEL = 'Work, Personal (user@example.invalid)'

async function open(page: Page, s: Scenario, opts: MockOptions = {}): Promise<Mock> {
  const mock = await mockServer(page, s, opts)
  await page.goto(PAGE_PATH)
  await expect(page.getByTestId('credential-form')).toBeVisible()
  return mock
}

const fillLogin = async (page: Page) => {
  await page.getByLabel('이메일 주소').fill('tester@example.invalid')
  await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-store-policy')
}
const rows = (page: Page) => page.getByTestId('store-list').locator('li[data-testid^="store-"]')
const asideRow = (page: Page) => page.getByTestId('store-aside_vault')
const asideBox = (page: Page) => page.getByRole('checkbox', { name: 'Aside 금고' })

test.describe('(가) enabled_stores [aside_vault]: one Aside vault row, on and fixed', () => {
  for (const s of ['B7', 'B8'] as const) {
    test(`${s}: one row, on, and no click or key turns it off`, async ({ page }) => {
      await open(page, s)
      await expect(rows(page)).toHaveCount(1)
      await expect(page.getByTestId('store-hermes_vault')).toHaveCount(0)
      const box = asideBox(page)
      await expect(box).toBeChecked()
      await expect(box).toBeDisabled()
      await expect(asideRow(page)).toHaveAttribute('data-on', 'true')
      await expect(asideRow(page)).toHaveAttribute('data-fixed', 'true')

      // A click on the box, on its name and on the row; then Tab to it and Space.
      await box.click({ force: true })
      await asideRow(page).getByText('Aside 금고', { exact: true }).click({ force: true }) // a label of a disabled box: Playwright would wait for it to enable
      await asideRow(page).getByTestId('store-ident').click()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Space')
      await expect(box).toBeChecked()
      await expect(page.locator('[data-testid="store-aside_vault"][data-on="true"]')).toHaveCount(1)
      // The box cannot take focus (a disabled control), so the keyboard never reaches a switch.
      expect(await box.evaluate((el) => el === document.activeElement)).toBe(false)
    })

    test(`${s}: nothing on the row reads as off or switchable`, async ({ page }) => {
      await open(page, s)
      const row = asideRow(page)
      await expect(row.getByTestId('store-switch')).toHaveText('끌 수 없음')
      await expect(row).not.toContainText('꺼짐')
      await expect(row).not.toContainText('켜짐')
      // The "choose the stores" line is for a list one can change; a fixed list has none.
      await expect(page.getByTestId('store-list')).not.toContainText('저장할 곳을 선택하세요.')
      // An on row draws a solid frame and branch; the off look is a dashed one.
      const frame = row.locator(':scope > div').first()
      expect(await frame.evaluate((el) => getComputedStyle(el).borderTopStyle)).toBe('solid')
      expect(await row.locator('.border-dashed').count()).toBe(0)
      // The box is drawn at full strength (no dimmed "disabled" look) and the pointer is no hand over it.
      const look = await asideBox(page).evaluate((el) => ({ o: getComputedStyle(el).opacity, c: getComputedStyle(el).cursor }))
      expect(look).toEqual({ o: '1', c: 'default' })
      await expect(page.getByTestId('store-warning-aside_vault')).toBeEmpty()
    })
  }

  test('B7: one vault account: its name under 넣을 금고, no choice, and the send carries it', async ({ page }) => {
    const mock = await open(page, 'B7')
    await expect(asideRow(page).getByTestId('aside-vault-fixed')).toHaveText(`넣을 금고${WORK_LABEL}`)
    await expect(page.getByRole('combobox', { name: '넣을 금고' })).toHaveCount(0)
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    const pt = mock.submits[0].plaintext!
    expect(pt.stores).toEqual(['aside_vault'])
    expect(pt.aside_vault).toBe(WORK)
  })

  test('B8: two vault accounts: the choice shows, a send with none picked is refused, then it goes', async ({ page }) => {
    const mock = await open(page, 'B8')
    const choice = page.getByRole('combobox', { name: '넣을 금고' })
    await expect(choice).toBeVisible()
    await expect(choice).toHaveValue('')
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('aside-vault-error')).toBeVisible()
    expect(mock.submits).toHaveLength(0)
    await choice.selectOption(WORK)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    const pt = mock.submits[0].plaintext!
    expect(pt.stores).toEqual(['aside_vault'])
    expect(pt.aside_vault).toBe(WORK)
  })
})

test.describe('(나) the login command page: the Hermes vault row and the Aside vault row', () => {
  test('B9: two rows that switch, and the Aside row brings the vault choice', async ({ page }) => {
    const mock = await open(page, 'B9')
    await expect(rows(page)).toHaveCount(2)
    await expect(page.getByRole('checkbox', { name: 'Hermes 암호화 저장소(vault)' })).toBeChecked()
    const box = asideBox(page)
    await expect(box).not.toBeChecked()
    await expect(box).toBeEnabled()
    await expect(asideRow(page).getByTestId('store-switch')).toHaveText('꺼짐')
    await expect(page.getByRole('combobox', { name: '넣을 금고' })).toHaveCount(0)
    await box.click()
    await expect(asideRow(page).getByTestId('store-switch')).toHaveText('켜짐')
    await page.getByRole('combobox', { name: '넣을 금고' }).selectOption(WORK)
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    const pt = mock.submits[0].plaintext!
    expect(pt.stores).toEqual(['hermes_vault', 'aside_vault'])
    expect(pt.aside_vault).toBe(WORK)
  })
})

test.describe('(다) the agent login request without the setting: unchanged', () => {
  test('B4: the same two rows as the baseline, Hermes vault on, Aside off', async ({ page }) => {
    await open(page, 'B4')
    await expect(rows(page)).toHaveCount(2)
    await expect(page.getByTestId('store-hermes_vault')).toHaveAttribute('data-on', 'true')
    await expect(asideRow(page)).toHaveAttribute('data-on', 'false')
    await expect(asideRow(page)).toHaveAttribute('data-fixed', 'false')
    await expect(page.getByTestId('store-list')).toContainText('꺼짐')
  })
})
