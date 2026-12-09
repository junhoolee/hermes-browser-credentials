# browser-credentials 규약 (2판)

이 문서는 서버(`browser_credentials/*.py`), 입력 화면(`ui/`, 빌드 결과는 `browser_credentials/static/`), Hermes 연결(도구, Slack)이 함께 지키는 약속이다. 2판은 저장 위치에 Mac 키체인을 더하고, 한 번 입력한 값을 고른 저장 위치 여러 곳에 저장하게 한 판이다.

- 이 문서는 지금 코드가 하는 대로 적었다. 계획서(`docs/plans/storage-targets-plan.md`) 부록 A와 다른 곳은 마지막 절 "계획서 부록 A와 다른 점"에 모았다.
- 1절부터 13절을 바꾸려면 규약 버전(`PROTOCOL_VERSION`)을 올린다. 화면과 서버는 한 저장소에서 함께 나가므로, 버전이 다른 화면과 서버가 섞이지 않는다.
- 이 문서의 "값"은 사용자가 입력한 비밀값(API 키, 비밀번호, 인증 앱 설정 키, 일회용 코드)이다. 어느 출력, 로그, 오류에도 값과 값의 길이는 들어가지 않는다. 로그인 아이디도 결과와 로그에 넣지 않는다.
- "저장소"는 값을 넣는 곳이다. 이름은 셋이다. `env`는 프로필의 `.env` 파일이다. `hermes_vault`는 Hermes 암호화 저장소(vault)다. `keychain`은 macOS 키체인이다. 플러그인 전용 항목은 프로필별 키체인 파일(`hermes-<프로필>.keychain-db`)에 있고, 허용 목록 항목은 로그인 키체인에 있다. Example Vault는 저장소가 아니다.

## 1. 상수

### 1.1 `browser_credentials/config.py`

| 이름 | 값 | 뜻 |
|---|---|---|
| `OPEN_TTL_S` | `60` | 여는 시한의 기본값(초). 여는 시한은 링크를 열 수 있는 시간이고, 요청을 만들 때의 점검이 끝난 때부터 센다(6.1절). 설정 `open_timeout_seconds`로 바꾼다(1.4절). |
| `SUBMIT_TTL_S` | `300` | 제출 시한의 기본값(초). 제출 시한은 연 뒤 제출할 수 있는 시간이고, 처음 연 시각부터 센다. 저장 중에 흐른 시간도 든다. 설정 `submit_timeout_seconds`로 바꾼다(1.4절). |
| `OPEN_TTL_MIN_S` | `15` | 설정 `open_timeout_seconds`가 받는 가장 작은 값(초). |
| `OPEN_TTL_MAX_S` | `600` | 설정 `open_timeout_seconds`가 받는 가장 큰 값(초). 서버도 이 값보다 긴 여는 시한은 이 값으로 깎는다. |
| `SUBMIT_TTL_MIN_S` | `60` | 설정 `submit_timeout_seconds`가 받는 가장 작은 값(초). |
| `SUBMIT_TTL_MAX_S` | `3600` | 설정 `submit_timeout_seconds`가 받는 가장 큰 값(초). 서버도 이 값보다 긴 제출 시한은 이 값으로 깎는다. |
| `STALE_MARGIN_S` | `120` | 열린 요청 기록의 `stale_after_s`에 더하는 여유(초, 6.4절). |
| `MAX_SUBMIT_ATTEMPTS` | `5` | 요청 하나에서 실패로 세는 제출의 한도. 5번째 실패로 요청이 끝난다. |
| `MAX_ACTIVE_REQUESTS` | `3` | 동시에 살아 있는 요청의 한도(모든 프로필을 합친 수). |
| `PROTOCOL_VERSION` | `2` | 여는 응답과 제출 본문의 `v`. |
| `HKDF_INFO` | `b"hermes-browser-credentials/v1/submit"` | 암호 키를 만드는 HKDF의 info. 2판에서도 바꾸지 않았다. 제출 본문의 `v`가 2가 아니면 복호화 전에 거절하기 때문이다. |
| `MAX_BODY_BYTES` | `65536` | POST 본문 한도(64 KB). |
| `SHUTDOWN_GRACE_S` | `2.0` | 끝 상태가 된 서버가 응답을 보내고 내려가기까지의 여유(초). |
| `READY_TIMEOUT_S` | `20.0` | 부모가 서버의 `ready` 줄을 기다리는 시간(초). 요청을 만들 때의 점검 10초가 이 안에 든다. |
| `KINDS` | `("api_key", "login", "otp_code", "secret", "keychain_password", "keychain_unlock", "bitwarden_unlock", "aside_unlock", "macos_login_password")` | 요청 종류. `macos_login_password`는 에이전트 도구가 아니라 플러그인 안의 Python 진입점만 만드는 요청이다(`docs/native-delivery.md`). |
| `DELIVERED_KINDS` | `("otp_code", "bitwarden_unlock", "aside_unlock")` | 저장하지 않고 받은 값을 부모에게 한 번 넘기는 종류(끝 상태 `delivered`). 서버가 결과를 알리지 못하고 끝나도(`child_exited`) "저장 여부를 확인하지 못했습니다"라고 하지 않는다. |
| `BITWARDEN_PASSWORD_MAX_CHARS` | `1024` | `bitwarden_unlock`의 `password` 한도(1.3절). |
| `ASIDE_PASSWORD_MAX_CHARS` | `1024` | `aside_unlock`의 `password` 한도(1.3절). |
| `LOGIN_IDENTIFIER_TYPES` | `("email", "phone", "username")` | 로그인 아이디의 종류. |
| `STORE_NAMES` | `("env", "hermes_vault", "aside_vault", "bitwarden", "keychain")` | 저장소 이름. 이 순서가 화면의 줄 순서이고 쓰는 순서다. |
| `KIND_STORES` | `{"api_key": ("env", "keychain"), "login": ("hermes_vault", "aside_vault", "bitwarden"), "secret": ("keychain",), "otp_code": (), "keychain_password": (), "keychain_unlock": (), "bitwarden_unlock": (), "aside_unlock": (), "macos_login_password": ()}` | 종류마다 고를 수 있는 저장소. |
| `OPTIONAL_STORES` | `("aside_vault", "bitwarden")` | 이 장비가 쓸 수 있을 때만 요청에 줄로 넣는 저장소(2.1절). 로그인의 Aside 금고와 Bitwarden이다. |
| `KIND_DEFAULT_STORES` | `{"api_key": ("env",), "login": ("hermes_vault",), "secret": ("keychain",), "otp_code": (), "keychain_password": (), "keychain_unlock": (), "bitwarden_unlock": (), "aside_unlock": (), "macos_login_password": ()}` | 에이전트가 `stores`를 넘기지 않았을 때 미리 켜지는 저장소. |
| `KEYCHAIN_FILE_KINDS` | `("keychain_password", "keychain_unlock")` | 저장소 없이 요청한 프로필의 키체인 파일(8.4절)만 다루는 종류. 비밀번호 바꾸기와 잠금 해제다(8.6절). |
| `STORE_TIMEOUT_S` | `{"env": 10.0, "hermes_vault": 30.0, "aside_vault": 120.0, "bitwarden": 90.0, "keychain": 20.0}` | 저장소마다의 시한(초). 저장 프로세스 전체 시한을 셈하는 데만 쓴다(8.1절). 키체인 20초는 저장소 전체의 예산이고 `security` 호출 수 x 5초가 아니다(8.4절). Aside 금고 120초는 상태 확인과 열기, 문장 한 개(45초), 감사 로그를 다시 읽는 시간(30초), 캐시 정리를 합친 예산이다(9.4절). Bitwarden 90초는 `bw status`, `bw sync`, `bw list items`, 쓰기, 두 번째 `bw sync`를 합친 예산이다. `bw` 호출 하나는 30초까지다(9.5절). |
| `PREFLIGHT_AT_CREATE_TIMEOUT_S` | `10.0` | 요청을 만들 때의 점검 전체의 시한(초). |
| `WAIT_MARGIN_S` | `10.0` | 부모 대기 시간의 여유(초). |
| `CANCEL_MARGIN_S` | `5.0` | 취소 뒤 기다리는 시간의 여유(초). |
| `KEYCHAIN_ID_RE` | `^[a-z0-9][a-z0-9-]{0,39}$` | 도구 인자 `keychain_item`의 모양. |
| `KEYCHAIN_NAME_RE` | `^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$` | 키체인 service와 account의 모양. |
| `MAX_KEYCHAIN_ITEMS` | `20` | 허용 목록 `keychain_items`에서 쓰는 항목 수의 상한(2.2절 1번). |

정규식은 모두 `re.fullmatch`로 검사한다. `re.match`와 `$`는 끝에 줄바꿈 하나가 붙은 이름을 통과시키기 때문이다.

셈으로 정해지는 시간은 다음과 같다.

| 이름 | 셈 | 종류마다의 값 |
|---|---|---|
| 부모의 대기 시간 (`plugin.parent_wait_s(kind, open_s, submit_s, stores=...)`) | `open_s + submit_s + WAIT_MARGIN_S + config.kind_store_timeout_s(kind, stores)`. 저장소 시한(`kind_store_timeout_s`)은 요청에 줄로 있는 저장소(`stores`, 없으면 종류의 저장소에서 `OPTIONAL_STORES`를 뺀 것)의 `STORE_TIMEOUT_S` 합이고, `KEYCHAIN_FILE_KINDS`이면 `STORE_TIMEOUT_S["keychain"]`(20초)이다. `open_s`, `submit_s`는 그 요청의 두 시한(`RequestHandle.open_s`, `submit_s`)이다 | 기본 시한이면 `api_key` 400초, `login` 400초(Aside 금고 줄이 있으면 520초, Bitwarden 줄이 있으면 490초, 둘 다 있으면 610초), `secret` 390초, `otp_code` 370초, `keychain_password` 390초, `keychain_unlock` 390초, `bitwarden_unlock` 370초, `aside_unlock` 370초. 여는 시한 90초, 제출 시한 600초이면 `api_key` 730초 |
| 취소 뒤 기다리는 시간 (`launcher.cancel_grace_s(kind, stores)`) | `config.kind_store_timeout_s(kind, stores) + CANCEL_MARGIN_S` | `api_key` 35초, `login` 35초(Aside 금고 줄이 있으면 155초, Bitwarden 줄이 있으면 125초, 둘 다 있으면 245초), `secret` 25초, `otp_code` 5초, `keychain_password` 25초, `keychain_unlock` 25초, `bitwarden_unlock` 5초, `aside_unlock` 5초 |
| 저장 프로세스의 시한 (`storage.request_timeout`, 저장소 합은 `storage.save_timeout`) | `save`이면 사용자가 켠 저장소의 `STORE_TIMEOUT_S` 합, `KEYCHAIN_FILE_KINDS`의 `save`이면 `STORE_TIMEOUT_S["keychain"]`, `preflight`와 `inspect`이면 `PREFLIGHT_AT_CREATE_TIMEOUT_S` | 예: `api_key`의 `.env`와 키체인이면 30초, `keychain_password`의 저장은 20초 |

취소 뒤 기다리는 시간은 부모가 서버의 표준 입력을 닫은 뒤 SIGTERM을 보내기 전까지 기다리는 시간이다. `RequestHandle.cancel()`의 `grace`가 `None`(기본값)이면 이 값을 쓴다. 게이트웨이가 플러그인을 내릴 때(`cancel_all`)도 같은 값을 쓴다. 저장 중인 요청이 끝까지 저장하고 결과를 알릴 시간을 주려는 것이다.

### 1.2 `browser_credentials/stores/keychain.py`

이 파일은 플러그인의 다른 모듈을 import하지 않는다. 그래서 `config.py`와 같은 값도 따로 둔다.

| 이름 | 값 | 뜻 |
|---|---|---|
| `SECURITY_PATH` | `"/usr/bin/security"` | 키체인을 다루는 유일한 실행 파일. |
| `SERVICE_PREFIX` | `"hermes-secure-input."` | 플러그인이 새로 만드는 항목의 service 앞머리. |
| `FIXED_ACCOUNT` | `"hermes-secure-input"` | 새 항목과 임시 항목의 account. |
| `TMP_PREFIX` | `"hermes-secure-input.tmp."` | 임시 항목의 service 앞머리. 뒤에 요청 번호의 앞 12자가 붙는다. |
| `TEST_PREFIX` | `"hermes-secure-input-test-"` | 실측과 시험이 만드는 가짜 항목의 service 앞머리. |
| `CALL_TIMEOUT_S` | `5.0` | `security` 호출 하나의 시한(초). |
| `NAME_RE` | `^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$` | `KEYCHAIN_NAME_RE`와 같은 값. |
| `MAX_LINE_BYTES` | `2400` | `security -i`에 주는 한 줄의 바이트 한도. |
| `MAX_VALUE_CHARS` | `1024` | 키체인에 넣는 값의 글자 수 한도. |

요청 번호는 `uuid.uuid4().hex`(영문 소문자와 숫자 32자)다. 그래서 임시 항목의 service는 `KEYCHAIN_NAME_RE`에 맞는다. 키체인 모듈은 요청 번호의 앞 12자를 다시 검사하지 않고 임시 항목 이름에 쓴다.

### 1.3 그 밖의 한도 (`browser_credentials/server.py`, `browser_credentials/validation.py`)

| 칸 | 한도 |
|---|---|
| `api_key`의 `value` | 1자에서 8,192자, 한 줄, ASCII |
| `secret`의 `value` | 1자에서 1,024자, 0x20에서 0x7E의 글자만, 첫 글자와 끝 글자는 공백이 아님 (`validation.is_keychain_value`) |
| `login`의 `identifier` | 앞뒤 공백을 뗀 뒤 1자에서 512자 |
| `login`의 `password` | 1자에서 4,096자 |
| `login`의 `otp_secret` | 0자에서 1,024자, 빠져도 된다 |
| `otp_code`의 `code` | 앞뒤 공백을 뗀 뒤 1자에서 64자, 제어 문자 없음 |
| `bitwarden_unlock`의 `password` | 1자에서 1,024자, 한 줄(`password.splitlines() == [password]`, 곧 줄바꿈 글자가 없다), NUL 없음. 앞뒤 공백을 자르지 않고 그대로 넘긴다. 그 밖의 글자 규칙은 없다(이미 있는 비밀번호에는 규칙을 붙이지 않는다). |
| `aside_unlock`의 `password` | `bitwarden_unlock`의 `password`와 같다: 1자에서 1,024자, 한 줄, NUL 없음, 앞뒤 공백을 자르지 않음, 그 밖의 글자 규칙 없음. |
| `aside_unlock`의 `aside_vault` | 요청 명세 `aside.choices`의 `id` 가운데 하나(2절). 아니면 `invalid_payload`. |
| 이유 문장(`stores[].reason`), 허용 목록의 `label`과 `used_by` | 한 줄, 1자에서 120자 |

**값 규칙의 까닭.** 키체인 값 규칙(영문 자판 글자 0x20에서 0x7E, 1자에서 1,024자, 첫 글자와 끝 글자는 공백이 아님)과 `.env` 값 규칙(한 줄, ASCII)은 바꾸지 않는다. 화면의 안내 글은 "한글과 앞뒤 공백은 쓸 수 없습니다"는 뜻이면 된다.

- 키체인: `security find-generic-password -s <s> -a <a> -w`는 값에 영문 자판 밖 글자가 있으면 값 대신 그 바이트의 16진수 문자열을 출력한다(2026-11-28 측정: `abc 한글 é` → `61626320ed959ceab88020c3a9`). 그래서 `-w`로 값을 읽는 프로그램은 깨진 값을 받는다. 앞뒤 공백은 그대로 출력되어, 읽는 프로그램이 공백이 붙은 값을 받는다.
- `.env`: Hermes 본체의 쓰기 함수 `hermes_cli/config.py`의 `save_env_value`(2563행)는 값에서 줄바꿈을 지우고(2569행), `_check_non_ascii_credential`(2571행에서 부름. 정의는 `hermes_cli/config_credential_values.py` 226행)로 영문 밖 글자를 검사한다. 줄 번호는 hermes-agent `2f989f1336f` 기준이다.
- 로그인 비밀번호에는 글자 규칙이 없다(1자에서 4,096자).

**2차 인증 키 (`login`의 `otp_secret`).** 칸 이름은 규약에서 `otp_secret` 그대로이고, 화면 이름은 "2차 인증 키(선택)"이다.

- 이 칸의 값은 사이트가 인증 앱을 등록할 때 QR 코드와 함께 보여 주는 설정 키다. 로그인할 때마다 바뀌는 6자리 인증번호가 아니다.
- Hermes 본체가 받는 모양(`agent/vault_store.py`의 `normalize_otp_secret`): 앞뒤 공백을 뗀 뒤 base32 설정 키(공백과 `-`는 지우고, 대문자로 바꾸고, 끝의 `=`는 뗀다. 남은 글자는 `A`~`Z`, `2`~`7`만), 또는 `otpauth://totp/...` 주소(`secret` 칸을 쓴다. `digits`는 6~8, `period`는 0보다 큰 정수, `algorithm`은 SHA1, SHA256, SHA512). `otpauth://hotp`(횟수 기반)는 받지 않는다. 빈 칸은 "키 없음"이다.
- 칸을 비우고 같은 아이디의 로그인을 덮어쓰면 예전 로그인의 2차 인증 키가 새 항목으로 옮겨진다(9.2절). 새 키를 넣으면 새 키가 들어간다.

"한 줄"은 `validation.is_clean_single_line`을 통과한다는 뜻이다. `str.splitlines()`가 자르는 줄바꿈(LF, CR, U+2028, U+2029, U+0085, U+000B, U+000C, U+001C~U+001E), 탭과 그 밖의 제어 문자, 줄과 문단 구분 문자가 없어야 한다.

### 1.4 플러그인 설정 (`browser_credentials/timeouts.py`)

설정은 `plugins.entries.browser-credentials.settings.<이름>`에 둔다. 예: `hermes config set plugins.entries.browser-credentials.settings.open_timeout_seconds 90`. 플러그인은 요청을 만들 때마다 그 요청이 나온 대화의 프로필 설정에서 이 값들을 한 번 읽는다. 바꾼 값은 다음 요청부터 쓰이고 게이트웨이를 다시 시작할 필요가 없다. 진행 중인 요청은 만들 때 정해진 값을 끝까지 쓴다.

| 설정 | 기본값 | 받는 값 | 뜻 |
|---|---|---|---|
| `open_timeout_seconds` | 60 | 15 이상 600 이하의 정수 | 여는 시한(초) |
| `submit_timeout_seconds` | 300 | 60 이상 3600 이하의 정수 | 제출 시한(초) |
| `use_funnel` | `false` | `true` 또는 `false` | 참이면 링크 경로를 Tailscale Funnel로 더한다. 링크는 인터넷에서 열린다(7절). |
| `https_port` | 10000 | 1 이상 65535 이하의 정수 | 링크 경로를 더하는 Tailscale HTTPS 포트(7절). 0.5.x까지는 443으로 고정이었다. |
| `keychain_lock_after_seconds` | 300 | 0, 또는 30 이상 86400 이하의 정수 | 프로필 키체인 파일(8.4절)을 쓰지 않은 채 이 시간(초)이 지나면 잠근다. 0이면 시간으로는 잠그지 않는다. 잠자기에 잠그는 설정은 늘 켠다. |

- 두 시한 설정은 정수만 받는다. `true`/`false`, 소수(`90.0`), 문자열(`"90"`), 목록, 범위 밖 값은 거부한다. 거부한 설정만 기본값을 쓰고 다른 설정은 영향이 없다. 로그에 경고가 한 줄 남는다: `browser-credentials: setting open_timeout_seconds is not an integer from 15 to 600 (got <표시>); using 60`. `<표시>`는 값이 수(int, float, bool)이면 그 값, 그 밖의 형이면 형 이름(`str`, `list` 등)만이다. 문자열 내용은 적지 않는다. 같은 프로세스에서 같은 설정의 같은 표시는 한 번만 경고한다. 설정이 없으면 경고 없이 기본값이다.
- `use_funnel`은 `true`일 때만 켠다. 없거나 `false`이면 끈다. 그 밖의 값은 끈 것으로 보고 경고 한 줄을 남긴다: `browser-credentials: setting use_funnel is not true or false (got <표시>); using false`.
- `https_port`는 정수만 받는다. `true`/`false`, 소수(`8444.0`), 문자열(`"8444"`), 범위 밖 값(0, 70000)은 거부하고 10000을 쓴다. 로그에 경고가 한 줄 남는다: `browser-credentials: setting https_port is not an integer from 1 to 65535 (got <표시>); using 10000`(`timeouts.parse_https_port`). 설정은 요청을 만들 때마다 읽는다(`BrowserCredentials.https_port`).
- `keychain_lock_after_seconds`는 정수만 받는다. `true`/`false`, 소수(`90.0`), 문자열(`"300"`), 범위 밖 값(29, 86401)은 거부하고 300을 쓴다. 로그에 경고가 한 줄 남는다: `browser-credentials: setting keychain_lock_after_seconds is not 0 or an integer from 30 to 86400 (got <표시>); using 300`(`timeouts.parse_keychain_lock_after`). 설정은 요청을 만들 때마다 읽고, 요청을 만들 때의 점검과 저장 프로세스의 요청 칸 `keychain_lock_after_seconds`로 넘긴다(8.2절). 서버와 키체인 모듈은 받은 값을 경고 없이 한 번 더 검사한다(`keychain_file.lock_after`).
- `hermes config set`으로 넣은 `90`은 `int`, `90.0`은 `float`, `true`는 `bool`로 읽힌다(2026-11-28 실측).
- 대기 시간이 Hermes가 도구 호출을 실제로 끊는 때보다 길면, 에이전트 도구 경로(`browser_credentials_request`, 일회용 코드, 키체인 잠금 해제, Bitwarden과 Aside 잠금 해제의 링크)에서 요청을 만들 때 로그에 한 줄을 남긴다(`BrowserCredentials.warn_tool_deadline`). 끊는 때는 도구 호출 시한(`timeouts.tools.sequential_call`, 없으면 `timeouts.tools.concurrent_batch`, 기본 420초. `agent.tool_executor._resolve_sequential_tool_timeout()`) + `approvals.timeout` + 60초다(기본 780초). 본체 `agent/tool_executor.py`의 `_poll_sequential_future`는 남은 시간을 `deadline + authorization_gate.excluded_seconds() - now`로 셈한다. 빼는 시간은 사람을 기다린 시간(`tools.approval_human_wait.human_wait_seconds`)이고, 한 번 기다릴 때마다 `human_wait_ceiling()` = `approvals.timeout` + `HUMAN_WAIT_MARGIN_S`(60초)까지만 센다. 플러그인의 대기는 `human_wait_window` 안에서 돈다. 그래서 플러그인은 `human_wait_ceiling()`을 읽어 시한에 더한다. 그 줄: `browser-credentials: the wait for this request (<대기> s) is longer than the time Hermes cuts a tool call off (<합> s: tool call deadline <시한> s + approvals.timeout + 60 s); raise timeouts.tools.sequential_call or lower the plugin's timeouts`. `human_wait_ceiling()`을 읽지 못하면 대기를 시한하고만 비교하고, 길면 `browser-credentials: the wait for this request (<대기> s) is longer than Hermes's tool call deadline (<시한> s); raise timeouts.tools.sequential_call or lower the plugin's timeouts`를 남긴다. 시한을 읽지 못하거나 시한이 없으면(`None`, 0 이하) 남기지 않는다. 값을 자동으로 깎지 않는다. `/browser-credentials` 명령 경로는 도구 호출이 아니라서 남기지 않는다.

본체 `browser_vault`를 막는 가드 설정(`pre_tool_call`, `browser_credentials/plugin.py`)도 같은 곳에 둔다. 넷 다 기본은 켜짐이고 `false`일 때만 끈다(`is not False`). 막는 것은 에이전트가 직접 부른 호출뿐이다. 플러그인이 `ctx.dispatch_tool`로 부른 호출은 `pre_tool_call`을 거치지 않으므로 막히지 않는다(`scripts/plugin_load_check.py`의 `plugin_fill`).

| 설정 | 막는 호출 | 대신 쓰는 도구 |
|---|---|---|
| `intercept_core_code_prompt` | `browser_vault` `action: "enter_code"`(핸들이 있든 없든) | `browser_credentials_enter_code` |
| `intercept_core_save_login` | `browser_vault` `action: "save_login"` | `browser_credentials_request(kind="login")` |
| `intercept_core_unlock` | `browser_vault` `action: "unlock"`, `backend: "bitwarden"`. `onepassword`와 그 밖의 값은 막지 않는다 | `browser_credentials_unlock(target="bitwarden")`(11.8절) |
| `intercept_core_fill` | `browser_vault` `action: "fill"` 가운데 저장된 로그인을 채우는 호출. 훅이 본체 `browser_vault list`(`ctx.dispatch_tool`, 값 없음)로 `handle`의 종류를 읽는다. 종류가 `login`이면 막는다. `payment`(카드, 본체가 사람 확인을 따로 받는다)와 `address`는 지나간다. `handle`이 없거나, 목록에 없거나(잠긴 비밀번호 관리자는 항목을 내지 않는다), 목록을 읽지 못하면 막는다. `list`는 막지 않는다 | 로그인은 `browser_credentials_login`(11.11절). 카드와 주소는 그대로 `browser_vault fill` |

저장된 값 읽기 막기와 가리기(11.18절)의 설정 두 개도 같은 곳에 둔다. 둘 다 기본은 켜짐이고 `false`일 때만 끈다(`is not False`). 훅이 불릴 때마다 읽는다.

| 설정 | 끄면 |
|---|---|
| `intercept_stored_value_reads` | 저장된 값이 결과로 나올 도구 호출을 막지 않는다(`pre_tool_call`의 막기) |
| `redact_stored_values` | 도구 결과에서 아는 값을 가리지 않는다(`transform_terminal_output`, `transform_tool_result`) |

로그인 도구(11.11절)의 설정도 같은 곳에 둔다. 도구를 부를 때마다 읽는다.

| 설정 | 기본값 | 받는 값 | 뜻 |
|---|---|---|---|
| `login_timeout_seconds` | 90 | 20 이상 300 이하의 정수 | `browser_credentials_login` 한 번의 시간 상한(초). 비밀번호를 넣기 전에 넘으면 `timeout`, 넣은 뒤에 넘으면 `submitted`로 끝난다. 칸은 비우지 않는다. 본체의 도구 호출 시한(기본 420초)보다 짧다. |
| `login_hints` | 없음 | `{"<사이트 주소>": {...}}` 표 | 사이트별 힌트. 사이트 주소(`https://host[:port]`)마다 `identifier_selector`, `next_selector`, `submit_selector`(CSS 선택자, 1자에서 200자), `allow_new_password`(`true`/`false`)를 적는다. `success_url_pattern`(0.7.0의 성공 주소 정규식)은 0.8.0에서 쓰지 않는다. 남아 있어도 그 사이트 항목은 버리지 않고(1자에서 200자 글이면 정규식인지 보지 않는다) 그 칸만 읽지 않는다. 도구 인자로는 받지 않는다. |

- `login_timeout_seconds`는 다른 시간 설정과 같은 규칙이다. 정수만 받고, 거부한 값은 90을 쓰며 경고 한 줄을 남긴다: `browser-credentials: setting login_timeout_seconds is not an integer from 20 to 300 (got <표시>); using 90`(`timeouts.parse_login_timeout`).
- `login_hints`에서 틀린 항목(주소가 아닌 키, 표가 아닌 값, 모르는 칸, 빈 선택자, 참/거짓이 아닌 `allow_new_password`)은 그 사이트 항목만 빼고 경고 한 줄을 남긴다: `browser-credentials: login_hints item <번호> left out (field <칸 이름>)`(`login_flow.parse_hints`). 줄에는 항목 번호와 칸 이름만 있고 선택자나 주소는 없다. 표가 아니면 전체를 무시하고 `browser-credentials: setting login_hints is not a table of sites; ignored`를 남긴다.
- 힌트가 있어도 비밀번호가 들어갈 칸은 본체가 고른다(본체의 주소 확인 `_bound_page_origin`과 비밀번호 칸 분류). 힌트의 선택자는 아이디 칸, 다음 단추, 제출 단추에만 쓰인다. `allow_new_password`가 참이면 그 사이트의 `autocomplete="new-password"` 비밀번호 칸을 `current-password`로 바꾼 뒤 본체에 채우기를 맡긴다.

로그인마다 쓸 수 있는 곳과 승인(11.13절)의 설정도 같은 곳에 둔다. 도구와 명령을 부를 때마다 읽는다.

| 설정 | 기본값 | 받는 값 | 뜻 |
|---|---|---|---|
| `login_scope_default` | `open` | `open` 또는 `closed` | 쓸 수 있는 곳을 정하지 않은 로그인을 어떻게 다룰지. `open`이면 어디서든 쓴다(0.6.1까지와 같다). `closed`면 거절한다. 그 밖의 값은 `closed`로 보고 경고 한 줄을 남긴다: `browser-credentials: setting login_scope_default is not open or closed; treated as closed`. |
| `owners` | 없음 | `"<플랫폼>:<사용자 id>"` 목록(예: `["slack:U0123456"]`) | 쓸 수 있는 곳과 승인 필요를 바꾸는 명령(`scope`의 바꾸는 꼴, `scope apply`, `approval`)과 세션을 지우는 명령 `logout`(11.15절)을 쓸 수 있는 사람과, 승인을 물을 수 있는 대화의 사용자. 없으면 이 프로필과 대화할 수 있는 누구나다. 목록이 아니거나, 비었거나, 꼴이 틀린 항목이 하나라도 있으면 아무도 바꾸거나 승인할 수 없고 명령은 설정 오류와 설정 이름을 답한다. 로그 경고: `browser-credentials: setting owners is not a list of platform:user_id; nobody can approve`. |

Aside 금고를 열 때 먼저 쓸 키체인 항목도 같은 곳에 둔다(11.9절).

| 설정 | 기본값 | 받는 값 | 뜻 |
|---|---|---|---|
| `aside_password_keychain_item` | 없음 | 허용 목록(`keychain_items`, 2.2절)의 `id` 문자열 하나, 또는 `{"<금고 식별자>": "<허용 목록 id>"}` 표 | Aside 비밀번호가 든 기존 키체인 항목이다. 문자열이면 금고 계정이 하나일 때 그 계정에, 여럿일 때 앱 계정 `u0`에 연결된 금고 계정에 쓴다. 표이면 금고 식별자(2절 `aside.choices[].id`)마다 쓴다. |

- 허용 목록에 없는 `id`는 쓰지 않는다. 로그에 경고가 한 줄 남는다: `browser-credentials: setting aside_password_keychain_item names an id that is not in keychain_items; not used`. 문자열도 표도 아니면 `browser-credentials: setting aside_password_keychain_item is neither an id nor a table; not used`다. 경고에 값은 넣지 않는다.
- 플러그인은 허용 목록 항목만 읽는다. 읽기는 `/usr/bin/security find-generic-password -s <service> -a <account> -w`(키체인 경로 없음. 사용자의 키체인 검색 목록)의 표준 출력이다. 시한은 5초(`keychain_file._run`)다. 읽지 못하면 그 금고의 키체인 단계를 건너뛰고 경고 한 줄(끝 코드만)을 남긴다.
- 설정이 없으면 키체인 단계를 건너뛰고 바로 링크로 간다.
- 링크로 받은 값은 키체인에 쓰지 않는다. 키체인 값을 고치려면 사람이 `secret` 종류로 그 허용 목록 항목을 따로 고친다.
- 로그인을 Aside 금고에 저장할 때(9.4절)도 같은 항목으로 잠긴 금고를 한 번 연다. 그때 링크는 내지 않는다.

로그인의 저장 위치 Aside 금고(9.4절)를 켜고 끄는 설정도 같은 곳에 둔다.

| 설정 | 기본값 | 받는 값 | 뜻 |
|---|---|---|---|
| `aside_vault_enabled` | 켜짐 | `false`일 때만 끈다(`is not False`) | 켜져 있고 이 장비에 `aside` 실행 파일과 연결된 금고 계정이 있으면 로그인 요청에 Aside 금고 줄을 넣는다(2.1절). 끄면 로그인 요청은 Aside 금고 줄이 없던 때와 같다. |

이 프로필이 쓸 저장 위치를 좁히는 설정도 같은 곳에 둔다(11.14절).

| 설정 | 기본값 | 받는 값 | 뜻 |
|---|---|---|---|
| `enabled_stores` | 없음(모든 저장 위치) | 저장 위치 이름의 목록: `hermes_vault`, `aside_vault`, `env`, `keychain`과 본체에 연결한 비밀번호 관리 앱 이름(예: `bitwarden`) | 이 프로필의 입력 요청, 목록 조회, 금고 열기, 본체 `browser_vault`가 이 목록의 저장 위치만 쓴다. 예: `hermes config set plugins.entries.browser-credentials.settings.enabled_stores '["aside_vault"]'` |

- **이 설정은 틀리면 닫힌다.** 위의 다른 설정은 틀린 값이면 기본값을 쓰고 경고 한 줄을 남긴다. `enabled_stores`는 모르는 이름, 빈 목록, 목록이 아닌 값이면 기본값(모든 저장 위치)으로 돌아가지 않는다. 입력 요청(도구와 명령), 목록 조회(도구와 명령), 금고와 키체인 열기, 일회용 코드 도구가 아무 일도 하지 않고 "설정 오류"와 고칠 설정 이름 `enabled_stores`를 답한다. 본체 `browser_vault`의 `list`, `fill`, `save_login`, `enter_code`도 막는다. 좁히려고 넣은 설정이 틀렸을 때 모두 허용하면 좁히려던 뜻과 반대가 되기 때문이다.
- 이 설정도 요청마다 다시 읽는다. 바꾼 값은 다음 요청부터 쓰이고 게이트웨이를 다시 시작할 필요가 없다.

**0.7.0에서 새로 생긴 설정 한눈에.** 자세한 뜻은 각 표와 적힌 절에 있다. "틀린 값"은 받는 값 밖의 값이다.

| 설정 | 기본값 | 틀린 값일 때 | 절 |
|---|---|---|---|
| `intercept_core_fill` | 켜짐 | `false`가 아니면 모두 켜짐(경고 없음) | 1.4, 11.11 |
| `login_timeout_seconds` | 90 | 90을 쓰고 경고 한 줄 | 1.4, 11.11 |
| `login_hints` | 없음 | 틀린 사이트 항목만 빼고 경고 한 줄(번호와 칸 이름만). 표가 아니면 전체를 무시하고 경고 한 줄 | 1.4, 11.11 |
| `login_scope_default` | `open` | `closed`로 보고 경고 한 줄 | 1.4, 11.13 |
| `owners` | 없음(누구나) | 아무도 바꾸거나 지우거나 승인할 수 없다. 명령은 설정 오류를 답한다 | 1.4, 11.13 |
| `session_files` | 없음 | 틀린 항목만 빼고 경고 한 줄(번호와 칸 이름만). 같은 `id`가 다시 나오면 뒤의 것을 뺀다 | 11.15 |
| `aside_cookie_logout` | 켜짐 | `false`가 아니면 모두 켜짐(경고 없음) | 11.15 |
| `enabled_stores` | 없음(모든 저장 위치) | 닫힌다. 모든 진입점이 일을 하지 않고 설정 오류와 설정 이름을 답한다. 본체 `browser_vault`의 네 동작도 막는다 | 1.4, 11.14 |

시간을 말하는 모든 문장(Slack 링크 메시지, Slack 결과 메시지, 도구 결과)은 그 요청의 시한으로 만든다. 표기는 `timeouts.duration_ko`다. 정수 초 `s`가 60 이하이면 `"{s}초"`, 60으로 나누어떨어지면 `"{s // 60}분"`, 그 밖에는 `"{s // 60}분 {s % 60}초"`다(시간 단위는 쓰지 않는다: 3600은 "60분"). 사례는 `tests/fixtures/duration_ko_cases.json`이고 화면의 시험도 같은 파일을 읽는다. 기본 시한이면 문장은 "60초", "5분"으로 전과 같다.

### 1.5 `browser_credentials/stores/keychain_file.py`

프로필 키체인 파일(8.4절)을 다루는 함수 모듈이다. 표준 라이브러리만 쓴다. 이 파일도 플러그인의 다른 모듈을 import하지 않는다.

| 이름 | 값 | 뜻 |
|---|---|---|
| `SECURITY_PATH` | `"/usr/bin/security"` | `keychain.py`와 같다. |
| `CALL_TIMEOUT_S` | `5.0` | `security` 호출 하나의 시한(초). `keychain.py`와 같다. |
| `MAX_LINE_BYTES` | `2400` | `security -i`에 주는 한 줄의 바이트 한도. 비밀번호가 든 줄이 넘으면 `keychain_password_unsupported`다. |
| `MAX_PASSWORD_CHARS` | `1024` | 키체인 비밀번호의 글자 수 한도. 비밀번호 규칙은 키체인 값 규칙(1.3절)과 같다. |
| `FILE_PREFIX` | `"hermes-"` | 키체인 파일 이름의 앞머리. |
| `FILE_SUFFIX` | `".keychain-db"` | 키체인 파일 이름의 끝. |
| `PROFILE_NAME_RE` | `^[a-z0-9][a-z0-9_-]{0,63}$` | 프로필 이름 규칙(`profiles.PROFILE_NAME_RE`, `default` 포함). |
| `STATE_DIR` | `"secure-input"` | 상태 파일이 있는 폴더 이름(프로필 폴더 아래). |
| `STATE_FILE` | `"keychain-state.json"` | 상태 파일 이름. |
| `INITIAL` | `"initial"` | 상태: 비밀번호가 처음 비밀번호(프로필 이름)다. |
| `CHANGED` | `"changed"` | 상태: 비밀번호가 처음 비밀번호가 아니다. |
| `LOCK_AFTER_DEFAULT_S` | `300` | 설정 `keychain_lock_after_seconds`의 기본값(초). |
| `LOCK_AFTER_MIN_S` | `30` | 그 설정이 받는 가장 작은 값(0 제외). |
| `LOCK_AFTER_MAX_S` | `86400` | 그 설정이 받는 가장 큰 값. |

- 키체인 파일: `~/Library/Keychains/hermes-<프로필 이름>.keychain-db`. 예: `default` 프로필이면 `hermes-default.keychain-db`다. 파일 이름에서 `.keychain-db`를 뗀 `hermes-<프로필>`이 결과 줄과 여는 응답의 `keychain_file`이다.
- 처음 비밀번호는 프로필 이름이다(`default` 프로필이면 `default`).
- 상태 파일: `<프로필 폴더>/secure-input/keychain-state.json`, 권한 0600, 폴더 0700. 임시 파일에 쓴 뒤 `os.replace`로 바꾼다. 내용은 `{"keychain_file": "hermes-<프로필>", "password_state": "initial" | "changed", "updated_at": "<ISO 8601>"}`이고, 비밀번호는 어떤 형태로도 적지 않는다. 파일이 없거나 깨졌거나 `keychain_file`이 다르면 상태는 "모름"(`None`)이다.

### 1.6 목록 조회 (`browser_credentials/inventory.py`, 11.10절)

| 이름 | 값 | 뜻 |
|---|---|---|
| `STORE_TIMEOUT_S` | `20.0` | 저장소 하나(스레드 하나)의 시한(초). 넘기면 그 줄은 `unavailable`/`store_timeout`이다. Hermes 도구 호출 시한보다 충분히 짧다. |
| `TOTAL_TIMEOUT_S` | `30.0` | 다른 프로필 건수 전체의 시한(초). 조회 전체도 이 안에 끝난다. |
| `OTHER_PROFILE_WORKERS` | `2` | 다른 프로필의 건수용 저장 프로세스(`phase: "count"`)를 한 번에 띄우는 수. |
| `FOLD_AFTER` | `20` | 명령 글에서 저장소 하나에 보이는 항목 수. 나머지는 "외 N개"(Aside 금고는 사이트라 "외 N곳")다. |
| `TEXT_LIMIT` | `39000` | 명령 글 전체의 글자 수 한도. Hermes Slack 어댑터의 `MAX_MESSAGE_LENGTH`와 같다. |
| `MASK` | `"***"` | 아이디의 가린 부분. 길이와 상관없이 별 3개다. |

## 2. 요청 명세 `RequestSpec` (`browser_credentials/spec.py`)

| 칸 | 규칙 |
|---|---|
| `kind` | `api_key`, `login`, `otp_code`, `secret`, `keychain_password`, `keychain_unlock`, `bitwarden_unlock`, `aside_unlock` |
| `purpose` | 필수, 1자에서 200자, 한 줄, 유니코드 Cf 글자 없음(`validation.has_format_char`. 이유 문장과 같은 규칙) |
| `label` | 필수, 1자에서 80자, 한 줄, 유니코드 Cf 글자 없음 |
| `requester` | `{"type": "agent" 또는 "user", "profile", "platform", "session_key", "user_id"}` |
| `target_profile` | 프로필 이름 |
| `profile_editable` | 참이나 거짓. `otp_code`는 항상 거짓이다. `secret`은 이 값과 관계없이 요청한 프로필로만 받는다(4절). |
| `overwrite` | 참이나 거짓, 기본 거짓. 사용자가 이미 있는 값을 덮어써도 된다고 한 요청만 참이다(6.5절). 참·거짓이 아니면 `SpecError("overwrite", ...)`. `otp_code`는 항상 거짓이다. |
| `env_var` | `api_key`에서만. `^[A-Z_][A-Z0-9_]*$` 전체 일치, `BROWSER_CREDENTIALS_`나 0.8.x의 `SECURE_INPUT_`로 시작하지 않음, Hermes의 `hermes_cli.config.validate_env_var_name_for_write`가 받아들임(그 검사를 불러오지 못하면 거절). |
| `origin` | `login`에서만. 경로 없는 `https://` 주소. `spec.normalize_origin(origin)`과 같아야 한다(호스트는 `xn--` punycode 소문자, 443 포트는 뺀다). |
| `site` | `otp_code`에서만. ASCII 호스트 이름(`spec.normalize_hostname`으로 먼저 바꾼다). |
| `hermes_root` | 기본 프로필 폴더의 절대 경로. 모든 프로필 폴더의 기준이다. |
| `stores` | 아래 2.1절 |
| `keychain` | 아래 2.2절 |
| `aside` | `aside_unlock`과, Aside 금고 줄이 있는 `login`에서만(다른 종류는 `SpecError("aside", ...)`). 아래 "`aside_unlock`" 문단과 "`login`의 Aside 금고" 문단 |
| `enabled_stores` | 없거나(`null`) 이 플러그인 저장소 이름(`STORE_NAMES`)의 겹치지 않는 목록. 요청한 프로필의 설정 `enabled_stores`(11.14절)를 이 플러그인의 저장소로 줄인 것이다(`store_policy.plugin_stores`). 있으면 `stores`의 줄은 그 종류의 저장소 가운데 이 목록에 있는 것뿐이다(2.1절). 저장소가 없는 종류에서는 늘 `null`이다. 어기면 `SpecError("enabled_stores", ...)` |
| `aside_keychain` | Aside 금고 줄이 있는 `login`에서만. `{"<금고 식별자>": {"service", "account"}}`. 그 금고 계정의 Aside 비밀번호가 든 허용 목록 키체인 항목의 이름이다(1.4절 `aside_password_keychain_item`). 값이 아니다. 여는 응답에는 나가지 않는다. 열쇠는 `aside.choices`의 `id`여야 한다. 어기면 `SpecError("aside_keychain", ...)` |

검사에 걸리면 `SpecError(field, reason)`이다. 걸린 값은 오류에 넣지 않는다.

**`keychain_password`와 `keychain_unlock`.** 두 종류는 요청한 프로필의 키체인 파일만 다룬다(8.6절).

- `profile_editable`은 거짓이어야 한다. 참이면 `SpecError("profile_editable", ...)`.
- `target_profile`은 `requester.profile`과 같아야 한다. 다르면 `SpecError("target_profile", ...)`. 플러그인은 그 전에 "다른 프로필의 키체인은 이 세션에서 다룰 수 없습니다. 요청을 만들지 않았습니다."로 거절한다(11.4절).
- `overwrite`는 거짓이어야 한다. `env_var`, `origin`, `site`는 `null`이다. `stores`는 빈 목록이고 `keychain`은 없다(`otp_code`와 같다).

**`bitwarden_unlock`.** Bitwarden 마스터 비밀번호를 받아 그 대화의 Hermes가 Bitwarden 금고를 여는 데 한 번 쓴다(11.8절). 아무 데도 저장하지 않는다.

- `profile_editable`은 거짓이어야 한다. 참이면 `SpecError("profile_editable", ...)`.
- `target_profile`은 `requester.profile`과 같아야 한다. 다르면 `SpecError("target_profile", ...)`. 금고를 여는 것은 그 대화의 Hermes이기 때문이다.
- `overwrite`는 거짓이어야 한다. 참이면 `SpecError("overwrite", ...)`.
- `env_var`, `origin`, `site`는 받지 않는다(넘기면 그 칸의 `SpecError`). `stores`는 빈 목록이고 `keychain`은 받지 않는다(`SpecError("keychain", ...)`).

**`aside_unlock`.** Aside 비밀번호를 받아 Aside 브라우저의 금고(Aside Vault) 하나를 여는 데 한 번 쓴다(11.9절). 아무 데도 저장하지 않는다. `profile_editable`, `target_profile`, `overwrite`, `env_var`, `origin`, `site`, `stores`, `keychain`의 규칙은 `bitwarden_unlock`과 같다. 이 종류만 칸 `aside`가 있고 반드시 있어야 한다.

- `aside`: `{"choices": [{"id", "profiles", "account", "sync"}...], "selected": <id 또는 null>}`. 칸은 정확히 이 둘이다(`spec.ASIDE_FIELD_KINDS`. 다음 판의 `login`도 같은 칸을 쓴다).
  - `choices`는 1개에서 20개다. `aside_unlock`에서는 아직 잠긴 금고 계정들이다.
  - `id`는 금고 식별자다. Aside 금고 계정 id(`pwmAccountId`)의 sha256 16진수 앞 8자이고, 서로 달라야 한다. 실제 금고 계정 id, 앱 계정 id, 브라우저 프로필 id는 명세에 들어가지 않는다.
  - `profiles`는 그 금고 계정에 연결된 브라우저 프로필의 이름(`aside host profiles`의 `LABEL`) 목록이다. 이름마다 한 줄 1자에서 100자이고, 20개까지다.
  - `account`는 금고 계정의 이메일이다. 이메일이 없으면 이름이고, 둘 다 없으면 빈 문자열이다. 한 줄 320자까지다. 이 값은 여는 응답(3.1절)에만 나가고, Slack 글, 도구 결과, 로그, 감사 로그에는 나가지 않는다. `RequestSpec`의 `repr`에도 나오지 않는다(`field(repr=False)`).
  - `sync`는 그 금고 계정의 동기화가 켜져 있는지(`syncEnabled`)다. 참이나 거짓이다.
  - `selected`는 `choices` 안의 `id`이거나 `null`이다. `choices`가 1개이면 그 `id`여야 한다.
- 어기면 `SpecError("aside", ...)`이다. 오류에 값은 넣지 않는다.

**`login`의 Aside 금고.** 이 장비가 Aside 금고를 쓸 수 있으면(2.1절) 로그인 명세에 `stores`의 `aside_vault` 줄과 칸 `aside`가 함께 있다. 둘 중 하나만 있으면 `SpecError("aside", ...)`다.

- `aside`의 모양은 `aside_unlock`과 같고, `choices`의 항목마다 `count`가 더 있다: `{"id", "profiles", "account", "sync", "count"}`(`spec.ASIDE_LOGIN_CHOICE_KEYS`).
- `choices`는 연결된 모든 금고 계정이다. 같은 금고 계정에 연결된 브라우저 프로필은 한 항목의 `profiles`로 묶인다.
- `count`는 그 금고 계정에서 이 사이트의 호스트와 `url_index.domain`이 같은 항목 수다(금고 화면 없이 `vault.encrypted.db`를 `mode=ro`로 읽는다. `aside.host_item_count`). 읽지 못하면 `null`이다. 0 이상의 정수가 아니면 `SpecError("aside", ...)`다.
- `selected`는 에이전트가 `aside_vault` 인자로 고른 id, 금고 계정이 하나이면 그 id, 그 밖에는 `null`이다.

### 2.1 `stores`

- `otp_code`, `keychain_password`, `keychain_unlock`이면 빈 목록이다. 그 밖에는 요청이 내놓는 저장소(`spec.offered_stores`)가 모두 `STORE_NAMES`의 순서로 들어간다. 내놓는 저장소는 `KIND_STORES[kind]`에서 `OPTIONAL_STORES`(`aside_vault`, `bitwarden`)를 빼고, 이 장비가 Aside 금고를 쓸 수 있을 때만 `aside_vault`를, Bitwarden 줄을 내놓을 때만 `bitwarden`을 더한 것이다. Bitwarden 줄은 Hermes가 이 프로필의 Bitwarden 세션 열쇠를 쥐고 있거나 에이전트가 `stores`에 `bitwarden`을 넣었을 때 내놓는다(`bitwarden_precheck.offer`, 9.5절).
- 로그인의 Aside 금고를 "쓸 수 없음"은 다음 가운데 하나다. 이 판정은 금고 화면을 열지 않는다(`BrowserCredentials.aside_offer`).
  - 설정 `aside_vault_enabled`가 `false`다(사유 `aside_vault_disabled`).
  - `aside` 실행 파일이 없다(`aside_not_found`).
  - 연결된 금고 계정이 0개다(`no_vault_account`).
- 쓸 수 없으면 로그인 명세는 Aside 금고가 없던 때와 글자 그대로 같다: 줄은 `hermes_vault` 하나이고 `fixed`가 참이며 칸 `aside`가 없다. 쓸 수 있으면 줄은 `hermes_vault`, `aside_vault` 둘이고 둘 다 `fixed`가 거짓이다. 기본으로 켜지는 줄은 `hermes_vault` 하나다(`KIND_DEFAULT_STORES`). 적어도 한 줄은 켜져 있어야 한다.
- 칸 `enabled_stores`가 있으면 내놓는 저장소는 위의 저장소 가운데 그 목록에 있는 것뿐이다(11.14절). 남는 줄이 하나이면 그 줄은 종류의 기본값이 아니어도 미리 켜지고(`by: "default"`) `fixed`가 참이다. 예: 설정이 `[aside_vault]`인 프로필의 로그인 명세는 `aside_vault` 한 줄이고, 그 줄이 켜진 채 고정된다. 남는 줄이 없으면 명세를 만들지 않는다(`SpecError("stores", "this profile uses no store of this kind")`). 플러그인은 그 전에 11.14절의 문장으로 거절한다. 에이전트가 목록 밖 저장소를 넣으면 `SpecError("stores", "this profile does not use that store")`이고, 플러그인은 그 전에 11.14절의 문장으로 거절한다.
- Aside 앱이 떠 있지 않은 것은 "쓸 수 없음"이 아니다. 줄은 들어가고, 요청을 만들 때의 점검(6.1절)이 그 줄을 `available` 거짓, 사유 `aside_not_running`으로 표시한다.
- 항목은 `{"store", "selected", "fixed", "by", "reason", "needed"}`다.
  - `selected`는 미리 켜졌는지다.
  - `fixed`는 내놓는 저장소가 하나뿐인지다. `fixed`가 참이면 `selected`도 참이다.
  - `by`는 미리 켜진 까닭이다. `agent`(에이전트가 `stores`에 넣음), `history`(그 값이 전에 저장된 곳, `api_key`에서만), `default`(종류의 기본값), `null`(미리 켜지지 않음) 가운데 하나다. 둘 이상에 해당하면 `agent`, `history`, `default` 순으로 앞의 것을 쓴다. `selected`가 거짓이면 `null`이다.
  - `reason`은 `null`이거나 한 줄 1자에서 120자다. `needed`는 참이나 거짓이다. 에이전트가 넘기지 않은 저장소는 `reason`이 `null`, `needed`가 거짓이다.
- 에이전트가 넘긴 `stores`가 목록이 아니거나, 비었거나, 겹치거나, 모르는 이름이거나, 그 종류가 고를 수 없는 저장소이거나, 모르는 칸이 있거나, `needed`가 참·거짓이 아니거나, `reason`이 규칙에 맞지 않으면 요청을 만들지 않는다(`SpecError("stores", ...)`). Aside 금고를 쓸 수 없는 장비에서 `aside_vault`를 넣으면 플러그인이 그 전에 사유 낱말과 함께 거절한다(11.2절).
- "전에 저장된 곳"은 `<hermes_root>/secure-input/placements.json`(0600)에 남는다. 열쇠는 `api_key|<변수 이름>`, `login|<사이트 주소>`, `secret|<keychain_item>`이고, 저장소마다 저장된 곳(프로필과 변수 이름, 프로필과 사이트 주소와 항목 번호, service와 account)과 시각만 적는다. 값과 아이디는 적지 않는다. 미리 켜기에 쓰는 것은 `api_key`뿐이다.

### 2.2 `keychain`

`KIND_STORES[kind]`에 `keychain`이 있을 때(`api_key`, `secret`)만 있다. 모양은 `{"id", "service", "account", "listed", "label", "used_by"}`다. `spec.resolve_keychain(kind, keychain_item, env_var=..., allow=..., keychain_chosen=...)`이 다음 규칙으로 만든다.

1. 허용 목록은 플러그인 설정 `keychain_items`이고, 항목마다 `{"id", "service", "account", "label", "used_by"}`다. service가 `hermes-secure-input.`로 시작하는 항목은 허용 목록에서 빠진다. 규칙에 맞는 항목 가운데 앞의 20개(`MAX_KEYCHAIN_ITEMS`)만 쓴다. 넘는 항목은 빠지고 경고가 로그에 남는다. 빠진 항목마다 `browser-credentials: keychain_items item <index> left out (field <칸>)` 경고가 한 줄이고, 개수를 넘어 빠진 항목들은 처음으로 빠진 항목의 `index`와 칸 `limit`으로 한 줄만 남는다(`spec.parse_keychain_items`의 경고 `{"index", "field"}`). 경고에 칸의 글자는 넣지 않는다.
2. 도구 설명에는 허용 목록의 `id`, `label`, `used_by`만 한 줄씩 나온다. service와 account는 나오지 않는다. 목록이 비면 "허용된 기존 항목 없음"이 나온다.
3. 허용 목록의 `id`는 `secret`에서만 쓸 수 있다. `api_key`가 그 `id`를 넘기면 요청을 만들지 않는다.
4. 넘긴 이름이 허용 목록 항목의 service나 account와 같으면(대소문자 무시) 요청을 만들지 않는다.
5. `secret`은 `keychain_item`이 필수다. 허용 목록의 `id`이면 그 항목을 쓰고 `listed`가 참이다.
6. 허용 목록 밖의 이름은 `KEYCHAIN_ID_RE`에 맞아야 하고, 항목은 service `hermes-secure-input.<이름>`, account `hermes-secure-input`인 새 항목이다. `listed`는 거짓, `label`과 `used_by`는 `null`이다.
7. `api_key`에서 `keychain_item`을 넘기지 않으면 기본 이름은 변수 이름을 소문자로 바꾸고 `_`를 `-`로 바꾼 것이다(`EXA_API_KEY`이면 `exa-api-key`). 기본 이름을 쓸 수 없고(모양이 맞지 않거나 허용 목록과 겹침) 에이전트가 `stores`에 `keychain`을 넣었으면 요청을 만들지 않는다. 넣지 않았으면 요청은 만들어지고 `id`, `service`, `account`, `label`, `used_by`는 `null`, `listed`는 거짓이다. 그 키체인 줄은 요청을 만들 때의 점검에서 `keychain_name_invalid`로 쓸 수 없게 된다.
8. 그 밖의 모양이 틀린 이름은 요청을 만들지 않는다.

로그인은 키체인에 넣지 않는다. `login`과 `otp_code`가 `keychain_item`을 넘기면 요청을 만들지 않는다.

## 3. 주소와 API

- 경로 토큰은 `secrets.token_urlsafe(32)`(43자)다. 요청 번호는 `uuid4().hex`이고 토큰과 관계가 없다.
- 공개 주소는 `https://<tailnet 호스트>/<토큰>/`(끝에 `/`)다. `/<토큰>/`로 시작하지 않는 경로는 모두 404다(`/<토큰>`처럼 끝의 `/`가 없는 것도 404).
- `GET /<토큰>/`과 정적 파일은 상태가 `created`(여는 시한 안), `opened`(제출 시한 안), `saving`일 때만 200이다. 그 밖에는 410(`gone`, 본문은 일반 텍스트)이다. 정적 파일에는 비밀과 요청 내용이 없다.
- 서버는 `/<토큰>/api/` 아래의 호출을 보낸 Tailscale 계정을 확인하지 않는다(5.1절).
- base64url은 항상 `=` 없이 쓴다.

### 3.1 여는 요청 `POST /<토큰>/api/open`

본문은 `{}`다. 요청 하나에 한 번, 여는 시한 안에서만 200이다. 두 번째 호출과 `saving` 중의 호출은 410 `already_opened`다. 시한이 지난 뒤에는 410 `expired`다. `expired`의 본문에는 그 요청의 여는 시한 `open_deadline_s`(정수 초)가 더 있다: `{"ok": false, "error_code": "expired", "message": "...", "open_deadline_s": 60}`. 화면은 이 값으로 "링크는 만든 뒤 N 안에 열어야 합니다"를 만든다. 다른 오류 낱말의 본문은 3.4절 그대로다.

200 본문:

```json
{"v": 2, "request_id": "...", "kind": "secret",
 "purpose": "...", "label": "...",
 "requester": {"type": "agent", "profile": "default"},
 "target": {"profile": "default", "profiles": ["default", "worker"], "profile_editable": false,
            "env_var": null, "origin": null, "site": null, "overwrite": true,
            "stores": [
              {"store": "keychain", "selected": true, "fixed": true, "by": "agent", "reason": "...", "needed": true,
               "scope": "mac", "ident": "example-unlock-item", "available": true, "unavailable_reason": null,
               "exists": true, "overwrite_allowed": true}],
            "keychain": {"id": "example-vault-password", "service": "example-unlock-item", "account": "example-unlock-item",
                         "listed": true, "new_item": false, "label": "...", "used_by": "...",
                         "keychain_file": null, "default_keychain": "login"}},
 "server_public_key": "<base64url, P-256 비압축 점 65바이트>",
 "sid": "<base64url, 32바이트>",
 "submit_deadline_s": 300, "opened_at": "<ISO 8601>"}
```

- `submit_deadline_s`는 그 요청의 제출 시한(정수 초)이다. 기본값은 300이고 설정 `submit_timeout_seconds`를 따른다(1.4절).
- `target.stores`의 줄은 요청 명세의 `stores`(2.1절)에 다음 칸을 더한 것이다. 순서는 `env`, `hermes_vault`, `aside_vault`, `keychain`이다. `otp_code`이면 빈 목록이다.
  - `scope`는 `profile`(`env`, `hermes_vault`) 또는 `mac`(`aside_vault`, `keychain`)이다.
  - `ident`는 `env`이면 변수 이름, `hermes_vault`와 `aside_vault`이면 사이트 주소, `keychain`이면 키체인 service다. 이름이 없는 키체인(2.2절 7번)이면 `null`이다.
  - `aside_vault` 줄의 `exists`는 늘 `null`이다. 같은 아이디가 있는지는 금고 화면을 열어야 알 수 있고, 요청을 만들 때는 금고 화면을 열지 않는다. 사이트별 항목 수는 `target.aside.choices[].count`다.
  - `available`과 `unavailable_reason`은 요청을 만들 때의 점검(6.1절) 결과다. `unavailable_reason`은 10절의 낱말 가운데 하나이거나 `null`이다.
  - `exists`는 값을 읽지 않고 알 수 있을 때만 참이나 거짓이다. `env`는 변수 줄이 이미 있는지, 이름이 있는 `keychain`은 항목이 이미 있는지, `hermes_vault`는 그 프로필, 그 사이트 주소에 로그인이 1개 이상 있는지다. 점검이 끝나지 않았거나 이름이 없는 키체인이면 `null`이다.
  - `overwrite_allowed`는 그 줄의 `exists`가 참이고 `target.overwrite`가 참이면 참, 아니면 거짓이다. `env`와 `keychain` 줄에만 뜻이 있고 `hermes_vault` 줄은 늘 거짓이다(로그인은 아이디로 본다. 아래 `existing_identifiers`).
- `target.overwrite`는 요청 명세의 `overwrite`(참/거짓)다.
- `target.aside`는 요청 명세에 `aside`(2절)가 있을 때만 있다. 명세의 `{"choices", "selected"}` 그대로이고, `choices[].account`(금고 계정 이메일)가 나가는 곳은 이 여는 응답뿐이다. 화면은 잠긴 금고 계정이 둘 이상이면 `profiles`와 `account`로 고르게 하고, 고른 `id`를 제출의 `aside_vault`로 보낸다.
- `login`의 `target.aside`에는 `overwrite`(참/거짓)가 더 있다. 요청의 `overwrite`가 참이고 `count`가 1 이상인 금고 계정이 하나라도 있으면 참이다(`ServerContext.aside_overwrite_shown`). 참이면 화면은 Aside 줄에 "덮어씁니다" 안내(뜻: 같은 아이디의 항목이 있으면 덮어씁니다)를 보일 수 있다. 서버는 이 안내를 보낸 요청에서, 사람이 고른 금고 계정의 `count`가 1 이상일 때만 Aside 덮어쓰기를 허락한다(6.5절). 로그인 `choices`의 항목에는 `count`가 있다(2절).
- `target.existing_identifiers`는 `login`에서만 있다. 요청한 프로필, 그 사이트 주소에 저장된 로그인 아이디의 목록이다(`strip` 뒤 값, 중복 제거, 정렬, 최대 50개, 없으면 빈 목록). 화면은 넣은 아이디를 `strip`한 뒤 대소문자를 구분해 이 목록과 비교한다. 이 목록은 로그(12절)에 쓰지 않는다.
- `target.keychain`은 `stores`에 `keychain`이 있을 때만 있다. `new_item`은 `listed`가 거짓이고 그 줄의 `exists`가 거짓일 때만 참이다. 이름이 없는 키체인이면 `id`, `service`, `account`, `label`, `used_by`는 `null`, `listed`와 `new_item`은 거짓이다. 화면은 service와 account를 보여 주기만 하고 서버로 돌려보내지 않는다.
- `keychain_password`와 `keychain_unlock`의 200 본문은 `kind`가 그 종류이고, `target.stores`가 빈 목록이고, `target.profile_editable`이 거짓이고, `target.keychain` 대신 `target.keychain_file`이 있다. 예(`keychain_password`, 상태 `initial`):

```json
"target": {"profile": "default", "profiles": ["default", "worker"], "profile_editable": false,
           "env_var": null, "origin": null, "site": null, "overwrite": false, "stores": [],
           "keychain_file": {"name": "hermes-default", "exists": true, "needs_current": false}}
```

  - `name`은 요청한 프로필의 키체인 파일 이름 `hermes-<프로필>`이다.
  - `keychain_password`: 서버는 요청을 만들 때 저장 프로세스를 `phase: "inspect"`로 한 번 띄워 파일의 상태를 읽는다(8.6절). `exists`는 파일이 있는지다. `needs_current`는 상태가 `changed`일 때 참이다. 그때 화면은 "지금 비밀번호" 칸을 보인다. 상태가 `initial`이면 플러그인이 지금 비밀번호(프로필 이름)를 알므로 묻지 않는다. 파일이 없거나 점검이 답하지 않으면 `exists`와 `needs_current`는 거짓이다. 그때 제출은 새 비밀번호로 파일을 만든다.
  - `keychain_unlock`: `{"name": "hermes-<프로필>", "exists": true, "needs_current": true}`로 늘 같다. 이 요청은 잠긴 `changed` 파일에만 만들어진다(11.5절).
- `target.keychain.keychain_file`은 이 플러그인 전용 항목(`listed` 거짓)이면 요청한 프로필의 키체인 파일 이름 `hermes-<프로필>`(8.4절)이고, 허용 목록 항목이거나 이름이 없는 키체인이면 `null`이다. 화면은 이 값을 보여 주기만 한다. 사용자가 화면에서 프로필을 바꾸면 저장은 바꾼 프로필의 파일에 간다. 그래서 화면은 `hermes-<바꾼 프로필>`로 보여도 된다.
- `target.keychain.default_keychain`은 허용 목록 항목(`listed` 참)이 저장될 그 Mac의 기본 키체인 이름이다. 요청을 만들 때의 점검(6.1절)이 `security default-keychain`으로 읽은 경로의 파일 이름에서 끝의 `.keychain-db` 또는 `.keychain`을 뗀 문자열이다(예: `/Users/x/Library/Keychains/login.keychain-db`이면 `login`). 두 접미사 어느 것도 아니면 파일 이름 그대로다. 위 예시의 `login`은 기본 키체인을 바꾸지 않은 Mac의 값이고, 기본 키체인을 바꾼 Mac에서는 그 키체인의 이름이다. 경로를 읽지 못했거나(시간 초과, 종료 코드가 0이 아님, 빈 출력) 점검이 답하지 않았거나, 전용 항목이거나 이름이 없는 키체인이면 `null`이다. 서버는 이름을 지어내지 않는다. 화면은 문자열일 때만 전용 항목의 `keychain_file`과 같은 자리, 같은 캡션("키체인 이름")으로 보이고, `null`이거나 칸이 없으면(이 칸이 없던 서버) 그 줄을 보이지 않는다. `keychain_file`의 뜻은 바뀌지 않는다.

### 3.2 제출 `POST /<토큰>/api/submit`

본문:

```json
{"v": 2, "sid": "...", "client_public_key": "<base64url 65바이트>", "iv": "<base64url 12바이트>",
 "ciphertext": "<base64url, 암호문 뒤에 GCM 태그 16바이트>"}
```

답:

- 성공(저장): 200 `{"ok": true, "result": {"status": "saved", "partial": false, "stores": [<저장소 결과 줄>], "storage": {...}, "label": "..."}}`. `stores`에는 그 제출에서 켜진 저장소만 `STORE_NAMES`의 순서로 들어간다. 저장이 확인된 곳이 1곳 이상이고 나머지가 실패했거나 결과를 모르면 `partial`이 참이다.
- 성공(`otp_code` 전달): 200 `{"ok": true, "result": {"status": "delivered", "storage": {...}, "label": "..."}}`.
- 성공(`bitwarden_unlock` 전달): 200 `{"ok": true, "result": {"status": "delivered", "storage": {"type": "bitwarden", "profile": "<요청한 프로필>", "origin": null, "env_var": null, "item_id": null}, "label": "..."}}`. 비밀번호는 부모에게 한 번 넘어갔고, 잠금 해제가 됐는지는 아직 모른다. 화면은 "잠금 해제 결과는 대화에서 알려 드립니다"는 뜻을 보인다.
- 성공(`aside_unlock` 전달): 200 `{"ok": true, "result": {"status": "delivered", "storage": {"type": "aside", "profile": "<요청한 프로필>", "origin": null, "env_var": null, "item_id": null}, "label": "..."}}`. 비밀번호와 고른 금고 식별자는 부모에게 한 번 넘어갔고(`Outcome.code`, `Outcome.meta["aside_vault"]`), 잠금 해제가 됐는지는 아직 모른다. 이메일은 답에 없다.
- 성공(`keychain_password`, `keychain_unlock`): 200 `{"ok": true, "result": {"status": "saved", "partial": false, "stores": [], "storage": {"type": "keychain_file", "keychain_file": "hermes-<프로필>", "action": "password_changed" | "unlocked", "profile": "<프로필>"}, "label": "..."}}`. `action`이 무엇을 했는지 가린다. 새 끝 상태는 없다.
- `keychain_password`, `keychain_unlock`의 실패 답(6.2절 아래 목록):
  - 지금 비밀번호(`keychain_password`의 `current_password`)나 잠금 해제 비밀번호(`keychain_unlock`의 `password`)가 틀림: 422 `wrong_password`. 실패로 센다. 요청은 `opened`로 돌아가고 아무것도 바뀌지 않았다.
  - 여는 응답 뒤에 파일의 상태가 바뀜(`keychain_password`) 또는 파일이 사라짐(`keychain_unlock`): 422 `{"ok": false, "error_code": "store_unavailable", "message": "...", "stores": [], "reason": "keychain_state_changed" | "keychain_missing"}`. 실패로 세지 않는다. 요청은 `opened`로 돌아가고 아무것도 바뀌지 않았다.
  - 결과를 모름(시한을 넘김, 결과 줄 없음, `security` 호출이 시한을 넘김): 422 `storage_failed`(`result_unknown: true`, `stores: []`). 요청은 `failed`(`store_timeout` 또는 `no_result`)로 끝났다. 상태 파일은 고치지 않았다.
  - 그 밖의 실패(`keychain_unavailable`, `bad_home` 등): 422 `storage_failed`(`result_unknown: false`, `stores: []`). 실패로 센다.
- `storage`는 처음으로 저장된 저장소(순서 `env`, `hermes_vault`, `aside_vault`, `keychain`)를 가리킨다. 칸은 `type`, `profile`, `origin`, `env_var`, `item_id`이고 해당하지 않는 칸은 `null`이다. `type`은 `env`, `vault`, `aside_vault`, `keychain`, `browser_page`, `bitwarden`, `aside` 일곱이다(`bitwarden`은 `bitwarden_unlock`의 전달이고, `aside`는 `aside_unlock`의 전달이다). `aside_vault`이면 `vault`(금고 식별자)가 더 있다. `keychain`이면 `service`와 `account`가 더 있다. `otp_code`는 `{"type": "browser_page", "profile": <요청한 프로필>, 나머지 null}`이다.
- 쓸 수 없는 저장소가 있음: 422 `{"ok": false, "error_code": "store_unavailable", "message": "...", "stores": [{"store": "keychain", "reason": "keychain_acl_denied"}]}`. `stores`에는 쓸 수 없는 저장소만 든다. 아무 데도 쓰지 않았다. 실패로 세지 않고 요청은 `opened`로 돌아간다. 덮어쓰기 허용이 없는 대상에 값이 있으면 `reason`은 `would_overwrite`다(6.5절).
- 하나도 저장하지 못함: 422 `{"ok": false, "error_code": "storage_failed", "message": "...", "result_unknown": false, "stores": [<저장소 결과 줄>]}`. 실패로 센다. 프로필 폴더를 찾지 못한 경우도 이 모양이고 `stores`는 빈 목록이다.
- 결과를 모름: 422 `{"ok": false, "error_code": "storage_failed", "message": "...", "result_unknown": true, "stores": [<저장소 결과 줄>]}`. 요청은 이미 `failed`로 끝났다. 화면은 다시 보내기를 보여 주지 않는다.
- 저장 중: 409 `{"ok": false, "error_code": "saving_in_progress", "message": "..."}`. 첫 제출의 잠금을 기다리지 않고 바로 답한다.
- 저장하는 동안 제출 시한이 지났거나 부모나 종료 신호가 요청을 끝내기로 했고, 아무것도 쓰지 않았거나 하나도 저장하지 못한 경우: 410 `deadline_passed`. 저장하는 종류(`api_key`, `login`, `secret`)의 제출이 이 답을 받으면 화면은 시간 초과 화면 대신 "저장했는지 알 수 없습니다" 끝 화면(`result_unknown`)을 보인다. 값은 이미 서버로 갔고 키체인 본 항목이 바뀌었을 수 있기 때문이다(`main_touched`).
- 그 밖의 실패: 4xx `{"ok": false, "error_code": "...", "message": "<한국어, 값 없음>"}`.

**저장소 결과 줄** (제출 응답, 부모에게 가는 결과, 저장 프로세스의 출력에서 같은 모양)

| 칸 | 저장소 | 뜻 |
|---|---|---|
| `store` | 모두 | 저장소 이름 |
| `saved` | 모두 | `true`(저장 확인), `false`(저장하지 못함을 앎), `null`(모름) |
| `replaced` | 모두 | `saved`가 `true`일 때만 참이나 거짓, 그 밖에는 `null`. `env`는 같은 변수 줄이 이미 있었는지, `hermes_vault`는 예전 항목을 1개 이상 지웠는지, `keychain`은 같은 항목이 이미 있었는지다. |
| `error` | 모두 | 10절의 낱말 또는 `null` |
| `env_var`, `profile` | `env` | 변수 이름과 프로필 |
| `origin`, `item_id`, `profile` | `hermes_vault` | 사이트 주소, Hermes가 준 항목 번호, 프로필 |
| `has_otp`, `removed_count`, `replace_error`, `otp_kept` | `hermes_vault` | 부모에게 가는 결과에만 있다. 제출 응답에는 넣지 않는다. `otp_kept`는 예전 로그인의 2차 인증 키를 새 항목으로 옮겼으면 참이다(9.2절). |
| `origin`, `vault`, `profiles` | `aside_vault` | 사이트 주소, 금고 식별자(2절, 8자), 그 금고 계정에 연결된 프로필 이름. 금고 계정의 실제 id와 이메일, 아이디는 넣지 않는다. `replaced`는 같은 아이디 항목의 비밀번호를 고쳤으면 참, 새 항목을 넣었으면 거짓이다. |
| `otp_saved`, `cache_cleaned`, `residue` | `aside_vault` | `otp_saved`: 2차 인증 키를 넣었으면 참, 보냈는데 넣지 않았으면 거짓(고치기와 칸을 찾지 못한 넣기), 보내지 않았으면 `null`. `cache_cleaned`: 캐시 정리 뒤 남은 파일이 0개면 참. `residue`: 프로필의 `Sessions` 폴더에서 새 값을 찾았으면 참(지우지 않는다). 9.4절 |
| `service`, `account`, `listed` | `keychain` | 항목 이름과 허용 목록에서 왔는지 |
| `keychain_file` | `keychain` | 전용 항목이면 쓴 키체인 파일의 이름 `hermes-<프로필>`(8.4절), 허용 목록 항목이면 `null`. 결과 줄이 오지 않았어도 서버가 채운다. |
| `default_keychain` | `keychain` | 허용 목록 항목이면 쓴 기본 키체인의 이름(3.1절 `target.keychain.default_keychain`과 같은 규칙), 전용 항목이거나 읽지 못했으면 `null`. 결과 줄이 오지 않았으면 `null`(서버가 채운 값)이다. 화면만 쓴다. 부모의 도구 결과(`plugin.TOOL_ROW_KEYS`), 로그, Slack 글에는 넣지 않는다. |
| `keychain_created` | `keychain` | 이번 저장이 키체인 파일을 새로 만들었으면 참, 아니면 거짓. 허용 목록 항목은 늘 거짓이다. 결과 줄이 오지 않았으면 거짓(서버가 채운 값)이다. |
| `new_item` | `keychain` | 저장할 때 쓰기 순서 (가)에서 항목이 없었고 `listed`가 거짓이면 참. 여는 응답의 `keychain.new_item`과 다를 수 있다. |
| `tmp_left` | `keychain` | 임시 항목이 남았으면 참, 아니면 거짓, 결과 줄이 오지 않았으면 `null` |
| `main_touched` | `keychain` | 쓰기 전에 있던 본 항목에 쓰기 (라)를 시작했으면 참(예전 값이 바뀌었을 수 있다). 없던 항목을 새로 만드는 쓰기에서는 거짓(`false`)이다. (라)에 닿지 않았으면 거짓, 결과 줄이 오지 않았으면 `null` |
| `main_created` | `keychain` | 쓰기 전에는 없던 본 항목에 쓰기 (라)를 실행했고, 그 쓰기가 실패했다고 확인되지 않았으면 참(그 이름의 항목이 새로 생겼고 이번 값이 들어 있을 수 있다). 곧 (라)의 끝 코드가 0이거나 (라)가 시한을 넘겼으면 참이고, (라)의 끝 코드가 0이 아니고 되읽기가 같지 않으면(`keychain_write_failed`) 거짓이다. `main_touched`와 같은 자리에서 정하고 둘이 함께 참인 일은 없다. (라)에 닿지 않았으면 거짓, 결과 줄이 오지 않았으면 `null`. 같은 요청 안에서 앞선 저장이 `main_created: true`로 실패한 항목에 뒤 저장이 또 실패하면, 서버는 그 줄을 `main_touched: false`, `main_created: true`로 고쳐 보낸다(그 항목에는 이 요청 전의 값이 없었다). 같은 요청 안에서 앞선 저장이 `main_created: true`로 실패한 항목에 뒤 저장이 성공하면, 서버는 그 줄을 `replaced: false`로, 허용 목록 밖 항목이면 `new_item: true`로 고쳐 보낸다(그 항목에는 이 요청 전의 값이 없었다). 이 기억은 그 요청의 서버 프로세스 메모리에만 있다. |

### 3.3 취소 `POST /<토큰>/api/cancel`

본문은 `{"sid": "..."}`다. 성공하면 200 `{"ok": true, "result": {"status": "cancelled"}}`이고 요청은 `cancelled`(detail `user_cancelled`)로 끝난다. sid가 틀렸거나 없거나 아직 열지 않은 요청이면 403 `bad_sid`, 이미 끝났으면 410 `deadline_passed`, 저장 중이면 409 `saving_in_progress`다. 저장 중의 취소 거절은 실패로 세지 않고, 끝낼 사유로 기록하지 않으며, 로그 줄도 쓰지 않는다.

### 3.4 HTTP 오류 낱말

본문은 모두 `{"ok": false, "error_code": <낱말>, "message": <아래 문장>}`이다(`gone`만 일반 텍스트). 여는 요청의 `expired`에만 `open_deadline_s`가 더 있다(3.1절).

| 낱말 | HTTP | 실패로 세나 | 문장 |
|---|---|---|---|
| `already_opened` | 410 | 아니요 | 이 링크는 이미 열렸습니다. 새 링크를 요청하세요. |
| `expired` | 410 | 아니요 | 링크가 만료되었습니다. 새 링크를 요청하세요. |
| `bad_sid` | 403 | 예 (제출만) | 세션이 맞지 않습니다. 페이지를 새로 열어 주세요. |
| `decrypt_failed` | 400 | 예 | 암호화된 값을 풀지 못했습니다. 다시 제출해 주세요. |
| `invalid_payload` | 400 | 예 | 입력 형식이 올바르지 않습니다. 입력값을 확인해 주세요. |
| `storage_failed` | 422 | 예 (`result_unknown`이 참이면 해당 없음) | 값을 저장하지 못했습니다. 다시 시도해 주세요. |
| `masked_value` | 422 | 예 | 가려진 값처럼 보여 저장하지 않았습니다. 원래 키 전체를 붙여 넣어 주세요. |
| `replayed` | 409 | 예 | 이미 받은 제출입니다. 다시 제출해 주세요. |
| `deadline_passed` | 410 | 아니요 | 제출 시간이 지났습니다. 새 링크를 요청하세요. |
| `too_many_attempts` | 429 | (5번째 실패의 답) | 실패가 너무 많아 이 요청을 끝냈습니다. 새 링크를 요청하세요. |
| `already_submitted` | 409 | 아니요 | 이미 제출이 끝난 요청입니다. |
| `saving_in_progress` | 409 | 아니요 | 저장 중입니다. 저장이 끝날 때까지 기다려 주세요. |
| `result_unknown` | 422 | 아니요 | 입력 또는 정리 결과를 확인할 수 없습니다. 자동으로 재시도하지 마세요. 인증 완료를 뜻하지 않습니다. |
| `native_denied` | 422 | 아니요 | 대상 확인을 통과하지 못해 이 요청을 종료했습니다. |
| `store_unavailable` | 422 | 아니요 | 지금 쓸 수 없는 저장 위치가 있어 아무 데도 저장하지 않았습니다. |
| `wrong_password` | 422 | 예 | 비밀번호가 맞지 않습니다. 다시 입력해 주세요. |
| `store_failed` | 422 | 아니요 (요청을 끝낸다) | 저장 위치를 쓸 수 없어 이 요청을 끝냈습니다. 새 링크를 요청하세요. |
| `not_found` | 404 | 아니요 | 찾을 수 없습니다. |
| `gone` | 410 | 아니요 | 이 링크는 더 이상 쓸 수 없습니다. |
| `bad_origin` | 403 | 아니요 | 허용되지 않은 출처의 요청입니다. |
| `unsupported_media_type` | 415 | 아니요 | JSON 요청만 받습니다. |
| `payload_too_large` | 413 | 아니요 | 요청이 너무 큽니다. |
| `method_not_allowed` | 405 | 아니요 | 허용되지 않은 요청 방식입니다. |
| `internal_error` | 500 | 아니요 | 서버 오류가 났습니다. 다시 시도해 주세요. |

- 5번째 실패는 그 실패의 낱말이 아니라 429 `too_many_attempts`로 답한다. 서버가 바로 내려가 6번째 제출은 닿지 못하기 때문이다.
- 끝난 요청에 온 제출은 `already_submitted`(저장됨, 전달됨), `too_many_attempts`(실패), `deadline_passed`(만료, 취소)다. 실제로는 서버가 2초 안에 내려간다.
- 열기 전에 온 제출은 403 `bad_sid`다.

## 4. 암호화와 제출 내용

- 서버는 요청마다 새 P-256 키 쌍을 만든다. 개인 키는 메모리에만 있다.
- 브라우저: 새 ECDH P-256 키 쌍 → 공유 비밀(x 좌표 32바이트) → HKDF-SHA256(salt = `sid`의 원래 32바이트, info = `hermes-browser-credentials/v1/submit`, 길이 32) → AES-256-GCM 키. iv는 무작위 12바이트다. AAD는 `request_id`의 UTF-8 바이트다.
- 평문은 UTF-8 JSON이다.
  - `{"kind": "api_key", "target_profile": "...", "value": "...", "stores": ["env", "keychain"]}`
  - `{"kind": "login", "target_profile": "...", "identifier_type": "...", "identifier": "...", "password": "...", "otp_secret": "", "stores": ["hermes_vault"]}`
  - `{"kind": "login", ..., "stores": ["hermes_vault", "aside_vault"], "aside_vault": "<금고 식별자>"}` (`aside_vault`는 `stores`에 `aside_vault`가 있을 때만, 그때는 반드시 있다. 명세 `aside.choices`의 `id`가 아니거나, Aside 줄이 꺼졌는데 있거나, 켜졌는데 없으면 `invalid_payload`다. 금고 계정이 하나이면 화면은 그 `id`를 그대로 보낸다)
  - `{"kind": "secret", "target_profile": "...", "value": "...", "stores": ["keychain"]}`
  - `{"kind": "otp_code", "code": "..."}` (`stores` 칸이 없다)
  - `{"kind": "bitwarden_unlock", "password": "..."}` (칸은 정확히 이 둘이다. `target_profile`과 `stores`가 없다. 다른 칸이 있거나 1.3절의 한도를 어기면 `invalid_payload`다)
  - `{"kind": "aside_unlock", "password": "...", "aside_vault": "<금고 식별자>"}` (칸은 정확히 이 셋이다. `password`의 규칙은 `bitwarden_unlock`과 같다. `aside_vault`가 명세 `aside.choices`의 `id`가 아니면 `invalid_payload`다)
  - `{"kind": "keychain_password", "target_profile": "...", "new_password": "...", "current_password": "..."}` (`stores` 칸이 없다. `current_password`는 여는 응답의 `needs_current`가 참일 때만 있어야 하고, 거짓인데 있으면 `invalid_payload`다)
  - `{"kind": "keychain_unlock", "target_profile": "...", "password": "..."}` (`stores` 칸이 없다)
- 다음 가운데 하나라도 어기면 `invalid_payload`다.
  - 평문의 `kind`가 요청의 `kind`와 같다. 모르는 칸이 없다(`login`의 `otp_secret`과 `aside_vault`만 빠져도 된다).
  - `target_profile`은 여는 응답의 `profiles` 안에 있다. `profile_editable`이 거짓이거나 `secret`이면 요청한 프로필과 같다. 화면은 `secret`에서 프로필 고르기를 보여 주지 않고 요청한 프로필을 그대로 보낸다. `secret`의 `target_profile`은 로그를 남길 프로필이고, 플러그인 전용 항목이면 값이 저장될 키체인 파일(`hermes-<프로필>`)의 프로필이다. Slack 링크 메시지의 프로필 줄은 플러그인 전용 항목이면 "저장될 프로필: <프로필> (키체인 hermes-<프로필>)", 허용 목록 항목이면 "로그를 남길 프로필: <프로필> (허용 목록 항목은 Mac 기본 키체인에 있어 프로필과 무관합니다)"다(`notify._profile_line`).
  - `stores`는 필수이고, 1개 이상이고, 겹치지 않고, 여는 응답의 저장소 이름의 부분집합이고, `fixed`인 저장소를 모두 포함한다.
  - 1.3절의 한도와 한 줄 규칙. `api_key`의 `value`는 ASCII다. `secret`의 `value`는 키체인 값 규칙을 지킨다(두 번 입력의 비교는 화면이 한다).
- `keychain_password`와 `keychain_unlock`: `target_profile`은 요청한 프로필과 같아야 한다. 비밀번호 칸(`new_password`, `current_password`, `password`)은 모두 키체인 비밀번호 규칙(1.5절, 키체인 값 규칙과 같다)을 지킨다. "새 비밀번호 확인" 칸은 화면에서만 비교하고 서버에 보내지 않는다. 같은 값을 두 번 보내도 서버가 더 확인할 수 있는 것이 없기 때문이다. 모르는 칸(`stores`, `confirm_password` 등)이 있으면 `invalid_payload`다.
- 여는 응답에서 `available`이 거짓이었던 저장소를 켜서 보내도 `invalid_payload`가 아니다. 쓰기 전 점검으로 간다. 그 사이에 쓸 수 있게 됐을 수 있기 때문이다. 여전히 쓸 수 없으면 `store_unavailable`이다.
- 다시 보내기: 한 번 본 (`client_public_key`, `iv`) 쌍이 다시 오면 처음 결과와 관계없이 `replayed`다.
- 성공은 많아야 한 번이다.

## 5. 응답 헤더와 요청 검사

모든 응답에 다음 헤더가 붙는다(`Server` 헤더는 없다).

```
Cache-Control: no-store
Referrer-Policy: no-referrer
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'
```

POST는 `Content-Type: application/json`만 받는다(`; charset=utf-8` 같은 뒷부분은 된다). `Origin` 헤더가 있으면 `https://<tailnet 호스트>` 또는 서버 자신의 `http://127.0.0.1:<port>`여야 한다. 본문은 64 KB까지다.

### 5.1 링크를 열 수 있는 범위

서버는 접속한 Tailscale 계정을 확인하지 않는다. 링크를 열 수 있는 범위는 tailnet 접근 규칙(ACL)이 정한다. Serve가 붙이는 계정 정보 헤더가 있든 없든, 그 값이 무엇이든 서버의 동작은 같다. 설정 `use_funnel`이 켜진 요청은 Tailscale Funnel로 열리므로(7절) 주소를 아는 누구나 인터넷에서 열 수 있다.

"입력 시작" 버튼은 넣지 않았다. 페이지가 열리자마자 `open`을 부른다. 페이지 파일을 GET으로 받는 것만으로는 링크가 소모되지 않는다. Slack 게시는 `unfurl_links: False`이고, Serve로 연 요청이면 Slack 서버는 tailnet 밖이라 주소에 닿지 못한다. Funnel로 연 요청은 인터넷에서 닿으므로 링크를 막는 것은 `unfurl_links: False`뿐이다. 남는 경우는 링크를 받은 기기에 페이지 스크립트를 실행하는 미리보기 기능이 있는 경우다. 그때는 미리보기만으로 링크가 소모된다.

## 6. 요청 상태

상태는 `created`, `opened`, `saving`, `saved`, `delivered`, `expired`, `cancelled`, `failed`다. 끝 상태는 `saved`, `delivered`, `expired`, `cancelled`, `failed`다. `saving`은 끝 상태가 아니다. 시계는 바꿔 끼울 수 있다(`Lifecycle(clock)`).

### 6.1 요청을 만들 때의 점검

서버는 시작할 때 Serve 경로를 더한 뒤, 저장 프로세스를 `phase: "preflight"`로 한 번 띄워 그 종류의 저장소를 모두 점검한다. 점검은 요청의 `target_profile`로 하고, 전체 시한은 `PREFLIGHT_AT_CREATE_TIMEOUT_S`(10초)다. 점검이 끝나면 서버는 `ready` 줄을 내고, 여는 시한(기본 60초)의 시계는 그때부터 센다. 시한 안에 점검 줄이 오지 않은 저장소는 `available: false`, `unavailable_reason: "store_timeout"`이다. 프로필 폴더를 찾지 못하면 모든 저장소가 `bad_home`이다. 사용자가 화면에서 프로필을 바꾸면 제출 뒤의 쓰기 전 점검이 새 프로필로 다시 본다. `login`이면 이 점검이 그 사이트 주소의 로그인 아이디 목록(`identifiers`)을 가져온다. 서버는 그 목록을 메모리(`ServerContext.existing_identifiers`)에만 두고 여는 응답의 `target.existing_identifiers`와 덮어쓰기 허용(6.5절)에 쓴다.

점검하는 저장소는 요청 명세에 줄로 있는 저장소다(2.1절. 로그인의 `aside_vault`는 줄이 있을 때만). `aside_vault`의 점검은 금고 화면을 열지 않는다: `aside` 실행 파일, 연결된 금고 계정, Aside 앱이 떠 있는지(`aside host profiles`)만 본다(9.4절). 앱이 떠 있지 않으면 그 줄은 `available: false`, `aside_not_running`이다.

이 점검은 서버를 띄우기 전에 플러그인도 한 번 돈다(11.1절의 `browser_credentials_check`와 같은 점검). 플러그인은 그 결과로 링크를 만들지 말지 정하고(11.2절), 서버는 시작한 뒤 자기 점검을 다시 한다.

**Aside 금고 잠김 확인 (링크를 만들기 전).** 로그인 요청의 Aside 금고 줄이 미리 켜져 있으면(`selected: true`. 에이전트가 켰거나 11.14절의 설정으로 고정됨), 플러그인은 위 점검 뒤, 서버를 띄우기 전에 금고 화면에서 잠김 상태를 읽는다(`browser_credentials/aside_precheck.py` `check`). 읽는 금고 계정은 에이전트가 `aside_vault`로 고른 계정 하나, 아니면 페이지가 보일 계정 전부(`aside.choices`)다. 계정마다 `aside.ensure_unlocked`를 한 번 부른다: 상태를 읽고, 잠겨 있고 그 계정의 허용 목록 키체인 항목(`aside_keychain`)이 있으면 그 값으로 한 번 연다(9.4절 저장 1번과 같은 방법. 값은 `aside repl`의 표준 입력으로만 간다). Aside 앱이 떠 있지 않으면 금고 화면을 열지 않는다(앱을 띄우게 되기 때문이다). 금고 화면 작업의 파일 잠금(`aside.exclusive`, 최대 `aside.LOCK_WAIT_S` 30초)을 따르고, 넘으면 "Aside가 다른 작업 중"이다. 이 확인은 저장 프로세스의 10초 점검 시한 밖에서 돈다. 계정 하나에 상태 읽기 한 번(잠겨 있고 값이 있으면 열기 한 번 더)이 들고, 그만큼 링크가 늦게 뜬다. 결과는 11.2절이다. 줄이 있지만 꺼져 있으면(선택지로만 보이면) 이 확인을 하지 않는다. 저장 직전의 확인(9.4절 저장 1번)은 모든 경우에 그대로 한다. 링크를 만든 뒤에 금고가 잠길 수 있기 때문이다.

### 6.2 들어가고 나가는 길

| 지금 상태 | 일어난 일 | 다음 상태 |
|---|---|---|
| `created` | 여는 요청 | `opened` |
| `created` | 여는 시한이 지남 | `expired`, detail `open_window_passed` |
| `opened` | 제출이 복호화, 형식 검사, 가려진 값 검사, 저장소 목록 검사를 모두 통과함 (`otp_code` 밖) | `saving` |
| `opened` | `otp_code`, `bitwarden_unlock`, `aside_unlock`의 제출이 검사를 통과함 | `delivered` (`saving`을 거치지 않는다) |
| `opened` | 제출이 검사에서 걸림 | `opened`, 그 오류 응답, 실패로 셈 (5번째이면 `failed`, detail `too_many_attempts`). 부모에게 `attempt_failed` 줄(11절) |
| `opened` (저장이 `opened`로 돌아온 직후) | 페이지에서 고칠 수 없는 저장 위치 쪽 실패(6.3절 "끝낼지 열어 둘지") | `failed`, detail = 그 사유 낱말. 422 `store_failed` |
| `opened` | 제출 시한이 지남 | `expired`, detail `submit_window_passed`. 보낸 값을 저장하지 못한 적이 있으면 detail `window_passed_after_failed_save`(6.3절). "저장하지 못한 적"은 저장이 실패해 `saving`에서 `opened`로 돌아온 경우와, 서버가 저장 전에 제출을 `masked_value`나 `storage_failed`(프로필 오류)로 거절하고 요청이 `opened`로 남은 경우다 |
| `opened` | 화면 취소 | `cancelled`, detail `user_cancelled` |
| `created`, `opened` | 부모의 표준 입력이 닫히거나 부모 프로세스가 사라짐 | `cancelled`, detail `parent_gone` |
| `created`, `opened` | SIGTERM | `cancelled`, detail `terminated` |
| `saving` | 제출 시한이 지남 | `saving` 그대로. 보류된 끝 사유가 없으면 `expired`(detail `submit_window_passed`)를 기록한다. 저장이 하나도 되지 않아 이 사유로 끝나면 끝 사유는 `window_passed_while_saving`이다(6.3절). |
| `saving` | 부모가 사라짐 | `saving` 그대로. 보류된 끝 사유가 없으면 `cancelled`(detail `parent_gone`)를 기록한다. |
| `saving` | SIGTERM | `saving` 그대로. 보류된 끝 사유가 없으면 `cancelled`(detail `terminated`)를 기록한다. |
| `saving` | 화면 취소 | `saving` 그대로. 409 `saving_in_progress`. 실패로 세지 않고, 끝 사유로 기록하지 않고, 로그 줄을 쓰지 않는다. |
| `saving` | 두 번째 제출 | `saving` 그대로. 409 `saving_in_progress`. 실패로 세지 않는다. 로그에 `failed` 줄(`error_code` `saving_in_progress`, `final` false)을 쓴다. |
| `saving` | 여는 요청 | 410 `already_opened` |
| `saving` | 페이지 다시 읽기 | 정적 페이지는 내준다. 페이지의 여는 요청은 410 `already_opened`다. |
| `saving` | 저장 프로세스가 끝남 | 6.3절 |
| `saving` | 서버 프로세스가 `done` 줄 없이 끝남(SIGKILL 등) | 서버는 기록하지 못한다. 저장 프로세스는 따로 살아 있어 끝까지 쓸 수 있다. 부모가 `failed`(reason `child_exited`)로 끝낸다. 도구 결과와 Slack 결과 메시지는 "저장 여부를 확인하지 못했습니다."다. |

보류된 끝 사유는 처음 기록된 하나만 남는다.

`keychain_password`와 `keychain_unlock`은 저장 종류와 같은 길을 탄다. 검사를 통과한 제출은 `saving`을 거치고, 저장 중의 두 번째 제출과 화면 취소는 409 `saving_in_progress`이고, 저장 중에 제출 시한이 지나도 저장은 끝까지 가서 결과가 반영된다. 끝은 6.3절과 같지만 저장소 줄 대신 8.6절의 `keychain_file` 줄로 정한다.

| `keychain_file` 줄 | 시한 안 |
|---|---|
| `ok: true` | `saved`, `storage.action`은 `password_changed` 또는 `unlocked` |
| `error: "wrong_password"` | `opened`로 돌아감. 422 `wrong_password`. 실패로 셈(5번째이면 429 `too_many_attempts`). |
| `error: "keychain_state_changed"` 또는 `"keychain_missing"` | `failed`(detail = 그 낱말)로 바로 끝남. 페이지의 답은 그대로 422 `store_unavailable`(`reason`)이다(화면은 이 답에서 이미 보내기를 막는다). 실패로 세지 않음. 다시 보내도 같은 결과라 요청을 열어 두지 않는다(6.3절). |
| 줄이 없음, `error: "keychain_timeout"` | `failed`(`store_timeout` 또는 `no_result`). 422 `storage_failed`(`result_unknown: true`). |
| 그 밖의 `error` | `opened`로 돌아감. 422 `storage_failed`(`result_unknown: false`). 실패로 셈. |

결과를 모르는 줄은 시한 밖에서도 `failed`다(6.3절의 `unknown`과 같다). 시한 밖에서 `ok: true`도 결과 모름도 아니면 6.3절의 시한 밖 갈래와 같다(보류된 취소 사유, 없으면 `expired`(`window_passed_while_saving`), 410 `deadline_passed`). 아무것도 바뀌지 않았기 때문이다.

**SIGTERM과 SIGINT.** 서버는 uvicorn의 신호 가로채기를 끄고(`uvicorn.Server.capture_signals`를 아무 일도 하지 않게 덮어쓴다) SIGTERM 처리기를 직접 건다. 처리기는 표시만 세우고, 감시 스레드가 그 표시를 보고 위 표대로 한다. SIGINT는 파이썬 기본 동작(KeyboardInterrupt)으로 서버 실행을 끝내고, `main()`이 그것을 잡아 정리한다. 어느 경우든 `main()`은 저장 스레드가 끝나기를 기다린 뒤, 끝 상태가 아니면 `cancelled`(detail `terminated`)로 끝내고, Serve 경로를 지우고, `done` 줄을 낸 뒤 종료 코드 0으로 끝난다.

**결과를 반영하는 곳.** 저장 결과를 요청 상태, 로그, 부모에게 갈 결과에 반영하는 일은 제출을 처리하는 코루틴이 아니라 저장 스레드가 한다. 응답을 보낼 연결이 끊겨도 반영된다. 끝난 요청의 결과 보고(`report_terminal`)는 한 번만 하고, 저장 스레드의 반영, 시한 감시(`tick`), 강제 종료(`abort`), 그리고 페이지 호출이 끝난 요청을 보고하는 `report_end()`가 모두 같은 잠금(`_end_lock`, RLock) 아래에서 한다. 그래서 저장이 막 끝난 순간의 새로 고침이나 두 번째 제출이, 일부만 저장된 요청을 저장소 줄 없이 먼저 보고하는 일이 없다.

### 6.3 저장 프로세스가 끝났을 때의 갈림

"시한 안"은 보류된 끝 사유가 없고 저장 프로세스가 제출 시한 안에 끝났다는 뜻이다. "시한 밖"은 보류된 끝 사유가 있거나 제출 시한이 지났다는 뜻이다. 시한 밖에서 끝낼 때 보류된 끝 사유가 `cancelled`(`parent_gone`, `terminated`)이면 그 사유를 쓴다. 그 밖에는(보류된 사유가 없거나 보류된 사유가 제출 시한이면) `expired`(detail `window_passed_while_saving`)를 쓴다. 사용자는 시한 안에 제출했고, 저장하는 동안 시한이 지났고, 하나도 저장되지 않았다는 뜻이다. `submit_window_passed`는 요청이 저장 중이 아닌 `opened`일 때 제출 시한이 지나야 끝 사유가 된다. 저장이 실패해 아래 표의 "시한 안" 갈래로 `opened`로 돌아간 적이 있는 요청은, 다시 보내지 않은 채(또는 시한이 지난 뒤에 보내) 시한이 지나면 `expired`(detail `window_passed_after_failed_save`)로 끝난다. 서버가 저장 전에 제출을 422 `masked_value`(서버 안의 가려진 값 검사)나 422 `storage_failed`(프로필 오류, `stores: []`)로 거절하고 요청이 `opened`로 남은 경우도 같다(`Lifecycle.note_failed_save`). 400 `invalid_payload`, `decrypt_failed`, `bad_sid`, `replayed`는 쓸 수 있는 값이 서버에 닿지 않은 제출이라 이 표시를 켜지 않는다. 화면은 같은 오류 코드(422 `store_unavailable`, `masked_value`, `result_unknown`이 참이 아닌 `storage_failed`)로 같은 경우를 가린다. 사용자가 값을 한 번 보냈으므로 "연 뒤 <제출 시한> 안에 제출하지 않았다"는 문장이 사실과 다르기 때문이다(재확인 RC-2). 화면이 받는 답은 그대로 410 `deadline_passed`다. 마지막으로 쓰기 단계에 들어간 저장의 `stores`가 이 끝 결과에도 실린다. 그보다 앞선 저장이 키체인에 남긴 것은 `keychain_left`로 실린다(아래 목록).

| 끝 사유 | 뜻 | Slack 결과 메시지 | 도구 결과 문장 |
|---|---|---|---|
| `open_window_passed` | 여는 시한 안에 링크를 열지 않았다 | 만료: <여는 시한> 안에 열리지 않았습니다 | 사용자가 <여는 시한> 안에 링크를 열지 않았습니다. |
| `submit_window_passed` | 연 뒤 제출 시한 안에 저장까지 간 제출이 없었다 | 만료: 연 뒤 <제출 시한> 안에 제출되지 않았습니다 | 사용자가 연 뒤 <제출 시한> 안에 제출하지 않았습니다. |
| `window_passed_while_saving` | 시한 안에 제출했고, 저장하는 동안 시한이 지났고, 하나도 저장하지 못했다 | 만료: 저장하는 동안 제출 시간이 지났고 저장하지 못했습니다 | 사용자는 시간 안에 제출했지만 저장하는 동안 제출 시간이 지났고 저장은 실패했습니다. |
| `window_passed_after_failed_save` | 시한 안에 제출한 값을 저장하지 못했고(저장 실패로 `opened`로 돌아감, 또는 저장 전 `masked_value`나 프로필 오류 `storage_failed`), 다시 저장까지 간 제출 없이 시한이 지났다 | 만료: 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다 | 사용자가 값을 보냈지만 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다. |

`<여는 시한>`과 `<제출 시한>`은 그 요청의 시한을 1.4절의 표기로 쓴 것이다. 기본값이면 "60초", "5분"이다. 도구 결과 문장 뒤에는 " 다시 필요하면 사용자에게 알리고 새 요청을 만드세요."가 붙는다. Slack 문장 뒤에는 다른 만료 문장처럼 ` (<종류> '<이름표>')`가 붙고, 키체인 줄과 `keychain_left`에 따라 13절의 키체인 문장과 임시 항목 문장이 이어진다. 이어지는 문장이 있으면 그 앞에 마침표를 찍는다(13절 첫머리의 구분 규칙).

| 저장 결과 (`storage.save_outcome`의 `category`) | 시한 안 | 시한 밖 |
|---|---|---|
| 쓰기 전 점검에서 쓸 수 없는 저장소가 있음 (`unavailable`) | `opened`로 돌아감. 422 `store_unavailable`. 실패로 세지 않음. 아래 "끝낼지 열어 둘지"의 (ㄴ)이면 `failed`로 끝남(422 `store_failed`). | 보류된 취소 사유, 없으면 `expired`(`window_passed_while_saving`). 410 `deadline_passed`. |
| 저장 프로세스가 가려진 값을 찾음 (`masked`) | `opened`로 돌아감. 422 `masked_value`. 실패로 셈. | 보류된 취소 사유, 없으면 `expired`(`window_passed_while_saving`). 410 `deadline_passed`. |
| 켠 저장소가 모두 저장됨 (`saved`) | `saved` | `saved`. 로그 `detail`에 `deferred` |
| 일부만 저장됨 (`saved`, `partial: true`) | `saved`, `partial: true` | `saved`, `partial: true`. 로그 `detail`에 `deferred` |
| 하나도 저장되지 않았고 모두 `saved: false` (`none_saved`) | `opened`로 돌아감. 422 `storage_failed`(`result_unknown: false`). 실패로 셈. 아래 "끝낼지 열어 둘지"의 (ㄴ)이면 `failed`로 끝남(422 `store_failed`, 실패로 세지 않음). | 보류된 취소 사유, 없으면 `expired`(`window_passed_while_saving`). 410 `deadline_passed`. |
| 저장이 확인된 곳이 0곳이고 결과를 모르는 곳이 있음 (`unknown`) | `failed`. detail `store_timeout`(시한으로 끝냄) 또는 `no_result`. 422 `storage_failed`(`result_unknown: true`). | 왼쪽과 같다. 로그 `detail`에 `deferred` |

- "쓰기 전 점검에서 쓸 수 없는 저장소가 있음"은 저장 프로세스가 `available: false` 점검 줄을 하나라도 냈고 `store` 줄을 하나도 내지 않은 경우다. 저장 프로세스가 그 뒤에 `done` 줄 없이 끝나도(시한으로 끝낸 경우 포함) 같다. 저장 프로세스는 점검 줄에 하나라도 거짓이 있으면 쓰기 단계에 들어가지 않기 때문이다.
- 쓰기 단계에 들어간 뒤(점검 줄이 모두 `available: true`였던 뒤) `expired`나 `cancelled`로 끝나거나 `opened`로 돌아가면, 그 로그 줄의 `detail`과 부모에게 가는 결과에도 `stores`를 넣는다. 예전 값이 바뀌었을 수 있는 키체인 줄(`main_touched: true`)을 남기려는 것이다.
- 끝 보고(부모에게 가는 결과, 그래서 Slack 결과 메시지와 도구 결과, 그리고 로그의 끝 줄)는 그 요청의 모든 시도가 키체인에 남긴 것을 말한다(2차 재확인 RC2-1). 서버는 저장이 끝날 때마다 그 저장의 키체인 줄로 세 사실을 고쳐 요청 동안 기억한다(`ServerContext.kc_left`, 서버 프로세스 메모리에만 있다). 저장됐다고 확인되지 않은 줄(저장하지 못한 줄과 저장 여부를 모르는 줄)의 `main_touched`나 `main_created`가 참이면 그 칸을 참으로 둔다. 임시 항목이 남았을 수 있는 줄(`tmp_left`가 참이거나 `error`가 `store_timeout`, `no_result`)이면 저장에 성공한 줄이어도 `tmp_left`를 참으로 둔다. 키체인에 저장된 줄(`saved: true`)이 오면 `main_touched`와 `main_created`를 거짓으로 되돌린다. 그 항목에는 이제 저장됐다고 보고되는 값이 들어 있기 때문이다. `tmp_left`는 되돌리지 않는다.
- 셋 가운데 하나라도 참이면 끝 결과의 meta와 끝 줄의 `detail`에 `keychain_left`를 싣는다. 모양은 `{"service": <키체인 service>, "listed": <bool>, "main_touched": <bool>, "main_created": <bool>, "tmp_left": <bool>}`이다. 계정 이름(`account`)은 싣지 않는다. 허용 목록 항목의 계정 이름은 흔히 로그인 아이디라 Slack과 도구 결과로 보내지 않기 때문이다. 한 요청의 키체인 항목은 하나이므로 `keychain_left`도 하나다.
- Slack 결과 메시지와 도구 결과는 `stores` 줄에서 나온 키체인 문장과 `keychain_left`에서 나온 문장을 합쳐 문장 끝에 붙인다. 같은 문장은 한 번만 붙인다. 일부만이 아닌 "저장 완료"에도 붙인다. 예를 들어 키체인에만 보낸 값이 새 항목을 만들고 실패한 뒤 키체인을 끄고 `.env`에만 저장하면, Slack 결과 메시지는 "저장 완료: <변수 이름>, 프로필 <프로필>." 뒤에 새 항목 문장을 붙인다.
- 결과를 모를 때 마지막 상태를 `expired`나 `cancelled`로 적지 않는다. 썼는지 모르는 채로 "만료"나 "취소"로 적으면 틀린 기록이 되기 때문이다.
- **Aside 금고 줄의 사후 판정.** 저장 프로세스가 `aside_vault` 결과 줄 없이 끝나면(시한으로 끝냄, 죽음, 줄을 내기 전에 끝남) 서버가 위 표의 갈림을 정하기 전에 직접 판정한다(`ServerContext._recover_aside`, `stores.aside_vault.recover`). Aside는 `aside repl`이 끝난 뒤에도 문장을 끝까지 돌 수 있기 때문이다. 다만 저장 프로세스가 쓰기 전 점검에서 멈췄다고 스스로 알린 경우(`done`의 `ok`가 `false`이고 `error`가 `store_unavailable` 또는 `masked_value`)에는 아무것도 쓰지 않았고 Aside 문장도 돌지 않았으므로 사후 판정을 하지 않고, Aside 줄이 없을 때와 같이 위 표대로 갈린다. 서버는 저장을 시작한 시각 이후의 감사 로그를 9.4절 5번 규칙으로 읽고, 9.4절 6번의 캐시 정리를 돈다. 읽는 시간은 `aside_vault.recover_wait_s`가 정한다. 저장 시작 시각 + 문장 시한(45초) + `AUDIT_WAIT_S`(30초)까지 읽되, 최대 `AUDIT_WAIT_S`(30초), 최소 `aside_vault.RECOVER_WAIT_S`(3초)다. 결과 줄은 `saved: true`, 또는 `saved: null`과 `unknown`/`wrong_vault`다. 그 판정 자체가 예외로 끝나면 줄은 없는 채로 두고 `store_timeout` 또는 `no_result`가 된다. 저장 프로세스가 문장을 보낸 직후에 죽었으면 서버는 30초까지 기다린다. 실측에서 `aside repl`을 문장 전송 2초 뒤에 끊은 2회는 모두 실제로 저장됐고, 3초만 읽었을 때는 그 저장을 놓쳐 `unknown`이 됐다. 저장 프로세스가 자기 시한(120초)에 끝났으면 그 시점에는 문장 시한과 감사 로그 대기가 이미 지났으므로 3초만 읽는다. 그래서 사후 판정은 저장 시작 뒤 75초 또는 저장 프로세스 시한 + 3초 가운데 늦은 때까지 끝나고, 부모 대기 여유를 넘지 않는다.
- `opened`로 돌아가도 제출 시한은 처음 연 시각 기준 그대로다.

**끝낼지 열어 둘지 (요구 7-8, `browser_credentials/attempts.py`).** 제출이 실패해 위 표의 "시한 안" 갈래로 `opened`로 돌아가는 경우를 두 종류로 나눈다.

- (ㄴ) 페이지에서 고칠 수 없음: 이번 제출에서 켠 저장 위치가 모두 저장 위치 쪽 낱말로 실패했고, 다음 둘 가운데 하나가 맞다(`attempts.ends_request`). 첫째, 실패 낱말 가운데 잠김 낱말이 하나라도 있다. 이때는 요청의 쓸 수 있는 다른 줄이 있어도 끝낸다. 요청을 만든 뒤에 저장 위치가 잠겼으면, 사용자가 그 저장 위치를 연 뒤 새 요청을 만들어야 하기 때문이다. 둘째, 그 밖의 줄 가운데 요청을 만들 때의 점검(6.1절)에서 쓸 수 있었던 줄이 하나도 없다. 저장 위치 쪽 낱말은 `vault_locked`, `vault_state_unknown`, `aside_not_running`, `aside_not_found`, `no_vault_account`, `unknown_vault`, `aside_vault_disabled`, `keychain_locked`, `keychain_unavailable`, `keychain_acl_denied`, `keychain_create_failed`, `bad_home`, `env_not_writable`, `bitwarden_locked`, `bw_not_found`이다(`attempts.STORE_SIDE_WORDS`). 잠김 낱말은 `bitwarden_locked`, `keychain_locked`, `vault_locked`이다(`attempts.LOCK_WORDS`). 서버는 요청을 그 자리에서 `failed`로 끝내고 끝 사유를 쓴다(`ServerContext._end_now`, `Lifecycle.end_now`). 끝 사유는 첫째 경우에 실패 줄 가운데 첫 잠김 낱말이고, 둘째 경우에 첫 실패 낱말이다. 도구 결과의 `note`는 잠긴 저장 위치를 `browser_credentials_unlock`(`target` `bitwarden`, `keychain`, `aside`)으로 연 뒤 새 요청을 만들라고 쓴다. 페이지는 422 `store_failed`와 `stores: [{"store", "reason"}]`을 받고 끝 화면 "저장하지 못했습니다"를 보인다. 실패로 세지 않는다. 키체인 파일 종류의 `keychain_state_changed`, `keychain_missing`도 이 종류다(페이지의 답은 위 표대로 `store_unavailable`).
- (ㄱ) 페이지에서 고칠 수 있음: 값을 고치면 되는 것(`masked_value`, `wrong_password`, `invalid_payload`, `decrypt_failed`, `bad_sid`, `replayed`, `exists`, `ambiguous`, `would_overwrite`, 값 규칙 낱말), 실패한 저장 위치를 끄고 다른 저장 위치로 보낼 수 있는 것, 다시 누르면 될 수 있는 것(`busy`, `deadline`, `env_write_failed`, `verify_failed`, `keychain_write_failed`, `keychain_verify_failed`, `vault_rejected`, `internal_error`). 지금처럼 열어 두고, 부모에게 `attempt_failed` 줄(11절)을 낸다. `busy`와 `deadline`을 여기에 둔 이유: 두 낱말 모두 아무것도 쓰지 않았고 원인이 시간이다. 다른 작업이 끝나거나 다음 문장이 제때 끝나면 같은 값으로 저장된다.
- 409 `saving_in_progress`(저장 중의 두 번째 제출)는 줄을 내지 않는다. 첫 제출의 결과가 곧 링크 메시지를 고친다.
- 끝 결과에는 그 요청의 실패한 제출이 모두 순서대로 실린다(`meta.attempts`, 11절). 시한 만료, 다섯 번째 실패, (ㄴ)의 끝 어느 쪽으로 끝나도 같다.
- 실패를 세는 일과 그 시도를 적는 일은 저장 결과의 반영과 같은 잠금(`_end_lock`) 아래에서 한다(`ServerContext.fail`). 그래서 시한 감시가 그 사이에 요청을 끝내도 끝 결과에서 그 시도가 빠지지 않는다. `window_passed_after_failed_save`의 규칙(위)은 (ㄱ)에 그대로 맞는다. (ㄴ)은 그 자리에서 끝나므로 이 사유에 닿지 않는다.

### 6.4 정리

- 끝 상태가 되면 서버는 응답을 보내고, Serve 경로를 지우고, 2초 안에 내려간다.
- 부모가 사라지면(표준 입력 EOF 또는 부모 pid가 없음) 서버는 Serve 경로를 지우고 내려간다. 저장 중이면 저장이 끝난 뒤에 내려간다.
- 부모(`launcher`)는 서버가 어떻게 끝났든 그 토큰의 `serve ... off`를 한 번 더 한다. 열린 요청은 `<요청한 프로필 폴더>/secure-input/active/<request_id>.json`(0600: `request_id`, `token`, `pid`, `port`, `created_at`, `stale_after_s`, `funnel`)에 기록되고 정리할 때 지운다. `stale_after_s`는 그 요청의 여는 시한 + 제출 시한 + `STALE_MARGIN_S`(기본 시한이면 480)다. `funnel`은 7절의 방식이다. `sweep_stale()`은 pid가 죽은 기록, 그리고 pid가 살아 있어도 `created_at`에서 그 기록의 `stale_after_s`보다 오래된 기록(pid 재사용 대비)의 Serve 경로를 지운다. 그 pid를 죽이지는 않는다. 정리하는 쪽의 설정은 쓰지 않는다. 다른 프로필이나 다른 설정으로 만든 요청의 기록도 훑기 때문이다. 기록에 `stale_after_s`가 없거나 수가 아니거나 0 이하이면 480초를 쓰고, `OPEN_TTL_MAX_S + SUBMIT_TTL_MAX_S + STALE_MARGIN_S`(4320초)보다 크면 그 값으로 깎는다(`timeouts.record_stale_after`).
- 살아 있는 요청은 3개까지다. 넘으면 `start_request`가 `TooManyActive`를 낸다.

### 6.5 덮어쓰기: 화면에 알린 대상만 덮어쓴다

**규칙.** 저장이 이미 있는 대상을 덮어써도 되는 것은 다음 셋이 모두 참일 때뿐이다.

1. 요청 명세의 `overwrite`가 참이다.
2. 제출의 `target_profile`이 요청의 `target_profile` 그대로다.
3. 요청을 만들 때의 점검(6.1절)에서 그 대상이 있었다. `env`와 `keychain`은 그 줄의 `exists`가 참이었고, 로그인은 그때의 아이디 목록에 그 아이디가 있었다.

사용자가 화면에서 프로필을 바꿨거나, 링크를 만든 뒤에 값이 생긴 대상은 `overwrite`가 참이어도 덮어쓰지 않는다. 화면이 "덮어씁니다"를 보여 준 적이 없는 대상이기 때문이다.

**Aside 금고.** Aside 금고는 프로필 단위가 아니고, 같은 아이디가 있는지는 요청을 만들 때 알 수 없다(항목 수만 안다). 그래서 다음처럼 한다.

- `overwrite`가 거짓인 요청은 링크를 만들기 전에 Aside 때문에 거절하지 않는다(11.2절). 저장 단계에서 금고 목록의 같은 아이디로 가린다(9.4절 2번): 같은 아이디 항목이 있으면 아무것도 쓰지 않고 `saved: false`, `exists`다.
- 고치기(같은 아이디 항목의 비밀번호를 바꾸기)를 허락하는 것은 요청의 `overwrite`가 참이고, 사람이 고른 금고 계정의 `count`(2절)가 1 이상일 때뿐이다. 이때 여는 응답의 `target.aside.overwrite`가 참이었다(3.1절). 프로필을 바꿨는지는 보지 않는다(Aside 금고는 프로필과 무관하다).

**예외 하나.** 같은 요청의 앞선 저장이 실패하면서 새로 만든 키체인 항목(`main_created`가 참이었던 항목. 서버의 `_mark_made_items`가 기억한다)은 그 요청의 다음 제출이 다시 써도 된다. 그 항목에는 이 요청 전의 값이 없었기 때문이다.

**저장 프로세스에 주는 허용.** 서버는 위 규칙과 예외로 `ServerContext.overwrite_permission(<제출의 프로필>, <제출의 aside_vault>)`을 셈해 저장 요청(8.2절)의 `overwrite` 칸에 싣는다: `{"env": <bool>, "keychain": <bool>, "login_identifiers": [<덮어써도 되는 아이디>]}`. Aside 금고 줄이 있는 로그인이면 `"aside_vault": <bool>`이 더 있다. 저장 프로세스는 이것을 저장소 모듈에 `overwrite`(`env`, `keychain`, `aside_vault`의 참/거짓)와 `overwrite_identifiers`(`hermes_vault`의 아이디 목록)로 넘긴다. `overwrite` 칸이 없는 저장 요청은 아무것도 허용하지 않은 것으로 본다.

**저장 직전 재확인.** 두 곳에서 본다.

- 쓰기 전 점검(저장 단계의 `preflight`): 대상이 있고 허용이 없으면 그 저장소의 점검 줄이 `available: false`, `reason: "would_overwrite"`, `exists: true`다. 저장 프로세스는 쓰기 단계에 들어가지 않고, 서버는 422 `store_unavailable`(본문 `stores: [{"store": "...", "reason": "would_overwrite"}]`)로 답한다. 실패로 세지 않고 요청은 `opened`로 돌아간다(6.3절의 `unavailable`). 로그인은 제출의 아이디로 본다.
- 쓰기 바로 전(`save()` 안): `env`는 Hermes의 `.env.lock` 안에서, `hermes_vault`는 `login.lock` 안에서 `add_item` 전에, `keychain`은 쓰기 순서 (가)에서 한 번 더 본다. 걸리면 그 줄은 `saved: false`, `error: "would_overwrite"`이고 그 저장소에는 아무것도 쓰지 않는다. 앞 순서의 저장소는 이미 쓰였을 수 있으므로 요청은 6.3절의 갈림을 따른다.

## 7. Tailscale Serve (`browser_credentials/serve.py`)

- CLI 찾기: `BROWSER_CREDENTIALS_TAILSCALE_BIN` → `/Applications/Tailscale.app/Contents/MacOS/Tailscale` → `PATH`의 `tailscale`. tailnet 호스트는 `tailscale status --json`의 `Self.DNSName`(끝의 점을 뗀다)이고 코드에 적지 않는다.
- 포트: 설정 `https_port`(기본 10000, 1부터 65535까지의 정수, 그 밖의 값은 10000과 경고 한 줄, `timeouts.parse_https_port`)를 요청마다 읽는다. 아래 `<포트>`는 그 값이다. 요청이 쓴 포트는 handle의 `https_port`, 활성 요청 기록의 `https_port`, 서버 설정의 `https_port`에 남는다. 지우기, 오래된 요청 정리(`sweep_stale`), 끝난 뒤 확인은 그 요청이 쓴 포트에서 한다. `https_port`가 없는 기록(0.5.x가 쓴 것)은 443으로 본다.
- 링크: `https://<호스트>:<포트>/<토큰>/`(`serve.link_url`). 포트가 443이면 `:443`을 뺀다. handle의 `url`, 서버의 `ready` 줄의 `url`, 입력 서버가 받는 `Origin`(`serve.link_origin`)이 모두 이 함수로 만든다.
- 더하기: `serve --bg --https=<포트> --set-path /<토큰> http://127.0.0.1:<port>/<토큰>`. 설정 `use_funnel`이 꺼져 있으면(기본) 이 명령만 쓴다.
- 지우기: `serve --https=<포트> --set-path /<토큰> off`. 다른 Serve 설정은 건드리지 않는다(`serve reset`을 쓰지 않는다).
- 이미 쓰이는 포트: 방식과 관계없이 `start_request`는 경로를 더하기 전에 `serve status --json`을 한 번 읽는다(`ServeManager.serve_config`). 읽기가 실패하거나 JSON 객체가 아니면 코드 없는 `StartError`로 끝내고 아무것도 더하지 않는다. 다른 포트(예: 8443번, 9443번)는 보지 않는다. 이때 tailscale 설정을 바꾸는 명령은 하나도 부르지 않는다.
  - `TCP["<포트>"]`가 있는데 `HTTPS: true`가 아니면(TCP 전달 등) `StartError`(`code` `port_in_use`)를 낸다.
  - Serve 요청인데 `AllowFunnel["<호스트>:<포트>"]`가 참이면 `StartError`(`code` `port_funnel_on`)를 낸다. `serve`로 경로를 더하면 그 포트의 Funnel 표시가 지워져(1.102.3 `serve_v2.go` `applyFunnel`), 그 포트를 쓰던 다른 서비스가 인터넷에서 끊기기 때문이다. 같은 포트의 살아 있는 Funnel 요청이 켠 표시라면 그 전에 `funnel_mode_conflict`로 끝난다.
  - 그 포트에 이 플러그인이 만들지 않은 HTTPS 경로만 있고 Funnel이 꺼져 있으면, Serve 요청은 자기 경로만 더해 함께 쓴다. Funnel 요청은 아래 `funnel_port_in_use`로 끝난다.

### 7.1 Funnel (설정 `use_funnel`)

- 더하기: `funnel --bg --https=<포트> --set-path /<토큰> http://127.0.0.1:<port>/<토큰>`. 같은 포트의 같은 일회용 경로를 Funnel로 연다. 링크는 인터넷에서 열린다. Funnel은 보통 443, 8443, 10000번만 열 수 있다.
- 지우기: Serve와 같은 `serve --https=<포트> --set-path /<토큰> off`다. Tailscale 1.102.3에서 `off`는 `serve`와 `funnel`이 같은 함수(`unsetServe`)를 타고, 그 함수는 Funnel 표시를 바꾸지 않는다. 포트의 Funnel 표시(`AllowFunnel["<호스트>:<포트>"]`)는 그 포트의 마지막 경로가 지워질 때 Tailscale이 스스로 지운다(`ipn/serve.go` `RemoveWebHandler`). 그래서 이 플러그인은 Funnel 표시를 끄는 명령을 부르지 않는다. 이 플러그인이 켜지 않은 Funnel 표시(다른 포트, 예를 들어 8443번)도 건드리지 않는다.
- 권한 확인: 더하기 전에 부모가 `status --json`의 `Self.CapMap`에 `https`, `funnel`(노드 속성), 그 포트를 담은 `https://tailscale.com/cap/funnel-ports?ports=...`가 모두 있는지 본다(`ServeManager.check_funnel(<포트>)`). 하나라도 없으면 서버를 띄우지 않고 `StartError`(`code` `funnel_not_allowed`, `port` 그 포트)를 낸다. 권한이 없을 때 CLI는 관리자의 승인을 기다리며 멈추거나, 아무것도 더하지 않고 종료 코드 0으로 끝날 수 있기 때문이다. 권한 확인을 지난 뒤 `funnel` 명령이 `Funnel not available`로 실패해도 서버는 `failed`(`reason` `funnel_not_allowed`)로 끝나고 `start_request`는 같은 코드의 `StartError`를 낸다. 어느 경우에도 Serve로 바꿔 열지 않는다.
- 한 포트에 한 방식: Funnel은 경로가 아니라 "호스트:포트" 단위로 켜진다. `funnel`로 경로를 더하면 그 포트의 다른 경로도 모두 인터넷에서 열리고, `serve`로 경로를 더하면 그 포트의 Funnel 표시가 지워진다. 그래서 같은 포트의 살아 있는 요청 가운데 방식(`funnel` 참/거짓)이 다른 것이 있으면 `start_request`는 새 요청을 만들지 않고 `StartError`(`code` `funnel_mode_conflict`)를 낸다. 다른 포트의 요청은 보지 않는다. 방식이 같은 Funnel 요청은 3개까지 함께 열린다. 먼저 끝난 요청이 경로를 지워도 남은 경로가 있으면 그 포트는 공개된 채로 남고, 마지막 요청이 끝나면 표시가 꺼진다.
- 남의 경로가 있는 포트: Funnel 요청의 `start_request`는 권한 확인 다음에 읽은 `serve status --json`(7절 "이미 쓰이는 포트")에서 `Web["<호스트>:<포트>"].Handlers`를 본다. 그 경로 가운데 같은 포트의 살아 있는 browser-credentials 요청 기록의 `/<토큰>`이 아닌 것이 하나라도 있으면 서버를 띄우지 않고 `StartError`(`code` `funnel_port_in_use`)를 낸다. Funnel은 포트 전체를 인터넷에 열기 때문에, 그대로 열면 사용자가 tailnet 안에서만 쓰던 그 경로가 요청 도중과 요청이 끝난 뒤에도 공개되기 때문이다. Serve 설정이 없을 때 CLI는 `{}`를 낸다(1.102.3 `client/local/serve.go` `GetServeConfig`). 이 경우와 `Web`이 없는 경우는 통과다.
- 끝난 뒤 확인: Funnel 요청의 경로를 부모가 지운 뒤 같은 포트에 살아 있는 Funnel 요청이 더 없으면, 부모는 `serve status --json`을 한 번 읽는다. `AllowFunnel["<호스트>:<포트>"]`이 참으로 남아 있으면 요청 도중 누가 그 포트에 경로를 더한 것이다. 이때 Hermes 로그에 경고 한 줄(`browser-credentials: port <포트> still has Tailscale Funnel on after the last request (another Serve path was added to it); that path is open to the internet`)을 남기고 handle의 `funnel_left_on`을 참으로 한다. 끄는 명령은 부르지 않는다(그 경로는 이 플러그인의 것이 아니다). 읽기가 실패하면 조용히 넘어간다.
- 처음 Funnel을 켜는 기기는 공개 DNS가 퍼지기까지 최대 10분이 걸릴 수 있다(Tailscale 문서). 여는 시한(기본 60초)보다 길 수 있다.

## 8. 저장 프로세스 (`python -m browser_credentials.storage`)

서버는 저장 프로세스를 `-P`, `cwd=<플러그인 폴더>`, `HERMES_HOME=<대상 프로필 폴더>`로 띄운다. 요청은 표준 입력으로만 준다(인자와 환경변수에 넣지 않는다). 서버와 저장 프로세스는 Hermes 소스 폴더를 `PYTHONPATH`에 받는다(`storage.hermes_agent_dir()`, 또는 `BROWSER_CREDENTIALS_HERMES_AGENT_DIR`). 이름 검사가 `hermes_cli.config`를, vault 저장이 `agent/vault_store.py`를 불러오기 때문이다.

프로필 폴더는 `browser_credentials.profiles.resolve_profile_home(name, hermes_root)`로만 정한다. `default`는 `hermes_root`이고, 그 밖에는 `hermes_root/profiles/<이름>`이다(이름은 `^[a-z0-9][a-z0-9_-]{0,63}$`, 폴더가 있어야 한다). 프로필 목록도 `hermes_root`에서 읽는다.

### 8.1 띄우기와 시한

- 새 프로세스 그룹으로 띄운다(`start_new_session=True`). 시한이 지나면 그룹 전체에 SIGTERM을 보내고, 1초 뒤에도 남아 있으면 SIGKILL을 보낸다. 저장 프로세스가 띄우는 `security`는 새 그룹을 만들지 않고 이 그룹 안에 있으므로 함께 끝난다.
- 시한은 `phase: "save"`이면 켜진 저장소의 `STORE_TIMEOUT_S` 합이고, `phase: "preflight"`이면 `PREFLIGHT_AT_CREATE_TIMEOUT_S`다.
- 저장 프로세스는 저장소 하나를 쓰기 직전에 `os.getppid()`가 시작할 때의 값과 같은지 본다. 다르면 서버가 죽은 것이므로 그 저장소부터 쓰지 않는다.
- 서버는 표준 출력을 줄마다 읽는다. 시한으로 끝냈든 스스로 끝났든 받은 줄로 저장소마다의 결과를 정한다.

### 8.2 입력 (표준 입력의 JSON 한 개. 서버는 쓰고 나서 표준 입력을 닫는다)

| 칸 | 언제 | 뜻 |
|---|---|---|
| `phase` | 항상 | `preflight`(요청을 만들 때, 값 없음) 또는 `save`(제출 뒤). `keychain_password`와 `keychain_unlock`은 `inspect` 또는 `save`(8.6절) |
| `kind` | 항상 | `api_key`, `login`, `secret`, 그리고 8.6절의 `keychain_password`, `keychain_unlock` |
| `stores` | 항상 | `preflight`이면 `KIND_STORES[kind]` 전체, `save`이면 사용자가 켠 저장소 |
| `request_id` | 항상 | 요청 번호. 키체인 임시 항목 이름에 쓴다. |
| `env_var` | `env`가 있을 때 | 변수 이름 |
| `label`, `origin` | `hermes_vault`나 `aside_vault`가 있을 때 | 항목 이름과 사이트 주소 |
| `aside_vault` | `aside_vault`가 있을 때 | 금고 식별자(8자). 요청을 만들 때의 점검이면 명세의 `aside.selected`(없으면 `null`. 그때 점검은 첫 금고 계정으로 본다), 저장이면 제출의 `aside_vault` |
| `aside_lock` | `aside_vault`가 있을 때 | Aside 금고 작업의 파일 잠금 경로 `<hermes_root>/secure-input/aside.lock`. 금고 열기 도구(11.6절)와 같은 파일이다 |
| `aside_keychain` | `save`이고 `aside_vault`가 있을 때 | `{"service", "account"}`. 고른 금고 계정의 허용 목록 키체인 항목 이름(2절 `aside_keychain`). 값이 아니다. 없으면 `null`(잠긴 금고는 열지 않고 `vault_locked`) |
| `keychain` | `keychain`이 있을 때 | `{"service", "account", "listed"}`. 이름이 없는 키체인이면 `null`. |
| `profile` | 항상 | 저장할 프로필 이름. 전용 키체인 항목은 이 프로필의 키체인 파일에 쓴다(8.4절). 요청을 만들 때의 점검이면 요청한 프로필, 저장이면 제출된 프로필이다. |
| `keychain_lock_after_seconds` | 항상 | 설정 `keychain_lock_after_seconds`(1.4절)의 값. 서버가 받은 값을 한 번 더 검사한 정수다. |
| `keychain_exists_only` | 겹침 확인 도구(11.1절)의 점검일 때만 | 참/거짓. 대상 프로필이 세션 프로필과 다를 때만 참이다(`plugin.BrowserCredentials.tool_check`). 참이면 전용 키체인 항목은 있는지만 본다(8.5절). 서버(요청을 만들 때의 점검 `run_create_preflight`, 저장 `save_request`)와 `browser_credentials_request`의 겹침 확인은 이 칸을 넣지 않는다. `true`가 아닌 값은 거짓으로 본다. |
| `value` | `save`이고 `api_key`나 `secret` | 값 |
| `masked_check` | `save`이고 `api_key` | 서버가 가려진 값 검사를 이미 했으면 참, Hermes 함수를 불러오지 못해 하지 못했으면 거짓 |
| `identifier_type`, `identifier`, `password`, `otp_secret` | `save`이고 `login` | 로그인 내용 |
| `overwrite` | `save` | 덮어쓰기 허용 `{"env": <bool>, "keychain": <bool>, "login_identifiers": [<아이디>]}`, Aside 금고가 있으면 `"aside_vault": <bool>`이 더 있다(6.5절). 없으면 아무것도 허용하지 않는다. |
| `keychain_dir` | 시험에서만 | 키체인 폴더(8.4절). 플러그인은 이 칸을 넣지 않는다. 시험이 `storage.KEYCHAIN_DIR`을 정하면 `run_storage`가 넣는다. 서버가 띄운 저장 프로세스에는 실행기 설정의 같은 이름 칸이 전해진다(`start_request(keychain_dir=)` → 서버 설정 `keychain_dir` → `ServerContext(keychain_dir=)` → `run_storage(keychain_dir=)`). 받은 쪽은 `keychain_file.usable_keychain_dir`로 다시 검사한다. 칸이 없을 때, 그리고 이 검사를 통과하지 못할 때는 모두 `~/Library/Keychains`를 쓴다. |

시험의 진입점 가드(`tests/conftest.py`의 `_spawn_hook`)는 pytest 프로세스가 직접 띄우는 서버와 저장 프로세스만 본다. 시험이 다른 파이썬 프로세스(대신 서는 부모, `scripts/e2e_real_driver.py`, `ui/e2e/capture_driver.py`)를 거쳐 서버를 띄우면 가드가 보지 못하므로, 그 프로세스가 `storage.KEYCHAIN_DIR`에 임시 폴더를 스스로 넣는다(`tests/test_indirect_start_keychain.py`가 `tests/helpers/server_guard.py`로 확인한다).

### 8.3 출력 (표준 출력. 한 줄에 JSON 한 개. 값, 값의 길이, 아이디는 넣지 않는다)

예외는 하나다. `phase: "preflight"`이고 `hermes_vault`가 있으면 그 저장소의 점검 줄에 `identifiers`(그 사이트 주소의 로그인 아이디 목록, `strip` 뒤 값, 중복 제거, 정렬, 최대 50개)가 더 실린다. 로그인 아이디는 비밀이 아닌 메타데이터다(Hermes `agent/vault_store.py`, `browser_vault list`가 싣는다). 저장 결과 줄, `done` 줄, 로그(12절)에는 여전히 아이디가 없다.

1. 형식이 틀린 입력(모르는 `phase`, 빈 `stores`, 모르거나 겹친 저장소)은 `{"event": "done", "ok": false, "error": "internal_error"}`, 종료 코드 3이다.
2. `kind`가 저장 종류가 아니거나 그 종류가 고를 수 없는 저장소가 있으면, 저장소마다 `{"event": "preflight", "store", "available": false, "reason": "unsupported_kind", "exists": null}`을 내고 `{"event": "done", "ok": false, "error": "store_unavailable"}`, 종료 코드 2로 끝난다.
3. `phase`가 `save`이고 `api_key`이며 `masked_check`가 참이 아니면, 저장소 점검보다 먼저 Hermes의 `refuse_redacted_env_value`로 가려진 값 검사를 한다. 걸리면 점검 줄 없이 `{"event": "done", "ok": false, "error": "masked_value"}`, 종료 코드 2로 끝난다. 그 함수를 불러오지 못하면 건너뛴다.
4. 저장소마다 점검 줄 한 줄: `{"event": "preflight", "store": "keychain", "available": true, "reason": null, "exists": true}`. 저장소 모듈을 불러오지 못하거나 점검이 예외를 내면 `available: false`, `reason: "internal_error"`다. 허용 목록 항목의 `keychain` 점검 줄은 기본 키체인 경로를 읽었을 때만 `default_keychain`(그 이름, 3.1절)이 더 실린다. 읽지 못했으면 이 칸이 없다.
5. `phase`가 `preflight`이면 `{"event": "done", "ok": true}`, 종료 코드 0으로 끝난다.
6. `phase`가 `save`이고 점검 줄에 하나라도 `available: false`가 있으면 아무 데도 쓰지 않고 `{"event": "done", "ok": false, "error": "store_unavailable"}`, 종료 코드 2로 끝난다.
7. 모두 쓸 수 있으면 `STORE_NAMES`의 순서로 쓴다. 저장소 하나가 끝날 때마다 `{"event": "store", <저장소 결과 줄에서 profile을 뺀 칸>}` 한 줄을 내고 바로 비운다(flush). 저장소 모듈의 `save()`가 예외를 내면 그 줄은 `saved: null`, `error: "internal_error"`다.
8. 모두 끝나면 `{"event": "done", "ok": true}`, 종료 코드 0이다. 저장소가 실패해도 `ok`는 참이다. 실패는 저장소 줄에 있다.
9. 그 밖의 예상하지 못한 예외는 `{"event": "done", "ok": false, "error": "internal_error"}`, 종료 코드 3이다.

서버는 `save`에서 `store` 줄이 오지 않은 저장소를 채운다. 시한으로 끝냈으면 `{"saved": null, "error": "store_timeout"}`, 시한 전에 끝났으면 `{"saved": null, "error": "no_result"}`다(6.3절의 쓸 수 없는 저장소 경우는 빼고).

### 8.4 프로필 키체인 파일

**어느 키체인에 쓰나.**

- 이 플러그인 전용 항목(`listed: false`, service `hermes-secure-input.<이름>`, account `hermes-secure-input`)은 저장할 프로필의 키체인 파일 `~/Library/Keychains/hermes-<프로필>.keychain-db`에 쓴다. 프로필은 8.2절의 `profile` 칸이다. 임시 항목도 같은 파일에 쓴다. 항목 이름은 0.2판과 같다.
- 허용 목록 항목(`listed: true`)은 0.2판처럼 기본 키체인(기본 키체인을 바꾸지 않은 Mac에서는 로그인 키체인)에 쓴다. `security`에 주는 명령 줄도 0.2판과 같다(`tests/test_keychain_profile_file.py`가 고정한다). 점검이 `security default-keychain`으로 읽은 경로에서 이름을 얻어 점검 줄과 저장 결과 줄의 `default_keychain`에 싣는다(3.1절). 이 이름은 고정값이 아니다. 기본 키체인을 바꾼 Mac에서는 그 키체인의 이름이다.
- 0.2판이 로그인 키체인에 만든 전용 항목은 옮기지 않는다. 점검과 겹침 확인(11.1절)도 그 항목을 보지 않는다. 새 저장은 프로필 파일에 새 항목을 만든다.
- 전용 항목의 모든 `security` 명령은 끝에 키체인 파일의 절대 경로를 인자로 받는다(`find-generic-password ... <파일>`, `add-generic-password ... "<파일>"`, `delete-generic-password ... <파일>`, `dump-keychain -a <파일>`). 파일을 키체인 검색 목록(`security list-keychains`)에 넣지 않는다. 기본 키체인도 바꾸지 않는다. 경로 인자만으로 네 명령이 모두 동작함을 측정했다(14.3절).
- 키체인 폴더(기본 `~/Library/Keychains`)는 함수 인자 `keychain_dir`로 바꿀 수 있다. `security_path`와 같은 방식이다. 환경변수와 설정으로는 바꿀 수 없다. 저장 모듈(`stores/keychain.py`)이 받는 칸으로도 바꿀 수 없다. 시험만 임시 폴더를 넣는다.
- 저장 프로세스의 요청 칸 `keychain_dir`(8.2절)는 시험이 띄운 자식 프로세스가 임시 폴더를 쓰게 하는 길이다. 저장 프로세스는 요청 하나를 처리하는 동안 그 값을 `keychain_file.sent_folder`에 둔다. 그동안 `keychain_dir` 인자 없이 부른 `path_for`는 `~/Library/Keychains` 대신 그 폴더를 쓴다. 인자로 넘긴 `keychain_dir`가 있으면 그 인자가 먼저다. 값은 `keychain_file.usable_keychain_dir`가 받아들일 때만 쓴다. 받아들이는 값은 절대 경로이고, 이미 있는 폴더이며, 시스템 임시 폴더(`tempfile.gettempdir()`나 `/tmp`의 실제 경로) 아래에 있는 폴더뿐이다. 그 폴더가 `~/Library/Keychains`와 같거나 그 아래에 있으면 받아들이지 않는다. 그 밖의 값은 넘기지 않은 것과 같다. 운영 호출자(`plugin.py`)는 이 값을 넘기지 않는다. 시험은 `tests/conftest.py`가 `storage.KEYCHAIN_DIR`을 시험마다 임시 폴더로 정한다. 그 폴더를 먼저 받지 않고 서버나 저장 프로세스를 띄운 시험은 실패한다.
- 전용 항목의 점검은 `security default-keychain`을 부르지 않는다. 프로필 이름이 규칙(1.5절 `PROFILE_NAME_RE`)에 맞지 않으면 `keychain_unavailable`이고, `home`이 절대 경로의 폴더가 아니면 `bad_home`이다.

**파일 만들기.**

- 점검(`preflight`)은 파일을 만들지 않는다. 파일이 없으면 전용 항목은 `available: true`, `exists: false`다.
- 저장(`save`)에서 파일이 없으면 `create-keychain`으로 만든다. 처음 비밀번호는 프로필 이름이다. 만든 직후 자동 잠금 설정을 적용하고 상태 파일(1.5절)에 `initial`을 적는다. 결과 줄은 `keychain_created: true`다. 만들기의 종료 코드가 48(같은 이름의 파일이 이미 있음)이면 그 사이에 누가 만든 것으로 보고 있는 파일로 다룬다. 그 밖의 실패는 `keychain_create_failed`다.

**비밀번호가 드는 명령.** `create-keychain -p`, `unlock-keychain -p`, `set-keychain-password -o -p`는 명령 인자에 비밀번호를 넣지 않고 `security -i`의 표준 입력에 한 줄로 준다. 인자는 같은 macOS 사용자의 `ps`에 보이기 때문이다. 줄 모양은 `unlock-keychain -p "<비밀번호>" "<파일>"`이고, 비밀번호와 경로 안의 `\`는 `\\`로, `"`는 `\"`로 바꾼다. 영문 자판 글자(0x20에서 0x7E) 가운데 이 규칙으로 넘기지 못하는 글자는 측정에서 없었다(14.3절). 그래서 비밀번호 규칙은 키체인 값 규칙(1.3절)과 같고, 줄이 `MAX_LINE_BYTES`를 넘거나 규칙에 맞지 않으면 `keychain_password_unsupported`다. 프로필 이름은 늘 이 규칙을 지킨다.

**스스로 열기.** 전용 항목을 점검하거나 쓰기 전에, 파일이 있으면 다음을 한다(`keychain_file.ensure`).

| 상태 파일 | 잠김 | 하는 일 |
|---|---|---|
| `initial` | 풀림 | 아무것도 하지 않는다. |
| `initial` | 잠김 | 처음 비밀번호로 `unlock-keychain`을 한다. 열리면 자동 잠금 설정을 다시 적용한다. 종료 코드 51(비밀번호가 틀림)이면 누가 플러그인 밖에서 바꾼 것이므로 상태를 `changed`로 고쳐 적고 `keychain_locked`다. |
| 모름 | 풀림 또는 잠김 | 처음 비밀번호로 `unlock-keychain`을 한 번 한다. 풀린 파일에도 이 명령은 비밀번호를 확인한다(맞으면 0, 틀리면 51). 0이면 `initial`, 51이면 `changed`로 적는다. 잠겨 있었고 51이면 `keychain_locked`다. 풀려 있었고 51이면 잠김 판별(`lock_probe`)을 한 번 더 하고 그 답으로 정한다. 잠겼으면 `keychain_locked`, 풀렸으면 그대로 쓰기로 가고, 모르면 `keychain_unavailable`이다. 틀린 시도가 파일을 잠갔다면 이어지는 쓰기와 `-w` 되읽기가 대화상자를 띄우기 때문이다. 측정에서는 풀린 채였다(14.3절 7번). 이 판별은 `security` 호출이 아니라 8.4절의 호출 수는 그대로다. |
| `changed` | 풀림 | 아무것도 하지 않는다. |
| `changed` | 잠김 | 스스로 열 수 없다. `available: false`, `reason: "keychain_locked"`다. 저장 단계에서는 이 점검이 422 `store_unavailable`(`keychain_locked`)로 막고 아무것도 쓰지 않는다. |

- 잠긴 파일에서도 속성 읽기(`find-generic-password -s -a <파일>`, 값 없음)는 대화상자 없이 0이나 44를 낸다. 그래서 `keychain_locked`일 때도 `exists`는 참이나 거짓으로 답한다.
- 잠긴 파일에 비밀번호 없이 닿는 다른 명령(`-w` 되읽기, 쓰기, `show-keychain-info`, `dump-keychain -a`)은 이 Mac 화면에 비밀번호 대화상자를 띄울 수 있다(14.3절). 플러그인은 잠긴 파일에 이 명령을 쓰지 않는다.

**잠김 판별.** `security` CLI에는 대화상자 없이 잠김만 알려 주는 명령이 없었다(14.3절). 그래서 잠김 상태를 읽는 데에만 Security framework의 `SecKeychainOpen`(파일 경로)과 `SecKeychainGetStatus`를 `ctypes`로 부른다(`keychain_file.framework_lock_state`). 9.3절의 "framework 직접 호출은 쓰지 않는다"의 유일한 예외다.

- 이 호출은 상태 값(풀림 비트 0x1)만 읽는다. 값, 비밀번호, 항목 내용은 이 길을 지나지 않는다.
- 파일이 없으면 `SecKeychainGetStatus`가 -25294(errSecNoSuchKeychain)를 내고, 이것은 "없음"이다. 그 밖의 오류는 "모름"이고 그 저장소는 `keychain_unavailable`이다.
- `SecKeychainOpen`은 검색 목록을 바꾸지 않는다(측정). 시험은 이 판별을 인자 `lock_probe`로 바꿔 끼운다.

**자동 잠금.** 설정 `keychain_lock_after_seconds`(1.4절)를 `security set-keychain-settings`로 적용한다. N초이면 `set-keychain-settings -l -u -t N <파일>`이고(`show-keychain-info`에 `lock-on-sleep timeout=Ns`로 보인다), 0이면 `set-keychain-settings -l <파일>`이다(`lock-on-sleep no-timeout`). `-t 0`은 "0초 뒤 잠금"이라 파일을 바로 잠그고 실패하므로 쓰지 않는다. 잠자기 잠금(`-l`)은 늘 켠다. 적용 시점은 파일을 만든 직후, 플러그인이 잠긴 파일을 연 직후, 잠금 해제 도구가 이미 열린 파일을 만났을 때(11.5절)다. 새 파일의 `security` 기본 설정은 `lock-on-sleep timeout=300s`다.

**호출 수.** 저장 프로세스 하나(제출 때의 점검과 저장)의 `security` 호출 수는 다음과 같다(`tests/test_keychain_file_plumbing.py::test_security_calls_of_one_save`).

| 경우 | 호출 | 수 |
|---|---|---|
| 파일이 없음(새 파일, 새 항목) | 점검 0, 저장: 만들기, 잠금 설정, 쓰기, 되읽기 | 4 |
| 풀린 파일, 새 항목 | 점검: 있는지. 저장: 있는지, 쓰기, 되읽기 | 4 |
| 풀린 파일, 있는 항목 | 점검: 있는지, 접근 목록. 저장: 9.3절의 7번 | 9 |
| 잠긴 `initial` 파일, 있는 항목 | 점검: 열기, 잠금 설정, 있는지, 접근 목록. 저장: 7번 | 11 |
| 위와 같고, 점검과 저장 사이에 다시 잠김 | 저장 앞에 열기, 잠금 설정이 한 번 더 | 13 |
| 허용 목록의 있는 항목 | 점검: 기본 키체인, 있는지, 접근 목록. 저장: 7번 | 10 |

가장 많은 수는 13이다. 잠김 판별(framework)은 `security` 호출이 아니라 이 수에 들지 않는다. 키체인 저장소의 시한 `STORE_TIMEOUT_S["keychain"]` 20초(1.1절)는 저장소 전체의 예산이고, 호출 수 x 5초(`CALL_TIMEOUT_S`)가 아니다. 0.2판에서도 허용 목록의 있는 항목은 호출이 10번이었고 시한은 20초였다. 실제 호출은 하나에 수 밀리초라, 실제 `security` 시험에서 저장 두 번과 되읽기가 0.56초에 끝났다. 예산을 넘기면 저장 프로세스가 끝나고 그 저장소의 결과는 `store_timeout`이다(0.2판과 같다).

**함수 모듈 `browser_credentials/stores/keychain_file.py`.** 모두 키워드 인자 `security_path`, `keychain_dir`, 그리고 필요하면 `lock_probe`를 받는다. 예외를 내지 않고 결과 낱말을 돌려준다. 비밀번호는 표준 입력으로만 간다.

| 함수 | 돌려주는 것 |
|---|---|
| `name_for(profile) -> str` | `hermes-<profile>` |
| `path_for(profile, *, keychain_dir=None) -> Path` | `<keychain_dir>/hermes-<profile>.keychain-db`. `keychain_dir`가 없으면 저장 프로세스가 받은 폴더(`sent_folder`)를 쓰고, 그것도 없으면 `~/Library/Keychains`를 쓴다 |
| `usable_keychain_dir(value) -> str \| None` | 다른 프로세스에 넘기거나 받은 키체인 폴더를 검사한 결과. 시스템 임시 폴더 아래의 이미 있는 폴더이고 `~/Library/Keychains`나 그 아래가 아니면 그 폴더의 실제 경로를 돌려준다. 그 밖에는 `None`이다 |
| `sent_folder(value)` | 저장 프로세스가 요청 하나를 처리하는 동안 쓰는 문맥. 그동안 인자 없는 `path_for`가 `usable_keychain_dir(value)`를 쓴다(값이 `None`이면 바뀌는 것이 없다) |
| `valid_profile(profile) -> bool`, `lock_after(value) -> int`, `password_ok(password) -> bool` | 이름 규칙, 설정 검사, 비밀번호 규칙 |
| `read_state(home, profile)`, `write_state(home, profile, state)` | 상태 파일 읽기(`initial`, `changed`, `None`)와 쓰기(참/거짓) |
| `status(profile, home, *, lock_after_seconds=None, ...)` | `{"exists", "password_state", "locked", "lock_after_seconds"}`. 모르면 `None`. 상태를 모르면 `ensure`처럼 한 번 열어 본다. 잠금 설정은 풀린 파일에서만 `show-keychain-info`로 읽는다. |
| `ensure(profile, home, lock_after_seconds, *, create=True, ...)` | `{"ok", "error", "created", "opened", "exists", "password_state", "locked"}`. 없으면 만들고(`create`), 처음 비밀번호이면 연다. |
| `unlock(profile, home, password, *, lock_after_seconds=None, ...)` | `{"ok", "error"}`. `error`는 `wrong_password`, `keychain_missing`, `keychain_timeout`, `keychain_password_unsupported`, `keychain_unavailable`, `internal_error`. 열리면 그 비밀번호가 프로필 이름인지로 상태를 적는다. |
| `set_password(profile, home, old, new, *, lock_after_seconds=None, ...)` | `{"ok", "error"}`. 바꾼 뒤 새 비밀번호로 연다. 새 비밀번호가 프로필 이름이면 `initial`, 아니면 `changed`로 적는다. `keychain_password` 요청(8.6절)이 부른다. |
| `lock(profile, *, security_path, keychain_dir=None)` | `{"ok", "error"}`. `security lock-keychain <파일>`. |

### 8.5 프로필 사이의 경계

- 잠금이 풀린 키체인 파일의 항목은 같은 macOS 사용자로 도는 다른 프로세스가 묻지 않고 읽는다(`security find-generic-password ... -w <파일>`). 다른 Hermes 프로필도 같은 macOS 사용자이므로 읽을 수 있다. 잠그면 읽히지 않는다.
- 키체인 항목의 신뢰 앱 목록(접근 허용 프로그램)으로 특정 프로그램만 묻지 않고 읽게 할 수는 있다. 그러나 Hermes 프로필은 같은 프로그램이 설정 폴더만 바꿔 도는 것이라, 이 목록으로 프로필을 가를 수 없다. 프로필마다 도우미 프로그램을 따로 서명해 둬도, 같은 macOS 사용자인 다른 프로필이 그 도우미를 실행하면 읽힌다. 그래서 이 길은 쓰지 않는다.
- 비밀번호를 바꾸고 자동 잠금 시간을 짧게 두면, 항목은 파일이 열려 있는 동안만 노출된다. 처음 비밀번호(프로필 이름)는 누구나 알 수 있는 값이므로, 그대로 두면 같은 macOS 사용자의 어떤 프로그램도 파일을 열 수 있다.
- 프로필을 확실히 가르려면 프로필마다 macOS 사용자를 따로 둬야 한다.
- 플러그인이 지키는 경계: 저장과 스스로 열기는 저장할 프로필의 파일만 다룬다. 겹침 확인 도구(11.1절)는 다른 프로필의 키체인 파일에 대해 있음과 없음만 알려 주고, 그 파일을 열거나 잠김을 묻지 않는다.
- 다른 프로필을 확인하는 길(`keychain_exists_only`, 8.2절): 저장 프로세스는 키체인 모듈에 `exists_only: true`를 넘긴다. 키체인 모듈은 `listed`가 거짓이고 요청에 `value`가 없을 때만 이 길로 간다. 이름과 프로필 검사 뒤, 파일이 없으면 `{"available": true, "reason": null, "exists": false}`이고 `security`를 부르지 않는다. 파일이 있으면 속성 읽기(`find-generic-password -s <service> -a <account> <파일>`) 한 번으로 `exists`를 답하고 `available: true`다. 잠긴 파일에서도 이 읽기는 대화상자 없이 답한다(14.3절). 이 길은 `keychain_file.ensure`, 잠김 판별(`lock_probe`), 열기, 잠금 설정, `dump-keychain`, 상태 파일 쓰기를 하지 않는다. 그래서 줄에는 잠김이나 비밀번호 변경 여부가 드러나지 않는다(`unavailable_reason`이 `keychain_locked`가 되지 않는다). 요청에 `value`가 있으면(저장 단계) 이 칸을 무시하고, `save()`도 무시한다. 허용 목록 항목은 이 칸과 상관없이 같다.

### 8.6 키체인 비밀번호 바꾸기와 잠금 해제 (`keychain_password`, `keychain_unlock`)

두 종류의 저장 프로세스는 저장소를 쓰지 않고 `browser_credentials/stores/keychain_ops.py`의 함수 하나를 부른다. 그 함수는 8.4절의 `keychain_file` 함수(`ensure`, `unlock`, `set_password`)만 부르고 `security`를 직접 부르지 않는다. 띄우는 방법(대상 프로필의 `HERMES_HOME`, 새 프로세스 그룹, 요청은 표준 입력으로만)은 8절과 같다. 대상 프로필은 늘 요청한 프로필이다.

**입력.** 8.2절의 `phase`, `kind`, `stores`(빈 목록), `request_id`, `profile`, `keychain_lock_after_seconds`에 다음을 더한다. 예: `{"phase": "inspect", "kind": "keychain_password", "stores": [], "request_id": "...", "profile": "default", "keychain_lock_after_seconds": 300}`.

| 칸 | 언제 | 뜻 |
|---|---|---|
| `expected` | `keychain_password`의 `save` | 여는 응답이 화면에 알린 것 `{"exists": <bool>, "needs_current": <bool>}` |
| `new_password` | `keychain_password`의 `save` | 새 비밀번호 |
| `current_password` | `keychain_password`의 `save`이고 `needs_current`가 참 | 지금 비밀번호 |
| `password` | `keychain_unlock`의 `save` | 잠금 해제 비밀번호 |

비밀번호는 서버에서 표준 입력으로 저장 프로세스에 가고, 저장 프로세스에서 `security -i`의 표준 입력으로 간다(8.4절). 명령 인자, 환경변수, 로그, 표준 출력, 예외 글에 넣지 않는다. 길이도 넣지 않는다. 저장 프로세스는 함수를 부른 뒤 요청을 지운다. `home`은 저장 프로세스 자신의 `HERMES_HOME`이고 요청 칸으로 바꿀 수 없다.

**`phase: "inspect"`.** `keychain_ops.inspect`가 `keychain_file.ensure(create=False)`를 부른다. 파일을 만들지 않는다. 잠긴 `initial` 파일은 처음 비밀번호로 연다. 시한은 `PREFLIGHT_AT_CREATE_TIMEOUT_S`다. 서버는 `keychain_password`의 요청을 만들 때 이것으로 여는 응답의 `keychain_file`(3.1절)을 정한다. 플러그인은 잠금 해제 도구의 1번에서 3번(11.5절)에 이것을 쓴다.

**`phase: "count"`** (`storage._run_count`, 목록 조회 11.10절). 다른 프로필의 Hermes vault 로그인 건수만 센다. 요청은 `{"phase": "count", "kind": "inventory", "stores": [], "request_id", "profile"}`이고, 저장 프로세스는 그 프로필의 `HERMES_HOME`으로 뜬다. `vault/vault.json.enc`가 없으면 Hermes vault를 불러오지 않고 0건이다(폴더나 키 파일을 만들지 않는다). 있으면 `VaultStore().list_items()`에서 `kind`가 `login`인 항목을 센다. 내는 줄은 `{"event": "count", "store": "hermes_vault", "available", "reason", "count"}` 하나와 `done`뿐이다. 사이트, 아이디, 항목 id는 이 프로세스 밖으로 나가지 않는다. 불러오기에 실패하면 `available: false`, `reason: "vault_rejected"`, `count: null`이다. 시한은 `PREFLIGHT_AT_CREATE_TIMEOUT_S`다.

**`phase: "save"`.** 시한은 `STORE_TIMEOUT_S["keychain"]`(20초)다.

- `keychain_password`(`keychain_ops.change_password`): 비밀번호 칸과 프로필, 폴더를 먼저 검사한다. 파일의 상태를 다시 읽어 `expected`와 다르면(예: `initial`이었는데 `changed`가 됨, 없던 파일이 생김) 아무것도 바꾸지 않고 `keychain_state_changed`다. 파일이 없으면 처음 비밀번호로 만든 뒤 바로 새 비밀번호로 바꾼다(`ensure` 뒤 `set_password`). 상태가 `changed`이면 먼저 `unlock(current_password)`로 지금 비밀번호를 확인한다. 그래서 `set-keychain-password`는 늘 열린 파일에만 닿는다. 틀리면 `wrong_password`이고 아무것도 바뀌지 않는다. 성공하면 키체인은 열린 채이고, 자동 잠금 설정을 다시 적용하고, 상태 파일은 새 비밀번호가 프로필 이름이면 `initial`, 아니면 `changed`다. 새 비밀번호는 어디에도 저장하지 않는다.
- `keychain_unlock`(`keychain_ops.unlock`): `keychain_file.unlock(password)`를 부른다. 파일이 없으면 `keychain_missing`, 틀리면 `wrong_password`다. 파일이 이미 열려 있어도 같은 호출로 비밀번호를 확인한다(14.3절 7번: 풀린 파일에서도 맞으면 0, 틀리면 51. `tests/test_keychain_requests_real.py`가 다시 확인한다). 맞으면 키체인을 열고 자동 잠금 설정을 다시 적용한다.

**출력.** 8.3절의 1번(형식 오류)과 9번(예상하지 못한 예외)은 같다. 모르는 `phase`는 `internal_error`, 종료 코드 3이다. 그 밖에는 다음 두 줄이다.

```json
{"event": "keychain_file", "exists": true, "password_state": "changed", "locked": true, "opened": false, "error": "keychain_locked", "lock_after_seconds": null}
{"event": "done", "ok": true}
```

(`inspect`의 예) 또는

```json
{"event": "keychain_file", "ok": true, "error": null, "action": "password_changed", "password_state": "changed"}
{"event": "done", "ok": true}
```

(`save`의 예)

- `inspect`의 줄은 `exists`, `password_state`(`initial`, `changed`, `null`), `locked`(참, 거짓, `null`), `opened`(이번 호출이 열었는지), `error`(10절의 낱말 또는 `null`), `lock_after_seconds`를 싣는다. `lock_after_seconds`는 `keychain_unlock`의 점검에서만 채운다. 점검이 끝났을 때 파일이 열려 있으면, 이미 열려 있던 파일에는 지금 설정을 `set-keychain-settings`로 적용하고(이번 호출이 연 파일에는 `ensure`가 이미 적용했다), 그 뒤 `show-keychain-info`로 파일에 실제로 걸린 초를 읽어 싣는다(0은 시간으로 잠그지 않음). 읽지 못했거나 파일이 잠겨 있으면 `null`이다. 잠긴 파일에는 `show-keychain-info`를 부르지 않는다(8.4절). `keychain_password`의 점검에서는 늘 `null`이다.
- `save`의 줄은 `ok`, `error`, `action`(`password_changed` 또는 `unlocked`, 실패이면 `null`), `password_state`(성공 뒤의 상태, 실패이면 `null`)를 싣는다. `keychain_unlock`의 줄은 `lock_after_seconds`도 싣는다. 열고 설정을 적용한 뒤 `show-keychain-info`로 읽은 초이고, 실패했거나 읽지 못했으면 `null`이다(`storage.UNLOCK_SAVE_LINE_KEYS`). 서버는 이 값을 끝 알림의 `keychain_file.lock_after_seconds`로 플러그인에 넘긴다.
- 줄에는 낱말과 참·거짓만 든다(`storage.KEYCHAIN_FILE_LINE_KEYS`의 칸만 남긴다). 서버는 시한 안에 이 줄이 오지 않으면 결과를 모르는 것으로 본다(6.2절 아래 표).

## 9. 저장소 모듈 (`browser_credentials/stores/`)

`env.py`, `hermes_vault.py`, `aside_vault.py`, `bitwarden.py`, `keychain.py`는 같은 두 함수를 낸다. `aside_vault.py`는 서버의 사후 판정(6.3절)에 쓰는 `recover(request, since)`를 더 낸다.

- `preflight(request) -> {"available", "reason", "exists"}`. 값을 쓰지 않는다. `request`에 값이 있으면(`phase: "save"`) 값 규칙 검사도 한다.
- `save(request) -> <저장소 결과 줄에서 store를 뺀 칸>`. 예외를 밖으로 내지 않는다. 실패는 `error` 칸의 낱말로 돌려준다.
- 저장 프로세스는 표준 입력 JSON을 그대로 넘기지 않고 저장소마다 필요한 칸만 넘긴다. `env`는 `{"env_var", "value"?, "overwrite"?}`, `hermes_vault`는 `{"label", "origin", 로그인 칸?, "overwrite_identifiers"?}`, `aside_vault`는 `{"label", "origin", "aside_vault", "lock_path", "aside_keychain", 로그인 칸?, "overwrite"?}`(`lock_path`는 8.2절의 `aside_lock`), `bitwarden`은 `{"label", "origin", 로그인 칸?, "overwrite"?, "session"?, "deadline"?}`(`session`은 8.2절의 `bitwarden_session`, `deadline`은 저장을 시작한 때부터 `STORE_TIMEOUT_S["bitwarden"]` 뒤), `keychain`은 `{"service", "account", "listed", "request_id", "profile", "home", "lock_after_seconds", "exists_only", "value"?, "overwrite"?}`다(저장 단계에서 10칸). `profile`과 `lock_after_seconds`는 8.2절의 `profile`, `keychain_lock_after_seconds`이고, `exists_only`는 8.2절의 `keychain_exists_only`가 `true`일 때만 참이고 그 밖에는 거짓이다(8.5절). 또 `home`은 저장 프로세스 자신의 `HERMES_HOME`(상태 파일이 있는 프로필 폴더)이다. 요청에 같은 이름의 칸이 있어도 `home`은 바뀌지 않는다. `value`, 로그인 칸, 덮어쓰기 허용(6.5절)은 `phase: "save"`일 때만 넣는다. `keychain` 칸이 `null`이면 `service`와 `account`를 `None`으로 넘긴다.
- 저장소 모듈은 저장소 전체 시한을 세지 않는다. 키체인 모듈이 지키는 시한은 `security` 호출 하나의 `CALL_TIMEOUT_S`(5초)뿐이다.

### 9.1 `env` (`.env`)

`<프로필 폴더>/.env`에 Hermes 자신의 쓰기 함수로만 쓴다. 점검과 `save()`가 같은 순서로 본다.

1. 변수 이름 검사(2절 `env_var`의 규칙). 걸리면 `invalid_env_var`.
2. 값이 있으면 한 줄이고 ASCII인지. 아니면 `invalid_value`.
3. Hermes(`hermes_cli.config`, `agent.secret_scope`)를 불러오지 못하면 `env_write_failed`.
4. Hermes의 `get_env_path()`가 `<프로필 폴더>/.env`인지. 아니면 `bad_home`. `HERMES_HOME`이 절대 경로의 폴더가 아니어도 `bad_home`.
5. `require_env_writable(name, "set")`. 걸리면 `env_not_writable`.
6. 점검의 `exists`는 그 변수 줄이 이미 있는지다(줄 내용은 메모리에서만 본다).
7. 값이 있고(저장 단계) 변수 줄이 이미 있고 `overwrite`가 참이 아니면 `would_overwrite`(6.5절).

`save()`는 `.env.lock`을 잡은 뒤 변수 줄이 있는지 다시 보고, 있는데 `overwrite`가 참이 아니면 아무것도 쓰지 않고 `{"saved": false, "replaced": null, "error": "would_overwrite"}`를 돌려준다.

`save()`는 Hermes의 `.env.lock` 아래에서 파일의 바이트와 권한을 먼저 잡아 두고, 같은 변수 줄이 2개 이상이면 먼저 모두 지우고, `save_env_value(name, value)`(Hermes의 따옴표 규칙. 한 줄이 있으면 그 자리에서 바꾸고, 없으면 끝에 더한다)로 쓰고, Hermes의 읽기 함수 `agent.secret_scope.load_env_file`로 되읽어 비교하고(`verify_failed`), 권한을 0600으로 맞춘다. 잠금 아래의 어느 단계가 실패하면 같은 잠금 안에서 파일을 원래 바이트와 권한으로 되돌린 뒤(없던 파일이면 지운다) `env_write_failed`나 `verify_failed`를 돌려준다. 다른 줄은 그대로 둔다. Hermes가 출력하는 것은 표준 오류로 보낸다. 가려진 값 검사는 이 모듈이 하지 않는다. 서버가 저장 전에 하고, 서버가 못 했으면 저장 프로세스가 저장소 점검보다 먼저 한다(8.3절 3번).

### 9.2 `hermes_vault`

- 점검: 프로필 폴더(`bad_home`), 아이디 종류(`invalid_identifier_type`), Hermes의 `VaultStore`를 불러오고 이미 있는 vault가 열리는지(`vault_rejected`). vault가 없어도 된다(첫 저장이 만든다). 점검은 아무것도 만들지 않는다.
  - 요청을 만들 때(`identifier` 칸 없음): `exists`는 같은 사이트 주소(`kind == "login"`, 정규화한 `origin`이 같음)의 로그인이 1개 이상인지다. 점검 결과에 `identifiers`(8.3절)를 더한다.
  - 저장 단계(`identifier` 칸 있음): 같은 사이트 주소, 같은 아이디(`strip` 뒤 대소문자 구분)의 로그인이 있고 그 아이디가 `overwrite_identifiers`에 없으면 `would_overwrite`(`exists: true`)다.
- 저장 순서(`add_login`). 모두 `<프로필 폴더>/secure-input/login.lock`(flock, 0600) 아래에서 한다.
  1. 목록을 읽어 같은 사이트 주소, 같은 아이디(`(identifier or "").strip()`, 대소문자 구분, `identifier_type`은 비교하지 않음)의 예전 로그인을 찾는다. 목록을 읽지 못하면 `vault_rejected`이고 아무것도 쓰지 않는다.
  2. 예전 로그인이 있고 그 아이디가 `overwrite_identifiers`에 없으면 아무것도 쓰지 않고 `would_overwrite`(`saved: false`)다.
  3. 예전 로그인이 있고 허용됐고 이번 `otp_secret`이 비어 있으면: 예전 로그인 가운데 2차 인증 키가 있는(`has_otp`) 가장 새 항목(`(created_at, id)`가 가장 큰 것)의 키를 `VaultStore.resolve_secret(item_id)`로 읽어 새 항목의 `otp_secret`에 넣고 `otp_kept`를 참으로 한다. 읽기가 실패하거나 키가 비었거나, 키가 있는 항목의 순서를 정할 수 없으면 아무것도 쓰지 않고 `otp_keep_failed`(`saved: false`)로 끝낸다. 예전 항목은 그대로 남는다. 키가 있는 예전 로그인이 없으면 옮기지 않는다(`otp_kept: false`).
  4. `VaultStore().add_item(kind="login", label=..., secret={identifier_type, identifier, password, otp_secret?}, origin=...)`로 새 항목을 만든다. 실패하면 아무것도 지우지 않는다(`vault_rejected`).
  5. 새 저장이 성공한 뒤에만 같은 아이디의 예전 항목을 `remove_item`으로 지운다. "예전"은 `(created_at, id)`가 새 항목보다 작은 것이다(`created_at`이 없거나 시간대가 있는 ISO 시각이 아닌 항목은 남긴다). 목록이나 지우기가 실패하면 새 항목은 남고 저장은 성공이다(`replace_error: true`).
- 옮긴 2차 인증 키는 저장 프로세스 밖으로 나가지 않는다. 표준 출력, 오류 출력, 예외 글, 로그에 넣지 않는다.
- 결과 줄: `item_id`, `origin`, `replaced`(예전 항목을 1개 이상 지움), 부모에게만 가는 `has_otp`, `removed_count`, `replace_error`, `otp_kept`.

### 9.3 `keychain`

모든 `security` 호출은 다음을 지킨다.

- 실행 파일은 `security_path` 인자(기본값 `/usr/bin/security`)다. 이 인자는 시험만 가짜 실행 파일을 끼울 때 쓴다. 환경변수, 설정, 요청 칸으로는 바꿀 수 없다.
- 값은 명령 인자와 환경변수에 넣지 않는다. 값이 드는 명령은 `security -i`의 표준 입력으로만 주고, 값은 UTF-8 바이트의 16진수(`-X`)로 쓴다. 한 줄은 `add-generic-password -a "<account>" -s "<service>" -U -X <16진수>`다.
- 한 줄이 `MAX_LINE_BYTES`(2,400바이트)를 넘으면 실행하지 않고 `keychain_line_too_long`이다.
- 표준 출력과 오류 출력은 버린다. `-w` 되읽기 출력과 접근 허용 목록(`dump-keychain`) 출력만 메모리에서 비교하거나 걸러 낸 뒤 버린다.
- 호출 하나의 시한은 5초다. 넘기면 그 `security` 프로세스에 SIGKILL을 보내고 `keychain_timeout`이다. `security`는 저장 프로세스와 같은 프로세스 그룹에 둔다.
- 파이썬 `keyring`과 Security framework 직접 호출은 쓰지 않는다. 예외는 하나다: 프로필 키체인 파일의 잠김 상태를 읽는 `SecKeychainOpen`과 `SecKeychainGetStatus`(`keychain_file.framework_lock_state`, 8.4절)다. 값과 비밀번호는 이 길을 지나지 않는다. CLI로는 대화상자 없이 잠김을 알 수 없기 때문에 쓴다.
- 아래 점검과 쓰기 순서는 허용 목록 항목(기본 키체인)의 것이다. 전용 항목(`listed: false`)은 2번(기본 키체인 조회)을 하지 않고, 대신 8.4절의 프로필 파일 확인과 스스로 열기를 한다. 5번, 6번, (가)~(바)의 명령은 끝에 그 파일 경로를 붙이고, 6번과 (나)의 `dump-keychain -a`는 그 파일을 읽는다.

**점검 (`preflight`)**

1. `security_path`의 실행 파일이 있는지. 없으면 `keychain_unavailable`.
2. `security default-keychain`의 종료 코드가 0인지. 아니면 `keychain_unavailable`. 출력에서 앞뒤 공백과 큰따옴표를 뗀 값이 기본 키체인 경로다. 모듈은 이 경로를 `security_path`마다 모듈 안에 기억한다(`save()`가 쓴다).
3. `service`나 `account`가 없거나 `NAME_RE`에 맞지 않으면 `keychain_name_invalid`.
4. 값이 있으면 키체인 값 규칙(1.3절)을 본다. 맞지 않으면 `keychain_value_unsupported`. 맞으면 본 항목 쓰기 줄과 임시 항목 쓰기 줄의 바이트 수를 미리 세어, 하나라도 2,400바이트를 넘으면 `keychain_line_too_long`.
5. `security find-generic-password -s <service> -a <account>`로 있는지 본다. 값은 읽지 않는다. 0이면 `exists: true`, 44이면 `exists: false`, 그 밖은 `keychain_unavailable`.
6. 있으면 `security dump-keychain -a <기본 키체인 경로>`로 접근 허용 목록을 읽는다. `class: "genp"`이고 `"svce"`와 `"acct"`가 정확히 같은 항목이 하나여야 하고, 그 항목의 `decrypt` 권한 묶음이 모든 프로그램에 열려 있지 않고(`applications: <null>`이 아님) 목록에 `/usr/bin/security`가 있어야 한다. 아니면 `keychain_acl_denied`. 그 항목 밖의 줄은 메모리에서 버린다.
7. 5번 뒤, 값이 있고(저장 단계) 항목이 있고 `overwrite`가 참이 아니면 `would_overwrite`(`exists: true`, 6.5절). 이때는 6번을 하지 않는다.

**쓰기 순서 (`save`)**

`save()`는 점검 1번부터 4번을 다시 하지 않는다. 이름 규칙도 다시 보지 않는다. 다시 하는 것은 (가)=점검 5번과 (나)=점검 6번뿐이다. (나)에 쓰는 기본 키체인 경로는 같은 프로세스에서 같은 `security_path`로 먼저 돈 `preflight()`가 기억해 둔 값이다. 기억된 경로가 없으면 쓰지 않고 `keychain_unavailable`(`saved: false`)로 끝난다. 저장 프로세스는 같은 프로세스, 같은 모듈 객체로 `preflight()`를 먼저 부르고, 모든 저장소가 쓸 수 있을 때만 `save()`를 부른다.

- (가) 있는지 확인한다. 있고 `overwrite`가 참이 아니면 아무것도 쓰지 않고 `would_overwrite`(`saved: false`)로 끝낸다.
- (나) 이미 있으면 접근 허용 목록을 확인한다.
- (다) 이미 있는 항목을 바꿀 때만: 임시 항목(service `hermes-secure-input.tmp.<요청 번호 앞 12자>`, account `hermes-secure-input`)에 같은 값을 쓰고, `security find-generic-password -s <service> -a <account> -w`로 되읽어 비교한다. 쓰기의 종료 코드가 0이 아니면 `keychain_write_failed`, 되읽은 값이 다르면 `keychain_verify_failed`로 끝낸다. 두 경우 모두 본 항목은 건드리지 않는다.
- (라) 본 항목에 쓴다.
- (마) 본 항목을 `-w`로 되읽어 비교한다. (라)의 종료 코드가 0이 아니고 되읽은 값도 다르면 `keychain_write_failed`, (라)의 종료 코드가 0인데 되읽은 값이 다르면 `keychain_verify_failed`, 같으면 `saved: true`다. (라)나 (마)가 시한을 넘기면 `keychain_timeout`이고 `saved`는 `null`이다.
- (바) (다)에서 임시 항목을 만들었으면 어느 단계에서 끝나든 `security delete-generic-password -s <임시 service> -a hermes-secure-input`으로 지운다. 종료 코드가 0이나 44가 아니면 `tmp_left: true`다.

`save()` 한 번의 `security` 호출 수는 새 항목이면 3번(있는지 확인, 쓰기, 되읽기)이고, 이미 있는 항목이면 7번(있는지 확인, 접근 목록, 임시 쓰기, 임시 되읽기, 본 쓰기, 본 되읽기, 임시 지우기)이다. 중간에 끝나면 이보다 적다. 결과 줄의 `new_item`은 `listed`가 거짓이고 (가)에서 항목이 없었을 때만 참이다. `replaced`는 `saved`가 참이고 (가)에서 항목이 있었을 때 참이다.

### 9.4 `aside_vault` (Aside 금고)

로그인을 사람이 고른 Aside 금고 계정 하나에 넣거나, 같은 아이디 항목의 비밀번호를 고친다. 일은 Aside의 금고 화면(Vault 확장 popup)에서 `aside repl` 문장으로 한다(`browser_credentials/aside.py`). 금고는 브라우저 프로필이 아니라 프로필에 연결된 금고 계정 단위다(2절 `aside`).

**점검 (`preflight`).** 금고 화면을 열지 않는다. `aside` 실행 파일(`aside_not_found`), 연결된 금고 계정(`no_vault_account`), 고른 식별자가 그 가운데 있는지(`unknown_vault`), Aside 앱이 떠 있는지(`aside_not_running`)만 본다. `exists`는 늘 `null`이다. 금고의 잠김 상태는 이 점검이 아니라 플러그인이 링크를 만들기 전에 읽는다(6.1절 "Aside 금고 잠김 확인"). 그 확인은 Aside 줄이 미리 켜진 요청에서만 돈다.

**저장 (`save`).** 차례는 다음과 같다. 모든 금고 화면 작업은 Aside 금고 작업의 파일 잠금(`lock_path`, 최대 `aside.LOCK_WAIT_S` 30초 기다림, 넘으면 `busy`) 아래에서 한다.

1. 잠김 확인과 자동 열기: 금고 화면의 잠김 상태를 읽는다(`state` 문장). 잠겨 있고 `aside_keychain`이 있으면 그 허용 목록 키체인 항목의 값으로 한 번 연다(`unlock` 문장. 값은 `aside repl`의 표준 입력으로만 간다). 그래도 잠겨 있으면 아무것도 쓰지 않고 `vault_locked`, 상태를 읽지 못하면 `vault_state_unknown`이다. 저장 프로세스 안에서는 새 링크를 내지 않는다.
2. 같은 아이디 확인: `vault.encrypted.db`의 `url_index`에서 이 사이트 호스트(`url_index.domain`)의 항목 id를 읽는다(`aside.host_item_ids`, `mode=ro`). 0개이면 목록을 보지 않고 넣는다. 1개 이상이거나 읽지 못하면, 저장 문장이 목록 화면의 검색창(`Search items`)에 **호스트 이름만** 넣고 목록 줄(`link`)을 읽는다. Aside의 목록 필터는 검색어가 제목, 아이디(`subtitle`), 주소 가운데 어디에든 소문자 부분 일치로 들어 있으면 줄을 내므로, 목록에는 다른 사이트의 항목도 나온다. 그래서 "같은 줄"은 다음 둘을 모두 채운 줄뿐이다. (1) 줄의 접근성 글이 `' ' + <아이디>`로 끝난다(후보 줄). 부분 일치로 세지 않는다(`a@example.invalid`와 `aa@example.invalid`는 다르다). (2) 문장이 그 줄을 누르고 `Edit`으로 연 편집 폼의 `Website N` 칸에 저장된 주소 가운데 하나의 호스트가 요청한 호스트와 소문자로 글자 그대로 같다(`sub.example.invalid`는 `example.invalid`와 다르다). 주소는 편집 폼에서 읽는다. 실측에서 항목 보기 화면은 주소마다 표시용 글(호스트)만 단추 이름으로 보였고, 편집 폼의 스냅샷 줄 `textbox "Website 1" [...]: "<주소>"`은 저장된 주소 그대로였다. 편집 폼을 열면 곧바로 모든 칸에 `autocomplete=off`를 단다. 고치지 않을 후보의 편집 폼은 `Save` 없이 떠난다(실측: 감사 로그에 줄이 생기지 않았다). 첫 후보는 검색한 목록에서 바로 누르고, 그다음 후보부터는 목록으로 돌아와(금고 화면을 다시 열고 같은 호스트를 검색) 그 줄을 누른다. 후보 줄이 `aside.MAX_SAME_ID_CANDIDATES`(3개)를 넘거나, 후보 줄에 `ref`가 없거나, 어느 후보의 편집 폼에서 주소를 읽지 못했거나(`Website` 칸이 없음, 주소가 해석되지 않음, `Username` 칸이 요청한 아이디와 다름), 목록으로 돌아왔을 때 후보 줄의 수가 처음과 다르면 아무것도 쓰지 않고 멈춘다(`M_STOP:unverified`, 결과 사유 `internal_error`). 표시는 `M_CAND`(후보 줄 수)와 `M_SAME`(확인된 줄 수)이다.
   - 같은 줄 0개: 넣기(`Add item > Login`, 칸 `Name`=이름표, `Username`, `Password`, `Website 1`=사이트 주소).
   - 같은 줄 1개이고 덮어쓰기 허용(6.5절)이 있음: 고치기(그 항목 > `Edit` > `Password` > `Save`). 비밀번호는 호스트를 확인한 바로 그 편집 폼에 넣는다. 확인된 줄이 마지막으로 확인한 후보가 아니면 목록으로 돌아와 그 줄의 편집 폼을 다시 열고 호스트를 다시 확인한 뒤 곧바로 넣는다(다시 확인한 호스트가 다르면 `unverified`로 멈춘다). 그래서 고칠 항목은 늘 마지막에 확인한다. 줄은 그때 찍은 스냅샷 줄의 `ref`로 누른다. 이름 정규식으로는 누르지 않는다. 실측에서 줄 전체 글(머리글자, 제목, 아이디)로 만든 이름 정규식은 `^`와 `$`를 붙이면 줄을 찾지 못했고(`Role selector not found`), 떼어도 정확히 1개를 찾지 못해 고치기 3회가 모두 멈췄다. 스냅샷 줄의 글과 역할 선택자가 비교하는 이름이 다른 것으로 보이며, 정확한 차이는 확인하지 못했다.
   - 같은 줄 1개이고 허용이 없음: 아무것도 쓰지 않고 `exists`.
   - 같은 줄 2개 이상: 아무것도 쓰지 않고 `ambiguous`.
3. 2차 인증 키(`otp_secret`)는 넣기에서만 넣는다(`Add new section > Add custom field > One-Time Password`로 생긴 칸). 칸을 찾지 못하면 키 없이 저장하고 `otp_saved: false`다. 고치기에서는 키를 바꾸지 않는다(`otp_saved: false`, 키를 보내지 않았으면 `null`).
4. 문장은 `Save`를 누르기 바로 전에 자기 시한(`aside.STATEMENT_TIMEOUT_S - DEADLINE_MARGIN_S` = 40초)을 넘겼는지 보고, 넘겼으면 누르지 않는다(`deadline`). 폼의 모든 칸에는 `autocomplete=off`를 단다(프로필 `Sessions` 파일에 값이 남지 않게). 주소를 읽으려고 연 다른 후보의 편집 폼도 같다. 폼을 연 뒤에 `Save` 없이 멈추면(`exists`, `ambiguous`, `unverified`, `deadline`) 탭을 닫기 전에 금고 화면을 다시 연다. 실측에서 편집 폼을 연 채로 탭을 닫으면, `autocomplete=off`를 달았고 `Cancel`을 누른 뒤였어도, 그 폼의 아이디가 프로필 `Sessions` 폴더의 파일 2개에 UTF-16으로 남았다. 금고 화면을 다시 연 뒤 닫은 경우에는 남지 않았다.
5. 저장 판정은 화면이 아니라 고른 금고 계정의 감사 로그(`audit-logs/<로컬 날짜>.log`, 요청 시작 시각 이후 줄, 시작 날짜와 다음 날짜 파일)로만 한다. 넣기는 `item_created`이고 `itemTitle`이 이름표와 같은 줄이 있으면 저장됨이다. 고치기는 `item_updated` 가운데 `itemId`가 2번의 호스트 항목 id 집합에 드는 것이 정확히 하나면 저장됨이다(기존 항목 이름을 꺼내 오지 않으려는 것이다). 문장이 끝난 뒤 `AUDIT_WAIT_S`(30초)까지 다시 읽는다. 문장이 `Save` 앞에서 멈췄으면(`M_STOP`) 다시 읽지 않는다. 찾지 못하면 `saved: null`, `unknown`이다. 고른 계정이 아니라 다른 금고 계정의 로그에서 찾으면 `saved: null`, `wrong_vault`다.
6. 캐시 정리: 금고 화면을 연 모든 단계 뒤에(실패해도) 한다. `save` 문장은 두 번 정리한다. 문장(`aside.run_statement`)이 끝난 직후에 한 번(예외로 끝나도) 하고, 5번의 감사 로그 대기 뒤에 한 번 더 한다. 그래서 새 값과, 고칠 때 그 항목의 옛 비밀번호는 감사 로그를 기다리는 동안 캐시에 남지 않는다. 옛 비밀번호는 문장이 금고 목록을 여는 때 캐시에 쓰이므로 문장이 도는 동안에는 남는다. 정리는 그 금고 계정의 프로필들의 `~/Library/Caches/Aside/<profilePath>/Cache/Cache_Data/`에서, 저장을 시작한 뒤 생겼거나 바뀐 파일 가운데 키 주소가 `127.0.0.1` `/trpc/passwordManager.*`이거나 이번 비밀번호, 2차 인증 키를 담은 파일을 지운다. 1초 뒤 한 번 더 훑는다. 남은 파일이 0개면 `cache_cleaned: true`다. 프로필의 `Sessions` 폴더에서 새 값을 찾으면 `residue: true`이고 그 파일은 지우지 않는다(브라우저가 쓰고 있는 파일이다).

**결과 줄.** `vault`, `profiles`, `origin`, `saved`, `replaced`(고쳤으면 참), `otp_saved`, `cache_cleaned`, `residue`, `unlocked_via`, `error`. 아이디, 이메일, 금고 계정의 실제 id, 값은 넣지 않는다. `unlocked_via`는 1번에서 잠긴 금고를 키체인 값으로 열었으면 `"keychain"`, 아니면 `null`이다. 이 칸은 저장 감사 줄(12절 `saved`의 `detail.stores`)에만 쓴다. 부모만 받는 칸이라(`stores.base.PARENT_ONLY_FIELDS`) 입력 페이지의 제출 응답에는 없다. 도구 결과(`plugin.TOOL_ROW_KEYS`에 없음)와 Slack 결과 글도 이 칸으로 문장을 만들지 않는다.

**시한.** `STORE_TIMEOUT_S["aside_vault"]`는 120초다. 문장 하나 45초, 감사 로그 다시 읽기 30초, 상태 확인과 열기, 캐시 정리를 합친 예산이다. 서버는 이 줄이 오지 않으면 6.3절의 사후 판정을 한다.

### 9.5 `bitwarden` (Bitwarden 금고)

로그인을 Hermes가 쓰는 Bitwarden 금고에 넣거나 고친다(`browser_credentials/stores/bitwarden.py`). 줄을 내놓는 조건은 2.1절에 있다.

- 링크를 만들기 전: 에이전트가 `stores`에 `bitwarden`을 넣었거나 설정 `enabled_stores`가 그 줄만 남기면, 플러그인이 먼저 본다(`bitwarden_precheck.check`). 본체 설정이 Bitwarden을 껐으면 `bitwarden_backend_off`, `bw`가 없으면 `bw_not_found`, Hermes가 세션 열쇠를 쥐고 있지 않으면 `bitwarden_locked`로 거절하고 링크를 만들지 않는다. `note`는 13절의 `bitwarden_precheck.NOTES` 문장이다.
- 세션 열쇠는 요청을 만들 때 한 번 읽어 서버 설정 줄로만 넘긴다(`bitwarden_precheck.start_kwargs`). 서버는 그 열쇠를 저장 프로세스의 표준 입력으로만 넘기고, 저장 프로세스는 `bw` 자식의 환경 변수 `BW_SESSION`에만 넣는다.
- `save`의 순서: (1) `bw status`의 JSON `status`가 `unlocked`가 아니면 `bitwarden_locked`. (2) `bw sync`. 실패하면 `bitwarden_unreachable`. (3) `bw list items --search <호스트>`. (4) 같은 로그인(아이디가 같고 주소 하나가 그 사이트인 로그인 항목)이 둘 이상이면 `ambiguous`, 하나이고 덮어쓰기 허용이 없으면 `exists`. (5) 시한까지 `WRITE_MARGIN_S`(35초)보다 적게 남았으면 `deadline`. (6) 없으면 `bw create item`, 하나이면 그 항목의 비밀번호(키를 넣었으면 2차 인증 키도)만 바꾸는 `bw edit item <id>`. 항목은 base64 JSON으로 표준 입력에 간다. 값은 명령 인자에 없다. (7) `bw sync` 한 번 더. 실패해도 저장 실패가 아니고 결과 줄의 `sync`가 `"failed"`다.
- `bw` 자식 하나의 시한은 30초(`BW_CALL_TIMEOUT_S`)이고, 남은 시간이 더 짧으면 그만큼이다. `bw`의 오류 글은 결과와 로그에 옮기지 않는다.
- 결과 줄: `origin`, `saved`, `replaced`, `item_id`(`bw:<항목 id>`, 본체 Bitwarden 백엔드의 handle), `has_otp`, `otp_kept`, `sync`, `error`. 이 `item_id`가 `browser_credentials_login`의 `handle`이다(13절 `bitwarden_precheck.SAVED_NOTE`). 처음 저장된 저장소가 이 줄이면 제출 결과의 `storage.type`은 `bitwarden`이다.
- 링크를 만든 뒤 Bitwarden이 잠기면(예: `browser_credentials_lock`) 제출은 `bitwarden_locked`로 실패하고 요청은 그 자리에서 끝난다(6.3절 (ㄴ)).

## 10. 저장소 실패 사유 낱말 전체 목록

이 표에 없는 사유 낱말은 쓰지 않는다. "단계"의 점검은 쓰기 전 점검이고 쓰기는 값을 쓰는 단계다. 점검 낱말이 `save()` 안의 재확인(키체인 쓰기 순서 (가)와 (나))에서 나오면 그 저장소 줄은 `saved: false`와 그 낱말이고, 요청은 6.3절의 갈림을 따른다(`store_unavailable`이 아니다). 그때는 앞 순서의 저장소(`env`)가 이미 쓰였을 수 있기 때문이다.

| 낱말 | 저장소 | 뜻 | 단계 | `saved` |
|---|---|---|---|---|
| `store_timeout` | 모두 | 저장 프로세스를 시한으로 끝냈고 이 저장소의 결과 줄이 오지 않았다. 요청을 만들 때의 점검에서는 그 시한 안에 이 저장소의 점검 줄이 오지 않았다. | 점검 또는 쓰기 | `null` |
| `no_result` | 모두 | 저장 프로세스가 시한 전에 끝났는데 이 저장소의 결과 줄이 없다. | 쓰기 | `null` |
| `internal_error` | 모두 | 예상하지 못한 예외. 저장소 모듈을 불러오지 못한 경우를 포함한다. 쓰기 단계에서 나면 쓰기가 시작됐는지 모른다. | 점검 또는 쓰기 | 점검이면 쓰지 않음, 쓰기이면 `null` |
| `unsupported_kind` | 모두 | 저장 프로세스가 모르는 종류이거나 그 종류가 고를 수 없는 저장소다. 방어용이다. | 점검 | 쓰지 않음 |
| `bad_home` | `env`, `hermes_vault`, `keychain` | 프로필 폴더가 Hermes가 계산한 폴더와 다르거나 절대 경로의 폴더가 아니다. 요청을 만들 때 프로필을 찾지 못한 경우도 이 낱말이다. 키체인은 전용 항목의 상태 파일 폴더(`home`, 9절)가 없을 때다. | 점검 | 쓰지 않음 |
| `invalid_env_var` | `env` | 변수 이름이 Hermes의 이름 규칙에 맞지 않는다. 요청을 만들 때 이미 걸러지므로 방어용이다. | 점검 | 쓰지 않음 |
| `invalid_value` | `env` | 값이 한 줄 ASCII가 아니다. 서버의 형식 검사가 먼저 거르므로 방어용이다. | 점검 | 쓰지 않음 |
| `env_not_writable` | `env` | Hermes가 이 변수를 이 기능으로 쓰지 못하게 한다. | 점검 | 쓰지 않음 |
| `env_write_failed` | `env` | Hermes의 쓰기 함수를 불러오지 못했거나(점검), 쓰는 도중에 실패했다(쓰기. 파일은 저장 전 바이트로 되돌렸다). | 점검 또는 쓰기 | 점검이면 쓰지 않음, 쓰기이면 `false` |
| `verify_failed` | `env` | 쓴 뒤 되읽은 값이 다르다. 파일은 저장 전 바이트로 되돌렸다. | 쓰기 | `false` |
| `masked_value` | 저장 프로세스 (`api_key`) | 값이 가려진 모양이다. 저장소 줄의 낱말이 아니라 `done` 줄의 `error`이고, 제출 응답은 422 `masked_value`다. | 점검 (저장소 점검보다 먼저) | 쓰지 않음 |
| `invalid_identifier_type` | `hermes_vault` | 아이디 종류가 `email`, `phone`, `username` 가운데 하나가 아니다. 방어용이다. | 점검 | 쓰지 않음 |
| `vault_rejected` | `hermes_vault` | Hermes vault를 불러오거나 열지 못했거나(점검), 항목을 받지 않았다(쓰기). | 점검 또는 쓰기 | 점검이면 쓰지 않음, 쓰기이면 `false` |
| `keychain_unavailable` | `keychain` | `/usr/bin/security`가 없거나, 기본 키체인이 조회되지 않거나, 있는지 확인이 0이나 44가 아닌 종료 코드를 냈다. `save()`에서 기억된 기본 키체인 경로가 없을 때도 이 낱말이다. | 점검. `save()`의 (가)와 (나) | 점검이면 쓰지 않음, `save()`이면 `false` |
| `keychain_timeout` | `keychain` | `security` 호출 하나가 5초를 넘겨 그 프로세스를 끝냈다. (라) 전이면 본 항목은 그대로다. (라)나 (마)이면 본 항목이 바뀌었는지 모른다. | 점검 또는 쓰기 | 점검이면 쓰지 않음, (라) 전이면 `false`, (라)나 (마)이면 `null` |
| `keychain_acl_denied` | `keychain` | 이미 있는 항목의 접근 허용 목록에 `/usr/bin/security`가 없다(9.3절 점검 6번). | 점검 또는 `save()`의 (나) | 점검이면 쓰지 않음, `save()`이면 `false` |
| `keychain_name_invalid` | `keychain` | 키체인 이름이 규칙에 맞지 않는다. `api_key`의 기본 이름을 쓸 수 없을 때(2.2절 7번)만 요청이 만들어진 채 보인다. | 점검 | 쓰지 않음 |
| `keychain_value_unsupported` | `keychain` | 값이 키체인 값 규칙에 맞지 않는다. `api_key`에서만 나온다. `secret`은 서버가 `invalid_payload`로 먼저 거절한다. | 점검 | 쓰지 않음 |
| `keychain_line_too_long` | `keychain` | `security -i`에 줄 한 줄이 2,400바이트를 넘는다. 값 규칙을 지키면 나오지 않는 방어용이다. | 점검. `save()` 안이면 쓰기 | 점검이면 쓰지 않음, `save()`이면 `false` |
| `keychain_write_failed` | `keychain` | 임시 항목 쓰기 (다) 또는 본 항목 쓰기 (라)의 종료 코드가 0이 아니었다. (다)이면 본 항목은 그대로다. | 쓰기 | `false` |
| `would_overwrite` | `env`, `hermes_vault`, `keychain` | 대상에 이미 값이 있는데 서버의 덮어쓰기 허용이 없다(6.5절). 로그인은 같은 사이트 주소, 같은 아이디의 로그인이 있다. 링크를 만들기 전의 거절(11.2절)에서는 도구 결과의 `error_code`다. 풀이: 이미 값이 있어 덮어쓰지 않음. | 점검(저장 단계) 또는 `save()` 안의 재확인 | 점검이면 쓰지 않음, `save()`이면 `false` |
| `otp_keep_failed` | `hermes_vault` | 허용된 덮어쓰기에서 2차 인증 키 칸이 비었고, 예전 로그인의 2차 인증 키를 읽지 못했다(9.2절 3번). 예전 항목은 그대로 남는다. 풀이: 예전 2차 인증 키를 옮기지 못해 저장하지 않음. | 쓰기 | `false` |
| `keychain_locked` | `keychain` | 전용 항목의 프로필 키체인 파일이 잠겨 있고, 상태가 `changed`라 처음 비밀번호로 열 수 없다(8.4절). 상태가 `initial`인데 처음 비밀번호로 열리지 않은 경우도 이 낱말이다(상태를 `changed`로 고쳐 적는다). 아무것도 쓰지 않았다. 풀이: 키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없음. | 점검 또는 `save()`의 파일 확인 | 점검이면 쓰지 않음, `save()`이면 `false` |
| `keychain_create_failed` | `keychain` | 저장이 프로필 키체인 파일을 만들지 못했다(`create-keychain`의 종료 코드가 0이나 48이 아님, 또는 만들기 줄이 2,400바이트를 넘음). | 쓰기(파일 만들기) | `false` |
| `keychain_password_unsupported` | `keychain` (함수 모듈) | 키체인 비밀번호가 비밀번호 규칙(1.5절, 8.4절)에 맞지 않거나 비밀번호가 든 줄이 2,400바이트를 넘는다. `keychain_file.unlock`과 `set_password`가 돌려준다. 저장 경로에서는 처음 비밀번호(프로필 이름)만 쓰므로 나오지 않는 방어용이다. | 함수 모듈 | 쓰지 않음 |
| `wrong_password` | `keychain` (함수 모듈) | `unlock`이나 `set_password`에 준 비밀번호가 틀렸다(`security`의 종료 코드 51). 8.6절의 `keychain_file` 줄에 나오고, 제출 답은 422 `wrong_password`(실패로 셈)다. 저장소 결과 줄에는 나오지 않는다. | 함수 모듈, 8.6절 | 쓰지 않음 |
| `keychain_missing` | `keychain` (함수 모듈) | `unlock`, `set_password`, `lock`의 대상 프로필 키체인 파일이 없다. `keychain_unlock`의 제출 때 파일이 사라졌으면 8.6절의 줄에 나오고, 제출 답은 422 `store_unavailable`(`reason`)이다. 저장소 결과 줄에는 나오지 않는다(저장은 없는 파일을 만든다). | 함수 모듈, 8.6절 | 쓰지 않음 |
| `keychain_state_changed` | `keychain_password` (8.6절) | 여는 응답 뒤에 키체인 파일의 상태가 바뀌었다(예: `initial`이었는데 `changed`가 됨, 없던 파일이 생김). 아무것도 바꾸지 않았다. 제출 답은 422 `store_unavailable`(`reason`)이고 실패로 세지 않는다. 풀이: 링크를 연 뒤 키체인 상태가 바뀜. | 8.6절의 저장 | 쓰지 않음 |
| `aside_not_found` | `aside_vault` | `aside` 실행 파일이 없다. 풀이: 이 장비에서 Aside CLI를 찾지 못함. | 점검 또는 `save()`의 첫 단계 | 점검이면 쓰지 않음, `save()`이면 `false` |
| `no_vault_account` | `aside_vault` | Aside에 금고가 연결된 프로필이 없다. 풀이: Aside에 연결된 금고 계정이 없음. | 점검 또는 `save()`의 첫 단계 | 점검이면 쓰지 않음, `save()`이면 `false` |
| `unknown_vault` | `aside_vault` | 고른 금고 식별자가 연결된 금고 계정 가운데 없다(링크를 연 뒤 계정 연결이 바뀜). 풀이: 고른 Aside 금고를 찾지 못함. | 점검 또는 `save()`의 첫 단계 | 점검이면 쓰지 않음, `save()`이면 `false` |
| `aside_not_running` | `aside_vault` | Aside 앱이 떠 있지 않다(`aside host profiles`에 연결된 프로필이 없음). 풀이: Aside 앱이 떠 있지 않음. | 점검 | 쓰지 않음 |
| `busy` | `aside_vault` | 다른 Aside 금고 작업(금고 열기 또는 다른 저장)이 파일 잠금을 잡고 있어 기다리다 포기했다(9.4절 1번). 아무것도 쓰지 않았다. 풀이: 다른 Aside 금고 작업이 진행 중임. | 쓰기 | `false` |
| `vault_locked` | `aside_vault`, Hermes 로그인 백엔드(목록 조회 11.10절의 저장소 줄) | 목록 조회에서는 Hermes 로그인 백엔드(예: Bitwarden)가 열어야 하는데 이 프로필에서 열려 있지 않다는 뜻이다. 그 줄은 `status: "locked"`, `count: null`이고 도구는 백엔드를 열지 않는다. Aside 금고 저장에서는 금고가 잠겨 있고, 허용 목록 키체인 값으로도 열리지 않았다(또는 그 항목이 없다). 문장이 Save 앞에서 잠김을 본 경우(`M_STOP:not_unlocked`)도 이 낱말이다. 아무것도 쓰지 않았다. 풀이: Aside 금고가 잠겨 있음. | 쓰기 | `false` |
| `vault_state_unknown` | `aside_vault` | 금고 화면에서 잠김 상태를 읽지 못했다. 아무것도 쓰지 않았다. 풀이: Aside 금고 상태를 알 수 없음. | 쓰기 | `false` |
| `exists` | `aside_vault`, `bitwarden` | 고른 금고 계정에 같은 사이트, 같은 아이디(글자 그대로)의 항목이 1개 있는데 덮어쓰기 허용이 없다(6.5절). Bitwarden은 같은 사이트 주소, 같은 아이디(앞뒤 공백을 뗀 글자)의 로그인 항목이다. 아무것도 쓰지 않았다. 풀이: Aside 금고에 같은 아이디 항목이 있어 쓰지 않음. | 쓰기 | `false` |
| `ambiguous` | `aside_vault`, `bitwarden` | 같은 사이트, 같은 아이디의 항목이 2개 이상이다. 어느 것을 고칠지 정할 수 없어 아무것도 쓰지 않았다. 풀이: 같은 아이디 항목이 둘 이상이라 쓰지 않음. | 쓰기 | `false` |
| `screen_changed` | `aside_vault` | 주소로 연 금고 편집 화면의 구조가 예상과 달랐다(`form#edit-form`이 하나가 아니거나 네 칸 `title`, `loginPrimary.username`, `loginPrimary.password`, `loginPrimary.urls.0.url` 가운데 없는 칸이 있다). 아무것도 넣지 않았다. 풀이: Aside 금고 화면이 바뀌어 쓰지 않음. | 쓰기 | `false` |
| `deadline` | `aside_vault`, `bitwarden` | 문장이 Save를 누르기 전에 스스로 시한(`STATEMENT_TIMEOUT_S - DEADLINE_MARGIN_S`)을 넘긴 것을 보고 멈췄고, 감사 로그에도 저장이 없다. Bitwarden은 쓰기 전에 남은 시간이 `WRITE_MARGIN_S`(35초)보다 적어 쓰지 않았다. 풀이: 시간이 모자라 Save를 누르지 않음. | 쓰기 | `false` |
| `unknown` | `aside_vault` | 문장이 끝난 뒤 정한 시간(`AUDIT_WAIT_S`, 서버의 사후 판정이면 `recover_wait_s`가 정한 3~30초) 안에 감사 로그에서 이번 저장을 찾지 못했다. 저장됐는지 모른다. 풀이: 저장됐는지 알 수 없음. Aside 금고에서 직접 확인. | 쓰기 | `null` |
| `wrong_vault` | `aside_vault` | 이번 저장의 감사 로그 줄이 고른 금고 계정이 아니라 다른 금고 계정의 폴더에서 나왔다(한 화면이 여러 금고 계정을 다룰 수 있다). 풀이: 다른 Aside 금고에 저장됐을 수 있음. | 쓰기 | `null` |
| `bitwarden_locked` | `bitwarden` | Bitwarden 금고가 잠겨 있다. 요청에 세션 열쇠가 없거나, 저장 때 `bw status`가 `unlocked`가 아니다(링크를 만든 뒤 잠근 경우). 아무것도 쓰지 않았다. 잠김 낱말이라 제출에서 나오면 요청을 그 자리에서 끝낸다(6.3절 (ㄴ)). 풀이: Bitwarden 금고가 잠겨 있음. | 쓰기 | `false` |
| `bw_not_found` | `bitwarden` | `bw` 실행 파일을 찾지 못했다. 풀이: 이 장비에서 Bitwarden CLI를 찾지 못함. | 점검 또는 쓰기 | 점검이면 쓰지 않음, 쓰기이면 `false` |
| `bitwarden_unreachable` | `bitwarden` | `bw sync`가 실패했다(서버에 닿지 못함 등). 아무것도 쓰지 않았다. | 쓰기 | `false` |
| `bw_failed` | `bitwarden` | `bw list items`, `bw get item`, `bw create item`, `bw edit item` 가운데 하나가 0이 아닌 종료 코드로 끝났다. | 쓰기 | `false` |
| `bw_timeout` | `bitwarden` | `bw` 자식 하나가 시한을 넘겨 끝냈다. 쓰기 명령 중이었으면 쓰였는지 모른다. | 쓰기 | 쓰기 명령 전이면 `false`, 쓰기 명령 중이면 `null` |
| `unreadable_result` | `bitwarden` | `bw`의 JSON 답을 읽지 못했다. 쓰기 명령의 답이면 쓰였는지 모른다. | 쓰기 | 쓰기 명령 전이면 `false`, 쓰기 명령 뒤이면 `null` |
| `keychain_verify_failed` | `keychain` | 되읽은 값이 넣은 값과 다르다. (다)이면 본 항목은 그대로다. (마)이면 본 항목에 이미 새 값을 썼다. 쓰기 전에 있던 항목이면 예전 값이 바뀌었고 `main_touched`가 참이다. 없던 항목이면 `main_touched`는 거짓이다. | 쓰기 | `false` |

"다시 보낼 수 있나"는 6.3절의 갈림을 따른다. 점검 단계의 낱말은 모두 `store_unavailable`로 답하고 요청은 `opened`로 돌아가므로 같은 페이지에서 다시 보낼 수 있다(그 저장소를 끄거나 값을 고쳐서). 다만 저장 위치 쪽 낱말로 켠 저장 위치가 모두 실패했고 바꿔 보낼 저장 위치가 없으면 요청을 그 자리에서 끝낸다(6.3절 "끝낼지 열어 둘지"의 (ㄴ), 422 `store_failed`). `store_timeout`과 `no_result`로 결과를 모르게 된 요청은 `failed`로 끝나 다시 보낼 수 없다.

1판의 저장 실패 낱말 `timeout`(저장 프로세스 시한)과 `failed`(사유 없는 실패의 기본값)는 2판에서 쓰지 않는다. `timeout`은 `store_timeout`으로 바뀌었고, `failed`는 결과 줄마다 사유가 있어 필요 없어졌다.

## 11. 부모 API와 결과 (`browser_credentials/launcher.py`)

```python
handle = start_request(spec: RequestSpec, *, static_dir=None, serve=None, python=sys.executable,
                       timeouts: Timeouts | None = None, funnel: bool = False,
                       keychain_lock_after_s: int = 300) -> RequestHandle
# keychain_lock_after_s: 설정 keychain_lock_after_seconds(1.4절). 서버 설정 JSON의 같은 이름 칸으로 간다.
# Timeouts(open_s=60, submit_s=300): browser_credentials.timeouts. None이면 기본값이다.
handle.url          # 공개 주소
handle.request_id
handle.open_s, handle.submit_s   # 서버가 실제로 쓰는 두 시한(초)
handle.funnel       # Funnel로 연 요청이면 참
handle.wait(timeout: float | None = None, heartbeat: Callable[[], None] | None = None) -> Outcome
handle.cancel(grace: float | None = None)   # None: 종류의 취소 뒤 기다리는 시간(1.1절)
# Outcome: status ("saved"|"delivered"|"expired"|"cancelled"|"failed"), meta (dict, 값 없음),
#          code (str | None, otp_code의 코드, bitwarden_unlock과 aside_unlock의 비밀번호만. repr에는 나오지 않는다)
sweep_stale(hermes_root) -> int
```

- 서버의 표준 출력은 줄마다 JSON이다. `{"event": "ready", "url", "request_id", "port"}` 한 줄과, 끝에 `{"event": "done", "status", "meta"}` 한 줄(전달된 `otp_code`이면 코드가, 전달된 `bitwarden_unlock`, `aside_unlock`이면 비밀번호가 `"code"` 칸에. `aside_unlock`의 고른 금고 식별자는 `meta.aside_vault`)이다. 부모는 그 값을 쓴 뒤 `Outcome.code`를 `None`으로 지운다. 요청 명세는 서버의 표준 입력으로 간다. uvicorn 접근 로그는 끈다(경로 토큰이 들어가기 때문이다). 서버의 표준 오류에는 값, 토큰, sid, 키가 없다.
- `Outcome.meta`: `request_id`, `kind`, `label`, `target_profile`(실제로 쓴 프로필), `storage`(3.2절의 모양. `keychain_password`, `keychain_unlock`이면 `{"type": "keychain_file", ...}`이고, 저장됐으면 `keychain_file: {"name", "password_state"}`가 더 있다. vault이면 `has_otp`, `replaced`, `replace_error`가 더 있다), 저장이면 `partial`과 `stores`(저장소 결과 줄), 성공이 아니면 `reason`(`open_window_passed`, `submit_window_passed`, `window_passed_while_saving`, `window_passed_after_failed_save`, `too_many_attempts`, `user_cancelled`, `parent_gone`, `terminated`, `serve_add_failed`, `funnel_not_allowed`, `child_exited`, `store_timeout`, `no_result`). 쓰기 단계에 들어간 뒤 `expired`나 `cancelled`로 끝나도 `stores`가 있다. 그 요청의 저장이 키체인에 무언가 남겼을 수 있으면 `keychain_left`(6.3절)가 있다. `saving`은 부모에게 가지 않는다.
- `wait(timeout)`은 시간이 지나도 요청이 열려 있으면 `TimeoutError`를 낸다(요청은 계속 돈다). `heartbeat`는 기다리는 동안 5초쯤마다, 그리고 `attempt_failed` 줄이 올 때마다 바로 불린다.
- **실패한 제출 줄 (요구 7-7).** 제출이 실패했는데 요청이 끝나지 않으면(6.3절 "끝낼지 열어 둘지"의 (ㄱ)) 서버는 표준 출력에 한 줄을 낸다: `{"event": "attempt_failed", "attempt": <이 요청의 몇 번째 실패한 제출>, "error_code": <제출 답의 오류 낱말>, "stores": [{"store", "error"}], "failures": <실패로 센 수>, "left": <남은 시도 = MAX_SUBMIT_ATTEMPTS - failures>, "retryable": true}`(`browser_credentials/attempts.py` `attempt_event`). 값, 값의 길이, 아이디, 키체인 계정 이름, 금고 계정의 이메일은 넣지 않는다. `stores`는 저장 위치 쪽 낱말(10절)을 낸 저장 위치만이고, 저장 전 거절이면 빈 목록이다. 요청을 끝낼 때(다섯 번째 실패, (ㄴ))는 이 줄을 내지 않고 `done`의 `meta.attempts`에 그 시도까지 넣는다. 서버의 기록 줄(12절 `failed`, `final: false`)을 쓰는 곳은 409 `saving_in_progress` 하나를 빼고 모두 `ServerContext._attempt_failed`를 거치므로 기록 줄과 이 줄의 수가 맞다.
- 부모는 그 줄을 `handle.attempts`(목록, 차례대로 더하기만 한다)에 쌓고 기다리는 `wait`의 `heartbeat`를 바로 깨운다. 끝 결과를 기다리는 일은 그대로다. 플러그인의 도구 경로(`BrowserCredentials.wait`의 `on_attempt`)와 명령 경로(`_launch_in_background`)는 새 줄마다 링크 메시지를 고친다(`notifier.update_link`): 링크와 단추는 그대로 두고, 사실 목록의 마지막 줄로 "실패한 제출" 이름표와 `notify.attempt_line`의 한 줄을 둔다(13절 "Slack 메시지의 모양"). 같은 메시지를 고쳐 쓰므로 줄이 쌓이지 않고 마지막 실패만 보인다.
- `Outcome.meta.attempts`(요구 7-9): 그 요청의 실패한 제출 `[{"attempt", "error_code", "stores": [{"store", "error"}]}]`을 차례대로 싣는다. 실패가 없으면 칸이 없다. 도구 결과에는 늘 `attempts`(없으면 빈 목록)가 있고, 도구 결과 문장과 Slack 결과 메시지 끝에 `notify.attempts_text`의 한 문장이 붙는다. (ㄴ)으로 끝난 요청의 `reason`은 그 저장 위치 쪽 낱말이고, 도구 결과 문장은 `notify.end_note`(13절)다.
- `cancel()`은 서버의 표준 입력을 닫고(서버는 `parent_gone`을 기록하거나, 저장 중이면 보류한다), `grace`가 지나도 살아 있으면 SIGTERM, 그다음 SIGKILL을 보낸다. `Outcome`을 돌려준다.
- 그 밖의 속성: `port`, `local_url`(`http://127.0.0.1:<port>/<토큰>/`), `pid`, `returncode`, `done`, `events`(`code`를 뺀 서버 줄), `stderr_text`(마지막 64 KB). 오류: `TooManyActive`, `StartError`(`index.html` 없음, Tailscale을 쓸 수 없음, 서버 시작 실패), `ProfileError`(요청한 프로필이나 대상 프로필이 없음). `StartError.code`는 보통 `None`이고, Funnel 권한이 없으면 `funnel_not_allowed`, 같은 포트에 방식이 다른 요청이 열려 있으면 `funnel_mode_conflict`, Funnel 요청인데 그 포트에 이 플러그인이 만들지 않은 Serve 경로가 있으면 `funnel_port_in_use`, Serve 요청인데 그 포트에 이 플러그인이 켜지 않은 Funnel이 켜져 있으면 `port_funnel_on`, 그 포트가 TCP 전달로 쓰이고 있으면 `port_in_use`다(7절, 7.1절). `StartError.port`는 그 요청의 포트다. handle의 `https_port`는 요청이 쓴 포트이고, `url`은 7절의 링크 꼴이다. Funnel 요청의 handle에는 `funnel_left_on`(7.1절의 끝난 뒤 확인, 기본 거짓)이 있다.
- `start_request`는 서버 설정 JSON에 `ttls`(`{"open": <초>, "submit": <초>}`)와 `funnel`(참/거짓)을 늘 싣는다. 서버는 `ttls`의 항목이 수가 아니거나(`bool` 포함) 0 이하이면 그 항목의 기본값을, 상한(`OPEN_TTL_MAX_S`, `SUBMIT_TTL_MAX_S`)보다 크면 상한을 쓴다(`timeouts.server_ttl`). 하한(15초, 60초)은 서버에서 보지 않는다. 하한은 사용자가 설정을 잘못 넣는 것을 막는 장치라 설정을 읽을 때(1.4절)만 본다.
- 살아 있는 요청은 `hermes_root` 아래의 모든 프로필을 합쳐 센다. 오래된 기록의 정리는 6.4절이다.
- `_test_ttls`(비공개 키워드)는 시험에서만 쓴다. 있으면 그 키(`open`, `submit`)만 `timeouts` 대신 서버로 간다. 1초에서 4초처럼 짧게 줄일 수 있고, 상한보다 길게 넣으면 상한으로 깎인다.
- 플러그인은 대기 시간, Slack 문장, 도구 결과 문장을 설정을 다시 읽지 않고 handle의 `open_s`, `submit_s`, `funnel`로 만든다. 요청 도중 설정이 바뀌어도 그 요청의 문장과 동작은 처음 값을 따른다.
- 에이전트 도구 `browser_credentials_request`의 결과(JSON 문자열)는 `success`, `status`(`saved`, `partial`, `expired`, `cancelled`, `failed`), `request_id`, `kind`, `label`, `target_profile`, `storage`, `stores`, `partial`, `keychain_left`, `error_code`, `would_overwrite`, `reason`, `note`다. `plugin.BrowserCredentials.result`가 `Outcome`에서 만든다.
  - `error_code`, `would_overwrite`, `reason` 세 칸은 늘 있다. `error_code`는 링크를 만들기 전의 거절(11.2절)이면 `"would_overwrite"` 또는 금고 잠김 확인의 낱말(`aside_vault_locked`, `aside_vault_state_unknown`, `aside_not_running`, `aside_busy`), 그 밖에는 `null`이다. `would_overwrite`는 그 거절의 대상 목록 `[{"store", "ident"}]`이고 그 밖에는 빈 목록이다. `reason`은 끝 사유 낱말(`Outcome.meta.reason`, 예: `user_cancelled`, `parent_gone`)이고 없으면 `null`이다. 에이전트는 `reason`으로 사람의 거절(`user_cancelled`)과 다른 취소를 가린다.
  - 취소의 `note`: `reason`이 `user_cancelled`이면 "사용자가 입력 페이지에서 요청을 거절했습니다. 같은 턴에 다시 요청하지 마세요."(`plugin.REJECTED_NOTE`), 다른 취소 사유이면 지금처럼 "요청이 취소되었습니다. 같은 턴에 다시 요청하지 마세요."(`plugin.CANCELLED_NOTE`)다. 상태 `cancelled`, 사유 `user_cancelled`, 경로 `/api/cancel`, 로그 줄 `cancelled`는 바뀌지 않았다.
  - 저장된 줄의 `replaced`가 참이면 `note`에서 그 저장소 문장 뒤에 "<저장소 한국어 이름>의 기존 값을 덮어썼습니다."(`plugin.OVERWRITTEN_NOTE`)를 붙인다. 한국어 이름은 `.env`, `Hermes vault`, `Mac 키체인`(`notify.STORE_KO`)이다.
  - `hermes_vault` 줄의 `otp_kept`가 참이면 "2차 인증 키 칸이 비어 있어 예전 로그인의 2차 인증 키를 그대로 두었습니다."(`plugin.OTP_KEPT_NOTE`)를 붙인다. `stores` 줄에 `otp_kept`가 남는다(`plugin.TOOL_ROW_KEYS`).
  - Funnel로 연 요청(handle의 `funnel`이 참)이면 `note` 끝에 "이 링크는 인터넷에서 열 수 있었습니다(Tailscale Funnel)."(`plugin.FUNNEL_NOTE`)가 붙는다.
  - Funnel로 연 요청의 handle에서 `funnel_left_on`이 참이면 그 뒤에 `plugin.FUNNEL_LEFT_ON_NOTE` 문장이 하나 더 붙는다(13절 표).
  - 요청을 만들지 못한 `StartError`의 `code`가 `funnel_not_allowed`, `funnel_mode_conflict`, `funnel_port_in_use`, `port_funnel_on`, `port_in_use` 가운데 하나이면 `status`는 `failed`이고 `note`는 `plugin.START_ERROR_NOTES`의 문장이다. 문장의 `{port}`에는 `StartError.port`가 들어간다. 다섯 문장은 "입력 페이지를 띄우지 못했습니다(사유 <code>)."로 시작한다. `funnel_not_allowed`의 문장은 그 포트 번호, Funnel은 보통 443, 8443, 10000번만 열 수 있다는 것, 설정 `https_port`와 funnel 권한(노드 속성 `funnel`)을 확인하라는 것, Serve로 바꿔 열지 않았다는 것을 말한다. `port_funnel_on`과 `port_in_use`의 문장은 포트 번호, 거절한 이유, `https_port`로 다른 포트를 고르라는 것을 말한다(13절 표). `/browser-credentials` 명령의 답도 같은 문장이다.
  - `keychain_left`는 6.3절의 모양(`service`, `listed`, `main_touched`, `main_created`, `tmp_left`, `account`는 없다)이고, 끝 결과에 없으면 `null`이다. `note`의 키체인 문장은 `stores`의 키체인 줄과 `keychain_left`를 합쳐 한 번씩 붙인다.
  - `storage`가 키체인이면 이 플러그인 전용 항목은 `{"type": "keychain", "service", "account"}`이고, 허용 목록 항목은 `{"type": "keychain", "service", "listed": true, "allow_list_id", "label"}`이다. 허용 목록 항목의 `account`는 넣지 않는다. 그 이름은 흔히 로그인 아이디나 이메일이라 입력 페이지(여는 응답의 `target.keychain`)에만 보인다. 이 규칙은 저장됨, 일부만 저장, 실패, 결과 모름, 만료, 취소 어느 끝에서도 같다.
  - `stores`는 저장소 결과 줄(3.2절의 표)에서 `store`, `saved`, `replaced`, `error`, `env_var`, `profile`, `origin`, `item_id`, `has_otp`, `removed_count`, `replace_error`, `service`, `account`, `listed`, `new_item`, `tmp_left`, `main_touched`, `main_created`, `otp_kept`, `keychain_file`, `keychain_created` 가운데 있는 칸만 남긴 것이다(`plugin.TOOL_ROW_KEYS`). 키체인 줄의 `listed`가 참이면 `account`를 뺀다.
  - 전용 항목이 저장되면(`keychain_file`이 있음) `note`의 키체인 저장 문장은 "값은 Mac 키체인 \`<keychain_file>\`의 항목(service \`<service>\`, account \`<account>\`)에 저장했습니다. 이 항목을 읽는 명령은 \`security find-generic-password -s <service> -a hermes-secure-input -w ~/Library/Keychains/<keychain_file>.keychain-db\`입니다."(`plugin.KEYCHAIN_FILE_SAVED_NOTE`)이다. `keychain_created`가 참이면 그 뒤에 "키체인 \`<keychain_file>\`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다. 이 장비를 여러 사람이 쓰면 비밀번호를 바꾸라고 사용자에게 알리세요."(`plugin.KEYCHAIN_CREATED_NOTE`)를 붙인다.
  - 키체인 줄의 `error`가 `keychain_locked`이거나, 끝 결과의 `unavailable_reasons`(서버가 요청을 만들 때의 점검과 제출의 422 `store_unavailable`에서 모은 사유 낱말 목록)에 `keychain_locked`가 있으면, `note`에 잠김 문장을 한 번 붙인다. 실제로 쓴 프로필이 세션 프로필이면 "키체인 \`<keychain_file>\`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. browser_credentials_unlock을 target `keychain`으로 먼저 불러 사용자에게 비밀번호를 받아 연 뒤 다시 요청하세요."(`plugin.KEYCHAIN_LOCKED_NOTE`)이고, 다른 프로필이면 뒤 문장이 "그 프로필의 세션에서 browser_credentials_unlock을 target `keychain`으로 부른 뒤 다시 요청해야 합니다."(`plugin.KEYCHAIN_LOCKED_OTHER_NOTE`)다. `<keychain_file>`은 줄의 값, 없으면 `hermes-<실제로 쓴 프로필>`이다.
  - 그 밖의 키체인 저장 문장(`keychain_file`이 없는 줄)은 0.2판과 같다: 전용 항목이면 "값은 Mac 키체인 항목(service \`<service>\`, account \`<account>\`)에 저장했습니다."(`KEYCHAIN_SAVED_NOTE`), 허용 목록 항목이면 "값은 Mac 키체인 항목(service \`<service>\`, 허용 목록 항목 \`<id>\`)에 저장했습니다."(`KEYCHAIN_LISTED_SAVED_NOTE`)이다. 실패 낱말 `keychain_acl_denied`는 `note`와 Slack 결과 메시지에서 `keychain_acl_denied: 접근 허용 목록에 /usr/bin/security 없음`으로 쓴다(`notify.ERROR_WORD_GLOSS`). `would_overwrite`는 `would_overwrite: 이미 값이 있어 덮어쓰지 않음`, `otp_keep_failed`는 `otp_keep_failed: 예전 2차 인증 키를 옮기지 못해 저장하지 않음`, `keychain_locked`는 `keychain_locked: 키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없음`, `bitwarden_locked`는 `bitwarden_locked: Bitwarden 금고가 잠겨 있음`으로 쓴다. 이 다섯 낱말 밖의 낱말에는 풀이를 붙이지 않는다.
  - Slack 결과 메시지는 저장된 줄의 `replaced`가 참이면 그 저장 위치 글 뒤에 " (기존 값 덮어씀)"(`notify.REPLACED_SUFFIX`)을 붙인다. 사람이 화면에서 거절한 요청(`reason` `user_cancelled`)은 "거절: 사용자가 입력 페이지에서 요청을 거절했습니다 (<종류> '<이름표>')"(`notify.REJECTED_TEXT`)이고, 다른 취소 사유는 지금처럼 "취소: ..."다.

### 11.1 겹침 확인 도구 `browser_credentials_check`

링크를 만들기 전에 에이전트가 먼저 부르는 도구다(`plugin.BrowserCredentials.tool_check`). 서버, Serve 경로, Slack 메시지, 로그 줄을 만들지 않는다.

- 인자: `kind`(필수. `api_key`, `login`, `secret`), `env_var`(`api_key`), `origin`(`login`), `keychain_item`(`api_key`, `secret`), `target_profile`(생략하면 세션 프로필). `purpose`, `label`, `stores`, `overwrite`는 받지 않는다. 이름 검사와 정규화는 `browser_credentials_request`와 같은 함수(`plugin.BrowserCredentials._spec_from_args`)를 쓴다. 변수 이름 규칙, `https://` 주소 정규화, 키체인 이름 규칙과 허용 목록이 같다.
- 동작: 대상 프로필로 저장 프로세스를 `phase: "preflight"`로 한 번 돌린다(전체 시한 `PREFLIGHT_AT_CREATE_TIMEOUT_S`). 그 종류의 저장소(`KIND_STORES[kind]`)를 모두 본다.
- 결과(JSON 문자열):

```json
{"success": true, "kind": "api_key", "target_profile": "default",
 "stores": [
   {"store": "env", "ident": "EXA_API_KEY", "default_selected": true, "available": true, "unavailable_reason": null, "exists": true},
   {"store": "keychain", "ident": "hermes-secure-input.exa-api-key", "listed": false, "default_selected": false, "available": true, "unavailable_reason": null, "exists": false}],
 "would_overwrite": ["env"],
 "note": "..."}
```

  - `ident`는 `env`이면 변수 이름, `hermes_vault`이면 사이트 주소, `keychain`이면 service다.
  - `exists`는 참, 거짓, `null`(점검이 끝나지 않았거나 알 수 없음, 이름이 없는 키체인)이다.
  - `default_selected`는 `stores` 인자 없이 요청하면 그 저장소가 미리 켜지는지다(`build_store_rows(kind, None, history=...)`의 `selected`).
  - `available`이 거짓이면 `unavailable_reason`은 10절의 낱말이다. 점검 줄이 오지 않았으면 `store_timeout`, 프로필 폴더를 찾지 못했으면 `bad_home`이다.
  - `would_overwrite`는 `exists`가 참인 저장소 이름의 목록이다. `env`와 `keychain`만 든다(`plugin.OVERWRITE_STORES`). 로그인은 아래 `hermes_vault` 줄로 본다.
  - 키체인이 허용 목록 항목이면 `ident`는 service, `listed`는 참이고 `allow_list_id`가 더 있다. account는 어떤 경우에도 넣지 않는다.
  - `hermes_vault` 줄: `exists`는 그 프로필, 그 사이트 주소에 로그인이 1개 이상이면 참이다. 대상 프로필이 세션 프로필과 같으면 `identifiers`(아이디 목록)를 싣는다. 다르면 `identifiers` 없이 `identifier_count`(개수)만 싣는다. 세션은 자기 프로필 vault의 아이디만 `browser_vault list`로 볼 수 있기 때문이다.
  - 값(비밀번호, 키, 2차 인증 키)에 관한 것은 어떤 형태로도 넣지 않는다. 길이, 해시, 앞뒤 글자, 2차 인증 키가 있는지 여부도 넣지 않는다.
  - 인자가 틀리면 `success: false`, `stores: []`, `would_overwrite: []`이고, `note`는 `browser_credentials_request`가 같은 잘못에 쓰는 문장이다.
  - `keychain_file`(종류가 `api_key`, `secret`일 때만): 대상 프로필의 키체인 파일 상태다. 대상 프로필이 세션 프로필과 같으면 `{"name": "hermes-<프로필>", "exists": <bool>, "password_state": "initial" | "changed" | null, "locked": <bool> | null}`이다(`keychain_file.status`. 상태를 모르면 처음 비밀번호로 한 번 열어 본다). 다른 프로필이면 `{"name": "hermes-<프로필>", "exists": <bool>}`만 싣고(`exists`는 파일이 있는지), 그 파일을 열거나 잠김을 묻지 않는다(8.5절). 비밀번호는 어떤 형태로도 넣지 않는다.
  - 전용 키체인 항목의 `exists`는 대상 프로필의 키체인 파일에서 본다. 허용 목록 항목은 그 Mac의 기본 키체인에서 본다(8.4절).
  - `aside_vault`(종류가 `login`일 때만): `{"available": <bool>, "reason": <낱말> | null, "vaults": [{"id", "profiles", "sync", "count", "state"}]}`(`plugin.BrowserCredentials.aside_check`). `state`(요구 7-5)는 `unlocked`, `locked`, `unknown`, `null`이다. 금고 화면에서 읽기만 하고 열지 않는다(`aside.check_state`, 허용 목록 키체인 값도 읽지 않는다. `plugin.BrowserCredentials.aside_states`). 링크를 만들기 전의 확인과 같은 조건(Aside 줄이 미리 켜지는 요청, 6.1절)에서만 읽고, 아니면 `null`이다. 줄이 꺼진 채 선택지로만 나오는 요청에서 이 도구가 늦어지지 않게 하려는 것이다. Aside 앱이 떠 있지 않거나 다른 금고 작업이 잠금을 잡고 있으면 `unknown`이다. 이 장비가 Aside 금고를 쓸 수 없으면(2.1절) `available` 거짓, `reason`은 `aside_vault_disabled`, `aside_not_found`, `no_vault_account` 가운데 하나, `vaults`는 빈 목록이다. 쓸 수 있으면 `vaults`는 연결된 금고 계정마다 한 항목이고(같은 금고 계정을 쓰는 프로필은 한 항목의 `profiles`), `count`는 그 금고 계정에서 이 사이트의 항목 수(읽지 못하면 `null`)다. `available`과 `reason`은 그 줄의 점검(6.1절, 9.4절)이다(예: Aside 앱이 떠 있지 않으면 거짓과 `aside_not_running`). 금고 계정의 이메일과 실제 id, 아이디는 넣지 않는다. 이 장비가 Aside 금고를 쓸 수 있을 때 `stores`에도 `aside_vault` 줄(`ident`는 사이트 주소, `exists`는 `null`)이 있다.
  - 대상 프로필이 세션 프로필과 다르면 도구는 저장 프로세스에 `keychain_exists_only: true`를 넣는다(8.2절). 그 프로필의 `keychain` 줄은 속성 읽기 한 번으로 `exists`만 정하고, 파일이 잠겨 있고 비밀번호가 바뀌었어도 `available: true`, `unavailable_reason: null`이다. 그 프로필의 상태 파일은 생기거나 바뀌지 않는다. 대상 프로필이 세션 프로필이면 이 칸은 거짓이고, 점검은 8.4절대로 잠긴 `initial` 파일을 스스로 연다.
- `note`(고정 문장, 13절): `would_overwrite`가 비지 않으면 `plugin.CHECK_OVERWRITE_NOTE`, 그렇지 않고 그 사이트에 로그인이 있으면 `plugin.CHECK_LOGIN_NOTE`(`{n}`은 그 사이트의 서로 다른 아이디 수), 둘 다 아니면 `plugin.CHECK_NONE_NOTE`다. 대상 프로필이 세션 프로필이고 `keychain_file`의 `password_state`가 `changed`, `locked`가 참이면 그 뒤에 " " + `plugin.CHECK_LOCKED_NOTE`("키체인이 잠겨 있습니다. 키체인에 저장하려면 browser_credentials_unlock을 target `keychain`으로 먼저 부르세요.")를 붙인다.
- `kind`는 `api_key`, `login`, `secret`만 받는다. `keychain_password`는 확인할 겹침이 없으므로 이 도구의 `kind`가 아니다.
- `plugin.yaml`의 `provides_tools`에 `browser_credentials_check`가 있다.

### 11.2 `overwrite` 인자와 링크를 만들기 전의 거절

- `browser_credentials_request`의 스키마에 `overwrite`(boolean, 기본 false)가 있다. 설명은 "true only after the user agreed to overwrite an existing value. false (default): the request is not created when a selected store already holds a value."다. 참·거짓이 아닌 값(`"true"`, `1`)은 요청을 만들지 않는다. 명세의 `overwrite`(2절)가 된다.
- `tool_request`와 `/browser-credentials` 명령은 명세를 만든 뒤, 서버를 띄우기 전에 11.1절과 같은 점검을 돌린다(`plugin.BrowserCredentials.check_rows`). 미리 켜진(`selected: true`) `env`나 `keychain` 저장소 가운데 `exists`가 참인 것이 있고 `overwrite`가 거짓이면 요청을 만들지 않는다. 서버를 띄우지 않고, Serve 경로를 더하지 않고, Slack 메시지를 올리지 않는다.
  - 도구 결과: `success: false`, `status: "failed"`, `error_code: "would_overwrite"`, `would_overwrite: [{"store": "env", "ident": "EXA_API_KEY"}]`, `note`는 `plugin.WOULD_OVERWRITE_NOTE`(13절)다. `{targets}`는 "<저장소 한국어 이름> <대상 이름>"을 ", "로 이은 것이다(예: `.env EXA_API_KEY`).
  - 미리 켜지지 않은 저장소에만 값이 있으면 요청을 만든다. 점검이 `exists`를 알아내지 못한 저장소(`null`)는 거절 사유가 아니다. 저장 직전 재확인(6.5절)이 막는다.
  - 로그인은 이 거절의 대상이 아니다. 같은 아이디의 덮어쓰기는 화면(`target.existing_identifiers`)과 저장 직전 재확인이 막는다. Aside 금고도 이 거절의 대상이 아니다(6.5절. 같은 아이디는 저장 단계에서 금고 목록으로 가린다).
- Aside 금고(`login`만). `browser_credentials_request`의 스키마에 `aside_vault`(string, 금고 식별자 8자)가 있다. 에이전트는 `stores`에 `{"store": "aside_vault", "reason": ...}`를 넣어 Aside 줄을 미리 켜고, `aside_vault`로 금고 계정을 미리 고를 수 있다(명세 `aside.selected`). 사람은 화면에서 둘 다 바꿀 수 있다.
  - 이 장비가 Aside 금고를 쓸 수 없는데(2.1절) `stores`에 `aside_vault`가 있거나 `aside_vault` 인자가 있으면 요청을 만들지 않는다. 도구 결과는 `success: false`이고 `note`는 `plugin.ASIDE_VAULT_UNAVAILABLE_NOTE`(13절, `{why}`는 사유 낱말)다.
  - `aside_vault`가 연결된 금고 계정의 식별자가 아니면 요청을 만들지 않는다. `note`는 `plugin.ASIDE_VAULT_UNKNOWN_NOTE`(13절)다.
  - 쓸 수 없는 장비에서 Aside를 부르지 않은 로그인 요청은 그대로 만든다(Aside 줄과 칸 `aside`가 없다).
  - 명령 `/browser-credentials login`에는 Aside 옵션이 없다. 저장 위치는 페이지에서 고른다.
  - **금고 잠김 확인의 결과 (요구 7-1~7-4).** 6.1절의 확인은 겹침 거절 다음, 서버를 띄우기 전에 돈다(`tool_request`와 명령 경로가 같은 `aside_precheck.check`를 부른다). 열린 금고 계정이 하나도 없으면 요청을 만들지 않는다. 서버를 띄우지 않고, Serve 경로를 더하지 않고, Slack 메시지를 올리지 않는다. 도구 결과는 `success: false`, `status: "failed"`, `request_id: null`, `error_code`(`aside_vault_locked`: 잠겨 있고 열리지 않음, `aside_vault_state_unknown`: 상태를 읽지 못함, `aside_not_running`: Aside 앱이 떠 있지 않음, `aside_busy`: 다른 Aside 금고 작업이 잠금을 30초 넘게 잡음), `aside_vaults: [{"id", "state"}]`(읽은 계정. 금고 식별자 8자만), `note`는 `plugin.ASIDE_PRECHECK_NOTES`(13절)다. 명령의 답은 `plugin.ASIDE_PRECHECK_COMMAND_TEXTS`다(금고 열기 도구 대신 `aside-unlock` 명령을 말한다).
  - 계정이 여럿이고 일부만 열려 있으면 열린 계정만 `aside.choices`에 남겨 링크를 만든다. 잠긴 계정과 상태를 읽지 못한 계정을 모두 뺀다. 남은 계정이 하나면 그 계정이 미리 골라진다. 뺀 계정 수를 도구 결과의 `aside_excluded`와 링크 메시지의 한 줄(`notify.ASIDE_EXCLUDED_TEXT`)에 적는다. 입력 화면에는 새 글이나 표시가 없다(빠진 계정이 고르기 목록에 없을 뿐이다). 에이전트가 `aside_vault`로 고른 계정이 열려 있지 않으면(잠겼거나 상태를 읽지 못하면) 다른 계정이 열려 있어도 요청을 만들지 않는다.
  - Aside 줄이 꺼진 채 선택지로만 나오는 요청은 이 확인을 하지 않는다(요구 7-6). 링크가 늦어지지 않게 하려는 것이다. 사람이 페이지에서 그 줄을 켜고 보내면 저장 직전의 확인(9.4절 1번)이 잠김을 본다.
- 부모의 대기 시간과 취소 뒤 기다리는 시간(1.1절)은 명세에 Aside 금고 줄이 있으면 120초씩 늘어난다. 사람이 페이지에서 그 줄을 켤 수 있기 때문이다. 저장 프로세스의 시한은 사람이 켠 저장소의 합이라, Aside를 끈 제출은 늘지 않는다.
- `overwrite`가 참이고 미리 켜진 저장소 가운데 `exists`가 참인 것이 있으면 Slack 링크 메시지에 한 줄을 더한다: "이미 있는 값을 덮어쓰는 요청입니다: <저장소 한국어 이름 목록>."(`notify.OVERWRITE_LINK_TEXT`).
- `/browser-credentials key|login|secret`은 `--overwrite`를 받는다(`command.ParsedCommand.overwrite`, `USAGE`에 적혀 있다). 없으면 `overwrite`는 거짓이고 위와 같이 거절한다. 거절 글은 `plugin.WOULD_OVERWRITE_COMMAND_TEXT`(13절)다.

### 11.3 그 밖

- `static_dir`의 기본값은 `browser_credentials/static/`이다. `index.html`이 없으면 `StartError`다. `/<토큰>/`은 `index.html`을 내주고, 다른 경로는 `static_dir` 아래 파일에 대응한다(`..`와 점으로 시작하는 이름은 안 된다). 그래서 화면은 자산을 상대 주소(`assets/app.js`처럼)로 가리킨다.

### 11.4 `browser_credentials_request(kind="keychain_password")`

- 세션 프로필의 키체인 파일 비밀번호를 바꾸는 요청이다. 스키마의 `kind` 목록에 `keychain_password`가 있고, 설명문은 사용자가 키체인 비밀번호를 바꾸겠다고 할 때만 쓴다고 말한다. 에이전트가 먼저 권해도 되는 것은 도구 결과가 "이 장비를 여러 사람이 쓰면 비밀번호를 바꾸라고 사용자에게 알리세요"라고 한 때다(`plugin.KEYCHAIN_CREATED_NOTE`).
- 인자는 `purpose`(필수), `label`(생략하면 "키체인 hermes-<프로필>"), `target_profile`(생략하거나 세션 프로필)이다. `target_profile`이 세션 프로필과 다르면 요청을 만들지 않는다: "다른 프로필의 키체인은 이 세션에서 다룰 수 없습니다. 요청을 만들지 않았습니다."(`plugin.KEYCHAIN_OTHER_PROFILE_NOTE`). `env_var`, `origin`, `keychain_item`, `stores`를 넘기거나 `overwrite`를 참으로 넘기면 요청을 만들지 않는다: "keychain_password 요청은 env_var, origin, keychain_item, stores, overwrite를 받지 않습니다. 요청을 만들지 않았습니다."(`plugin.KEYCHAIN_PASSWORD_ARGS_NOTE`). 두 거절은 서버, Serve 경로, Slack 메시지를 만들지 않는다.
- 겹침 확인(11.2절)은 하지 않는다. 저장소가 없기 때문이다. 대기는 `browser_credentials_request`와 같다(1.1절의 390초).
- 결과는 11절의 모양이다. `status`는 `saved`, `expired`, `cancelled`, `failed`, `stores`는 빈 목록, `storage`는 `{"type": "keychain_file", "keychain_file": "hermes-<프로필>", "action": "password_changed", "profile": "<프로필>"}`(실패이면 빈 객체)다.
- 저장됨의 `note`: 키체인 `hermes-<프로필>`의 비밀번호를 바꿨습니다. 새 비밀번호는 어디에도 저장되지 않았습니다. 이 키체인이 잠기면 browser_credentials_unlock(target `keychain`)으로 사용자에게 비밀번호를 받아 엽니다.(`plugin.KEYCHAIN_PASSWORD_CHANGED_NOTE`의 `{file}` 자리에 `hermes-<프로필>`) 새 비밀번호가 프로필 이름이었으면(상태 `initial`) "키체인 \`hermes-<프로필>\`의 비밀번호가 처음 비밀번호(프로필 이름)로 돌아갔습니다. 잠겨도 플러그인이 스스로 엽니다."(`plugin.KEYCHAIN_PASSWORD_INITIAL_NOTE`)다. 문장 안의 키체인 이름은 백틱으로 감싼다.
- 그 밖의 끝은 11절의 문장 규칙 그대로다: 결과를 모르면 "저장 여부를 확인하지 못했습니다.", 사람이 거절하면 `plugin.REJECTED_NOTE`, 만료는 6.3절의 문장, 그 밖의 실패는 "저장하지 못했습니다(사유 <reason>)."다.

### 11.5 키체인 열기 `browser_credentials_unlock(target="keychain")`

에이전트는 키체인 값을 읽는 명령(`security find-generic-password ... -w <파일>`)을 돌리기 전에 이 도구를 먼저 부른다. 값을 읽는 일은 플러그인을 거치지 않으므로, 여는 일만 이 도구를 거친다.

- 인자: `purpose`(선택, 한 줄 1자에서 200자. 없으면 "잠긴 키체인을 열어야 합니다"). 규칙에 맞지 않으면 아무것도 하지 않고 `status: "failed"`, `note` "purpose는 한 줄 1자에서 200자로 적습니다. 요청을 만들지 않았습니다."(`plugin.UNLOCK_PURPOSE_NOTE`)다. 프로필 인자는 없다. 도구는 세 대상이 함께 쓰는 `browser_credentials_unlock`이고 스키마는 `vault_tools.UNLOCK_SCHEMA`다. `target`이 `keychain`이면 `purpose`만 읽는다. `aside_vault`를 넘기면 `failed`/`aside_vault_not_for_target`이다. `target_profile`을 넘겨도 읽지 않는다. 늘 세션 프로필의 키체인 파일을 다룬다.
- 동작(`vault_tools.tool_unlock`이 `plugin.BrowserCredentials.tool_keychain_unlock`으로 보낸다):
  1. 저장 프로세스를 `phase: "inspect"`로 한 번 띄운다(8.6절. 서버, Serve 경로, Slack 메시지 없음).
  2. 파일이 없으면 링크를 만들지 않는다. `status: "no_keychain"`.
  3. 열려 있었으면 링크를 만들지 않는다. `status: "already_unlocked"`. 1번의 점검이 지금 설정을 그 파일에 적용하고 실제로 걸린 시간을 읽는다(8.6절).
  4. 잠겨 있고 상태가 `initial`이면 1번의 점검이 처음 비밀번호로 이미 열었다(`opened: true`). 링크를 만들지 않는다. `status: "unlocked"`.
  5. 잠겨 있고 상태가 `changed`이면(점검 줄의 `error`가 `keychain_locked`) `keychain_unlock` 요청을 만들어 링크를 보내고 결과를 기다린다(`browser_credentials_request`와 같은 대기, 1.1절의 390초). 사람이 비밀번호를 넣어 열리면 `status: "unlocked"`.
  6. 4번에서 처음 비밀번호로 열리지 않으면 8.4절의 `ensure`가 상태를 `changed`로 고쳐 적고 `keychain_locked`를 답하므로 5번으로 간다.
  7. 점검이 그 밖의 낱말을 답하거나 답하지 않으면 링크를 만들지 않는다. `status: "failed"`, `reason`은 그 낱말(답이 없으면 `internal_error`), `note`는 "키체인 \`hermes-<프로필>\`의 상태를 확인하지 못했습니다(사유 <낱말>)."다.
- 결과(JSON 문자열):

```json
{"success": true, "target": "keychain", "status": "unlocked", "keychain_file": "hermes-default",
 "keychain_path": "~/Library/Keychains/hermes-default.keychain-db", "password_state": "changed",
 "lock_after_seconds": 300, "request_id": "<링크를 만들었으면 번호, 아니면 null>", "reason": null, "note": "..."}
```

  - `status`는 `unlocked`, `already_unlocked`, `no_keychain`, `expired`, `cancelled`, `failed`다. `success`는 `unlocked`와 `already_unlocked`일 때만 참이다.
  - `keychain_path`는 `~`로 시작하는 글자 그대로다. 사용자 이름이 든 절대 경로를 넣지 않는다.
  - `password_state`는 `initial`, `changed`, `null`이다. `lock_after_seconds`는 `unlocked`와 `already_unlocked`에서 파일에 실제로 걸린 자동 잠금 초다(점검 줄 또는 링크로 연 저장 줄의 값, 8.6절). 읽지 못했으면 `null`이다. 그 밖의 `status`에서는 설정 `keychain_lock_after_seconds`(1.4절)의 값이다. `reason`은 끝 사유 낱말이거나 `null`이다.
- `note`:
  - 열림(`unlocked`, `already_unlocked`): "키체인 \`hermes-<프로필>\`이 열려 있습니다. {자동 잠금 설명} 값을 읽는 명령: \`security find-generic-password -s <service> -a hermes-secure-input -w ~/Library/Keychains/hermes-<프로필>.keychain-db\`. 읽은 값을 대화에 적지 마세요." 자동 잠금 설명은 `lock_after_seconds`(파일에 실제로 걸린 값)로 만든다. 0이면 "잠자기에 들어가면 다시 잠깁니다.", 양수이면 "{시간} 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다."(시간 표기는 1.4절의 `timeouts.duration_ko`. 300초이면 "5분"), `null`이면 "한동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다."다. 설정을 적용하지 못하면 설명은 파일에 남은 시간을 말한다.
  - 없음: "키체인 \`hermes-<프로필>\`이 아직 없습니다. 키체인에 저장한 값이 없습니다."
  - 사람이 거절함(`user_cancelled`): `plugin.REJECTED_NOTE`.
  - 만료와 그 밖의 실패는 11.4절과 같은 기존 문장 규칙이다(예: "저장하지 못했습니다(사유 too_many_attempts).", 결과를 모르면 "저장 여부를 확인하지 못했습니다.").
- 도구 설명문(`vault_tools.UNLOCK_DESCRIPTION`, 세 대상이 함께 쓴다)은 키체인에 대해 두 가지를 말한다: 명령이 `security find-generic-password ... -w`로 값을 읽기 전에 부른다, 이 세션 프로필의 키체인 `hermes-<profile>`만 연다. 결과에 비밀번호, 값, 세션 토큰이 없다는 문장은 세 대상에 함께 쓴다.
- `plugin.yaml`의 `provides_tools`에 `browser_credentials_unlock`이 있다. 0.8.x의 키체인 열기 도구와 금고 열기 도구는 이 도구 하나로 합쳐졌다(README의 "0.8.x에서 0.9.0으로 올리기" 절).

### 11.6 명령 `/browser-credentials keychain-password`, `/browser-credentials keychain-unlock`

- 모양: `/browser-credentials keychain-password [--purpose "<문구>"]`, `/browser-credentials keychain-unlock [--purpose "<문구>"]`(Slack에서는 `!browser-credentials ...`). `--profile`, `--label`, `--overwrite`와 다른 낱말은 받지 않는다(`command.CommandError`). `USAGE`와 `register_command`의 `args_hint`에 두 명령이 있다.
- 대상은 늘 명령을 친 대화의 프로필이다. 요청자는 `user`다.
- `keychain-password`는 링크를 보내고 "입력 링크를 보냈습니다(키체인 hermes-<프로필>). 결과는 링크 메시지에 표시됩니다."(`plugin.KEYCHAIN_LINK_SENT_TEXT`)로 답한다. 결과는 Slack 링크 메시지에 표시된다.
- `keychain-unlock`은 11.5절의 2번에서 4번이면 링크 없이 그 `note`로 바로 답한다. 5번이면 링크를 보내고 위와 같은 문장으로 답한다.

**`/browser-credentials bitwarden-unlock`, `/browser-credentials aside-unlock`.**

- 모양: `/browser-credentials bitwarden-unlock [--purpose "<문구>"]`, `/browser-credentials aside-unlock [--purpose "<문구>"]`. 꼴은 `keychain-unlock`과 같다. `--purpose`만 받고 `--profile`, `--label`, `--overwrite`와 다른 낱말은 받지 않는다(`command.CommandError`). `USAGE`, "알 수 없는 하위 명령" 글, `args_hint`에 두 명령이 있다. `--purpose`가 없으면 도구의 기본 문구("Bitwarden 금고를 열어야 합니다", "Aside 금고를 열어야 합니다")다.
- 두 명령은 도구와 같은 함수 `vault_unlock.tool_vault_unlock`을 `target`(`bitwarden`, `aside`)으로 부르고, 요청자 종류는 `user`다. 대상은 명령을 친 대화의 프로필이다.
- 명령은 곧바로 `plugin.VAULT_COMMAND_STARTED_TEXT`("<이름>를 시작했습니다. ...")로 답한다. `<이름>`은 `plugin.VAULT_COMMAND_NAMES`("Bitwarden 금고 잠금 해제", "Aside 금고 잠금 해제")다. 일은 별도 스레드에서 한다. 링크가 필요하면 그 스레드가 링크를 보내고, 끝나면 도구 결과의 `note`를 `plugin.VAULT_COMMAND_RESULT_TEXT`("<이름> 결과: <note>")로 대화에 올린다(`ctx.post_message`). 값은 들어가지 않는다. 스레드가 예외로 끝나면 `note` 자리에 `plugin.VAULT_COMMAND_FAILED_NOTE`를 쓴다. `ctx.post_message`가 예외를 내거나, 돌려준 값의 `ok`가 거짓이면(본체 `PluginMessage`, 예: 대화가 없으면 `error: "no_conversation"`) Hermes 로그에 경고 한 줄 `browser-credentials: <명령> result could not be posted (<예외 종류 또는 error 낱말>)`을 남긴다. 글 내용은 넣지 않고, 다시 보내지 않는다.
- 스레드는 `contextvars.copy_context()`로 명령 처리 시점의 문맥을 그대로 쓴다. 그래서 본체의 프로필 범위(`hermes_scope`, `get_hermes_home()`)와 세션 플랫폼이 명령과 같다. 명령 처리 스레드에 묶인 세션 id(`agent.vault_backends.unlock.get_current_session_id()`)도 그 스레드에 다시 묶는다.
- 명령으로 연 Bitwarden 금고를 같은 대화의 에이전트가 쓸 수 있는가(hermes-agent `2f989f1336f`의 `agent/vault_backends/unlock.py`를 읽고 `tests/test_vault_unlock_aside.py`로 고정):
  - 열린 토큰은 그 Hermes 프로세스의 메모리 하나에 있고, 열쇠는 (프로필 홈 `get_hermes_home()`, `"bitwarden"`)이다. 스레드마다 따로 있지 않다. 그래서 명령 스레드가 연 뒤 같은 프로필의 다른 스레드(에이전트 도구 스레드)의 `browser_vault`도 열린 것으로 본다(`is_unlocked("bitwarden")`가 참).
  - 토큰의 owner는 연 스레드에 묶인 세션 id다. 명령 처리 스레드에 세션 id가 묶여 있으면 그 세션이 끝날 때(`release_session`) 토큰이 지워진다. 게이트웨이가 명령 처리 스레드에 세션 id를 묶지 않으면 owner는 `None`이고, 세션이 끝나도 지워지지 않는다. 그 토큰은 마지막 사용 뒤 30분(`_IDLE_TTL_S`), 명시적 잠금, 프로세스 종료로만 사라진다. 실제 게이트웨이의 명령 처리 스레드에 세션 id가 묶이는지는 이 판에서 확인하지 않았다.
  - 물음 콜백(`set_unlock_prompt_callback`)은 스레드마다 따로 있다. 명령 스레드는 자기 스레드에 플러그인 물음을 끼우고 같은 스레드에서 `ctx.dispatch_tool`을 부르므로 에이전트 스레드의 콜백과 섞이지 않는다.
- Aside 금고의 열린 상태는 Aside 앱 안에 있다. 명령으로 열든 도구로 열든 같은 Aside를 쓰는 모든 대화와 프로그램이 열린 금고를 본다.

### 11.7 Slack 글

- 링크 메시지의 제목은 "자격증명 입력 요청: 키체인 비밀번호 바꾸기" 또는 "자격증명 입력 요청: 키체인 잠금 해제"다(`notify.KIND_KO`). 대상 줄은 "대상: 키체인 hermes-<프로필>"이고, 프로필 줄은 "프로필: <프로필> (이 대화의 프로필, 바꿀 수 없음)"이다. 저장 위치 줄은 없다.
- 결과 메시지: "변경 완료: 키체인 hermes-<프로필>의 비밀번호를 바꿨습니다", "잠금 해제 완료: 키체인 hermes-<프로필>"(`notify.KEYCHAIN_RESULT_TEXT`). 결과를 모르면 "저장 여부를 확인하지 못했습니다. (<종류> '<이름표>')"다. 그 밖의 끝은 기존 종류와 같다.
- 링크 메시지와 결과 메시지에 비밀번호와 그 길이는 들어가지 않는다.

### 11.8 Bitwarden 열기 `browser_credentials_unlock(target="bitwarden")` (`browser_credentials/vault_tools.py`, `browser_credentials/vault_unlock.py`)

Slack 같은 대화에는 본체가 마스터 비밀번호를 물을 콜백이 없다. 그래서 본체 `browser_vault action=unlock backend=bitwarden`은 그 대화에서 `unlock_unavailable`로 끝난다. 이 도구는 그 물음을 일회용 링크(`bitwarden_unlock` 요청, 2절)로 받는다. 방식은 `browser_credentials_enter_code`(일회용 코드)와 같다.

- 인자: `target`(필수. `browser_credentials_unlock`의 `target`이 `"bitwarden"`이면 이 절, `"aside"`이면 11.9절, `"keychain"`이면 11.5절), `purpose`(선택. 한국어 한 줄 1자에서 200자. 기본은 "Bitwarden 금고를 열어야 합니다", `aside`이면 "Aside 금고를 열어야 합니다"(`vault_unlock.DEFAULT_PURPOSES`). 검사는 `BrowserCredentials.unlock_purpose`와 같은 규칙이다), `aside_vault`(선택. `target: "aside"`일 때만 받는다. 다른 `target`에 넘기면 `failed`/`aside_vault_not_for_target`).
- `vault_tools.tool_unlock`이 `target`을 보고 `keychain`은 11.5절로, `bitwarden`과 `aside`는 `vault_unlock.TARGETS`의 처리 함수로 보낸다. 세 값이 아니면 `failed`/`unknown_target`이고 `note`는 `vault_tools.UNLOCK_UNKNOWN_TARGET_NOTE`다. `vault_unlock.tool_vault_unlock`을 직접 부르는 명령에서 다른 값이면 `failed`/`unknown_target`이고, `purpose`가 규칙에 맞지 않으면 `failed`/`bad_purpose`다. 둘 다 링크를 만들지 않는다.
- `target: "bitwarden"`의 처리 순서:
  1. `bw` 실행 파일을 찾는다. 본체의 Bitwarden 백엔드 객체(`agent.vault_backends.base.enabled_backends()`에서 이름이 `bitwarden`인 것)의 `_bw()`를 쓴다. 객체를 얻지 못하면 같은 규칙(설정 `vault.bitwarden.binary_path`, 없으면 PATH의 `bw`)의 복사본을 쓴다. 없으면 `unavailable`/`bw_not_found`. `bw`는 있지만 본체가 Bitwarden 출처를 켜지 않았으면(`vault.bitwarden.enabled: false`) `unavailable`/`backend_off`이고 `bw`를 부르지 않는다.
  2. 본체 기준으로 이미 열려 있으면(`agent.vault_backends.unlock.is_unlocked("bitwarden")`) 링크 없이 `already_unlocked`.
  3. `bw status --nointeraction`을 돌려 JSON의 `status`(`unauthenticated`, `locked`, `unlocked`)를 읽는다. 자식 환경은 본체 백엔드의 `_env(None)`이다(본체 `_ENV_KEEP`의 변수만 남기고 `NO_COLOR=1`). 객체가 없으면 같은 목록의 복사본 `vault_unlock.BW_ENV_KEEP`을 쓴다. 표준 입력은 `DEVNULL`, 시한은 30초다. 읽지 못하면 `failed`/`bw_status_unreadable`.
  4. `unauthenticated`이면 첫 로그인을 한다(아래 "첫 로그인"). 실패하면 거기서 끝낸다.
  5. 이 스레드의 물음 콜백(`get_unlock_prompt_callback()`)을 기억하고, 플러그인 물음 `BrowserCredentials.unlock_prompt`로 바꿔 끼운다. 같은 스레드에서 `ctx.dispatch_tool("browser_vault", {"action": "unlock", "backend": "bitwarden"}, task_id=...)`를 부른다. `finally`에서 원래 콜백을 되돌린다. 본체 호출이 예외를 내도, 요청을 시작하지 못해도 되돌린다. `ctx.dispatch_tool`은 `tools.registry.registry.dispatch`를 부르고 `pre_tool_call`을 거치지 않으므로(hermes-agent `hermes_cli/plugins_context.py`의 `dispatch_tool`), 이 호출은 아래 가드에 걸리지 않는다.
  6. `unlock_prompt(backend_name, display_name)`은 `bitwarden_unlock` 요청(이름표 "Bitwarden 잠금 해제", 대화의 프로필)을 만들고, 링크를 보내고, 기다린다. `delivered`이면 비밀번호를, 아니면 `""`를 돌려준다. `Outcome.code`는 쓴 뒤 `None`으로 지운다. 요청을 시작하지 못하면 `""`를 돌려주고 로그에는 예외 종류 이름만 남긴다. 본체는 `""`를 받으면 `unlock_cancelled`로 답한다. 비밀번호를 받으면 본체가 `bw unlock --raw --nointeraction --passwordenv HERMES_BW_MASTER`를 돌리고 세션 토큰을 자기 메모리에 둔다. 플러그인은 토큰을 보지 않는다.
  7. 본체의 답을 아래 결과로 옮긴다. 본체의 `error` 글은 결과에 옮기지 않는다.
- 한 링크는 한 번의 시도다. 비밀번호가 틀리면 도구는 `unlock_failed`로 끝난다. 에이전트가 사용자에게 알리고 도구를 다시 불러야 새 링크가 나간다.
- 본체는 마지막으로 쓴 뒤 30분(`agent/vault_backends/unlock.py`의 `_IDLE_TTL_S`)이 지나면 토큰을 버린다. 그 뒤에는 `browser_vault`가 다시 잠겼다고 답하고, 에이전트는 이 도구를 다시 부른다.

**첫 로그인.** `bw status`가 `unauthenticated`이면 개인 API 키로 한 번 로그인한다. 새 화면 칸은 없다. 두 값은 기존 `api_key` 종류로 미리 받아 둔다.

| 값 | 요청할 때의 `env_var` | `keychain_item` | 키체인 service, account |
|---|---|---|---|
| client_id | `BW_CLIENTID` | `bitwarden-client-id` | `hermes-secure-input.bitwarden-client-id`, `hermes-secure-input` |
| client_secret | `BW_CLIENTSECRET` | `bitwarden-client-secret` | `hermes-secure-input.bitwarden-client-secret`, `hermes-secure-input` |

- 키체인은 이 대화의 프로필 키체인 파일 `hermes-<프로필>`(8.4절)이다. 다른 프로필의 키체인은 읽지 않는다.
- 먼저 `BrowserCredentials.unlock_inspect()`(11.5절 1번에서 4번과 같은 점검)로 파일을 본다. 비밀번호가 처음 비밀번호이면 이 점검이 잠긴 파일을 스스로 연다. 비밀번호가 바뀌었고 잠겨 있으면 `keychain_locked`로 끝낸다. 파일이 없으면 두 값이 모두 없는 것으로 본다. 그 밖의 점검 실패는 `failed`/`keychain_unreadable`이다.
- 읽기: `/usr/bin/security find-generic-password -s <service> -a hermes-secure-input -w <키체인 파일 경로>`. 값은 표준 출력으로만 오고 인자에는 없다. 끝 코드 44는 항목 없음이다. 그 밖의 실패와 시한(5초, `keychain_file._run`)은 `failed`/`keychain_unreadable`이다. `security`의 경로는 `vault_unlock.SECURITY_PATH`이고 시험에서 바꿔 끼운다.
- 둘 가운데 하나라도 없으면 `needs_api_key`이고 링크를 만들지 않는다. `missing`에는 없는 것만 `{"env_var", "keychain_item"}`로 들어간다. 에이전트는 값마다 `browser_credentials_request`를 `kind="api_key"`, `env_var`, `keychain_item`, `stores=[{"store": "keychain", "reason": "Bitwarden CLI 첫 로그인에 씁니다"}]`로 부른다. 이 `stores`이면 키체인만 미리 켜지고 `.env` 줄은 꺼진 채로 요청이 만들어진다(`tests/test_vault_unlock_bitwarden.py`).
- 로그인: `bw login --apikey --nointeraction`. 두 값은 자식 환경 변수 `BW_CLIENTID`, `BW_CLIENTSECRET`으로만 넘긴다. `os.environ`에는 넣지 않고, 쓴 뒤 자식 환경 사전과 값 사전을 비운다. 시한은 60초다. 실패하면 `login_failed`/`bw_login_failed`이고, `bw`의 표준 오류는 결과와 로그에 옮기지 않는다. 로그에는 끝 코드만 남긴다.
- 플러그인은 서버 주소를 정하지 않는다(`bw config server`를 돌리지 않는다).

**결과** (JSON. 비밀번호, API 키 값, 세션 토큰, `bw`나 본체의 오류 글은 없다):

```json
{"success": true, "target": "bitwarden", "status": "unlocked", "reason": null,
 "note": "...", "browser_credentials": {"request_id": "<id 또는 null>"}}
```

`missing`은 `needs_api_key`일 때만 `note` 앞에 있다. `success`는 `unlocked`와 `already_unlocked`에서만 참이다. `browser_credentials.request_id`는 링크를 만들었으면 그 요청의 id이고, 만들지 않았으면 `null`이다.

| `status` | 뜻 | `reason` |
|---|---|---|
| `unlocked` | 이번에 열었다. | `null` |
| `already_unlocked` | 이미 열려 있었다. 링크를 만들지 않았다. | `null` |
| `needs_api_key` | 로그인이 안 됐고 API 키 항목이 없다. 링크를 만들지 않았다. | `null` |
| `keychain_locked` | API 키를 읽을 프로필 키체인이 잠겨 있고 비밀번호가 바뀌었다. | `null` |
| `login_failed` | `bw login --apikey`가 실패했다. | `bw_login_failed` |
| `declined` | 사용자가 거절했거나, 링크가 만료됐거나, 요청을 만들지 못했다(본체 `unlock_cancelled`). | 요청의 끝: `expired`, `cancelled`(사람의 거절과 Hermes 쪽 취소), `start_failed`, `failed`(제출 5회 실패 등) |
| `unlock_failed` | 본체 `unlock_failed`. | 실패 뒤 다시 물은 `bw status`의 `status`가 `unauthenticated`이면 `not_logged_in`, 아니면 `bw_rejected`. 본체 `error`의 글은 읽지 않는다 |
| `unavailable` | 이 대화나 이 장비에서는 열 수 없다. | `bw_not_found`, `backend_off`(본체가 Bitwarden 출처를 껐거나 "No unlockable vault backend"), `no_prompt_here`(본체 `unlock_unavailable`: cron처럼 사람이 답할 수 없는 대화) |
| `failed` | 그 밖. | `bw_status_unreadable`, `keychain_unreadable`, `unreadable_result`(본체 답을 읽지 못함, 본체 호출이 예외를 냄), `bad_purpose`, `unknown_target`, `aside_vault_not_for_target`, `config_error`, `store_disabled`(11.14절) |

`note`의 문장은 13절에 있다. 만료(`declined`/`expired`)의 `note`는 `plugin.expired_note`(그 요청의 시한으로 만든 문장) 뒤에 13절의 "다시 필요하면 ..." 문장을 붙인 것이다. 거절은 `plugin.REJECTED_NOTE`, Hermes 쪽 취소는 `plugin.CANCELLED_NOTE`다.

**감사 로그.** 도구가 끝나면 세션 프로필의 감사 로그에 `vault_unlock` 줄 하나를 쓴다(12절). `unknown_target`만 쓰지 않는다. 링크 요청의 줄(`created`부터 `delivered`까지)은 그 요청이 따로 쓰고, 금고가 열렸는지는 이 줄의 `result`가 말한다.

**가드.** `pre_tool_call`은 `browser_vault`의 `action == "unlock"`이고 `backend == "bitwarden"`인 호출을 막고 13절의 `plugin.BLOCK_UNLOCK_MESSAGE`로 답한다. 설정 `intercept_core_unlock`(1.4절)이 `false`이면 막지 않는다. `backend`가 `onepassword`이거나 없으면 막지 않는다.

**Slack 글.** 링크 메시지의 제목은 "자격증명 입력 요청: Bitwarden 잠금 해제"다(`notify.KIND_KO`). 대상 줄과 프로필 줄 대신 저장 줄 `notify.BITWARDEN_STORE_LINE`이 있다. 결과 메시지는 `delivered`이면 `notify.BITWARDEN_DELIVERED_TEXT`, 실패이면 `notify.BITWARDEN_FAILED_TEXT` 뒤에 ` (<종류> '<이름표>', 사유 <낱말>)`이다. 만료, 거절, 취소는 다른 종류와 같은 문장 규칙이다. 잠금 해제 성공 여부는 Slack 결과 메시지가 아니라 도구 결과로 에이전트가 알린다.

**도구 설명문**(`vault_tools.UNLOCK_DESCRIPTION`)은 Bitwarden에 대해 다음을 말한다: `browser_vault`나 `browser_credentials_request`가 Bitwarden이 잠겼다고 하면 `target` `"bitwarden"`으로 부른다. 비밀번호가 필요하면 사용자는 일회용 페이지에 넣고, 채팅으로 묻지 않으며, 비밀번호는 저장되지 않는다. 한 링크는 한 번의 시도다. 마지막으로 쓴 뒤 30분이 지나면 다시 잠긴다. 결과에는 비밀번호, 값, 세션 토큰이 없다. `browser_credentials_request`의 설명문 끝에도 잠긴 Bitwarden은 이 도구로 연다는 문장이 있다. `plugin.yaml`의 `provides_tools`에 `browser_credentials_unlock`이 있다.

### 11.9 Aside 금고 열기 `browser_credentials_unlock(target="aside")` (`browser_credentials/vault_unlock.py`, `browser_credentials/aside.py`)

Aside는 브라우저이고, 그 안에 비밀번호 금고(Aside Vault)가 있다. 금고가 잠기면 Aside 브라우저 자동화가 저장된 로그인을 자동 입력하지 못한다. 이 도구는 일반 DOM 비밀번호 모드로 잠긴 Aside 금고를 먼저 키체인에 든 Aside 비밀번호(1.4절 `aside_password_keychain_item`)로 열고, 그 값이 없거나 틀리면 일회용 링크(`aside_unlock` 요청, 2절)로 Aside 비밀번호를 받아 연다. macOS 인증 모드(`native_auth_required`)는 금고 비밀번호 모드가 아니며, 이 플러그인은 OS 비밀번호를 수집·입력하지 않는다.

**Aside 공용 모듈 `browser_credentials/aside.py`.** 다음 판의 "Aside 금고에 로그인 저장" 저장 위치가 같은 모듈을 쓴다.

- 실행 파일: 환경 변수 `BROWSER_CREDENTIALS_ASIDE_BIN`(값이 있으면 그 경로. 실행 파일이 없으면 없는 것으로 본다), 없으면 `PATH`의 `aside`. 시험이 바꿔 끼우는 세 폴더도 환경 변수로 둔다: `BROWSER_CREDENTIALS_ASIDE_HOME`(기본 `~/.aside`), `BROWSER_CREDENTIALS_ASIDE_CACHE_DIR`(기본 `~/Library/Caches/Aside`), `BROWSER_CREDENTIALS_ASIDE_SUPPORT_DIR`(기본 `~/Library/Application Support/Aside`).
- 앱이 떠 있는지(`aside.app_running`): 앱 계정마다 `aside --account uN host profiles --json`을 부르고(시한 15초), 프로필 하나라도 `connected`가 참이면 떠 있다. 금고 화면은 열지 않는다. 플러그인은 Aside 앱을 띄우지 않는다.
- 금고 계정 목록(`aside.list_vaults`, 화면 없음):
  - `<Aside 홈>/accounts.json`의 `profileAccountBindings[<브라우저 프로필 UUID>]`에서 앱 계정 번호 `accountId`(N, CLI `--account uN`)와 `profilePath`(폴더 이름 `Default`, `Profile 1` 등)를 읽는다.
  - `<Aside 홈>/password-manager/accounts.json`의 `connections[]`에서 `profileId`(앱 계정 id `app-account:N`. 브라우저 프로필 id가 아니다)와 `pwmAccountId`(금고 계정)를 읽는다. `accounts[]`에서 `syncEnabled`, `email`, `name`을 읽는다.
  - 프로필 이름은 `aside --account uN host profiles --json`의 `label`이다. 이 명령은 앱 계정마다 프로필 하나만 보여 준다. 답이 없으면 폴더 이름을 쓴다.
  - 금고 계정마다 한 항목(`aside.Vault`)이다: `id`(2절의 금고 식별자), `profiles`(연결된 프로필 이름들), `account`(이메일, 없으면 이름), `cli_account`(연결된 앱 계정 가운데 가장 작은 번호의 `uN`. 문장은 이 계정으로 돌린다), `profile_paths`(폴더 이름들), `sync`. 같은 금고 계정에 연결된 프로필은 한 항목으로 묶는다. 금고가 연결되지 않은 프로필은 빠진다. 두 파일 가운데 하나라도 없거나 읽지 못하면 빈 목록이다.
  - 실제 `pwmAccountId`, 앱 계정 id, 프로필 UUID는 이 모듈 밖으로 나가지 않는다. 도구 결과, Slack 글, 로그, 감사 로그에는 `id`와 `profiles`만(`Vault.public()`), 입력 페이지의 여는 응답에는 `account`와 `sync`까지(`Vault.choice()`) 나간다.
- 금고 화면 문장(`aside.build_statement`, `aside.run_statement`):
  - CLI에는 금고 명령이 없다. `aside --account uN repl`을 띄우고, 한 줄 문장과 줄바꿈만 표준 입력으로 넘기고 EOF로 닫는다. `exit` 같은 종료 표현식은 보내지 않는다(현재 Aside는 이를 JavaScript로 실행해 `ReferenceError`와 종료 코드 1을 반환한다). 파이프로 띄운 `repl`은 표준 입력이 닫히기 전에는 문장을 돌리지 않는다. 값(비밀번호)은 그 줄에만 있고 인자와 환경 변수에는 넣지 않는다.
  - 문장의 머리는 `/*hsi:{"op": "<동작>"}*/`다(가짜 `aside`가 읽는다). 값은 `const __v = <JSON 문자열>;`에만 있고, 오류 글은 출력하기 전에 값 문자열을 `<v>`로 바꾼다.
  - 문장은 먼저 새 탭(`about:blank`)에서 금고 화면 주소(`aside.POPUP_URL`)의 남은 탭을 모두 닫고(`Target.closeTarget`, `M_CLOSED:<수>`), 그 탭에서 금고 화면을 연다. 자기가 연 탭은 `try { ... } finally { 탭 닫기 }`로 닫는다.
  - 출력에서는 `M_<키>:<낱말>` 줄만 읽는다. 낱말은 `[a-z0-9_]{1,40}`일 때만 그대로 받고, `M_ERR`은 글을 버리고 있다는 사실만 받는다. 그 밖의 출력은 버린다.
  - `native_auth_required`는 별도의 구조적 확장 모드다. 현재 React root/ancestor의 커밋된 트리에서 `state.kind=keyless`, `state.locked=true`, `standalone=false`, 함수형 `onUnlocked`를 읽어 positive mode 증거를 먼저 찾는다. DOM 2,000개·root별 Fiber 2,000개·ancestor 128단계로 제한하며 hooks·계정·비밀번호·번역 문구는 읽지 않는다. 이 증거가 있으면 버튼 slot/Fiber/구조가 잘못되거나 password/search와 충돌할 때 반드시 `unknown`으로 끝내고 일반 `locked`/`unlocked`로 내려가지 않는다. 정상 native 판정에는 정확한 인증 경로, 보이는 단일 버튼과 연결된 현재 mode 컨테이너, 입력/form 부재와 기존 busy/error/dialog 거부 조건이 모두 필요하다. 비활성 버튼은 inline spinner와 함께일 때만 native pending으로 인정한다. 이는 OS 창의 존재·신원·입력 가능성이나 인증 성공의 증거가 아니다. `unlock`의 주입 직전 재확인에서도 native 상태를 보존하고 fill/Enter를 하지 않는다.
  - 동작: `state`는 고정 확장 주소의 `popup.html#/popup/vault`(보호 경로)를 열고, 최종 문서의 프로토콜·확장 id·경로를 확인한다. 준비된 문서에서 `#/popup/authentication`이며 보이는 활성 비밀번호 칸과 연결된 form이 각각 하나면 `locked`, `#/popup/vault`이고 비밀번호 칸이 없으며, 실제 렌더된 금고 전용 검색 구조(`[data-slot="input-group"] input[data-slot="input-group-control"][aria-label]`)가 정확히 하나 있고 그 칸과 가장 가까운 input-group이 보이며 칸이 활성·편집 가능하고 DOM type이 `text`이면 `unlocked`다. aria-label의 존재만 확인하고 번역된 값이나 placeholder는 비교하지 않는다. 보호 경로와 비밀번호 부재·비어 있지 않은 React root만으로는 인증된 화면을 입증하지 못하며, 검색 구조가 없거나 숨김·비활성·읽기 전용·중복이면 `unknown`이다. 설정 경로, positive native 증거 없는 비밀번호 없는 인증, 숨긴 칸, 여러 칸, 로딩·오류·충돌은 `unknown`이다. 기존 `Unlock password`, `Enter account password`, `Search items` 문자열은 상태 판별에 쓰지 않는다(저장·검색·편집 선택자의 번역은 이 변경 범위가 아니다). 200ms 간격으로 최대 21회(대기 합계 4초) 확인해 알려진 상태가 3회 연속 같을 때만 받는다. `unlock`은 잠겨 있을 때 모든 칸에 `autocomplete=off`를 단 뒤 문서와 form을 다시 확인하고 `input[type=password]`에 값을 한 번 넣어 Enter를 누른다. 6초 뒤 탭을 닫고 새 보호 경로에서 같은 판별을 다시 실행하며, 여전히 잠겨 있으면 성공으로 보지 않는다. CLI 오류·시한 초과·중복 상태·완료 표시 누락도 `unknown`이다.
  - 문장 한 개의 시한은 45초(`aside.STATEMENT_TIMEOUT_S`)다. 넘기면 CLI를 끝낸다. Aside 안에서는 문장이 끝까지 돌 수 있다. 그때 상태는 `unknown`이다.
- 캐시 정리(`aside.clean_cache`): 금고 화면을 연 모든 동작(상태 확인 포함) 뒤에 반드시 돈다. 문장이 예외로 끝나거나 시한을 넘겨도 돈다.
  - 대상 폴더는 그 금고 계정에 연결된 프로필의 `<캐시 폴더>/<profilePath>/Cache/Cache_Data/`다.
  - 동작을 시작한 시각 이후에 바뀐 파일(수정 시각 >= 시작 시각) 가운데, 파일 앞 4,096바이트의 캐시 키 주소가 `http://127.0.0.1[:포트]/trpc/passwordManager.`로 시작하는 파일을 지운다. 동작이 값을 넘겼으면 같은 범위에서 그 값(원문, 퍼센트 인코딩 대문자와 소문자, `quote_plus`, UTF-16LE)이 든 파일도 지운다. 수정 시각이 시작보다 이른 파일은 건드리지 않는다. 다른 프로필의 캐시 폴더도 건드리지 않는다.
  - 순서: 지우기, `aside.CACHE_SETTLE_S`(1초) 기다리기, 한 번 더 지우기, 남은 것 세기. 금고 확장의 service worker가 캐시를 늦게 쓸 수 있기 때문이다. 결과는 `{"cache_cleaned": <남은 것이 0인가>, "removed": <지운 수>}`뿐이다. 파일 이름과 내용은 로그에 넣지 않는다. 로그 줄: `browser-credentials: Aside <동작> of vault <id>: <상태> (cache_cleaned <참/거짓>, removed <수>)`.
- 한 번에 하나: 금고 화면 동작은 파일 잠금 `<hermes_root>/secure-input/aside.lock`(0600, `fcntl.flock`)으로 한 번에 하나만 돈다. 모든 프로필이 같은 기본 홈의 파일을 쓴다. 30초(`aside.LOCK_WAIT_S`) 안에 잠금을 얻지 못하면 `aside.AsideBusy`이고 도구는 `unavailable`/`busy`로 끝난다. 사람의 입력을 기다리는 동안에는 잠금을 쥐지 않는다.
- `aside.ensure_unlocked(vault, lock_path=..., keychain_value=...)`: 링크와 관계없는 "상태 확인, 일반 비밀번호 모드로 잠겨 있으면 키체인 값으로 1회 열기"다. `unlocked`, `locked`, `native_auth_required`, `unknown` 가운데 하나를 돌려준다. native면 키체인 값을 읽지 않고 그대로 반환한다. 다음 판의 저장 직전 자동 열기가 그대로 부른다.

**처리 순서** (`vault_unlock.unlock_aside`):

1. `aside` 실행 파일이 없으면 `unavailable`/`aside_not_found`. `aside_vault`가 8자리 16진수가 아니면 `failed`/`unknown_vault`. Aside 앱이 떠 있지 않으면 `unavailable`/`aside_not_running`. 금고가 연결된 프로필이 없으면 `unavailable`/`no_vault_account`. `aside_vault`가 목록에 없으면 `failed`/`unknown_vault`. 여기까지는 금고 화면을 열지 않는다.
2. 대상 금고 계정(`aside_vault`가 있으면 그 하나, 없으면 전부)마다 금고 화면으로 잠김을 확인하고 캐시를 정리한다. 하나라도 `native_auth_required`면 어떤 키체인 비밀번호도 읽거나 입력 링크도 만들기 전에 `unavailable`/`native_input_unsupported`로 끝낸다. native가 없고 잠긴 계정도 없으며 모두 열려 있으면 링크 없이 `already_unlocked`. 잠긴 계정이 없는데 `unknown`이 있으면 `failed`/`aside_state_unknown`.
3. 일반 `locked` 계정마다 1.4절의 키체인 항목이 있으면 그 값으로 1회 열기를 시도하고 다시 확인한다. 주입 직전이나 제출 후 native로 바뀌면 `unavailable`/`native_input_unsupported`로 즉시 끝내며 다음 금고 비밀번호를 읽거나 링크를 만들지 않는다. 그 뒤 모두 열렸으면 `unlocked`, `via: "keychain"`.
4. 아직 일반 `locked` 계정이 있으면 `aside_unlock` 요청(`choices`는 아직 잠긴 계정들, 이름표 "Aside 금고 잠금 해제")을 만들어 링크를 보내고 기다린다(`BrowserCredentials.aside_unlock_prompt`). 받은 금고 비밀번호로 사람이 고른 계정(`Outcome.meta["aside_vault"]`)에 1회 열기를 시도하고 다시 확인한다. 열렸으면 `unlocked`, `via: "link"`. native로 바뀌면 `unavailable`/`native_input_unsupported`이며 기존 `request_id`와 `via: "link"`를 결과·감사 줄에 보존한다(다른 금고가 앞서 키체인으로 열렸어도 같다). 새 OS 비밀번호 요청은 만들지 않는다.
5. 링크로 받은 값이 틀려 여전히 잠겨 있으면 `unlock_failed`/`aside_rejected`. 한 번 부를 때 계정마다 키체인 값 1회, 링크 값 1회만 시도한다. 상태를 읽지 못하면 `failed`/`aside_state_unknown`.
6. 사용자가 거절했거나 링크가 만료됐거나 요청을 만들지 못했으면 `declined`와 Bitwarden과 같은 `reason`(`expired`, `cancelled`, `start_failed`, `failed`)이다.

- 받은 비밀번호와 키체인에서 읽은 값은 저장하지 않고, 쓴 뒤 변수를 지운다. 링크로 받은 값을 키체인에 쓰지 않는다.
- 감사 로그: 도구가 끝나면(키체인 값으로 열었든, 링크로 열었든, 이미 열려 있었든, 실패했든) 세션 프로필의 감사 로그에 `vault_unlock` 줄 하나를 쓴다(12절). 키체인 값으로만 열어 링크가 없던 때도 이 줄이 남는다. Hermes 로그의 `browser-credentials: Aside <동작> of vault <id>` 줄은 그대로 남는다.

**결과** (JSON. 비밀번호, 금고 계정 이메일, 실제 id는 없다):

```json
{"success": true, "target": "aside", "status": "unlocked", "reason": null, "via": "link",
 "vaults": [{"id": "1a2b3c4d", "profiles": ["example-profile"], "state": "unlocked"}],
 "note": "...", "browser_credentials": {"request_id": "<id 또는 null>"}}
```

- `via`는 `"keychain"`(앞서 키체인 값으로 열린 금고가 있다), `"link"`(링크 값을 사용한 시도 뒤의 결과), `null`(그 출처가 아직 없다)이다. 성공 증명이 아니며 금고별 상태와 `success`를 함께 본다. 링크 사용 후 native 결과는 `request_id`를 보존하고 `via: "link"`를 쓴다. `target: "aside"`의 모든 결과에 `via`와 `vaults`가 있다.
- `vaults`는 확인한 금고 계정마다 `{"id", "profiles", "state"}`이고 `state`는 `unlocked`, `locked`, `native_auth_required`, `unknown`이다. 1번에서 끝나면 빈 목록이다.

| `status` | 뜻 | `reason` |
|---|---|---|
| `unlocked` | 이번에 열었다. | `null` |
| `already_unlocked` | 이미 열려 있었다. 링크를 만들지 않았다. | `null` |
| `declined` | 사용자가 거절했거나, 링크가 만료됐거나, 요청을 만들지 못했다. | `expired`, `cancelled`, `start_failed`, `failed` |
| `unlock_failed` | 링크로 받은 비밀번호를 Aside가 받아들이지 않았다. | `aside_rejected` |
| `unavailable` | 지금 열 수 없거나 검증된 native 입력 소비자가 없다(플랫폼 자체의 불가능 판정이 아니다). | `aside_not_found`, `aside_not_running`, `no_vault_account`, `busy`, `native_input_unsupported` |
| `failed` | 그 밖. | `unknown_vault`, `aside_state_unknown`, `bad_purpose`, `config_error`, `store_disabled`(11.14절) |

`note`의 문장은 13절에 있다. 열린 뒤의 `note`에는 "Aside 금고가 스스로 다시 잠기는 시간은 Aside 설정을 따릅니다."가 들어간다. 이 플러그인이 정하는 값이 아니다.

**Slack 글.** 링크 메시지의 제목은 "자격증명 입력 요청: Aside 금고 잠금 해제"다(`notify.KIND_KO`). 대상 줄과 프로필 줄 대신 저장 줄 `notify.ASIDE_STORE_LINE`이 있다. 결과 메시지는 `delivered`이면 `notify.ASIDE_DELIVERED_TEXT`, 실패이면 `notify.BITWARDEN_FAILED_TEXT` 뒤에 ` (<종류> '<이름표>', 사유 <낱말>)`이다. 만료, 거절, 취소는 다른 종류와 같은 문장 규칙이다. Slack 글에는 금고 계정 이메일이 들어가지 않는다(`LinkCard`에 `aside` 칸이 없다).

**도구 설명문(Aside)**은 다음을 말한다: Aside 브라우저 자동화가 금고가 잠겨 자동 입력을 못 하면 이 도구를 `target="aside"`로 부른다. 키체인 항목을 먼저 쓰고 그다음 링크 하나를 보낸다. `aside_vault`로 금고 하나만 고를 수 있다. 결과에는 `via`와 금고마다의 상태가 있고 비밀번호는 없다. 채팅으로 Aside 비밀번호를 묻지 않는다.

### 11.10 목록 조회 `browser_credentials_inventory`, 명령 `/browser-credentials list` (`browser_credentials/inventory.py`)

저장된 자격증명이 저장소마다 몇 개이고 어느 사이트, 어느 변수, 어느 키체인 항목에 대한 것인지 값 없이 보여 준다. 입구는 도구 `browser_credentials_inventory`와 명령 `/browser-credentials list [--store <이름>]... [--site <호스트>]`(Slack에서는 `!browser-credentials list`) 둘이다. 둘은 같은 자료(`inventory.build`)에서 만든다. 새 웹 화면은 없다. 값을 꺼내는 호출(Hermes 백엔드의 `resolve_password`, `security find-generic-password -w`, `dump-keychain -d`, Aside 금고의 `encrypted_data`)은 이 모듈에 없다. 로그인 칸에 아이디를 쳐야 하면 이 도구가 아니라 Hermes `browser_vault action=list`를 쓴다.

- 인자: `stores`(문자열 배열, 생략하거나 빈 배열이면 전부)와 `site`뿐이다. `stores`가 받는 값은 `hermes_vault`, `env`, `keychain`(키체인 두 줄을 함께), `aside_vault`, 켜진 Hermes 로그인 백엔드 이름(예: `bitwarden`)이다. `site`는 호스트 이름이나 `https://` 주소이고, 호스트가 같거나 그 하위 도메인인 항목만 남는다. 대소문자와 끝의 점은 무시한다. `https://` 주소이면 경로와 포트도 무시한다(`https://example.com/login`은 `example.com`). `https://`가 없는 호스트 이름에 경로를 붙이면(`example.com/login`) 맞지 않는 값이라 아래의 `inventory.ARGS_NOTE`로 끝난다(`inventory.parse_site`). 프로필 인자는 없다. 모르는 인자 이름이나 값이면 `success: false`와 `inventory.ARGS_NOTE`를 돌려주고 아무 저장소도 읽지 않는다.
- 결과 최상위 칸: `success`, `profile`(이 대화의 프로필), `filters`(`stores`, `site`), `stores`(저장소 줄 목록), `other_profiles`, `totals`(`counted`, `uncounted_stores`), `note`, `usage`(11.12절. 인자가 틀린 결과에서는 `null`), `sessions`(남은 세션, 11.15절). 저장소 줄은 `store`, `status`, `reason`, `count`, `items`와 저장소에 따라 `name`(키체인), `locked`(키체인 두 줄의 잠김 참고 칸, `true`/`false`/`null`), `tmp_left`(키체인 임시 항목 수), `other_items_count`(기본 키체인), `vault`(Aside 금고 식별자 8자), `profiles`, `identifier_visible`(Aside, 언제나 거짓)이다.
- `status`는 `ok`, `locked`, `not_set_up`, `unavailable` 넷이다. `reason`은 10절의 낱말이다(`keychain_locked`, `keychain_unavailable`, `vault_locked`, `aside_not_found`, `no_vault_account`, `aside_vault_disabled`, `store_timeout`, `internal_error`). 건수를 모르면 `count`는 `null`이다. 없는 프로필 키체인 파일은 `not_set_up`과 `count: 0`이다. Aside 금고의 `not_set_up` 줄(`aside_not_found`, `no_vault_account`, 설정 `aside_vault_enabled`가 `false`인 `aside_vault_disabled`)도 모두 `count: 0`이고 `uncounted_stores`에 들어가지 않는다. 사용자가 꺼 둔 저장소는 건수를 모르는 저장소가 아니기 때문이다.
- 항목 칸 허용 목록: `site`, `identifier`, `identifier_type`, `has_otp`, `env_var`, `saved_by_plugin`, `service`, `account`, `listed`, `saved_at`, `last_used`, `uses_30d`, `usable`
- `last_used`와 `uses_30d`는 로그인 항목(Hermes vault와 Hermes 로그인 백엔드의 줄)에만 있고, 결과 최상위의 `usage`(`refused_30d`, `refused_by_reason`, `since`, `since_within_30d`)와 함께 11.12절이 채운다. `refused_by_reason`은 `{까닭 낱말: 건수}`이고 `public`이 영문 소문자 낱말 키와 양의 정수 값만 남긴다.
- `usable`은 명령 `/browser-credentials list`의 글에만 있다(11.13절 `scope.annotate_inventory`). 에이전트용 목록 도구의 결과에는 넣지 않는다.
- 모든 결과(도구 결과, 명령 글, 로그 줄)는 `inventory.public` 하나를 지나서만 나간다. `public`은 허용 목록 밖 칸을 버리고, 허용된 칸의 값이 dict나 list이면 `null`로 바꾸고, `identifier`를 가리고, `account`가 플러그인 고정값 `hermes-secure-input`이 아니면 가린다. `site`가 `https://user:pass@host` 꼴이면 `user:pass@`를 떼어 낸다(`inventory._site_without_user`. Hermes 본체 백엔드는 이미 떼지만 외부 백엔드 플러그인은 그러지 않을 수 있다). 그 밖의 `site`는 가리지 않는다. Hermes 백엔드의 `label`과 항목 id(`handle`)는 넣지 않는다.
- 아이디 가리기(`inventory.mask_identifier`): 앞 두 글자와 `***`(별은 길이와 상관없이 3개)다. 이메일이면 `@` 앞부분에만 적용한다(`le***@gmail.com`). 가릴 부분이 두 글자 이하이면 `***`(이메일이면 `***@도메인`)만 쓴다. `@`로 시작하는 아이디(`@` 앞이 비어 있음)는 이메일로 보지 않고 첫 규칙을 따른다(`@handle`은 `@h***`). 전화번호도 같다.
- 저장소별 읽는 법:
  - `hermes_vault`와 다른 Hermes 로그인 백엔드: 플러그인 프로세스 안에서 `agent.vault_backends.enabled_backends()`를 부른다. `needs_unlock`이고 `is_unlocked()`가 거짓이면 `locked`/`vault_locked`이고 `list_items()`도 부르지 않는다. 열린 백엔드는 `list_items()`의 값 없는 메타데이터에서 `kind`가 `login`인 항목만 센다(`site`는 `origin`, `saved_at`은 `created_at`). 예외는 `unavailable`/`internal_error`이고 예외 글은 버린다. `list_items()`가 본체 안에서 하는 일은 본체 `browser_vault action=list`와 같다. 그래서 열린 Bitwarden을 조회하면 본체가 그 세션의 유휴 시한을 다시 세고, `browser.use_real_profile`을 켠 설치에서는 `browser` 백엔드가 목록을 읽으려고 브라우저를 띄울 수 있다.
  - `env`: 이 프로필 `.env`에서 이름과 값이 비었는지만 본다. 줄은 바로 버린다. 세는 이름은 Hermes의 비밀 변수 판정(`PLATFORM_SECRET_ENV_SUFFIXES`, `OPTIONAL_ENV_VARS`의 password 표시)에 맞는 이름과 이 플러그인이 저장한 이름(`placements.json`, `saved_by_plugin: true`)이다. 줄 단위로만 보므로 따옴표 안에 줄바꿈이 든 여러 줄 값 안에 `이름_KEY=값` 꼴의 줄이 있으면 그 이름이 변수 이름으로 나온다. 그 값은 나오지 않는다.
  - `keychain_file`(이 프로필의 키체인 파일): 열지 않는다. 처음 비밀번호인 파일도 스스로 열지 않고, `keychain-state.json`도 읽거나 쓰지 않는다. 파일이 없으면 `not_set_up`과 `count: 0`이다. 파일이 있으면 잠김 여부와 상관없이 `security dump-keychain <파일>`(속성만, `-d`와 `-r` 없음)로 항목 이름을 읽고 센다. 잠긴 키체인도 확인 창 없이 종료 코드 0과 항목 속성을 낸다(macOS 26.6.2에서 `/tmp`의 시험용 키체인에 항목 2개를 넣고 잠가 잼). `locked`(`true`, `false`, `null`)는 8.4절의 잠김 판별(`SecKeychainGetStatus`)로 얻은 참고 칸일 뿐이고, 무엇을 읽을지 정하지 않는다. 잠긴 키체인 줄도 `status: "ok"`이고 건수가 있다. dump가 실패하거나 시한을 넘기면 `unavailable`/`keychain_unavailable`이다. 키체인 항목에는 service와 account 이름만 있고 사이트 주소나 로그인 아이디는 없다(이 플러그인 항목의 account는 고정값 `hermes-secure-input`).
  - `keychain_default`(로그인 키체인): 열지 않는다. 이 프로필 키체인 파일처럼 잠김 여부와 상관없이 `dump-keychain`으로 읽고, `locked`는 참고 칸이다. 사이트 주소나 로그인 아이디가 없는 것도 같다. 이 플러그인의 항목(`hermes-secure-input.`)과 허용 목록 항목만 이름이 보이고, 다른 프로그램의 항목은 `other_items_count`로만 센다(합계에 넣지 않음). 세는 것은 비밀번호 항목(`dump-keychain`의 `class: "genp"`와 `class: "inet"`)뿐이고, 키와 인증서 레코드(`class: 0x0000000F`처럼 숫자인 것)는 세지 않는다(`inventory.PASSWORD_CLASSES`).
  - `aside_vault`: 금고 계정마다 한 줄이다. 금고 계정 목록은 `aside.list_vaults`(11.9절)가 만든다. 이 함수는 Aside 홈의 `accounts.json` 두 개(앱 계정과 금고 계정의 연결)를 읽고, 프로필 이름을 얻으려고 금고가 연결된 앱 계정마다 `aside --account uN host profiles --json`을 한 번씩 실행한다(시한 15초). 이 명령은 브라우저 프로필의 이름(`label`)과 연결 여부만 돌려주고 금고 화면을 열지 않는다. 코드는 이 명령의 답에서 `label`과 `connected`만 읽는다(`aside.host_profiles`). 통합 시험의 실제 조회에서도 조회가 띄운 `aside` 프로세스는 이 명령 2개뿐이었고, Aside 캐시 폴더에 더해지거나 지워진 파일은 없었다. 건수와 사이트는 금고 계정마다 `vault.encrypted.db`를 읽기 전용으로 연다(`inventory.aside_index`). 곁에 `-wal` 파일이 있으면(Aside 앱이 색인을 열어 둠) `mode=ro`로 열어 체크포인트 전의 쓰기까지 읽는다. 곁 파일이 이미 있으므로 새로 생기는 파일은 없다. `-wal` 파일이 없으면(앱이 꺼져 모든 내용이 본 파일에 있음) `immutable=1`로 연다. 읽는 줄은 같고, `mode=ro`와 달리 빈 `-wal`과 `-shm` 파일을 금고 폴더에 만들어 남기지 않는다. 확인과 열기 사이에 앱이 켜져 색인에 쓰면 그 조회는 방금 쓴 항목을 빼고 세거나 `unavailable`/`internal_error`가 될 수 있다. 어느 쪽으로 열든 `items`의 id와 `state`, `url_index.domain`만 읽는다. `state` 칸이 있으면 `active`만 센다. `category` 칸은 측정에서 값이 하나뿐이었으므로 거르지 않고, 활성 항목을 분류와 상관없이 모두 센다. 아이디는 암호화되어 있어 `identifier_visible`은 거짓이다. 금고 화면, `aside repl`, 잠금 해제는 쓰지 않는다.
- 다른 프로필(`other_profiles`): 건수만이다. Hermes vault는 그 프로필 폴더로 저장 프로세스를 `phase: "count"`로 띄워 센다(8절, 이 프로세스가 다른 프로필의 금고 키를 읽지 않는다). `.env`는 이름 수만, 키체인 파일은 있는지(`exists`)만 보고 `count`는 `null`이다. 다른 프로필의 키체인 파일은 열거나, 잠김을 묻거나, 읽지 않는다(8.5절). `site`를 주면 `other_profiles`와 사이트가 없는 저장소(`env`, 키체인 두 줄)는 빠진다.
- 시한: 저장소마다 스레드 하나이고 `STORE_TIMEOUT_S` = 20초 안에 답하지 않으면 그 줄은 `unavailable`/`store_timeout`이다. 다른 프로필 전체는 `TOTAL_TIMEOUT_S` = 30초 안에 끝나야 하고 저장 프로세스는 한 번에 `OTHER_PROFILE_WORKERS` = 2개까지 띄운다. 한 저장소가 실패해도 나머지 줄은 그대로 나온다. Hermes 로그인 백엔드 목록을 얻는 호출(`deps.backends()`)은 인자를 확인할 때 스레드 밖에서 한 번 돌므로 시한 밖이다. 시한을 넘긴 스레드는 결과에서 버려지지만, 그 호출이 끝날 때까지 프로세스 안에 남는다(데몬 스레드).
- `totals.counted`는 이 프로필의 `count` 합이다(같은 로그인이 두 저장소에 있으면 두 번 센다). `count`가 `null`인 저장소 이름은 `uncounted_stores`에 들어간다.
- `note`는 13절의 `inventory.NOTE`에, 잠긴 로그인 백엔드가 있으면 `inventory.VAULT_LOCKED_NOTE`, 키체인 줄이 하나라도 `ok`이면 `inventory.KEYCHAIN_NOTE`, 남은 임시 키체인 항목이 있으면 `inventory.TMP_LEFT_NOTE`를 한 칸 띄워 붙인 것이다.
- 명령 글(`inventory.slack_text`, 한국어): 맨 위에 프로필, 합계, 저장소별 건수 한 줄, 그 아래 저장소마다 한 덩어리, 끝에 다른 프로필 건수 한 줄과 `inventory.NOTE`다. 결과의 `note`는 에이전트에게 하는 말(도구 이름, "사용자에게 ... 알리세요")이라 명령 글에 넣지 않는다. 건수를 모르는 저장소는 그 덩어리의 머리 줄과 같은 이름으로 적는다. 저장소별 건수 줄에는 짧은 상태("N개", "잠김", "없음", "확인 못함")만 쓴다. 잠긴 저장소는 그 덩어리의 머리 줄에만 "잠김, 건수 모름"과 여는 명령(`!browser-credentials bitwarden-unlock`. Slack이 아니면 `/`)을 쓴다. 키체인 줄은 잠겨도 건수가 있으므로 "잠김, 건수 모름"이 되지 않는다. `locked`가 참이면 그 덩어리의 머리 줄에 "잠겨 있어 열지 않고 이름만 읽었습니다"(`inventory.KEYCHAIN_LOCKED_KO`)를 붙인다. `--site`가 고른 저장소를 모두 빼 저장소 줄이 하나도 없으면 빈 줄 뒤에 `inventory.SITE_LEFT_OUT_KO`("--site를 쓰면 사이트가 없는 저장소(.env와 키체인)와 다른 프로필은 보지 않습니다.")를 쓴다. "다시 조회해 보세요"는 `store_timeout`만이 아니라 모든 `unavailable` 줄에 붙는다. 사유가 무엇이든 일시적일 수 있기 때문이다. 끝 문장 `inventory.NOTE`는 두 글자 이하 아이디가 글자 없이 `***`로만 보이는 경우를 따로 말하지 않는다. 그 규칙은 README의 가리는 규칙에 있다. 가린 아이디, 키체인 `service`와 `account`, `.env` 변수 이름은 백틱 한 쌍으로 감싸고, 그 안의 백틱 글자는 지운다. Hermes Slack 어댑터의 `format_message`(`plugins/platforms/slack/adapter.py`)는 백틱 안을 그대로 두지만 맨 글의 `***`는 기울임으로 바꿔 `le***@gmail.com`을 `le_*_@gmail.com`으로 깨기 때문이다. 같은 까닭으로 도구 설명문은 에이전트에게 가린 아이디를 사용자에게 보일 때 백틱으로 감싸라고 적는다. 한 저장소의 항목은 `FOLD_AFTER` = 20개까지 보이고 나머지는 "외 N개"(Aside 금고는 사이트라 "외 N곳")이다. 글 전체는 `TEXT_LIMIT` = 39000자(Hermes Slack 어댑터의 `MAX_MESSAGE_LENGTH`, `plugins/platforms/slack/adapter.py`) 안이다. 넘으면 접는 수를 10, 5, 0으로 줄이고, 그래도 넘으면 끝을 자른다. 글에는 가운뎃점, 긴 줄표, 화살표 글자를 쓰지 않는다.
- 명령 글은 모델을 거치지 않고 대화에 올라간다. Hermes 게이트웨이(`2f989f1336f`)가 플러그인 명령을 `gateway/run_inbound.py:1245`에서 `gateway/run_inbound_hooks.py:262`(`_hm_dispatch_plugin_command`)로 넘기고, `:279`(`_hm_run_plugin_handler`)가 처리기의 글을 그대로 돌려주며, `gateway/platforms/base.py:4353`의 응답으로 보낸다.
- 로그: 부를 때마다 12절의 `inventory` 줄 하나다.

### 11.11 로그인 도구 `browser_credentials_login` (`browser_credentials/login_flow.py`)

에이전트가 로그인 페이지를 먼저 열고(브라우저 도구, 기본 세션) 이 도구를 한 번 부르면, 그 작업의 기본 브라우저 세션 현재 페이지에서 아이디 입력, 비밀번호 채우기, 제출까지 한다. 제출 뒤 화면이 일회용 코드를 묻고 그 로그인에 2차 인증 키가 있으면 코드도 넣고 제출한다. 도구는 거기서 멈춘다. 로그인이 됐는지는 도구가 판정하지 않는다. 에이전트가 화면을 보고 판단한다. 도구는 어느 끝에서도 페이지의 입력칸을 비우지 않는다. 에이전트가 직접 부르는 `browser_vault fill`은 저장된 로그인이면 기본으로 막힌다(1.4절 `intercept_core_fill`). 카드와 주소 채우기는 막지 않는다.

#### 11.11.1 인자와 결과

- 인자는 `site`(로그인 페이지의 호스트나 주소)와 `handle`(본체 `browser_vault list`의 handle) 둘뿐이다. 스키마는 `additionalProperties: false`다. 선택자, 좌표, 입력할 글자는 받지 않는다. 둘 다 없으면 `no_login`이다. `handle`이 있으면 `site`보다 앞선다.
- `site` 맞추기(`login_flow.site_matches`): 주소(`https://...`)이면 그 origin이 로그인의 저장 주소(`origin`과 `allowed_origins`) 가운데 하나와 같아야 한다. 호스트이면 호스트가 같아야 하고, 포트를 적었으면 포트도 같아야 한다.
- 결과는 JSON이고 칸은 `success`(참/거짓), `outcome`, `final_url`(끝난 뒤 페이지 주소에서 주소 안의 사용자 정보(`user:pass@`), 쿼리, 조각을 뗀 `scheme://host[:port]/path`. 호스트는 소문자)뿐이다. 아래 세 칸은 그 `outcome`일 때만 있다. 화면 글, 캡처, 입력칸 값, 가리지 않은 아이디, 안내 문장은 넣지 않는다.
- `success`는 `outcome`이 `submitted`일 때만 참이다. 참은 "값을 보냈다"는 뜻이고 "로그인됐다"는 뜻이 아니다. 거짓이면 비밀번호를 보내지 않았다(비밀번호보다 먼저 코드 화면이 나온 로그인에서는 코드를 보냈을 수 있다).
- 한 번의 호출에서 비밀번호 채우기가 성공했으면 그 호출은 어떤 길로 끝나든(시간 상한, 도구 안의 오류, 걸음 수 상한, 코드 넣기 실패, 다른 호스트로 이동) `submitted`다. `submitted`는 비밀번호 채우기가 성공한 호출에서만 나온다(`LoginFlow._exit`가 이 둘을 맞춘다).

| `outcome` | 뜻 | 더하는 칸 |
|---|---|---|
| `submitted` | 비밀번호를 채워 제출했다. 제출 뒤 코드 화면이 나왔고 키가 있으면 코드도 제출했다. 로그인이 됐는지는 뜻하지 않는다 | 없음 |
| `no_login` | 그 사이트나 handle에 저장된 로그인이 없다 | 없음 |
| `ambiguous` | 그 사이트에 로그인이 여럿이다. 값을 풀지 않았고 페이지에 아무것도 넣지 않았다 | `candidates`: `[{"handle", "identifier_masked"}]`(가린 꼴은 11.10절과 같다) |
| `origin_mismatch` | 페이지 주소가 저장 주소와 다르다. 호스트가 다르면 아이디도 넣지 않는다. 본체가 주소 불일치로 거절해도 이 낱말이다 | 없음 |
| `no_field` | 입력칸을 찾지 못했다(프레임 안의 로그인 칸, `new-password` 칸에 힌트 없음, 아이디 화면이 두 번 넘어가지 않음 포함) | 없음 |
| `needs_human` | 비밀번호를 넣기 전에 사람 확인이 필요하다 | `human_check`: `captcha`(보안 문자), `code_without_key`(코드 칸이 나왔지만 2차 인증 키가 저장돼 있지 않음), `unknown`(그 밖. 입력칸도 계정 타일도 보안 문자도 없는 화면(휴대폰 승인 대기 등), 도구 안의 오류, 비밀번호 전에 넣은 코드 뒤에 코드 화면이 다시 나옴 포함). 0.9.0부터 `device_approval`은 나오지 않는다. 0.8.x가 남긴 기록 줄(11.12절)에는 있을 수 있다 |
| `refused` | 이 호출에서 이 로그인을 쓸 수 없다(`authorize`의 거절) | `reason`: `scope`, `approval_denied`, `approval_timeout`, `store_disabled`, `config_error` |
| `timeout` | 비밀번호를 넣기 전에 `login_timeout_seconds`를 넘었다 | 없음 |

`refused`의 `scope`, `config_error`, `approval_denied`, `approval_timeout`은 11.13절이 정한다. `store_disabled`는 저장 위치 제한 판이 붙인다. 0.7.0의 `ok`와 `rejected`는 0.8.0에서 없어졌다. 0.7.0이 남긴 기록 줄(11.12절)에는 그대로 있다.

#### 11.11.2 순서

1. 호출자 확인: `BrowserCredentials.requester("agent")`. 예약 작업에서 부르면 `requester["cron"] = {"id", "name"}`이 더해진다(`ctx.current_cron_execution()`, 없는 본체에서는 건너뜀).
2. 로그인 고르기: 본체 `browser_vault list`(`ctx.dispatch_tool`)의 로그인 항목에서 `handle`이나 `site`로 고른다. 0건이면 `no_login`이다. 그다음 이 호출자가 쓸 수 있는 로그인만 남긴다(11.13절 `Gate.usable`). 하나도 남지 않으면 `refused`/`scope`(범위 파일이 깨졌으면 `config_error`)이고, 2건 이상 남으면 `ambiguous`다. `candidates`에는 남은 로그인만 들어간다.
3. `authorize(login, requester, gate)`(`login_flow.authorize`): 값을 풀기 전에 반드시 지난다. `None`이면 허용이고, 거절 낱말이면 `refused`로 끝나며 본체 채우기와 코드 입력을 한 번도 부르지 않는다. 도구 처리기는 `gate`로 11.13절의 `scope.Gate`를 넘긴다(쓸 수 있는 곳, 그리고 승인 필요이면 사람의 승인). 허용된 뒤 시간 상한(`login_timeout_seconds`)을 이 자리에서 다시 센다. 승인을 기다린 시간(최대 180초)이 로그인 시간을 먹지 않게 하기 위해서다.
4. 주소 확인: 현재 페이지 주소가 저장 주소 가운데 하나이거나, 호스트가 저장 주소의 호스트와 같아야 한다(아이디 화면이 다른 포트에 있는 사이트). 아니면 `origin_mismatch`.
5. 비밀번호까지 화면마다 한 걸음(최대 12걸음, 기다리는 동안은 세지 않음). 11.11.3절의 표대로 한다. 한 걸음 뒤에는 화면이 바뀌고 두 번 연속 같게 읽힐 때까지 기다린다(한 번에 최대 15초, `STEP_WAIT_S`).
6. 비밀번호 칸이 보이면 아이디 칸이 비었을 때 저장된 아이디를 넣고, 본체 `browser_vault fill`로 비밀번호를 채운 뒤 제출한다(단추, 없으면 Enter). 비밀번호 채우기는 한 번의 호출에서 한 번뿐이다.
7. 제출 뒤: 화면이 바뀌기를 한 번 기다린다(최대 15초). 화면이 불러오는 중이면 시간 상한 안에서 더 기다린다. 그 화면이 저장 주소와 같은 호스트이고, 코드 칸이 있고, 그 로그인에 2차 인증 키가 저장돼 있고(`browser_vault list`의 `two_factor: "automatic"`), 이 호출에서 코드를 아직 넣지 않았으면 본체 `browser_vault enter_code`로 코드를 넣고 제출한 뒤 한 번 더 기다린다. 코드 칸의 이름표가 한국어뿐이면 본체가 알아보도록 먼저 그 칸에 `autocomplete="one-time-code"`를 붙인다. 본체가 코드를 만들지 못하면 사용자에게 묻는 대신 빈 답으로 끝나게 물음 콜백을 그 호출 동안만 바꾼다. 그 밖의 경우는 아무것도 하지 않는다. 어느 쪽이든 `submitted`로 끝난다.
8. 모든 끝은 출구 함수 하나(`LoginFlow._exit`)를 지난다. 출구는 페이지의 입력칸을 건드리지 않는다. 출구는 결과를 만들고 `login_flow.EXIT_HOOKS`의 함수마다 값 없는 기록(`outcome`, `success`, `handle`, 가린 아이디, 저장 주소, `final_url`, `requester`, `human_check`, `reason`, `backend`)을 넘긴다.

값이 가는 길: 비밀번호와 코드는 본체 `browser_vault`의 `fill`과 `enter_code`(`ctx.dispatch_tool`, 본체의 주소 확인과 값 가림 등록 그대로)만 넣는다. 플러그인 코드는 비밀번호와 코드를 읽지 않고 변수에 들지 않는다. 아이디는 비밀이 아니므로 플러그인이 `browser_exec`로 넣고, 결과와 로그에는 가린 꼴만 낸다. 화면 읽기, 단추 누르기, 기다리기는 본체 `browser_exec`(기본 세션)로 하며 페이지는 참/거짓과 주소만 돌려준다.

#### 11.11.3 비밀번호까지의 걸음과 제출 뒤

비밀번호를 제출하기 전에는 화면을 읽어 아래 표의 위에서부터 처음 맞는 줄대로 한다. 화면 읽기는 문서와 열린 shadow root만 본다(프레임 안은 보지 않는다). 입력칸은 보이고, 화면 밖으로 밀려나지 않았고, `aria-hidden`이나 `tabindex=-1`이 아닌 것만 센다.

| 화면(비밀번호 제출 전) | 하는 일 |
|---|---|
| 불러오는 중(`aria-busy=true`나 `role=progressbar`가 보임), 또는 주소를 읽지 못함 | 기다린다(시간 상한까지. 넘으면 `timeout`) |
| 저장 주소와 호스트가 다른 페이지 | 거기서는 아무것도 넣거나 누르지 않는다. 보안 문자이면 `needs_human`/`captcha`, 아니면 `origin_mismatch` |
| 보안 문자(reCAPTCHA, hCaptcha, Turnstile 틀, `id`나 `class`나 `name`에 `captcha`가 든 요소. 화면 글만으로는 알아보지 않는다) | `needs_human`/`captcha` |
| 일회용 코드 칸 | 키가 있으면 코드를 넣고 제출하고 계속(그 뒤 코드 화면이 다시 나오면 `needs_human`/`unknown`). 키가 없으면 `needs_human`/`code_without_key` |
| 비밀번호 칸 | 11.11.2절 6. 그다음 제출 뒤 흐름(11.11.2절 7) |
| 아이디 칸만 | 아이디를 넣고 다음 단추(없으면 Enter). 두 번 넘어가지 않으면 `no_field` |
| 입력칸 없이 저장된 아이디의 계정 타일 | 그 타일을 누르고 계속 |
| 로그인 칸이 프레임 안 | `no_field` |
| 위의 어느 것도 아님(휴대폰 승인 대기처럼 입력칸, 계정 타일, 보안 문자가 없는 화면) | `needs_human`/`unknown`. 에이전트가 화면을 보고 `browser_credentials_human_check`나 `browser_credentials_enter_code`를 고른다(11.17절) |

비밀번호를 제출한 뒤에는 이 표를 쓰지 않는다. 제출 뒤 화면의 오류 글, 보안 문자, 승인 대기 글, "로그인 상태 유지" 글, 계정 타일, 다시 보이는 비밀번호 칸으로 결과를 가르지 않는다. 이 신호들은 화면이 바뀌었는지 알아채는 데만 쓴다(`login_flow.STATE_KEYS`, `signature`). 제출 뒤에 도구가 하는 일은 11.11.2절 7의 코드 넣기 하나뿐이다. 사이트 힌트의 `success_url_pattern`(0.7.0)은 받지만 쓰지 않는다(1.4절).

제출 뒤 화면을 다루는 것은 에이전트다. 로그인됐으면 일을 이어 간다. 틀린 비밀번호 안내이면 사용자에게 알리고 도구를 되풀이해 부르지 않는다(계정이 잠길 수 있다). 제출 뒤에 뜬 안내 창(비밀번호 만료 안내, 로그인 상태 유지 등)은 그 화면의 단추로 직접 넘긴다. 코드 화면이면 `browser_credentials_enter_code`, 보안 문자나 휴대폰 승인이면 `browser_credentials_human_check`(11.17절)를 쓴다. 도구가 칸을 비우지 않으므로, 제출 뒤에도 페이지가 그대로인 사이트에서는 비밀번호가 페이지의 칸에 남은 채로 에이전트가 그 화면을 다룬다. 비밀번호 만료 안내 창의 "다음에 변경" 단추처럼 로그인 양식에 남은 비밀번호로 로그인을 다시 보내는 사이트가 있기 때문이다.

#### 11.11.4 화면 꼴 15종

`tests/fixtures/login_pages/`(서버 `server.py`, 표 `cases.json`)가 `127.0.0.1`에서 내는 가짜 페이지와 기대 결과다. `scripts/live_login_flow.py`가 실제 본체 브라우저로 돌린다(모델은 부르지 않는다). 15번은 시간 상한 시험이다(`login_timeout_seconds` 20). 16번은 도구가 끝난 뒤 시험이 에이전트 대신 "다음에 변경" 단추를 눌러 로그인된 화면에 닿는지도 본다.

| 번호 | 화면 | 기대 결과 |
|---|---|---|
| 1 | 아이디, 비밀번호, 제출이 한 화면 | `submitted` |
| 2 | 아이디, 다음, 비밀번호(같은 주소). 아이디 화면에 화면 밖으로 밀린 비밀번호 칸이 있음 | `submitted` |
| 3 | 아이디, 다음, 다른 주소(같은 호스트, 다른 포트)의 비밀번호 화면. 저장 주소는 비밀번호 화면 쪽 | `submitted` |
| 4 | 비밀번호 칸이 `autocomplete="new-password"`(사이트 힌트 `allow_new_password: true`. 힌트가 없으면 `no_field`) | `submitted` |
| 5 | `<form>` 없이 스크립트 단추로 보냄 | `submitted` |
| 6 | 로그인 칸이 iframe 안(지원하지 않음) | `no_field` |
| 7 | 비밀번호 뒤 일회용 코드 화면, 2차 인증 키 저장됨(코드도 넣는다) | `submitted` |
| 8 | 일회용 코드 칸의 이름표가 한국어뿐(코드도 넣는다) | `submitted` |
| 9 | 틀린 비밀번호(같은 화면에 오류와 함께 남음) | `submitted` |
| 10 | 제출 뒤 보안 문자 | `submitted` |
| 11 | 제출 뒤 휴대폰 승인 대기(코드 칸 없음) | `submitted` |
| 12 | Enter로만 보내짐(단추 없음) | `submitted` |
| 13 | 비밀번호 뒤 "로그인 상태 유지" 화면(도구는 누르지 않는다) | `submitted` |
| 14 | 계정 고르기 화면(저장된 아이디의 타일을 눌러야 함) | `submitted` |
| 15 | 제출 뒤 페이지가 답하지 않음(불러오는 중이 끝나지 않음). 시간 상한까지 기다린다 | `submitted` |
| 16 | 비밀번호 만료: 제출 뒤 같은 주소에 비밀번호 칸 3개(기존, 새, 새 확인)의 "비밀번호 변경" 창. "다음에 변경"은 로그인 양식의 비밀번호 칸 값으로 로그인을 다시 보낸다 | `submitted` |

#### 11.11.5 뒤의 판이 붙을 자리

- `login_flow.authorize(login, requester, gate)`: 값을 풀기 전의 유일한 관문이다. 쓸 수 있는 곳과 승인 확인(11.13절)이 `gate`로 붙는다. `gate`가 없으면(단위 시험의 흐름) `None`(허용)이다.
- `login_flow.EXIT_HOOKS`와 `LoginFlow._exit`: 제출, 실패, 거절, 시간 초과, 도구 안의 오류가 모두 지나는 출구다. 사용 기록(11.12절)이 여기에 붙는다. `LoginFlow.run`의 `return`은 `_exit` 하나뿐이고 클래스 안에서 JSON을 돌려주는 곳도 `_exit`뿐이다(`tests/test_login_flow_exit.py`). 로그인을 고르지 못한 끝(`no_login`, `ambiguous`)의 저장 주소 칸에는 `site` 인자의 origin이나 호스트(`login_flow.asked_site`. 둘 다 아니면 `null`)가 들어간다. `LoginFlow(exit_hooks=...)`는 그 호출에만 붙는 출구 함수이고 `EXIT_HOOKS` 뒤에 불린다. 도구 처리기(`BrowserCredentials.tool_login`)가 사용 기록을 여기로 붙인다.

### 11.12 저장된 로그인을 쓴 기록 (`browser_credentials/usage.py`)

저장된 로그인을 채우려 할 때마다(성공, 거절, 실패 모두) 세션 프로필의 로그(12절)에 `login_use` 줄 하나를 쓰고, 목록(11.10절)과 명령 `/browser-credentials log <사이트>`(Slack에서는 `!browser-credentials log`)가 그 줄을 읽어 보인다.

**쓰는 곳(들어온 길 `via`)**

| `via` | 언제 | 쓰는 곳 |
|---|---|---|
| `login_tool` | `browser_credentials_login`의 모든 끝 | `LoginFlow._exit`의 출구 함수(`usage.record_login_exit`) |
| `enter_code_tool` | `browser_credentials_enter_code`가 `handle`과 함께 불린 때(저장된 로그인의 코드). `handle` 없이 부르면 저장된 로그인을 쓴 것이 아니므로 쓰지 않는다 | `otp_flow.enter_code`(`usage.record_result`) |
| `core_blocked` | 에이전트가 본체 `browser_vault`의 `fill`(저장된 로그인)이나 `enter_code`(`handle`이 있을 때)를 직접 불렀고 막혔을 때 | 이 플러그인이 막으면 `pre_tool_call`(`usage.record_blocked`). 다른 플러그인이 막으면 `post_tool_call` |
| `core_direct` | 같은 직접 호출을 막지 않은 프로필(`intercept_core_fill`이나 `intercept_core_code_prompt`가 `false`)에서 호출이 돌았을 때 | `post_tool_call`(`usage.post_tool_call`). 본체 결과에서 `outcome`을 정한다 |

- 결제 카드와 주소의 `fill`(본체 목록의 종류가 `payment`, `address`)은 로그인이 아니므로 쓰지 않는다. `list`, `save_login`, `unlock`도 쓰지 않는다.
- 한 번의 사용은 한 줄이다. 플러그인 자신의 본체 호출은 `ctx.dispatch_tool`로 가고, 이 함수는 본체 레지스트리를 바로 부르므로(`hermes_cli/plugins_context.py` `dispatch_tool`) `pre_tool_call`과 `post_tool_call`을 거치지 않는다. 본체는 플러그인이 막은 호출에도 `post_tool_call`을 `status: "blocked"`로 한 번 보낸다(`model_tools.py`, `agent/tool_executor.py`). 그래서 `post_tool_call`은 막은 글이 `browser-credentials:`으로 시작하면 이미 `pre_tool_call`이 썼으므로 건너뛴다. 다른 글이면 다른 플러그인이 막은 것이므로 `core_blocked`, `reason: "blocked_by_other"`로 쓴다.
- 직접 호출의 `handle`이 본체 목록에 없으면(잠긴 비밀번호 관리자, 지어낸 값) 에이전트가 넘긴 글은 쓰지 않고 `handle: null`과 `unknown_handle: true`만 쓴다.
- 예약 작업에서도 같다. `requester`에 `cron`(`{"id", "name"}`)이 붙는다(11.11.2절 1).
- 줄을 쓰지 못해도(I/O 실패, 그 밖의 예외) 로그인 결과, 막기, 도구 결과는 바뀌지 않는다. Hermes 로그에 경고 한 줄(예외의 종류만)이 남는다.

**줄의 값**: `outcome`은 11.11.1절의 낱말이다. 직접 호출과 코드 입력 도구는 본체 결과를 이렇게 옮긴다(`usage.outcome_of`): `success: true`는 `ok`, `error_type`이 `origin_mismatch`, `origin_changed`, `no_origin`이면 `origin_mismatch`, `no_code_field`이거나 `error_type`이 없으면 `no_field`, `prompt_unavailable`, `code_declined`이면 `needs_human`/`code_without_key`, 그 밖은 `needs_human`/`unknown`이다. 본체의 낱말은 `core_error`에 남긴다(영문 소문자 낱말만, 40자까지). 막힌 직접 호출은 `refused`이고 `reason`이 `direct_call_blocked`(이 플러그인이 막음)나 `blocked_by_other`다. 막기 설정을 끈 프로필에서 쓸 수 있는 곳이나 승인 때문에 막힌 직접 호출(11.13절)은 `reason`이 `scope`, `approval_denied`, `config_error`다.

**읽기**: 로그 파일을 한 줄씩 한 번 읽고, JSON 객체가 아니거나 `login_use`가 아니거나 시각을 읽을 수 없는 줄은 건너뛴다(`usage.read_uses`). 파일은 잘라 내지 않는다.

**목록(11.10절)의 두 칸**: 로그인 항목마다 `last_used`(마지막 사용 줄의 시각, 없으면 `null`)와 `uses_30d`(최근 30일의 사용 줄 수)다. 세는 것은 `login_use` 가운데 `outcome`이 `submitted`이거나 `ok`인 줄만 센다(`usage.USE_OUTCOMES`). `submitted`는 0.8.0 로그인 도구의 줄이고, `ok`는 0.7.0 로그인 도구가 남긴 줄과 코드 입력 도구, 직접 호출의 줄이다. 이미 쌓인 0.7.0 줄(`ok`, `rejected`, `fields_cleared`가 있는 줄)은 고치거나 옮기지 않고 그대로 읽는다. 시도 전부를 세지 않는다. 목록 항목에는 `handle`이 없으므로 항목과 줄은 (저장 위치, 사이트, 가린 아이디)로 맞춘다. 같은 사이트에 가린 꼴이 같은 로그인이 둘이면(앞 두 글자와 도메인이 같은 아이디) 두 항목이 같은 수를 보인다. 결과 최상위의 `usage`는 `refused_30d`(최근 30일에 `outcome`이 `refused`인 줄의 수), `refused_by_reason`(그 줄들의 `reason`별 수. `reason`이 없거나 낱말이 아니면 `unknown`), `since`(첫 `login_use` 줄의 시각), `since_within_30d`(그 시각이 30일보다 가까운지)다. 에이전트용 목록 도구에도 같은 칸이 나온다.

**명령 글**: 목록 글의 로그인 줄 끝에 "마지막 사용 YYYY-MM-DD HH:MM, 최근 30일 N회" 또는 "사용 기록 없음"이 붙는다(시각은 줄을 쓴 Mac의 시간대). 그 뒤에 쓸 수 있는 곳(11.13절)이 붙는다. 제목 아래에 `refused_30d`가 0보다 크면 "거절된 시도 N건(최근 30일): 쓸 수 없는 곳에서 2건, 직접 채우려 해서 막음 3건. 사이트별로는 !browser-credentials log <사이트>, 모든 사이트는 !browser-credentials log 로 봅니다."처럼 까닭별 건수가 붙은 줄이 나온다(`usage.refused_line`). 까닭은 `usage.REASON_SHORT_KO`의 순서로 적고, 0건인 까닭은 적지 않으며, 모르는 까닭은 "사유 모름"으로 맨 끝에 적는다. 까닭별 수를 더하면 N이다. 세는 범위는 `outcome`이 `refused`인 줄 전부다(막힌 직접 호출 포함). `since_within_30d`가 참이면 "최근 30일 횟수는 기록을 시작한 YYYY-MM-DD부터 셉니다."가 나온다.

| 까닭 낱말 | 머리 줄의 글 |
|---|---|
| `scope` | 쓸 수 없는 곳에서 |
| `approval_denied` | 승인 거절 |
| `approval_timeout` | 승인 시간 지남 |
| `store_disabled` | 꺼진 저장 위치 |
| `config_error` | 설정 오류 |
| `direct_call_blocked` | 직접 채우려 해서 막음 |
| `blocked_by_other` | 다른 플러그인이 막음 |

**`/browser-credentials log [<사이트>]`**: 사이트는 호스트 이름이나 주소(호스트만 쓴다)다. 그 호스트와 하위 도메인의 줄을 최신순으로 `LOG_LIMIT` = 20건까지 보인다. 첫 줄은 "`호스트` 로그인 사용 기록(프로필 P): 최신순 N건, 전체 M건"이고, 그 사이트의 최근 30일 `outcome`이 `refused`인 줄이 있으면 "거절된 시도 N건(최근 30일): <까닭별 건수>."가 이어진다. 사이트를 빼면 모든 사이트의 줄(사이트 칸이 빈 줄 포함. 목록에 없는 `handle`로 부른 시도가 그렇다)을 같은 방식으로 보이고, 첫 줄은 "모든 사이트의 로그인 사용 기록(프로필 P): 최신순 N건, 전체 M건", 0건이면 "저장된 로그인을 쓴 기록이 없습니다(프로필 P, 0건)."이다. 이때 줄마다 "사이트 `호스트`"를 붙이고, 사이트 칸이 비었거나 호스트로 읽히지 않으면 "사이트 모름"을 붙인다(줄의 사이트 칸은 호스트만 보이고 주소의 사용자 정보는 떼어 낸다). 한 줄은 시각, 결과, 시킨 곳(예약 작업이면 "예약 작업 `이름`", 아니면 "Slack 사용자 `U...`"), 가린 아이디, 들어온 길이고, 물은 호스트와 다른 하위 도메인이면 "사이트 `주소`"가 붙는다. 0.7.0 줄의 `fields_cleared`는 보이지 않는다. 0건이면 "`호스트`에서 저장된 로그인을 쓴 기록이 없습니다(프로필 P, 0건)."이다. 같은 목록에 그 사이트의 `scope_change` 줄(11.13절, 예: "승인 필요를 켬")과 `session_logout` 줄(11.15절, "세션 지움(Aside 쿠키 N개, 쿠키 파일 M개)")도 시간순으로 함께 나온다(`usage.read_log`, `usage.event_text`). 사람이 "이 사이트에 무슨 일이 있었나"를 한 곳에서 보게 하려는 것이다. 두 줄에는 들어온 길이 없고, 거절된 시도와 사용 횟수는 `login_use` 줄로만 센다. `scope apply` 줄은 사이트가 하나가 아니라 사이트를 뺀 `log`에서만 "사이트 모름"으로 보인다. 사이트가 호스트도 주소도 아니면 "사이트는 호스트 이름(login.example.com)이나 주소(https://login.example.com)로 적습니다."다. 명령 처리기가 바로 돌려주는 글이고 모델을 거치지 않는다(11.10절의 명령 글과 같은 길). 가린 아이디, 사용자 id, 예약 작업 이름, 호스트는 백틱 한 쌍으로 감싼다.

결과 글(`usage.OUTCOME_KO`, `HUMAN_CHECK_KO`, `REASON_KO`, `VIA_KO`):

| 낱말 | 글 |
|---|---|
| `submitted` | 제출함 |
| `ok` | 성공(0.7.0 로그인 도구 줄, 코드 입력 도구, 직접 호출) |
| `no_login` | 저장된 로그인 없음 |
| `ambiguous` | 로그인이 여럿이라 고르지 않음 |
| `origin_mismatch` | 페이지 주소가 저장된 사이트와 달라 멈춤 |
| `no_field` | 입력칸을 찾지 못함 |
| `needs_human` | 사람 확인 필요(보안 문자 / 휴대폰 승인 / 일회용 코드, 저장된 2차 인증 키 없음 / 종류 모름) |
| `rejected` | 사이트가 거절(0.7.0 로그인 도구 줄만) |
| `refused` | 거절(쓸 수 있는 곳이 아님 / 승인 거절 / 승인 시간 지남 / 이 프로필에서 꺼진 저장 위치 / 설정 오류 / 에이전트가 직접 채우려 해서 막음 / 다른 플러그인이 막음) |
| `timeout` | 시간 초과 |
| `via` | 로그인 도구 / 코드 입력 도구 / 에이전트의 직접 호출 / 에이전트의 직접 호출(막지 않음) |

기록되지 않는 것: Aside 브라우저의 자동 입력, 스크립트가 키체인이나 금고에서 직접 읽는 것, 사람이 브라우저에서 직접 넣는 것. 이 플러그인을 거치지 않기 때문이다.

### 11.13 로그인마다 쓸 수 있는 곳과 승인 (`browser_credentials/scope.py`)

저장된 로그인마다 쓸 수 있는 곳(어느 사용자의 대화, 어느 예약 작업)을 적어 두고, 적히지 않은 곳에서 쓰려 하면 값을 풀기 전에 거절한다. "승인 필요"로 표시한 로그인은 대화에서 쓰기 전에 사람에게 묻는다. 웹 페이지에 심긴 지시에 속은 에이전트가 관계없는 사이트에 로그인하는 것을 막는 장치다. 에이전트의 터미널이 같은 Mac 사용자로 돌기 때문에 범위 파일과 설정 파일을 직접 고치는 것까지는 막지 못한다.

**범위 파일**: `<프로필 폴더>/secure-input/login-scopes.json`(파일 0600, 폴더 0700). 쓰기는 같은 폴더의 임시 파일(0600)에 쓴 뒤 이름을 바꾼다(`scope.save`).

```json
{"version": 1, "logins": {"login-<32자 16진수>": {
  "site": "https://login.example.com", "store": "hermes_vault", "identifier_masked": "ex***@example.com",
  "allow": [{"type": "user", "platform": "slack", "user_id": "U0123456"},
            {"type": "cron", "name": "example-job", "id": "job-id"}],
  "approval_required": false, "updated_at": "2026-12-06T12:00:00+09:00"}}}
```

- `allow`가 `null`이면 쓸 수 있는 곳을 정하지 않은 로그인이고 설정 `login_scope_default`(1.4절)가 정한다. 빈 목록이면 어디서도 쓸 수 없다. 예약 작업은 `id`나 `name` 가운데 하나 이상이 있다.
- 값과 가리지 않은 아이디는 넣지 않는다. `site`, `store`, `identifier_masked`는 사람이 파일을 읽을 때를 위한 칸이고 판정에는 키만 쓴다.
- 파일을 읽지 못하거나 위 꼴이 아니면(`scope.ScopeFileError`) 전부 허용으로 돌아가지 않는다. 도구는 `refused`/`config_error`로 끝나고, 명령은 설정 오류라고 답하며 파일을 고치지 않는다.

**키**: `login-`와 sha256(`"hermes-secure-input/login-scope/v1"`, 저장 위치, 사이트 주소(소문자), 앞뒤 공백을 뗀 아이디를 NUL로 이은 글)의 앞 32자다(`scope.login_key`). 저장 위치는 본체 목록의 백엔드 이름이고 Hermes vault(`local`)는 `hermes_vault`다. Hermes의 `handle`을 키로 쓰지 않는 까닭: 이 플러그인의 덮어쓰기(9.2절)는 새 항목을 저장하고 옛 항목을 지우므로 `handle`(`vault_<무작위 12자>`, 본체 `agent/vault_store.py` `add_item`)이 바뀐다. 같은 아이디를 같은 사이트와 저장 위치에 덮어쓰면 키가 같으므로 범위가 남는다(`tests/test_scope_command.py::test_overwriting_the_same_login_keeps_its_places`). 아이디는 되돌릴 수 없는 꼴(해시)로만 들어간다.

**판정**(`scope.decide`, 위에서부터):

1. 요청자의 프로필이 로그인의 프로필(이 프로세스의 Hermes 홈이 가리키는 프로필, `scope.vault_profile`)과 다르면 `scope`.
2. `allow`가 `null`이면 `login_scope_default`가 `open`이면 허용, 아니면 `scope`.
3. 요청자에 `cron`이 있으면 `allow`의 예약 작업과 맞춘다. 범위에 `id`가 있으면 `id`로, 없으면 `name`으로 맞춘다. 사용자 항목과는 맞추지 않는다.
4. 그 밖에는 요청자의 `platform`과 `user_id`를 `allow`의 사용자와 맞춘다. 사용자 id도 예약 작업도 없는 호출(CLI 등)은 `allow`가 정해진 로그인에서 `scope`다.

**확인 지점**: 값을 풀기 전에 확인한다. 거절이면 본체 `browser_vault`의 `fill`과 `enter_code`를 한 번도 부르지 않는다.

| 길 | 확인 | 거절일 때 |
|---|---|---|
| `browser_credentials_login` | 11.11.2절 2(후보 거르기, `Gate.usable`)와 3(`Gate.authorize`) | `refused`와 `reason`. `login_use` 한 줄(`via: login_tool`) |
| `browser_credentials_enter_code`(`handle`을 준 때) | `scope.check_code`가 본체 목록에서 그 `handle`의 로그인을 찾아 `Gate.authorize` | `{"success": false, "error_type": "refused", "reason": ...}`. `login_use` 한 줄(`via: enter_code_tool`). 목록에 없는 `handle`은 본체에 넘긴다(본체도 로그인을 찾지 못한다) |
| 본체 `browser_vault fill`과 `enter_code`의 직접 호출 | 막기 설정이 켜져 있으면 1.4절대로 언제나 막는다. 끈 프로필에서는 `scope.check_direct_fill`이 쓸 수 있는 곳을 보고, 승인 필요 로그인은 본체가 승인을 물을 수 없으므로 막는다(적힌 예약 작업은 지나간다) | 막음(`scope.BLOCK_DIRECT_FILL_MESSAGE`, `browser_credentials_login` 안내). `login_use` 한 줄(`via: core_blocked`) |

- 같은 사이트에 로그인이 여럿이면 범위 안의 로그인만 후보가 된다. 범위 밖 로그인의 `handle`과 가린 아이디는 도구 결과에 나오지 않는다. 범위 안이 하나이면 그 로그인으로 진행하고, 0개이면 `refused`/`scope`다. 0개일 때 로그인이 둘 이상이었으면 어느 로그인인지 정할 수 없으므로 줄의 `handle`과 `identifier_masked`는 `null`이고 사이트만 남는다. 승인 필요 로그인도 후보에 그대로 있고, 승인은 고른 뒤 값을 풀기 전에 묻는다.
- 거절된 호출에 대화가 묶여 있으면(요청자에 `session_key`가 있고 `cron`이 없음) 그 대화에 `ctx.post_message`로 한 줄을 올린다(`scope.notify_refused`, 문장은 `scope.NOTICE`). 사이트만 적고 아이디는 적지 않는다. 그 대화의 사용자가 범위 밖일 수 있기 때문이다. 대화가 없는 호출(예약 작업)은 줄만 남고 목록과 `log` 맨 위의 "거절된 시도"에 잡힌다(11.12절). 플러그인은 대화가 없는 호출에서 정해진 채널에 글을 올릴 수 없다. 본체 `ctx.post_message`는 묶인 대화가 없으면 `ok: false`, `error: "no_conversation"`이고, `ctx.inject_message(origin=...)`는 설정 `allow_gateway_injection`이 필요하며 알림 글이 아니라 에이전트 턴을 새로 일으킨다(본체 `2f989f1336f`, `hermes_cli/plugin_messages.py`, `hermes_cli/plugins_injection.py`). 글을 올리지 못해도 거절 결과는 바뀌지 않는다.

**승인**(`Gate.authorize`, `Gate._ask`): `approval_required`가 참인 로그인은 판정이 허용한 뒤, 값을 풀기 전에 묻는다.

- 요청자에 `cron`이 있으면 묻지 않는다. `allow`에 적힌 예약 작업이면 승인 없이 지나가고, 아니면(`allow`가 `null`인 열린 로그인) 물을 사람이 없으므로 `approval_denied`다.
- 설정 `owners`가 틀렸으면 `approval_denied`. `owners`가 있고 요청자(`<platform>:<user_id>`)가 그 안에 없으면 묻지 않고 `approval_denied`다.
- 묻는 글(`scope.APPROVAL_MESSAGE`)은 사이트와 가린 아이디뿐이다: "저장된 로그인 사용 승인: `호스트` 아이디 `가린 아이디`". 설명은 `scope.APPROVAL_DESCRIPTION`이다.
- 시한 `scope.APPROVAL_TIMEOUT_S` = 180초. 답이 `accept`이면 진행, 시한을 넘기면 `approval_timeout`, 거절이거나 물을 곳이 없거나 물음이 실패하면 `approval_denied`다.
- 한 번의 승인은 그 한 번의 호출에만 쓰인다(기억 키를 넘기지 않으므로 본체도 "이번만"과 "거절"만 보인다). 다음 로그인은 다시 묻는다.
- 묻는 곳은 `BrowserCredentials(approver=...)`이고, 없으면 본체의 승인 표면 `scope.core_approve`다. `core_approve`는 본체 `tools/approval_prompt.py`의 `request_elicitation_consent`(본보기는 결제 카드 승인 `tools/browser_vault_tool.py` `_confirm_payment_fill`)를 대화의 맥락을 가진 스레드에서 부르고(`scope.wait_answer`) 180초를 스스로 잰다. 본체의 게이트웨이 길은 시한으로 설정 `approvals.timeout`(기본 300초)을 쓰고 호출마다 받지 않기 때문이다(`tools/approval_gateway_wait.py` `_await_gateway_decision`). 180초가 지나면 그 세션의 대기 중인 승인 가운데 글이 같은 것을 거두고(`tools.approval.withdraw_gateway_approval`) 뒤에 온 답은 쓰지 않는다. `approvals.timeout`이 180초보다 짧으면 본체가 먼저 `cancel`을 돌려주고 이것도 `approval_timeout`이다. 본체는 예약 작업, `-q` 실행, 무인 플랫폼, 알림 콜백이 없는 게이트웨이 세션에서 `decline`을 돌려준다.
- 승인을 기다린 시간은 로그인 시간 상한에 넣지 않는다(11.11.2절 3).

**누가 승인 버튼을 누를 수 있나**(본체 `2f989f1336f`에서 잰 것): 버튼을 누른 사람의 id는 본체 안(`tools/approval.py` `resolve_gateway_approval_card` → `gateway/approval_actor.py` `may_answer`)에서만 검사되고 플러그인에는 선택값만 온다. 누를 수 있는 사람은 그 턴을 시킨 사용자, 본체 설정 `approvals.approvers`(기본 `["*"]`: 그 대화에 들어온 누구나, 대화의 명령 권한 정책을 따름), 관리자다. 이 기준은 프로필 전체의 본체 설정이고 플러그인이 호출마다 좁힐 수 없다. 그래서 플러그인은 `owners`가 있으면 그 턴의 요청자가 `owners`일 때만 묻는다. 기본 `approvers: ["*"]`인 대화에서는 같은 대화의 다른 사람도 버튼을 누를 수 있다. 이를 막으려면 본체 설정 `approvals.approvers`를 소유자 id로 좁힌다(본체의 모든 승인에 걸린다).

**새로 저장한 로그인**(`scope.on_saved`, `BrowserCredentials.finish`에서 부름): 플러그인 페이지로 Hermes vault에 새로 저장한 로그인은 그 요청을 만든 대화의 사용자를 처음 쓸 수 있는 곳으로 적는다(요청자에 사용자 id가 있을 때만). 덮어쓰기(`replaced: true`)와 이미 항목이 있는 키는 바꾸지 않는다. 다른 프로필에 저장한 로그인(여기서 아이디를 볼 수 없음), Aside 금고에만 저장한 로그인, 깨진 범위 파일은 건드리지 않는다. 적으면 `scope_change` 줄(`change: "initial"`) 하나를 쓴다.

**명령**(모델을 거치지 않는 처리기의 글, `scope.command`): 쓸 수 있는 곳과 승인 필요는 이 명령으로만 바꾼다. 에이전트 도구에는 바꾸는 인자가 없다(`tests/test_scope_command.py::test_no_registered_tool_takes_a_scope_or_approval_argument`).

| 명령 | 하는 일 |
|---|---|
| `/browser-credentials scope` | 로그인마다 쓸 수 있는 곳과 승인 필요를 보인다. 쓸 수 있는 곳을 정하지 않은 로그인에는 제안을 보인다. 제안은 명령을 친 사용자의 대화와, 기록(`login_use`)에 그 로그인을 쓴 것으로 남은 예약 작업이다. `outcome`이 `refused`인 줄은 쓴 것이 아니므로 넣지 않는다(속은 에이전트의 시도가 허용으로 바뀌지 않게). 줄과 로그인은 줄의 `handle`이 지금 있는 로그인이면 `handle`로 맞추고, `handle`이 없거나 덮어써서 사라진 로그인이면 (저장 위치, 사이트, 가린 아이디)로 맞춘다. 가린 꼴이 같은 로그인이 둘 이상이면 이 두 번째 맞춤은 쓰지 않는다. 아무것도 바꾸지 않는다 |
| `/browser-credentials scope apply` | 보인 제안을 한 번에 확정한다. 이미 쓸 수 있는 곳이 정해진 로그인은 건드리지 않는다. `scope_change` 한 줄(`change: "apply"`, 로그인마다 사이트, 가린 아이디, 저장 위치, `allow`) |
| `/browser-credentials scope <사이트> allow user <me\|플랫폼:사용자 id>` | 사용자를 더한다. `me`는 명령을 친 사용자다. 정하지 않은 로그인이면 그 사용자 하나만 쓸 수 있게 된다 |
| `/browser-credentials scope <사이트> allow job <이름>` | 예약 작업을 이름으로 더한다 |
| `/browser-credentials scope <사이트> deny user ...`, `deny job <이름>` | 뺀다(작업은 이름이나 id로 맞춘다). 마지막 곳을 빼면 빈 목록(어디서도 쓸 수 없음)이 된다 |
| `/browser-credentials scope <사이트> clear` | 쓸 수 있는 곳을 지워 정하지 않은 상태(`allow: null`)로 돌린다. 승인 필요는 그대로다 |
| `/browser-credentials approval <사이트> on\|off` | 승인 필요를 켜고 끈다 |

- 같은 사이트에 로그인이 여럿이면 `--login <번호>`(본체 목록의 순서, 1부터)로 고른다. 번호가 없으면 번호가 붙은 후보(가린 아이디)를 보이고 아무것도 바꾸지 않는다. 사이트는 11.11절의 `site` 인자와 같은 규칙으로 맞춘다.
- 바꾸는 꼴(`scope`의 보이기 말고 전부, `approval`)은 `owners`만 쓸 수 있다. `owners` 밖이면 "이 명령으로 바꾸는 일은 설정 owners 에 적힌 사용자만 할 수 있습니다."를, `owners`가 틀렸으면 설정 오류를 답하고 아무것도 바꾸지 않는다. 보이기는 누구나 쓴다(`scope.owner_refusal`).
- 명령마다 `owners` 제한은 아래와 같다. 무엇을 바꾸거나 지우는 명령만 막고, 보기만 하는 명령은 막지 않는다.

| 명령 | `owners` 제한 | 까닭 |
|---|---|---|
| `log`, `log <사이트>` | 없음 | 기록을 보기만 한다 |
| `list` | 없음 | 목록을 보기만 한다 |
| `scope` (보이기) | 없음 | 보기만 한다 |
| `scope apply`, `scope <사이트> allow/deny/clear` | 있음 | 쓸 수 있는 곳을 바꾼다 |
| `approval <사이트> on/off` | 있음 | 승인 필요를 바꾼다 |
| `logout <사이트>`, `logout <사이트> --confirm` | 있음 | 쿠키를 지우고 쿠키 파일을 휴지통으로 옮긴다. `--confirm`을 기다리는 미리 보기도 막는다(파일 이름과 예약 작업 이름을 보이기 때문이다). 막힌 답은 "이 명령으로 지우는 일은 설정 owners 에 적힌 사용자만 할 수 있습니다. 아무것도 지우지 않았습니다."다 |

- 바뀐 것이 없으면(이미 있음, 이미 없음) "이미 ..."라고 답하고 파일도 줄도 쓰지 않는다. 바뀌면 파일을 쓰고 `scope_change` 줄 하나를 쓴 뒤 "`호스트` 아이디 `가린 아이디`: <바꾼 것>. 지금: <쓸 수 있는 곳>." 한 줄로 답한다.
- 명령 글의 가린 아이디, 사용자 id, 예약 작업 이름, 호스트는 백틱 한 쌍으로 감싼다(11.10절과 같은 까닭).

**목록 표시**(`scope.annotate_inventory`, 명령 `/browser-credentials list`만): 로그인 줄 끝에 "쓸 수 있는 곳 Slack 사용자 `U...`, 예약 작업 `이름`", 승인 필요이면 ", 승인 필요"가 붙는다. 정하지 않은 로그인은 "쓸 수 있는 곳 없음(제한 없음)"(`login_scope_default`가 `open`) 또는 "쓸 수 있는 곳 없음(막힘)"(`closed`이거나 빈 목록), 범위 파일이 깨졌으면 "쓸 수 있는 곳을 읽지 못함(설정 오류)"이다. 항목과 범위는 (저장 위치, 사이트, 가린 아이디)로 맞춘다. 목록에 그 셋이 같은 로그인이 둘 이상이면 어느 범위가 어느 로그인의 것인지 정할 수 없으므로 "쓸 수 있는 곳은 !browser-credentials scope 로 봅니다(가린 아이디가 같은 로그인이 여럿)"를 붙인다. `scope` 명령은 키로 맞추므로 로그인마다 따로 보인다.

### 11.14 저장 위치 제한: 설정 `enabled_stores` (`browser_credentials/store_policy.py`)

프로필마다 이 플러그인과 본체 로그인 도구가 쓸 저장 위치를 설정 하나로 좁힌다(1.4절). 예: Aside만 쓰는 팀의 프로필은 `enabled_stores: [aside_vault]`로 둔다. 그러면 그 프로필의 로그인 입력 페이지에는 Aside 금고 한 줄만 켜진 채로 나온다.

**받는 값.** 저장 위치 이름의 목록이다. 이름은 이 플러그인의 저장소 `hermes_vault`, `aside_vault`, `env`, `keychain`과, 본체에 연결한 비밀번호 관리 앱 이름이다. 앱 이름은 본체가 아는 로그인 출처의 이름이다. 본체의 외부 비밀번호 관리 앱 출처(지금은 `onepassword`, `bitwarden`), 실제 브라우저 프로필 출처 `browser`, 다른 플러그인이 등록한 로그인 출처의 이름이 여기에 든다(`store_policy.app_names`). 본체를 불러올 수 없는 곳에서는 알려진 이름 `onepassword`, `bitwarden`, `browser`를 쓴다(`store_policy.KNOWN_APPS`). 본체가 자기 금고를 부르는 이름 `local`은 받지 않는다. 그 저장소는 `hermes_vault`로 적는다.

**판단 하나.** `store_policy.read_policy(값)`이 설정을 셋 가운데 하나로 판단한다. 모든 진입점은 요청마다 설정을 다시 읽어 이 함수에 넘긴다(`BrowserCredentials.policy`).

| 판단 (`Policy.state`) | 조건 | 동작 |
|---|---|---|
| `unset` | 설정이 없다 | 설정이 생기기 전과 똑같다. |
| `ok` | 받는 값만 든, 비지 않은 목록 | 목록의 저장 위치만 쓴다(아래). |
| `error` | 목록이 아님(`not_a_list`), 빈 목록(`empty`), 모르는 이름이나 문자열이 아닌 항목(`unknown_name`) | 닫힌다. 모든 진입점이 일을 하지 않고 "설정 오류"와 설정 이름 `enabled_stores`를 답한다(`store_policy.config_error_text`). |

**종류마다 줄.** 저장소가 있는 종류(`api_key`, `login`, `secret`)의 줄은 그 종류의 저장소(`KIND_STORES`) 가운데 설정에 있는 것이다(2.1절). 줄이 하나이면 켜진 채 고정이다. 0개이면 요청을 만들지 않는다. 그때 답은 "꺼져 있음" 문장이고(`store_policy.DISABLED_TEXT`), 이 프로필이 쓰는 저장 위치를 적는다. 예: `[aside_vault]`인 프로필에서 API 키 요청은 링크를 만들지 않는다.

**저장소가 없는 종류.** 그 종류가 다루는 저장 위치가 설정에 없으면 이 프로필에서 꺼져 있다(`store_policy.kind_enabled`, `store_policy.KIND_NEEDS`). 설정이 `error`이면 모두 꺼져 있고 "설정 오류"로 답한다.

| 종류 | 켜지는 조건 | 꺼졌을 때 막히는 곳 |
|---|---|---|
| `keychain_password` (키체인 비밀번호 바꾸기) | `keychain`이 있음 | `browser_credentials_request(kind="keychain_password")`, 명령 `keychain-password` |
| `keychain_unlock` (키체인 열기) | `keychain`이 있음 | `browser_credentials_unlock(target="keychain")`(키체인 상태를 보기 전에), `browser_credentials_lock(target="keychain")`, 명령 `keychain-unlock` |
| `bitwarden_unlock` (Bitwarden 열기) | `bitwarden`이 있음 | `browser_credentials_unlock(target="bitwarden")`, `browser_credentials_lock(target="bitwarden")`, 명령 `bitwarden-unlock`(명령은 그 자리에서 답한다) |
| `aside_unlock` (Aside 금고 열기) | `aside_vault`가 있음 | `browser_credentials_unlock(target="aside")`, 명령 `aside-unlock` |
| `otp_code` (일회용 코드) | 본체 로그인 저장 위치(`hermes_vault`나 비밀번호 관리 앱) 가운데 하나 이상이 있음 | `browser_credentials_enter_code`(본체를 부르지 않는다) |

금고 열기 도구의 거절은 `status: "failed"`이고 `reason`은 설정이 틀리면 `config_error`, 꺼져 있으면 `store_disabled`다. `browser_credentials_enter_code`의 거절은 `success: false`, `error: "store_disabled"`다. 감사 로그의 `vault_unlock` 줄은 다른 실패처럼 남는다(12절).

**설정 밖 저장 위치를 지정한 요청.** 도구의 `stores` 인자는 도구를 등록할 때 정한 이름 목록이라 프로필마다 바꿀 수 없다. 그래서 부를 때 막는다. 에이전트가 `stores`에 설정 밖의 이 플러그인 저장소를 넣거나, 설정에 `aside_vault`가 없는데 인자 `aside_vault`로 금고 계정을 고르면, 링크를 만들기 전에 거절한다. 답에는 지정한 저장 위치와 이 프로필이 쓰는 저장 위치를 적는다(`store_policy.OUTSIDE_TEXT`). 확인 도구 `browser_credentials_check`도 같은 줄만 보여 준다.

**대신 저장하지 않는다.** 로그인을 받을 저장 위치가 `aside_vault`뿐인데 이 장비에서 Aside 금고를 쓸 수 없으면(2.1절의 `aside_not_found`, `no_vault_account`, `aside_vault_disabled`) 요청을 만들지 않는다. Hermes vault에 대신 저장하지 않고 사유 낱말을 답한다(`store_policy.NO_ASIDE_TEXT`). 설정에 `hermes_vault`도 있으면 지금처럼 Aside 금고 줄만 빠진다.

**더 좁은 쪽.** 설정 `aside_vault_enabled`가 `false`이면 `aside_vault`가 `enabled_stores`에 있어도 쓰지 않는다. Aside 금고를 여는 데 쓰는 허용 목록 키체인 항목(`aside_password_keychain_item`)은 이 설정과 상관없이 읽는다. 그 항목은 저장 위치가 아니라 금고를 여는 열쇠이기 때문이다.

**`!browser-credentials login`.** 명령으로 띄운 로그인 페이지도 에이전트의 요청과 같은 규칙으로 Aside 금고 줄을 낸다(`BrowserCredentials.login_aside`). 0.6.1까지는 이 명령의 페이지에 Aside 금고 줄이 없었다. 금고 계정이 하나이면 그 계정이 골라져 있고, 여럿이면 화면에서 고른다.

**목록 조회(11.10절).** 설정 밖 저장 위치는 줄도 합계도 없다(`inventory.Deps.enabled`). 다른 프로필의 건수 줄도 이 프로필의 설정으로 거른다. 예를 들어 `[aside_vault]`인 프로필의 목록에는 Aside 금고 줄만 있고 다른 프로필 줄은 없다. `stores` 인자나 `--store`로 설정 밖 저장 위치를 골라도 그 줄은 나오지 않는다. 설정이 틀리면 아무 저장소도 읽지 않고 `success: false`와 "설정 오류" 문장으로 답한다.

**본체 `browser_vault`.** 설정에 `hermes_vault`가 없으면 비밀번호 관리 앱이 남아 있어도 `pre_tool_call`이 에이전트의 `browser_vault` `list`, `fill`, `save_login`, `enter_code`를 막는다(`store_policy.core_vault_block`, 인수조건 6-5). 플러그인의 훅은 본체가 이 호출에 어느 저장 위치를 쓸지 가를 수 없기 때문이다. 설정이 틀려도 막는다. 이 막기는 `pre_tool_call`의 맨 앞에서 한 번 돌고, `intercept_core_*` 설정(1.4절)이 꺼져 있어도 동작한다. `unlock`은 이 막기와 상관없이 1.4절의 설정을 따른다. 플러그인 자신의 본체 호출(`ctx.dispatch_tool`)은 이 훅을 지나지 않는다. 막는 답은 모두 `browser-credentials: `로 시작한다(12절의 `login_use` 줄이 한 번만 남게 하려고).

**`pre_tool_call`의 순서(이음매 2).** (1) 위의 저장 위치 막기, (2) `enter_code`와 `save_login` 가로채기(1.4절), (3) `fill` 가로채기(`intercept_core_fill`), (4) 가로채기가 꺼진 `fill`과 handle 있는 `enter_code`에 대한 11.13절의 범위 확인(`scope.check_direct_fill`), (5) Bitwarden `unlock` 가로채기다. 저장된 로그인의 `fill`이나 `enter_code`가 (1)~(4) 가운데 어디서 막히든 `login_use` 줄은 하나다(`via` `core_blocked`, `reason`은 (1)이면 `store_policy.core_block_reason`의 `store_disabled`나 `config_error`, (2)와 (3)이면 `direct_call_blocked`, (4)이면 범위의 낱말). 막는 답이 `browser-credentials:`으로 시작하므로 본체가 뒤이어 보내는 `post_tool_call`(상태 `blocked`)은 줄을 더 쓰지 않는다(11.12절). `list`와 `save_login`은 로그인을 쓰는 일이 아니라 줄이 없다.

| 설정 | `list` | `fill` | `save_login` | `enter_code` | 막는 답 |
|---|---|---|---|---|---|
| `[aside_vault]` (본체 로그인 저장 위치 없음) | 막음 | 막음 | 막음 | 막음 | Aside 브라우저로 로그인하라(`store_policy.CORE_BLOCK_TEXT`) |
| `[aside_vault, bitwarden]` (앱만 남음) | 막음 | 막음 | 막음 | 막음 | `browser_credentials_login`, `browser_credentials_enter_code`, 목록 도구를 쓰라(`store_policy.APP_LEFT_TEXT`) |
| `[hermes_vault, aside_vault]` | 통과 | 통과 | 통과 | 통과 | 없음. 1.4절의 `intercept_core_*` 설정과 11.13절의 범위가 그다음에 돈다 |
| 틀린 값 | 막음 | 막음 | 막음 | 막음 | 설정 오류(`store_policy.config_error_text`) |

앱만 남은 프로필에서 그 앱의 로그인은 `browser_credentials_login`(사이트만 줘도 된다. 같은 사이트에 로그인이 여럿이면 결과의 `candidates`가 `handle`을 준다)과 `browser_credentials_enter_code`로 쓰고, 무엇이 저장돼 있는지는 목록 도구(설정으로 걸러진다)로 본다.

**로그인 도구와 코드 입력 도구(이음매 1).** `browser_credentials_login`과 handle을 준 `browser_credentials_enter_code`는 값을 풀기 전에 로그인이 있는 저장 위치를 본다(`scope.Gate.store_refusal`, 11.13절의 범위보다 먼저). 그 저장 위치가 설정에 없으면 `refused`/`store_disabled`, 설정이 틀리면 `refused`/`config_error`다. 사이트로 고를 때는 설정 밖 저장 위치의 로그인을 후보에서 먼저 빼고, 남는 로그인이 없으면 `store_disabled`다. 어느 경우든 본체 채우기와 코드 입력은 불리지 않고 `login_use` 줄 하나가 남는다. 대화에 묶인 호출이면 대화에 한 줄 알린다(`scope.NOTICE`). 앱만 남은 프로필에서 이 도구들이 Hermes vault의 로그인을 풀지 않는 것도 이 확인이다. handle이 없는 `browser_credentials_enter_code`(사람에게 코드를 묻는 길)는 위 표의 `otp_code` 규칙을 따른다.

**한계.** 이 제한은 실수와 웹 페이지에 심긴 지시를 막는다. 에이전트의 터미널은 같은 Mac 사용자로 돌기 때문에 설정 파일과 저장 위치를 직접 건드릴 수 있다.

### 11.15 남은 세션과 `/browser-credentials logout` (`browser_credentials/sessions.py`)

로그인한 뒤 남는 세션(쿠키)이 어디에 있는지 목록에 보이고, 사용자가 사이트 단위로 지운다. 쿠키 값은 읽지 않는다.

**목록의 "남은 세션" 덩어리.** 목록 조회(11.10절)의 결과에 최상위 칸 `sessions`가 더해진다. 도구 결과와 명령 글이 같은 자료에서 나온다. 칸은 허용 목록(`sessions.public_block`)만 지난다.

- `aside`(Aside 브라우저): `status`(`ok`, `not_set_up`, `unavailable`), `reason`(`aside_not_found`, `no_browser_profile`, `internal_error`), `sites`. `sites`는 이 프로필 목록의 로그인 줄(본체 로그인 백엔드와 Aside 금고, `enabled_stores`로 거른 것)에 나온 사이트마다 하나다. `--site`(도구의 `site`)를 쓰면 그 사이트 하나다. 사이트마다 Aside 브라우저 프로필별로 `profile`(프로필 이름), `status`(`ok`, `unavailable`), `count`(살아 있는 쿠키 수), `no_expiry`(만료 없는 세션 쿠키 수), `latest_expiry`(만료가 있는 쿠키 가운데 가장 늦은 만료, 지역 시각 `YYYY-MM-DD HH:MM`)를 준다. 이미 만료된 줄은 세지 않는다.
- 브라우저 프로필은 Aside 홈의 `accounts.json` `profileAccountBindings`에서 얻는다(`sessions.browser_profiles`). 프로필 이름은 그 앱 계정에 프로필이 하나일 때 `aside --account uN host profiles --json`의 `label`이고, 아니면 폴더 이름이다.
- 쿠키 파일은 `<Aside support 폴더>/<프로필 폴더>/Cookies`(Chromium 형식 sqlite)이고 `mode=ro`로 연다. 읽는 칸은 `host_key`와 `expires_utc` 둘뿐이다(`select host_key, expires_utc from cookies`). 값 칸 이름은 `sessions.py`에 한 번도 나오지 않고, 시험이 그것을 grep으로 확인한다. 파일이 없거나 열리지 않으면(잠김, 다른 형식) 그 프로필만 `unavailable`이고 목록의 나머지는 그대로 나온다.
- `files`(쿠키 파일): 설정 `session_files`에 적힌 파일만이다. 항목마다 `id`, `name`(파일 이름만, 경로는 넣지 않는다), `site`, `jobs`(쓰는 예약 작업 이름), `status`(`ok` 또는 `missing`), `saved_at`(수정 시각)이다. 파일은 `lstat`만 하고 열지 않는다. 링크나 폴더는 `missing`이다.
- `hermes_browser_kept`: 이 프로필의 Hermes 브라우저가 고정 프로필 폴더(본체 설정 `browser.user_data_dir`, `tools/browser_session_cloud.py`의 `user_data_dir`)를 쓰면 참이다. 모르면 `null`이다. 참이면 명령 글에 "쿠키가 보관됩니다" 한 줄이 나온다. 설정이 비어 있으면 본체 브라우저는 열 때마다 새 폴더를 쓰고 닫을 때 지운다(`tools/browser_launcher.py`의 `_default_user_data_dir`, `_forget`). 시험 `tests/test_core_browser_cookies.py`가 이 동작을 확인한다(본체를 불러올 수 있을 때만).

**사이트와 쿠키 호스트를 맞추는 규칙** (`sessions.cookie_matches`). 목록이 세는 규칙과 `logout`이 지우는 규칙은 이 하나다. 사이트는 호스트 이름, `호스트:포트`, `http(s)://` 주소로 받고 호스트만 쓴다(`sessions.parse_site`). 쿠키에는 포트가 없으므로 포트는 버린다. 대소문자와 끝의 점은 무시한다.

| 쿠키 `host_key` | 사이트 | 맞음 |
|---|---|---|
| `example.com` | `example.com` | 예 |
| `.example.com` | `example.com` | 예 |
| `app.example.com` | `example.com` | 예 |
| `.app.example.com` | `example.com` | 예 |
| `.example.com` | `app.example.com` | 예 |
| `example.com` | `app.example.com` | 아니오 |
| `other.example.com` | `app.example.com` | 아니오 |
| `badexample.com` | `example.com` | 아니오 |
| `127.0.0.1` | `127.0.0.1` | 예 |
| `127.0.0.10` | `127.0.0.1` | 아니오 |

같은 호스트와 그 하위 도메인의 쿠키가 맞는다. 사이트의 상위 도메인 쿠키는 점으로 시작하는 도메인 쿠키(브라우저가 그 사이트에 보내는 쿠키)일 때만 맞는다. 그래서 `logout app.example.com`은 `.example.com` 쿠키도 지우고, 그 쿠키를 함께 쓰는 형제 사이트도 다시 로그인해야 할 수 있다. 답과 미리 보기가 그 개수를 상위 도메인 이름과 함께 알린다(아래 3번과 4번). 이름표가 하나뿐인 상위(`.com`)는 맞추지 않는다. IP 주소 사이트에는 상위 도메인이 없다(`sessions.parent_domains`).

한계: 이 명령은 적은 사이트에 맞는 쿠키만 지운다. 로그인을 다른 도메인의 로그인 제공자가 해 주는 사이트(회사 계정 통합 로그인 등)는 그 사이트의 쿠키를 지워도 제공자 쪽 쿠키가 남는다. 제공자 쪽 쿠키가 남아 있으면 비밀번호 없이 다시 로그인될 수 있다. 위 규칙에서 제공자 호스트(`idp.provider.example`)의 쿠키는 다른 도메인의 사이트(`app.example.com`)에 맞지 않는다. 그래서 로그인 상태를 끝내려면 제공자 사이트도 따로 `logout`해야 한다. 제공자의 쿠키가 여러 하위 호스트에 나뉘어 있으면 그 상위 도메인(`provider.example`)으로 부르면 하위 호스트의 쿠키가 모두 맞는다.

**명령 `/browser-credentials logout <사이트> [--confirm]`** (Slack에서는 `!browser-credentials logout`). 에이전트 도구로는 만들지 않는다. 등록된 어느 도구의 인자에도 세션이나 쿠키를 지우는 칸이 없다(시험이 확인한다). 속은 에이전트가 예약 작업의 세션을 지우는 길을 열지 않기 위해서다. 설정 `owners`가 있으면 그 사용자만 이 명령을 쓴다(`--confirm`을 기다리는 미리 보기 포함, 11.13절의 명령 표). `session_logout` 줄의 `requester`는 다른 사건과 같은 꼴이다(예약 작업 안에서 불렸으면 `cron` 칸이 붙는다).

1. 설정 `session_files`에 그 사이트의 쿠키 파일이 있고(`lstat`로 일반 파일) `--confirm`이 없으면 아무것도 지우지 않는다. 지울 것(Aside 브라우저 쿠키 수, 파일 이름)과 멈출 예약 작업(`jobs`)을 보여 주고, 지울 쿠키 가운데 상위 도메인 쿠키가 1개 이상이면 상위 도메인 이름과 개수, 같은 도메인의 다른 사이트도 다시 로그인해야 할 수 있다는 한 줄을 더하고(쿠키 파일에서 센다, `sessions.aside_parent_cookies`), `--confirm`을 붙인 명령을 알려 준다. 이때 로그 줄은 없다.
2. 그 밖이면 Aside 브라우저 쿠키를 지운다. 설정 `aside_cookie_logout`이 `false`이면 지우지 않고 꺼져 있다고 답한다(기본값은 켬, 14.5절의 실측).
3. 지우기는 브라우저 프로필마다 `aside --account <계정> repl` 문장 하나다(`sessions.logout_statement`). 11.9절의 문장과 같은 방식이다. 한 줄과 EOF만 보내고(`exit` 줄 없음, `aside.run_statement`), 문장은 자기가 연 `about:blank` 탭만 쓰고 `finally`에서 닫는다. 문장은 브라우저 안에서 `Storage.getCookies`로 그 프로필의 쿠키를 받고, 위 규칙에 맞는 쿠키만 `Network.deleteCookies`(이름, 정확한 도메인, 경로, 있으면 `partitionKey`)로 하나씩 지운 뒤, 다시 받아 남은 수를 센다. 출력은 표식 `M_MATCHED`, `M_DELETED`, `M_PARENT`, `M_LEFT`, `M_DONE:ok`(또는 `M_ERR`)뿐이고 쿠키 이름, 도메인, 내용은 찍지 않는다. `M_PARENT:<번호>_<개수>`는 사이트의 상위 도메인(`sessions.parent_domains`, 가까운 것부터)마다 한 줄이고, 지운 쿠키 가운데 그 상위 도메인의 도메인 쿠키 수다. 상위 도메인 이름은 문장에 넣은 목록의 번호로만 가리킨다. 규칙의 JavaScript 사본(`sessions.match_js`)은 위 표와 같은 시험 표로 node에서 확인한다. 문장은 금고 화면 작업과 같은 잠금 파일(`<Hermes 루트>/secure-input/aside.lock`)을 잡고 돈다.
4. 한 프로필의 결과는 종료 코드 0, 시한 안, `M_ERR` 없음, `M_DONE:ok` 정확히 한 번, `M_DELETED`와 `M_LEFT`가 각각 숫자 하나, `M_PARENT`가 상위 도메인마다 정확히 한 줄(상위 도메인이 없는 사이트는 0줄)일 때만 센다(`aside._operation`과 같은 기준). `M_LEFT`가 0이면 `ok`, 아니면 `left`, 기준을 못 넘으면 `failed`이고 개수를 세지 않는다. 답에는 지운 개수와 프로필별 개수, 확인하지 못한 프로필 이름이 나온다. 센 프로필에서 지운 상위 도메인 쿠키가 1개 이상이면 "상위 도메인 쿠키: `example.com` N개도 지웠습니다. 같은 도메인의 다른 사이트도 다시 로그인해야 할 수 있습니다." 한 줄이 더 나온다. 0개면 그 줄은 없다. 다른 Aside 작업이 잠금을 30초 넘게 잡고 있으면 지우지 않고 다시 부르라고 답한다.
5. `--confirm`이면 그 사이트의 쿠키 파일을 휴지통(`~/.Trash`)으로 옮긴다(`sessions.move_to_trash`). 영구 삭제 명령은 쓰지 않는다. 휴지통에 같은 이름이 있으면 시각을 붙인 이름으로 옮기고 덮어쓰지 않는다. 답은 그 파일을 쓰는 예약 작업이 다시 로그인할 때까지 멈춘다고 알린다.
6. 끝에 그 사이트에 저장된 로그인이 목록에 남아 있는지 한 줄로 알린다(저장소별 개수). 이 명령은 저장된 로그인을 지우지 않는다. 이 플러그인에는 자격증명을 지우는 기능이 없다.
7. 로그: 12절의 `session_logout` 줄 하나.

**설정.**

| 설정 | 기본값 | 뜻 |
|---|---|---|
| `aside_cookie_logout` | `true` | `false`이면 `logout`이 Aside 브라우저 쿠키를 지우지 않는다. 목록은 그대로 센다. |
| `session_files` | 없음 | 스크립트가 저장해 둔 쿠키 파일 목록. 항목은 `id`(영문 소문자, 숫자, `_`, `-`, 40자까지), `path`(절대 경로, `~` 허용), `site`, `jobs`(예약 작업 이름 목록, 생략 가능). 틀린 항목은 그 항목만 빼고 Hermes 로그에 번호와 칸 이름만 남긴다(경로와 작업 이름은 남기지 않는다). 같은 `id`가 다시 나오면 뒤의 것을 뺀다. |

### 11.16 잠그기 도구 `browser_credentials_lock` (`browser_credentials/vault_tools.py`)

- 인자: `target`(필수. `"keychain"`, `"bitwarden"`, `"aside"`), `aside_vault`(`aside`일 때 잠글 금고 하나의 8자 식별자. 이 Mac의 Aside 금고가 둘 이상이면 필수). 프로필 인자는 없다. 늘 세션 프로필이다.
- 도구 설명문(`vault_tools.LOCK_DESCRIPTION`)은 사용자가 잠그라고 할 때만 부르라고 말한다. 잠근 뒤에는 그 저장 위치를 읽는 명령과 로그인이 `browser_credentials_unlock`을 다시 부를 때까지 실패한다.
- `keychain`: 세션 프로필의 키체인 파일 `hermes-<프로필>`만 잠근다. 먼저 읽기 전용 잠김 점검(`plugin.LOCK_PROBE`, 파일을 열지 않고 창도 띄우지 않는다)으로 상태를 읽는다. 이미 잠겼으면 `already_locked`, 파일이 없으면 `no_keychain`이다. 열려 있으면 `stores/keychain_file.lock`(`security lock-keychain`)을 부르고 같은 점검으로 다시 읽는다.
- `bitwarden`: 본체가 이 프로필의 Bitwarden 세션을 쥐고 있지 않으면(`agent.vault_backends.unlock.is_unlocked`가 거짓) `already_locked`다. 쥐고 있으면 본체 `unlock.lock("bitwarden")`로 세션 열쇠를 지우고 `bw lock --nointeraction`(시한 30초, `BW_LOCK_TIMEOUT_S`)을 부른 뒤 `is_unlocked`와 `bw status`를 다시 읽는다. `bw`가 없어도 본체의 세션은 지웠으므로 `locked`와 `reason` `bw_not_found`로 답한다.
- `aside`: 금고 하나만 잠근다. 금고가 여럿인데 `aside_vault`가 없으면 `failed`/`pick_vault`와 `vaults` 목록으로 답하고 아무것도 잠그지 않는다. 금고 화면의 잠김 점검(11.9절과 같은 구조 점검)이 `unlocked`일 때만, 그 금고의 브라우저 프로필에 있는 확장 프로그램에 확장 자신의 잠그기 메시지(`chrome.runtime.sendMessage({command: "lockVault"})`, 확장의 도구 메뉴와 잠그기 단축키가 쓰는 처리기)를 보낸다(`aside.try_lock`). 화면 글자나 버튼 이름은 쓰지 않는다. 메시지는 그 브라우저 프로필의 확장에만 가므로 다른 프로필의 금고는 건드리지 않는다. 보낸 뒤 새 금고 화면에서 상태를 다시 읽는다. 이미 잠겼으면 `already_locked`, 기기 인증 방식이면 `failed`/`native_auth`다. 감사 기록의 `kind`는 `aside_lock`, `detail.vault`는 금고 식별자다.
- 그 밖의 값: 스키마의 `enum`에 없다. 들어오면 `failed`/`unknown_target`이다.
- 결과(JSON, 값 없음): `{"success", "target", "status", "reason", "state_after", "keychain_file" 또는 "cli_status", "note", "browser_credentials": {"request_id": null}}`.
  - `status`: `locked`(이번에 잠갔다), `already_locked`, `no_keychain`, `unavailable`, `failed`.
  - `state_after`: 잠근 뒤 다시 읽은 상태. `locked`, `unlocked`, `unknown`. `success`는 `state_after`가 `locked`일 때만 참이다.
  - `reason`: `null`, `unknown_target`, `store_disabled`, `config_error`, `keychain_unavailable`, `keychain_timeout`, `bw_not_found`, `bw_failed`, `bw_timeout`, `still_unlocked`, (aside) `pick_vault`, `unknown_vault`, `aside_not_found`, `aside_not_running`, `no_vault_account`, `native_auth`, `aside_state_unknown`, `busy`.
  - `keychain_file`은 `target`이 `keychain`일 때, `cli_status`(`bw status`의 낱말 또는 `null`)는 `bitwarden`일 때 있다.
- 감사 로그: 잠그기마다 `vault_unlock` 줄 하나(12절). `kind`는 `keychain_lock` 또는 `bitwarden_lock`이다. `target`이 맞지 않으면 쓰지 않는다.
- 설정 `enabled_stores`(11.14절)가 그 저장 위치를 빼면 `failed`/`store_disabled`(설정 오류이면 `config_error`)이고 아무것도 잠그지 않는다.

### 11.17 사람 확인 도구 `browser_credentials_human_check`와 화면 캡처 (`browser_credentials/human_check.py`, `browser_credentials/screen_capture.py`)

로그인 도구는 제출까지만 한다. 그 앞이나 뒤에 2차 인증 화면이 나오면 에이전트는 멈추지 않고 사람에게 넘긴다.

| 경우 | 에이전트가 부르는 도구 | 사람이 보는 것 | 결과가 말하는 다음 행동 |
|---|---|---|---|
| 인증 키가 없는 일회용 코드 칸 | `browser_credentials_enter_code` | 화면 캡처 메시지 한 건(`initial_comment` "코드를 요구하는 화면입니다.")과 그 아래 코드 입력 링크 카드. 카드의 단추 바로 앞에 "바로 위 화면 캡처를 보고 코드를 입력하세요." 줄이 있다 | 기존과 같다. 결과에 `capture` 칸이 더해진다 |
| 휴대폰 번호 승인 | `browser_credentials_human_check`, `check` `device_approval` | 화면 캡처와 에이전트가 쓴 한 줄 | `next_action` `wait_for_page_change` |
| 캡차, 그 밖에 사람만 할 수 있는 일 | `browser_credentials_human_check`, `check` `captcha` 또는 `other` | 화면 캡처와 에이전트가 쓴 한 줄 | `next_action` `wait_for_chat_reply` |

- 인자: `check`(필수. `device_approval`, `captcha`, `other`), `question`(필수. 한국어 한 줄 1자에서 300자), `target`(`browser` 또는 `preview`, 기본 `browser`).
- 결과(JSON, 값 없음): `{"success", "status", "reason"?, "check", "capture", "next_action", "note", "capture_file"?, "browser_credentials": {"request_id": null}}`. 도구는 기다리지 않고 바로 돌아온다.
  - `status`: `asked` 또는 `not_asked`. `not_asked`의 `reason`: `bad_question`(빈 글이거나 300자 초과), `no_channel`(글을 올리지 못함), `store_disabled`, `config_error`.
  - `capture`: `attached`(캡처를 질문과 함께 올림), `file`(Slack이 아닌 대화. `capture_file`에 캡처 파일의 절대 경로가 오고 `note` 끝에 `human_check.NOTE_NOT_SLACK`이 붙는다), `skipped_plain_secret`(화면에 평문 비밀번호가 보여 찍지 않음), `failed`(찍거나 올리지 못함. `target` `preview`도 이것이다). 캡처가 없어도 질문은 올리고 `status`는 `asked`다.
  - `next_action`과 `note`는 13절의 `human_check.NOTES` 문장이다.
- 캡처(`screen_capture.capture`): 플러그인이 `ctx.dispatch_tool("browser_exec", ...)`로 찍는다(시한 20초, 긴 변 1800픽셀). 같은 호출이 먼저 페이지 안에서 평문 비밀번호가 보이는지 참과 거짓으로만 본다. 보이는 입력칸 가운데 값이 있고, `type`이 `password`가 아니고, `data-bc-secret` 표시(로그인 도구가 화면을 읽을 때 비밀번호 칸에 붙인다)나 `autocomplete` `current-password`/`new-password`가 있는 칸이 하나라도 있으면 찍지 않는다. 가려진 비밀번호 칸이 보이는 화면은 찍는다.
- 파일은 플러그인 상태 폴더의 `captures/<무작위 32자>.png`(0600)다. 올린 뒤 지운다. `file`인 경우는 남기고, 다음 캡처와 플러그인이 내려갈 때 10분이 지난 파일을 지운다.
- 코드 링크 앞의 캡처는 `browser_credentials_enter_code`를 거칠 때만 찍는다. 본체 `browser_vault enter_code`는 이 플러그인의 `pre_tool_call`이 막는다.

### 11.18 저장된 값 읽기 막기와 가리기 (`browser_credentials/read_guard.py`, `browser_credentials/redaction.py`)

두 겹이다. 막기는 `pre_tool_call`이 도구 호출을 실행 전에 보고, 저장된 값이 도구 결과로 나올 호출을 막는다. 가리기는 `transform_terminal_output`과 `transform_tool_result`가 모든 도구 결과에서 플러그인이 아는 값과 같은 글자를 `«redacted:browser-credentials»`(`redaction.MASK`)로 바꾼다. 설정 `intercept_stored_value_reads`(기본 참)가 막기를, `redact_stored_values`(기본 참)가 가리기를 켜고 끈다(1.4절).

- 판정하는 도구: `terminal`(포그라운드와 백그라운드, `command`), `process_manage`의 `write`와 `submit`(`data`), `execute_code`(코드 글에 읽기 꼴이나 보호 경로 글이 있으면 막는다), `read_file`(경로가 보호 경로이거나 그 아래), `search_files`(시작 경로가 보호 경로이거나 그 아래), `browser_exec`와 `browser_cdp`(Aside 금고 확장 주소가 있으면 막는다). 그 밖의 도구는 가리기만 받는다. 플러그인 자신의 도구 8개는 막지 않는다.
- 읽기 꼴: `security find-generic-password`/`find-internet-password`에 `w`나 `g`가 든 옵션, `security dump-keychain -d`, `bw get password|item|totp|notes|attachment|send`, `bw list items|sends`, `bw unlock`, `bw export`, `bw serve`, 보호 경로를 인자로 받는 명령(내용을 내지 않는 명령 `ls`, `stat`, `wc`, `shasum`, `grep -c` 등은 뺀다), Aside 금고 확장 주소가 든 `aside` 명령.
- 보호 경로: 각 프로필 홈과 Hermes 루트의 `.env`, `auth.json`, `vault/`, Bitwarden CLI 데이터 폴더(`BITWARDENCLI_APPDATA_DIR`이 있으면 그것도), Aside 금고 데이터와 캐시 폴더, `~/Library/Keychains/`와 플러그인의 키체인 폴더. 훅이 불릴 때마다 계산한다.
- 셸 판정: 값을 내는 단계가 맨 바깥 파이프라인의 마지막이면 막는다(`printed`, 변수이면 `var_printed`, 경로이면 `path`). 값을 파일로 보내면 `to_file`, `bw export`와 `bw serve`와 `dump-keychain -d`는 `always`다. 풀지 못하는 꼴(여기 문서, `eval`, `bash -c`, `xargs` 등)에 읽기 꼴이나 보호 경로 글이 있으면 `unparsed`로 막는다. 값을 변수에 담아 다른 프로그램에 넘기거나, 출력 명령이 아닌 프로그램에 파이프로 넘기거나, `/dev/null`로 보내는 명령은 통과한다.
- 막을 때 `{"action": "block", "message": <13절의 read_guard.BLOCK_MESSAGE, {reason}은 위 낱말>}`을 돌려준다. Hermes 로그에는 도구 이름과 낱말만 한 줄 남는다. 명령 글은 남기지 않는다.
- 가릴 값: (1) 통과시킨 명령 안의 글자 그대로의 키체인 읽기를 결과가 처음 지나가는 훅에서 `/usr/bin/security`로 한 번 다시 읽어 배운다(시한 5초). (2) 본체가 Bitwarden 세션을 쥐고 있을 때 `bw get password <글자 그대로의 id>`. (3) 프로필 홈과 Hermes 루트의 `.env`에서 이름에 `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `PASSWD`, `CREDENTIAL`이 든 줄의 8자 이상 값. 값은 프로세스 메모리에만 있고(프로필 홈마다 256개까지), 파일과 로그에 쓰지 않는다. 5자 이하 값은 가리지 않고, 6자와 7자는 앞뒤가 영문자, 숫자, `_`가 아닐 때만, 8자 이상은 어디서든 가린다.
- 두 `transform_*` 훅은 바꾼 것이 없으면 `None`을 돌려준다. 훅이 시간을 넘기거나 오류를 내면 Hermes는 가리지 않은 결과를 넘긴다. 다른 플러그인이 같은 훅에서 먼저 글을 돌려주면 이 플러그인의 가리기는 쓰이지 않는다.
- 막지 못하는 꼴과 새로 막히는 평범한 명령은 README의 "막지 못하는 것"과 "문제 해결" 절에 있다.

## 12. 로그 (`<대상 프로필 폴더>/logs/secure-input.jsonl`, 0600)

모든 줄의 칸: `ts`(시간대 있는 ISO 8601), `event`, `request_id`, `path_fp`(토큰 sha256의 앞 16진수 8자), `requester`(다섯 칸 모두), `purpose`, `kind`, `label`, `target_profile`, `storage`(`{"type": "env", "env_var"}`, `{"type": "vault", "origin"}`, `{"type": "keychain", "service", "account"}`, `{"type": "browser_page", "site"}`, `{"type": "keychain_file", "keychain_file": "hermes-<프로필>"}`, `{"type": "bitwarden"}`, `{"type": "aside"}`, `{"type": "inventory"}`, `{"type": "session"}` 가운데 하나. `keychain_file`은 `keychain_password`와 `keychain_unlock`이고, `bitwarden`은 `bitwarden_unlock`, `aside`는 `aside_unlock`이다. `aside`에는 금고 계정 이메일과 식별자를 넣지 않는다), `stores`(요청 명세의 저장소 줄마다 `store`, `selected`, `by`, `reason`, `needed`와 이름 칸: 변수 이름, 사이트 주소, 또는 service와 account), `detail`.

| 줄 | `detail` |
|---|---|
| `created` | `port` |
| `opened` | 없음 |
| `submitted` | `attempt` |
| `saving` | `stores`(켠 저장소 이름) |
| `saved` | `stores`(저장소마다 `store`, `saved`, `replaced`, `error`, 키체인이면 `main_touched`, `main_created`, `tmp_left`), `partial`, 보류된 끝 사유가 있었으면 `deferred`(`"expired"` 또는 `"cancelled"`). 아이디, 값, 지운 항목 번호는 쓰지 않는다. |
| `delivered` | 없음 |
| `failed` | 실패한 제출이면 `error_code`, `attempt`, `final`(그리고 저장 실패이면 `stores`). `store_unavailable`이면 `stores`가 쓸 수 없는 저장소와 사유다. 저장 중 두 번째 제출이면 `error_code` `saving_in_progress`, `final` false. 결과를 몰라 끝났으면 `reason`(`store_timeout` 또는 `no_result`)과 `stores`, `partial`. 부모가 쓰면 `reason: child_exited`. |
| `expired` | `reason`. 쓰기 단계에 들어간 뒤이면 `stores`. |
| `cancelled` | `reason`(`user_cancelled`, `parent_gone`, `terminated`). 쓰기 단계에 들어간 뒤이면 `stores`. |
| `cleanup` | `by`(`server` 또는 `launcher`), `serve_removed` |
| `vault_unlock` | `target`(`bitwarden` 또는 `aside`), `vault`(Aside 금고 식별자 8자, Bitwarden이거나 정할 수 없으면 `null`), `via`(`keychain`, `link`, `null`), `result`(도구 결과의 `status`), `reason`(도구 결과의 `reason`, 없으면 `null`). 열기 줄은 이 다섯 칸뿐이다. 잠그기 줄(11.16절)은 `target`이 `keychain`이나 `bitwarden`이고, `vault`와 `via`는 `null`이며, `state_after`가 더 있다. |
| `inventory` | `entry`(`tool` 또는 `command`), `filtered`(`stores`나 `site` 인자를 썼는지 참/거짓만. 인자가 맞지 않아 아무것도 읽지 않았을 때도 참), `stores`(이 프로필의 저장소 줄마다 `store`, `status`, `count`. Aside 줄은 8자 `vault`도. 인자가 맞지 않았으면 빈 목록), `other_profiles`(프로필마다 `profile`과 저장소별 `count`, 키체인 파일은 `exists`). 이 네 칸뿐이다. 사이트, 아이디(가린 것도), 변수 이름, 키체인 항목 이름, `site` 인자의 값은 쓰지 않는다. |
| `login_use` | `handle`(본체 목록의 handle, 모르면 `null`), `identifier_masked`(11.10절의 가린 꼴), `outcome`(11.11.1절의 낱말), 있을 때 `reason`이나 `human_check`, `via`(11.12절), `store`(로그인이 있는 저장 위치: `hermes_vault`나 본체 로그인 백엔드 이름, 모르면 `null`). 0.8.0 로그인 도구 줄에는 `fields_cleared`가 없다(0.7.0 줄에는 있을 수 있고, 읽을 때 무시한다). 직접 호출 줄은 `action`(`fill`, `enter_code`)과, `handle`이 목록에 없을 때 `unknown_handle`(참). 본체 결과로 정한 줄은 본체 낱말이 있을 때 `core_error`. 비밀번호, 일회용 코드, 가리지 않은 아이디, 쿼리가 붙은 주소는 쓰지 않는다. |
| `scope_change` | `change`(`initial`, `apply`, `allow_user`, `allow_job`, `deny_user`, `deny_job`, `clear`, `approval_on`, `approval_off`), 한 로그인을 바꾸면 `identifier_masked`, `store`, `place`(더하거나 뺀 곳, 없으면 `null`), `allow`(바꾼 뒤 쓸 수 있는 곳, 정하지 않았으면 `null`), `approval_required`. `apply`는 `logins`(로그인마다 `site`, `identifier_masked`, `store`, `allow`). 값과 가리지 않은 아이디는 쓰지 않는다(11.13절). |
| `session_logout` | `site`(지운 사이트의 호스트), `aside_status`(`ok`, `partial`, `failed`, `not_set_up`, 설정으로 꺼졌으면 `off`), `aside_cookies`(지운 Aside 브라우저 쿠키 수, 꺼졌으면 `null`), `session_files`(휴지통으로 옮긴 쿠키 파일 수). 이 네 칸뿐이다. 쿠키 이름과 값, 파일 이름과 경로, 예약 작업 이름은 쓰지 않는다. `kind`는 `session_logout`, `storage`는 `{"type": "session"}`, `request_id`, `path_fp`, `purpose`, `label`은 `null`, `stores`는 빈 목록, `requester`는 `user`다(`sessions.logout_command`, `audit.write_unbound`). `--confirm`을 기다리느라 아무것도 지우지 않은 호출은 줄을 쓰지 않는다. |

**`login_use` 줄** (`browser_credentials/usage.py`, `audit.write_unbound`). 저장된 로그인을 채우려 할 때마다 세션 프로필의 로그에 한 줄이다(11.12절). `request_id`, `path_fp`, `purpose`, `label`은 `null`, `kind`는 `login`, `storage`는 `{"type": "vault", "origin": <로그인의 저장 주소. 로그인을 고르지 못했으면 site 인자의 origin이나 호스트, 그것도 없으면 null>}`, `stores`는 빈 목록, `target_profile`은 세션 프로필, `requester`는 도구를 부른 쪽(예약 작업이면 `cron`이 붙는다)이다.

**`inventory` 줄** (`plugin.BrowserCredentials._inventory_audit`, `audit.write_unbound`). 목록 조회(11.10절)를 부를 때마다 세션 프로필의 로그에 한 줄이다. `request_id`, `path_fp`, `purpose`, `label`은 `null`, `kind`는 `inventory`, `storage`는 `{"type": "inventory"}`, `stores`는 빈 목록, `requester`는 도구면 `agent`, 명령이면 `user`다. 줄을 쓰지 못해도 결과는 바뀌지 않고 Hermes 로그에 경고 한 줄(예외의 종류만)이 남는다.

`saved` 줄 `detail.stores`의 Aside 금고 줄(`store: "aside_vault"`)에는 `unlocked_via`가 더 있다. 그 저장이 9.4절 1번에서 잠긴 금고를 키체인 값으로 열었으면 `"keychain"`, 아니면 `null`이다.

**`vault_unlock` 줄** (`browser_credentials/vault_unlock.py`의 `_audit_unlock`, `browser_credentials/audit.py`의 `write_unbound`). 도구 `browser_credentials_unlock`이 `target` `bitwarden`이나 `aside`로 끝날 때마다 한 줄이다. 두 `target` 모두이고, 명령 `bitwarden-unlock`, `aside-unlock`으로 부른 때도 같다. `target`이 `bitwarden`, `aside`가 아니면(`unknown_target`) 쓰지 않는다. 줄은 세션 프로필의 로그에 간다. 칸은 위의 모든 줄과 같고 열기 줄의 값은 다음과 같다. `request_id`는 링크를 보냈으면 그 요청(`bitwarden_unlock` 또는 `aside_unlock`)의 id이고 아니면 `null`이다. `path_fp`는 `null`, `requester`는 도구를 부른 쪽(명령이면 사용자), `purpose`는 쓴 목적 문구(정하지 못했으면 `null`), `kind`는 `bitwarden_unlock` 또는 `aside_unlock`, `label`은 "Bitwarden 잠금 해제" 또는 "Aside 금고 잠금 해제", `target_profile`은 세션 프로필, `storage`는 `{"type": "bitwarden"}` 또는 `{"type": "aside"}`, `stores`는 빈 목록이다.

- `via`: Aside는 도구 결과의 `via` 그대로다(11.9절). Bitwarden은 링크를 보냈으면 `link`, 아니면 `null`이다.
- `vault`(Aside): 링크로 사람이 고른 금고, 그렇지 않으면 이번에 키체인 값으로 연 금고가 하나일 때 그 금고, 그렇지 않으면 대상 금고 계정이 하나일 때 그 금고다. 그 밖(대상이 여럿이고 하나로 정할 수 없음, 1번에서 끝남)은 `null`이다.
- 비밀번호, API 키, 세션 토큰, 금고 계정 이메일과 실제 id, 키체인 항목 이름(service, account, 허용 목록 id)은 쓰지 않는다.
- 줄을 쓰지 못해도(I/O 실패, 그 밖의 예외) 도구 결과는 바뀌지 않는다. Hermes 로그에 경고 한 줄(사유의 종류만)이 남는다.

**잠그기 줄** (`browser_credentials/vault_tools.py`의 `_audit_lock`). 잠그기 도구 `browser_credentials_lock`(11.16절)은 `target`이 `keychain`이나 `bitwarden`인 호출마다 같은 `vault_unlock` 종류의 줄 하나를 세션 프로필의 로그에 쓴다. `target`이 그 밖의 값(`aside` 포함, `unknown_target`)이면 쓰지 않는다. `request_id`와 `purpose`는 `null`이다. `kind`는 `keychain_lock` 또는 `bitwarden_lock`, `label`은 "키체인 잠그기" 또는 "Bitwarden 잠그기", `storage`는 `{"type": "keychain"}` 또는 `{"type": "bitwarden"}`이다. `detail`은 `target`(`keychain` 또는 `bitwarden`), `vault`(`null`), `via`(`null`), `result`, `reason`, `state_after`다.

`keychain_password`와 `keychain_unlock`의 줄은 같은 칸을 쓰고 `stores`는 빈 목록이다. 비밀번호와 그 길이는 쓰지 않는다. 틀린 비밀번호는 `failed` 줄에 `error_code: "wrong_password"`로 남는다. `keychain_state_changed`와 `keychain_missing`은 `failed` 줄에 `error_code: "store_unavailable"`, `reason`으로 남는다. `saved` 줄의 `detail`에는 `action`이 더 있다.

로그에는 로그인 아이디를 쓰지 않는다. 요청을 만들 때의 점검이 가져온 아이디 목록(6.1절)도 쓰지 않는다. `browser_credentials_check`(11.1절)와 링크를 만들기 전의 거절(11.2절)은 로그 줄을 쓰지 않는다.

요청을 끝내는 줄(`saved`, 요청을 끝낸 `failed`, `expired`, `cancelled`)의 `detail`에는, 그 요청의 저장이 키체인에 무언가 남겼을 수 있으면 6.3절의 `keychain_left`가 더 있다.

저장 위치 쪽 실패로 요청을 그 자리에서 끝낸 줄(6.3절 "끝낼지 열어 둘지"의 (ㄴ))은 `failed`이고 `detail`에 `error_code`(`store_failed`, 키체인 파일 종류이면 `store_unavailable`), `stores`, `reason`(그 저장 위치 쪽 낱말)이 있다. 이 줄은 `final` 칸이 없는 끝 줄이고, 실패한 제출의 `failed`(`final: false`) 줄을 따로 쓰지 않는다. 부모에게 가는 `attempt_failed` 줄(11절)은 로그에 쓰지 않는다. 같은 제출의 `failed`(`final: false`) 줄이 이미 있기 때문이다.

사용자가 화면에서 프로필을 바꾸면 저장에 관한 줄(`saving`, `saved`, 저장 실패의 `failed`)은 고른 프로필의 로그에도 간다. 그 줄의 `target_profile`은 고른 프로필이고 `detail.requested_profile`은 원래 프로필이다.

## 13. 고정 문장

여러 곳이 글자 그대로 써야 하는 문장이다. 그 밖의 문장은 화면(`ui/src/lib/copy.ts`)과 도구(`browser_credentials/plugin.py`)가 정한다.

**Slack 결과 메시지의 구분.** 결과 문장("저장 완료: ...", "일부만 저장: ...", "만료: ... (<종류> '<이름표>')" 등) 뒤에 이 절의 메모 문장(키체인 문장, 임시 항목 문장, Aside 금고 줄의 문장)이 이어지면, 결과 문장이 마침표로 끝나지 않았을 때 마침표를 하나 찍고 한 칸 띄운 뒤 메모 문장을 붙인다(`notify._then`). 저장 위치(.env, Hermes vault, Aside 금고, Mac 키체인)에 관계없이 같은 규칙이다. 메모가 없으면 결과 문장은 그대로다. 예: `저장 완료: https://admin.example.invalid 로그인, 프로필 default; https://admin.example.invalid 로그인, Aside 금고 1a2b3c4d. Aside 금고 1a2b3c4d(example-profile)에 로그인을 넣었습니다.` 이 문장은 결과 메시지의 맨 위 `text`(알림, 화면 읽기 프로그램, 블록을 못 그리는 화면)와 글 메시지(CLI, Desktop, 다른 메신저)에 그대로 쓴다. Slack 블록은 같은 낱말을 아래 "Slack 메시지의 모양"대로 줄마다 나눠 보인다.

**Slack 메시지의 모양** (`notify.build_blocks`, `notify.result_blocks`, `notify.summary_text`). 링크 메시지와 결과 메시지는 사실을 글머리 기호 목록 하나(`rich_text` 블록 안의 `rich_text_list`, `style: "bullet"`, `indent: 0`)로 보인다. 한 사실이 목록의 한 줄(`rich_text_section` 하나)이고, 줄은 굵은 이름표(`{"type": "text", "text": <이름표>, "style": {"bold": true}}`)와 그 뒤의 값(`{"type": "text", "text": "  " + <값>}`, 두 칸 띄움, `style` 없음)이다. 값은 메시지 너비를 다 쓴다. 한 글 안에서 줄바꿈 문자로 줄을 나누지 않는다.

- 에이전트가 쓴 글(이름표, 목적, 이유, 허용 목록 항목의 이름과 쓰는 곳 등)은 `style`이 없는 `text` 요소의 글로만 간다. 플러그인은 어떤 입력으로도 `link`, `user`, `usergroup`, `channel`, `broadcast`, `emoji`, `date`, `color`, `team` 요소나 `rich_text_preformatted`, `rich_text_quote`를 만들지 않는다. 굵은 요소에는 플러그인이 정한 이름표(`notify.CARD_LABELS`, `notify.RESULT_LABELS`)만 들어간다. 글은 한 줄로 편다(`notify._flat`: 줄, 문단, 제어 구분 문자를 한 칸으로). Slack은 `rich_text`의 `text` 요소 안에서 `&lt;` 같은 개체를 풀지 않으므로 이 글은 적힌 그대로 보낸다. `plain_text`, `mrkdwn` 글과 맨 위 `text`는 `&`, `<`, `>`를 `&amp;`, `&lt;`, `&gt;`로 바꿔 보낸다.
- 크기: Slack은 `rich_text`의 크기 한도를 문서에 적지 않았다. 이 플러그인은 `text` 요소 하나를 3,000자(UTF-16 단위, `notify.TEXT_ELEMENT_MAX_CHARS`, `section`의 글 한도와 같게), `rich_text` 블록 하나의 글을 모두 합쳐 12,000자(`notify.RICH_TEXT_MAX_CHARS`, `markdown` 블록의 문서상 합계 한도와 같게)로 잡는다. 크기는 모두 UTF-16 단위로 센다(머리글의 150자도). 3,000자를 넘는 값은 같은 줄 안의 `style` 없는 `text` 요소 여러 개로 이어지고, 합계를 넘기는 줄은 바로 아래의 다음 목록 블록으로 간다. 한 줄은 두 블록으로 나뉘지 않는다.
- 긴 값: 한 줄의 글(두 칸 포함)은 8,000자(`notify.VALUE_MAX_CHARS`)까지 그대로 보인다. 명세가 길이를 묶는 칸의 가장 긴 값(Aside 금고 줄의 문장, 프로필 20개 × 이모지 100자, 약 4,100)의 두 배쯤이고, 그래서 한 줄은 늘 한 블록에 들어간다. 더 긴 글(명세는 `env_var`와 `origin`의 호스트 길이를 묶지 않는다)은 앞과 끝만 보이고 뺀 자리에 `…`(`notify.CUT_MARK`)가 있다. 그러면 목록 바로 아래에 작은 회색 글(`context`) 한 줄이 그 줄의 이름표와 뺀 글자 수를 적는다(`notify.CUT_TEXT`; 이름표가 없는 줄은 "<n>번째 줄"). 이 줄은 플러그인 낱말, 이름표, 숫자뿐이고 에이전트가 쓴 글은 들어가지 않는다. 값이 이 문장이나 `…`를 흉내 내도 이 줄은 생기지 않는다. 링크 메시지, 실패한 제출로 고친 메시지, 결과 메시지가 모두 같다.
- 맨 위 `text`는 보내는 모양(이스케이프한 글)으로 4,000자(UTF-16 단위, `notify.TEXT_MAX_CHARS`)까지다. Slack의 `chat.update`는 더 긴 `text`를 받지 않고(`msg_too_long`: "The text field cannot exceed 4,000 characters") 카드가 만료된 버튼과 함께 남으며, `chat.postMessage`도 4,000자 이하를 권한다. 명세가 묶는 입력으로도 넘을 수 있다(가장 긴 것이 이모지로 쓴 일부 저장 결과, 약 8,500). 더 길면 앞과 끝을 두고 가운데에 "…(가운데 <n>자 뺌)…"(`notify.TEXT_CUT_TEXT`)를 넣는다. `&amp;` 같은 개체는 자르지 않고, 한 글자로 센다. 운영자의 `title_prefix`가 머리글 한도를 넘어 굵은 `mrkdwn` 제목이 될 때와 결과 메시지의 작은 글이 될 때도 3,000자 안에서 같은 방법으로 줄인다.
- 글자 수는 파이썬 `str`이면 무엇이든 센다. 짝 없는 서로게이트는 1이고, 두 코드 포인트로 적힌 서로게이트 쌍(JSON에서 이모지 하나)은 나누지 않는다. 그래서 어떤 글로도 메시지를 만들다 멈추지 않는다. Slack 클라이언트가 보내지 못하면 글 메시지로 대신하는 기존 경로로 간다.

- 링크 메시지: 제목은 `header` 블록이다(`plain_text`, `emoji: false`. 앞에 `title_prefix`가 붙는다. 이스케이프한 길이가 150자를 넘으면 예전처럼 굵은 `mrkdwn` 글이다). 그 아래 이 문서가 "줄"이라고 부르는 링크 메시지의 줄("이름표: ...", "목적: ...", "사이트: ...", "저장 위치: ...", "키체인 항목: ...", `Hermes가 적은 이유(<저장소>): "..."`, "저장될 프로필: ..." 등)이 차례대로 목록의 한 줄씩이 된다. 굵은 이름표는 첫 `: ` 앞의 낱말(플러그인이 정한 이름표 `notify.CARD_LABELS`)이고 값은 나머지다. 첫 낱말이 `CARD_LABELS`에 없는 줄은 한 줄 전체가 `style` 없는 글 하나다(굵은 글 없음). 실패한 제출(`notify.ATTEMPT_LINE_TEXT`)은 "실패한 제출" 이름표로 목록의 마지막 줄이다. 목록 아래에 덮어쓰기 줄(`notify.OVERWRITE_LINK_TEXT`, 굵은 `mrkdwn` 글)과 고르지 못하는 Aside 금고 줄(`notify.ASIDE_EXCLUDED_TEXT`, 작은 회색 글 `context`)이 이 차례로 있다. 둘 다 사실이 아니라 주의 문장이라 목록 밖에 둔다. 단추 바로 위에는 Funnel 줄(`context`), 시한 줄(첫 문장 굵게: "**60초 안에 열어야 하고 한 번만 열 수 있습니다.** 연 뒤 5분 안에 제출하세요."), 화면 캡처 안내(`context`, 11.17절)가 이 차례로 있고, 단추는 강조색(`style: primary`)이다.
- 링크 메시지의 맨 위 `text`(알림 미리보기 등)는 한 줄이다: `<제목> (<대상>). <여는 시한 문장>`(`notify.summary_text`). 대상은 변수 이름, 사이트 주소, 키체인 이름, 앱 이름처럼 검사된 이름이고, 없으면 괄호를 쓰지 않는다. 이름표, 목적, 이유는 넣지 않는다. **일회용 링크는 넣지 않는다**: 링크는 단추에만 있다(잠금 화면 알림에 링크가 보이지 않게). 블록을 그리지 못하는 화면에는 이 한 줄만 보이고 링크는 없다. 실패한 제출로 고친 메시지의 `text`는 이 줄 뒤에 실패한 제출 문장을 붙인다.
- 결과 메시지: 같은 모양의 목록 하나다. 첫 줄은 결과 문장의 첫 낱말("저장 완료", "일부만 저장", "만료", "거절", "취소", "실패", "전달 완료", "변경 완료", "잠금 해제 완료", 결과를 모르면 "결과")을 굵은 이름표로, 그 뒤 낱말을 값으로 둔다. 이어서 "실패"(일부만 저장의 실패한 곳), "요청"(<종류> '<이름표>'), "사유"(실패 낱말), "저장소"(결과를 모를 때의 저장 위치), 메모 문장마다 "참고", "실패한 제출"이 각각 한 줄이다(`notify.RESULT_LABELS`). 낱말은 결과 문장의 것 그대로이고 더하는 말은 없다. `title_prefix`는 목록 위의 작은 회색 글(`context`)이다. 이 모듈이 만들지 않은 결과 문장(예: `macos_login_password`의 `note`)은 "결과" 줄 하나이고, 이름표가 `RESULT_LABELS`에 없는 줄은 한 줄 전체가 `style` 없는 글 하나다.
- 글 메시지(`notify.fallback_text`)는 바뀌지 않았다: 제목, 줄마다 한 줄, 시한 줄, Funnel 줄, 끝에 "입력 페이지 열기: <링크>"가 실제 줄바꿈으로 이어진다.

| 쓰는 곳 | 문장 |
|---|---|
| 화면: 키체인 새 항목 안내 (`new_item: true`. 여는 응답의 `keychain.new_item`으로 판단한다) | 새 항목입니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 값을 보낸 뒤 그 프로그램의 설정에서 직접 확인하세요. |
| 도구 결과: 키체인 새 항목 안내 (`new_item: true`. 부모에게 가는 결과의 키체인 줄 `new_item`으로 판단한다) | 새 항목입니다. 이 항목을 읽는 프로그램은 아직 없습니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 사용자가 그 프로그램의 설정에서 확인해야 합니다. 사용자에게 두 이름을 알려 주고, 키체인 항목의 값은 읽지 마세요. |
| 화면: 키체인 덮어쓰기 안내 (`exists: true`, `overwrite_allowed: true`) | 이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다. |
| 도구 결과: `browser_credentials_check`의 `note`, 겹치는 것이 없음 (`plugin.CHECK_NONE_NOTE`) | 겹치는 값이 없습니다. |
| 목록 조회 `note`의 첫 문장, 명령 글의 끝 문단 (`inventory.NOTE`) | 결과에는 값이 없고, 로그인 아이디는 앞 두 글자 뒤를 `***`로 가렸습니다(이메일은 @ 앞부분만). |
| 목록 조회 `note`: 잠긴 로그인 백엔드 (`inventory.VAULT_LOCKED_NOTE`) | 잠긴 로그인 금고는 열지 않아 건수를 모릅니다. Bitwarden은 browser_credentials_unlock으로 연 뒤 다시 조회할 수 있습니다. |
| 목록 조회 `note`: 키체인 줄 (`inventory.KEYCHAIN_NOTE`) | 키체인은 잠겨 있어도 열지 않고 항목 이름만 읽어 셉니다(locked는 참고용). 키체인 항목에는 service와 account 이름만 있고 사이트 주소나 로그인 아이디는 없습니다(이 플러그인 항목의 account는 고정값 hermes-secure-input). |
| 목록 조회 `note`: 남은 임시 키체인 항목 (`inventory.TMP_LEFT_NOTE`) | 남은 임시 키체인 항목이 있습니다. 사용자에게 README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우라고 알리세요. |
| 목록 조회: 인자가 맞지 않음 (`inventory.ARGS_NOTE`) | stores나 site가 맞지 않아 아무것도 조회하지 않았습니다. stores는 hermes_vault, env, keychain, aside_vault와 켜진 본체 로그인 백엔드 이름(예: bitwarden)만 받고, site는 호스트 이름이나 https:// 주소로 적습니다. |
| 도구 결과: `browser_credentials_check`의 `note`, `would_overwrite`가 비지 않음 (`plugin.CHECK_OVERWRITE_NOTE`) | 이미 값이 있는 저장 위치가 있습니다: {저장소 한국어 이름 목록}. 사용자에게 덮어써도 되는지 묻고, 된다고 하면 browser_credentials_request에 overwrite=true를 넘기세요. 넘기지 않으면 요청이 만들어지지 않습니다. |
| 도구 결과: `browser_credentials_check`의 `note`, 그 사이트에 로그인이 있음 (`plugin.CHECK_LOGIN_NOTE`) | 이 사이트에 저장된 로그인이 {n}개 있습니다. 같은 아이디로 저장하면 그 로그인을 덮어씁니다. 덮어쓰려면 사용자에게 확인한 뒤 overwrite=true를 넘기세요. 넘기지 않으면 입력 페이지가 같은 아이디를 받지 않습니다. |
| 도구 결과: 링크를 만들기 전의 거절 (`plugin.WOULD_OVERWRITE_NOTE`) | 이미 값이 있어 요청을 만들지 않았습니다: {저장소 한국어 이름과 대상 이름}. 사용자에게 덮어써도 되는지 묻고, 된다고 하면 overwrite=true로 다시 요청하세요. |
| `/browser-credentials` 명령의 답: 링크를 만들기 전의 거절 (`plugin.WOULD_OVERWRITE_COMMAND_TEXT`) | 이미 값이 있어 요청을 만들지 않았습니다: {저장소 한국어 이름과 대상 이름}. 덮어쓰려면 명령 끝에 --overwrite 를 붙이세요. |
| Slack 링크 메시지: 덮어쓰는 요청 (`notify.OVERWRITE_LINK_TEXT`) | 이미 있는 값을 덮어쓰는 요청입니다: {저장소 한국어 이름 목록}. |
| 도구 결과: 저장된 줄의 `replaced`가 참 (`plugin.OVERWRITTEN_NOTE`) | {저장소 한국어 이름}의 기존 값을 덮어썼습니다. |
| Slack 결과 메시지: 저장된 줄의 `replaced`가 참, 저장 위치 글 뒤 (`notify.REPLACED_SUFFIX`) | (기존 값 덮어씀) |
| 도구 결과: `otp_kept`가 참 (`plugin.OTP_KEPT_NOTE`) | 2차 인증 키 칸이 비어 있어 예전 로그인의 2차 인증 키를 그대로 두었습니다. |
| 도구 결과와 Slack 결과: Aside 금고 줄이 저장됨, 넣기 (`notify.ASIDE_SAVED_NOTE`) | Aside 금고 {vault}({profiles})에 로그인을 넣었습니다. |
| 도구 결과와 Slack 결과: Aside 금고 줄이 저장됨, 고치기 (`notify.ASIDE_REPLACED_NOTE`) | Aside 금고 {vault}({profiles})에서 같은 아이디 항목의 비밀번호를 고쳤습니다(덮어씀). |
| 도구 결과와 Slack 결과: Aside 금고 줄의 `otp_saved`가 거짓 (`notify.ASIDE_OTP_NOT_SAVED_NOTE`) | Aside 금고에는 2차 인증 키를 넣지 않았습니다. |
| 도구 결과와 Slack 결과: Aside 금고 줄 `exists` (`notify.ASIDE_EXISTS_NOTE`) | Aside 금고 {vault}에 같은 아이디의 항목이 있어 쓰지 않았습니다. 덮어쓰려면 overwrite=true 로 다시 요청하세요. |
| 도구 결과와 Slack 결과: Aside 금고 줄 `ambiguous` (`notify.ASIDE_AMBIGUOUS_NOTE`) | Aside 금고 {vault}에 같은 아이디의 항목이 둘 이상이라 쓰지 않았습니다. Aside 금고에서 정리하세요. |
| 도구 결과와 Slack 결과: Aside 금고 줄 `vault_locked` (`notify.ASIDE_LOCKED_NOTE`) | Aside 금고 {vault}가 잠겨 있어 쓰지 않았습니다. browser_credentials_unlock 을 target="aside" 로 먼저 부른 뒤 다시 요청하세요. |
| 도구 결과와 Slack 결과: Aside 금고 줄 `unknown` (`notify.ASIDE_UNKNOWN_NOTE`) | Aside 금고 {vault}에 저장됐는지 알 수 없습니다. Aside 금고에서 직접 확인하세요. |
| 도구 결과와 Slack 결과: Aside 금고 줄 `wrong_vault` (`notify.ASIDE_WRONG_VAULT_NOTE`) | 고른 Aside 금고 {vault}가 아닌 다른 금고 계정에 저장된 기록이 있습니다. Aside 금고에서 직접 확인하세요. |
| 도구 결과와 Slack 결과: Aside 금고 줄의 그 밖의 실패 (`notify.ASIDE_FAILED_NOTE`) | Aside 금고 {vault}에 저장하지 못했습니다(사유 {why}). |
| 도구 결과와 Slack 결과: Aside 금고 줄의 `cache_cleaned`가 거짓 (`notify.ASIDE_CACHE_NOTE`) | Aside 브라우저 캐시에서 이번 저장이 남긴 파일을 지우지 못했습니다. |
| 도구 결과와 Slack 결과: Aside 금고 줄의 `residue`가 참 (`notify.ASIDE_RESIDUE_NOTE`) | Aside 브라우저의 세션 파일에 이번에 넣은 값이 남아 있을 수 있습니다. |
| 도구 결과: Aside 금고를 쓸 수 없는 장비에서 Aside를 부름 (`plugin.ASIDE_VAULT_UNAVAILABLE_NOTE`) | 이 장비에서는 Aside 금고에 저장할 수 없어 요청을 만들지 않았습니다(사유 {why}). |
| 도구 결과: `aside_vault`가 연결된 금고 식별자가 아님 (`plugin.ASIDE_VAULT_UNKNOWN_NOTE`) | aside_vault 가 연결된 Aside 금고 식별자가 아니라 요청을 만들지 않았습니다(사유 unknown_vault). browser_credentials_check 의 aside_vault.vaults 에서 id 를 고르세요. |
| 도구 결과: 금고 잠김 확인, 잠겨 있고 열리지 않음 (`plugin.ASIDE_PRECHECK_NOTES["aside_vault_locked"]`) | Aside 금고가 잠겨 있어 링크를 만들지 않았습니다. `browser_credentials_unlock`을 `target` `aside`로 불러 금고를 연 뒤 다시 요청하세요. |
| 도구 결과: 금고 잠김 확인, 상태를 읽지 못함 (`plugin.ASIDE_PRECHECK_NOTES["aside_vault_state_unknown"]`) | Aside 금고의 잠김 상태를 읽지 못해 링크를 만들지 않았습니다. `browser_credentials_unlock`을 `target` `aside`로 불러 금고 상태를 확인한 뒤 다시 요청하세요. |
| 도구 결과: 금고 잠김 확인, Aside 앱이 떠 있지 않음 (`plugin.ASIDE_PRECHECK_NOTES["aside_not_running"]`) | Aside 앱이 떠 있지 않아 링크를 만들지 않았습니다. 사용자에게 Aside 앱을 띄워 달라고 한 뒤 다시 요청하세요. |
| 도구 결과와 명령의 답: 금고 잠김 확인, 다른 금고 작업 중 (`plugin.ASIDE_PRECHECK_NOTES["aside_busy"]`) | 다른 Aside 금고 작업이 끝나지 않아 링크를 만들지 않았습니다. 잠시 뒤 다시 요청하세요. |
| 명령의 답: 금고 잠김 확인, 잠겨 있고 열리지 않음 (`plugin.ASIDE_PRECHECK_COMMAND_TEXTS["aside_vault_locked"]`) | Aside 금고가 잠겨 있어 링크를 만들지 않았습니다. `aside-unlock` 명령으로 금고를 연 뒤 다시 요청하세요. |
| 명령의 답: 금고 잠김 확인, 상태를 읽지 못함 (`plugin.ASIDE_PRECHECK_COMMAND_TEXTS["aside_vault_state_unknown"]`) | Aside 금고의 잠김 상태를 읽지 못해 링크를 만들지 않았습니다. `aside-unlock` 명령으로 금고 상태를 확인한 뒤 다시 요청하세요. |
| 명령의 답: 금고 잠김 확인, Aside 앱이 떠 있지 않음 (`plugin.ASIDE_PRECHECK_COMMAND_TEXTS["aside_not_running"]`) | Aside 앱이 떠 있지 않아 링크를 만들지 않았습니다. Aside 앱을 띄운 뒤 다시 요청하세요. |
| Slack 링크 메시지: 금고 잠김 확인에서 뺀 계정(잠긴 계정과 상태를 읽지 못한 계정) (`notify.ASIDE_EXCLUDED_TEXT`) | 열려 있지 않은 Aside 금고 {n}개는 고를 수 없습니다. |
| Slack 링크·결과 메시지: 목록의 값이 8,000자를 넘어 가운데를 뺐을 때, 목록 바로 아래 (`notify.CUT_TEXT`; 줄마다 `notify.CUT_PART_TEXT`, 이름표가 없는 줄은 `notify.CUT_LINE_NAME`, 줄 사이는 `, `) | 길어서 가운데를 뺀 값: {이름표}({n}자). 뺀 자리에 …가 있고 앞과 끝은 그대로입니다. |
| Slack 메시지의 맨 위 `text`, 작은 글, 굵은 제목이 한도를 넘을 때 가운데 (`notify.TEXT_CUT_TEXT`) | …(가운데 {n}자 뺌)… |
| Slack 링크 메시지: 실패한 제출, 요청은 열려 있음 (`notify.ATTEMPT_LINE_TEXT`, 이름표 "실패한 제출", 사실 목록의 마지막 줄) | {n}번째 제출을 저장하지 못했습니다(사유 {why}). 같은 페이지에서 다시 보낼 수 있습니다. 남은 시도 {left}번. |
| 도구 결과와 Slack 결과: 끝난 요청의 실패한 제출 (`notify.attempts_text`) | 실패한 제출: {차례}번째 {사유}; ... |
| 도구 결과: 저장 위치 쪽 실패로 끝남, `vault_locked` (`notify.END_NOTES["vault_locked"]`) | Aside 금고{ `vault`}가 잠겨 있어 저장하지 못했고 요청을 끝냈습니다. `browser_credentials_unlock`을 `target` `aside`로 불러 금고를 연 뒤 새 요청을 만드세요. |
| 도구 결과: 저장 위치 쪽 실패로 끝남, `vault_state_unknown` (`notify.END_NOTES["vault_state_unknown"]`) | Aside 금고{ `vault`}의 잠김 상태를 읽지 못해 저장하지 못했고 요청을 끝냈습니다. `browser_credentials_unlock`을 `target` `aside`로 불러 금고 상태를 확인한 뒤 새 요청을 만드세요. |
| 도구 결과: 저장 위치 쪽 실패로 끝남, `bitwarden_locked` (`notify.END_NOTES["bitwarden_locked"]`) | Bitwarden 금고가 잠겨 있어 저장하지 못했고 요청을 끝냈습니다. `browser_credentials_unlock`을 `target` `bitwarden`으로 불러 금고를 연 뒤 새 요청을 만드세요. |
| 도구 결과: 저장 위치 쪽 실패로 끝남, `aside_not_running` (`notify.END_NOTES["aside_not_running"]`) | Aside 앱이 떠 있지 않아 저장하지 못했고 요청을 끝냈습니다. 사용자에게 Aside 앱을 띄워 달라고 한 뒤 새 요청을 만드세요. |
| 도구 결과: 저장 위치 쪽 실패로 끝남, 그 밖의 낱말 (`notify.END_NOTE_OTHER`) | 저장 위치를 쓸 수 없어 저장하지 못했고 요청을 끝냈습니다(사유 {why}). 원인을 고친 뒤 새 요청을 만드세요. |
| 도구 결과: 전용 키체인 항목을 저장함 (`plugin.KEYCHAIN_FILE_SAVED_NOTE`) | 값은 Mac 키체인 \`{keychain_file}\`의 항목(service \`{service}\`, account \`{account}\`)에 저장했습니다. 이 항목을 읽는 명령은 \`security find-generic-password -s {service} -a {account} -w ~/Library/Keychains/{keychain_file}.keychain-db\`입니다. |
| 도구 결과: 저장이 키체인 파일을 새로 만듦 (`plugin.KEYCHAIN_CREATED_NOTE`) | 키체인 \`{keychain_file}\`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다. 이 장비를 여러 사람이 쓰면 비밀번호를 바꾸라고 사용자에게 알리세요. |
| 도구 결과: `keychain_locked`, 세션 프로필 (`plugin.KEYCHAIN_LOCKED_NOTE`) | 키체인 \`{keychain_file}\`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. browser_credentials_unlock을 target `keychain`으로 먼저 불러 사용자에게 비밀번호를 받아 연 뒤 다시 요청하세요. |
| 도구 결과: `keychain_locked`, 다른 프로필 (`plugin.KEYCHAIN_LOCKED_OTHER_NOTE`) | 키체인 \`{keychain_file}\`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. 그 프로필의 세션에서 browser_credentials_unlock을 target `keychain`으로 부른 뒤 다시 요청해야 합니다. |
| 도구 결과: `browser_credentials_check`의 `note` 끝, 세션 프로필의 키체인이 `changed`이고 잠김 (`plugin.CHECK_LOCKED_NOTE`) | 키체인이 잠겨 있습니다. 키체인에 저장하려면 browser_credentials_unlock을 target `keychain`으로 먼저 부르세요. |
| 도구 결과: `keychain_password` 저장됨 (`plugin.KEYCHAIN_PASSWORD_CHANGED_NOTE`) | 키체인 `{keychain_file}`의 비밀번호를 바꿨습니다. 새 비밀번호는 어디에도 저장되지 않았습니다. 이 키체인이 잠기면 browser_credentials_unlock(target `keychain`)으로 사용자에게 비밀번호를 받아 엽니다. |
| 도구 결과: `keychain_password` 저장됨, 새 비밀번호가 프로필 이름 (`plugin.KEYCHAIN_PASSWORD_INITIAL_NOTE`) | 키체인 `{keychain_file}`의 비밀번호가 처음 비밀번호(프로필 이름)로 돌아갔습니다. 잠겨도 플러그인이 스스로 엽니다. |
| 도구 결과: 다른 프로필의 키체인 (`plugin.KEYCHAIN_OTHER_PROFILE_NOTE`) | 다른 프로필의 키체인은 이 세션에서 다룰 수 없습니다. 요청을 만들지 않았습니다. |
| 도구 결과: `keychain_password`에 받지 않는 인자 (`plugin.KEYCHAIN_PASSWORD_ARGS_NOTE`) | keychain_password 요청은 env_var, origin, keychain_item, stores, overwrite를 받지 않습니다. 요청을 만들지 않았습니다. |
| 도구 결과: 잠금 해제 도구, 열림 (`plugin.UNLOCK_OPEN_NOTE`) | 키체인 `{keychain_file}`이 열려 있습니다. {자동 잠금 설명} 값을 읽는 명령: `security find-generic-password -s <service> -a hermes-secure-input -w ~/Library/Keychains/{keychain_file}.keychain-db`. 읽은 값을 대화에 적지 마세요. |
| 도구 결과: 잠금 해제 도구, 자동 잠금 설명 (`plugin.UNLOCK_RELOCK_SLEEP`, `plugin.UNLOCK_RELOCK_IDLE`, `plugin.UNLOCK_RELOCK_UNKNOWN`) | 잠자기에 들어가면 다시 잠깁니다. / {시간} 동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다. / 한동안 쓰지 않거나 잠자기에 들어가면 다시 잠깁니다. |
| 도구 결과: 잠금 해제 도구, 파일 없음 (`plugin.UNLOCK_NO_KEYCHAIN_NOTE`) | 키체인 `{keychain_file}`이 아직 없습니다. 키체인에 저장한 값이 없습니다. |
| 도구 결과: 잠금 해제 도구, `purpose`가 규칙에 맞지 않음 (`plugin.UNLOCK_PURPOSE_NOTE`) | purpose는 한 줄 1자에서 200자로 적습니다. 요청을 만들지 않았습니다. |
| 도구 결과: 잠금 해제 도구, 점검 실패 (`plugin.UNLOCK_CHECK_FAILED_NOTE`) | 키체인 `{keychain_file}`의 상태를 확인하지 못했습니다(사유 {낱말}). |
| `/browser-credentials keychain-password`, `keychain-unlock`의 답: 링크를 보냄 (`plugin.KEYCHAIN_LINK_SENT_TEXT`) | 입력 링크를 보냈습니다(키체인 {keychain_file}). 결과는 링크 메시지에 표시됩니다. |
| 제출 답 422 `wrong_password` | 비밀번호가 맞지 않습니다. 다시 입력해 주세요. |
| Slack 결과 메시지: `keychain_password` 저장됨 (`notify.KEYCHAIN_RESULT_TEXT`) | 변경 완료: 키체인 hermes-<프로필>의 비밀번호를 바꿨습니다 |
| Slack 결과 메시지: `keychain_unlock` 저장됨 (`notify.KEYCHAIN_RESULT_TEXT`) | 잠금 해제 완료: 키체인 hermes-<프로필> |
| 도구 결과: 사람이 화면에서 거절함, `reason` `user_cancelled` (`plugin.REJECTED_NOTE`) | 사용자가 입력 페이지에서 요청을 거절했습니다. 같은 턴에 다시 요청하지 마세요. |
| Slack 결과 메시지: 사람이 화면에서 거절함 (`notify.REJECTED_TEXT`, 뒤에 ` (<종류> '<이름표>')`) | 거절: 사용자가 입력 페이지에서 요청을 거절했습니다 |
| 화면: 저장 중 표시 | 저장 중입니다. 이 창을 닫지 마세요. |
| 화면: 저장 중에 응답이 끊기거나 `result_unknown: true`일 때, 저장하는 종류의 제출이 410 `deadline_passed`를 받았을 때 | 이 화면은 저장 결과를 받지 못했습니다. Slack 대화의 결과 메시지를 확인하세요. |
| 화면: `api_key`의 `.env`가 꺼져 있을 때의 경고 | Hermes는 이 키를 `.env`에서 읽습니다. 끄면 Hermes는 이번에 넣는 키를 쓰지 못하고, `.env`에 이미 값이 있으면 그 값은 바뀌지 않습니다. |
| 도구 결과: 결과를 모를 때 | 저장 여부를 확인하지 못했습니다. |
| 도구 결과, Slack 결과 메시지: 서버가 결과를 알리지 못하고 끝남(`reason`이 `child_exited`이고 `otp_code`가 아님) | 저장 여부를 확인하지 못했습니다. |
| 도구 결과: 키체인에만 저장된 `api_key` | Hermes가 이 값을 쓰려면 본체 설정 `secrets.command`가 필요합니다. (뒤에 service와 account를 적는다) |
| 도구 결과: 허용 목록의 이름과 겹침 (2.2절 4번) | `<넘긴 이름>`은 허용 목록의 항목 `<id>`가 쓰는 이름입니다. keychain_item에 `<id>`를 넘기세요. |
| 도구 결과: `api_key`의 기본 이름을 쓸 수 없고 `stores`에 `keychain`이 있음 (2.2절 7번) | keychain_item을 직접 넘기세요. |
| 도구 결과: `api_key`에서 `keychain_item`이 허용 목록의 `id`와 같음 (2.2절 3번) | 허용 목록의 항목 `<id>`는 kind `secret`으로만 쓸 수 있습니다. |
| 도구 결과: 키체인 줄이 `saved: false`이고 `main_touched: true`, 또는 `keychain_left.main_touched`가 참 (2차 재확인 RC2-1) | 키체인 항목 `<service>`의 기존 값이 바뀌었을 수 있습니다. |
| 도구 결과, Slack 결과 메시지: 키체인 줄이 `saved: false`이고 `main_created: true` (재확인 RC-1), 또는 `keychain_left.main_created`가 참 (2차 재확인 RC2-1) | 키체인에 `<service>` 항목이 새로 만들어졌고 이번에 넣은 값이 들어 있을 수 있습니다. |
| 화면: 저장 실패 알림의 키체인 줄 아래, 완료 화면의 실패한 키체인 줄, 키체인 줄이 `saved: false`이고 `main_created: true` | 이 이름의 키체인 항목이 새로 만들어졌고, 이번에 넣은 값이 들어 있을 수 있습니다. |
| 화면: 그런 답을 받은 뒤의 취소 끝 화면 | 보낸 값을 쓰려던 키체인 항목이 새로 만들어졌고, 이번에 넣은 값이 들어 있을 수 있습니다. Slack 대화의 취소 결과 메시지를 확인하세요. |
| 화면: 저장 실패(422 `store_unavailable`, 422 `masked_value`, 또는 `result_unknown`이 참이 아닌 422 `storage_failed`) 뒤 다시 보내지 않고 시한이 지난 끝 화면의 첫 두 줄 (재확인 RC-2) | 앞서 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다. / 입력 칸에 남아 있던 값은 지웠습니다. (뒤에 받은 키체인 줄에 따라 예전 값 문장, 새 항목 문장, 임시 항목 문장이 이어진다. 끝은 "Slack 대화의 결과 메시지를 확인하세요."다) |
| 화면: 저장 실패 답을 받은 뒤의 완료 화면, "시도 횟수를 넘었습니다" 끝 화면, "저장했는지 알 수 없습니다" 끝 화면 (2차 재확인 RC2-1, RC2-3) | 받은 키체인 줄에 따라 취소 끝 화면과 같은 예전 값 문장, 새 항목 문장, 임시 항목 문장을 보인다. 앞 두 문장의 끝은 "Slack 대화의 결과 메시지를 확인하세요."다. 완료 화면은 마지막 답에 키체인에 저장된 줄이 있으면 앞 두 문장을 보이지 않고, 마지막 답의 저장소 줄이 이미 말한 사실은 다시 말하지 않는다. 같은 문장은 한 화면에 한 번만 나온다. |
| 화면: 임시 항목이 남았을 수 있는 키체인 줄(`tmp_left: true` 등)을 받은 뒤의 저장 실패 알림, 취소 끝 화면, 시간 초과 끝 화면 (재확인 RC-3) | 임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다. Hermes가 도는 컴퓨터에서 README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요. |
| 도구 설명: 허용 목록이 비어 있음 | 허용된 기존 항목 없음 |
| Slack 링크 메시지: 시한 줄 (`notify.lifetime_text`) | <여는 시한> 안에 열어야 하고 한 번만 열 수 있습니다. 연 뒤 <제출 시한> 안에 제출하세요. (기본 시한이면 "60초 안에 열어야 하고 한 번만 열 수 있습니다. 연 뒤 5분 안에 제출하세요.") |
| Slack 링크 메시지: Funnel로 연 요청의 줄, 시한 줄 바로 위 (`notify.FUNNEL_TEXT`. 글 메시지에서는 시한 줄 다음 줄) | 이 링크는 인터넷에서 열립니다(Tailscale Funnel). |
| Slack 링크 메시지: `macos_login_password`의 시한 줄 (`notify.NATIVE_LIFETIME_PARTS`, 첫 문장 굵게) | 캡처 유효 시간 안에 한 번만 열고 제출하세요. 페이지의 남은 시간이 지나면 종료됩니다. |
| Slack 링크 메시지의 맨 위 `text` (`notify.summary_text`) | <제목> (<대상>). <여는 시한> 안에 열어야 하고 한 번만 열 수 있습니다. (대상이 없으면 괄호 없음. `macos_login_password`는 끝 문장이 "캡처 유효 시간 안에 한 번만 열고 제출하세요.") |
| Slack 결과 메시지: 메모 문장 줄의 이름표 (`notify.NOTE_LABEL`) | 참고 |
| Slack 결과 메시지: 요청 줄, 사유 줄, 저장소 줄, 결과를 모를 때의 첫 줄 이름표 (`notify.RESULT_LABELS`) | 요청 / 사유 / 저장소 / 결과 |
| 도구 결과: Funnel로 연 요청의 `note` 끝 (`plugin.FUNNEL_NOTE`) | 이 링크는 인터넷에서 열 수 있었습니다(Tailscale Funnel). |
| 도구 결과: 마지막 Funnel 요청이 끝난 뒤에도 그 포트에 Funnel이 켜져 있을 때 `note` 맨 끝 (`plugin.FUNNEL_LEFT_ON_NOTE`, `<포트>`는 요청의 `https_port`) | 이 기기의 <포트>번 포트에 다른 Tailscale Serve 경로가 남아 있어 Funnel이 꺼지지 않았습니다. 그 경로는 인터넷에서 열립니다. 사용자에게 알리세요. |
| 도구 결과, `/browser-credentials` 명령의 답: `StartError` `funnel_not_allowed` (`plugin.START_ERROR_NOTES`) | 입력 페이지를 띄우지 못했습니다(사유 funnel_not_allowed). 설정 use_funnel이 켜져 있지만 이 기기는 <포트>번 포트에서 Tailscale Funnel을 쓸 수 없습니다. Funnel은 보통 443, 8443, 10000번 포트만 열 수 있습니다. 설정 https_port가 그중 하나인지, Tailscale 관리 화면(Access controls)에서 이 기기에 funnel 권한(노드 속성 funnel)이 있는지 확인하세요. Serve로 바꿔 열지 않았습니다. 요청을 만들지 않았습니다. |
| 도구 결과, `/browser-credentials` 명령의 답: `StartError` `funnel_port_in_use` (`plugin.START_ERROR_NOTES`) | 입력 페이지를 띄우지 못했습니다(사유 funnel_port_in_use). 이 기기의 <포트>번 포트에 이 플러그인이 만들지 않은 Tailscale Serve 경로가 있어 Funnel로 열지 않았습니다. Funnel은 포트 전체를 인터넷에 열기 때문에 그 경로도 함께 공개됩니다. 요청을 만들지 않았습니다. |
| 도구 결과, `/browser-credentials` 명령의 답: `StartError` `port_funnel_on` (`plugin.START_ERROR_NOTES`) | 입력 페이지를 띄우지 못했습니다(사유 port_funnel_on). 이 기기의 <포트>번 포트에 이 플러그인이 켜지 않은 Tailscale Funnel이 켜져 있습니다. 그 포트에 경로를 더하면 Funnel이 꺼져 그 포트를 쓰는 다른 서비스가 인터넷에서 끊기므로 열지 않았습니다. 설정 https_port로 다른 포트를 고르세요. 요청을 만들지 않았습니다. |
| 도구 결과, `/browser-credentials` 명령의 답: `StartError` `port_in_use` (`plugin.START_ERROR_NOTES`) | 입력 페이지를 띄우지 못했습니다(사유 port_in_use). 이 기기의 <포트>번 포트를 Tailscale Serve의 TCP 전달이 쓰고 있어 HTTPS 경로를 더할 수 없습니다. 설정 https_port로 다른 포트를 고르세요. 요청을 만들지 않았습니다. |
| Slack 링크 메시지: `bitwarden_unlock`의 저장 줄 (`notify.BITWARDEN_STORE_LINE`) | 저장: 하지 않음(비밀번호는 Bitwarden 잠금 해제에만 쓰입니다) |
| Slack 결과 메시지: `bitwarden_unlock` 전달됨 (`notify.BITWARDEN_DELIVERED_TEXT`) | 전달 완료: Bitwarden 마스터 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다. |
| Slack 결과 메시지: `bitwarden_unlock` 실패 (`notify.BITWARDEN_FAILED_TEXT`, 뒤에 ` (<종류> '<이름표>', 사유 <낱말>)`) | 실패: 비밀번호를 넘기지 못했습니다 |
| 도구 결과: `browser_credentials_unlock` `target` `bitwarden`, `unlocked` (`vault_unlock.UNLOCKED_NOTE`) | Bitwarden 금고를 열었습니다. browser_vault list와 fill로 로그인 항목을 쓸 수 있습니다. 마지막으로 쓴 뒤 30분이 지나면 다시 잠깁니다. 그때는 이 도구를 다시 부르세요. |
| 도구 결과: `already_unlocked` (`vault_unlock.ALREADY_UNLOCKED_NOTE`) | Bitwarden 금고가 이미 열려 있어 링크를 만들지 않았습니다. 마지막으로 쓴 뒤 30분이 지나면 다시 잠깁니다. 그때는 이 도구를 다시 부르세요. |
| 도구 결과: `needs_api_key` (`vault_unlock.NEEDS_API_KEY_NOTE`) | Bitwarden CLI가 아직 로그인되어 있지 않고, 첫 로그인에 쓸 개인 API 키가 이 프로필의 키체인에 없습니다. 개인 API 키는 Bitwarden 웹 금고의 계정 설정 > 보안 > 키에서 만들 수 있습니다. missing의 값마다 browser_credentials_request를 kind="api_key", env_var=<missing의 env_var>, keychain_item=<missing의 keychain_item>, stores=[{"store": "keychain", "reason": "Bitwarden CLI 첫 로그인에 씁니다"}]로 부르고, purpose와 label은 한국어로 적으세요. 두 값이 저장된 뒤 이 도구를 다시 부르세요. |
| 도구 결과: `keychain_locked` (`vault_unlock.KEYCHAIN_LOCKED_NOTE`) | 첫 로그인에 쓸 API 키가 있는 이 프로필의 키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. browser_credentials_unlock을 target keychain으로 먼저 부른 뒤 이 도구를 다시 부르세요. |
| 도구 결과: `failed`/`keychain_unreadable` (`vault_unlock.KEYCHAIN_UNREADABLE_NOTE`) | 첫 로그인에 쓸 API 키를 이 프로필의 키체인에서 읽지 못했습니다. |
| 도구 결과: `login_failed` (`vault_unlock.LOGIN_FAILED_NOTE`) | API 키로 로그인하지 못했습니다. 키 값이 맞는지, Bitwarden 서버 주소가 맞는지 확인이 필요합니다. |
| 도구 결과: `unlock_failed`/`bw_rejected` (`vault_unlock.BW_REJECTED_NOTE`) | Bitwarden이 잠금 해제를 받아들이지 않았습니다. 마스터 비밀번호가 맞는지 사용자에게 확인하세요. |
| 도구 결과: `unlock_failed`/`not_logged_in` (`vault_unlock.NOT_LOGGED_IN_NOTE`) | Bitwarden CLI가 로그인되어 있지 않아 잠금을 풀지 못했습니다. 이 도구를 다시 부르면 API 키로 먼저 로그인합니다. |
| 도구 결과: `declined`/`start_failed` (`vault_unlock.START_FAILED_NOTE`) | 입력 페이지를 띄우지 못해 링크를 보내지 못했습니다. 같은 턴에 다시 요청하지 마세요. |
| 도구 결과: `declined`/`failed` (`vault_unlock.REQUEST_FAILED_NOTE`) | 입력 페이지 요청이 실패해 비밀번호를 받지 못했습니다. 같은 턴에 다시 요청하지 마세요. |
| 도구 결과: `declined`/`expired`, `plugin.expired_note` 뒤 (`vault_unlock.EXPIRED_SUFFIX`) | 다시 필요하면 사용자에게 알리고 이 도구를 다시 부르세요. |
| 도구 결과: `unavailable`/`bw_not_found` (`vault_unlock.BW_NOT_FOUND_NOTE`) | 이 장비에서 Bitwarden CLI(bw)를 찾지 못했습니다. bw를 설치하거나 본체 설정 vault.bitwarden.binary_path를 정해야 합니다. |
| 도구 결과: `unavailable`/`backend_off` (`vault_unlock.BACKEND_OFF_NOTE`) | 본체 설정에서 Bitwarden 로그인 출처가 꺼져 있습니다(vault.bitwarden.enabled: false). |
| 도구 결과: `unavailable`/`no_prompt_here` (`vault_unlock.NO_PROMPT_HERE_NOTE`) | 이 대화는 사람이 답할 수 없는 곳(cron 등)이라 마스터 비밀번호를 받을 수 없습니다. |
| 도구 결과: `failed`/`bw_status_unreadable` (`vault_unlock.STATUS_UNREADABLE_NOTE`) | bw status의 결과를 읽지 못했습니다. |
| 도구 결과: `failed`/`unreadable_result` (`vault_unlock.RESULT_UNREADABLE_NOTE`) | Bitwarden 잠금 해제 결과를 읽지 못했습니다. |
| 도구 결과: `failed`/`unknown_target` (`vault_unlock.UNKNOWN_TARGET_NOTE`) | target은 bitwarden 또는 aside여야 합니다. 요청을 만들지 않았습니다. |
| 도구 결과: `failed`/`bad_purpose` (`plugin.UNLOCK_PURPOSE_NOTE`) | purpose는 한 줄 1자에서 200자로 적습니다. 요청을 만들지 않았습니다. |
| 도구 결과: `target: "aside"`의 `purpose` 기본값 (`vault_unlock.ASIDE_DEFAULT_PURPOSE`) | Aside 금고를 열어야 합니다 |
| 도구 결과: `unlocked`, `target: "aside"` (`vault_unlock.ASIDE_UNLOCKED_NOTE`) | Aside 금고를 열었습니다. Aside 브라우저 자동화가 금고의 로그인을 자동 입력할 수 있습니다. Aside 금고가 스스로 다시 잠기는 시간은 Aside 설정을 따릅니다. |
| 도구 결과: `already_unlocked`, `target: "aside"` (`vault_unlock.ASIDE_ALREADY_UNLOCKED_NOTE`) | Aside 금고가 이미 열려 있어 링크를 만들지 않았습니다. Aside 금고가 스스로 다시 잠기는 시간은 Aside 설정을 따릅니다. |
| 도구 결과: `unavailable`/`aside_not_found` (`vault_unlock.ASIDE_NOT_FOUND_NOTE`) | 이 장비에서 Aside CLI(aside)를 찾지 못했습니다. |
| 도구 결과: `unavailable`/`aside_not_running` (`vault_unlock.ASIDE_NOT_RUNNING_NOTE`) | Aside 앱이 떠 있지 않아 금고를 확인하지 못했습니다. 플러그인은 Aside 앱을 띄우지 않습니다. 사용자에게 Aside 앱을 열어 달라고 알리세요. |
| 도구 결과: `unavailable`/`no_vault_account` (`vault_unlock.NO_VAULT_ACCOUNT_NOTE`) | 이 장비의 Aside에는 금고가 연결된 브라우저 프로필이 없습니다. |
| 도구 결과: `unavailable`/`busy` (`vault_unlock.ASIDE_BUSY_NOTE`) | 다른 Aside 금고 작업이 30초 안에 끝나지 않아 멈췄습니다. 잠시 뒤 이 도구를 다시 부르세요. |
| 도구 결과: `failed`/`unknown_vault` (`vault_unlock.UNKNOWN_VAULT_NOTE`) | aside_vault가 이 장비의 Aside 금고 식별자가 아닙니다. 요청을 만들지 않았습니다. |
| 도구 결과: `failed`/`aside_vault_not_for_target` (`vault_unlock.ASIDE_VAULT_ARG_NOTE`) | aside_vault는 target이 aside일 때만 받습니다. 요청을 만들지 않았습니다. |
| 도구 결과: `unlock_failed`/`aside_rejected` (`vault_unlock.ASIDE_REJECTED_NOTE`) | Aside가 잠금 해제를 받아들이지 않았습니다. Aside 비밀번호가 맞는지 사용자에게 확인하세요. |
| 도구 결과: `failed`/`aside_state_unknown` (`vault_unlock.ASIDE_STATE_UNKNOWN_NOTE`) | Aside 금고 화면에서 잠김 여부를 읽지 못했습니다. |
| Slack 링크 메시지: `aside_unlock`의 저장 줄 (`notify.ASIDE_STORE_LINE`) | 저장: 하지 않음(비밀번호는 Aside 금고 잠금 해제에만 쓰입니다) |
| Slack 결과 메시지: `aside_unlock` `delivered` (`notify.ASIDE_DELIVERED_TEXT`) | 전달 완료: Aside 비밀번호를 받았습니다. 잠금 해제 결과는 대화에서 알려 드립니다. |
| 명령 `bitwarden-unlock`, `aside-unlock`의 바로 답 (`plugin.VAULT_COMMAND_STARTED_TEXT`) | {name}를 시작했습니다. 비밀번호가 필요하면 이 대화에 입력 링크를 보내고, 결과는 이 대화에 알려 드립니다. |
| 명령의 결과 글 (`plugin.VAULT_COMMAND_RESULT_TEXT`) | {name} 결과: {note} |
| 명령의 결과 글: 스레드 예외 (`plugin.VAULT_COMMAND_FAILED_NOTE`) | 잠금 해제 도중 오류가 나 결과를 알 수 없습니다. |
| 도구 결과: Bitwarden 줄이 켜진 로그인 요청의 거절, 잠김 (`bitwarden_precheck.NOTES["bitwarden_locked"]`) | Bitwarden 금고가 잠겨 있어 링크를 만들지 않았습니다. `browser_credentials_unlock`을 `target` `bitwarden`으로 불러 금고를 연 뒤 다시 요청하세요. |
| 도구 결과: Bitwarden 줄이 켜진 로그인 요청의 거절, `bw` 없음 (`bitwarden_precheck.NOTES["bw_not_found"]`) | 이 장비에서 Bitwarden 명령(bw)을 찾지 못해 링크를 만들지 않았습니다. stores에서 bitwarden을 빼고 다시 요청하거나, 사용자에게 bw 설치를 부탁하세요. |
| 도구 결과: Bitwarden 줄이 켜진 로그인 요청의 거절, 본체 설정이 끔 (`bitwarden_precheck.NOTES["bitwarden_backend_off"]`) | Hermes 설정에서 Bitwarden이 꺼져 있어(vault.bitwarden.enabled) 링크를 만들지 않았습니다. stores에서 bitwarden을 빼고 다시 요청하세요. |
| 도구 결과: Bitwarden에 로그인을 저장함 (`bitwarden_precheck.SAVED_NOTE`) | Bitwarden 금고에 로그인 항목으로 저장했습니다. 로그인할 때는 browser_credentials_login handle={handle} 를 쓰세요(Bitwarden 금고가 열려 있어야 합니다). |
| 도구 결과: 열기 도구, 모르는 `target` (`vault_tools.UNLOCK_UNKNOWN_TARGET_NOTE`) | target은 keychain, bitwarden, aside 가운데 하나여야 합니다. 요청을 만들지 않았습니다. |
| 도구 결과: 잠그기 도구, 모르는 `target` (`vault_tools.LOCK_UNKNOWN_TARGET_NOTE`) | target은 keychain 또는 bitwarden이어야 합니다. 아무것도 잠그지 않았습니다. |
| 도구 결과: 잠그기 도구, 키체인을 잠금 (`vault_tools.KEYCHAIN_LOCKED_NOTE`) | 키체인 `{file}`을 잠갔습니다. 이 키체인의 값을 읽는 명령은 다시 열 때까지 실패합니다. 다시 쓰려면 browser_credentials_unlock을 부르세요. |
| 도구 결과: 잠그기 도구, Bitwarden을 잠금 (`vault_tools.BITWARDEN_LOCKED_NOTE`) | Bitwarden 금고를 잠갔습니다. browser_vault list와 fill, Bitwarden을 쓰는 로그인은 다시 열 때까지 실패합니다. 다시 쓰려면 browser_credentials_unlock을 부르세요. |
| 도구 결과: 사람 확인 도구, `wait_for_chat_reply` (`human_check.NOTES["wait_for_chat_reply"]`) | 사용자에게 물었습니다. 이 턴을 끝내고 사용자의 답을 기다리세요. 답이 오면 그 글자를 화면의 칸에 넣고 제출하세요. 캡차 답은 비밀이 아닙니다. |
| 도구 결과: 사람 확인 도구, `wait_for_page_change` (`human_check.NOTES["wait_for_page_change"]`) | 사용자에게 물었습니다. 화면 주소와 상태를 10초 간격으로 12번까지 다시 확인하세요. 화면이 넘어가면 이어서 진행하세요. 2분 안에 넘어가지 않으면 사용자에게 승인했는지 채팅으로 묻고 답을 기다리세요. |
| 도구 결과: 사람 확인 도구, Slack이 아닌 대화 (`human_check.NOTE_NOT_SLACK`) | 이 대화에는 플러그인이 그림을 올릴 수 없습니다. `capture_file`의 그림을 답글에 첨부하세요. |
| 도구 결과: 사람 확인 도구, `bad_question` (`human_check.NOTE_BAD_QUESTION`) | 질문이 비어 있거나 300자를 넘어 사용자에게 묻지 않았습니다. 사용자가 할 일이나 채팅으로 답할 것을 한국어 한 줄(300자 이내)로 써서 다시 부르세요. |
| Slack 캡처 메시지: 코드 링크 앞 (`human_check.CODE_COMMENT`) | 코드를 요구하는 화면입니다. |
| `pre_tool_call` 막기: 저장된 값이 결과로 나올 호출 (`read_guard.BLOCK_MESSAGE`, `{reason}`은 11.18절의 낱말) | browser-credentials: this call would put a stored secret into the tool result ({reason}), so it was not run. Keep the value out of the output: capture it in a variable and pass it on (NAME=$(security find-generic-password ... -w); other-command "$NAME"), pipe it straight into the program that needs it, or let a script file read it itself (write that file with the file-writing tool, not through a here-document or bash -c, whose text is judged like this call). To see what is stored without values call browser_credentials_inventory; to sign in with a saved login call browser_credentials_login. 값을 출력하지 말고 변수나 파이프로 넘기세요. |
| `pre_tool_call` 가드: `browser_vault` `unlock`, `backend: "bitwarden"` (`plugin.BLOCK_UNLOCK_MESSAGE`) | browser-credentials: browser_vault unlock for Bitwarden is blocked here because this conversation cannot ask for the master password. Call browser_credentials_unlock with target="bitwarden" instead (the user types the master password on a one-time secure page). Do not ask the user for the master password in chat. |

## 14. 실측

### 14.1 Tailscale Serve가 경로를 넘기는 방식 (2026-11-23, Tailscale 1.102.3)

- `tailscale serve --bg --https=<포트> --set-path /probeA http://127.0.0.1:N`(이 측정은 포트 443에서 했다)에 `https://<호스트>/probeA/x/y?q=1`을 보내면 백엔드에는 `GET /x/y?q=1`이 닿았다. Serve는 `--set-path` 앞머리를 떼고 넘긴다. 대상을 `http://127.0.0.1:N/probeB`로 하면 백엔드에는 `/probeB/x/y`가 닿았다. 그래서 서버는 대상을 `http://127.0.0.1:<port>/<토큰>`으로 등록하고, 백엔드는 늘 `/<토큰>/...`을 받는다.
- Serve는 `Host`, `X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto: https`를 붙인다. Serve가 붙이는 계정 정보 헤더는 서버가 읽지 않는다.
- 요청이 끝나 경로를 지운 뒤 그 포트에 다른 Serve 설정이 없으면 tailscaled가 그 포트(이 측정에서는 443)를 듣지 않으므로 같은 주소는 연결을 거부한다. 다른 경로가 있으면 404다.
- 요청 둘이 살아 있을 때 하나의 경로를 `off`로 지워도 다른 하나는 200으로 남았다. 지워진 쪽은 404였다. `off`는 그 `--set-path`만 지운다.
- Serve를 거친 TLS는 1.3이었다.

### 14.2 2판 통합 실측 (2026-11-25)

- `scripts/real_roundtrip_v2.py`, 결과 `docs/plans/storage-targets-impl-probes/real_roundtrip_v2.json`. 진짜 서버 프로세스, 저장 프로세스, 키체인 모듈, `/usr/bin/security`로 여섯 경우를 돌렸다(Tailscale은 가짜). `api_key`를 `.env`와 키체인 새 항목에, `login`을 vault에, `secret`을 허용 목록의 이미 있는 항목과 허용 목록 밖의 새 항목에 넣은 네 경우가 `saved`였고 되읽은 값이 같았다. `.env` 쓰기가 실패하게 한 `api_key`는 `partial`이었고 키체인 값은 남아 있었다. 접근 허용 목록에 `/usr/bin/security`가 없는 항목에 보낸 `secret`은 6번 모두 422 `store_unavailable`(`keychain_acl_denied`)이었다. 6번 모두 실패로 세지 않았고, 요청은 그 뒤에도 열려 있어 취소할 수 있었다.
- `scripts/live_tailscale_v2.py`, 결과 `docs/plans/storage-targets-impl-probes/live_tailscale_v2.json`. 진짜 Tailscale Serve를 거쳐 두 저장소 `api_key` 제출이 `saved`였다. 저장을 25초 늦춘 제출의 응답도 끊기지 않고 25.96초에 왔다. `serve ... off`는 5회 모두 0.1초 미만이었다. 기준은 4초 미만이다. 취소 뒤 기다리는 시간에서 저장소 시한을 뺀 여유가 4초이기 때문이다.

### 14.3 프로필 키체인 파일 (2026-11-28, macOS 26.6.2 빌드 25G83, `/usr/bin/security`)

모든 측정은 임시 폴더의 시험용 키체인 파일(`hermes-secure-input-test-*.keychain-db`)과 가짜 비밀번호로만 했다. 모든 호출에 5초 시한을 걸었고 넘긴 호출은 없었다. 대화상자는 호출 직후 SecurityAgent 프로세스(키체인 비밀번호 대화상자를 그리는 시스템 프로세스)가 떴는지로 보았다.

1. 새 파일의 기본 설정: `create-keychain -p <비밀번호> <파일>` 뒤 `show-keychain-info <파일>`은 표준 오류로 `lock-on-sleep timeout=300s`를 냈다. `security -i`로 준 `create-keychain`도 같다.
2. `set-keychain-settings`: `-l -u -t 300`은 `lock-on-sleep timeout=300s`, `-u -t 60`은 `timeout=60s`, `-l`은 `lock-on-sleep no-timeout`, `-l -u`도 `lock-on-sleep no-timeout`이었다. `-u -t 0`과 `-l -u -t 0`은 파일을 바로 잠그고 종료 코드 152로 실패했고, SecurityAgent가 떴다. 그래서 "시간으로 잠그지 않음"은 `-t`를 빼는 것(`-l`만)이다. 시험(`tests/test_keychain_real.py`)이 300, 0, 60의 결과를 다시 확인한다.
3. 경로 인자: 검색 목록에 넣지 않고 `add-generic-password`(`security -i`), `find-generic-password`(속성과 `-w`), `delete-generic-password`, `dump-keychain -a`가 모두 파일 경로 인자로 동작했다. 경로 없이 찾으면 44였다(검색 목록에는 없음). 새 파일에 `security`로 만든 항목의 접근 허용 목록은 `decrypt`가 `/usr/bin/security` 하나에만 열려 있어 9.3절 6번의 조건을 지켰다. `create-keychain`은 검색 목록을 바꾸지 않았다.
4. 잠긴 파일에 비밀번호 없이: 속성만 읽기는 있는 항목 0, 없는 항목 44였고 SecurityAgent가 뜨지 않았다. 값 읽기(`-w`)는 152이고 SecurityAgent가 떴다. 쓰기는 152(`-60008`)였다. `show-keychain-info`는 152이고 SecurityAgent가 떴다. `dump-keychain -a`는 0이었지만 접근 목록이 빠졌고 SecurityAgent가 떴다. 항목 지우기는 비밀번호 없이 0이었다.
5. 잠김 판별: CLI로 대화상자 없이 잠김을 알려 주는 명령은 없었다. `SecKeychainGetStatus`는 풀린 파일에서 상태 0x7, 잠긴 파일에서 0x2를 냈고(0.002초, SecurityAgent 없음), 없는 파일에서 -25294를 냈다. 검색 목록은 바뀌지 않았다.
6. 비밀번호 글자: `"`, `\`, 공백, `'`, `#`, `$`, `;`, 백틱, 0x21에서 0x7E 94자 전부, 1,024자, 1자를 8.4절의 따옴표 규칙으로 `security -i`에 주어 만들고 잠근 뒤, 같은 글자를 명령 인자로 준 `unlock-keychain -p`로 모두 열렸다(종료 코드 0). 넘기지 못하는 글자는 없었다. 1,024자 비밀번호의 줄은 1,167바이트였다. `security -i`에 비밀번호 줄을 써 넣은 동안 `ps -axww`에는 `/usr/bin/security -i`만 보였고 비밀번호 글자는 보이지 않았다.
7. 틀린 비밀번호의 `unlock-keychain`: 잠긴 파일과 풀린 파일 모두 51이었고 SecurityAgent가 뜨지 않았다. 맞는 비밀번호는 풀린 파일에서도 0이다. `set-keychain-password`에 틀린 옛 비밀번호를 주면 51이고 비밀번호는 바뀌지 않았다. 맞으면 0이고, 잠근 뒤 옛 비밀번호는 51, 새 비밀번호는 0이었다. 풀린 파일에 틀린 비밀번호를 준 뒤(51)에도 파일은 풀린 채였다. 비밀번호를 `set_password`로 바꾼 풀린 시험용 파일에서 상태 파일을 지우고 `keychain_file.ensure`를 부르면, 처음 비밀번호 시도가 51을 받은 뒤 `framework_lock_state`는 `unlocked`였고 이어진 저장과 `-w` 되읽기가 성공했다(`tests/test_keychain_real.py::test_an_open_file_stays_open_after_the_first_password_is_refused`, 2026-11-28). 그래도 `ensure`는 51 뒤에 잠김을 한 번 더 묻는다(8.4절).
8. 이미 있는 파일에 `create-keychain`: 48(`A keychain with the same name already exists.`).
9. 시험용 파일을 `delete-keychain`으로 지운 뒤 `security list-keychains -d user`는 측정 전과 같았다(로그인 키체인 한 줄).

`security`는 사용자 검색 목록을 `$HOME` 아래에서 읽는다. 시험(conftest)은 `HOME`을 임시 폴더로 바꾸므로, 실제 `security` 시험은 진짜 홈으로 검색 목록을 비교한다.

### 14.4 프로필마다 Bitwarden 로그인 상태를 나눌 수 있는가 (2026-12-03, hermes-agent `2f989f1336f`, 가짜 `bw`)

물음: 프로필의 `.env`에 `BITWARDENCLI_APPDATA_DIR`를 두면, 본체 `browser_vault`의 `bw` 자식과 플러그인의 `bw` 자식이 그 값을 물려받는가. `bw`는 이 변수가 가리키는 폴더에 로그인 상태를 둔다.

방법: 실제 `bw`와 Bitwarden 서버는 쓰지 않았다. 자기 환경의 `BITWARDENCLI_APPDATA_DIR` 값을 파일에 적는 셸 스크립트를 `bw`라는 이름으로 PATH 앞에 두었다. 임시 `HOME` 아래에 프로필 셋(`example-a`, `example-b`, `example-none`)을 만들고, 앞의 둘의 `.env`에만 서로 다른 폴더를 적었다. 프로필마다 프로세스 하나를 `HERMES_HOME=<그 프로필 폴더>`로 띄워 게이트웨이와 같은 함수(`hermes_cli.env_loader.load_hermes_dotenv`)로 `.env`를 읽었다. 그다음 가짜 `bw`를 세 가지 환경으로 돌렸다: 본체 Bitwarden 백엔드의 `_env(None)`(본체 `bw unlock`이 쓰는 환경), 플러그인의 `vault_unlock.bw_env(backend)`(플러그인의 `bw status`와 `bw login`이 쓰는 환경), 플러그인의 복사본 `vault_unlock.bw_env(None)`.

결과: 세 환경 모두 그 프로필의 `.env`에 적은 폴더를 받았다(`example-a`는 a 폴더, `example-b`는 b 폴더). `.env`에 적지 않은 `example-none`은 셋 다 변수가 없었다. 본체와 플러그인이 찾은 `bw` 경로도 같았다.

결론: 나눌 수 있다. 프로필마다 게이트웨이를 따로 띄우고 그 프로필의 `.env`에 `BITWARDENCLI_APPDATA_DIR=<그 프로필 전용 폴더>`를 두면, 본체와 플러그인의 `bw`가 같은 프로필 폴더를 본다. 한 게이트웨이 프로세스가 여러 프로필을 함께 도는 방식(multiplex)은 측정하지 않았다. 본체 `load_hermes_dotenv`의 주석은 그 방식에서 다른 프로필의 `.env`를 프로세스 환경에 넣지 않는다고 적으므로, 그때는 띄운 프로필의 값 하나를 모두가 쓸 것으로 보이지만 확인하지 못했다.

### 14.5 Aside 쿠키 지우기 (2026-12-06, Aside CLI 2.26.1206)

11.15절의 지우기를 실제 Aside 브라우저 프로필 하나에서 쟀다. 지운 것은 시험의 로컬 서버(`127.0.0.1`)가 심은 쿠키 3개(만료 있는 것 2개, 세션 쿠키 1개)뿐이다. Aside는 세션 쿠키도 `Cookies` 파일에 쓴다. 쿠키 파일은 `mode=ro`로 건수와 시험 호스트의 줄만 보았고 값 칸은 읽지 않았다.

| 기준 | 결과 |
|---|---|
| 심은 쿠키: 지운 뒤 쿠키 파일 | 3개에서 0개(문장이 끝난 직후의 첫 읽기에서 0개) |
| 심은 쿠키: 다시 연 페이지에 보내진 쿠키 | 2개에서 0개 |
| 시험 호스트 밖에서 줄어든 쿠키 | 0건(호스트별 건수를 지우기 전후로 비교, 전체 행 수 같음) |
| 자동화가 연 탭이 끝난 뒤 | 0개(전체 탭 수 같음) |
| 문장 | 약 6초, 종료 코드 0, `M_DONE:ok` 한 번 |

출시 코드(`sessions.aside_cookies`, `sessions.remove_aside_cookies`)로 한 번 더 쟀다. 목록이 센 시험 쿠키 2개와 `logout`이 지운 개수 2개가 같았고, 지운 뒤 목록은 0개, 다른 호스트에서 줄어든 쿠키는 0건이었다. 브라우저 프로필 두 개를 도는 지우기는 약 12초 걸렸다. 목록은 쿠키 파일을 읽으므로, 브라우저가 방금 받은 쿠키는 파일에 쓰이기 전(이 측정에서 3초에서 19초, 같은 날의 재측정에서 25.7초)에는 목록에 아직 나오지 않을 수 있다. 지우기는 브라우저 안에서 하므로 그런 쿠키도 지운다.

비교로 잰 `Storage.clearDataForOrigin`(출처 하나의 쿠키 지우기)도 네 기준을 통과했지만 쓰지 않는다. 출처 단위라 하위 도메인과 상위 도메인 쿠키를 목록과 같은 규칙으로 고를 수 없기 때문이다. 문장이 `Storage.getCookies`로 받는 쿠키 목록(값 포함)은 `aside repl` 프로세스 메모리에만 있고 출력되지 않는다.

## 계획서 부록 A와 다른 점

구현이 계획서 부록 A와 다른 곳은 다음 일곱 가지다. 1번부터 5번은 앞 구현 리뷰가 받아들였고, 6번은 보안 확인 3차의 지적(R3-1)으로, 7번은 그 재확인의 지적(RC-2)으로 고쳤다. 이 문서는 위의 해당 절에 구현대로 적었다.

1. **점검 실패 뒤 결과 없이 끝난 저장 프로세스.** 부록 A.9 7번은 "점검 단계에서 `done` 줄 없이 끝났으면 켠 저장소를 모두 결과 모름으로 채운다"고 정했다. 구현은 저장 프로세스가 `available: false` 점검 줄을 하나라도 낸 뒤 `done` 줄 없이 끝나면(시한으로 끝낸 경우 포함), 결과 모름으로 채우지 않고 `store_unavailable`(422, `opened`로 돌아감)로 답한다(`browser_credentials/storage.py`의 `save_outcome`). 저장 프로세스는 그 경우 쓰기 단계에 들어가지 않으므로 아무 데도 쓰지 않은 것이 확실하기 때문이다(6.3절).
2. **저장 중 두 번째 제출의 로그 줄.** 부록 A.2는 저장 중 두 번째 제출을 409 `saving_in_progress`로 거절한다고만 정했다. 구현은 그 거절마다 로그에 `failed` 줄(`error_code` `saving_in_progress`, `final` false)을 쓴다(`server.py`의 `saving_refusal`). 값은 들어가지 않는다. 저장 중 화면 취소의 거절은 로그 줄을 쓰지 않는다(6.2절, 12절).
3. **끝난 요청의 결과 보고를 한 잠금으로 묶음.** 부록 A에는 없는 장치다. 구현은 끝난 요청의 결과 보고를 `server.py`의 `_end_lock`(RLock)과 `report_end()`로 한 줄로 세운다. 저장이 막 끝난 순간의 새로 고침이나 두 번째 제출이, 일부만 저장된 요청을 저장소 줄 없이 "모두 저장됨"처럼 먼저 보고하지 않게 하기 위해서다(6.2절 "결과를 반영하는 곳").
4. **SIGINT.** 부록 A.2는 SIGTERM의 처리만 정했다. 구현에서 SIGINT는 파이썬 기본 동작(KeyboardInterrupt)으로 서버 실행을 끝내고, `main()`이 그것을 잡아 정리한 뒤 `done` 줄을 낸다(6.2절).
5. **키체인 `save()`가 쓰는 기본 키체인 경로.** 부록 A.11은 `save()`가 점검 1번부터 4번을 다시 하지 않는다고만 정했다. 그런데 쓰기 순서 (나)에는 점검 2번이 얻는 기본 키체인 경로가 필요하다. 구현의 `save()`는 같은 프로세스에서 같은 `security_path`로 먼저 돈 `preflight()`가 모듈 안에 기억해 둔 경로를 쓴다. 기억된 경로가 없으면 쓰지 않고 `keychain_unavailable`로 끝난다(9.3절).
6. **저장하는 동안 제출 시한이 지나고 하나도 저장하지 못한 요청의 끝 사유.** 부록 A.2는 이때 보류된 끝 사유를 쓰고, 없으면 `expired`(detail `submit_window_passed`)를 쓴다고 정했다. 구현은 보류된 사유가 취소(`parent_gone`, `terminated`)일 때만 그 사유를 쓴다. 보류된 사유가 없거나 제출 시한이면 `expired`(detail `window_passed_while_saving`)로 끝낸다(`lifecycle.py`의 `end_saving`, 6.3절). 사용자는 시한 안에 제출했으므로 "연 뒤 <제출 시한> 안에 제출하지 않았다"는 문장이 사실과 다르기 때문이다(보안 확인 3차 R3-1). 화면이 받는 답은 그대로 410 `deadline_passed`다.
7. **저장이 실패해 `opened`로 돌아간 뒤 제출 시한이 지난 요청의 끝 사유.** 부록 A.2는 `opened`에서 제출 시한이 지나면 `expired`(detail `submit_window_passed`)로 끝낸다고만 정했다. 구현은 보낸 값을 저장하지 못한 적이 있으면(저장이 실패해 `opened`로 돌아감, 또는 서버가 저장 전에 `masked_value`나 프로필 오류 `storage_failed`로 거절함) `expired`(detail `window_passed_after_failed_save`)로 끝낸다(`lifecycle.py`의 `tick`, `check_submit`, `note_failed_save`, 6.3절). 사용자는 값을 한 번 보냈으므로 "연 뒤 <제출 시한> 안에 제출하지 않았다"는 문장이 사실과 다르기 때문이다(재확인 RC-2). 화면이 받는 답은 그대로 410 `deadline_passed`다.

## 화면이 보여 줄 것

이 절은 입력 화면(`ui/`)이 덮어쓰기, 요청 거절, 2차 인증 키, 값 규칙, 프로필 키체인 파일, 그리고 새 화면 두 개(키체인 비밀번호 바꾸기, 키체인 잠금 해제)에 관해 보여 줄 것을 모은 표다. 서버는 이미 이대로 동작하고, 화면(`ui/`)도 이 표대로 보인다. 아래쪽 행은 Bitwarden 잠금 해제, Aside 금고 잠금 해제, 로그인의 Aside 금고 줄이다. "응답"은 여는 응답(3.1절)이고, "제출 답"은 3.2절의 답이다.

| 화면 | 조건 | 화면이 할 일 |
|---|---|---|
| API 키, 비밀번호 | 저장 위치 줄의 `exists`가 참이고 `overwrite_allowed`가 참 | 그 저장 위치가 켜져 있으면 보내기 버튼 바로 위에 "덮어씁니다" 경고를 보이고 보낼 수 있게 한다. 경고 문장 앞에는 화면의 저장 위치 이름과 쌍점을 붙여 어느 저장 위치의 경고인지 밝힌다. 키체인의 글은 13절의 문장 앞에 이름을 붙인 "Mac 키체인: 이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다."이다. `.env`는 같은 뜻으로 "설정 파일(.env): 이 변수에는 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다."를 쓴다(옛 글 "보내면 그 값을 바꿉니다"는 쓰지 않는다). 저장 위치가 하나뿐인 비밀번호 입력에도 이름을 붙인다. |
| API 키, 비밀번호 | 저장 위치 줄의 `exists`가 참이고 `overwrite_allowed`가 거짓 | 그 저장 위치를 켤 수 없게 한다. 미리 켜진(`selected` 참) 줄이 이 상태이면 그 줄이 켜진 채로는 보낼 수 없다. 까닭을 그 줄에 "이미 값이 있어 덮어쓸 수 없습니다"는 뜻으로 보인다. 링크를 만들기 전의 거절(11.2절) 때문에 보통은 오지 않는 상태다. |
| API 키, 비밀번호 | 저장 위치 줄의 `exists`가 `null` | 경고 없이 켤 수 있다. 값이 있으면 저장 직전 재확인이 422 `store_unavailable`(`would_overwrite`)로 막는다(아래 줄). |
| 사이트 로그인 | 넣은 아이디(`strip` 뒤, 대소문자 구분)가 `target.existing_identifiers`에 있고 `target.overwrite`가 참 | 보내기 전에 "이 아이디의 로그인을 덮어씁니다"는 경고를 보이고 보낼 수 있게 한다. 2차 인증 키 칸을 비워 두면 예전 키가 남는다는 것도 함께 알린다. |
| 사이트 로그인 | 넣은 아이디가 `target.existing_identifiers`에 있고 `target.overwrite`가 거짓 | 그 아이디로는 보낼 수 없게 한다. "이 사이트에 같은 아이디의 로그인이 이미 있어 덮어쓸 수 없습니다"는 뜻의 글을 보인다. |
| API 키, 사이트 로그인 | 사용자가 화면에서 프로필을 바꿈 | 화면이 가진 `exists`, `overwrite_allowed`, `existing_identifiers`는 요청한 프로필의 것이다. 바꾼 프로필에는 쓰지 않는다. 새 프로필에 이미 값이 있으면 서버가 `overwrite`와 관계없이 422 `store_unavailable`(`would_overwrite`)로 답한다(6.5절). |
| 모든 저장 화면 | 제출 답이 422 `store_unavailable`이고 `stores[].reason`이 `would_overwrite` | 그 저장 위치에 "이미 값이 있어 저장하지 않았습니다"를 보인다. 아무 데도 쓰지 않았고 요청은 열려 있으므로, 그 저장 위치를 끄거나(로그인이면 다른 아이디로) 다시 보낼 수 있다. |
| 사이트 로그인 | 제출 답이 422 `storage_failed`(`result_unknown: false`)이고 저장소 줄 `error`가 `otp_keep_failed` | 실패로 세는 제출이다(6.3절 `none_saved`). "예전 2차 인증 키를 옮기지 못해 저장하지 않았습니다. 예전 로그인은 그대로 있습니다. 2차 인증 키를 직접 넣어 다시 보내세요"는 뜻의 글을 보인다. `saved`는 거짓이다. |
| 사이트 로그인 | 2차 인증 키 칸 | 칸 이름은 "2차 인증 키(선택)"이다(옛 이름 "인증 앱 설정 키(선택)"). 도움말(툴팁)에는 1.3절의 사실을 쓴다: 사이트가 인증 앱을 등록할 때 QR 코드와 함께 보여 주는 설정 키이고, 로그인할 때마다 바뀌는 6자리 인증번호가 아니다. base32 설정 키나 `otpauth://totp/...` 주소를 받는다. 비운 칸으로 덮어쓸 때 예전 키가 남는다는 줄은 도움말에 두지 않는다(2026-11-30 화면 글 결정). |
| 모든 화면 | 요청을 거절하는 버튼 | 버튼 이름은 "요청 거절"이다(옛 이름 "요청 취소"). 확인 글과 끝 화면도 "거절"로 쓴다(예: "요청을 거절할까요? 이 링크는 다시 열 수 없습니다.", "요청을 거절했습니다"). 서버 쪽은 바뀌지 않았다: 경로 `/api/cancel`, 답 200 `{"ok": true, "result": {"status": "cancelled"}}`, 상태 `cancelled`, 사유 `user_cancelled`(3.3절). |
| 저장 완료 | 저장된 줄(`saved: true`)의 `replaced`가 참 | 그 줄에 "덮어썼습니다"를 보인다(예: "기존 값을 덮어썼습니다."). 제출 답에는 `otp_kept`가 없으므로 화면은 2차 인증 키를 옮겼는지 말하지 않는다. |
| API 키, 비밀번호 | 값 규칙 안내 | 키체인에 넣는 값은 한글과 앞뒤 공백을 쓸 수 없다는 것을 짧게 알린다(예: "한글과 앞뒤 공백은 쓸 수 없습니다."). 근거는 1.3절이다: `security ... -w`는 영문 자판 밖 글자가 든 값을 16진수 문자열로 내보내고, 앞뒤 공백은 그대로 내보낸다. `.env`는 Hermes 본체가 한 줄 ASCII만 받는다. 규칙 자체는 바뀌지 않았다. |
| API 키, 비밀번호 | 키체인 저장 위치 줄, `target.keychain.keychain_file`이 있음(전용 항목) | 저장 위치에 키체인 이름 `hermes-<프로필>`을 보인다(예: "Mac 키체인 `hermes-default`"). 사용자가 화면에서 프로필을 바꾸면 저장은 바꾼 프로필의 키체인에 가므로 `hermes-<바꾼 프로필>`로 보인다. 허용 목록 항목(`keychain_file: null`)은 `target.keychain.default_keychain`이 문자열일 때 같은 자리, 같은 캡션으로 그 Mac의 기본 키체인 이름을 보이고(3.1절), `null`이면 그 줄이 없다. |
| API 키, 비밀번호 | 키체인 저장 위치 줄의 `unavailable_reason`이 `keychain_locked`, 또는 제출 답이 422 `store_unavailable`이고 `stores[].reason`이 `keychain_locked` | 그 줄에 "키체인 `hermes-<프로필>`이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없습니다. Hermes에게 키체인 잠금 해제를 요청하거나, 키체인 저장을 끄고 다시 보내세요"는 뜻의 글을 보인다. 화면에는 명령을 쓰지 않는다(2026-11-30 화면 글 결정). 아무 데도 쓰지 않았고 요청은 열려 있으므로, 키체인 저장을 끄거나 잠금을 푼 뒤 다시 보낼 수 있다. |
| 저장 완료 | 키체인 줄의 `keychain_created`가 참 | "키체인 `hermes-<프로필>`을 새로 만들었습니다. 처음 비밀번호는 프로필 이름입니다"는 뜻의 글을 보인다. 그 뒤에 "이 장비를 여러 사람이 쓰면 Hermes에게 키체인 비밀번호를 바꿔 달라고 하세요."를 보인다. 화면에는 명령을 쓰지 않는다(2026-11-30 화면 글 결정). |
| 키체인 비밀번호 바꾸기 | 여는 응답의 `kind`가 `keychain_password` | 제목은 "키체인 비밀번호 바꾸기"이고, 키체인 이름 `target.keychain_file.name`(예: `hermes-default`)을 보인다. 저장 위치 줄과 프로필 선택은 없다. 보내기 버튼과 "요청 거절" 버튼이 있다. |
| 키체인 비밀번호 바꾸기 | `target.keychain_file.needs_current`가 참 | "지금 비밀번호" 칸을 보인다. 거짓이면 이 칸을 보이지 않고 보내지 않는다(서버는 거짓인데 `current_password`가 오면 400 `invalid_payload`로 답한다). |
| 키체인 비밀번호 바꾸기 | 늘 | "새 비밀번호"와 "새 비밀번호 확인" 칸을 보인다. 두 칸이 다르면 보내지 않고 칸 옆에 다르다는 글을 보인다. 서버에는 `new_password` 하나만 보낸다(4절). 글자 규칙을 한 줄로 알린다: "한글과 앞뒤 공백은 쓸 수 없습니다." 규칙은 키체인 값 규칙(1.3절)과 같고, 측정으로 뺀 글자는 없다(14.3절 6번). 1자에서 1,024자다. |
| 키체인 비밀번호 바꾸기 | `target.keychain_file.exists`가 거짓 | 이 키체인이 아직 없고 보내면 새 비밀번호로 만든다는 뜻의 글을 보인다. |
| 키체인 비밀번호 바꾸기 | 새 비밀번호를 정하는 칸 옆 | "여기 넣는 새 비밀번호는 Hermes가 어디에도 적어 두지 않습니다. 잊으면 이 키체인에 든 값을 꺼낼 수 없습니다."를 보인다. 처음 상태로 돌아가는 방법은 화면에 쓰지 않는다(2026-11-30 화면 글 결정). |
| 키체인 잠금 해제 | 여는 응답의 `kind`가 `keychain_unlock` | 제목은 "키체인 잠금 해제"이고, 키체인 이름 `target.keychain_file.name`을 보인다. "비밀번호" 칸 하나, 보내기, "요청 거절"이 있다. 저장 위치 줄과 프로필 선택은 없다. |
| 키체인 비밀번호 바꾸기, 키체인 잠금 해제 | 제출 답이 422 `wrong_password` | 비밀번호 칸(바꾸기는 "지금 비밀번호", 잠금 해제는 "비밀번호") 옆에 "비밀번호가 맞지 않습니다. 다시 입력해 주세요."를 보이고 그 칸을 비워 다시 넣게 한다. 남은 시도 횟수는 서버가 알려 주지 않으므로 보이지 않는다. 5번째 실패의 답은 429 `too_many_attempts`이고 3.4절의 끝 화면으로 간다. |
| 키체인 비밀번호 바꾸기, 키체인 잠금 해제 | 제출 답이 422 `store_unavailable`이고 `reason`이 `keychain_state_changed` | "링크를 연 뒤 키체인 상태가 바뀌어 아무것도 바꾸지 않았습니다. 새 링크를 요청하세요"는 뜻의 글을 보인다. 요청은 열려 있지만, 여는 응답의 `needs_current`가 맞지 않으므로 화면은 다시 보내기 대신 이 글을 보인다. |
| 키체인 잠금 해제 | 제출 답이 422 `store_unavailable`이고 `reason`이 `keychain_missing` | "키체인 파일이 없어 열지 못했습니다"는 뜻의 글을 보인다. 아무것도 바뀌지 않았다. |
| 키체인 비밀번호 바꾸기, 키체인 잠금 해제 | 저장 중 | 다른 저장 화면과 같다: 13절의 "저장 중입니다. 이 창을 닫지 마세요."이고, 저장 중의 두 번째 보내기와 거절은 409 `saving_in_progress`다. |
| 키체인 비밀번호 바꾸기, 키체인 잠금 해제 | 완료(`status` `saved`) | `storage.action`이 `password_changed`이면 "비밀번호를 바꿨습니다", `unlocked`이면 "잠금을 풀었습니다"를 보이고, 키체인 이름 `storage.keychain_file`을 보인다. 저장소 줄은 없다(`stores`가 빈 목록). |
| 키체인 비밀번호 바꾸기, 키체인 잠금 해제 | 422 `storage_failed`이고 `result_unknown`이 참 | 다른 저장 화면과 같은 "저장했는지 알 수 없습니다" 끝 화면이다. `result_unknown`이 거짓이면 실패 알림을 보이고 다시 보낼 수 있게 한다. |
| `bitwarden_unlock` | 여는 응답의 `kind`가 `bitwarden_unlock` | 제목은 "Bitwarden 잠금 해제"이고, 그 아래에 목적 한 줄(`purpose`)을 보인다. 마스터 비밀번호 칸 하나(가려진 입력, 확인 칸 없음), 보내기 버튼, "요청 거절" 버튼이 있다. "비밀번호는 저장하지 않고 Bitwarden 잠금 해제에만 씁니다"는 뜻의 한 줄을 보인다. 저장 위치 줄과 프로필 선택은 없다. 비밀번호 칸에는 글자 규칙 안내가 없다(1.3절: 앞뒤 공백도 그대로 보낸다). 보내는 평문은 `{"kind": "bitwarden_unlock", "password": "..."}` 둘뿐이다(4절). |
| `bitwarden_unlock` | 제출 답 200 `delivered` | "비밀번호를 Hermes에 넘겼습니다. 잠금 해제 결과는 Slack 대화에서 알려 드립니다"는 뜻의 끝 화면이다. 잠금이 풀렸다고 말하지 않는다. 화면은 그 결과를 모른다(3.2절). |
| `bitwarden_unlock` | 제출 답 400 `invalid_payload` | 서버는 1,024자를 넘었거나 줄바꿈이 들어간 비밀번호에 이 답을 준다. 화면은 비밀번호 칸 옆에 "비밀번호는 1,024자까지 넣을 수 있습니다."를 보이고 다시 넣게 한다. 가려진 칸은 줄바꿈을 받지 않으므로 화면은 줄바꿈을 따로 막거나 말하지 않는다. 실패로 센다(5번째이면 429 `too_many_attempts`). |
| `aside_unlock` | 여는 응답의 `kind`가 `aside_unlock` | 제목은 "Aside 금고 잠금 해제"이고, 그 아래에 목적 한 줄(`purpose`)을 보인다. 잠긴 금고 계정(`target.aside.choices`)이 둘 이상이면 금고 계정마다 프로필 이름들(`profiles`)과 그 뒤 괄호 안의 계정(`account`, 보통 이메일)을 보이고 하나를 고르게 한다. `selected`가 있으면 처음부터 그것이 골라져 있다. 하나뿐이면 고르는 칸 없이 제목 바로 아래, 목적 줄 위에 "Aside 금고"와 그 프로필 이름과 계정을 보인다(키체인 잠금 해제의 제목, 키체인 이름, 목적 순서와 같다). Aside 비밀번호 칸 하나(가려진 입력, 확인 칸 없음), 보내기 버튼, "요청 거절" 버튼이 있다. "비밀번호는 저장하지 않고 Aside 금고 잠금 해제에만 씁니다"는 뜻의 한 줄을 보인다. 보내는 평문은 `{"kind": "aside_unlock", "password": "...", "aside_vault": "<고른 id>"}` 셋뿐이다(4절). 금고 계정을 고르지 않고 보내면 보내지 않고 선택 칸 아래에 "Aside 금고를 고르세요."를 보인다. |
| 사이트 로그인 | `target.stores`에 `aside_vault` 줄이 있음(2.1절) | 저장 위치 줄 "Aside 금고"를 Hermes vault 줄 아래에 보인다. 두 줄 모두 켜고 끌 수 있고, 적어도 하나는 켜져 있어야 보낼 수 있다. 줄이 `available` 거짓이면 그 줄을 켤 수 없게 하고 사유(예: `aside_not_running`이면 "Aside 앱이 떠 있지 않습니다")를 보인다. |
| 사이트 로그인 | `target.stores`가 `aside_vault` 한 줄뿐이고 그 줄의 `fixed`가 참(설정 `enabled_stores: [aside_vault]`, 11.14절) | Hermes vault 줄 없이 Aside 금고 줄 하나만 켜진 채로 보이고 끌 수 없다. 금고 계정 고르기는 위 줄과 같다. 명령 `!browser-credentials login`으로 띄운 페이지도 같다. |
| 사이트 로그인 | Aside 금고 줄이 켜져 있고 `target.aside.choices`가 둘 이상 | 금고 계정마다 프로필 이름들(`profiles`)과 그 뒤 괄호 안의 계정(`account`)을 한 항목으로 보이고 하나를 고르게 한다. 같은 금고 계정을 쓰는 프로필은 이미 한 항목으로 묶여 있다. `selected`가 있으면 처음부터 골라져 있다. 고르지 않고 보내면 보내지 않고 선택 칸 아래에 "Aside 금고를 고르세요."를 보인다. 고른 `id`를 제출의 `aside_vault`로 보낸다(4절). 하나뿐이면 고르는 칸 없이 그 `id`를 보낸다. 줄이 꺼져 있으면 `aside_vault`를 보내지 않는다. |
| 사이트 로그인 | Aside 금고 줄이 켜져 있고, `target.aside.overwrite`가 참이고, 고른 금고 계정의 `count`가 1 이상 | 보내기 버튼 바로 위에 "Aside 금고: 같은 아이디의 로그인이 있으면 덮어씁니다."를 보인다. 서버도 이때만 고치기를 허락한다(6.5절). 그 밖에는 이 글이 없다. |
| 사이트 로그인 | 저장 완료, Aside 금고 줄 | `saved` 참이면 넣었는지 고쳤는지(`replaced`)를 보이고, `saved`가 `null`이면 "Aside 금고에 저장됐는지 알 수 없습니다. Aside 금고에서 직접 확인하세요"를 보인다. `saved` 거짓이면 10절 풀이의 뜻을 보인다. |
| `aside_unlock` | 제출 답 200 `delivered` | "비밀번호를 Hermes에 넘겼습니다. 잠금 해제 결과는 Slack 대화에서 알려 드립니다"는 뜻의 끝 화면이다. 잠금이 풀렸다고 말하지 않는다. |
| `aside_unlock` | 제출 답 400 `invalid_payload` | `bitwarden_unlock`의 같은 답과 같다: 비밀번호 칸 옆에 "비밀번호는 1,024자까지 넣을 수 있습니다."를 보이고 다시 넣게 한다. 실패로 센다(5번째이면 429 `too_many_attempts`). |


## README에 들어갈 사실

README 카드는 이 목록만 보고 설치 절과 키체인 절을 쓴다. 근거는 8.4절, 8.5절, 8.6절, 11.4절에서 11.6절, 14.3절이다.

1. 이 플러그인 전용 키체인 항목은 Hermes 프로필마다 따로 있는 키체인 파일 `~/Library/Keychains/hermes-<프로필>.keychain-db`에 들어간다. 예: `default` 프로필은 `hermes-default.keychain-db`다. 이 파일은 macOS 키체인 접근(Keychain Access)의 검색 목록에 넣지 않는다.
2. 키체인 파일은 그 프로필의 첫 키체인 저장이 만든다. 처음 비밀번호는 프로필 이름이다(`default` 프로필이면 `default`). 플러그인은 비밀번호가 처음 비밀번호인 동안 잠긴 파일을 스스로 연다. 그래서 처음 쓰는 사람은 키체인 비밀번호를 정하지 않아도 바로 쓸 수 있다.
3. 처음 비밀번호를 그대로 써도 되는 것은 장비 한 대를 한 사람이 쓸 때뿐이다. 한 장비를 여러 사람이 쓰면 키체인 비밀번호를 꼭 바꿔 쓰라고 강하게 권고한다. 처음 비밀번호는 프로필 이름이라 누구나 알 수 있기 때문이다.
4. 비밀번호를 처음 비밀번호에서 바꿨는지는 플러그인 상태 파일 `<프로필 폴더>/secure-input/keychain-state.json`(`password_state`: `initial` 또는 `changed`)에 적힌다. 비밀번호 자체는 어디에도 적지 않는다. 비밀번호를 바꾼 뒤 파일이 잠기면 플러그인은 스스로 열지 않고 키체인 저장을 `keychain_locked`로 거절한다.
5. 값을 읽는 명령의 모양: `security find-generic-password -s hermes-secure-input.<이름> -a hermes-secure-input -w ~/Library/Keychains/hermes-<프로필>.keychain-db`. 키체인 값을 쓰는 프로그램은 이 명령처럼 파일 경로를 붙여 직접 읽는다. 플러그인을 거치지 않는다.
6. 자동 잠금 설정은 `keychain_lock_after_seconds`다(`hermes config set plugins.entries.browser-credentials.settings.keychain_lock_after_seconds 300`). 기본값은 300초이고, 0이면 시간으로는 잠그지 않으며, 그 밖에는 30에서 86400 사이의 정수를 받는다. 잠자기에 잠그는 설정은 늘 켜진다.
7. 잠금이 풀린 키체인 파일은 같은 macOS 사용자로 도는 다른 프로그램이 묻지 않고 읽는다. 다른 프로필(같은 장비의 다른 Hermes 프로필)도 같은 macOS 사용자라 읽을 수 있다. 비밀번호를 바꾸고 자동 잠금 시간을 짧게 두면 열려 있는 동안만 노출된다. 프로필을 확실히 가르려면 프로필마다 macOS 사용자를 따로 둔다.
8. 허용 목록(`keychain_items`)의 항목은 다른 프로그램이 정해진 이름으로 읽는 기존 항목이라, 지금처럼 로그인 키체인에 그대로 쓴다.
9. 0.2판이 로그인 키체인에 만든 전용 항목(`hermes-secure-input.<이름>`)은 새 프로필 파일로 옮겨지지 않는다(플러그인은 옮기지 않는다). 겹침 확인도 그 항목을 보지 않는다. 필요하면 값을 다시 넣고, 로그인 키체인의 옛 항목은 직접 지운다.
10. 키체인 비밀번호를 바꾸려면 에이전트에게 "키체인 비밀번호를 바꿔 줘"처럼 말하거나(에이전트가 `browser_credentials_request`에 `kind="keychain_password"`로 요청한다) 명령 `/browser-credentials keychain-password`(Slack에서는 `!browser-credentials keychain-password`)를 친다. 일회용 링크에서 새 비밀번호를 두 번 넣는다. 이미 바꾼 적이 있으면 지금 비밀번호도 넣는다. 대상은 늘 그 대화의 프로필 키체인이다.
11. 바꾼 비밀번호는 어디에도 저장되지 않는다(플러그인, 상태 파일, 로그, Slack 어디에도). 잊으면 그 키체인의 값을 꺼낼 수 없다. 그때는 키체인 파일을 지우고 값을 다시 넣어야 한다.
12. 비밀번호를 바꾼 뒤 키체인이 잠기면(재시동, 자동 잠금 시간 `keychain_lock_after_seconds`, 잠자기) 플러그인은 스스로 열지 못한다. 이때 에이전트가 잠금 해제 링크를 보내고, 사용자는 그 링크에서 비밀번호를 넣어 연다. 직접 열려면 `/browser-credentials keychain-unlock`(Slack에서는 `!browser-credentials keychain-unlock`)을 친다.
13. 에이전트는 키체인 값을 쓰는 명령을 돌리기 전에 열기 도구 `browser_credentials_unlock`을 `target` `keychain`으로 먼저 부른다. 처음 비밀번호인 동안에는 이 도구가 사람에게 묻지 않고 연다. 도구 결과에는 값과 비밀번호가 없다.
14. 비밀번호를 프로필 이름으로 되돌리면 처음 상태로 돌아간다(상태 `initial`). 그 뒤에는 잠겨도 플러그인이 다시 스스로 연다.
15. 키체인 비밀번호 바꾸기는 `browser_credentials_request`의 `kind="keychain_password"`이고, 키체인 열기는 `browser_credentials_unlock`의 `target` `keychain`이다. 새 명령은 `/browser-credentials keychain-password`와 `/browser-credentials keychain-unlock` 둘이다. 두 명령은 `--purpose`만 받는다.

Bitwarden 잠금 해제(11.8절, 14.4절)에 관한 사실:

16. Slack 같은 대화에서는 Hermes 본체가 Bitwarden 마스터 비밀번호를 물을 수 없다. 에이전트가 `browser_credentials_unlock`(`target="bitwarden"`)을 부르면 사용자는 일회용 링크에서 마스터 비밀번호를 넣는다. 비밀번호는 Hermes가 Bitwarden CLI(`bw unlock`)에 한 번 넘기고 어디에도 저장하지 않는다. 잠금이 풀린 상태는 그 Hermes 프로세스의 메모리에만 있고, 마지막으로 쓴 뒤 30분이 지나면 다시 잠긴다.
17. 이 장비에 Bitwarden CLI `bw`가 있어야 한다(예: `brew install bitwarden-cli`). 다른 곳에 있으면 본체 설정 `vault.bitwarden.binary_path`에 경로를 둔다.
18. 처음 한 번은 `bw`가 Bitwarden 계정에 로그인해야 한다. 플러그인은 개인 API 키로 로그인한다. API 키는 Bitwarden 웹 금고의 계정 설정 > 보안 > 키에서 만든다. client_id와 client_secret을 플러그인 키체인 항목 `bitwarden-client-id`, `bitwarden-client-secret`(프로필 키체인 `hermes-<프로필>`)에 넣어 두면 된다. 에이전트가 없는 값을 `browser_credentials_request(kind="api_key", stores=[키체인만])`로 받아 간다. 두 값은 `bw login`의 자식 환경에만 들어간다.
19. 기본 서버(bitwarden.com, 미국)가 아니면 첫 로그인 전에 `bw config server <주소>`를 한 번 돌린다(예: 유럽 `https://vault.bitwarden.eu`, 자체 서버 주소). 플러그인은 서버 주소를 정하지 않는다.
20. 프로필마다 Bitwarden 로그인 상태를 나눌 수 있다(14.4절 측정). 방법은 프로필마다 게이트웨이를 따로 띄우고, 그 프로필의 `.env`에 `BITWARDENCLI_APPDATA_DIR=<그 프로필 전용 폴더>`를 두는 것이다. 본체의 `bw` 자식과 플러그인의 `bw` 자식이 둘 다 그 값을 물려받는다. 두지 않으면 같은 macOS 사용자의 모든 프로필이 `~/Library/Application Support/Bitwarden CLI/`의 한 로그인 상태를 쓴다. 한 게이트웨이 프로세스가 여러 프로필을 함께 도는 방식(multiplex)에서는 나눠지는지 측정하지 않았다(확인 못함).
21. 설정 `intercept_core_unlock`(기본 켜짐)은 본체 `browser_vault action=unlock backend=bitwarden` 호출을 막고 에이전트에게 `browser_credentials_unlock`을 쓰라고 알린다. 끄려면 `hermes config set plugins.entries.browser-credentials.settings.intercept_core_unlock false`.

Aside 금고 잠금 해제(11.9절)와 명령 두 개(11.6절)에 관한 사실:

22. Aside 브라우저의 금고(Aside Vault)가 잠기면 Aside 브라우저 자동화가 저장된 로그인을 자동 입력하지 못한다. 에이전트가 `browser_credentials_unlock`(`target="aside"`)을 부르면 플러그인은 먼저 키체인에 든 Aside 비밀번호로 열기를 한 번 해 보고, 없거나 틀리면 일회용 링크를 보낸다. 사용자는 그 링크에서 Aside 비밀번호를 넣는다. 비밀번호는 저장하지 않는다.
23. 키체인 값을 먼저 쓰려면 Aside 비밀번호가 든 기존 로그인 키체인 항목을 허용 목록 `keychain_items`에 올리고, 그 `id`를 설정 `aside_password_keychain_item`에 둔다(`hermes config set plugins.entries.browser-credentials.settings.aside_password_keychain_item <허용 목록 id>`). Aside 프로필이 금고 계정 여럿에 연결돼 있으면 `{"<금고 식별자>": "<허용 목록 id>"}` 표로 둔다. 금고 식별자는 도구 결과의 `vaults[].id`(8자)다. 링크로 받은 값은 키체인에 쓰지 않는다.
24. Aside 앱이 떠 있어야 한다. 플러그인은 Aside 앱을 띄우지 않는다. 앱이 떠 있지 않으면 도구는 `unavailable`/`aside_not_running`으로 끝난다.
25. 금고 화면을 열면 Aside가 그 화면에 보인 항목의 비밀번호를 `~/Library/Caches/Aside/<프로필 폴더>/Cache/Cache_Data/`에 평문으로 남긴다. 플러그인은 금고 화면을 연 동작마다 그 동작이 만든 금고 캐시 파일만 지운다. 그 전부터 있던 캐시 파일은 건드리지 않는다.
26. Aside 금고가 스스로 다시 잠기는 시간은 Aside 설정을 따른다. 플러그인이 정하지 않는다. 열린 상태는 Aside 앱 안에 있어 같은 Aside를 쓰는 모든 대화와 프로그램이 함께 쓴다.
27. 사람이 직접 링크를 띄우는 명령은 `/browser-credentials bitwarden-unlock`과 `/browser-credentials aside-unlock`이다(Slack에서는 `!browser-credentials bitwarden-unlock`, `!browser-credentials aside-unlock`). 두 명령은 `--purpose`만 받는다. 명령은 곧바로 시작했다고 답하고, 비밀번호가 필요하면 링크를 보내고, 끝나면 결과를 그 대화에 알린다.
28. 명령으로 연 Bitwarden 금고는 같은 Hermes 프로세스의 같은 프로필에서 에이전트도 쓴다. 마지막으로 쓴 뒤 30분이 지나면 다시 잠긴다. 명령을 친 대화의 세션이 끝날 때 함께 잠기는지는 게이트웨이가 명령 처리에 세션을 묶는지에 달려 있다(11.6절).

로그인을 Aside 금고에 저장하기(2.1절, 9.4절)에 관한 사실:

29. 이 장비에 Aside가 있고 금고가 연결된 프로필이 있으면, 사이트 로그인 입력 페이지에 저장 위치 "Aside 금고"가 Hermes vault 아래에 하나 더 보인다. 기본으로는 Hermes vault만 켜져 있고, 사람이 둘 다 켜면 한 번 넣은 로그인이 두 곳에 함께 저장된다. 끄려면 `hermes config set plugins.entries.browser-credentials.settings.aside_vault_enabled false`.
30. Aside 금고는 브라우저 프로필이 아니라 프로필에 연결된 금고 계정 단위다. 금고 계정이 둘 이상이면 페이지에서 고른다. 같은 금고 계정을 쓰는 프로필은 한 항목으로 묶여 보인다.
31. 고른 금고 계정에 같은 사이트, 같은 아이디의 항목이 있으면 플러그인은 쓰지 않는다. 덮어쓰려면 에이전트가 `overwrite=true`로 요청해야 하고, 그때는 그 항목의 비밀번호만 고친다(2차 인증 키는 고치지 않는다). 같은 아이디 항목이 둘 이상이면 고치지 않는다.
32. 금고가 잠겨 있으면 플러그인은 설정 `aside_password_keychain_item`의 키체인 값으로 한 번 연다. 그 설정이 없거나 값이 틀리면 저장하지 않고, 결과 글이 `browser_credentials_unlock`을 먼저 부르라고 알린다.
33. 저장 여부는 Aside 금고의 감사 로그로만 판단한다. 정한 시간 안에 기록이 없으면 "저장됐는지 알 수 없음"으로 알린다. 실패로 단정하지 않는다. Aside는 명령이 끝난 뒤에도 저장을 마칠 수 있기 때문이다.
34. 저장할 때 Aside가 브라우저 캐시에 평문으로 남기는 파일(금고 항목 응답, 비밀번호 노출 확인 주소)은 그 저장이 만든 것만 지운다. 지우지 못하면 결과 글이 알린다.
35. 동기화가 켜진 금고 계정(`sync` 참)에 저장하면 그 항목의 암호화된 사본이 Aside 서버로 간다. 이것은 Aside 금고 자체의 동작이고 플러그인이 끌 수 없다. `browser_credentials_check`는 금고 계정마다 `sync`를 보인다(입력 페이지는 보이지 않는다).

저장된 자격증명 목록 조회(11.10절)에 관한 사실:

36. 에이전트 도구 `browser_credentials_inventory`와 명령 `/browser-credentials list`(Slack에서는 `!browser-credentials list`)는 저장된 자격증명이 저장소마다 몇 개이고 어느 사이트, 어느 `.env` 변수, 어느 키체인 항목에 대한 것인지 보여 준다. 조회 전용이고 값은 읽지 않는다. 결과와 글에는 값, 값의 길이, 값에서 만든 어떤 것도 없다.
37. 보는 저장소는 Hermes vault(켜져 있으면 Bitwarden 같은 다른 Hermes 로그인 백엔드도), 이 프로필의 `.env`, 이 프로필의 키체인 파일 `hermes-<프로필>`, 로그인 키체인, Aside 금고다. `--store <이름>`(여러 번 쓸 수 있다. `hermes_vault`, `env`, `keychain`, `aside_vault`, `bitwarden` 등)으로 고르고, `--site <호스트>`로 그 사이트와 하위 도메인만 남긴다. 예: `!browser-credentials list --site example.com`.
38. 로그인 아이디는 앞 두 글자만 보이고 나머지는 `***`이다(예: `le***@gmail.com`). Aside 금고의 아이디는 암호화되어 있어 보이지 않고 사이트만 보인다. 로그인 칸에 아이디를 쳐야 하면 에이전트는 이 도구가 아니라 Hermes `browser_vault action=list`를 쓴다.
39. 잠긴 로그인 금고는 열지 않고 "잠김, 건수 모름"으로 보인다. Bitwarden이 잠겨 있으면 `!browser-credentials bitwarden-unlock`으로 연 뒤 다시 조회한다. 키체인 두 곳(이 프로필의 키체인 파일과 로그인 키체인)은 잠겨 있어도 열지 않고 항목 이름과 건수를 보인다. 잠긴 키체인도 값 없는 항목 속성은 내주기 때문이다. 키체인 항목에는 사이트 주소나 로그인 아이디가 없다. 로그인 키체인은 플러그인 항목과 허용 목록 항목만 이름이 보이고, 다른 프로그램의 항목은 건수만 보인다.
40. 이 대화의 프로필만 사이트와 아이디까지 보이고, 다른 프로필은 건수만 보인다(Hermes vault 건수, `.env` 변수 수, 키체인 파일이 있는지). 다른 프로필의 키체인 파일은 열지도, 잠김을 묻지도 않는다.
41. 조회할 때마다 플러그인 로그(`logs/secure-input.jsonl`)에 `inventory` 줄 하나가 남는다. 그 줄에는 조회했다는 사실과 저장소별 상태, 건수만 있고 사이트, 아이디, 변수 이름, 키체인 항목 이름은 없다.
