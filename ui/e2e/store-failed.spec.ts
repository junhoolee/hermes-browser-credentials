// A submit a store-side failure ended (protocol 3.4 store_failed, 6.3; requirement 7-8): the server ended the
// request, so the page drops the form and shows the end screen with the store's reason; it offers no resend.
// Fixture B7: a profile with enabled_stores [aside_vault], one Aside vault row, on and fixed. Values are fake.

import { expect, test } from '@playwright/test'
import { mockServer, PAGE_PATH } from './harness.ts'

const CANARY = 'SECRET-CANARY-store-failed'

test('store_failed ends the page with the store reason and no form', async ({ page }) => {
  await mockServer(page, 'B7', {
    submitReplies: [{
      status: 422,
      body: {
        ok: false, error_code: 'store_failed', message: '저장 위치를 쓸 수 없어 이 요청을 끝냈습니다. 새 링크를 요청하세요.',
        stores: [{ store: 'aside_vault', reason: 'vault_locked' }],
      },
    }],
  })
  await page.goto(PAGE_PATH)
  await expect(page.getByTestId('credential-form')).toBeVisible()
  await page.getByLabel('이메일 주소').fill('tester@example.invalid')
  await page.getByLabel('비밀번호', { exact: true }).fill(CANARY)
  await page.getByTestId('submit').click()
  const end = page.getByTestId('end-screen')
  await expect(end).toHaveAttribute('data-reason', 'store_failed')
  await expect(end).toContainText('저장하지 못했습니다')
  await expect(end).toContainText('Aside 금고: Aside 금고가 잠겨 있어 쓰지 않았습니다.')
  await expect(end).toContainText('입력한 값은 지웠습니다.')
  await expect(page.getByTestId('credential-form')).toHaveCount(0)
  await expect(page.getByTestId('submit')).toHaveCount(0)
  expect(await page.content()).not.toContain(CANARY)
})
