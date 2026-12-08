// Every user-facing sentence lives here so wording stays consistent across
// the input, done and end screens. One fact per sentence.
//
// Text between backticks is a literal name (a file, a command) and is drawn in the code face
// by the components (see Literal in form-parts.tsx); the backticks themselves are not shown.

import { formatDurationKo } from './duration'
import { choiceById, vaultLabel } from './unlock'
import {
  RETRYABLE,
  type EndReason,
  type Kind,
  type OpenResponse,
  type StoreName,
  type StoreResult,
  type SubmitResult,
  type UnavailableStore,
} from './types'

export const KIND_NAME: Record<Kind, string> = {
  api_key: 'API 키',
  login: '사이트 로그인 정보',
  otp_code: '일회용 코드',
  secret: '비밀번호',
  keychain_password: '키체인 비밀번호',
  keychain_unlock: '키체인 비밀번호',
  bitwarden_unlock: 'Bitwarden 마스터 비밀번호',
  aside_unlock: 'Aside 비밀번호',
  macos_login_password: 'Mac 로그인 비밀번호',
}

/** A shorter band where the usual one would push the timer to a second line at phone width (390px). */
const SHORT_BAND: Partial<Record<Kind, string>> = { bitwarden_unlock: 'Bitwarden 비밀번호 요청' }

export const requestBand = (kind: Kind) => SHORT_BAND[kind] ?? `${KIND_NAME[kind]} 입력 요청`

export type Requester = OpenResponse['requester']

export function requesterText(r: Requester): string {
  return r.type === 'agent'
    ? `Hermes(${r.profile} 프로필) 안의 AI 모델이 작업 중에 위 이유를 적어 요청했습니다.`
    : `본인이 명령으로 직접 요청했습니다(${r.profile} 프로필).`
}

export const ENV_FILE = '설정 파일(.env)'
export const VAULT = 'Hermes 암호화 저장소(vault)'
export const KEYCHAIN = 'Mac 키체인'
/** The Aside browser's password vault (protocol 9.4), as a store row and as the name of the vault choice. */
export const ASIDE_VAULT = 'Aside 금고'
/** The Bitwarden vault Hermes uses (contract 6-1): a login row of the same part as the Aside vault row. */
export const BITWARDEN = 'Bitwarden'

export const STORE_NAME: Record<StoreName, string> = {
  env: ENV_FILE,
  hermes_vault: VAULT,
  aside_vault: ASIDE_VAULT,
  bitwarden: BITWARDEN,
  keychain: KEYCHAIN,
}

/** The machine running Hermes, in the words of the 2026-11-28 copy review. */
export const HERMES_MACHINE = 'Hermes 구동중인 장비'

// ---------------------------------------------------------------------------
// Fixed sentences (plan appendix A.12, docs/protocol.md 13). Written exactly as there.
// ---------------------------------------------------------------------------
export const A12 = {
  newItem: '새 항목입니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 값을 보낸 뒤 그 프로그램의 설정에서 직접 확인하세요.',
  overwrite: '이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.',
  saving: '저장 중입니다. 이 창을 닫지 마세요.',
  resultUnknown: '이 화면은 저장 결과를 받지 못했습니다. Slack 대화의 결과 메시지를 확인하세요.',
  envOff: 'Hermes는 이 키를 `.env`에서 읽습니다. 끄면 Hermes는 이번에 넣는 키를 쓰지 못하고, `.env`에 이미 값이 있으면 그 값은 바뀌지 않습니다.',
} as const

/** Strip the backticks: the sentence as a reader sees it. */
export const plainText = (s: string) => s.replace(/`/g, '')

// ---------------------------------------------------------------------------
// Store failure words of plan appendix A.4 and docs/protocol.md 10 (closed list). Every word has its own
// sentence; an unknown word falls back to a general sentence, so no other program's text reaches the screen.
// ---------------------------------------------------------------------------
export const REASON_TEXT: Record<string, string> = {
  store_timeout: '정해진 시간 안에 확인이 끝나지 않았습니다.',
  keychain_unavailable: `${HERMES_MACHINE}에서 키체인에 접근하지 못했습니다.`,
  keychain_timeout: 'Mac 키체인이 5초 안에 답하지 않았습니다.',
  keychain_acl_denied:
    "이 키체인 항목의 접근 허용 목록에 `/usr/bin/security`가 없어서 Hermes가 이 항목의 값을 바꾸지 않습니다. 접근 설정이 '모든 프로그램 허용'인 항목의 값도 Hermes는 바꾸지 않습니다.",
  keychain_name_invalid: '키체인 항목 이름이 이름 규칙에 맞지 않습니다.',
  keychain_value_unsupported:
    'Mac 키체인에는 영문, 숫자, 기호와 가운데 공백으로 된 1,024자 이하의 값만 넣을 수 있습니다. 맨 앞과 맨 뒤에는 공백을 둘 수 없습니다.',
  keychain_line_too_long: '값이 너무 길어 Mac 키체인에 넣지 못합니다.',
  keychain_write_failed: 'Mac 키체인에 쓰지 못했습니다.',
  keychain_verify_failed: 'Mac 키체인에 쓴 값을 다시 읽어 보니 넣은 값과 달랐습니다.',
  keychain_locked:
    '키체인이 잠겨 있고 비밀번호가 바뀌어 Hermes가 스스로 열 수 없습니다. Hermes에게 키체인 잠금 해제를 요청하거나, 키체인 저장을 끄고 다시 보내세요.',
  keychain_create_failed: '이 프로필의 키체인 파일을 만들지 못했습니다.',
  keychain_password_unsupported: '키체인 비밀번호 규칙에 맞지 않습니다.',
  keychain_state_changed: '링크를 연 뒤 키체인 상태가 바뀌어 아무것도 바꾸지 않았습니다. 새 링크를 요청하세요.',
  keychain_missing: '키체인 파일이 없어 열지 못했습니다. 아무것도 바뀌지 않았습니다.',
  wrong_password: '비밀번호가 맞지 않습니다. 다시 입력해 주세요.',
  would_overwrite: '이미 값이 있어 저장하지 않았습니다.',
  otp_keep_failed: '예전 2차 인증 키를 옮기지 못해 저장하지 않았습니다. 예전 로그인은 그대로 있습니다. 2차 인증 키를 직접 넣어 다시 보내세요.',
  invalid_env_var: '변수 이름이 Hermes의 이름 규칙에 맞지 않습니다.',
  invalid_value: '값이 한 줄의 영문, 숫자, 기호가 아닙니다.',
  env_write_failed: '설정 파일(.env)에 쓰지 못했습니다. 파일은 저장하기 전 그대로입니다.',
  bad_home: '이 프로필의 폴더를 찾지 못했습니다.',
  env_not_writable: 'Hermes가 이 변수를 이 방법으로 바꾸지 못하게 막아 두었습니다.',
  masked_value: '가려진 값처럼 보여 저장하지 않았습니다.',
  verify_failed: '설정 파일(.env)에 쓴 값을 다시 읽어 보니 넣은 값과 달랐습니다. 파일은 저장하기 전으로 되돌렸습니다.',
  invalid_identifier_type: '아이디 종류가 올바르지 않습니다.',
  vault_rejected: 'Hermes 암호화 저장소가 이 항목을 받지 않았습니다.',
  unsupported_kind: '이 종류의 값을 저장하는 방법이 없습니다.',
  internal_error: '저장하는 도중 예상하지 못한 오류가 났습니다.',
  no_result: '저장 결과를 받지 못했습니다.',
  // The Aside vault (docs/protocol.md 9.4, 10). Something Hermes can do is put as a request to Hermes.
  aside_not_found: `${HERMES_MACHINE}에서 Aside를 찾지 못했습니다.`,
  no_vault_account: 'Aside에 금고가 연결된 프로필이 없습니다.',
  unknown_vault: '고른 Aside 금고를 찾지 못했습니다.',
  aside_not_running: 'Aside 앱이 떠 있지 않습니다.',
  busy: '다른 Aside 금고 작업이 진행 중이어서 쓰지 않았습니다.',
  vault_locked: 'Aside 금고가 잠겨 있어 쓰지 않았습니다. Hermes에게 Aside 금고 잠금 해제를 요청하세요.',
  vault_state_unknown: 'Aside 금고가 잠겼는지 알 수 없어 쓰지 않았습니다.',
  exists: 'Aside 금고에 같은 아이디의 항목이 있어 쓰지 않았습니다. 덮어쓰려면 Hermes에게 덮어써도 된다고 말하고 다시 요청하세요.',
  ambiguous: 'Aside 금고에 같은 아이디의 항목이 둘 이상이라 쓰지 않았습니다. Aside 금고에서 정리하세요.',
  deadline: '시간이 모자라 Aside 금고에 쓰지 않았습니다.',
  unknown: 'Aside 금고에서 직접 확인하세요.',
  wrong_vault: '고른 금고가 아닌 다른 Aside 금고에 저장된 기록이 있습니다. Aside 금고에서 직접 확인하세요.',
}

export const reasonText = (word: string | null | undefined) =>
  (word && REASON_TEXT[word]) || '저장 위치가 이유를 알려 주지 않았습니다.'

// ---------------------------------------------------------------------------
// The storage list (plan 4.1): one row per store the kind can use. A row says only which store it is, whether
// it is on, the name of the target, and the facts of this request (an existing item, an overwrite, the reason the
// AI model gave); the page no longer describes who reads each store (copy review 2026-11-28).
// ---------------------------------------------------------------------------
export const STORES = {
  heading: '저장 위치',
  /** Shown when the user can switch stores on and off. A screen whose rows are all fixed says nothing here. */
  choose: '저장할 곳을 선택하세요.',
  noneOn: '저장 위치를 한 곳 이상 켜세요. 모두 끄면 보낼 수 없습니다.',
  reasonCaption: 'AI 모델이 이 저장 위치에 적은 이유',
  identCaption: {
    env: '변수 이름',
    hermes_vault: '사이트 주소',
    aside_vault: '사이트 주소',
    bitwarden: '사이트 주소',
    keychain: '키체인 항목 이름',
  } as Record<StoreName, string>,
  /** One line under a row's name, for a store that needs it (contract 6-1). */
  description: { bitwarden: 'Bitwarden 금고의 로그인 항목으로 저장합니다' } as Partial<Record<StoreName, string>>,
  accountCaption: '키체인 계정 이름',
  /** The profile keychain file a plugin-owned item goes to (protocol 8.4). */
  keychainFileCaption: '키체인 이름',
  /**
   * A listed item (plan 3.2, rule 3): the user put it on the plugin's allow-list under this label. It is called
   * an existing item only when the keychain has it (row `exists` true); otherwise the send creates it (R3-4).
   */
  listedLabel: (l: string, exists: boolean | null) => (exists === true ? `기존 항목입니다: ${l}` : `허용 목록 항목: ${l}`),
  /** Keychain row on, listed, and the keychain has no item of that name (row `exists` false): the send creates it (R3-4). */
  listedMissing:
    '허용 목록에 적힌 이름의 항목이 키체인에 아직 없습니다. 보내면 이 이름으로 새 항목을 만듭니다. 보내기 전에, 허용 목록에 적은 키체인 항목 이름과 키체인 계정 이름이 맞는지 확인하세요.',
  usedBy: (u: string) => `이 항목을 쓰는 곳: ${u}`,
  envExists: '이 변수에는 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다.',
  /** A row whose target has a value the request does not allow to overwrite (protocol 화면이 보여 줄 것). */
  overwriteBlocked: '이미 값이 있어 덮어쓸 수 없습니다.',
  keychainNameMissing: '이 키의 키체인 항목 이름을 정하지 못했습니다.',
  unavailable: (s: StoreName) => `지금은 ${STORE_NAME[s]}에 저장할 수 없습니다.`,
  unavailableNext: (fixed: boolean, s: StoreName) =>
    fixed ? '원인을 고친 뒤 보내세요.' : `${STORE_NAME[s]} 칸을 끄면 나머지 저장 위치에만 저장할 수 있습니다.`,
  /** The page-level warning when an agent-marked store is off (plan 2.4). Not used for api_key's .env (A.12 covers it). */
  neededOff: (_s: StoreName) => '끄면 이곳에서 이 값을 읽는 프로그램은 이번에 넣는 값을 쓰지 못하고, 이곳에 이미 값이 있으면 그 값은 바뀌지 않습니다.',
}

/** A login whose id is already saved for this site (protocol 3.1 `existing_identifiers`, 화면이 보여 줄 것). */
export const LOGIN_EXISTS = {
  overwrite: '이 아이디로 저장된 로그인이 있습니다. 보내면 덮어씁니다. 2차 인증 키 칸을 비워 두면 예전 2차 인증 키는 그대로 둡니다.',
  blocked: (r: Requester) =>
    [
      '이 아이디로 저장된 로그인이 이미 있어 덮어쓸 수 없습니다.',
      r.type === 'agent'
        ? '덮어쓰려면 Hermes에게 덮어써도 된다고 말하고 다시 요청하게 하세요.'
        : '덮어쓰려면 명령 끝에 `--overwrite`를 붙여 다시 보내세요.',
    ].join(' '),
}

export type Destination = {
  /** Short title of the last route step. */
  title: string
  /** How Hermes will use the value. */
  use: string
}

/** The last route step for a one-time code (unchanged since protocol 1: a code is never stored). */
export function destination(open: OpenResponse): Destination {
  const t = open.target
  return {
    title: `${t.site ?? ''} 로그인 화면에 한 번 입력`,
    use: `Hermes가 지금 진행 중인 ${t.site ?? ''} 로그인 화면에 한 번 입력하고 버립니다.`,
  }
}

export const NOT_STORED = '일회용 코드는 어디에도 저장하지 않습니다.'

export const ROUTE = {
  encrypt: {
    title: '이 기기에서 암호화',
    body: [] as string[],
  },
  transfer: {
    title: `${HERMES_MACHINE}로 바로 전송`,
    body: ['값은 Slack을 거치지 않습니다.'],
  },
  /** One-time codes are not stored, so their Slack line says delivered, not saved. */
  slackNote: (kind: Kind) =>
    kind === 'otp_code' ? 'Slack 대화에는 전달 결과만 표시됩니다.' : 'Slack 대화에는 저장 결과만 표시됩니다.',
}

/** The two keychain file screens (protocol 8.6, 화면이 보여 줄 것). Kept short: title, keychain, fields. */
export const KEYCHAIN_FILE = {
  title: { keychain_password: '키체인 비밀번호 바꾸기', keychain_unlock: '키체인 잠금 해제' } as Record<
    'keychain_password' | 'keychain_unlock',
    string
  >,
  nameTerm: '키체인 이름',
  /** keychain_password with `exists` false: the submit makes the keychain. */
  missing: '이 키체인은 아직 없습니다. 보내면 새 비밀번호로 만듭니다.',
  currentLabel: '지금 비밀번호',
  newLabel: '새 비밀번호',
  newHelp: [
    '한글과 앞뒤 공백은 쓸 수 없습니다.',
    '여기 넣는 새 비밀번호는 Hermes가 어디에도 적어 두지 않습니다. 잊으면 이 키체인에 든 값을 꺼낼 수 없습니다.',
  ],
  confirmLabel: '새 비밀번호 확인',
  passwordLabel: '비밀번호',
  done: { password_changed: '비밀번호를 바꿨습니다', unlocked: '잠금을 풀었습니다' } as Record<'password_changed' | 'unlocked', string>,
}

/**
 * bitwarden_unlock and aside_unlock (protocol 2, 화면이 보여 줄 것): title, purpose, the vault (Aside), one password
 * field and who does not keep the password. No letter rule: the password is sent exactly as typed (protocol 1.3).
 */
export const UNLOCK = {
  title: { bitwarden_unlock: 'Bitwarden 잠금 해제', aside_unlock: 'Aside 금고 잠금 해제' } as Record<'bitwarden_unlock' | 'aside_unlock', string>,
  passwordLabel: { bitwarden_unlock: '마스터 비밀번호', aside_unlock: 'Aside 비밀번호' } as Record<'bitwarden_unlock' | 'aside_unlock', string>,
  notKept: {
    bitwarden_unlock: 'Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Bitwarden 잠금 해제에만 씁니다.',
    aside_unlock: 'Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Aside 금고 잠금 해제에만 씁니다.',
  } as Record<'bitwarden_unlock' | 'aside_unlock', string>,
  /** The name of the vault choice, and of the line that names the only vault. */
  vaultLabel: ASIDE_VAULT,
  /** The empty first option of the vault choice when nothing is picked yet. */
  vaultPlaceholder: '금고를 고르세요',
  /** The done screen: the password went to Hermes; whether the vault opened is said in Slack (protocol 3.2). */
  done: ['비밀번호를 Hermes에 넘겼습니다.', '잠금 해제 결과는 Slack 대화에서 알려 드립니다.'],
}

/** The login's Aside vault row (protocol 3.1, 9.4, 13). */
export const ASIDE = {
  /** Above the send button while the row is on and the server would let it overwrite (target.aside.overwrite). */
  overwrite: `${ASIDE_VAULT}: 같은 아이디의 로그인이 있으면 덮어씁니다.`,
  noVault: 'Aside 금고를 고르세요.',
  /** The caption of the vault inside the Aside row, whose own name is already Aside 금고. */
  rowVaultLabel: '넣을 금고',
  replaced: '같은 아이디 항목의 비밀번호를 덮어썼습니다.',
  otpNotSaved: 'Aside 금고에는 2차 인증 키를 넣지 않았습니다.',
  cacheLeft: 'Aside 브라우저 캐시에서 이번 저장이 남긴 파일을 지우지 못했습니다.',
  residue: 'Aside 브라우저의 세션 파일에 이번에 넣은 값이 남아 있을 수 있습니다.',
}

export const NATIVE = {
  title: 'Mac 로그인 비밀번호 전달',
  appLabel: '대상 앱',
  review: '입력 전 캡처입니다. 앱 이름과 아래 창을 직접 보고, 지금 요청한 창이 맞는지 판단하세요. 다르거나 확신이 없으면 요청을 거절하세요.',
  imageAlt: '입력 전 대상 창 캡처',
  loading: '이 요청의 캡처를 확인하는 중…',
  previewFailed: '이 요청의 캡처를 확인하지 못했거나 시간이 지났습니다. 비밀번호를 받지 않습니다. 요청을 거절하세요.',
  notStored: 'Mac 로그인 비밀번호, 저장하지 않고 이 창에 한 번 전달',
  passwordLabel: 'Mac 로그인 비밀번호',
  passwordInvalid: '비밀번호는 1~1,024자로 입력하세요. 줄바꿈과 NUL 문자는 사용할 수 없습니다.',
  confirmation: '버튼을 누르면 위 캡처의 창이 맞다고 직접 확인한 것으로 보고, 비밀번호를 이 기기에서 암호화해 그 창에 한 번 전달합니다.',
  submit: '확인한 창에 한 번 전달',
}

export const FORM = {
  heading: '입력',
  profileLabel: '저장할 프로필',
  /** What a profile is. */
  profileHelp: ['프로필은 Hermes 안에서 설정과 저장소를 따로 쓰는 작업 공간입니다.'],
  /**
   * Shown under the profile select only when the chosen profile is not the requester's. One fact per sentence.
   * `agent` is true when Hermes asked during a task: that tool call then gets back only a saved result naming
   * the chosen profile (browser_credentials/plugin.py, result()). A user command has no task waiting on the value.
   */
  profileMismatch: (requested: string, chosen: string, agent: boolean): string | null =>
    requested && chosen && requested !== chosen
      ? [
          `요청한 쪽은 ${requested} 프로필입니다.`,
          `${chosen} 프로필에 저장하면 ${requested} 프로필의 Hermes는 이 값을 쓰지 못합니다.`,
          agent
            ? `요청한 작업에 쓰려면 ${requested} 프로필을 고르세요.`
            : `${requested} 프로필에서 쓰려면 ${requested} 프로필을 고르세요.`,
          ...(agent ? [`그대로 보내면 요청한 AI 모델은 ${chosen} 프로필에 저장했다는 결과만 받습니다.`] : []),
        ].join(' ')
      : null,
  profileFixed: (p: string) => `${p} (이 요청에서는 바꿀 수 없습니다)`,
  apiKeyLabel: 'API 키',
  apiKeyHelp: '서비스 관리 화면에서 발급받은 키를 그대로 붙여 넣으세요. 예: 3f9a0c2e71b44d0e9a58c1d27b6e0f4a',
  idTypeLegend: '아이디 종류',
  idTypes: { email: '이메일', username: '사용자 이름', phone: '전화번호' },
  idLabel: { email: '이메일 주소', username: '사용자 이름', phone: '전화번호' },
  idHelp: {
    email: '예: admin@example.com',
    username: '예: shop_admin',
    phone: '예: 010-1234-5678',
  },
  passwordLabel: '비밀번호',
  passwordHelp: '입력한 그대로 저장합니다. 앞뒤 공백도 지우지 않습니다.',
  secretLabel: '비밀번호',
  /** The keychain value rule in short (protocol 1.3); other refused letters and the length are said on send. */
  secretHelp: '한글과 앞뒤 공백은 쓸 수 없습니다.',
  secretConfirmLabel: '비밀번호 다시 입력',
  passwordMismatch: '두 칸의 값이 다릅니다. 같은 비밀번호를 다시 입력하세요.',
  otpSecretLabel: '2차 인증 키(선택)',
  /** Name of the button that opens the explanation next to the label. */
  otpSecretInfoButton: '2차 인증 키 설명',
  // With a saved key, Hermes' enter_code mints the code itself and asks nobody
  // (hermes-agent tools/browser_vault_tool.py browser_vault_enter_code). What the field takes: protocol 1.3.
  otpSecretInfo: [
    '사이트에서 2단계 인증을 켤 때 QR 코드와 함께 보여 주는 설정 키입니다. 영문과 숫자로 된 긴 문자열입니다. 예: JBSWY3DPEHPK3PXP',
    '`otpauth://totp/`로 시작하는 주소도 받습니다.',
    '로그인할 때마다 받는 6자리 인증번호가 아닙니다.',
    '넣어 두면 사이트가 6자리 번호를 물을 때 Hermes가 6자리 번호를 직접 만들어 입력합니다.',
  ],
  otpLabel: '일회용 코드',
  otpHelp: '문자나 인증 앱에 표시된 코드를 입력하세요. 예: 123456',
  otpHelpExpiry: '코드는 사이트에서 금방 만료되니 받은 즉시 보내세요.',
  show: '보이기',
  hide: '가리기',
  submit: '암호화해서 보내기',
  sending: '암호화해서 보내는 중…',
  /** Button text while a saved kind is being stored (the A.12 line is shown above the button). */
  saving: '저장 중…',
  afterSubmit: '이 링크는 한 번만 열립니다. 이 창을 닫거나 새로 고치면 다시 열 수 없습니다.',
  cancel: '요청 거절',
  cancelConfirm: '요청을 거절할까요? 이 링크는 다시 열 수 없습니다.',
  cancelYes: '요청 거절하기',
  cancelNo: '계속 입력하기',
  retryable: '다시 보낼 수 있습니다.',
  networkError: 'Hermes 구동중인 장비에 연결하지 못했습니다. 연결을 확인하고 다시 보내세요.',
  genericError: '보내지 못했습니다.',
}

/** Text of the alert after a retryable store failure (A.8). Each line names a store and says why. */
export type StoreAlert = { title: string; lines: string[]; next: string[] }

/** The last line of both retryable alerts: about the fields of this form, not about a store. */
const VALUE_KEPT = '입력한 값은 입력 칸에 그대로 있습니다.'

/** 422 store_unavailable: nothing was written anywhere (plan 5.2). */
export function storeUnavailableAlert(open: OpenResponse, stores: UnavailableStore[]): StoreAlert {
  const fixed = (s: StoreName) => open.target.stores.find((r) => r.store === s)?.fixed ?? false
  const allFixed = stores.length > 0 && stores.every((s) => fixed(s.store))
  return {
    title: '아무 데도 저장하지 않았습니다',
    lines: [
      '켠 저장 위치 가운데 지금 쓸 수 없는 곳이 있어서, 어디에도 쓰지 않았습니다.',
      ...stores.map((s) => `${STORE_NAME[s.store]}: ${plainText(reasonText(s.reason))}`),
    ],
    next: allFixed
      ? ['지금은 저장할 수 없습니다.', '원인을 고친 뒤 다시 보내세요.', VALUE_KEPT]
      : ['그 저장 위치를 끄고 이 화면에서 다시 보내면 나머지 저장 위치에만 저장합니다.', VALUE_KEPT],
  }
}

/**
 * 422 store_unavailable of keychain_password or keychain_unlock (protocol 3.2): the keychain changed since the link
 * opened, or it is gone. Nothing changed; sending again cannot help, so the alert says what to do instead.
 */
export function keychainFileAlert(reason: string): StoreAlert {
  return { title: '아무것도 바꾸지 않았습니다', lines: [plainText(reasonText(reason))], next: [] }
}

/** A keychain line whose main item was written before the save failed (A.13, main_touched). */
export const MAIN_TOUCHED = '이 항목에 새 값을 쓰기 시작했으므로, 있던 예전 값이 바뀌었을 수 있습니다.'

/** A keychain line whose main write ran on an item that was not there before, and the save failed (RC-1, main_created). */
export const MAIN_CREATED = '이 이름의 키체인 항목이 새로 만들어졌고, 이번에 넣은 값이 들어 있을 수 있습니다.'

/** A keychain line that did not save but whose main write ran: main_created (RC-1). */
export function mainCreated(r: StoreResult): boolean {
  return r.store === 'keychain' && r.saved === false && r.main_created === true
}

/**
 * A temporary keychain item may still hold the value sent (R3-3): the store left it behind (`tmp_left`), or it
 * stopped at its time limit or without a result, which can be during the temporary step.
 */
export const TMP_LEFT = `임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다. ${HERMES_MACHINE}에서 README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요.`

export function tmpMayBeLeft(r: StoreResult): boolean {
  return r.store === 'keychain' && (r.tmp_left === true || r.error === 'store_timeout' || r.error === 'no_result')
}

/**
 * 422 storage_failed with result_unknown false: no store saved, and the page knows it (A.8). Right under a keychain
 * line, in the order of the Slack message: its item was written before the failure (R3-2), the write made the item
 * (RC-1), a temporary item may hold the value (RC-3). The last line is about the fields of this form, not about the
 * keychain item, and says so.
 */
export function storageFailedAlert(stores: StoreResult[], serverMessage?: string): StoreAlert {
  return {
    title: '값을 저장하지 못했습니다',
    lines: stores.length
      ? stores.flatMap((s) => [
          `${STORE_NAME[s.store]}: ${plainText(reasonText(s.error))}`,
          ...(s.main_touched === true ? [MAIN_TOUCHED] : []),
          ...(mainCreated(s) ? [MAIN_CREATED] : []),
          ...(tmpMayBeLeft(s) ? [TMP_LEFT] : []),
        ])
      : serverMessage
        ? [serverMessage]
        : [],
    next: [FORM.retryable, VALUE_KEPT],
  }
}

export const TIMER = {
  label: '남은 시간',
  /** Read by a screen reader: a zero minute or second is left out ("남은 시간 1분", "남은 시간 45초"). */
  spoken: (m: number, s: number) => `남은 시간 ${[m ? `${m}분` : '', s || !m ? `${s}초` : ''].filter(Boolean).join(' ')}`,
  /** Said once, when the time left reaches warnAt (duration.ts). */
  warn: (seconds: number) => `남은 시간이 ${formatDurationKo(seconds)}입니다.`,
}

/** One store's line on the done screen. */
export type DoneStore = {
  store: StoreName
  name: string
  status: 'saved' | 'failed' | 'unknown'
  statusText: string
  idents: { term: string; value: string }[]
  notes: string[]
}

export type DoneText = {
  heading: string
  rows: { term: string; value: string; ident?: boolean }[]
  /** Per-store results (protocol 2). Empty for one-time codes. */
  stores?: DoneStore[]
  /** True when some turned-on store did not save (A.8 `partial`). */
  partial?: boolean
  lines: string[]
}

/** A save that made the profile keychain file (protocol 화면이 보여 줄 것, `keychain_created`). */
export const keychainCreated = (file: string) => [
  `키체인 \`${file}\`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다.`,
  '이 장비를 여러 사람이 쓰면 Hermes에게 키체인 비밀번호를 바꿔 달라고 하세요.',
]

/**
 * The Aside vault line of the done screen (protocol 3.2, 9.4, 13): the site and the vault by its profiles and account
 * (the result has the vault id only; the open reply names it), whether it was put in or its password replaced, and
 * what the save left: a 2FA key not put in, a cache file not removed, a value in a session file.
 */
function asideDoneStore(r: StoreResult, open: OpenResponse, status: DoneStore['status']): DoneStore {
  const choice = choiceById(open, r.vault)
  const label = choice ? vaultLabel(choice) : vaultLabel({ profiles: r.profiles ?? [], account: '' })
  const idents: DoneStore['idents'] = [{ term: STORES.identCaption.aside_vault, value: r.origin || open.target.origin || '' }]
  if (label) idents.push({ term: UNLOCK.vaultLabel, value: label })
  const notes: string[] = []
  if (status !== 'saved') notes.push(plainText(reasonText(r.error)))
  if (status === 'saved' && r.otp_saved === false) notes.push(ASIDE.otpNotSaved)
  if (r.cache_cleaned === false) notes.push(ASIDE.cacheLeft)
  if (r.residue === true) notes.push(ASIDE.residue)
  const statusText =
    status === 'saved' ? (r.replaced ? ASIDE.replaced : '저장했습니다.') : status === 'failed' ? '저장하지 못했습니다.' : '저장했는지 확인하지 못했습니다.'
  return { store: 'aside_vault', name: ASIDE_VAULT, status, statusText, idents, notes }
}

/**
 * True when the Aside vault is the only store that did not save and its box already says what to do next (a sentence
 * that asks something, "…세요."), or the page does not know whether it saved (it may have: a new request would find
 * the item). Then the common re-request line would only repeat the box, or be wrong.
 */
function asideSaysNext(stores: DoneStore[]): boolean {
  const notSaved = stores.filter((x) => x.status !== 'saved')
  return (
    notSaved.length > 0 &&
    notSaved.every((x) => x.store === 'aside_vault' && (x.status === 'unknown' || x.notes.some((n) => /세요\.$/.test(n))))
  )
}

function doneStore(r: StoreResult, open: OpenResponse, chosenProfile: string): DoneStore {
  const name = STORE_NAME[r.store]
  const status = r.saved === true ? 'saved' : r.saved === false ? 'failed' : 'unknown'
  // A keychain item that held a value before the send keeps it when no write reached it
  // (main_touched false: browser_credentials/stores/keychain.py sets it just before the main write).
  const keptOld =
    r.store === 'keychain' &&
    r.main_touched === false &&
    open.target.stores.some((row) => row.store === 'keychain' && row.exists === true)
  const statusText =
    status === 'saved'
      ? r.replaced
        ? '덮어썼습니다.'
        : '저장했습니다.'
      : status === 'failed'
        ? keptOld
          ? '저장하지 못했고, 예전 값은 그대로입니다.'
          : '저장하지 못했습니다.'
        : '저장했는지 확인하지 못했습니다.'
  const profile = r.profile || chosenProfile
  const idents: DoneStore['idents'] = []
  const notes: string[] = []
  if (r.store === 'aside_vault') return asideDoneStore(r, open, status)
  if (r.store === 'env') {
    idents.push({ term: '프로필', value: profile })
    idents.push({ term: '변수 이름', value: r.env_var || open.target.env_var || '' })
  } else if (r.store === 'hermes_vault') {
    idents.push({ term: '프로필', value: profile })
    idents.push({ term: '사이트 주소', value: r.origin || open.target.origin || '' })
  } else if (r.store === 'bitwarden') {
    idents.push({ term: '사이트 주소', value: r.origin || open.target.origin || '' })
  } else {
    const kc = open.target.keychain
    // An allow-list item names the default keychain it went to, when the server read it (protocol 3.1, 3.2).
    const listed = r.listed === true || kc?.listed === true
    const file = r.keychain_file || (listed ? r.default_keychain || kc?.default_keychain : null)
    if (file) idents.push({ term: STORES.keychainFileCaption, value: file })
    idents.push({ term: '키체인 항목 이름', value: r.service || kc?.service || '' })
    idents.push({ term: '키체인 계정 이름', value: r.account || kc?.account || '' })
    if (status === 'saved' && r.new_item) notes.push(A12.newItem)
    if (status === 'saved' && r.keychain_created && r.keychain_file) notes.push(...keychainCreated(r.keychain_file))
    // The item may hold a new value although the read-back failed (A.4 keychain_verify_failed, A.13).
    if (status !== 'saved' && r.main_touched) notes.push(MAIN_TOUCHED)
    if (mainCreated(r)) notes.push(MAIN_CREATED)
    if (tmpMayBeLeft(r)) notes.push(TMP_LEFT)
  }
  // keychain_write_failed only repeats the status line ("저장하지 못했습니다."), so it gets no cause line.
  if (status !== 'saved' && r.error !== 'keychain_write_failed') notes.unshift(plainText(reasonText(r.error)))
  return { store: r.store, name, status, statusText, idents, notes }
}

/**
 * RC2-1: what an earlier answer of this page said a failed save left in the keychain, on the done screen. A keychain
 * line of this answer that saved drops the old value and the made item (the item now holds the value reported as
 * saved; the server does the same, browser_credentials/server.py `_note_keychain_left`). A fact a store line of this answer
 * already says is not said twice.
 */
function doneLeftLines(rows: StoreResult[], f: EndFacts, storedInKeychain: boolean): string[] {
  const kc = rows.filter((r) => r.store === 'keychain')
  const kcSaved = storedInKeychain || kc.some((r) => r.saved === true)
  return keychainLeftLines(
    {
      touched: f.touched && !kcSaved && !kc.some((r) => r.saved !== true && r.main_touched === true),
      created: f.created && !kcSaved && !kc.some(mainCreated),
      tmpLeft: f.tmpLeft && !kc.some(tmpMayBeLeft),
    },
    RESULT_MESSAGE,
  )
}

/**
 * `withOtpSecret` says whether the user sent a 2FA setup key with a login. The done screen
 * keeps only that yes or no, never the key. `facts`: what the earlier answers of this page said about the keychain
 * (`touched`, `created`, `tmpLeft`, RC2-1).
 */
export function doneText(open: OpenResponse, result: SubmitResult, chosenProfile: string, withOtpSecret = false, facts: EndFacts = {}): DoneText {
  const s = result.storage
  const label = result.label || open.label
  const profile = s.profile || chosenProfile
  if (s.type === 'native_window') {
    return { heading: '전달했습니다', rows: [{ term: NATIVE.appLabel, value: open.target.native?.app_name ?? '' }],
      lines: ['비밀번호를 확인한 창에 한 번 전달했습니다.', '인증 성공이나 잠금 해제를 확인한 결과는 아닙니다.', ...doneCommon()] }
  }
  if (s.type === 'keychain_file') {
    return {
      heading: KEYCHAIN_FILE.done[s.action === 'unlocked' ? 'unlocked' : 'password_changed'],
      rows: [{ term: KEYCHAIN_FILE.nameTerm, value: s.keychain_file || open.target.keychain_file?.name || '', ident: true }],
      lines: doneCommon(),
    }
  }
  if (s.type === 'bitwarden' || s.type === 'aside') {
    // bitwarden_unlock, aside_unlock (protocol 3.2): the page does not know whether the vault opened.
    // The item is named by the password itself, as on the input screen, not by the request's label.
    return { heading: '전달했습니다', rows: [{ term: '전달한 항목', value: KIND_NAME[open.kind] }], lines: [...UNLOCK.done, ...doneCommon()] }
  }
  const left = open.kind === 'otp_code' ? [] : doneLeftLines(result.stores ?? [], facts, s.type === 'keychain')
  if (result.stores && result.stores.length && open.kind !== 'otp_code') {
    const stores = result.stores.map((r) => doneStore(r, open, chosenProfile))
    const partial = result.partial === true || stores.some((x) => x.status !== 'saved')
    const envSaved = stores.some((x) => x.store === 'env' && x.status === 'saved')
    const keychainSaved = stores.some((x) => x.store === 'keychain' && x.status === 'saved')
    const lines: string[] = []
    if (open.kind === 'login') {
      // With the Aside row each store has its own box, so the base one-item line, which names no store, is left out
      // (it read as if the Aside vault had saved too), and the key line names the Hermes vault: the Aside box says
      // what it did with the key (9.4). No vault save, no key line.
      const aside = result.stores.some((r) => r.store === 'aside_vault')
      const vaultSaved = result.stores.some((r) => r.store === 'hermes_vault' && r.saved === true)
      if (!aside) lines.push('아이디와 비밀번호를 한 항목으로 저장했습니다.')
      if (withOtpSecret && !aside) lines.push('2차 인증 키도 같은 항목에 저장했습니다.')
      if (withOtpSecret && aside && vaultSaved) lines.push(`2차 인증 키도 ${VAULT}에 저장했습니다.`)
    }
    if (open.kind === 'api_key' && !envSaved && keychainSaved) {
      lines.push('Hermes는 이 키를 .env에서 읽습니다. 이번에는 .env에 저장하지 않았으므로 Hermes가 이번에 넣은 키를 쓰지 못합니다.')
    }
    if (partial && !asideSaysNext(stores)) {
      lines.push(`저장하지 못한 곳에만 다시 넣으려면 ${newLink(open.requester)}`)
    }
    return {
      heading: partial ? '일부만 저장했습니다' : '저장했습니다',
      rows: [{ term: '입력한 항목', value: label }],
      stores,
      partial,
      lines: [...lines, ...left, ...doneCommon()],
    }
  }
  if (s.type === 'env') {
    return {
      heading: '저장했습니다',
      rows: [
        { term: '저장한 항목', value: label },
        { term: '저장한 곳', value: `${profile} 프로필의 ${ENV_FILE}` },
        { term: '변수 이름', value: s.env_var || open.target.env_var || '', ident: true },
      ],
      lines: [...left, ...doneCommon()],
    }
  }
  if (s.type === 'vault') {
    return {
      heading: '저장했습니다',
      rows: [
        { term: '저장한 항목', value: label },
        { term: '저장한 곳', value: `${profile} 프로필의 ${VAULT}` },
        { term: '사이트 주소', value: s.origin || open.target.origin || '', ident: true },
      ],
      lines: [
        '아이디와 비밀번호를 한 항목으로 저장했습니다.',
        ...(withOtpSecret ? ['2차 인증 키도 같은 항목에 저장했습니다.'] : []),
        ...left,
        ...doneCommon(),
      ],
    }
  }
  if (s.type === 'keychain') {
    return {
      heading: '저장했습니다',
      rows: [
        { term: '저장한 항목', value: label },
        { term: '저장한 곳', value: KEYCHAIN },
        { term: '키체인 항목 이름', value: s.service || open.target.keychain?.service || '', ident: true },
      ],
      lines: [...left, ...doneCommon()],
    }
  }
  return {
    heading: '전달했습니다',
    rows: [
      { term: '전달한 항목', value: label },
      { term: '전달한 곳', value: `${open.target.site || s.origin || ''} 로그인 화면` },
    ],
    lines: [
      '코드를 Hermes에 넘겼습니다.',
      'Hermes가 곧바로 로그인 화면에 입력합니다.',
      '로그인이 됐는지, 코드가 틀렸는지는 이 화면에 나오지 않습니다. Slack 대화에서 확인하세요.',
      NOT_STORED,
      ...doneCommon(),
    ],
  }
}

/** The last line of every done screen (copy review 2026-11-28: the lines about clearing and Slack went). */
export function doneCommon(): string[] {
  return ['이 창을 닫아도 됩니다.']
}

/**
 * How to get a new link. A screen that knows who asked (the page had opened the request) uses
 * newLink(requester); a screen reached without an opened request uses NEW_LINK.
 */
export const NEW_LINK = '링크를 받은 Slack 대화에서 다시 요청하세요.'
export const NEW_LINK_AGENT = '링크를 받은 Slack 대화에서 Hermes에게 다시 요청하세요.'
export const NEW_LINK_USER = '링크를 띄울 때 보낸 명령을 같은 대화에 다시 보내세요.'

export function newLink(r?: Requester): string {
  if (!r) return NEW_LINK
  return r.type === 'agent' ? NEW_LINK_AGENT : NEW_LINK_USER
}

export const END_HEADING: Record<EndReason, string> = {
  already_opened: '이미 열린 링크입니다',
  expired: '열 수 있는 시간이 지났습니다',
  deadline_passed: '제출 시간이 지났습니다',
  cancelled: '요청을 거절했습니다',
  too_many_attempts: '시도 횟수를 넘었습니다',
  already_submitted: '이미 제출한 링크입니다',
  unusable: '이 링크를 더 쓸 수 없습니다',
  unreachable: 'Hermes 구동중인 장비에 연결하지 못했습니다',
  result_unknown: '저장했는지 알 수 없습니다',
  store_failed: '저장하지 못했습니다',
}

/**
 * What the page saw before it ended, for the end screens that depend on it.
 * `sent`: cancelled: a submit of this page got an answer from the server. deadline_passed: a value this page sent
 *   was refused or not saved and could be sent again (a 422 store_unavailable, masked_value, or storage_failed
 *   that is not result unknown), which is when the server ends the request `window_passed_after_failed_save`
 *   (browser_credentials/lifecycle.py, RC-2).
 * `touched`: one of those answers had a keychain line with `main_touched` true.
 * `created`: one of those answers had a keychain line that did not save with `main_created` true (RC-1).
 * `code`: the request is for a one-time code, which is delivered, not saved (cancelled).
 * `tmpLeft`: an answer had a keychain line for which tmpMayBeLeft holds (RC-3).
 * `touched`, `created` and `tmpLeft` show on the cancelled, deadline_passed, too_many_attempts and result_unknown
 * screens and on the done screen (doneText; RC2-1, RC2-3).
 * `submitDeadlineS`: the request's submit window from api/open (deadline_passed). `openDeadlineS`: its open window
 * from the 410 expired reply, when the server sent one (expired).
 */
export type EndFacts = {
  sent?: boolean
  touched?: boolean
  created?: boolean
  code?: boolean
  tmpLeft?: boolean
  submitDeadlineS?: number
  openDeadlineS?: number
  /** The request is a bitwarden_unlock or aside_unlock: its password opens a vault and is never stored (cancelled). */
  unlock?: boolean
  /** store_failed: the stores of the 422 reply, each with its reason word. */
  failedStores?: UnavailableStore[]
  /** Native one-shot transfer, not a store or an authentication result. */
  native?: boolean
}

/** The pointer at the Slack result message, which repeats a keychain sentence with the item's name. */
const RESULT_MESSAGE = 'Slack 대화의 결과 메시지를 확인하세요.'

/**
 * What a failed save may have left in the keychain, in the order of the Slack message (browser_credentials/notify.py
 * result_text). `where` names the Slack message that repeats it with the item's name: the server keeps the same
 * three facts for the whole request and puts them in that message (RC2-1, `keychain_left`).
 */
function keychainLeftLines(f: EndFacts, where: string): string[] {
  return [
    ...(f.touched ? [`보낸 값을 키체인 항목에 쓰기 시작했으므로, 그 항목에 있던 예전 값이 바뀌었을 수 있습니다. ${where}`] : []),
    ...(f.created ? [`보낸 값을 쓰려던 키체인 항목이 새로 만들어졌고, 이번에 넣은 값이 들어 있을 수 있습니다. ${where}`] : []),
    ...(f.tmpLeft ? [TMP_LEFT] : []),
  ]
}

/**
 * The first lines of the rejected screen (R3-2). The Slack message says something about the value only when a
 * keychain item was touched or made (browser_credentials/notify.py result_text, _touched), so only then does this point there.
 */
function cancelledLines(f: EndFacts): string[] {
  if (!f.sent && !f.touched) return ['아무 값도 보내지 않았습니다.']
  if (f.code) return ['보낸 코드는 로그인 화면에 전달하지 못했습니다.']
  if (f.unlock) return ['보낸 비밀번호는 잠금 해제에 쓰지 않았습니다.']
  return ['보낸 값은 저장하지 못했습니다.', ...keychainLeftLines(f, 'Slack 대화의 거절 결과 메시지를 확인하세요.')]
}

/** The first lines of the submit time passed screen (RC-2): what happened to a value the page had sent. */
function deadlineLines(f: EndFacts): string[] {
  if (!f.sent) {
    return [
      ...(f.submitDeadlineS ? [`값은 링크를 연 뒤 ${formatDurationKo(f.submitDeadlineS)} 안에 보내야 합니다.`] : []),
      '입력한 값은 지웠고 보내지 않았습니다.',
    ]
  }
  return [
    '앞서 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다.',
    '입력 칸에 남아 있던 값은 지웠습니다.',
    ...keychainLeftLines(f, RESULT_MESSAGE),
  ]
}

/**
 * Heading and lines of an end screen. `r` is the requester when the page had opened the request before
 * it ended. Already opened, expired and unreachable are reached without an opened request, so they
 * always use NEW_LINK.
 */
export function endText(reason: EndReason, r?: Requester, facts: EndFacts = {}): { heading: string; lines: string[] } {
  const heading = END_HEADING[reason]
  if (facts.native && reason === 'result_unknown') {
    return { heading: '입력 결과를 확인하지 못했습니다', lines: [
      '입력이 이미 이루어졌을 수 있습니다. 대상 창의 입력 칸 정리는 확인되지 않았습니다.',
      '다시 보내거나 자동 재시도하지 마세요. 대상 앱에서 직접 상태를 확인하세요.',
      '이 브라우저 화면의 입력 칸은 비웠습니다. 이 창을 닫아도 됩니다.',
    ] }
  }
  switch (reason) {
    case 'already_opened':
      return {
        heading,
        lines: [
          '이 링크는 한 번만 열 수 있고, 이미 한 번 열렸습니다.',
          '지금 이 창에서는 값을 넣을 수 없습니다.',
          '먼저 연 창이 남아 있으면 그 창에서 계속 입력하세요.',
          `그 창을 닫았거나 새로 고쳤다면 새 링크가 필요합니다. ${NEW_LINK}`,
          `직접 연 적이 없다면 다른 사람이 열었을 수 있습니다. 이 경우 값을 넣지 말고, ${NEW_LINK}`,
        ],
      }
    case 'expired':
      return {
        heading,
        lines: [
          // Without the open window the heading already says it: only where to ask again.
          ...(facts.openDeadlineS ? [`링크는 만든 뒤 ${formatDurationKo(facts.openDeadlineS)} 안에 열어야 합니다.`] : []),
          NEW_LINK,
        ],
      }
    case 'deadline_passed':
      return {
        heading,
        lines: [
          ...deadlineLines(facts),
          newLink(r),
        ],
      }
    case 'cancelled':
      return {
        heading,
        lines: [
          ...cancelledLines(facts),
          `나중에 다시 넣으려면 ${newLink(r)}`,
          '이 창을 닫아도 됩니다.',
        ],
      }
    case 'too_many_attempts':
      return {
        heading,
        // RC2-3: what the failed sends left in the keychain; the Slack failure message says it too (RC2-1).
        lines: ['보안을 위해 이 링크를 닫았습니다.', '입력한 값은 지웠습니다.', ...keychainLeftLines(facts, RESULT_MESSAGE), newLink(r)],
      }
    case 'already_submitted':
      return { heading, lines: ['이 링크로는 더 보낼 수 없습니다.', '저장 결과는 Slack 대화에서 확인하세요.'] }
    case 'unusable':
      // Ended before the request was opened (no requester): no field was ever shown, so nothing was typed.
      return { heading, lines: r ? ['입력한 값은 지웠습니다.', newLink(r)] : [NEW_LINK] }
    case 'unreachable':
      return { heading, lines: ['Tailscale 연결을 확인하세요.', '연결한 뒤에도 안 되면 새 링크가 필요합니다.', NEW_LINK] }
    // Saving had started (the button was pressed) and the page lost the answer, or the server said
    // result_unknown (A.8). The page offers no resubmit: the server may still be writing.
    case 'result_unknown':
      return {
        heading,
        lines: [
          A12.resultUnknown,
          '값이 저장됐을 수도 있고 저장되지 않았을 수도 있습니다.',
          // Only a 422 storage_failed with result_unknown carries store lines; a lost reply or 410 has none. The
          // facts are also those of the earlier answers of this page (RC2-1); the temporary item sentence comes once.
          ...keychainLeftLines(facts, RESULT_MESSAGE),
          '이 화면에서는 다시 보낼 수 없습니다.',
          '입력한 값은 이 브라우저 화면에서 지웠습니다.',
          `저장되지 않았다고 나오면 ${newLink(r)}`,
        ],
      }
    // The server ended the request: every store the value went to failed on the store's side (protocol 6.3).
    case 'store_failed':
      return {
        heading,
        lines: [
          ...(facts.failedStores ?? []).map((s) => `${STORE_NAME[s.store]}: ${plainText(reasonText(s.reason))}`),
          '입력한 값은 지웠습니다.',
          newLink(r),
        ],
      }
  }
}

export const OPENING = '요청 내용을 불러오는 중…'

/** Text under the form after a retryable or unknown submit error: the server's own sentence when it
 * sent one (e.g. `masked_value`), otherwise the generic line (with the code only for unknown codes). */
export function formErrorText(code: string, serverMessage?: string): string {
  if (serverMessage) return serverMessage
  return RETRYABLE.has(code) ? FORM.genericError : `${FORM.genericError} (${code})`
}

/** An open refused with a code the page has no screen for (any other 4xx, e.g. a 403) is the general end screen. */
export function endReasonFor(code: string): EndReason {
  switch (code) {
    case 'already_opened':
    case 'expired':
    case 'deadline_passed':
    case 'too_many_attempts':
    case 'already_submitted':
    case 'store_failed':
      return code
    // A second submit or a cancel while the first submit is still being saved (A.3): this page has
    // lost track of that first submit, so it cannot say how it ended.
    case 'saving_in_progress':
      return 'result_unknown'
    default:
      return 'unusable'
  }
}
