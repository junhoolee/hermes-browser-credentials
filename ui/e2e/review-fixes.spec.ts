// Card t_e5f5a534: the screen fixes from the UI review (t_98e46d26) on the built page with the protocol 2 mock.

import { expect, test } from '@playwright/test'
import { mockServer, PAGE_PATH } from './harness.ts'

const ENV_WARN = '설정 파일(.env): 이 변수에는 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.'
const KC_WARN = 'Mac 키체인: 이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.'
const T0 = new Date('2026-11-28T12:00:00+09:00').getTime()

test.describe('overwrite warnings name their store (M1)', () => {
  test('api key with values in .env and the keychain', async ({ page }) => {
    await mockServer(page, 'A2')
    await page.goto(PAGE_PATH)
    const notes = page.getByTestId('send-notes')
    await expect(notes.getByTestId('env-exists')).toHaveText(ENV_WARN)
    await expect(notes.getByTestId('keychain-overwrite')).toHaveText(KC_WARN)
  })

  test('a password with one store names it too', async ({ page }) => {
    await mockServer(page, 'D')
    await page.goto(PAGE_PATH)
    await expect(page.getByTestId('send-notes').getByTestId('keychain-overwrite')).toHaveText(KC_WARN)
  })
})

test.describe('the time-left warning says the time left at that moment (M3)', () => {
  test('a clock that jumps from 5:00 to 0:10 says 10 seconds, once', async ({ page }) => {
    await page.clock.install({ time: T0 })
    await mockServer(page, 'A', { openPatch: { submit_deadline_s: 300 } })
    await page.goto(PAGE_PATH)
    await expect(page.getByTestId('countdown')).toContainText('5:00')
    await page.clock.fastForward(290_000)
    await expect(page.getByTestId('countdown')).toContainText('0:10')
    await expect(page.getByTestId('live')).toHaveText('남은 시간이 10초입니다.')
    await page.clock.fastForward(8_000)
    await expect(page.getByTestId('countdown')).toContainText('0:02')
    await expect(page.getByTestId('live')).toHaveText('남은 시간이 10초입니다.')
  })

  test('a clock that ticks by one second says 60 seconds as before', async ({ page }) => {
    await page.clock.install({ time: T0 })
    await mockServer(page, 'A', { openPatch: { submit_deadline_s: 300 } })
    await page.goto(PAGE_PATH)
    await expect(page.getByTestId('countdown')).toContainText('5:00')
    await page.clock.fastForward(239_000)
    await expect(page.getByTestId('countdown')).toContainText('1:01')
    await expect(page.getByTestId('live')).not.toContainText('남은 시간이')
    await page.clock.fastForward(1_000)
    await expect(page.getByTestId('live')).toHaveText('남은 시간이 60초입니다.')
  })
})

test('a blocked .env row has no turned-off warning (L5)', async ({ page }) => {
  await mockServer(page, 'A3')
  await page.goto(PAGE_PATH)
  await expect(page.getByTestId('credential-form')).toBeVisible()
  await expect(page.locator('body')).toContainText('이미 값이 있어 덮어쓸 수 없습니다.')
  await expect(page.locator('body')).not.toContainText('끄면 Hermes는 이번에 넣는 키를 쓰지 못하고')
})

test.describe('the mock names the keychain file of a plugin item (L7)', () => {
  for (const s of ['A2', 'D2'] as const) {
    test(`scenario ${s} shows the keychain name`, async ({ page }) => {
      await mockServer(page, s)
      await page.goto(PAGE_PATH)
      await expect(page.locator('body')).toContainText(/키체인 이름\s*hermes-default/)
    })
  }
})
