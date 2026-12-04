// bitwarden_unlock (G), aside_unlock (H: one vault, H2: two), and the login's Aside vault row (B4: one vault, B5: two
// vaults with an overwrite, B6: the Aside app not running). docs/protocol.md 2, 3.1, 3.2, 4 and 화면이 보여 줄 것.
// Names and values are fake: profiles Work, Personal, Lab; vault accounts *@example.invalid; site admin.example.invalid.

import { expect, test, type Page } from '@playwright/test'
import { mockServer, PAGE_PATH, type Mock, type MockOptions, type Scenario } from './harness.ts'

const WORK = 'a1b2c3d4'
const LAB = '0e1f2a3b'
const WORK_LABEL = 'Work, Personal (user@example.invalid)'
const LAB_LABEL = 'Lab (lab@example.invalid)'

async function open(page: Page, s: Scenario, opts: MockOptions = {}): Promise<Mock> {
  const mock = await mockServer(page, s, opts)
  await page.goto(PAGE_PATH)
  await expect(page.getByTestId('credential-form')).toBeVisible()
  return mock
}

/** The vault ids are 8 hex digits the page sends back; no screen shows them. */
async function noVaultIdShown(page: Page) {
  const text = await page.locator('body').innerText()
  expect(text).not.toContain(WORK)
  expect(text).not.toContain(LAB)
}

async function reject(page: Page) {
  await page.getByRole('button', { name: '요청 거절', exact: true }).click()
  await page.getByRole('button', { name: '요청 거절하기' }).click()
  await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'cancelled')
}

test.describe('bitwarden_unlock', () => {
  test('opens with the title, the purpose and one masked field; no store, no profile', async ({ page }) => {
    await open(page, 'G')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Bitwarden 잠금 해제')
    await expect(page.getByTestId('unlock-summary')).toContainText('관리자 페이지 로그인 정보를 Bitwarden에서 꺼내려면 금고를 열어야 합니다')
    await expect(page.getByTestId('kind-band')).toHaveText('Bitwarden 비밀번호 요청')
    const field = page.getByLabel('마스터 비밀번호', { exact: true })
    await expect(field).toHaveAttribute('type', 'password')
    await expect(field).toHaveAttribute('autocomplete', 'off')
    await expect(page.getByText('Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Bitwarden 잠금 해제에만 씁니다.')).toBeVisible()
    await expect(page.locator('input')).toHaveCount(1)
    await expect(page.getByTestId('store-list')).toHaveCount(0)
    await expect(page.getByText('저장할 프로필')).toHaveCount(0)
    await expect(page.getByRole('button', { name: '요청 거절', exact: true })).toBeVisible()
  })

  test('sends kind and password only, exactly as typed, and the end screen does not say the vault opened', async ({ page }) => {
    const mock = await open(page, 'G')
    await page.getByLabel('마스터 비밀번호', { exact: true }).fill('  SECRET-CANARY-bw 한글  ')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits).toHaveLength(1)
    expect(mock.submits[0].plaintext).toEqual({ kind: 'bitwarden_unlock', password: '  SECRET-CANARY-bw 한글  ' })
    const done = page.getByTestId('done-screen')
    await expect(done.getByRole('heading', { level: 1 })).toHaveText('전달했습니다')
    await expect(done).toContainText('비밀번호를 Hermes에 넘겼습니다.')
    await expect(done).toContainText('잠금 해제 결과는 Slack 대화에서 알려 드립니다.')
    await expect(done).not.toContainText('풀었')
    await expect(page.getByTestId('saving')).toHaveCount(0)
  })

  test('1,025 characters: the field says why and nothing is sent; a 400 from the server says the same', async ({ page }) => {
    const mock = await open(page, 'G', {
      submitReplies: [{ status: 400, body: { ok: false, error_code: 'invalid_payload', message: '입력 형식이 올바르지 않습니다. 입력값을 확인해 주세요.' } }],
    })
    const field = page.getByLabel('마스터 비밀번호', { exact: true })
    const why = '비밀번호는 1,024자까지 넣을 수 있습니다.'
    await field.fill('x'.repeat(1025))
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('credential-form').getByText(why)).toBeVisible()
    expect(mock.submits).toHaveLength(0)
    await field.fill('x'.repeat(1024))
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('credential-form').getByText(why)).toBeVisible()
    expect(mock.submits).toHaveLength(1)
    await expect(page.getByTestId('submit')).toBeEnabled()
    await expect(field).toBeFocused()
  })

  test('the request can be rejected', async ({ page }) => {
    const mock = await open(page, 'G')
    await reject(page)
    expect(mock.cancels).toHaveLength(1)
    await expect(page.getByTestId('end-screen')).toContainText('아무 값도 보내지 않았습니다.')
  })

  test('rejected after a refused send: the password was not used', async ({ page }) => {
    await open(page, 'G', { submitReplies: [{ status: 400, body: { ok: false, error_code: 'invalid_payload', message: 'x' } }] })
    await page.getByLabel('마스터 비밀번호', { exact: true }).fill('SECRET-CANARY-bw')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('submit')).toBeEnabled()
    await reject(page)
    await expect(page.getByTestId('end-screen')).toContainText('보낸 비밀번호는 잠금 해제에 쓰지 않았습니다.')
  })
})

test.describe('aside_unlock', () => {
  test('one vault: no choice, its name only, and its id is sent', async ({ page }) => {
    const mock = await open(page, 'H')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Aside 금고 잠금 해제')
    await expect(page.getByRole('combobox')).toHaveCount(0)
    await expect(page.getByTestId('aside-vault-fixed')).toHaveText(`Aside 금고${WORK_LABEL}`)
    const field = page.getByLabel('Aside 비밀번호', { exact: true })
    await expect(field).toHaveAttribute('type', 'password')
    await expect(field).toHaveAttribute('autocomplete', 'off')
    await expect(page.getByText('Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Aside 금고 잠금 해제에만 씁니다.')).toBeVisible()
    await noVaultIdShown(page)
    await field.fill(' SECRET-CANARY-aside ')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toEqual({ kind: 'aside_unlock', password: ' SECRET-CANARY-aside ', aside_vault: WORK })
    await expect(page.getByTestId('done-screen')).toContainText('비밀번호를 Hermes에 넘겼습니다.')
    await expect(page.getByTestId('done-screen')).toContainText('잠금 해제 결과는 Slack 대화에서 알려 드립니다.')
  })

  test('two vaults: a choice with nothing picked, no send before a pick, the picked id is sent', async ({ page }) => {
    const mock = await open(page, 'H2')
    const choice = page.getByRole('combobox', { name: 'Aside 금고' })
    await expect(choice).toBeVisible()
    await expect(choice).toHaveValue('')
    await expect(choice.locator('option')).toHaveText(['금고를 고르세요', WORK_LABEL, LAB_LABEL])
    await noVaultIdShown(page)
    await page.getByLabel('Aside 비밀번호', { exact: true }).fill('SECRET-CANARY-aside')
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('aside-vault-error')).toHaveText('Aside 금고를 고르세요.')
    expect(mock.submits).toHaveLength(0)
    await choice.selectOption(LAB)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toEqual({ kind: 'aside_unlock', password: 'SECRET-CANARY-aside', aside_vault: LAB })
  })

  test('the request can be rejected', async ({ page }) => {
    const mock = await open(page, 'H2')
    await reject(page)
    expect(mock.cancels).toHaveLength(1)
  })
})

const fillLogin = async (page: Page) => {
  await page.getByLabel('이메일 주소').fill('tester@example.invalid')
  await page.getByLabel('비밀번호', { exact: true }).fill(' SECRET-CANARY-login ')
}
const asideBox = (page: Page) => page.getByRole('checkbox', { name: 'Aside 금고' })
const vaultBox = (page: Page) => page.getByRole('checkbox', { name: 'Hermes 암호화 저장소(vault)' })

test.describe('login with the Aside vault row', () => {
  test('without the row the login screen has no Aside line', async ({ page }) => {
    await open(page, 'B')
    await expect(page.getByTestId('store-aside_vault')).toHaveCount(0)
    await expect(page.locator('body')).not.toContainText('Aside')
  })

  test('one vault: two rows, Aside off at first; off sends no aside_vault', async ({ page }) => {
    const mock = await open(page, 'B4')
    await expect(page.getByTestId('store-hermes_vault')).toHaveAttribute('data-on', 'true')
    await expect(page.getByTestId('store-aside_vault')).toHaveAttribute('data-on', 'false')
    await expect(page.getByTestId('aside-vault-fixed')).toHaveCount(0)
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toMatchObject({ stores: ['hermes_vault'], password: ' SECRET-CANARY-login ' })
    expect(mock.submits[0].plaintext).not.toHaveProperty('aside_vault')
  })

  test('one vault, both rows on: its name in the row, its id sent, both rows on the done screen', async ({ page }) => {
    const mock = await open(page, 'B4')
    await asideBox(page).click()
    const row = page.getByTestId('store-aside_vault')
    await expect(row.getByTestId('aside-vault-fixed')).toHaveText(`넣을 금고${WORK_LABEL}`)
    await expect(row.getByRole('combobox')).toHaveCount(0)
    await noVaultIdShown(page)
    await expect(page.getByTestId('aside-overwrite')).toHaveCount(0)
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toMatchObject({ stores: ['hermes_vault', 'aside_vault'], aside_vault: WORK })
    await expect(page.getByTestId('done-store-hermes_vault')).toHaveAttribute('data-status', 'saved')
    await expect(page.getByTestId('done-store-aside_vault')).toHaveAttribute('data-status', 'saved')
    await expect(page.getByTestId('done-store-aside_vault')).toContainText(WORK_LABEL)
    await noVaultIdShown(page)
  })

  test('Aside only: the profile choice hides and only aside_vault is sent', async ({ page }) => {
    const mock = await open(page, 'B4')
    await asideBox(page).click()
    await vaultBox(page).click()
    await expect(page.getByLabel('저장할 프로필')).toBeHidden()
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toMatchObject({ stores: ['aside_vault'], aside_vault: WORK })
  })

  test('both off: no send', async ({ page }) => {
    const mock = await open(page, 'B4')
    await vaultBox(page).click()
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('stores-none')).toBeVisible()
    expect(mock.submits).toHaveLength(0)
  })

  test('two vaults: a choice in the row, no send before a pick, the overwrite note only for a vault with the site', async ({ page }) => {
    const mock = await open(page, 'B5')
    await expect(page.getByRole('combobox', { name: '넣을 금고' })).toHaveCount(0)
    await asideBox(page).click()
    const choice = page.getByRole('combobox', { name: '넣을 금고' })
    await expect(choice).toHaveValue('')
    await fillLogin(page)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('aside-vault-error')).toHaveText('Aside 금고를 고르세요.')
    await expect(choice).toBeFocused()
    expect(mock.submits).toHaveLength(0)
    await choice.selectOption(WORK)
    await expect(page.getByTestId('aside-vault-error')).toHaveCount(0)
    await expect(page.getByTestId('aside-overwrite')).toHaveText('Aside 금고: 같은 아이디의 로그인이 있으면 덮어씁니다.')
    await choice.selectOption(LAB)
    await expect(page.getByTestId('aside-overwrite')).toHaveCount(0)
    await choice.selectOption(WORK)
    // Off again: the choice and the note go, and aside_vault is not sent.
    await asideBox(page).click()
    await expect(choice).toHaveCount(0)
    await expect(page.getByTestId('aside-overwrite')).toHaveCount(0)
    await asideBox(page).click()
    await page.getByRole('combobox', { name: '넣을 금고' }).selectOption(LAB)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toMatchObject({ stores: ['hermes_vault', 'aside_vault'], aside_vault: LAB })
    await expect(page.getByTestId('done-store-aside_vault')).toContainText(LAB_LABEL)
  })

  test('390 px: a picked vault name the select cannot show whole is shown whole under it', async ({ page }, info) => {
    await open(page, 'B5')
    await asideBox(page).click()
    const chosen = page.getByTestId('aside-vault-chosen')
    await expect(chosen).toHaveCount(0)
    await page.getByRole('combobox', { name: '넣을 금고' }).selectOption(WORK)
    if (info.project.name === 'chromium-mobile') {
      await expect(chosen).toBeVisible()
      await expect(chosen).toHaveText(WORK_LABEL)
      const box = (await chosen.boundingBox())!
      expect(box.x + box.width).toBeLessThanOrEqual(390)
    } else {
      await expect(chosen).toBeHidden()
    }
  })

  test('the Aside app is not running: the row cannot be turned on and says why in one line', async ({ page }) => {
    await open(page, 'B6')
    await expect(asideBox(page)).toBeDisabled()
    await expect(page.getByTestId('store-aside_vault').getByTestId('store-unavailable')).toHaveText('Aside 앱이 떠 있지 않습니다.')
  })
})

const RESULTS: { name: string; line: Record<string, unknown>; status: string; text: string }[] = [
  { name: 'saved', line: {}, status: 'saved', text: '저장했습니다.' },
  { name: 'replaced', line: { replaced: true }, status: 'saved', text: '같은 아이디 항목의 비밀번호를 덮어썼습니다.' },
  { name: '2FA key not put in', line: { otp_saved: false }, status: 'saved', text: 'Aside 금고에는 2차 인증 키를 넣지 않았습니다.' },
  {
    name: 'exists',
    line: { saved: false, replaced: null, error: 'exists' },
    status: 'failed',
    text: 'Aside 금고에 같은 아이디의 항목이 있어 쓰지 않았습니다.',
  },
  {
    name: 'ambiguous',
    line: { saved: false, replaced: null, error: 'ambiguous' },
    status: 'failed',
    text: 'Aside 금고에 같은 아이디의 항목이 둘 이상이라 쓰지 않았습니다.',
  },
  {
    name: 'vault_locked',
    line: { saved: false, replaced: null, error: 'vault_locked' },
    status: 'failed',
    text: 'Hermes에게 Aside 금고 잠금 해제를 요청하세요.',
  },
  { name: 'unknown', line: { saved: null, replaced: null, error: 'unknown' }, status: 'unknown', text: 'Aside 금고에서 직접 확인하세요.' },
  { name: 'cache not cleaned', line: { cache_cleaned: false }, status: 'saved', text: 'Aside 브라우저 캐시에서 이번 저장이 남긴 파일을 지우지 못했습니다.' },
]

test.describe('login: the Aside vault line of the done screen', () => {
  for (const r of RESULTS) {
    test(r.name, async ({ page }) => {
      await open(page, 'B4', { successLines: { aside_vault: r.line } })
      await asideBox(page).click()
      await fillLogin(page)
      if (r.name === '2FA key not put in') await page.getByLabel('2차 인증 키(선택)').fill('JBSWY3DPEHPK3PXP')
      await page.getByTestId('submit').click()
      const line = page.getByTestId('done-store-aside_vault')
      await expect(line).toHaveAttribute('data-status', r.status)
      await expect(line).toContainText(r.text)
      await expect(page.getByTestId('done-screen').getByRole('heading', { level: 1 })).toHaveText(
        r.status === 'saved' ? '저장했습니다' : '일부만 저장했습니다',
      )
      await noVaultIdShown(page)
    })
  }
})
