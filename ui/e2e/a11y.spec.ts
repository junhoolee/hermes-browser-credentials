// axe-core on every screen a user can see, in light and dark colour schemes:
//   input A, B, C, D / input B with another profile and id type chosen (profile mismatch line shown) /
//   input with a field error (A, empty submit) / done A, B, C, D /
//   input A2 (both stores on) and with both switched off / input D2 (new keychain item) /
//   input D3 (listed item the keychain does not have) / storage-failed alert (keychain item touched) /
//   storage-failed alert (temporary item may be left) / saving / store-unavailable error / done partly saved /
//   end screens "link already opened", "request rejected", "submit time passed",
//   "submit time passed after a failed save", "rejected after a failed save that made the item", "too many attempts
//   after failed saves that made the item" and "result unknown" / done saved to .env after a keychain-only send that
//   made the item / keychain password (first password) input and done, keychain password (current asked) input,
//   keychain unlock input and done / login id already saved (overwrite allowed, blocked) / api key with a .env
//   value the request may not overwrite / Bitwarden unlock input, refused password and done / Aside unlock with one
//   vault and done, with two vaults before and after a refused send / login with the Aside vault row: off, both on,
//   Aside only, two vaults with no vault picked, the Aside overwrite note, the Aside app not running, and a done
//   screen whose Aside line was not written / login under enabled_stores [aside_vault] (one fixed Aside row,
//   one vault account and two) and the login command page with the Aside row on.
// 54 screens x 2 sizes (chromium-mobile 390x844, chromium-desktop 1280x800) x 2 schemes = 216 scans.
// serious + critical must be 0. Each worker writes test-results/axe/<project>-<worker>.json;
// e2e/merge-axe.ts combines them into ui/captures/axe-results.json and axe-summary.md.
// The axe record is taken on Chromium only, so it holds exactly one scan per screen, size and scheme;
// WebKit layouts are covered by flows.spec.ts.

import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { mockServer, PAGE_PATH, type Scenario } from './harness.ts'

const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']

type Row = {
  project: string
  viewport: string
  screen: string
  colorScheme: 'light' | 'dark'
  violations: {
    id: string
    impact: string | null | undefined
    help: string
    helpUrl: string
    nodes: { target: string[]; html: string; failureSummary?: string }[]
  }[]
  incomplete: { id: string; impact: string | null | undefined; help: string; nodes: number }[]
  passes: number
  inapplicable: number
  axeVersion: string
}

const rows: Row[] = []

test.beforeEach(({}, info) => {
  test.skip(!info.project.name.startsWith('chromium-'), 'the axe record is taken on the two Chromium projects')
})

async function scan(page: Page, project: string, screen: string, colorScheme: 'light' | 'dark') {
  const r = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()
  const vp = page.viewportSize()!
  rows.push({
    project,
    viewport: `${vp.width}x${vp.height}`,
    screen,
    colorScheme,
    violations: r.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      helpUrl: v.helpUrl,
      nodes: v.nodes.map((n) => ({ target: n.target.map(String), html: n.html, failureSummary: n.failureSummary })),
    })),
    incomplete: r.incomplete.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length })),
    passes: r.passes.length,
    inapplicable: r.inapplicable.length,
    axeVersion: r.testEngine.version,
  })
  const bad = r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')
  expect(bad.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(', ')})`), `${screen} ${colorScheme}`).toEqual([])
}

async function fillAndSubmit(page: Page, s: Scenario) {
  if (s === 'A') await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
  if (s === 'B') {
    await page.getByLabel('이메일 주소').fill('tester@example.com')
    await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
  }
  if (s === 'C') await page.getByLabel('일회용 코드', { exact: true }).fill('123456')
  if (s === 'D') {
    await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
    await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill('SECRET-CANARY-axe')
  }
  await page.getByTestId('submit').click()
  await expect(page.getByTestId('done-screen')).toBeVisible()
}

for (const scheme of ['light', 'dark'] as const) {
  test.describe(`axe (${scheme})`, () => {
    test.use({ colorScheme: scheme })

    for (const s of ['A', 'B', 'C', 'D'] as const) {
      test(`scenario ${s}: input and done`, async ({ page }, info) => {
        await mockServer(page, s)
        await page.goto(PAGE_PATH)
        await expect(page.getByTestId('credential-form')).toBeVisible()
        // The 2FA key explanation is scanned open, so the panel is measured too.
        if (s === 'B') {
          await page.getByTestId('info-toggle').click()
          await expect(page.getByTestId('info-panel')).toBeVisible()
        }
        await scan(page, info.project.name, `${s}-input`, scheme)
        await fillAndSubmit(page, s)
        await scan(page, info.project.name, `${s}-done`, scheme)
      })
    }

    test('scenario B: another profile than the requester chosen (mismatch line shown)', async ({ page }, info) => {
      await mockServer(page, 'B')
      await page.goto(PAGE_PATH)
      await page.getByLabel('저장할 프로필').selectOption('default')
      await page.getByText('사용자 이름', { exact: true }).click()
      await expect(page.getByTestId('profile-mismatch')).toContainText('쓰지 못합니다')
      await scan(page, info.project.name, 'B-input-changed', scheme)
    })

    test('scenario A: empty submit shows a field error', async ({ page }, info) => {
      await mockServer(page, 'A')
      await page.goto(PAGE_PATH)
      await page.getByTestId('submit').click()
      await expect(page.getByText('API 키를 입력하세요.')).toBeVisible()
      await scan(page, info.project.name, 'A-input-error', scheme)
    })

    test('scenario A2: both stores on (overwrite note), then both switched off (warnings, none-on error)', async ({ page }, info) => {
      await mockServer(page, 'A2')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('keychain-overwrite')).toBeVisible()
      await scan(page, info.project.name, 'A2-input', scheme)
      await page.getByRole('checkbox', { name: 'Mac 키체인' }).click()
      await page.getByRole('checkbox', { name: '설정 파일(.env)' }).click()
      await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('stores-none')).toBeVisible()
      await expect(page.getByTestId('store-warning-env')).not.toBeEmpty()
      await scan(page, info.project.name, 'A2-input-off', scheme)
    })

    test('scenario D2: secret for a new keychain item', async ({ page }, info) => {
      await mockServer(page, 'D2')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('keychain-new')).toBeVisible()
      await scan(page, info.project.name, 'D2-input', scheme)
    })

    test('scenario D3: listed item the keychain does not have (security review 3, R3-4)', async ({ page }, info) => {
      await mockServer(page, 'D3')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('keychain-listed-missing')).toBeVisible()
      await scan(page, info.project.name, 'D3-input', scheme)
    })

    test('storage failed alert: keychain item written before the failure (security review 3, R3-2)', async ({ page }, info) => {
      await mockServer(page, 'D', {
        submitReplies: [
          {
            status: 422,
            body: {
              ok: false,
              error_code: 'storage_failed',
              message: '값을 저장하지 못했습니다. 다시 시도해 주세요.',
              result_unknown: false,
              stores: [{ store: 'keychain', saved: false, replaced: null, error: 'keychain_verify_failed', tmp_left: false, main_touched: true }],
            },
          },
        ],
      })
      await page.goto(PAGE_PATH)
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('store-alert')).toContainText('예전 값이 바뀌었을 수 있습니다')
      await scan(page, info.project.name, 'D-storage-failed', scheme)
    })

    // Recheck of security review 3 (RC-1 to RC-3): the three screens that state added.
    const kcFail = (o: Record<string, boolean>) => ({
      status: 422,
      body: {
        ok: false,
        error_code: 'storage_failed',
        message: '값을 저장하지 못했습니다. 다시 시도해 주세요.',
        result_unknown: false,
        stores: [
          { store: 'keychain', saved: false, replaced: null, error: 'keychain_verify_failed', tmp_left: false, main_touched: false, main_created: false, ...o },
        ],
      },
    })
    const sendSecret = async (page: Page) => {
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('store-alert')).toBeVisible()
    }

    test('storage failed alert: a temporary keychain item may be left (recheck RC-3)', async ({ page }, info) => {
      await mockServer(page, 'D', { submitReplies: [kcFail({ tmp_left: true })] })
      await page.goto(PAGE_PATH)
      await sendSecret(page)
      await expect(page.getByTestId('store-alert')).toContainText('임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다.')
      await scan(page, info.project.name, 'D-storage-failed-tmp-left', scheme)
    })

    test('end screen: submit time passed after a failed save (recheck RC-2)', async ({ page }, info) => {
      await mockServer(page, 'D', { openPatch: { submit_deadline_s: 3 }, submitReplies: [kcFail({ main_touched: true, tmp_left: true })] })
      await page.goto(PAGE_PATH)
      await sendSecret(page)
      await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'deadline_passed', { timeout: 10_000 })
      await expect(page.getByTestId('end-screen')).toContainText('앞서 보낸 값은 저장하지 못했고')
      await scan(page, info.project.name, 'end-timeout-after-failed', scheme)
    })

    test('end screen: cancelled after a failed save that made the keychain item (recheck RC-1)', async ({ page }, info) => {
      await mockServer(page, 'D', { submitReplies: [kcFail({ main_created: true })] })
      await page.goto(PAGE_PATH)
      await sendSecret(page)
      await page.getByRole('button', { name: '요청 거절', exact: true }).click()
      await page.getByRole('button', { name: '요청 거절하기' }).click()
      await expect(page.getByTestId('end-screen')).toContainText('새로 만들어졌고')
      await scan(page, info.project.name, 'end-cancelled-created', scheme)
    })

    // Second recheck of security review 3 (RC2-1, RC2-3): the two screens that state added.
    test('done: saved to .env after a keychain-only send that made the item (recheck 2, RC2-1)', async ({ page }, info) => {
      await mockServer(page, 'A2', { submitReplies: [kcFail({ main_created: true })] })
      await page.goto(PAGE_PATH)
      await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByRole('checkbox', { name: '설정 파일(.env)' }).click()
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('store-alert')).toBeVisible()
      await page.getByRole('checkbox', { name: 'Mac 키체인' }).click()
      await page.getByRole('checkbox', { name: '설정 파일(.env)' }).click()
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-screen')).toContainText('새로 만들어졌고')
      await scan(page, info.project.name, 'A2-done-after-created', scheme)
    })

    test('end screen: too many attempts after failed saves that made the item (recheck 2, RC2-3)', async ({ page }, info) => {
      const tooMany = { status: 429, body: { ok: false, error_code: 'too_many_attempts', message: '실패가 너무 많아 이 요청을 끝냈습니다. 새 링크를 요청하세요.' } }
      await mockServer(page, 'D2', { submitReplies: [kcFail({ main_created: true }), tooMany] })
      await page.goto(PAGE_PATH)
      await sendSecret(page)
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'too_many_attempts')
      await expect(page.getByTestId('end-screen')).toContainText('새로 만들어졌고')
      await scan(page, info.project.name, 'end-too-many-created', scheme)
    })

    test('saving state', async ({ page }, info) => {
      const mock = await mockServer(page, 'A2', { holdSubmit: true })
      await page.goto(PAGE_PATH)
      await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('saving')).toBeVisible()
      await scan(page, info.project.name, 'saving', scheme)
      mock.release()
    })

    test('store unavailable error', async ({ page }, info) => {
      await mockServer(page, 'A2', {
        submitReplies: [
          { status: 422, body: { ok: false, error_code: 'store_unavailable', message: 'x', stores: [{ store: 'keychain', reason: 'keychain_acl_denied' }] } },
        ],
      })
      await page.goto(PAGE_PATH)
      await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('store-alert')).toBeVisible()
      await scan(page, info.project.name, 'A2-unavailable', scheme)
    })

    test('done: partly saved', async ({ page }, info) => {
      await mockServer(page, 'A2', { successLines: { keychain: { saved: false, replaced: null, error: 'keychain_write_failed', main_touched: false } } })
      await page.goto(PAGE_PATH)
      await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-store-keychain')).toHaveAttribute('data-status', 'failed')
      await scan(page, info.project.name, 'A2-done-partial', scheme)
    })

    test('end screen: result unknown', async ({ page }, info) => {
      await mockServer(page, 'A2', { submitReplies: [{ abort: true }] })
      await page.goto(PAGE_PATH)
      await page.getByLabel('API 키', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'result_unknown')
      await scan(page, info.project.name, 'end-unknown', scheme)
    })

    test('end screen: link already opened', async ({ page }, info) => {
      await mockServer(page, 'A', { openReply: { status: 410, body: { ok: false, error_code: 'already_opened' } } })
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'already_opened')
      await scan(page, info.project.name, 'end-opened', scheme)
    })

    // Copy review 2026-11-28: the keychain password screens and the overwrite warnings by the send button.
    test('keychain password: first password, then done', async ({ page }, info) => {
      await mockServer(page, 'E')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('credential-form')).toBeVisible()
      await scan(page, info.project.name, 'E-input', scheme)
      await page.getByLabel('새 비밀번호', { exact: true }).fill('SECRET-CANARY-axe-kc')
      await page.getByLabel('새 비밀번호 확인', { exact: true }).fill('SECRET-CANARY-axe-kc')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-screen')).toBeVisible()
      await scan(page, info.project.name, 'E-done', scheme)
    })

    test('keychain password: changed before, so the current password is asked', async ({ page }, info) => {
      await mockServer(page, 'E2')
      await page.goto(PAGE_PATH)
      await expect(page.getByLabel('지금 비밀번호', { exact: true })).toBeVisible()
      await scan(page, info.project.name, 'E2-input', scheme)
    })

    test('keychain unlock: input, then done', async ({ page }, info) => {
      await mockServer(page, 'F')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('credential-form')).toBeVisible()
      await scan(page, info.project.name, 'F-input', scheme)
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe-kc')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-screen')).toBeVisible()
      await scan(page, info.project.name, 'F-done', scheme)
    })

    test('login: an id already saved, overwrite allowed (warning by the send button)', async ({ page }, info) => {
      await mockServer(page, 'B2')
      await page.goto(PAGE_PATH)
      await page.getByLabel('이메일 주소').fill('tester@example.com')
      await expect(page.getByTestId('login-overwrite')).toBeVisible()
      await scan(page, info.project.name, 'B2-input-overwrite', scheme)
    })

    test('login: an id already saved, overwrite not allowed (send blocked)', async ({ page }, info) => {
      await mockServer(page, 'B3')
      await page.goto(PAGE_PATH)
      await page.getByLabel('이메일 주소').fill('tester@example.com')
      await expect(page.getByTestId('login-blocked')).toBeVisible()
      await expect(page.getByTestId('submit')).toBeDisabled()
      await scan(page, info.project.name, 'B3-input-blocked', scheme)
    })

    test('api key: .env has a value the request may not overwrite', async ({ page }, info) => {
      await mockServer(page, 'A3')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('store-overwrite-blocked')).toBeVisible()
      await scan(page, info.project.name, 'A3-input', scheme)
    })

    test('end screen: request cancelled', async ({ page }, info) => {
      await mockServer(page, 'A')
      await page.goto(PAGE_PATH)
      await page.getByRole('button', { name: '요청 거절', exact: true }).click()
      await page.getByRole('button', { name: '요청 거절하기' }).click()
      await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'cancelled')
      await scan(page, info.project.name, 'end-cancelled', scheme)
    })

    // Screen copy decisions 2026-11-30: the two keychain screens whose sentence changed.
    test('done: the save made the profile keychain file', async ({ page }, info) => {
      await mockServer(page, 'D2', { successLines: { keychain: { keychain_created: true } } })
      await page.goto(PAGE_PATH)
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-screen')).toContainText('새로 만들었습니다')
      await scan(page, info.project.name, 'D2-done-keychain-created', scheme)
    })

    test('store unavailable: the keychain file is locked', async ({ page }, info) => {
      await mockServer(page, 'D2', {
        submitReplies: [
          { status: 422, body: { ok: false, error_code: 'store_unavailable', message: 'x', stores: [{ store: 'keychain', reason: 'keychain_locked' }] } },
        ],
      })
      await page.goto(PAGE_PATH)
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('store-alert')).toBeVisible()
      await scan(page, info.project.name, 'D2-unavailable-locked', scheme)
    })

    // bitwarden_unlock, aside_unlock and the login's Aside vault row (docs/protocol.md 화면이 보여 줄 것).
    test('bitwarden unlock: input, a password the server refused, done', async ({ page }, info) => {
      await mockServer(page, 'G', { submitReplies: [{ status: 400, body: { ok: false, error_code: 'invalid_payload', message: 'x' } }] })
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('credential-form')).toBeVisible()
      await scan(page, info.project.name, 'G-input', scheme)
      await page.getByLabel('마스터 비밀번호', { exact: true }).fill('SECRET-CANARY-axe-bw')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('credential-form').getByText('1,024자까지')).toBeVisible()
      await scan(page, info.project.name, 'G-input-refused', scheme)
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-screen')).toBeVisible()
      await scan(page, info.project.name, 'G-done', scheme)
    })

    test('aside unlock: one vault, then done', async ({ page }, info) => {
      await mockServer(page, 'H')
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('aside-vault-fixed')).toBeVisible()
      await scan(page, info.project.name, 'H-input', scheme)
      await page.getByLabel('Aside 비밀번호', { exact: true }).fill('SECRET-CANARY-axe-aside')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-screen')).toBeVisible()
      await scan(page, info.project.name, 'H-done', scheme)
    })

    test('aside unlock: two vaults, none picked, then the send refused for it', async ({ page }, info) => {
      await mockServer(page, 'H2')
      await page.goto(PAGE_PATH)
      await expect(page.getByRole('combobox', { name: 'Aside 금고' })).toBeVisible()
      await scan(page, info.project.name, 'H2-input', scheme)
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('aside-vault-error')).toBeVisible()
      await scan(page, info.project.name, 'H2-input-no-vault', scheme)
    })

    test('login with the Aside row: one vault, both rows on; Aside only', async ({ page }, info) => {
      await mockServer(page, 'B4')
      await page.goto(PAGE_PATH)
      await scan(page, info.project.name, 'B4-input', scheme)
      await page.getByRole('checkbox', { name: 'Aside 금고' }).click()
      await expect(page.getByTestId('aside-vault-fixed')).toBeVisible()
      await scan(page, info.project.name, 'B4-input-both', scheme)
      await page.getByRole('checkbox', { name: 'Hermes 암호화 저장소(vault)' }).click()
      await scan(page, info.project.name, 'B4-input-aside-only', scheme)
    })

    test('login with the Aside row: two vaults, none picked, then one with the overwrite note', async ({ page }, info) => {
      await mockServer(page, 'B5')
      await page.goto(PAGE_PATH)
      await page.getByRole('checkbox', { name: 'Aside 금고' }).click()
      await page.getByLabel('이메일 주소').fill('tester@example.invalid')
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('aside-vault-error')).toBeVisible()
      await scan(page, info.project.name, 'B5-input-no-vault', scheme)
      await page.getByRole('combobox', { name: '넣을 금고' }).selectOption('a1b2c3d4')
      await expect(page.getByTestId('aside-overwrite')).toBeVisible()
      await scan(page, info.project.name, 'B5-input-overwrite', scheme)
    })

    test('login with the Aside row: the Aside app is not running', async ({ page }, info) => {
      await mockServer(page, 'B6')
      await page.goto(PAGE_PATH)
      await expect(page.getByRole('checkbox', { name: 'Aside 금고' })).toBeDisabled()
      await scan(page, info.project.name, 'B6-input', scheme)
    })

    test('login with the Aside row: done, the Aside line not written and its cache not cleaned', async ({ page }, info) => {
      await mockServer(page, 'B4', { successLines: { aside_vault: { saved: false, replaced: null, error: 'exists', cache_cleaned: false } } })
      await page.goto(PAGE_PATH)
      await page.getByRole('checkbox', { name: 'Aside 금고' }).click()
      await page.getByLabel('이메일 주소').fill('tester@example.invalid')
      await page.getByLabel('비밀번호', { exact: true }).fill('SECRET-CANARY-axe')
      await page.getByTestId('submit').click()
      await expect(page.getByTestId('done-store-aside_vault')).toHaveAttribute('data-status', 'failed')
      await scan(page, info.project.name, 'B4-done-partial', scheme)
    })

    test('login under enabled_stores [aside_vault]: one fixed Aside row, one vault account', async ({ page }, info) => {
      await mockServer(page, 'B7')
      await page.goto(PAGE_PATH)
      await expect(page.getByRole('checkbox', { name: 'Aside 금고' })).toBeDisabled()
      await scan(page, info.project.name, 'B7-input', scheme)
    })

    test('login under enabled_stores [aside_vault]: two vault accounts, none picked', async ({ page }, info) => {
      await mockServer(page, 'B8')
      await page.goto(PAGE_PATH)
      await expect(page.getByRole('combobox', { name: '넣을 금고' })).toBeVisible()
      await scan(page, info.project.name, 'B8-input', scheme)
    })

    test('login command page: the Hermes vault row and the Aside row turned on', async ({ page }, info) => {
      await mockServer(page, 'B9')
      await page.goto(PAGE_PATH)
      await page.getByRole('checkbox', { name: 'Aside 금고' }).click()
      await expect(page.getByRole('combobox', { name: '넣을 금고' })).toBeVisible()
      await scan(page, info.project.name, 'B9-input-aside-on', scheme)
    })

    test('end screen: submit time passed', async ({ page }, info) => {
      await mockServer(page, 'A', { openPatch: { submit_deadline_s: 2 } })
      await page.goto(PAGE_PATH)
      await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'deadline_passed', { timeout: 10_000 })
      await scan(page, info.project.name, 'end-timeout', scheme)
    })
  })
}

test.afterAll(async ({}, info) => {
  if (!rows.length) return
  const dir = path.resolve(import.meta.dirname, '../test-results/axe')
  await mkdir(dir, { recursive: true })
  await writeFile(path.join(dir, `${info.project.name}-${info.workerIndex}.json`), JSON.stringify(rows, null, 2))
})
