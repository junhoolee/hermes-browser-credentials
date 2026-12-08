import { expect, test, type Page } from '@playwright/test'
import { canary, clientSideState, mockServer, PAGE_PATH, SCENARIOS, type Mock } from './harness.ts'

const ORIGIN = `http://127.0.0.1:${process.env.E2E_PORT ?? 4719}`

/** Contract checks that hold on every screen test. */
async function commonChecks(page: Page, mock: Mock, secrets: string[] = []) {
  // 9.5: the page talked to the test server only.
  const foreign = mock.requests.filter((u) => !u.startsWith('data:') && new URL(u).origin !== ORIGIN)
  expect(foreign, 'requests to other hosts').toEqual([])
  // 9.6: nothing was blocked by the CSP.
  expect(await mock.cspViolations(), 'CSP violations').toEqual([])
  expect(mock.consoleLines.filter((l) => /Content Security Policy|Refused to/i.test(l)), 'CSP console errors').toEqual([])
  // 9.8: no horizontal scroll.
  const { sw, iw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }))
  expect(sw).toBeLessThanOrEqual(iw)
  // 9.3: no secret left anywhere on the client, in any request body, or in the console.
  if (secrets.length) {
    const state = await clientSideState(page)
    const bodies = mock.submits.map((s) => s.raw).join('\n') + mock.cancels.join('\n')
    const consoleText = mock.consoleLines.join('\n')
    for (const s of secrets) {
      expect(bodies.includes(s), 'secret in a request body').toBe(false)
      expect(state.includes(s), 'secret left in storage, cookie, URL, DOM or inputs').toBe(false)
      expect(consoleText.includes(s), 'secret in console').toBe(false)
    }
    expect(bodies).not.toContain('SECRET-CANARY')
  }
}

async function gotoPage(page: Page) {
  await page.goto(PAGE_PATH)
}

test.describe('scenario A: API key', () => {
  test('explains what, why, where and how; encrypts and saves', async ({ page }) => {
    const mock = await mockServer(page, 'A')
    await gotoPage(page)
    const main = page.locator('body')

    // (a) what
    await expect(page.getByTestId('kind-band')).toHaveText('API 키 입력 요청')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Exa API 키')
    await expect(page.getByLabel('API 키', { exact: true })).toBeVisible()
    await expect(main).toContainText('예: 3f9a0c2e71b44d0e9a58c1d27b6e0f4a')
    // (b) why and who
    await expect(main).toContainText('Exa 웹 검색 도구를 쓰려면 API 키가 필요합니다')
    await expect(page.getByTestId('requester')).toHaveText('Hermes(default 프로필) 안의 AI 모델이 작업 중에 위 이유를 적어 요청했습니다.')
    // (c) where: the storage list, .env on by default, the keychain off
    const env = page.getByTestId('store-env')
    await expect(page.getByRole('checkbox', { name: '설정 파일(.env)' })).toBeChecked()
    await expect(page.getByRole('checkbox', { name: 'Mac 키체인' })).not.toBeChecked()
    await expect(env.getByTestId('store-ident')).toHaveText('EXA_API_KEY')
    await expect(env.getByTestId('store-switch')).toHaveText('켜짐')
    await expect(page.getByTestId('store-keychain').getByTestId('store-switch')).toHaveText('꺼짐')
    await expect(main).toContainText('저장할 곳을 선택하세요.')
    await expect(page.getByLabel('저장할 프로필')).toHaveValue('default')
    // (e) time left and what happens next
    await expect(page.getByTestId('countdown')).toContainText(/남은 시간 [45]:\d\d/)
    await expect(main).toContainText('Hermes 구동중인 장비로 바로 전송')
    await expect(main).toContainText('값은 Slack을 거치지 않습니다.')
    await expect(main).toContainText('Slack 대화에는 저장 결과만 표시됩니다.')
    await expect(main).toContainText('이 링크는 한 번만 열립니다. 이 창을 닫거나 새로 고치면 다시 열 수 없습니다.')
    // Screen copy decisions 2026-11-30: the line about what happens when the time runs out is gone.
    await expect(main).not.toContainText('남은 시간이 끝나면 입력한 값을 지우고')
    await expect(page.getByTestId('timeout-note')).toHaveCount(0)
    // Copy review 2026-11-28: the route title, the encrypt notes, who-reads-it and AI-model notes are gone.
    await expect(page.getByTestId('destination-notes')).toHaveCount(0)
    await expect(main).not.toContainText('Hermes가 도는 컴퓨터')
    await expect(main).not.toContainText(['에이', '전트'].join(''))
    await expect(main).toContainText('프로필은 Hermes 안에서 설정과 저장소를 따로 쓰는 작업 공간입니다.')
    // The mismatch line stays empty while the requester's own profile is chosen.
    await expect(page.getByTestId('profile-mismatch')).toHaveText('')
    await page.getByLabel('저장할 프로필').selectOption('worker')

    const secret = canary('A')
    const input = page.getByLabel('API 키', { exact: true })
    await expect(input).toHaveAttribute('type', 'password')
    await expect(input).toHaveAttribute('autocomplete', 'off')
    await expect(input).toHaveAttribute('autocapitalize', 'none')
    await expect(input).toHaveAttribute('autocorrect', 'off')
    await expect(input).toHaveAttribute('spellcheck', 'false')
    await input.fill(`  ${secret}  `)
    await page.getByRole('button', { name: '보이기' }).click()
    await expect(input).toHaveAttribute('type', 'text')
    await page.getByRole('button', { name: '가리기' }).click()
    await page.getByTestId('submit').click()

    await expect(page.getByTestId('done-screen')).toBeVisible()
    const doneEnv = page.getByTestId('done-store-env')
    await expect(doneEnv).toHaveAttribute('data-status', 'saved')
    await expect(doneEnv).toContainText('설정 파일(.env)')
    await expect(doneEnv).toContainText('worker')
    await expect(doneEnv).toContainText('EXA_API_KEY')
    await expect(page.getByTestId('done-store-keychain')).toHaveCount(0)
    await expect(page.getByTestId('done-screen')).toContainText('이 창을 닫아도 됩니다.')
    await expect(page.getByTestId('live')).toHaveText('저장했습니다')
    await expect(page.locator('input')).toHaveCount(0)

    expect(mock.submits).toHaveLength(1)
    const sub = mock.submits[0]
    expect(Object.keys(sub.json).sort()).toEqual(['ciphertext', 'client_public_key', 'iv', 'sid', 'v'])
    expect(sub.json.sid).toBe(mock.sid)
    // Protocol 2: v is 2 and the plaintext carries the chosen stores (A.7). Whitespace trimmed, chosen profile sent.
    expect(sub.json.v).toBe(2)
    expect(sub.plaintext).toEqual({ kind: 'api_key', target_profile: 'worker', value: secret, stores: ['env'] })
    await commonChecks(page, mock, [secret])
  })

  test('empty submit shows the error next to the field and focuses it', async ({ page }) => {
    const mock = await mockServer(page, 'A')
    await gotoPage(page)
    await page.getByTestId('submit').click()
    const input = page.getByLabel('API 키', { exact: true })
    await expect(page.getByText('API 키를 입력하세요.')).toBeVisible()
    await expect(input).toBeFocused()
    await expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(mock.submits).toHaveLength(0)
    await commonChecks(page, mock)
  })

  test('storage_failed keeps the form, shows the error and allows a fresh resubmit', async ({ page }) => {
    const mock = await mockServer(page, 'A', {
      submitReplies: [
        { status: 422, body: { ok: false, error_code: 'storage_failed', message: '프로필 설정 파일에 쓰지 못했습니다.' } },
      ],
    })
    await gotoPage(page)
    const secret = canary('A2')
    await page.getByLabel('API 키', { exact: true }).fill(secret)
    await page.getByTestId('submit').click()

    const alert = page.getByRole('alert').filter({ hasText: '프로필 설정 파일에 쓰지 못했습니다.' })
    await expect(alert).toBeVisible()
    await expect(alert).toContainText('다시 보낼 수 있습니다.')
    await expect(page.getByTestId('credential-form')).toBeVisible()
    await expect(page.getByLabel('API 키', { exact: true })).toHaveValue(secret)

    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits).toHaveLength(2)
    const [a, b] = mock.submits.map((s) => s.json)
    expect(a.client_public_key).not.toBe(b.client_public_key)
    expect(a.iv).not.toBe(b.iv)
    expect(mock.submits[1].plaintext).toEqual({ kind: 'api_key', target_profile: 'default', value: secret, stores: ['env'] })
    await commonChecks(page, mock, [secret])
  })

  test('masked_value keeps the form, shows the server sentence and allows a fresh resubmit', async ({ page }) => {
    const masked = '가려진 값처럼 보여 저장하지 않았습니다. 원래 키 전체를 붙여 넣어 주세요.'
    const mock = await mockServer(page, 'A', {
      submitReplies: [{ status: 422, body: { ok: false, error_code: 'masked_value', message: masked } }],
    })
    await gotoPage(page)
    await page.getByLabel('API 키', { exact: true }).fill('sk-abc...wxyz')
    await page.getByTestId('submit').click()

    const alert = page.getByRole('alert').filter({ hasText: masked })
    await expect(alert).toBeVisible()
    await expect(alert).toContainText('다시 보낼 수 있습니다.')
    await expect(page.getByTestId('credential-form')).toBeVisible()
    await expect(page.getByLabel('API 키', { exact: true })).toHaveValue('sk-abc...wxyz')

    const secret = canary('A3')
    await page.getByLabel('API 키', { exact: true }).fill(secret)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits).toHaveLength(2)
    expect(mock.submits[0].plaintext).toEqual({ kind: 'api_key', target_profile: 'default', value: 'sk-abc...wxyz', stores: ['env'] })
    expect(mock.submits[1].plaintext).toEqual({ kind: 'api_key', target_profile: 'default', value: secret, stores: ['env'] })
    await commonChecks(page, mock, [secret])
  })
})

test.describe('scenario B: site login', () => {
  test('explains the vault destination and saves login + authenticator key', async ({ page }) => {
    const mock = await mockServer(page, 'B')
    await gotoPage(page)
    const main = page.locator('body')

    await expect(page.getByTestId('kind-band')).toHaveText('사이트 로그인 정보 입력 요청')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('예시 쇼핑몰 관리자')
    await expect(main).toContainText('쇼핑몰 관리자 페이지를 점검하려면 로그인 정보가 필요합니다')
    await expect(page.getByTestId('requester')).toHaveText('Hermes(worker 프로필) 안의 AI 모델이 작업 중에 위 이유를 적어 요청했습니다.')
    const vault = page.getByTestId('store-hermes_vault')
    await expect(vault.getByTestId('store-ident')).toHaveText('https://admin.example.com')
    await expect(vault.getByTestId('store-switch')).toHaveText('끌 수 없음')
    // Copy review 2026-11-28: the replace-rule sentences under the site address are gone.
    await expect(vault).not.toContainText('되돌릴 수 없게 지우고')
    await expect(vault).not.toContainText('아이디 종류가 이번과 달라도')
    await expect(page.getByLabel('저장할 프로필')).toHaveValue('worker')
    await expect(page.getByTestId('profile-mismatch')).toHaveText('')
    // Screen copy decisions 2026-11-30: the id type group has no help line and no description.
    await expect(page.getByRole('group', { name: '아이디 종류' })).toHaveAccessibleDescription('')
    await expect(main).not.toContainText('로그인할 때 쓰는 아이디의 형태를')

    // Choosing another profile than the requester's shows the mismatch line in a live region,
    // the route title follows the choice, and choosing the requester's profile again hides it.
    const mismatch = page.getByTestId('profile-mismatch')
    await expect(mismatch).toHaveAttribute('aria-live', 'polite')
    await page.getByLabel('저장할 프로필').selectOption('default')
    await expect(mismatch).toHaveText(
      '요청한 쪽은 worker 프로필입니다. default 프로필에 저장하면 worker 프로필의 Hermes는 이 값을 쓰지 못합니다. ' +
        '요청한 작업에 쓰려면 worker 프로필을 고르세요. ' +
        '그대로 보내면 요청한 AI 모델은 default 프로필에 저장했다는 결과만 받습니다.',
    )
    // Profile names inside the sentence are kept out of browser translation.
    await expect(mismatch.locator('[translate="no"]')).toHaveText(['worker', 'default', 'worker', 'worker', 'default'])
    await page.getByLabel('저장할 프로필').selectOption('worker')
    await expect(mismatch).toHaveText('')
    await expect(page.getByRole('radio', { name: '이메일' })).toBeChecked()
    await expect(page.getByLabel('이메일 주소')).toBeVisible()
    await expect(main).toContainText('예: admin@example.com')
    await expect(page.getByLabel('비밀번호', { exact: true })).toHaveAttribute('type', 'password')
    await expect(page.getByTestId('countdown')).toContainText('남은 시간')

    // Identifier type switches the label and example.
    await page.getByText('사용자 이름', { exact: true }).click()
    await expect(page.getByRole('textbox', { name: '사용자 이름', exact: true })).toBeVisible()
    await expect(main).toContainText('예: shop_admin')
    await page.getByText('이메일', { exact: true }).click()

    // The 2FA key field shows from the start (copy review 2026-11-28); its explanation sits behind a button.
    await expect(page.getByLabel('2차 인증 키(선택)')).toBeVisible()
    await expect(page.getByTestId('info-panel')).toBeHidden()

    const idSecret = canary('Bid')
    const pwSecret = canary('Bpw')
    const otpSecret = 'JBSWY3DP' + Array.from({ length: 16 }, () => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[Math.floor(Math.random() * 32)]).join('')
    await page.getByLabel('이메일 주소').fill(`${idSecret}@example.com`)
    await page.getByLabel('비밀번호', { exact: true }).fill(pwSecret)
    await page.getByLabel('2차 인증 키(선택)').fill(otpSecret.toLowerCase().replace(/(.{4})/g, '$1 '))
    await page.getByTestId('submit').click()

    await expect(page.getByTestId('done-screen')).toBeVisible()
    const doneVault = page.getByTestId('done-store-hermes_vault')
    await expect(doneVault).toHaveAttribute('data-status', 'saved')
    await expect(doneVault).toContainText('Hermes 암호화 저장소(vault)')
    await expect(doneVault).toContainText('worker')
    await expect(doneVault).toContainText('https://admin.example.com')
    await expect(page.getByTestId('done-screen').locator(':scope > ul:last-child > li')).toHaveText([
      '아이디와 비밀번호를 한 항목으로 저장했습니다.',
      '2차 인증 키도 같은 항목에 저장했습니다.',
      '이 창을 닫아도 됩니다.',
    ])
    await expect(page.locator('input')).toHaveCount(0)

    expect(mock.submits[0].plaintext).toEqual({
      kind: 'login',
      target_profile: 'worker',
      identifier_type: 'email',
      identifier: `${idSecret}@example.com`,
      password: pwSecret,
      otp_secret: otpSecret,
      stores: ['hermes_vault'],
    })
    await commonChecks(page, mock, [idSecret, pwSecret, otpSecret])
  })
})

// Protocol 2 storage list, secret form, saving state and store results (card t_ce4fbc04, criteria 4 and 5).
const A12_NEW = '새 항목입니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 값을 보낸 뒤 그 프로그램의 설정에서 직접 확인하세요.'
const A12_OVERWRITE = '이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.'
const A12_SAVING = '저장 중입니다. 이 창을 닫지 마세요.'
const A12_UNKNOWN = '이 화면은 저장 결과를 받지 못했습니다. Slack 대화의 결과 메시지를 확인하세요.'
const A12_ENV_OFF = 'Hermes는 이 키를 .env에서 읽습니다. 끄면 Hermes는 이번에 넣는 키를 쓰지 못하고, .env에 이미 값이 있으면 그 값은 바뀌지 않습니다.'

test.describe('storage list (protocol 2)', () => {
  test('fixed row: the only store of a kind is checked and cannot be switched off', async ({ page }) => {
    // secret: the Mac keychain; login: the Hermes vault (decision 3 of the plan).
    for (const [s, name] of [
      ['D', 'Mac 키체인'],
      ['B', 'Hermes 암호화 저장소(vault)'],
    ] as const) {
      const mock = await mockServer(page, s)
      await gotoPage(page)
      const box = page.getByRole('checkbox', { name })
      await expect(box).toBeChecked()
      await expect(box).toBeDisabled()
      await expect(page.getByRole('checkbox')).toHaveCount(1)
      // Copy review 2026-11-28: the 처음 상태 sentences are gone; the state line alone says the row is fixed.
      await expect(page.getByTestId('store-list')).not.toContainText('처음 상태')
      await expect(page.getByTestId('store-switch')).toHaveText('끌 수 없음')
      // With one fixed row there is nothing to choose, so the list does not ask the user to choose.
      await expect(page.locator('main')).not.toContainText('저장할 곳을 선택하세요.')
      // A screen reader hears why the box is dimmed: its state line describes it.
      await expect(box).toHaveAccessibleDescription('끌 수 없음')
      // A click on the box or its label changes nothing (force: the box is disabled, so Playwright would wait).
      await box.click({ force: true })
      await page.locator('label', { hasText: name }).click({ force: true })
      await expect(box).toBeChecked()
      await commonChecks(page, mock)
      await page.unrouteAll({ behavior: 'ignoreErrors' })
    }
  })

  test('switchable row: a 44px hit area around the 20px box; no "처음 상태" for a row nobody turned on', async ({ page }) => {
    const mock = await mockServer(page, 'A')
    await gotoPage(page)
    const box = page.getByRole('checkbox', { name: 'Mac 키체인' })
    await expect(box).not.toBeChecked()
    // No row says why it started on or off (copy review 2026-11-28): the box and "켜짐/꺼짐" say the state.
    await expect(page.getByTestId('store-list')).not.toContainText('처음 상태')
    await expect(page.getByTestId('store-list')).not.toContainText('켜 두었습니다')
    // Mouse clicks use viewport coordinates: bring the box on screen first.
    await box.scrollIntoViewIfNeeded()
    const b = (await box.boundingBox())!
    expect(Math.round(b.width)).toBe(20)
    // 11px outside the box on each side, and the gap up to the name, still switch it (20 + 2 x 12 = 44px).
    await page.mouse.click(b.x - 11, b.y + b.height / 2)
    await expect(box).toBeChecked()
    await page.mouse.click(b.x + b.width / 2, b.y - 11)
    await expect(box).not.toBeChecked()
    await page.mouse.click(b.x + b.width / 2, b.y + b.height + 11)
    await expect(box).toBeChecked()
    await page.mouse.click(b.x + b.width + 11, b.y + b.height / 2)
    await expect(box).not.toBeChecked()
    // The text-less label adds nothing to the name.
    await expect(page.getByRole('checkbox', { name: 'Mac 키체인', exact: true })).toHaveCount(1)
    await commonChecks(page, mock)
  })

  test("the agent's reason shows only as a captioned quote, never as a plain sentence", async ({ page }) => {
    const mock = await mockServer(page, 'D')
    await gotoPage(page)
    const reason = '잠금 해제 스크립트는 이 값을 Mac 키체인에서만 읽습니다'
    const quote = page.getByTestId('store-reason')
    await expect(quote.locator('figcaption')).toHaveText('AI 모델이 이 저장 위치에 적은 이유')
    await expect(quote.locator('blockquote')).toHaveText(`“${reason}”`)
    // The sentence occurs once on the page, and that once is inside the blockquote.
    const count = await page.evaluate((r) => document.body.innerText.split(r).length - 1, reason)
    expect(count).toBe(1)
    // The only element whose own text holds the sentence is that blockquote.
    const owners = await page.evaluate((r) => {
      const out: string[] = []
      for (const el of document.querySelectorAll('body *')) {
        const own = [...el.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.textContent).join('')
        if (own.includes(r)) out.push(el.tagName)
      }
      return out
    }, reason)
    expect(owners).toEqual(['BLOCKQUOTE'])
    // Plugin facts in the same row stay plain sentences, outside the quote.
    await expect(quote.locator('blockquote')).not.toContainText('이 Mac에 로그인한 사용자 계정')
    await commonChecks(page, mock)
  })

  test('saving: pressing send shows the A.12 saving line and disables send and cancel', async ({ page }) => {
    const mock = await mockServer(page, 'A', { holdSubmit: true })
    await gotoPage(page)
    const secret = canary('S')
    await page.getByLabel('API 키', { exact: true }).fill(secret)
    await page.getByTestId('submit').click()
    const saving = page.getByTestId('saving')
    await expect(saving).toBeVisible()
    await expect(saving).toContainText(A12_SAVING)
    await expect(saving).toHaveAttribute('role', 'status')
    await expect(page.getByTestId('submit')).toBeDisabled()
    await expect(page.getByTestId('submit')).toHaveText('저장 중…')
    await expect(page.getByRole('button', { name: '요청 거절', exact: true })).toBeDisabled()
    // The time left stays in view while saving (reader round 5, V3), and the storage list is frozen.
    await expect(page.getByTestId('countdown')).toBeVisible()
    await expect(page.getByTestId('countdown')).toContainText('남은 시간')
    // Nor is the deadline line, and the read-only field is dimmed by a ground-coloured fill (reader round 1, P8, P9).
    await expect(page.getByTestId('timeout-note')).toHaveCount(0)
    const field = page.getByLabel('API 키', { exact: true })
    await expect(field).toHaveAttribute('readonly', '')
    await expect(field).toHaveCSS('background-color', 'rgb(228, 233, 242)')
    await expect(page.getByRole('checkbox', { name: 'Mac 키체인' })).toBeDisabled()
    expect(mock.cancels).toHaveLength(0)
    mock.release()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    await commonChecks(page, mock, [secret])
  })

  test('switching off a needed store warns; api_key with .env off shows the A.12 warning', async ({ page }) => {
    const mock = await mockServer(page, 'A2')
    await gotoPage(page)
    const kc = page.getByRole('checkbox', { name: 'Mac 키체인' })
    const env = page.getByRole('checkbox', { name: '설정 파일(.env)' })
    await expect(kc).toBeChecked()
    await expect(page.getByTestId('store-warning-keychain')).toHaveText('')
    await kc.click()
    await expect(kc).not.toBeChecked()
    await expect(page.getByTestId('store-warning-keychain')).toHaveText(
      '끄면 이곳에서 이 값을 읽는 프로그램은 이번에 넣는 값을 쓰지 못하고, 이곳에 이미 값이 있으면 그 값은 바뀌지 않습니다.',
    )
    await kc.click()
    await env.click()
    await expect(page.getByTestId('store-warning-env')).toHaveText(A12_ENV_OFF)
    await expect(page.getByTestId('store-warning-env').locator('code')).toHaveText(['.env', '.env'])
    // With only the keychain on, no store is kept per profile, so the profile choice is hidden (plan 2.5).
    await expect(page.getByLabel('저장할 프로필')).toBeHidden()
    await commonChecks(page, mock)
  })

  test('api_key: the A.12 .env warning also shows when the agent left .env off', async ({ page }) => {
    const rows = structuredClone(SCENARIOS.A2.target.stores)
    rows[0] = { ...rows[0], selected: false, by: null }
    const mock = await mockServer(page, 'A2', { targetPatch: { stores: rows } })
    await gotoPage(page)
    await expect(page.getByRole('checkbox', { name: '설정 파일(.env)' })).not.toBeChecked()
    await expect(page.getByTestId('store-warning-env')).toHaveText(A12_ENV_OFF)
    await commonChecks(page, mock)
  })

  test('a reply lost while saving shows the A.12 result-unknown sentence', async ({ page }) => {
    const mock = await mockServer(page, 'A2', { submitReplies: [{ abort: true }] })
    await gotoPage(page)
    const secret = canary('U')
    await page.getByLabel('API 키', { exact: true }).fill(secret)
    await page.getByTestId('submit').click()
    const end = page.getByTestId('end-screen')
    await expect(end).toHaveAttribute('data-reason', 'result_unknown')
    await expect(end.locator('li').first()).toHaveText(A12_UNKNOWN)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('저장했는지 알 수 없습니다')
    await expect(page.getByTestId('submit')).toHaveCount(0)
    await commonChecks(page, mock, [secret])
  })

  test('storage_failed with result_unknown shows the same sentence and no resend', async ({ page }) => {
    const mock = await mockServer(page, 'D2', {
      submitReplies: [
        {
          status: 422,
          body: {
            ok: false,
            error_code: 'storage_failed',
            message: 'x',
            result_unknown: true,
            stores: [{ store: 'keychain', saved: null, replaced: null, error: 'store_timeout' }],
          },
        },
      ],
    })
    await gotoPage(page)
    const v = canary('RU')
    await page.getByLabel('비밀번호', { exact: true }).fill(v)
    await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill(v)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'result_unknown')
    await expect(page.getByTestId('end-screen')).toContainText(A12_UNKNOWN)
    await commonChecks(page, mock, [v])
  })

  test('a submit of a stored kind answered 410 deadline_passed shows result unknown, never "not sent"', async ({ page }) => {
    // The server says deadline_passed after a save when the submit window passed while saving and the save
    // ended retryable (browser_credentials/server.py _apply_save). The value was sent, and a keychain item may have
    // changed (main_touched), so the page must not show the timeout screen's "보내지 않았습니다" (reader round 6, X1).
    const mock = await mockServer(page, 'D2', {
      submitReplies: [
        { status: 410, body: { ok: false, error_code: 'deadline_passed', message: '제출 시간이 지났습니다. 새 링크를 요청하세요.' } },
      ],
    })
    await gotoPage(page)
    const v = canary('DP')
    await page.getByLabel('비밀번호', { exact: true }).fill(v)
    await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill(v)
    await page.getByTestId('submit').click()
    const end = page.getByTestId('end-screen')
    await expect(end).toHaveAttribute('data-reason', 'result_unknown')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('저장했는지 알 수 없습니다')
    await expect(end).toContainText(A12_UNKNOWN)
    await expect(end).not.toContainText('보내지 않았습니다')
    await expect(page.getByTestId('submit')).toHaveCount(0)
    expect(mock.submits).toHaveLength(1)
    await commonChecks(page, mock, [v])
  })

  test('every store off: the page does not send and says why', async ({ page }) => {
    const mock = await mockServer(page, 'A')
    await gotoPage(page)
    await page.getByRole('checkbox', { name: '설정 파일(.env)' }).click()
    await page.getByLabel('API 키', { exact: true }).fill(canary('N'))
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('stores-none')).toHaveText('저장 위치를 한 곳 이상 켜세요. 모두 끄면 보낼 수 없습니다.')
    await expect(page.getByRole('checkbox', { name: '설정 파일(.env)' })).toBeFocused()
    expect(mock.submits).toHaveLength(0)
    // Switching one on clears the message and sends.
    await page.getByRole('checkbox', { name: 'Mac 키체인' }).click()
    await expect(page.getByTestId('stores-none')).toHaveCount(0)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext?.stores).toEqual(['keychain'])
  })

  test('store_unavailable: nothing saved, the store is named, and switching it off lets the page resend', async ({ page }) => {
    const mock = await mockServer(page, 'A2', {
      submitReplies: [
        {
          status: 422,
          body: { ok: false, error_code: 'store_unavailable', message: 'x', stores: [{ store: 'keychain', reason: 'keychain_acl_denied' }] },
        },
      ],
    })
    await gotoPage(page)
    const secret = canary('SU')
    await page.getByLabel('API 키', { exact: true }).fill(secret)
    await page.getByTestId('submit').click()
    const alert = page.getByTestId('store-alert')
    await expect(alert).toContainText('아무 데도 저장하지 않았습니다')
    await expect(alert).toContainText('Mac 키체인: 이 키체인 항목의 접근 허용 목록에 /usr/bin/security가 없어서 Hermes가 이 항목의 값을 바꾸지 않습니다.')
    await expect(alert).toContainText('켠 저장 위치 가운데 지금 쓸 수 없는 곳이 있어서, 어디에도 쓰지 않았습니다.')
    await expect(alert).toContainText('그 저장 위치를 끄고 이 화면에서 다시 보내면 나머지 저장 위치에만 저장합니다.')
    await expect(alert).not.toContainText('원인을 고친 뒤')
    await expect(page.getByTestId('store-keychain').getByTestId('store-unavailable')).toContainText('지금은 Mac 키체인에 저장할 수 없습니다.')
    // What to do next is said once, in the alert by the send button, not again on the row.
    await expect(page.getByTestId('store-keychain').getByTestId('store-unavailable')).not.toContainText('칸을 끄면 나머지 저장 위치에만')
    // The page will not write the unavailable keychain, so only the .env overwrite warning stays by the send
    // button (UI re-review N1); the alert box speaks for the keychain.
    await expect(page.getByTestId('keychain-overwrite')).toHaveCount(0)
    await expect(page.getByTestId('env-exists')).toBeVisible()
    await expect(page.getByLabel('API 키', { exact: true })).toHaveValue(secret)
    await expect(page.getByTestId('countdown')).toBeVisible()
    await page.getByRole('checkbox', { name: 'Mac 키체인' }).click()
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits.map((x) => x.plaintext?.stores)).toEqual([['env', 'keychain'], ['env']])
    await commonChecks(page, mock, [secret])
  })

  test('partial save: the done screen says which store saved and which did not', async ({ page }) => {
    const mock = await mockServer(page, 'A2', {
      successLines: { keychain: { saved: false, replaced: null, error: 'keychain_write_failed', main_touched: false } },
    })
    await gotoPage(page)
    await page.getByLabel('API 키', { exact: true }).fill(canary('P'))
    await page.getByTestId('submit').click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('일부만 저장했습니다')
    await expect(page.getByTestId('done-store-env')).toHaveAttribute('data-status', 'saved')
    await expect(page.getByTestId('done-store-env')).toContainText('덮어썼습니다.')
    await expect(page.getByTestId('done-store-keychain')).toHaveAttribute('data-status', 'failed')
    // keychain_write_failed gets no cause line: it would only repeat the status line (reader round 1, P13).
    // The item held a value before (A2 exists: true) and no write reached it (main_touched false): reader round 2, S18.
    await expect(page.getByTestId('done-store-keychain')).toContainText('저장하지 못했고, 예전 값은 그대로입니다.')
    await expect(page.getByTestId('done-store-keychain')).not.toContainText('Mac 키체인에 쓰지 못했습니다.')
    await expect(page.getByTestId('done-screen')).toContainText('입력한 항목')
    await expect(page.getByTestId('done-screen')).not.toContainText('저장 결과는')
    await expect(page.getByTestId('done-screen')).toContainText('저장하지 못한 곳에만 다시 넣으려면 링크를 받은 Slack 대화에서 Hermes에게 다시 요청하세요.')
    await commonChecks(page, mock)
  })

  test('a deadline that passed while saving closes the page once the server answers', async ({ page }) => {
    const mock = await mockServer(page, 'A', {
      holdSubmit: true,
      openPatch: { submit_deadline_s: 3 },
      submitReplies: [
        { status: 422, body: { ok: false, error_code: 'store_unavailable', message: 'x', stores: [{ store: 'env', reason: 'bad_home' }] } },
      ],
    })
    await gotoPage(page)
    await page.getByLabel('API 키', { exact: true }).fill(canary('DL'))
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('saving')).toBeVisible()
    await page.waitForTimeout(3500)
    // Still saving: the page never closes itself while the server is writing. The time left stops at 0:00
    // and the typed value is kept until the server answers (reader round 5, V3).
    await expect(page.getByTestId('saving')).toBeVisible()
    await expect(page.getByTestId('countdown')).toContainText('남은 시간 0:00')
    await expect(page.getByTestId('timeout-note')).toHaveCount(0)
    await expect(page.getByLabel('API 키', { exact: true })).not.toHaveValue('')
    mock.release()
    await expect(page.getByTestId('end-screen')).toHaveAttribute('data-reason', 'deadline_passed')
  })
})

test.describe('scenario D: secret (a password kept only in the Mac keychain)', () => {
  test('names the keychain item, warns about the overwrite, compares the two entries', async ({ page }) => {
    const mock = await mockServer(page, 'D')
    await gotoPage(page)
    const main = page.locator('body')
    await expect(page.getByTestId('kind-band')).toHaveText('비밀번호 입력 요청')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Example Vault 비밀번호')
    const kc = page.getByTestId('store-keychain')
    await expect(kc.getByTestId('store-ident')).toHaveText('example-unlock-item')
    await expect(kc).toContainText('키체인 계정 이름 example-unlock-item')
    await expect(kc).toContainText('이 항목을 쓰는 곳: Example Vault 자동 잠금 해제 스크립트')
    // The overwrite warning sits right above the send button (copy review 2026-11-28), not in the row.
    await expect(page.getByTestId('send-notes').getByTestId('keychain-overwrite')).toHaveText(`Mac 키체인: ${A12_OVERWRITE}`)
    await expect(kc.getByTestId('keychain-overwrite')).toHaveCount(0)
    await expect(kc.getByTestId('keychain-new')).toHaveCount(0)
    await expect(kc).not.toContainText('읽을 수 있')
    await expect(kc).not.toContainText('쓰는 범위')
    // No profile choice on this screen (plan 3.1 / card 3.6).
    await expect(page.getByLabel('저장할 프로필')).toHaveCount(0)
    await expect(main).not.toContainText('저장할 프로필')

    const value = canary('D')
    const pw = page.getByLabel('비밀번호', { exact: true })
    const again = page.getByLabel('비밀번호 다시 입력', { exact: true })
    await expect(pw).toHaveAttribute('type', 'password')
    await expect(again).toHaveAttribute('type', 'password')
    // Screen copy decisions 2026-11-30: the confirm field has no help line, so nothing describes it before an error.
    await expect(again).toHaveAccessibleDescription('')
    await expect(main).not.toContainText('같은 값을 한 번 더 받아 두 칸을 비교합니다')
    await pw.fill(value)
    await again.fill(value + 'x')
    await page.getByTestId('submit').click()
    await expect(page.getByText('두 칸의 값이 다릅니다. 같은 비밀번호를 다시 입력하세요.')).toBeVisible()
    await expect(again).toBeFocused()
    expect(mock.submits).toHaveLength(0)

    await again.fill(value)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    const done = page.getByTestId('done-store-keychain')
    await expect(done).toHaveAttribute('data-status', 'saved')
    await expect(done).toContainText('덮어썼습니다.')
    await expect(done).toContainText('example-unlock-item')
    await expect(page.getByTestId('done-screen')).not.toContainText('화면에 다시 보여 주지 않습니다')
    expect(mock.submits[0].json.v).toBe(2)
    expect(mock.submits[0].plaintext).toEqual({ kind: 'secret', target_profile: 'default', value, stores: ['keychain'] })
    await commonChecks(page, mock, [value])
  })

  test('a space at either end is refused, not trimmed', async ({ page }) => {
    const mock = await mockServer(page, 'D')
    await gotoPage(page)
    await page.getByLabel('비밀번호', { exact: true }).fill(' SECRET-CANARY-space')
    await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill(' SECRET-CANARY-space')
    await page.getByTestId('submit').click()
    await expect(page.getByText('비밀번호의 맨 앞이나 맨 뒤에 공백이 있습니다.', { exact: false })).toBeVisible()
    expect(mock.submits).toHaveLength(0)
  })

  test('a new plugin item says no program reads that name yet', async ({ page }) => {
    const mock = await mockServer(page, 'D2')
    await gotoPage(page)
    const kc = page.getByTestId('store-keychain')
    await expect(kc.getByTestId('store-ident')).toHaveText('hermes-secure-input.backup-archive')
    await expect(kc).toContainText('키체인 계정 이름 hermes-secure-input')
    await expect(kc.getByTestId('keychain-new')).toHaveText(A12_NEW)
    await expect(page.getByTestId('keychain-overwrite')).toHaveCount(0)
    await expect(kc.getByTestId('store-reason')).toHaveCount(0)
    await commonChecks(page, mock)
  })
})

// Copy review 2026-11-28 (card t_c2d15b8c, 13): the 2FA key explanation opens by tap and by keyboard, never by hover.
test.describe('scenario B: 2차 인증 키 explanation', () => {
  const FIRST = '사이트에서 2단계 인증을 켤 때 QR 코드와 함께 보여 주는 설정 키입니다.'

  test('a tap or click on the button next to the label opens it, a second one closes it', async ({ page }, info) => {
    const mock = await mockServer(page, 'B')
    await gotoPage(page)
    const button = page.getByRole('button', { name: '2차 인증 키 설명' })
    const panel = page.getByTestId('info-panel')
    await expect(button).toHaveAttribute('aria-expanded', 'false')
    await expect(panel).toBeHidden()
    // Hovering does nothing.
    await button.hover()
    await expect(panel).toBeHidden()
    // A touch screen taps; a desktop clicks.
    if (info.project.use.hasTouch) await button.tap()
    else await button.click()
    await expect(button).toHaveAttribute('aria-expanded', 'true')
    await expect(panel).toBeVisible()
    await expect(panel).toContainText(FIRST)
    await expect(panel).toContainText('로그인할 때마다 받는 6자리 인증번호가 아닙니다.')
    // Screen copy decisions 2026-11-30: the overwrite line is gone; the panel keeps four lines.
    await expect(panel).not.toContainText('비워 두고 같은 아이디의 로그인을 덮어쓰면')
    await expect(panel.locator('code')).toHaveText('otpauth://totp/')
    // The 44px touch target (card body: 터치 대상 44px 이상).
    const b = (await button.boundingBox())!
    expect(Math.round(b.width)).toBeGreaterThanOrEqual(44)
    expect(Math.round(b.height)).toBeGreaterThanOrEqual(44)
    if (info.project.use.hasTouch) await button.tap()
    else await button.click()
    await expect(panel).toBeHidden()
    await commonChecks(page, mock)
  })

  test('the keyboard opens it with Enter or Space and closes it with Escape', async ({ page }) => {
    const mock = await mockServer(page, 'B')
    await gotoPage(page)
    const button = page.getByRole('button', { name: '2차 인증 키 설명' })
    const panel = page.getByTestId('info-panel')
    await button.focus()
    await page.keyboard.press('Enter')
    await expect(panel).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(panel).toBeHidden()
    await expect(button).toBeFocused()
    await page.keyboard.press('Space')
    await expect(panel).toBeVisible()
    await expect(button).toHaveAttribute('aria-controls', (await panel.getAttribute('id'))!)
    await commonChecks(page, mock)
  })
})

// docs/protocol.md 8.6 and 화면이 보여 줄 것: the two keychain password screens (card t_c2d15b8c, 12).
test.describe('keychain password and unlock', () => {
  test('first password: two new-password fields, compared here; only new_password is sent', async ({ page }) => {
    const mock = await mockServer(page, 'E')
    await gotoPage(page)
    await expect(page.getByTestId('kind-band')).toHaveText('키체인 비밀번호 입력 요청')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('키체인 비밀번호 바꾸기')
    await expect(page.getByTestId('keychain-file-name')).toHaveText('hermes-default')
    // No store rows, no profile choice, no current-password field while the password is the first one.
    await expect(page.getByTestId('store-list')).toHaveCount(0)
    await expect(page.getByLabel('저장할 프로필')).toHaveCount(0)
    await expect(page.getByLabel('지금 비밀번호', { exact: true })).toHaveCount(0)
    await expect(page.getByRole('button', { name: '요청 거절', exact: true })).toBeVisible()
    const v = canary('KC')
    await page.getByLabel('새 비밀번호', { exact: true }).fill(v)
    await page.getByLabel('새 비밀번호 확인', { exact: true }).fill(v + 'x')
    await page.getByTestId('submit').click()
    await expect(page.getByText('두 칸의 값이 다릅니다. 같은 비밀번호를 다시 입력하세요.')).toBeVisible()
    expect(mock.submits).toHaveLength(0)
    await page.getByLabel('새 비밀번호 확인', { exact: true }).fill(v)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('비밀번호를 바꿨습니다')
    await expect(page.getByTestId('done-screen')).toContainText('hermes-default')
    expect(mock.submits[0].plaintext).toEqual({ kind: 'keychain_password', target_profile: 'default', new_password: v })
    await commonChecks(page, mock, [v])
  })

  test('changed before: the current password is asked and sent', async ({ page }) => {
    const mock = await mockServer(page, 'E2')
    await gotoPage(page)
    const now = canary('KN')
    const next = canary('KX')
    await page.getByLabel('지금 비밀번호', { exact: true }).fill(now)
    await page.getByLabel('새 비밀번호', { exact: true }).fill(next)
    await page.getByLabel('새 비밀번호 확인', { exact: true }).fill(next)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext).toEqual({ kind: 'keychain_password', target_profile: 'default', new_password: next, current_password: now })
    await commonChecks(page, mock, [now, next])
  })

  test('a keychain that does not exist yet says the send makes it', async ({ page }) => {
    const mock = await mockServer(page, 'E', { targetPatch: { keychain_file: { name: 'hermes-default', exists: false, needs_current: false } } })
    await gotoPage(page)
    await expect(page.getByTestId('keychain-file-missing')).toHaveText('이 키체인은 아직 없습니다. 보내면 새 비밀번호로 만듭니다.')
    await commonChecks(page, mock)
  })

  test('unlock: one password field; a wrong password empties it and says why, then a resend unlocks', async ({ page }) => {
    const mock = await mockServer(page, 'F', { submitReplies: [{ status: 422, body: { ok: false, error_code: 'wrong_password', message: 'x' } }] })
    await gotoPage(page)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('키체인 잠금 해제')
    await expect(page.getByTestId('keychain-file-name')).toHaveText('hermes-default')
    const pw = page.getByLabel('비밀번호', { exact: true })
    const wrong = canary('KW')
    await pw.fill(wrong)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('credential-form').getByText('비밀번호가 맞지 않습니다. 다시 입력해 주세요.')).toBeVisible()
    await expect(pw).toHaveValue('')
    await expect(pw).toBeFocused()
    const right = canary('KR')
    await pw.fill(right)
    await page.getByTestId('submit').click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('잠금을 풀었습니다')
    expect(mock.submits.map((s) => s.plaintext)).toEqual([
      { kind: 'keychain_unlock', target_profile: 'default', password: wrong },
      { kind: 'keychain_unlock', target_profile: 'default', password: right },
    ])
    await commonChecks(page, mock, [wrong, right])
  })

  test('keychain_state_changed: the page says to ask for a new link and stops offering send', async ({ page }) => {
    const mock = await mockServer(page, 'E', {
      submitReplies: [{ status: 422, body: { ok: false, error_code: 'store_unavailable', message: 'x', reason: 'keychain_state_changed' } }],
    })
    await gotoPage(page)
    const v = canary('KS')
    await page.getByLabel('새 비밀번호', { exact: true }).fill(v)
    await page.getByLabel('새 비밀번호 확인', { exact: true }).fill(v)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('store-alert')).toContainText('링크를 연 뒤 키체인 상태가 바뀌어 아무것도 바꾸지 않았습니다. 새 링크를 요청하세요.')
    await expect(page.getByTestId('submit')).toBeDisabled()
    expect(mock.submits).toHaveLength(1)
    // The form stays open (the user can still reject), so the typed value is still in its field.
    await commonChecks(page, mock)
  })
})

// Copy review 2026-11-28 (card t_c2d15b8c, 6 and 13): a login id the site already has.
test.describe('login: an id already saved for the site', () => {
  test('overwrite allowed: the warning sits right above send, and the page sends', async ({ page }) => {
    const mock = await mockServer(page, 'B2')
    await gotoPage(page)
    const id = page.getByLabel('이메일 주소')
    await id.fill('other@example.com')
    await expect(page.getByTestId('login-overwrite')).toHaveCount(0)
    // Trimmed before comparing (protocol 3.1).
    await id.fill('  tester@example.com ')
    const warn = page.getByTestId('send-notes').getByTestId('login-overwrite')
    await expect(warn).toHaveText('이 아이디로 저장된 로그인이 있습니다. 보내면 덮어씁니다. 2차 인증 키 칸을 비워 두면 예전 2차 인증 키는 그대로 둡니다.')
    await expect(page.getByTestId('submit')).toBeEnabled()
    // Case sensitive: another case is another id.
    await id.fill('Tester@example.com')
    await expect(page.getByTestId('login-overwrite')).toHaveCount(0)
    await id.fill('tester@example.com')
    const pw = canary('B2')
    await page.getByLabel('비밀번호', { exact: true }).fill(pw)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits).toHaveLength(1)
    await commonChecks(page, mock, [pw])
  })

  test('overwrite not allowed: send is blocked and the page says how to get a new link', async ({ page }) => {
    const mock = await mockServer(page, 'B3')
    await gotoPage(page)
    await page.getByLabel('이메일 주소').fill('tester@example.com')
    await page.getByLabel('비밀번호', { exact: true }).fill(canary('B3'))
    const note = page.getByTestId('send-notes').getByTestId('login-blocked')
    await expect(note).toHaveText(
      '이 아이디로 저장된 로그인이 이미 있어 덮어쓸 수 없습니다. 덮어쓰려면 Hermes에게 덮어써도 된다고 말하고 다시 요청하게 하세요.',
    )
    await expect(page.getByTestId('submit')).toBeDisabled()
    // Another id sends.
    await page.getByLabel('이메일 주소').fill('new@example.com')
    await expect(page.getByTestId('login-blocked')).toHaveCount(0)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits).toHaveLength(1)
    await commonChecks(page, mock)
  })

  test('another profile chosen: the requesting profile’s ids say nothing (protocol 화면이 보여 줄 것)', async ({ page }) => {
    const mock = await mockServer(page, 'B3')
    await gotoPage(page)
    await page.getByLabel('이메일 주소').fill('tester@example.com')
    await expect(page.getByTestId('login-blocked')).toBeVisible()
    await page.getByLabel('저장할 프로필').selectOption('default')
    await expect(page.getByTestId('login-blocked')).toHaveCount(0)
    await expect(page.getByTestId('submit')).toBeEnabled()
    await commonChecks(page, mock)
  })
})

test.describe('api key: a store whose value the request may not overwrite', () => {
  test('the row says so and cannot be turned on; the other store still sends', async ({ page }) => {
    const mock = await mockServer(page, 'A3')
    await gotoPage(page)
    const env = page.getByRole('checkbox', { name: '설정 파일(.env)' })
    await expect(env).not.toBeChecked()
    await expect(env).toBeDisabled()
    await expect(page.getByTestId('store-env').getByTestId('store-overwrite-blocked')).toHaveText('이미 값이 있어 덮어쓸 수 없습니다.')
    await expect(env).toHaveAccessibleDescription(/이미 값이 있어 덮어쓸 수 없습니다/)
    // The plugin-owned keychain item goes to the profile keychain file (protocol 8.4).
    await expect(page.getByTestId('store-keychain').getByTestId('store-keychain-file')).toHaveText('hermes-default')
    await page.getByLabel('API 키', { exact: true }).fill(canary('A3'))
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    expect(mock.submits[0].plaintext?.stores).toEqual(['keychain'])
    await commonChecks(page, mock)
  })
})

// Card t_c2d15b8c, 13: on a 390x844 phone the overwrite warning and the send button are on screen together.
test.describe('overwrite warning position', () => {
  test('390x844: the warning is right above send and both fit in one screen', async ({ page }, info) => {
    test.skip(page.viewportSize()!.width !== 390, 'measured on the 390x844 phone only')
    const out: Record<string, unknown>[] = []
    for (const [s, id, fill] of [
      ['D', 'keychain-overwrite', null],
      ['A2', 'env-exists', null],
      ['B2', 'login-overwrite', 'tester@example.com'],
    ] as const) {
      const mock = await mockServer(page, s)
      await gotoPage(page)
      if (fill) await page.getByLabel('이메일 주소').fill(fill)
      const submit = page.getByTestId('submit')
      await submit.scrollIntoViewIfNeeded()
      const notes = page.getByTestId('send-notes')
      const warn = notes.getByTestId(id)
      const w = (await warn.boundingBox())!
      const n = (await notes.boundingBox())!
      const b = (await submit.boundingBox())!
      const vh = page.viewportSize()!.height
      // Both in the viewport at once; the warning is in the note list, and the list ends right above the button.
      expect(w.y).toBeGreaterThanOrEqual(0)
      expect(b.y + b.height).toBeLessThanOrEqual(vh)
      expect(w.y + w.height).toBeLessThanOrEqual(b.y)
      expect(b.y - (n.y + n.height)).toBeLessThan(40)
      out.push({ scenario: s, warning: id, project: info.project.name, viewport: `390x${vh}`,
        warning_top: Math.round(w.y), warning_bottom: Math.round(w.y + w.height), notes_bottom: Math.round(n.y + n.height),
        submit_top: Math.round(b.y), submit_bottom: Math.round(b.y + b.height),
        warning_to_submit_px: Math.round(b.y - (w.y + w.height)), notes_to_submit_px: Math.round(b.y - (n.y + n.height)) })
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      void mock
    }
    const dir = process.env.RECORDS_DIR
    if (dir) {
      const { mkdir, writeFile } = await import('node:fs/promises')
      await mkdir(dir, { recursive: true })
      await writeFile(`${dir}/overwrite-position-${info.project.name}.json`, JSON.stringify(out, null, 2) + '\n')
    }
  })
})

test.describe('scenario C: one-time code', () => {
  test('says the code is not stored and delivers it once', async ({ page }) => {
    const mock = await mockServer(page, 'C')
    await gotoPage(page)
    const main = page.locator('body')

    await expect(page.getByTestId('kind-band')).toHaveText('일회용 코드 입력 요청')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('accounts.example.com 일회용 코드')
    await expect(main).toContainText('accounts.example.com 로그인 도중 사이트가 일회용 코드를 요구했습니다')
    await expect(page.getByTestId('requester')).toHaveText('Hermes(default 프로필) 안의 AI 모델이 작업 중에 위 이유를 적어 요청했습니다.')
    await expect(main).toContainText('Hermes가 지금 진행 중인 accounts.example.com 로그인 화면에 한 번 입력하고 버립니다.')
    await expect(page.getByTestId('destination-notes')).toHaveCount(0)
    await expect(main).toContainText('일회용 코드는 어디에도 저장하지 않습니다.')
    // The code is not stored, so the Slack line must not speak of a "saved" result.
    await expect(main).toContainText('Slack 대화에는 전달 결과만 표시됩니다.')
    await expect(main).not.toContainText('저장 결과')
    await expect(page.getByLabel('저장할 프로필')).toHaveCount(0)
    await expect(page.getByRole('combobox')).toHaveCount(0)
    await expect(main).toContainText('예: 123456')
    await expect(main).toContainText('코드는 사이트에서 금방 만료되니 받은 즉시 보내세요.')
    await expect(page.getByTestId('countdown')).toContainText('남은 시간')

    const input = page.getByLabel('일회용 코드', { exact: true })
    await expect(input).toHaveAttribute('inputmode', 'numeric')
    await expect(input).toHaveAttribute('autocomplete', 'one-time-code')
    const code = String(10_000_000 + Math.floor(Math.random() * 89_999_999))
    await input.fill(`${code.slice(0, 4)}-${code.slice(4)} `)
    await page.getByTestId('submit').click()

    await expect(page.getByTestId('done-screen')).toBeVisible()
    await expect(page.getByTestId('done-screen')).toContainText('전달했습니다')
    await expect(page.getByTestId('done-screen')).toContainText('accounts.example.com 로그인 화면')
    await expect(page.getByTestId('done-screen').locator('li')).toHaveText([
      '코드를 Hermes에 넘겼습니다.',
      'Hermes가 곧바로 로그인 화면에 입력합니다.',
      '로그인이 됐는지, 코드가 틀렸는지는 이 화면에 나오지 않습니다. Slack 대화에서 확인하세요.',
      '일회용 코드는 어디에도 저장하지 않습니다.',
      '이 창을 닫아도 됩니다.',
    ])
    await expect(main).not.toContainText('저장 결과')
    expect(mock.submits[0].plaintext).toEqual({ kind: 'otp_code', code })
    await commonChecks(page, mock, [code])
  })
})

test.describe('end screens', () => {
  const expectEnd = async (page: Page, reason: string, heading: string) => {
    const end = page.getByTestId('end-screen')
    await expect(end).toBeVisible()
    await expect(end).toHaveAttribute('data-reason', reason)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading)
    await expect(page.locator('input, select, textarea')).toHaveCount(0)
    await expect(page.getByTestId('live')).toHaveText(heading)
  }

  test('already_opened', async ({ page }) => {
    const mock = await mockServer(page, 'A', { openReply: { status: 410, body: { ok: false, error_code: 'already_opened' } } })
    await gotoPage(page)
    await expectEnd(page, 'already_opened', '이미 열린 링크입니다')
    await commonChecks(page, mock)
  })

  // Any 403 on open is the general "cannot open" end (card t_c2d15b8c, 4.4); no field was shown, so the screen
  // only says where to ask for a new link (card t_e5f5a534 U2).
  test('a 403 on open shows the general cannot-open screen', async ({ page }) => {
    const mock = await mockServer(page, 'A', { openReply: { status: 403, body: { ok: false, error_code: 'forbidden', message: 'x' } } })
    await gotoPage(page)
    const end = page.getByTestId('end-screen')
    await expect(end).toBeVisible()
    await expect(end).toHaveAttribute('data-reason', 'unusable')
    await expect(end.locator('li')).toHaveText(['링크를 받은 Slack 대화에서 다시 요청하세요.'])
    await expect(page.locator('body')).not.toContainText('Tailscale 계정')
    await expect(page.locator('input, select, textarea')).toHaveCount(0)
    await commonChecks(page, mock)
  })

  test('reloading an opened page lands on already_opened', async ({ page }) => {
    const mock = await mockServer(page, 'A')
    await gotoPage(page)
    await expect(page.getByTestId('credential-form')).toBeVisible()
    await page.reload()
    await expectEnd(page, 'already_opened', '이미 열린 링크입니다')
    await expect(page.getByTestId('end-screen').locator('li')).toHaveText([
      '이 링크는 한 번만 열 수 있고, 이미 한 번 열렸습니다.',
      '지금 이 창에서는 값을 넣을 수 없습니다.',
      '먼저 연 창이 남아 있으면 그 창에서 계속 입력하세요.',
      '그 창을 닫았거나 새로 고쳤다면 새 링크가 필요합니다. 링크를 받은 Slack 대화에서 다시 요청하세요.',
      '직접 연 적이 없다면 다른 사람이 열었을 수 있습니다. 이 경우 값을 넣지 말고, 링크를 받은 Slack 대화에서 다시 요청하세요.',
    ])
    expect(mock.opened).toBe(2)
  })

  test('leaving an open form asks before unloading (the link cannot be reopened)', async ({ page }) => {
    await mockServer(page, 'A')
    await gotoPage(page)
    const input = page.getByLabel('API 키', { exact: true })
    await input.click()
    await page.keyboard.type('SECRET-CANARY-leave')
    const asked = new Promise<string>((resolve) => page.once('dialog', (d) => resolve(d.type())))
    await page.close({ runBeforeUnload: true })
    expect(await asked).toBe('beforeunload')
  })

  test('expired: an older reply without open_deadline_s names no number and does not repeat the heading', async ({ page }) => {
    const mock = await mockServer(page, 'B', { openReply: { status: 410, body: { error_code: 'expired' } } })
    await gotoPage(page)
    await expectEnd(page, 'expired', '열 수 있는 시간이 지났습니다')
    await expect(page.getByTestId('end-screen').locator('li')).toHaveText(['링크를 받은 Slack 대화에서 다시 요청하세요.'])
    await commonChecks(page, mock)
  })

  // The open window is a setting (open_timeout_seconds); the 410 reply names this request's (protocol 3.1).
  for (const [s, text] of [
    [60, '60초'],
    [90, '1분 30초'],
    [600, '10분'],
  ] as const) {
    test(`expired: the open window of the request (${s} s) is said as ${text}`, async ({ page }) => {
      const mock = await mockServer(page, 'B', { openReply: { status: 410, body: { ok: false, error_code: 'expired', open_deadline_s: s } } })
      await gotoPage(page)
      await expectEnd(page, 'expired', '열 수 있는 시간이 지났습니다')
      await expect(page.getByTestId('end-screen').locator('li').first()).toHaveText(`링크는 만든 뒤 ${text} 안에 열어야 합니다.`)
      await commonChecks(page, mock)
    })
  }

  test('countdown reaching 0 clears the input and closes the page, naming the submit window of the request', async ({ page }) => {
    const mock = await mockServer(page, 'A', { openPatch: { submit_deadline_s: 3 } })
    await gotoPage(page)
    const secret = canary('T')
    await page.getByLabel('API 키', { exact: true }).fill(secret)
    await expectEnd(page, 'deadline_passed', '제출 시간이 지났습니다')
    await expect(page.getByTestId('end-screen').locator('li').first()).toHaveText('값은 링크를 연 뒤 3초 안에 보내야 합니다.')
    expect(mock.submits).toHaveLength(0)
    await commonChecks(page, mock, [secret])
  })

  test('the clock starts from the submit window of the request and warns once', async ({ page }) => {
    await page.clock.install()
    const mock = await mockServer(page, 'A', { openPatch: { submit_deadline_s: 600 } })
    await gotoPage(page)
    await expect(page.getByTestId('countdown')).toContainText('남은 시간 10:00')
    await expect(page.getByTestId('countdown')).toHaveAttribute('data-urgent', 'false')
    // warnAt: 60 s left for windows of 120 s and more (duration.ts).
    await page.clock.fastForward(540_000)
    await expect(page.getByTestId('countdown')).toHaveAttribute('data-urgent', 'true')
    await expect(page.getByTestId('live')).toHaveText('남은 시간이 60초입니다.')
    await commonChecks(page, mock)
  })

  test('too_many_attempts', async ({ page }) => {
    const mock = await mockServer(page, 'C', {
      submitReplies: [{ status: 429, body: { ok: false, error_code: 'too_many_attempts', message: '시도 횟수를 넘었습니다.' } }],
    })
    await gotoPage(page)
    await page.getByLabel('일회용 코드', { exact: true }).fill('123456')
    await page.getByTestId('submit').click()
    await expectEnd(page, 'too_many_attempts', '시도 횟수를 넘었습니다')
    await commonChecks(page, mock)
  })

  test('cancel asks once, then tells the server and closes', async ({ page }) => {
    const mock = await mockServer(page, 'B')
    await gotoPage(page)
    const secret = canary('X')
    await page.getByLabel('비밀번호', { exact: true }).fill(secret)
    await page.getByRole('button', { name: '요청 거절', exact: true }).click()
    await expect(page.getByText('요청을 거절할까요? 이 링크는 다시 열 수 없습니다.')).toBeVisible()
    await page.getByRole('button', { name: '요청 거절하기' }).click()
    await expectEnd(page, 'cancelled', '요청을 거절했습니다')
    await expect(page.getByTestId('end-screen').locator('li')).toHaveText([
      '아무 값도 보내지 않았습니다.',
      '나중에 다시 넣으려면 링크를 받은 Slack 대화에서 Hermes에게 다시 요청하세요.',
      '이 창을 닫아도 됩니다.',
    ])
    expect(mock.cancels).toEqual([JSON.stringify({ sid: mock.sid })])
    expect(mock.submits).toHaveLength(0)
    await commonChecks(page, mock, [secret])
  })

  test('a request the user made by command: no Hermes-only lines, and the command way to ask again', async ({ page }) => {
    const mock = await mockServer(page, 'B', { openPatch: { requester: { type: 'user', profile: 'worker' } } })
    await gotoPage(page)
    const main = page.locator('body')
    await expect(page.getByTestId('requester')).toHaveText('본인이 명령으로 직접 요청했습니다(worker 프로필).')
    await expect(main).not.toContainText('AI 모델')
    // A user command: the mismatch line says what to pick and has no result-only sentence.
    await page.getByLabel('저장할 프로필').selectOption('default')
    await expect(page.getByTestId('profile-mismatch')).toHaveText(
      '요청한 쪽은 worker 프로필입니다. default 프로필에 저장하면 worker 프로필의 Hermes는 이 값을 쓰지 못합니다. ' +
        'worker 프로필에서 쓰려면 worker 프로필을 고르세요.',
    )
    await page.getByRole('button', { name: '요청 거절', exact: true }).click()
    await page.getByRole('button', { name: '요청 거절하기' }).click()
    await expectEnd(page, 'cancelled', '요청을 거절했습니다')
    await expect(page.getByTestId('end-screen').locator('li')).toHaveText([
      '아무 값도 보내지 않았습니다.',
      '나중에 다시 넣으려면 링크를 띄울 때 보낸 명령을 같은 대화에 다시 보내세요.',
      '이 창을 닫아도 됩니다.',
    ])
    await commonChecks(page, mock)
  })
})

test.describe('secret: an allow-list item names the default keychain (protocol 3.1)', () => {
  test('the input and saved screens show "키체인 이름" with the default keychain name', async ({ page }) => {
    const mock = await mockServer(page, 'D')
    await gotoPage(page)
    const row = page.getByTestId('store-keychain')
    await expect(row.getByText('키체인 이름', { exact: true })).toBeVisible()
    await expect(row.getByTestId('store-keychain-file')).toHaveText('example-keychain')
    const value = canary('D-default-keychain')
    await page.getByLabel('비밀번호', { exact: true }).fill(value)
    await page.getByLabel('비밀번호 다시 입력', { exact: true }).fill(value)
    await page.getByTestId('submit').click()
    await expect(page.getByTestId('done-screen')).toBeVisible()
    await expect(page.getByTestId('done-store-keychain')).toContainText('키체인 이름')
    await expect(page.getByTestId('done-store-keychain')).toContainText('example-keychain')
    await commonChecks(page, mock, [value])
  })

  test('an older server without the field shows no keychain name line', async ({ page }) => {
    await mockServer(page, 'D3')
    await gotoPage(page)
    await expect(page.getByTestId('store-keychain').getByTestId('store-keychain-file')).toHaveCount(0)
  })
})

test.describe('keychain password: the help under the new password (screen copy decisions 2026-11-30)', () => {
  test('says the new password typed here is not kept, and nothing about going back to the profile name', async ({ page }) => {
    await mockServer(page, 'E')
    await gotoPage(page)
    const main = page.locator('body')
    await expect(main).toContainText('여기 넣는 새 비밀번호는 Hermes가 어디에도 적어 두지 않습니다. 잊으면 이 키체인에 든 값을 꺼낼 수 없습니다.')
    await expect(main).not.toContainText('바꾼 비밀번호')
    await expect(main).not.toContainText('비밀번호를 프로필 이름으로 되돌리면')
  })
})
