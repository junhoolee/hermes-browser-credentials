// UI review of the unlock screens and the login's Aside row: the layout fixes (recommendations 1, 3, 4, 6, 7, 8).
// Names and values are fake: profiles Work, Personal, Lab; vault accounts *@example.invalid; site admin.example.invalid.

import { expect, test, type Locator, type Page } from '@playwright/test'
import { mockServer, PAGE_PATH, type Mock, type MockOptions, type Scenario } from './harness.ts'

const WORK_LABEL = 'Work, Personal (user@example.invalid)'

async function open(page: Page, s: Scenario, opts: MockOptions = {}): Promise<Mock> {
  const mock = await mockServer(page, s, opts)
  await page.goto(PAGE_PATH)
  await expect(page.getByTestId('credential-form')).toBeVisible()
  return mock
}

const box = async (l: Locator) => (await l.boundingBox())!
const asideBox = (page: Page) => page.getByRole('checkbox', { name: 'Aside 금고' })
const fillLogin = async (page: Page) => {
  await page.getByLabel('이메일 주소').fill('tester@example.invalid')
  await page.getByLabel('비밀번호', { exact: true }).fill(' SECRET-CANARY-login ')
}

test.describe('1: aside_unlock with one vault reads like the keychain unlock: title, vault, purpose', () => {
  test('the fixed vault line sits between the title and the purpose', async ({ page }) => {
    await open(page, 'H')
    const summary = page.getByTestId('unlock-summary')
    const fixed = summary.getByTestId('aside-vault-fixed')
    await expect(fixed).toHaveText(`Aside 금고${WORK_LABEL}`)
    await expect(page.getByTestId('credential-form').getByTestId('aside-vault-fixed')).toHaveCount(0)
    const title = await box(summary.getByRole('heading', { level: 1 }))
    const vault = await box(fixed)
    const purpose = await box(summary.locator('blockquote'))
    expect(vault.y).toBeGreaterThan(title.y)
    expect(purpose.y).toBeGreaterThan(vault.y)
  })

  test('two vaults: the choice stays in the form', async ({ page }) => {
    await open(page, 'H2')
    await expect(page.getByTestId('credential-form').getByRole('combobox', { name: 'Aside 금고' })).toBeVisible()
    await expect(page.getByTestId('unlock-summary').getByRole('combobox')).toHaveCount(0)
  })
})

test.describe('3: the vault inside the login Aside row is captioned 넣을 금고', () => {
  test('one vault', async ({ page }) => {
    await open(page, 'B4')
    await asideBox(page).click()
    await expect(page.getByTestId('store-aside_vault').getByTestId('aside-vault-fixed')).toHaveText(`넣을 금고${WORK_LABEL}`)
  })

  test('two vaults', async ({ page }) => {
    await open(page, 'B5')
    await asideBox(page).click()
    await expect(page.getByRole('combobox', { name: '넣을 금고' })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Aside 금고' })).toHaveCount(0)
  })
})

test.describe('4: the state words of the two store rows line up', () => {
  test('vault row and Aside row put 켜짐/꺼짐 at the same x', async ({ page }, info) => {
    await open(page, 'B4')
    for (const on of [false, true]) {
      if (on) await asideBox(page).click()
      const v = await box(page.getByTestId('store-hermes_vault').getByTestId('store-switch'))
      const a = await box(page.getByTestId('store-aside_vault').getByTestId('store-switch'))
      if (info.project.name.includes('mobile')) expect(Math.abs(v.x - a.x)).toBeLessThanOrEqual(1)
      else expect(Math.abs(v.x + v.width - (a.x + a.width))).toBeLessThanOrEqual(1)
    }
  })
})

test.describe('6, 5: the login done screen with the Aside line', () => {
  test('only the Aside vault did not write and its box says what to do: no common re-request line', async ({ page }) => {
    await open(page, 'B4', { successLines: { aside_vault: { saved: false, replaced: null, error: 'exists' } } })
    await asideBox(page).click()
    await fillLogin(page)
    await page.getByTestId('submit').click()
    const done = page.getByTestId('done-screen')
    await expect(done.getByRole('heading', { level: 1 })).toHaveText('일부만 저장했습니다')
    await expect(done).not.toContainText('저장하지 못한 곳에만 다시 넣으려면')
  })

  test('unknown whether the Aside vault saved: no common re-request line', async ({ page }) => {
    await open(page, 'B4', { successLines: { aside_vault: { saved: null, replaced: null, error: 'unknown' } } })
    await asideBox(page).click()
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    await expect(page.getByTestId('done-screen')).not.toContainText('저장하지 못한 곳에만 다시 넣으려면')
  })

  test('the 2FA key line names the Hermes vault', async ({ page }) => {
    await open(page, 'B4', { successLines: { aside_vault: { otp_saved: false } } })
    await asideBox(page).click()
    await fillLogin(page)
    await page.getByLabel('2차 인증 키(선택)').fill('JBSWY3DPEHPK3PXP')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toContainText('2차 인증 키도 Hermes 암호화 저장소(vault)에 저장했습니다.')
  })
})

test.describe('7, 8: the unlock band and done screen', () => {
  test('bitwarden: the band names the password without 마스터', async ({ page }) => {
    await open(page, 'G')
    const band = page.getByTestId('kind-band')
    await expect(band).toHaveText('Bitwarden 비밀번호 요청')
    await page.getByLabel('마스터 비밀번호', { exact: true }).fill('SECRET-CANARY-bw')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen').getByText('Bitwarden 마스터 비밀번호', { exact: true })).toBeVisible()
  })

  test('bitwarden: at phone width the timer stays on the band line', async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== 'chromium-mobile', 'the 390px layout')
    await open(page, 'G')
    await expect(page.getByTestId('kind-band')).toHaveText('Bitwarden 비밀번호 요청')
    const band = await page.getByTestId('kind-band').boundingBox()
    const timer = await page.getByTestId('countdown').boundingBox()
    expect(band).not.toBeNull()
    expect(timer).not.toBeNull()
    // Same line: the two boxes overlap vertically.
    expect(timer!.y).toBeLessThan(band!.y + band!.height)
    expect(band!.y).toBeLessThan(timer!.y + timer!.height)
  })

  test('aside: the done screen names the Aside password', async ({ page }) => {
    await open(page, 'H')
    await page.getByLabel('Aside 비밀번호', { exact: true }).fill('SECRET-CANARY-aside')
    await page.getByTestId('submit').click()
    const done = page.getByTestId('done-screen')
    await expect(done.getByText('Aside 비밀번호', { exact: true })).toBeVisible()
    await expect(done).not.toContainText('Aside 금고 잠금 해제')
  })
})
