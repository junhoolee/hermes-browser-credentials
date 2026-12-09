# hermes-browser-credentials

[English README](README.md)

`browser-credentials`은 Hermes에 자격증명을 넣을 때 값이 Slack을 거치지 않게 하는 Hermes 플러그인이다.
Hermes(Hermes Agent)는 Slack 같은 채팅에서 AI 에이전트를 돌리는 프로그램이다.
플러그인은 Hermes에 도구와 명령을 더하는 추가 기능 묶음이다.
자격증명은 API 키, 사이트 로그인 정보(아이디와 비밀번호), 이 Mac의 스크립트가 키체인에서 읽는 비밀번호, 로그인 도중 사이트가 요구하는 일회용 코드를 말한다.
같은 입력 페이지로 Bitwarden 금고나 Aside 금고를 여는 비밀번호도 받는다. Hermes는 그 비밀번호를 금고를 여는 데 한 번 쓰고 저장하지 않는다(아래 "Bitwarden 금고 열기", "Aside 금고 열기").

이 플러그인이 하는 일은 이렇다.

- Slack 대화에는 "입력 페이지 열기" 링크 버튼이 달린 메시지만 간다.
- 링크는 Hermes가 도는 컴퓨터가 그 요청 하나를 위해 잠깐 띄운 입력 페이지를 연다.
- 사용자는 그 페이지에 값을 넣는다. 값은 브라우저에서 암호화된 채 Hermes가 도는 컴퓨터로 바로 간다.
- Hermes가 도는 컴퓨터가 값을 받아 사용자가 고른 저장 위치에 저장한다. Slack 메시지는 "저장 완료" 같은 결과 문장으로 바뀐다.

## 왜 Slack을 거치지 않는가

채팅 메시지에 적은 값은 Slack 서버를 지나간다.
Slack은 기본 설정에서 메시지를 워크스페이스가 있는 동안 계속 보관한다([Slack 도움말](https://slack.com/help/articles/115005393586-Edit-message-retention-settings-for-specific-conversations): "By default, Slack will retain all messages for the lifetime of your workspace").
Slack 모달(Slack 앱이 띄우는 입력 창)에 넣은 값도 Slack 서버를 지나간다.
Slack 공식 문서도 모달에서 비밀번호 같은 정보를 받지 말라고 한다([Slack Modals 문서](https://docs.slack.dev/surfaces/modals/)의 "Don't prompt for login information").
Hermes 본체에도 로그인 일회용 코드를 받는 Slack 버튼이 있다. 그 버튼이 여는 입력 창이 Slack 모달이다.
그래서 이 플러그인은 값을 Slack이 아닌 별도 페이지로 받는다.

## 넣을 수 있는 것과 저장되는 곳

먼저 용어 두 가지를 푼다.

- 프로필: Hermes 안의 독립된 작업 공간이다. 프로필마다 설정, `.env`, vault가 따로 있다. `default` 프로필의 폴더는 `~/.hermes`이고, 다른 프로필의 폴더는 `~/.hermes/profiles/<프로필 이름>`이다.
- 저장 위치: 값을 넣는 곳이다. 아래 다섯 곳이 있다. 괄호 안은 입력 페이지가 쓰는 이름이다.
  - `.env`("설정 파일(.env)"): 프로필 폴더에 있는 환경 변수 파일이다. Hermes는 API 키를 이 파일에서 읽는다. 값은 암호화되지 않는다.
  - vault("Hermes 암호화 저장소(vault)"): 프로필마다 있는 Hermes의 암호화 저장소다. Hermes는 여기에 저장한 로그인 정보로 브라우저의 로그인 화면을 자동으로 채운다.
  - Aside 금고("Aside 금고"): Hermes 컴퓨터에 있는 Aside 브라우저의 비밀번호 금고다. 사이트 로그인에만 쓴다. Aside가 준비된 장비에서만 나온다(아래 "Aside 금고에 로그인 저장하기").
  - Bitwarden("Bitwarden"): Hermes가 쓰는 Bitwarden 금고다. 사이트 로그인에만 쓴다. Hermes가 그 금고를 열어 두었거나 에이전트가 이 저장 위치를 고른 요청에서만 나온다(아래 "Bitwarden에 로그인 저장하기").
  - Mac 키체인("Mac 키체인"): macOS가 비밀번호를 보관하는 곳이다. 플러그인은 macOS의 `/usr/bin/security` 명령으로 쓴다. 이 플러그인 전용 항목은 프로필마다 따로 있는 키체인 파일 `~/Library/Keychains/hermes-<프로필>.keychain-db`에 들어간다(아래 "프로필 키체인과 그 비밀번호"). 허용 목록 `keychain_items`의 항목은 Hermes를 돌리는 macOS 사용자 계정의 기본 키체인(보통 `login`)에 그대로 남는다.

| 넣는 것 | 고를 수 있는 저장 위치 | 처음에 켜져 있는 저장 위치 |
|---|---|---|
| API 키 | `.env`, Mac 키체인. 둘 다 켜도 된다. | `.env` |
| 사이트 로그인(아이디 종류, 아이디, 비밀번호, 선택으로 인증 앱 설정 키) | vault, 그리고 나오는 요청에서는 Aside 금고와 Bitwarden. 여럿을 함께 켜도 된다. | vault |
| 키체인 비밀번호(이 Mac의 스크립트가 키체인에서 읽는 비밀번호) | Mac 키체인만 | Mac 키체인 |
| 로그인 도중의 일회용 코드 | 없음. 어디에도 저장되지 않는다. | 없음 |

저장 위치마다 저장되는 모양은 이렇다.

- `.env`: 저장할 프로필의 `.env`에 `변수이름=값` 꼴의 한 줄로 저장된다. 같은 변수의 줄이 이미 있으면 그 줄을 덮어쓴다. 덮어쓰는 것은 덮어쓰기를 허용한 요청뿐이다(아래 "이미 값이 있을 때"). 다른 변수의 줄은 바뀌지 않는다. 저장이 실패하면 파일은 저장 전 그대로다.
- vault: 저장할 프로필의 vault에 그 사이트 주소의 로그인 항목으로 저장된다. 같은 사이트 주소에 같은 아이디로 저장해 둔 항목이 있으면, 덮어쓰기를 허용한 요청만 그 항목을 덮어쓴다. 이때 새 항목을 저장한 뒤 예전 항목을 지운다. "2차 인증 키(선택)" 칸을 비워 두면 예전 항목의 인증 앱 설정 키가 새 항목으로 옮겨진다. 그 키를 옮기지 못하면 아무것도 저장하지 않고 예전 항목이 그대로 남는다. 다른 아이디로 저장한 항목은 그대로 남는다.
- Aside 금고: 사용자가 고른 Aside 금고 계정에 로그인 항목으로 저장된다. 같은 사이트, 같은 아이디의 항목이 이미 있으면 덮어쓰기를 허용한 요청만 그 항목의 비밀번호를 고친다. 규칙은 아래 "Aside 금고에 로그인 저장하기"에 있다.
- Bitwarden: Bitwarden 금고에 로그인 항목으로 저장된다. 같은 사이트, 같은 아이디의 항목이 이미 있으면 덮어쓰기를 허용한 요청만 그 항목의 비밀번호를 고친다. 규칙은 아래 "Bitwarden에 로그인 저장하기"에 있다.
- Mac 키체인: 키체인 항목 하나에 저장된다. 키체인 항목은 service와 account라는 두 이름으로 찾는다. 이름이 정해지는 방법은 아래 "키체인 항목의 이름"에 있다. 같은 이름의 항목이 이미 있으면 덮어쓰기를 허용한 요청만 그 값을 덮어쓰고, 예전 값은 되돌릴 수 없다.
- 일회용 코드: Hermes가 지금 진행 중인 로그인 화면의 코드 칸에 한 번 입력하고 버린다.

API 키와 키체인 비밀번호에는 영문 키보드로 칠 수 있는 글자(ASCII의 영문, 숫자, 기호, 공백)만 넣을 수 있다. API 키는 4,096자까지 넣을 수 있다. Mac 키체인에 넣는 값(키체인 비밀번호, 그리고 Mac 키체인을 켠 API 키)은 1,024자 이하여야 하고, 맨 앞과 맨 뒤에 공백을 둘 수 없다. 까닭은 이렇다. 스크립트가 값을 읽는 명령 `security find-generic-password ... -w`는 영문 키보드 밖의 글자가 든 값을 16진수 문자열로 내보내고, 맨 앞과 맨 뒤의 공백은 그대로 내보낸다. `.env`에 넣는 값은 한 줄의 ASCII여야 한다. Hermes 본체가 `.env`에 그런 값만 받기 때문이다. 사이트 로그인 비밀번호에는 줄바꿈과 제어 문자를 뺀 어떤 글자든 1,024자까지 넣을 수 있고, 맨 앞과 맨 뒤의 공백까지 입력한 그대로 저장한다.

vault를 미리 만들거나 잠금을 풀어 둘 필요는 없다. 그 프로필에 vault가 아직 없으면 첫 로그인을 저장할 때 Hermes가 vault 파일과 그 열쇠를 만든다.

아이디 종류는 입력 페이지에서 "이메일", "사용자 이름", "전화번호" 버튼 중 하나를 눌러 고른다.
고른 종류에 따라 입력 페이지의 아이디 칸 이름과 예시가 바뀌고, 종류는 vault 항목에 함께 저장된다. Hermes가 로그인 화면을 채우는 방식은 종류와 관계없이 같다.
인증 앱은 시간마다 바뀌는 로그인 코드를 만드는 휴대폰 앱이다. 이런 방식의 코드를 TOTP라고 부른다.
인증 앱 설정 키는 사이트가 인증 앱에 계정을 등록할 때 QR 코드와 함께 보여 주는 키다. 로그인할 때마다 바뀌는 6자리 인증번호가 아니다. 입력 페이지는 이 칸을 "2차 인증 키(선택)"라고 부르고, base32 설정 키나 `otpauth://totp/...` 주소를 받는다.
설정 키를 함께 저장하면, 나중에 그 사이트가 로그인 도중 코드를 물을 때 Hermes가 키로 코드를 직접 만들어 넣는다. 이때는 입력 페이지가 열리지 않는다.

### 키체인 비밀번호

키체인 비밀번호 요청은 이 Mac의 스크립트가 `security` 명령으로 Mac 키체인에서 읽는 비밀번호를 받을 때 쓴다. 예를 들어 백업 스크립트가 읽는 비밀번호다.
값은 Mac 키체인에만 저장된다.
입력 페이지에서 같은 비밀번호를 두 칸에 한 번씩 넣는다. 두 칸이 같아야 보낼 수 있다.
값의 규칙은 위의 Mac 키체인 규칙과 같다.
Slack 메시지와 입력 페이지에서 이 요청의 종류는 "비밀번호"로 나온다.
입력 페이지에서 프로필은 고르지 않는다. Slack 메시지에 나오는 프로필은 기록(아래 "기록")을 남길 프로필이고, 에이전트가 도구 인자 `target_profile`로 정하지 않으면 요청이 나온 대화의 프로필이다. 이 플러그인 전용 항목은 그 프로필의 키체인 파일에 저장된다.

### 키체인 항목의 이름

에이전트나 명령은 키체인 항목의 이름 하나(`keychain_item`)만 넘긴다. 플러그인이 그 이름으로 실제 항목을 정한다.

- 키체인 허용 목록에 있는 이름: 허용 목록은 사용자가 설정 `keychain_items`에 적어 둔 기존 키체인 항목의 목록이다(아래 "기존 키체인 항목을 쓰게 하기"). 넘긴 이름이 목록 항목의 `id`와 같으면 그 항목에 적힌 service와 account의 기존 키체인 항목에 쓴다. 허용 목록 항목은 키체인 비밀번호 요청에서만 쓸 수 있다. API 키 요청에 허용 목록 `id`를 넘기면 도구가 요청을 거절한다.
- 허용 목록에 없는 이름: 프로필 키체인 파일 안의 이 플러그인 전용 항목이 된다. service는 `hermes-secure-input.<이름>`, account는 `hermes-secure-input`이다. 이름은 영문 소문자, 숫자, `-`로 된 1자부터 40자까지이고, 첫 글자는 영문 소문자나 숫자다.
- 이 플러그인 전용 항목이 아직 없으면 입력 페이지에 "새 항목입니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 값을 보낸 뒤 그 프로그램의 설정에서 직접 확인하세요."가 나온다. 에이전트가 받는 결과에는 다른 안내가 붙는다. 그 안내는 이 항목을 읽는 프로그램이 아직 없고, 확인은 사용자가 그 프로그램의 설정에서 해야 하며, 에이전트는 사용자에게 항목 이름과 키체인 계정 이름을 알려 주고 키체인 항목의 값은 읽지 말라고 말한다. 새 항목을 읽게 스크립트를 고치는 일은 사용자가 한다.
- API 키를 Mac 키체인에 저장할 때 에이전트가 이름을 넘기지 않으면(`!browser-credentials key` 명령은 넘기지 않는다), 변수 이름을 소문자로 바꾸고 `_`를 `-`로 바꾼 이름을 쓴다. 예를 들어 `EXA_API_KEY`는 service `hermes-secure-input.exa-api-key`에 저장된다. 그 이름이 위 이름 규칙에 맞지 않거나(예: `_`로 시작하는 변수, 40자보다 긴 이름) 허용 목록 항목의 `id`, `service`, `account` 가운데 하나와 같으면(대소문자는 가리지 않는다), 에이전트가 이름을 따로 넘기지 않는 한 그 키는 Mac 키체인에 저장할 수 없다. `!browser-credentials key` 명령은 이름을 넘기지 못하므로 그런 키는 `.env`에 저장한다. 에이전트가 그런 키에 Mac 키체인 저장을 요청하면 링크를 만들지 않고 에이전트에게 이름을 넘기라고 알린다. 그렇지 않으면 링크는 만들어지고, 입력 페이지의 Mac 키체인 줄에 "지금은 Mac 키체인에 저장할 수 없습니다."와 "키체인 항목 이름이 이름 규칙에 맞지 않습니다."가 나온다.

### 저장 위치가 미리 켜지는 방식

입력 페이지의 "저장 위치" 목록에는 그 종류가 쓸 수 있는 저장 위치가 한 줄씩 나온다.

- 에이전트는 요청할 때 켤 저장 위치와 그 이유를 정할 수 있다. 에이전트가 정한 저장 위치는 미리 켜져 있고, 이유는 "AI 모델이 이 저장 위치에 적은 이유" 아래에 따옴표로 묶인 인용으로 보인다. Slack 메시지에도 글머리 기호 한 줄로 나온다. 줄 이름 `Hermes가 적은 이유(Mac 키체인)`이 굵은 글씨로 오고, 두 칸 띄운 뒤 따옴표로 묶인 이유 `"..."`가 온다. 둘 사이에 쌍점은 없다. 이유 안의 큰따옴표(`"`)는 작은따옴표(`'`)로 바뀌어 나온다. 그래서 이유 글이 따옴표를 닫고 플러그인이 한 말처럼 이어 쓸 수 없다.
- Slack 메시지의 사실들은 글머리 기호 목록 하나이고, 사실마다 한 줄이다. 줄마다 플러그인이 정한 줄 이름("목적", "저장 위치" 등)이 굵은 글씨로 앞에 오고 그 뒤에 글이 온다. 제목은 큰 머리글이고, 시한 줄의 첫 문장과 덮어쓰기 경고가 굵은 글씨다. 이유, 목적 문구, 이름표, 허용 목록의 `label`과 `used_by`는 줄 이름 뒤에 서식 없는 글(Block Kit `rich_text`의 `style` 없는 `text` 요소)로 적힌 그대로 간다. 플러그인은 이 글로 링크, 멘션, 채널, 이모지, 날짜 요소를 만들지 않는다. 시험 메시지에서 Slack은 이런 글을 서식 없는 글로 바꾸지 않고 저장했고, Slack Block Kit Builder 미리보기도 적힌 그대로 보였다. `*굵게*`, `_기울임_`, `~취소선~`, `` `코드` ``, `:smile:` 같은 이모지 이름, 주소, 링크 문법, 가짜 id로 쓴 멘션 문법이 서식, 이모지 그림, 링크, 멘션이 되지 않고 글자 그대로 남았다. 결과 메시지(이름표가 들어간다)도 같다. 다만 Slack이 아닌 대화(CLI, Desktop, 다른 메신저)의 글 메시지와, Slack 버튼 메시지를 보내지 못해 대신 보내는 글 메시지는 Hermes 게이트웨이가 보이는 모양을 정한다. 이 플러그인은 그 글 메시지의 서식을 막지 못하므로, 그곳에서는 이 글이 서식이나 링크로 보일 수 있다.
- 에이전트가 정하지 않으면 위 표의 "처음에 켜져 있는 저장 위치"가 켜진다.
- API 키는 에이전트가 정했든 정하지 않았든, 어느 프로필에서든 그 변수 이름으로 저장에 성공한 적이 있는 저장 위치도 켜진다(그 값을 지운 뒤에도 켜진다. 아래 "사본 기록 파일").
- 저장 위치가 두 곳인 API 키는 사용자가 줄마다 켜고 끈다. Aside 금고 줄이 있는 사이트 로그인도 저장 위치가 두 곳이고 사용자가 줄마다 켜고 끈다. Aside 금고 줄이 없는 사이트 로그인과 키체인 비밀번호는 저장 위치가 한 곳뿐이라 끌 수 없다. 한 곳 이상 켜야 보낼 수 있다.
- API 키의 `.env`를 끄면 "Hermes는 이 키를 `.env`에서 읽습니다. 끄면 Hermes는 이번에 넣는 키를 쓰지 못하고, `.env`에 이미 값이 있으면 그 값은 바뀌지 않습니다."라는 경고가 나온다.
- 경고가 나와도 그대로 보낼 수 있다. 에이전트는 저장 위치를 켜거나 끄지 못하게 잠글 수 없다.

### 여러 저장 위치에 저장할 때

켠 저장 위치마다 같은 값을 `.env`, vault, Aside 금고, Bitwarden, Mac 키체인 순서로 쓴다. 저장 위치를 둘 이상 켤 수 있는 것은 API 키(`.env`와 Mac 키체인)와 Aside 금고 줄이나 Bitwarden 줄이 있는 사이트 로그인(vault, Aside 금고, Bitwarden)이다.

- 플러그인은 쓰기 전에 켠 저장 위치를 모두 점검한다. 하나라도 쓸 수 없으면 아무 데도 쓰지 않는다(쓸 수 없는 까닭이 잠김 같은 저장 위치 쪽 사유이면 요청이 바로 끝날 수 있다. 아래 "Aside 금고에 로그인 저장하기"의 "페이지에서 고칠 수 없는 저장 위치 실패"). 페이지에는 "아무 데도 저장하지 않았습니다"와 쓸 수 없는 저장 위치, 그 이유가 나온다. 이 경우는 실패 횟수에 세지 않고, 입력한 값은 페이지에 그대로 있다. 원인을 고치거나, API 키라면 그 저장 위치를 끈 뒤 같은 페이지에서 다시 보낸다.
- 쓰는 도중에 한 곳이 실패해도 이미 저장된 곳은 되돌리지 않는다. 페이지 제목은 "일부만 저장했습니다"이고, 저장 위치마다 저장했는지가 나온다. 저장하지 못한 곳에 넣으려면 새 링크를 요청하고, 그 링크의 페이지에서 저장하지 못한 저장 위치를 켜고 보낸다(이미 저장된 곳이 함께 켜져 있으면 그곳에도 이번에 넣은 값을 다시 쓴다).
- 켠 저장 위치에 하나도 저장하지 못했으면 실패 1회로 세고, 같은 페이지에서 다시 보낼 수 있다.

### 이미 값이 있을 때

플러그인은 요청이 허용하지 않으면 저장된 값을 덮어쓰지 않는다.

- 에이전트는 링크를 만들기 전에 도구 `browser_credentials_check`를 부른다. 이 도구는 저장 위치마다 값이 이미 있는지 알려 준다. 값이나 값의 길이는 돌려주지 않는다. 링크를 만들지 않고, Slack 메시지를 보내지 않고, 감사 로그에 줄을 쓰지 않는다.
- `.env` 변수와 키체인 항목은 링크를 만들기 전에 이름이 정해져 있다. 미리 켜진 저장 위치에 값이 이미 있으면, 에이전트가 `overwrite=true`를 넘기거나 명령에 `--overwrite`가 있을 때만 링크가 만들어진다. 도구 설명은 사용자가 동의한 뒤에만 `overwrite=true`를 넘기라고 에이전트에게 말한다. 그렇지 않으면 링크를 만들지 않는다. 에이전트는 오류 코드 `would_overwrite`를 받고, 명령은 "이미 값이 있어 요청을 만들지 않았습니다: … 덮어쓰려면 명령 끝에 --overwrite 를 붙이세요."라고 답한다.
- 덮어쓰는 요청이 만들어지면 Slack 메시지에 "이미 있는 값을 덮어쓰는 요청입니다: …" 줄이 붙는다. 입력 페이지는 보내기 버튼 바로 위에 저장 위치 이름으로 시작하는 경고를 보인다. 예: "Mac 키체인: 이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다."
- 사이트 로그인은 아이디를 입력 페이지에서 넣으므로, 페이지가 넣은 아이디를 요청을 만든 프로필에 그 사이트로 저장된 아이디와 비교한다. 덮어쓰기를 허용한 요청이면 보내기 버튼 바로 위에 "이 아이디로 저장된 로그인이 있습니다. 보내면 덮어씁니다. 2차 인증 키 칸을 비워 두면 예전 2차 인증 키는 그대로 둡니다."라고 경고한다. 허용하지 않은 요청이면 보내기 버튼을 끄고 그 위에 "이 아이디로 저장된 로그인이 이미 있어 덮어쓸 수 없습니다."와 다시 요청하는 방법을 보인다. 다른 아이디로는 보낼 수 있다.
- 덮어쓰기는 요청을 만든 프로필에서, 링크를 만들 때 이미 있던 값에만 허용된다. 플러그인은 쓰기 바로 전에 한 번 더 확인한다. 링크를 만든 뒤에 생긴 값은 덮어쓰지 않고, 입력 페이지에서 다른 프로필로 바꾸면 그 프로필의 값은 덮어쓰지 않는다(이때 페이지는 그 프로필에 대한 덮어쓰기 경고를 보이지 않는다). 그러면 그 저장 위치는 위 "여러 저장 위치에 저장할 때"의 쓰기 전 점검과 같이 다룬다. 아무 데도 쓰지 않고, 실패 횟수에 세지 않으며, 입력한 값은 페이지에 그대로 있다.
- 값을 덮어쓴 저장이면 Slack 결과 문장에서 그 저장 위치 뒤에 "(기존 값 덮어씀)"이 붙는다.

### Aside 금고에 로그인 저장하기

Aside는 자기 비밀번호 금고(Aside 금고)를 가진 웹 브라우저다. Aside 브라우저는 그 금고에서 로그인 화면을 채운다.
Hermes 컴퓨터에 Aside가 준비되어 있으면, 사이트 로그인 요청이 로그인을 Aside 금고에도 저장할 수 있다. 그러면 Aside 브라우저도 그 로그인을 쓴다.

- 그때 입력 페이지에는 vault 줄 아래에 저장 위치 줄 "Aside 금고"가 하나 더 나온다. 에이전트가 저장 위치를 정하지 않으면 처음에는 vault 줄만 켜져 있다. 에이전트가 저장 위치를 정했으면 정한 줄만 켜진 채로 열린다(예: Aside 금고만 적으면 Aside 금고 줄만 켜져 있다. 위 "저장 위치가 미리 켜지는 방식"). 둘 다 켜면 한 번 넣은 로그인이 두 곳에 함께 저장된다.
- 이 줄은 세 조건이 모두 맞을 때 나온다: 설정 `aside_vault_enabled`가 `false`가 아니고(기본은 켜짐), 플러그인이 Aside 명령줄 도구 `aside`를 찾고, Aside에 금고 계정이 연결된 브라우저 프로필이 하나 이상 있다. 필요한 것은 위 "필요한 것"에 있다.
- Aside 앱이 떠 있지 않으면 줄은 나오지만 켤 수 없고, 줄에 "Aside 앱이 떠 있지 않습니다."가 나온다. 플러그인은 Aside 앱을 띄우지 않는다.
- `!browser-credentials login`으로 띄운 로그인 요청에도 에이전트의 요청과 같은 규칙으로 이 줄이 나온다. 금고 계정이 하나이면 그 계정이 골라져 있고, 여럿이면 페이지에서 고른다(0.6.1까지는 이 명령의 페이지에 이 줄이 없었다).
- 이 줄을 내지 않으려면 `hermes config set plugins.entries.browser-credentials.settings.aside_vault_enabled false`를 실행한다. 다음 요청부터 적용된다.

**금고 계정.** Aside에서는 브라우저 프로필 하나 이상이 금고 계정 하나에 연결되고, 금고는 그 계정에 딸려 있다. 플러그인은 브라우저 프로필이 아니라 금고 계정 단위로 일한다.

- 같은 금고 계정에 연결된 브라우저 프로필은 페이지에서 한 항목이다. 항목마다 브라우저 프로필 이름들이 나오고, 그 뒤 괄호 안에 계정(보통 이메일 주소)이 나온다.
- 금고 계정이 둘 이상이면 "Aside 금고" 선택 상자에서 하나를 고른다. 금고 계정이 하나면 선택 상자 없이 그 이름만 나온다.
- 페이지는 금고 계정의 id를 보이지 않는다. Slack과 에이전트는 플러그인이 그 id로 만든 8자 식별자와 브라우저 프로필 이름만 받는다. 계정의 이메일 주소는 받지 않는다.
- Aside 금고 줄만 켜 두면 페이지는 "저장할 프로필" 선택 상자를 숨긴다. Aside 금고는 어느 Hermes 프로필에도 딸려 있지 않기 때문이다.
- 금고 계정의 동기화가 켜져 있으면 Aside가 저장한 항목의 암호화된 사본을 Aside 서버로 보낸다. 이것은 Aside 금고 자체의 동작이고 플러그인이 끌 수 없다. 도구 `browser_credentials_check`는 에이전트에게 금고 계정마다 동기화가 켜져 있는지 알려 준다.

**넣기와 고치기.** 플러그인은 고른 금고 계정에서 같은 사이트, 글자 그대로 같은 아이디의 항목을 찾는다. Aside 금고 화면의 검색은 다른 사이트의 항목도 보여 준다(검색어가 이름, 아이디, 주소 어디에든 글자로 들어 있으면 나온다). 그래서 플러그인은 아이디가 같은 줄마다 그 항목의 편집 화면을 열어 저장된 사이트 주소를 읽고(고치지 않을 항목은 저장하지 않고 떠난다), 주소의 호스트가 요청한 사이트의 호스트와 글자 그대로 같은 항목만 센다(`sub.example.com`은 `example.com`과 다르다). 그런 줄이 3개를 넘거나 주소를 읽지 못한 줄이 있으면 Aside 금고에 아무것도 쓰지 않고 결과는 `internal_error`다.

- 그런 항목이 없으면: 이름표를 이름으로, 아이디, 비밀번호, 사이트 주소를 담은 로그인 항목을 새로 넣는다.
- 그런 항목이 1개이고 요청이 덮어쓰기를 허용하면: 그 항목의 비밀번호만 고친다. 요청이 이것을 허용하는 것은 에이전트가 `overwrite=true`를 넘겼고, 링크를 만들 때 고른 금고 계정에 그 사이트의 항목이 이미 있었을 때뿐이다. 그때 페이지는 보내기 버튼 바로 위에 "Aside 금고: 같은 아이디의 로그인이 있으면 덮어씁니다."를 보인다.
- 그런 항목이 1개이고 요청이 덮어쓰기를 허용하지 않으면: Aside 금고에 아무것도 쓰지 않고 결과는 `exists`다.
- 그런 항목이 2개 이상이면: Aside 금고에 아무것도 쓰지 않고 결과는 `ambiguous`다. Aside 금고에서 직접 정리한다.
- 인증 앱 설정 키(2차 인증 키)는 새 항목을 넣을 때만 들어간다. 고친 항목은 예전 키를 그대로 둔다. 새 항목을 넣을 때 플러그인이 키 칸을 찾지 못하면 키 없이 저장한다.
- 사용자가 2차 인증 키를 입력했는데 Aside 금고에 들어가지 않으면(고친 항목, 또는 키 칸을 찾지 못한 새 항목), 결과에 "Aside 금고에는 2차 인증 키를 넣지 않았습니다."가 붙는다.

**잠긴 Aside 금고.** 저장할 때 금고가 잠겨 있으면 플러그인은 설정 `aside_password_keychain_item`의 Aside 비밀번호로 한 번 열어 본다(아래 "Aside 금고 열기"). 이때 링크는 보내지 않는다. 그래도 잠겨 있으면 Aside 금고에 아무것도 쓰지 않고 결과는 `vault_locked`다.

**링크를 만들기 전의 잠금 확인.** Aside 금고 줄이 켜진 채로 시작하는 로그인 요청(에이전트가 고른 경우, 또는 아래 "저장 위치 제한(`enabled_stores`)"이 Aside 금고만 남긴 경우)은 링크를 만들기 전에 페이지가 보일 수 있는 금고 계정마다 잠금 상태를 읽는다. 잠긴 계정은 위와 같이 `aside_password_keychain_item` 값으로 한 번 열어 본다. 상태를 읽으려면 계정마다 Aside 금고 화면을 열어야 하므로 그만큼 링크가 늦게 뜬다. 잠금 판정은 이번 판에서 Aside 프레임워크 `1.0.1125.1`(금고 확장 `1.26.1124.1745`)로 쟀다.

- 열린 계정이 하나도 없으면 링크를 만들지 않는다. 에이전트는 오류 코드 `aside_vault_locked`(상태를 읽지 못했으면 `aside_vault_state_unknown`)와 함께 `browser_credentials_unlock`을 `target` `aside`로 불러 금고를 연 뒤 다시 요청하라는 안내를 받는다. 명령 `!browser-credentials login`은 "Aside 금고가 잠겨 있어 링크를 만들지 않았습니다. `aside-unlock` 명령으로 금고를 연 뒤 다시 요청하세요."라고 답한다.
- Aside 앱이 떠 있지 않으면 링크를 만들지 않는다(`aside_not_running`). Aside 앱을 연 뒤 다시 요청한다. 다른 금고 화면 작업이 끝나지 않았으면 링크를 만들지 않는다(`aside_busy`). 잠시 뒤 다시 요청한다.
- 일부 계정만 열려 있으면 열린 계정만 고를 수 있게 링크를 만들고, 링크 메시지에 "열려 있지 않은 Aside 금고 {n}개는 고를 수 없습니다."가 붙는다. 에이전트의 결과에도 같은 수가 `aside_excluded`로 실린다.
- `browser_credentials_check`도 같은 조건에서 금고 계정마다 `state`(`locked`, `unlocked`, `unknown`)를 읽기만 해서 보인다.

**실패한 제출은 링크 메시지에 보인다.** 입력 페이지가 열려 있는 동안 저장하지 못한 제출이 있으면 Slack 링크 메시지에 한 줄이 붙는다. 예: "2번째 제출을 저장하지 못했습니다(사유 Aside 금고: …). 같은 페이지에서 다시 보낼 수 있습니다. 남은 시도 3번." 요청은 열려 있으므로 에이전트가 이 줄에 따로 답하지 않아도 된다.

**페이지에서 고칠 수 없는 저장 위치 실패는 요청을 바로 끝낸다.** 켠 저장 위치가 모두 저장 위치 쪽 사유(예: `aside_not_running`, 잠김 사유)로 실패하면 다시 보내기를 기다리지 않고 요청을 바로 끝낸다. 잠김 사유는 링크를 만든 뒤 저장 위치가 잠긴 경우의 `vault_locked`(Aside 금고), `bitwarden_locked`(Bitwarden), `keychain_locked`(프로필 키체인) 셋이다. 실패한 사유 가운데 잠김 사유가 있으면, 링크를 만들 때 쓸 수 있었던 다른 저장 위치 줄이 그 요청에 있어도 요청을 끝낸다. 잠김 사유가 없으면, 그런 줄이 없을 때만 요청을 끝낸다. 페이지는 저장 위치마다 사유를 적은 끝 화면 "저장하지 못했습니다"를 보이고, 에이전트의 안내는 사유와 새 요청 전에 할 일을 말한다. 잠김 사유이면 `browser_credentials_unlock`으로 그 저장 위치를 연 뒤 새 요청을 만든다. 0.6.x까지는 이런 요청이 열린 채로 남았고, 페이지는 원인을 고친 뒤 다시 보내라고 했다.

**저장됐는지 아는 방법.** Aside 금고 저장의 시한은 120초다. vault와 함께 켜면 Hermes vault의 30초에 더해진다(아래 "링크의 수명").

- 플러그인은 저장됐는지를 화면이 아니라 Aside 금고가 스스로 남기는 변경 기록(감사 로그)으로만 정한다. Aside는 플러그인이 기다리기를 그친 뒤에도 저장을 마칠 수 있기 때문이다.
- 저장 자체가 끝난 뒤 플러그인은 그 기록을 30초까지 다시 읽는다. 이 30초도 Aside 금고의 120초 안에 든다.
- 그 안에 이번 저장의 기록이 나오지 않아도 플러그인은 실패라고 하지 않는다. 결과는 `unknown`이고, Slack과 에이전트에게 "Aside 금고 {vault}에 저장됐는지 알 수 없습니다. Aside 금고에서 직접 확인하세요."가 간다. 그때는 Aside 금고에서 그 로그인이 있는지 직접 본다.

### Bitwarden에 로그인 저장하기

Hermes가 Bitwarden 금고를 쓰면, 사이트 로그인 요청이 로그인을 Bitwarden 금고에도 저장할 수 있다. 저장된 로그인은 `browser_credentials_login`이 핸들 `bw:<항목 id>`로 쓴다.

- 입력 페이지에는 저장 위치 줄 "Bitwarden"이 나오고, 그 줄 아래에 "Bitwarden 금고의 로그인 항목으로 저장합니다"가 보인다.
- 이 줄은 두 경우에 나온다. 첫째는 에이전트가 요청의 저장 위치에 `bitwarden`을 넣은 경우다. 이때는 줄이 켜진 채로 열린다. 둘째는 Hermes가 그 프로필의 Bitwarden 금고를 열어 둔 경우다. 이때 줄은 꺼진 채로 나오고, 사용자가 켤 수 있다.
- 에이전트가 Bitwarden 줄을 고른 요청은 링크를 만들기 전에 Bitwarden을 확인한다. 금고가 잠겨 있으면 링크를 만들지 않고 `bitwarden_locked`로 답한다. 이때 에이전트는 `browser_credentials_unlock`을 `target` `bitwarden`으로 불러 금고를 연 뒤 다시 요청한다. Bitwarden CLI `bw`가 없으면 `bw_not_found`로, Hermes 설정에서 Bitwarden이 꺼져 있으면(`vault.bitwarden.enabled`) `bitwarden_backend_off`로 답하고 링크를 만들지 않는다.
- 링크를 만든 뒤 금고가 잠기면 제출은 `bitwarden_locked`로 실패하고 요청은 그 자리에서 끝난다(위 "Aside 금고에 로그인 저장하기"의 "페이지에서 고칠 수 없는 저장 위치 실패"). 금고를 연 뒤 새 요청을 만든다.
- 덮어쓰기: 플러그인은 같은 사이트 주소, 같은 아이디(앞뒤 공백을 뗀 글자)의 로그인 항목을 찾는다. 없으면 새 항목을 넣는다. 1개이고 요청이 덮어쓰기를 허용하면(에이전트가 `overwrite=true`를 넘긴 요청) 그 항목의 비밀번호만 고친다. 2차 인증 키를 넣었으면 그 키도 고친다. 1개인데 허용하지 않으면 쓰지 않고 결과는 `exists`다. 2개 이상이면 쓰지 않고 결과는 `ambiguous`다.
- 쓴 뒤 플러그인은 `bw sync`를 한 번 더 부른다. 이 동기화가 실패해도 저장은 성공이다.
- 저장 시한은 90초다. vault와 함께 켜면 vault의 30초에 더해진다(아래 "링크의 수명").
- 저장 결과의 핸들은 `bw:<항목 id>`이고, 에이전트는 이 핸들로 `browser_credentials_login`을 부른다. 확인 도구 `browser_credentials_check`의 결과에서 Bitwarden 줄은 최상위 키 `bitwarden`에 실린다.

### 어느 저장 위치의 값을 어느 브라우저가 쓰는가

| 저장 위치 | 값을 쓰는 곳 |
|---|---|
| Hermes vault | Hermes 브라우저. 에이전트가 이 플러그인의 `browser_credentials_login`을 부르면 한 번의 호출로 저장된 로그인으로 로그인한다(아래 "저장된 로그인으로 로그인하기"). |
| Bitwarden | Hermes 브라우저. 같은 방식으로 `browser_credentials_login`이 Bitwarden에 든 로그인도 쓴다(핸들 `bw:<항목 id>`). Bitwarden 금고는 먼저 열려 있어야 한다(아래 "Bitwarden 금고 열기"). |
| Aside 금고 | Aside 브라우저. Aside 금고의 로그인은 Aside 브라우저의 자동 채우기로만 쓰인다. Hermes가 `aside` 명령으로 Aside 브라우저 작업을 띄우면 Aside가 채운다. |
| Mac 키체인, `.env` | 스크립트와 API 호출. 스크립트는 `security` 명령으로 키체인 값을 읽고, Hermes는 API 키를 `.env`에서 읽는다. |

`browser_credentials_login`은 비밀번호와 코드를 직접 읽지 않는다. 비밀번호 채우기와 일회용 코드 입력은 Hermes 본체의 `browser_vault`에 맡기므로 값은 저장 위치에서 페이지로 바로 간다. 에이전트가 저장된 로그인을 `browser_vault fill`로 직접 채우는 호출은 기본으로 막히고, 에이전트는 `browser_credentials_login`을 쓰라는 안내를 받는다(설정 `intercept_core_fill`, 아래 "Hermes 본체의 입력 방식 가로채기"). 저장된 결제 카드와 주소를 `browser_vault fill`로 채우는 호출은 막지 않는다.

## 필요한 것

- Hermes Agent: v0.23.3에서 만들고 시험했다. 그보다 오래된 버전은 확인하지 않았다. 더 오래된 버전이면 먼저 Hermes를 v0.23.3 이상으로 올린다(`hermes update`, [Hermes 업데이트 문서](https://hermes-agent.nousresearch.com/docs/getting-started/updating)). 설치된 버전은 `hermes --version`으로 본다. 첫 줄이 `Hermes Agent v0.23.3 (2026.9.24) · ...`처럼 나온다. 플러그인이 쓰는 Python 패키지(웹 서버와 암호화 라이브러리)는 Hermes 설치에 이미 들어 있어서 따로 설치할 것이 없다.
- 운영체제: Hermes가 도는 컴퓨터는 macOS에서만 시험했다. 다른 운영체제는 확인하지 않았다. Mac 키체인 저장 위치는 macOS에서만 쓸 수 있다.
- Tailscale: 여러 기기를 하나의 사설 네트워크로 묶어 주는 서비스다. 이 사설 네트워크를 tailnet이라고 부른다. 설치하고 기기를 tailnet에 넣는 방법은 [Tailscale quickstart](https://tailscale.com/docs/how-to/quickstart)를 따른다. 아래를 모두 갖춰야 한다.
  - Hermes가 도는 컴퓨터에 Tailscale이 설치되어 있고 로그인되어 있다.
  - 값을 입력할 기기(휴대폰이나 PC)가 같은 tailnet에 들어 있고 Tailscale이 켜져 있다. 그리고 tailnet 접근 규칙이 그 기기에서 Hermes 컴퓨터의 플러그인 포트(기본 10000번, 아래 "링크의 포트(`https_port`)")로 연결하는 것을 허용한다. 입력은 그 기기의 브라우저에서 한다. 그 밖에 누가 연결할 수 있는지는 아래 "링크를 열 수 있는 기기"에 있다.
  - Slack을 보는 기기가 tailnet에 없으면 그 기기에서는 입력 페이지가 열리지 않는다. 이때는 tailnet에 든 다른 기기에서 같은 Slack 메시지의 버튼을 누른다. 여는 시한(기본 60초) 안이면 된다. 페이지가 뜨지 않은 시도는 링크를 쓴 것으로 치지 않는다(무엇을 연 것으로 치는지는 아래 "링크의 수명").
  - 값을 입력할 기기를 tailnet에 넣을 수 없으면 Tailscale Funnel을 켜서 쓸 수 있다(아래 "tailnet 밖에서 링크 열기(Tailscale Funnel)"). Funnel을 쓰면 입력 기기에는 Tailscale이 필요 없지만, Hermes 컴퓨터에는 tailnet 정책의 `funnel` 권한이 필요하다.
  - tailnet 관리 화면에서 MagicDNS(tailnet 기기에 이름 주소를 붙이는 기능)와 HTTPS 인증서 사용이 켜져 있다. 둘 다 관리 화면의 [DNS 페이지](https://console.tailscale.com/admin/dns)에서 켠다. MagicDNS는 그 페이지의 MagicDNS 항목에서 켠다([MagicDNS 문서](https://tailscale.com/docs/features/magicdns)). HTTPS 인증서는 그 페이지의 "HTTPS Certificates" 아래 "Enable HTTPS"로 켠다([Enabling HTTPS 문서](https://tailscale.com/docs/how-to/set-up-https-certificates)). HTTPS를 켜면 인증서를 받은 기기의 이름이 공개 인증서 기록에 올라간다는 안내가 나온다. 이 플러그인은 HTTPS 인증서 없이는 동작하지 않는다. 기기 이름이 공개 기록에 올라가는 것을 받아들일 수 없으면 이 플러그인을 쓸 수 없다.
  - Tailscale Serve를 쓸 수 있다. Tailscale Serve는 이 컴퓨터 안의 웹 서버를 Tailscale로 이 컴퓨터에 연결할 수 있는 기기에 HTTPS 주소로 열어 주는 기능이다. 인터넷 전체에는 열리지 않는다(누가 연결할 수 있는지는 아래 "링크를 열 수 있는 기기"). Serve는 tailnet에서 HTTPS 인증서 사용을 켜야 동작한다([Tailscale Serve 문서](https://tailscale.com/docs/features/tailscale-serve)).
  - 플러그인은 Tailscale 명령줄 도구를 이 순서로 찾는다. 환경 변수 `BROWSER_CREDENTIALS_TAILSCALE_BIN`에 값이 있으면 그 경로에 파일이 없어도 그 값을 쓴다. 없으면 `/Applications/Tailscale.app/Contents/MacOS/Tailscale`을 쓰고, 그것도 없으면 `PATH`의 `tailscale`을 쓴다. macOS 앱으로 설치했다면 위의 앱 경로가 명령줄 도구이므로 따로 설정할 것이 없다. 이때는 `which tailscale`이 아무것도 내지 않아도 된다.
  - `BROWSER_CREDENTIALS_TAILSCALE_BIN`은 게이트웨이를 띄운 프로필의 `.env`에 `BROWSER_CREDENTIALS_TAILSCALE_BIN=<경로>` 한 줄로 적는다. 기본 구성에서는 `default` 프로필이 게이트웨이를 띄우므로 `~/.hermes/.env`에 적는다. Hermes는 시작할 때 그 `.env`를 프로세스 환경 변수로 읽으므로, 적은 뒤 게이트웨이를 다시 시작한다(`hermes gateway restart`).
- Slack: Hermes 게이트웨이가 Slack에 연결되어 있어야 Slack에서 쓸 수 있다. 게이트웨이는 Slack 같은 메신저의 대화와 CLI 대화를 처리하는 Hermes 프로세스다.
  - `hermes gateway status`는 게이트웨이가 도는지만 보여 주고 Slack 연결은 보여 주지 않는다. Slack 연결은 Hermes 컴퓨터에서 `grep -E "slack (connected|failed to connect)" ~/.hermes/logs/gateway.log | tail -1`로 본다. 나온 줄에 `✓ slack connected`가 있으면 연결된 것이고, `✗ slack failed to connect`가 있으면 연결하지 못한 것이다. 아무 줄도 나오지 않으면 `hermes gateway restart`로 게이트웨이를 다시 시작한 뒤 같은 명령을 다시 실행한다. 게이트웨이는 시작할 때 Slack이 켜져 있으면 연결을 시도하고 두 줄 중 하나를 이 파일에 쓴다. 그래도 아무 줄도 나오지 않으면 이 게이트웨이에는 Slack이 켜져 있지 않다.
  - 연결되어 있지 않거나 Slack이 켜져 있지 않으면 [Hermes Slack 설정 문서](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/slack)를 따른다.
- Bitwarden CLI(선택): Bitwarden 금고를 열거나, 잠그거나, 그 금고에 로그인을 저장할 때만 필요하다(아래 "Bitwarden 금고 열기", "Bitwarden에 로그인 저장하기").
  - Hermes 컴퓨터에 Bitwarden CLI `bw`를 설치한다. 예: `brew install bitwarden-cli`. `bw`가 `PATH`에 없으면 그 경로를 Hermes 본체 설정 `vault.bitwarden.binary_path`에 적는다.
  - Hermes 본체는 `bw`를 찾으면 바로 Bitwarden을 로그인 정보의 출처로 쓴다. 쓰지 않게 하려면 `hermes config set vault.bitwarden.enabled false`를 실행한다. 이 설정이면 플러그인의 잠금 해제 도구는 `unavailable`(사유 `backend_off`)로 답하고 `bw`를 부르지 않는다.
- Aside(선택): 로그인을 Aside 금고에 저장하거나 Aside 금고를 열 때만 필요하다(아래 "Aside 금고에 로그인 저장하기", "Aside 금고 열기").
  - Hermes 컴퓨터에 Aside 앱과 그 명령줄 도구 `aside`가 설치되어 있다. 플러그인은 환경 변수 `BROWSER_CREDENTIALS_ASIDE_BIN`에 값이 있으면 그 경로를, 없으면 `PATH`의 `aside`를 쓴다.
  - 플러그인이 금고를 쓸 때 Aside 앱이 떠 있다. 플러그인은 Aside 앱을 띄우지 않는다.
  - Aside 브라우저 프로필 하나 이상이 금고 계정에 연결되어 있다.
- 입력 페이지 화면은 git 저장소에 빌드된 상태(`browser_credentials/static/`)로 들어 있다. 쓰기만 할 때는 Node.js가 필요 없다.

Tailscale 준비 상태는 설치 전에 Hermes 컴퓨터에서 아래 두 명령으로 확인한다. 두 명령은 설정을 바꾸지 않는다. macOS 앱으로 설치해 `tailscale` 명령이 없으면 `tailscale` 대신 `/Applications/Tailscale.app/Contents/MacOS/Tailscale`을 쓴다. 이 README의 다른 `tailscale` 명령에도 같은 규칙이 적용된다.

```bash
tailscale status --json | grep -E '"BackendState"|"MagicDNSEnabled"|"CertDomains"|ts\.net"$'
tailscale serve status
```

정상이면 첫 명령은 아래와 같은 줄을 보여 준다. 기기 이름과 tailnet 이름은 설치마다 다르다.

```text
  "BackendState": "Running",
    "MagicDNSEnabled": true
  "CertDomains": [
    "my-mac.tail1234.ts.net"
```

- `"BackendState": "Running"`은 이 컴퓨터가 Tailscale에 로그인되어 연결되어 있다는 뜻이다.
- `"MagicDNSEnabled": true`는 MagicDNS가 켜져 있다는 뜻이다.
- `"CertDomains"` 다음 줄의 이름은 이 컴퓨터가 HTTPS 인증서를 받을 수 있는 이름 주소다. 이 이름이 나오면 HTTPS 인증서 사용이 켜져 있다. 입력 페이지 주소는 `https://<이 이름>:10000/`으로 시작한다(포트는 설정 `https_port`다. 443번이면 주소에 포트가 붙지 않는다). `"CertDomains": null`처럼 이름이 나오지 않으면 HTTPS 인증서 사용이 꺼져 있으므로 위의 DNS 페이지에서 켠다.
- `tailscale serve status`는 지금 Serve에 열린 주소를 보여 준다. 다른 Serve 설정이 없으면 "No serve config"가 나온다. 이 명령이 오류 없이 끝나면 이 컴퓨터에서 Serve 명령을 쓸 수 있다. 오류가 나면 터미널에 나온 오류 문장을 [Tailscale Serve 문서](https://tailscale.com/docs/features/tailscale-serve)에서 찾아 고친 뒤 이 명령을 다시 실행한다.

## 설치, 켜기, 끄기, 지우기

아래 명령은 Hermes가 도는 컴퓨터에서 실행한다.

### 설치하고 켜기

git 저장소를 내려받는다.

```bash
git clone https://github.com/junhoolee/hermes-browser-credentials.git ~/hermes-browser-credentials
```

Hermes의 사용자 플러그인 폴더에 내려받은 폴더를 가리키는 링크를 만든다. 링크 이름은 `browser-credentials`이어야 한다.

```bash
mkdir -p ~/.hermes/plugins
ln -s ~/hermes-browser-credentials ~/.hermes/plugins/browser-credentials
```

플러그인을 켠다. Hermes는 사용자 플러그인을 켜기 전에는 불러오지 않는다.

```bash
hermes plugins enable browser-credentials
```

제대로 들어갔는지 확인한다.

```bash
hermes plugins list --user
hermes plugins doctor browser-credentials
hermes tools list --platform slack
```

- `hermes plugins list --user`에서 `browser-credentials`이 `enabled`로 보여야 한다.
- `hermes plugins doctor browser-credentials`은 "OK: runtime discovery, manifest parsing, import, and registration passed"를 출력해야 한다.
- `hermes tools list --platform slack`에서 `browser_credentials`이 `enabled`로 보여야 한다. `browser_credentials`은 이 플러그인의 도구 여덟 개(`browser_credentials_check`, `browser_credentials_request`, `browser_credentials_enter_code`, `browser_credentials_unlock`, `browser_credentials_lock`, `browser_credentials_inventory`, `browser_credentials_login`, `browser_credentials_human_check`)를 묶은 도구 모음이다. `enabled`는 Slack 대화의 에이전트가 이 도구를 쓸 수 있다는 뜻이다.
- 결과가 다르면 아래 "문제 해결"의 첫 줄을 본다.

마지막으로 게이트웨이를 다시 시작한다. 게이트웨이는 시작할 때 한 번만 플러그인을 찾는다. 그래서 다시 시작해야 Slack 대화에서 도구와 명령이 보인다.

```bash
hermes gateway restart
```

CLI 대화만 쓸 때도 이 명령으로 게이트웨이를 다시 시작한다.
아래에서 게이트웨이를 다시 시작하라고 한 곳도 CLI 대화에 똑같이 적용된다.

### Slack에서 도구가 꺼져 있을 때

`hermes tools list --platform slack`에서 `browser_credentials`이 꺼져 있으면 켠 뒤 게이트웨이를 다시 시작한다.
예전에 Slack에서 이 도구를 한 번 끈 적이 있으면 꺼져 있을 수 있다.

```bash
hermes tools enable browser_credentials --platform slack
hermes gateway restart
```

### 다른 프로필에서도 쓰기

플러그인 폴더와 켜기 설정은 프로필마다 따로 있다.
`default`가 아닌 프로필(예: `worker`)에서도 쓰려면 그 프로필 폴더에도 링크를 만들고 그 프로필에서 켠다.

```bash
mkdir -p ~/.hermes/profiles/worker/plugins
ln -s ~/hermes-browser-credentials ~/.hermes/profiles/worker/plugins/browser-credentials
hermes -p worker plugins enable browser-credentials
hermes gateway restart
```

다른 프로필을 다룰 때의 규칙은 세 가지다. 이 README의 설치, 확인, 끄기, 지우기, 설정 명령에 모두 같은 규칙이 적용된다.

- 링크 경로: `default`의 링크는 `~/.hermes/plugins/browser-credentials`이다. 다른 프로필의 링크는 `~/.hermes/profiles/<프로필>/plugins/browser-credentials`이다. `mkdir`, `ln -s`, `rm`에 적는 경로를 이렇게 바꾼다.
- `-p <프로필>`: `hermes plugins ...`, `hermes tools ...`, `hermes config ...`, `hermes vault ...` 명령은 `hermes` 바로 뒤에 `-p <프로필>`을 붙이면 그 프로필에 적용된다. 예를 들어 `hermes -p worker plugins list --user`, `hermes -p worker tools list --platform slack`처럼 쓴다. `-p`를 붙이지 않으면 기본 프로필에 적용된다. 기본 프로필은 `hermes profile use`로 바꾸지 않았다면 `default`이고, 바꿔 두었다면 위 "설치하고 켜기"의 `hermes` 명령에도 `-p default`를 붙인다.
- 게이트웨이 재시작: 프로필마다 하지 않고 한 번만 한다. Hermes는 기본 구성에서 `default` 프로필이 띄운 게이트웨이 하나가 모든 프로필의 대화를 처리한다. 그래서 기본 구성에서는 어느 프로필을 바꾸었든 `hermes gateway restart`를 한 번 실행한다. 이 명령은 모든 프로필의 메신저 연결을 다시 맺는다. `hermes profile use`로 기본 프로필을 바꿔 두었다면 `hermes -p default gateway restart`로 실행한다.

어떤 프로필이 공유 게이트웨이로 도는지는 `hermes -p <프로필> gateway status`로 본다.
첫 줄이 "✓ Gateway is running via the default-profile multiplexer"이면 그 프로필은 `default`의 게이트웨이를 함께 쓴다.
첫 줄이 "✗ Gateway is not running"이면 지금 그 프로필의 대화를 처리하는 게이트웨이가 없으므로, `hermes -p default gateway status`로 `default`의 게이트웨이가 도는지부터 본다.
그 밖의 첫 줄이면 그 프로필은 자기 게이트웨이를 따로 띄운 것이므로, 그 프로필을 바꾼 뒤에는 `hermes gateway restart` 대신 `hermes -p <프로필> gateway restart`로 그 게이트웨이를 다시 시작한다.

플러그인 설정(아래 "Hermes 본체의 입력 방식 가로채기"의 네 설정, `keychain_items`, 아래 "시간 제한 바꾸기"의 두 시한, `use_funnel`, `https_port`, `keychain_lock_after_seconds`, `aside_vault_enabled`, `aside_password_keychain_item`, 아래 "0.7.0에서 새로 생긴 설정"의 설정, 아래 "저장된 값을 에이전트가 읽지 못하게 막기"의 두 설정)은 프로필마다 따로 있다. 플러그인은 요청이 나온 대화의 프로필 설정을 읽는다. 값을 저장할 프로필의 설정은 읽지 않는다.

### 프로필 키체인과 그 비밀번호

플러그인은 자기 키체인 항목을 Hermes 프로필마다 따로 있는 키체인 파일 `~/Library/Keychains/hermes-<프로필>.keychain-db`에 둔다(`default` 프로필이면 `hermes-default.keychain-db`). 플러그인은 이 파일을 키체인 접근(Keychain Access) 앱의 키체인 목록에 넣지 않는다. 허용 목록 `keychain_items`의 항목은 이 파일에 들어가지 않고 그 Mac의 기본 키체인(기본 키체인을 바꾸지 않은 Mac에서는 로그인 키체인 `login`)에 그대로 남으며, 입력 페이지는 그 기본 키체인의 이름을 "키체인 이름"으로 보인다.

- 키체인 파일은 그 프로필의 첫 키체인 저장이 만든다. 처음 비밀번호는 프로필 이름이다(`default` 프로필이면 `default`).
- 비밀번호가 처음 비밀번호인 동안에는 플러그인의 요청이나 도구에 파일이 필요할 때 잠긴 파일을 플러그인이 스스로 연다. 게이트웨이가 시작할 때는 열지 않는다. 그래서 키체인 비밀번호를 정하지 않아도 바로 쓸 수 있다.
- **처음 비밀번호를 그대로 써도 되는 것은 Hermes 컴퓨터를 한 사람만 쓸 때뿐이다. 그 컴퓨터를 여러 사람이 쓰면 비밀번호를 바꾼다.** 처음 비밀번호는 프로필 이름이라 누구나 짐작할 수 있다.
- 바꾸려면 에이전트에게 "키체인 비밀번호를 바꿔 줘"처럼 말하거나, Slack에서 `!browser-credentials keychain-password`를 보낸다(CLI에서는 `/browser-credentials keychain-password`). 그러면 제목이 "키체인 비밀번호 바꾸기"인 페이지의 일회용 링크가 온다. 이 링크와 아래 잠금 해제 링크도 "링크의 수명" 절의 규칙을 따르고, 두 페이지 어느 쪽이든 비밀번호를 틀리게 넣으면 "비밀번호가 맞지 않습니다. 다시 입력해 주세요."가 나오고 실패 1회로 센다. 그 페이지에서는 "새 비밀번호" 칸과 "새 비밀번호 확인" 칸에 새 비밀번호를 두 번 넣는다. 전에 비밀번호를 바꾼 적이 있으면 "지금 비밀번호" 칸이 더 있고, 거기에 지금 비밀번호를 넣는다. 잠금 해제 페이지의 칸은 "비밀번호" 하나다. 비밀번호 바꾸기와 잠금 해제의 대상은 늘 그 대화의 프로필 키체인 파일이다. 다른 프로필의 파일(예: `default` 대화에서 온 요청의 페이지에서 `worker`를 골라 생긴 `worker` 파일)은 그 프로필의 대화에서 바꾸거나 푼다. 예: `hermes -p worker`로 연 CLI 대화.
- 비밀번호는 키체인 값 규칙을 따른다. 영문 키보드의 글자만 쓰고, 맨 앞과 맨 뒤에 공백을 두지 않고, 1자에서 1,024자다.
- 새 비밀번호는 Hermes가 어디에도 적어 두지 않는다. 플러그인, 상태 파일, 감사 로그, Slack 어디에도 남지 않는다. 잊으면 그 키체인의 값을 꺼낼 수 없다. 그때는 키체인 파일을 지우고 값을 다시 넣는다.
- `<프로필 폴더>/secure-input/keychain-state.json`에는 비밀번호가 처음 비밀번호인지(`initial`) 바뀌었는지(`changed`)만 적힌다.
- 바꾼 뒤에는 파일이 한 번 잠기면(Mac을 재시동하거나 로그아웃했을 때, 잠자기, `keychain_lock_after_seconds` 동안 쓰지 않음) 플러그인이 스스로 열지 못한다. 잠긴 파일을 만난 저장은 아무것도 쓰지 않고 `keychain_locked`로 멈춘다. 열려면 `!browser-credentials keychain-unlock`을 보내거나(CLI에서는 `/browser-credentials keychain-unlock`) 에이전트에게 키체인을 열어 달라고 한다. 에이전트는 이때 도구 `browser_credentials_unlock`을 `target` `keychain`으로 부른다. 어느 쪽이든 제목이 "키체인 잠금 해제"인 페이지의 링크가 오고, 그 페이지에서 비밀번호를 넣는다.
- 에이전트는 키체인 값을 읽는 명령을 돌리기 전에 도구 `browser_credentials_unlock`을 `target` `keychain`으로 먼저 부른다. 비밀번호가 처음 비밀번호인 동안에는 이 도구가 사람에게 묻지 않고 파일을 연다. 도구 결과에는 값과 비밀번호가 없다.
- 사용자가 잠가 달라고 하면 에이전트는 도구 `browser_credentials_lock`을 `target` `keychain`으로 부른다. 잠근 뒤에는 그 키체인의 값을 읽는 명령이 다시 열 때까지 실패한다(아래 "키체인과 Bitwarden 잠그기").
- 비밀번호를 프로필 이름으로 되돌리면(같은 바꾸기 요청에서 새 비밀번호에 프로필 이름을 넣는다) 플러그인이 다시 스스로 파일을 연다.
- 설정 `keychain_lock_after_seconds`는 열린 파일을 쓰지 않은 채 얼마가 지나면 잠글지 정한다. 기본값은 300초이고, `0`이면 시간으로는 잠그지 않고, 그 밖에는 30부터 86400까지의 정수를 받는다. 설정과 관계없이 잠자기에 들어갈 때와 Mac을 재시동하거나 로그아웃했을 때도 잠긴다. 게이트웨이만 다시 시작해서는 잠기지 않는다. 바꾼 값은 플러그인이 다음에 그 파일을 만들거나 열 때, 또는 `browser_credentials_unlock`이 이미 열린 키체인 파일을 만났을 때 걸린다. 예: `hermes config set plugins.entries.browser-credentials.settings.keychain_lock_after_seconds 120`. 그 밖의 값은 300으로 바뀌고 Hermes 로그에 경고가 한 줄 남는다.
- 프로그램은 명령 끝에 키체인 파일을 적어 값을 읽는다. 예: `security find-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input -w ~/Library/Keychains/hermes-default.keychain-db`. 에이전트의 터미널 도구가 이 명령을 그대로 돌리면 값이 출력되므로 플러그인이 실행 전에 막는다. 에이전트는 값을 변수에 담아 다른 명령에 넘긴다(아래 "저장된 값을 에이전트가 읽지 못하게 막기").
- 이 README는 플러그인 0.9.1판(`plugin.yaml`의 `version`)을 설명한다. 그 전 판(0.1, 0.2)이 로그인 키체인에 만든 전용 항목은 프로필 파일로 옮겨지지 않고, `browser_credentials_check`도 그 항목을 보지 않는다. 아래 "저장된 자격증명 목록 보기"의 목록은 그 항목을 기본 키체인 줄에 이름으로 보여 준다. 그 값이 아직 필요하면 다시 넣고, 로그인 키체인의 옛 항목은 직접 지운다(아래 "저장 위치마다 지우는 방법").

열린 키체인 파일을 누가 읽을 수 있는지는 아래 "막지 못하는 것"에 있다.

### 기존 키체인 항목을 쓰게 하기(`keychain_items`)

이 Mac의 스크립트가 이미 읽고 있는 키체인 항목에 키체인 비밀번호 요청으로 새 값을 넣으려면, 그 항목을 허용 목록 `keychain_items`에 적는다.
플러그인은 허용 목록에 적지 않은 키체인 항목에는 쓰지 않는다. 예외는 이 플러그인 전용 항목(service가 `hermes-secure-input.`로 시작)이다.

허용 목록의 항목마다 다섯 칸을 모두 적는다.

- `id`: 에이전트와 명령이 넘기는 이름이다. 영문 소문자, 숫자, `-`로 된 1자부터 40자까지이고, 첫 글자는 영문 소문자나 숫자다.
- `service`, `account`: 기존 키체인 항목의 두 이름이다. 영문, 숫자, `.`, `_`, `@`, `-`로 된 128자 이하이고, 첫 글자는 영문이나 숫자다.
- `label`: 그 값이 무엇인지 적는 한 줄(120자 이하)이다.
- `used_by`: 그 값을 읽는 프로그램을 적는 한 줄(120자 이하)이다.

아래는 지어낸 예다. 목록 전체를 한 번에 적는다.

```bash
hermes config set plugins.entries.browser-credentials.settings.keychain_items '[{"id": "nightly-backup", "service": "backup-script", "account": "backup", "label": "백업 스크립트 비밀번호", "used_by": "매일 밤 도는 백업 스크립트"}]'
hermes gateway restart
```

- 에이전트는 도구 설명에서 허용 목록의 `id`, `label`, `used_by`를 본다. service와 account는 도구 설명에 나오지 않는다.
- 요청을 만들면 Slack 메시지와 에이전트가 받는 결과에 그 항목의 service가 나온다. account는 나오지 않고, 입력 페이지와 이 컴퓨터의 감사 로그(아래 "기록")에만 나온다.
- 에이전트가 `keychain_item`에 허용 목록 항목의 `id`가 아니라 그 항목의 service나 account와 같은 이름(대소문자는 가리지 않는다)을 넘기면, 도구는 요청을 만들지 않는다. 대신 그 이름이 어느 허용 목록 항목(`id`)이 쓰는 이름인지 답한다. 도구가 account를 새로 알려 주지는 않는다. 다만 에이전트는 이 답으로, 짐작한 이름이 어떤 항목의 service나 account와 같은지를 사용자 모르게 확인할 수 있다.
- 규칙에 맞지 않는 항목은 목록에서 빠진다. 다섯 칸 가운데 빠진 칸이 있거나 다른 칸이 더 있는 항목, 칸의 글자가 위 규칙에 맞지 않는 항목, service가 `hermes-secure-input.`로 시작하는 항목, 앞 항목과 `id`가 같은 항목이 빠진다.
- 규칙에 맞는 항목 가운데 앞의 20개만 쓴다. 넘는 항목은 빠지고 경고가 로그에 남는다. 허용 목록은 에이전트가 모델을 부를 때마다 도구 설명에 실리므로, 20개면 도구 설명이 최대 약 6,000자 늘어난다.
- 빠진 항목마다 Hermes 로그에 `browser-credentials: keychain_items item <번호> left out (field <칸 이름>)` 경고가 한 줄 남는다. 개수를 넘어 빠진 항목들은 경고 한 줄만 남긴다. 그 줄의 번호는 처음으로 빠진 항목의 번호이고 칸 이름은 `limit`이다. 경고에는 칸의 글자를 적지 않는다.
- 목록에서 빠진 항목의 `id`를 넘기면 플러그인은 그 이름을 허용 목록 밖의 이름으로 다룬다. 그래서 기존 항목이 아니라 이 플러그인 전용 항목(service `hermes-secure-input.<id>`)에 쓴다. 그 항목이 아직 없으면 페이지에 "새 항목입니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 값을 보낸 뒤 그 프로그램의 설정에서 직접 확인하세요."가 나온다. 기존 항목에 쓰려던 요청에서 이 문장이 나오면 보내지 말고 허용 목록을 다시 확인한다.

플러그인은 이미 있는 키체인 항목(허용 목록의 항목이든 이 플러그인 전용 항목이든)의 접근 허용 목록에 `/usr/bin/security`가 있을 때만 그 항목에 쓴다. 접근 허용 목록은 키체인이 항목마다 정해 두는, 그 항목을 읽을 수 있는 프로그램의 목록이다.
이 조건은 내려받은 폴더에서 아래 명령으로 플러그인과 같은 점검을 돌려 확인한다. `backup-script`와 `backup` 자리에 그 항목의 service와 account를 넣는다. 이 점검은 값을 읽지 않고 아무것도 쓰지 않는다.

```bash
cd ~/hermes-browser-credentials
python3 -c 'from browser_credentials.stores import keychain; print(keychain.preflight({"service": "backup-script", "account": "backup"}))'
```

- `{'available': True, 'reason': None, 'exists': True}`: 항목이 있고 플러그인이 쓸 수 있다.
- `{'available': False, 'reason': 'keychain_acl_denied', 'exists': True}`: 항목은 있지만 접근 허용 목록에 `/usr/bin/security`가 없다. 플러그인은 이 항목에 쓰지 않는다. 키체인 접근 앱에서 접근 설정이 "모든 프로그램 허용"인 항목도 이 결과가 나온다. 점검은 목록에 `/usr/bin/security`가 글자로 있어야 통과하기 때문이다. Slack 결과와 에이전트가 받는 결과에는 `keychain_acl_denied: 접근 허용 목록에 /usr/bin/security 없음`으로 나온다. 어느 경우든 `keychain_items`에 없는 새 이름으로 이 플러그인 전용 항목을 만들어 저장하고, 스크립트가 그 항목을 읽게 고친다.
- `{'available': True, 'reason': None, 'exists': False}`: 그 이름의 항목이 없다. 허용 목록의 항목이면 이대로 저장할 때 그 Mac의 기본 키체인에 그 이름으로 새 항목을 만든다. 이때 입력 페이지는 키체인 줄에 "허용 목록에 적힌 이름의 항목이 키체인에 아직 없습니다. 보내면 이 이름으로 새 항목을 만듭니다. 보내기 전에, 허용 목록에 적은 키체인 항목 이름과 키체인 계정 이름이 맞는지 확인하세요."라는 안내를 보인다. service와 account를 잘못 적지 않았는지 본다.
- `python3`가 없다고 나오면 Hermes가 쓰는 Python으로 바꿔 실행한다. 기본 설치에서는 `~/.hermes/hermes-agent/.venv/bin/python`이다. 이 점검은 Python 표준 기능만 쓰므로 Python 3이면 어느 것이든 된다.

### 끄기

플러그인을 끄고 게이트웨이를 다시 시작한다. 파일은 그대로 남는다.

```bash
hermes plugins disable browser-credentials
hermes gateway restart
```

### 지우기

먼저 끈 다음 링크를 지운다. `rm`에 적는 경로는 링크이므로 내려받은 폴더는 지워지지 않는다.
`hermes plugins remove browser-credentials`은 이 설치 방식에서는 쓰지 않는다. 이 명령은 링크가 플러그인 폴더 바깥을 가리킨다는 "Error: Plugin 'browser-credentials' is a link to ..., outside the plugins directory" 오류를 내고 아무것도 지우지 않는다. 그래서 `rm`으로 링크를 지운다.

```bash
hermes plugins disable browser-credentials
rm ~/.hermes/plugins/browser-credentials
hermes gateway restart
```

내려받은 폴더까지 치우려면 아래 명령으로 휴지통에 옮긴다(Finder에서 휴지통으로 끌어도 된다). 휴지통을 비우기 전까지는 되살릴 수 있다.

```bash
mv ~/hermes-browser-credentials ~/.Trash/
```

플러그인을 지워도 이미 저장한 값은 남는다. 그 값은 플러그인 폴더가 아니라 각 프로필의 `.env`, vault, 키체인 파일, 그리고 허용 목록 항목이면 그 Mac의 기본 키체인에 들어 있기 때문이다. 지우는 방법은 아래 "저장한 값 찾기와 지우기"에 있다.

### Hermes 본체의 입력 방식 가로채기(기본으로 켜짐, 끌 수 있음)

이 플러그인은 켜져 있는 동안 Hermes 본체의 네 동작을 막는다. 대신 에이전트에게 이 플러그인의 도구를 쓰라고 알린다.
네 설정 모두 기본값은 켜짐이다. 따로 설정하지 않으면 네 동작을 모두 막는다.
이 가로채기는 대화가 Slack인지 CLI인지 가리지 않는다. 플러그인이 켜진 프로필의 모든 대화에 적용된다.
막는 것은 에이전트가 직접 부른 호출뿐이다. 이 플러그인이 스스로 부르는 `browser_vault` 호출(예: `browser_credentials_login` 안의 호출)은 막히지 않는다.

- 저장된 로그인 채우기(`browser_vault`의 `fill` 가운데 로그인 항목), 설정 `intercept_core_fill`, 0.7.0에서 새로 생김: 에이전트에게 `browser_credentials_login`을 쓰라고 알린다(아래 "저장된 로그인으로 로그인하기"). 저장된 결제 카드와 주소는 그대로 채운다. Hermes 목록에 없는 핸들의 호출(예: 비밀번호 관리 앱이 잠겨 있을 때)도 무엇인지 가를 수 없으므로 막는다.
- 로그인 일회용 코드 입력(`browser_vault`의 `enter_code`), 설정 `intercept_core_code_prompt`: Slack 대화에서는 Hermes 본체가 이 코드를 Slack 모달로 묻기 때문에 막는다.
- 로그인 정보 저장(`browser_vault`의 `save_login`), 설정 `intercept_core_save_login`: Slack 대화에서는 Hermes 본체에 이 정보를 받을 입력 창이 없다. 그래서 본체는 터미널에서 `hermes vault add`로 직접 넣으라고 안내한다. 이 플러그인은 본체의 그 동작을 막고, 에이전트가 입력 페이지 링크를 띄우게 한다.
- Bitwarden 잠금 해제(`browser_vault`의 `action: "unlock"`, `backend: "bitwarden"`), 설정 `intercept_core_unlock`: Slack 대화에서는 Hermes 본체가 마스터 비밀번호를 물을 방법이 없어서 이 호출은 금고를 열지 못하고 끝난다. 이 플러그인은 이 호출을 막고, 에이전트가 `browser_credentials_unlock`을 `target` `bitwarden`으로 부르게 한다(아래 "Bitwarden 금고 열기"). 1Password 잠금 해제는 막지 않는다.

CLI 대화에서는 Hermes 본체가 일회용 코드와 로그인 정보를 그 CLI 화면 안의 입력 칸에서 직접 묻는다. 코드는 입력한 그대로 보이고, 로그인 정보는 아이디를 받은 뒤 비밀번호를 가려서 받는다. 이 본체 방식은 Slack을 거치지 않는다.
가로채기가 켜져 있으면 CLI 대화에서도 본체의 입력 칸 대신 입력 페이지 링크가 나온다.

가로채기를 하나씩 끄려면 아래 명령으로 해당 설정을 `false`로 바꾼다. 바꾼 설정은 다음 도구 호출부터 적용되므로 게이트웨이를 다시 시작하지 않는다.
설정을 `false`로 바꾸면 플러그인이 본체의 그 동작을 더 막지 않는다.
이 플러그인의 도구는 그대로 남아 있어서, 에이전트는 본체 방식과 입력 페이지 링크 중 어느 쪽이든 쓸 수 있다.
본체 방식만 쓰게 하려면 플러그인을 끈다(위 "끄기").
다른 프로필에 적용하려면 위의 규칙대로 `hermes -p <프로필> config set ...`으로 쓴다.

```bash
hermes config set plugins.entries.browser-credentials.settings.intercept_core_fill false
hermes config set plugins.entries.browser-credentials.settings.intercept_core_code_prompt false
hermes config set plugins.entries.browser-credentials.settings.intercept_core_save_login false
hermes config set plugins.entries.browser-credentials.settings.intercept_core_unlock false
```

다시 켜려면 같은 명령의 `false`를 `true`로 바꿔 실행한다. 이것도 다음 도구 호출부터 적용된다.

네 설정과 상관없이 남는 확인이 둘 있다.

- `intercept_core_fill`이나 `intercept_core_code_prompt`를 `false`로 둬도, 에이전트가 직접 부른 `fill`과 핸들 있는 `enter_code`는 아래 "저장된 로그인을 쓸 수 있는 곳과 승인"을 따른다. 쓸 수 있는 곳이 아닌 곳에서 쓰는 로그인은 그대로 막힌다. 승인 필요 로그인도 본체의 채우기가 승인을 물을 수 없으므로 막히고, 그 로그인의 쓸 수 있는 곳에 적힌 예약 작업만 지나간다.
- 설정 `enabled_stores`(아래 "저장 위치 제한")에 `hermes_vault`가 없거나 설정이 틀린 프로필에서는 `browser_vault`의 `list`, `fill`, `save_login`, `enter_code`가 막힌다.

## 사용법

### 에이전트가 스스로 링크를 띄우는 경우

에이전트가 일하다가 자격증명이 없어 막히면 스스로 이 플러그인의 도구를 부른다.

- API 키가 없을 때(환경 변수가 비어 있거나 서비스가 인증 오류를 낼 때) 에이전트는 `browser_credentials_request` 도구를 API 키 종류로 부른다.
- 로그인 화면은 열었는데 그 사이트의 저장된 로그인이 없을 때 에이전트는 같은 도구를 사이트 로그인 종류로 부른다.
- 이 Mac의 스크립트가 키체인에서 읽는 비밀번호가 필요할 때 에이전트는 같은 도구를 키체인 비밀번호 종류로 부른다.
- 로그인 화면을 열었고 그 사이트의 저장된 로그인이 있으면 에이전트는 `browser_credentials_login`을 부른다. 이 도구는 링크 없이 로그인한다(아래 "저장된 로그인으로 로그인하기").
- 로그인 도중 사이트가 일회용 코드를 물을 때 에이전트는 `browser_credentials_enter_code` 도구를 부른다. 휴대폰 승인이나 보안 문자가 나오면 `browser_credentials_human_check` 도구를 부른다(아래 "2차 인증이 나올 때").
- 프로필 키체인, Hermes의 Bitwarden 금고, Aside 금고가 잠겨 있으면 에이전트는 `browser_credentials_unlock` 도구를 부른다(위 "프로필 키체인과 그 비밀번호", 아래 "Bitwarden 금고 열기", "Aside 금고 열기").
- 사용자가 프로필 키체인이나 Bitwarden 금고를 잠가 달라고 할 때만 에이전트는 `browser_credentials_lock` 도구를 부른다(아래 "키체인과 Bitwarden 잠그기").
- 에이전트는 API 키, 사이트 로그인, 키체인 비밀번호를 요청하기 전에 `browser_credentials_check`를 불러 값이 이미 있는지 본다(위 "이미 값이 있을 때").

사용자가 보게 되는 순서는 이렇다.

첫째, 같은 Slack 대화(스레드)에 Hermes 봇이 메시지 하나를 올린다. 메시지에는 아래 내용과 "입력 페이지 열기" 버튼이 있다.

```text
자격증명 입력 요청: API 키
이름표: Exa API 키
목적: Exa 웹 검색 도구를 쓰려면 API 키가 필요합니다
변수: EXA_API_KEY
저장 위치: .env (페이지에서 켜고 끌 수 있음)
키체인 항목(켜면 저장): hermes-secure-input.exa-api-key (계정 hermes-secure-input, 이 플러그인 전용 이름)
저장될 프로필: default (페이지에서 바꿀 수 있음)
60초 안에 열어야 하고 한 번만 열 수 있습니다. 연 뒤 5분 안에 제출하세요.
```

Slack에서 첫 줄은 메시지의 큰 머리글이다. 그 아래 프로필 줄까지는 줄마다 글머리 기호가 붙은 목록이고, 쌍점 앞의 줄 이름이 굵은 글씨다(예: **목적**  Exa 웹 검색 도구를 …). 시한 줄은 목록 아래, 버튼 바로 위에 있고 첫 문장이 굵은 글씨다.

마지막 줄은 기본 시간 제한에서의 글이다. 시간 제한을 바꾸면 이 줄의 시간도 바뀐다(아래 "시간 제한 바꾸기"). 이 README에 인용한 다른 한국어 글 가운데 시간이 든 것도 모두 기본 설정에서의 글이다.

사이트 로그인이면 `변수:` 줄 대신 `사이트: https://admin.example.com` 같은 줄이 나온다.
키체인 비밀번호면 제목이 `자격증명 입력 요청: 비밀번호`이다. 이 플러그인 전용 항목이면 프로필 줄이 `저장될 프로필: default (키체인 hermes-default)`이고, 허용 목록 항목이면 `로그를 남길 프로필: default (허용 목록 항목은 Mac 기본 키체인에 있어 프로필과 무관합니다)`이다.
일회용 코드면 저장 위치 줄이 없고, `저장될 프로필:` 줄 대신 "저장: 하지 않음(코드는 로그인 페이지에 바로 입력됩니다)"이 나온다.

둘째, 버튼을 누르면 입력 페이지가 열린다. 페이지에는 누가 요청했는지, 저장 위치 목록, 입력칸, 저장할 프로필 선택 상자, 남은 시간이 보인다.
사용자는 저장 위치를 확인하고 값을 넣은 뒤 "암호화해서 보내기"를 누른다. 넣고 싶지 않으면 "요청 거절"을 누른다. 거절하면 페이지가 "요청을 거절했습니다"로 바뀐다.

셋째, 페이지가 "저장했습니다"로 바뀌고 저장 위치마다의 결과가 보인다. 일회용 코드면 "전달했습니다"로 바뀐다.
같은 때 Slack 메시지는 버튼이 사라지고 결과로 바뀐다. Slack에서 결과는 요청 메시지처럼 글머리 기호 목록이다. 첫 줄은 결과 문장의 첫 낱말을 굵게 쓰고 그 뒤에 나머지 결과 문장을 둔 줄이고, 요청과 메모는 그 아래 줄마다 하나씩이다. 결과 문장의 예는 아래와 같다.

```text
저장 완료: EXA_API_KEY, 프로필 default
저장 완료: EXA_API_KEY, 프로필 default (기존 값 덮어씀)
저장 완료: EXA_API_KEY, 프로필 default; Mac 키체인 hermes-secure-input.exa-api-key
저장 완료: https://admin.example.com 로그인, 프로필 worker
저장 완료: Mac 키체인 hermes-secure-input.backup-script-password
일부만 저장: EXA_API_KEY, 프로필 default; 실패: Mac 키체인 hermes-secure-input.exa-api-key(사유 keychain_write_failed) (API 키 'Exa API 키')
전달 완료: accounts.example.com 일회용 코드를 로그인 페이지로 넘겼습니다
만료: 60초 안에 열리지 않았습니다 (API 키 'Exa API 키')
거절: 사용자가 입력 페이지에서 요청을 거절했습니다 (API 키 'Exa API 키')
```

넷째, 에이전트가 결과를 받는다. 결과에는 값이 없다. 그 뒤의 일은 종류마다 다르다.
에이전트가 받는 항목은 아래 "보안" 절의 "이 플러그인이 모델에게 주는 것"에 있다.

- 사이트 로그인: 저장되면 에이전트는 결과의 안내를 따른다. 안내는 저장된 항목의 핸들로 `browser_credentials_login`을 부를지 말한다. 그 뒤 하던 일을 이어 간다.
- 일회용 코드: 전달되면 Hermes가 코드를 로그인 화면의 코드 칸에 넣고, 에이전트는 하던 일을 이어 간다.
- 키체인 비밀번호: 저장되면 에이전트는 저장한 키체인 항목의 이름을 받는다. 그 값을 읽는 스크립트는 Mac 키체인에서 바로 읽는다.
- API 키: 저장되어도 에이전트는 그 키가 필요한 일을 이어 가지 않는다. 아래 "API 키를 저장한 뒤 할 일"을 사용자에게 알린다.

에이전트는 결과가 올 때까지 다음 일로 넘어가지 않고 기다린다. 기다리는 시간은 길어야 여는 시한 + 제출 시한 + 10초 + 그 요청이 가질 수 있는 가장 긴 저장 시한(길어야 240초. 아래 "시간 제한 바꾸기")이다. 기본 시한의 API 키나 Aside 금고 줄과 Bitwarden 줄이 없는 사이트 로그인이면 60 + 300 + 10 + 30 = 400초(6분 40초)다. Aside 금고 줄이 있는 사이트 로그인이면 60 + 300 + 10 + 150 = 520초(8분 40초)다. Bitwarden 줄이 있는 사이트 로그인이면 60 + 300 + 10 + 120 = 490초(8분 10초)다. 두 줄이 모두 있으면 60 + 300 + 10 + 240 = 610초(10분 10초)다.

로그인 일회용 코드의 경우, 저장된 로그인에 인증 앱 설정 키가 있으면 링크 없이 Hermes가 코드를 만들어 넣는다. 키가 없을 때만 링크가 온다. Bitwarden에 저장한 로그인은 무료 Bitwarden 계정에서 예외다. Bitwarden은 저장된 키로 코드를 만들어 주는 기능(`bw get totp`)을 Premium 계정에만 주므로, 무료 계정이면 키를 저장했어도 링크가 온다(실제 무료 계정에서 확인).

### API 키를 저장한 뒤 할 일

플러그인은 API 키를 `.env` 파일에 쓰기만 하고, 실행 중인 Hermes에 직접 넣지 않는다.
에이전트는 저장 결과와 함께, 사용자에게 아래 두 가지를 알리라는 안내를 받는다.

1. 게이트웨이를 한 번 다시 시작한다. Slack 대화에 `!restart`를 보내거나 Hermes 컴퓨터에서 `hermes gateway restart`를 실행한다. 게이트웨이는 진행 중인 작업을 마친 뒤 다시 시작한다. 저장한 프로필이 자기 게이트웨이를 따로 띄우고 있으면 `hermes -p <프로필> gateway restart`로 그 게이트웨이를 다시 시작한다. `!restart`를 보냈다면 다시 시작이 끝났을 때 그 대화에 "♻ Gateway restarted successfully. Your session continues." 같은 재시작 알림이 나온다.
2. 다시 시작된 뒤 같은 대화에서 그 키가 필요했던 일을 다시 요청한다.

### Mac 키체인에만 저장한 API 키를 Hermes가 쓰게 하기

API 키를 저장할 때 `.env`를 끄고 Mac 키체인만 켜면, Hermes는 그 키를 읽지 못한다. Hermes는 API 키를 `.env`에서 읽기 때문이다.
이때 에이전트 결과에는 "Hermes가 이 값을 쓰려면 본체 설정 `secrets.command`가 필요합니다."와 그 항목의 service, account가 나온다.
`secrets.command`는 Hermes 본체의 설정이다. 게이트웨이는 시작할 때 이 설정이 있는 프로필마다 명령을 한 번 실행하고, 그 명령이 내는 `변수이름=값` 줄을 그 프로필의 환경 변수로 읽는다.
아래 명령은 `EXA_API_KEY`를 키체인 항목 `hermes-secure-input.exa-api-key`에서 읽게 한다. 키를 쓸 프로필에 설정하고(다른 프로필이면 `-p <프로필>`), 게이트웨이를 다시 시작한다.

```bash
hermes config set secrets.command.enabled true
hermes config set secrets.command.command "printf 'EXA_API_KEY=%s\n' \"\$(/usr/bin/security find-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input -w ~/Library/Keychains/hermes-default.keychain-db)\""
hermes gateway restart
```

- 위 명령은 사용자가 Hermes 컴퓨터의 터미널에서 실행한다. 명령 글에 키체인 읽기 명령이 들어 있어서, 에이전트의 터미널 도구로 실행하면 플러그인이 막는다(아래 "저장된 값을 에이전트가 읽지 못하게 막기").
- 항목은 저장한 프로필의 키체인 파일에 있다. 파일 이름의 `default` 자리에 그 프로필 이름을 넣는다.
- 키체인 파일 경로가 없는 같은 모양의 명령으로 Hermes 본체가 로그인 키체인의 값을 읽는 것을, 이 플러그인을 만든 Mac에서 시험 항목으로 확인했다. 파일 경로를 붙인 모양은 Hermes를 거쳐 확인하지 않았다.
- `.env`나 셸에 같은 변수가 이미 있으면 Hermes는 `.env`나 셸의 값을 쓰고 이 명령의 값을 쓰지 않는다.
- Hermes는 이 명령이 3초 안에 끝나지 않으면 값을 읽지 않는다.
- 키가 여럿이면 한 명령이 `변수이름=값` 줄을 여러 줄 내게 만든다. `secrets.command.command`는 프로필마다 하나다.

**API 키는 `.env`와 Mac 키체인 중 어디에 두는가.**
`.env`는 평문 파일이다. 이 파일이 어딘가로 복사되면(백업, 파일 첨부, 에이전트가 파일을 읽어 대화에 옮기는 일) 그 안의 키가 모두 함께 간다. 키체인 항목은 암호화되어 있어 파일 복사로 딸려 가지 않는다.
키체인 파일이 열려 있는 동안에는 키체인도 같은 macOS 사용자로 도는 프로그램을 막지 못한다. Hermes는 사람이 없을 때도 키를 읽어야 하므로 이 플러그인의 항목은 `/usr/bin/security`가 묻지 않고 읽을 수 있다. 에이전트의 터미널 도구가 값을 출력하는 명령은 플러그인이 막지만, 같은 macOS 사용자로 도는 다른 프로그램은 막지 못한다(아래 "저장된 값을 에이전트가 읽지 못하게 막기", "막지 못하는 것").
키체인에는 실패하는 경우가 하나 더 생긴다. Mac을 재시동하거나 로그아웃한 뒤, 잠자기 뒤, `keychain_lock_after_seconds`가 지난 뒤에는 비밀번호가 처음 비밀번호여도 파일이 잠겨 있다. 플러그인은 자기 요청과 도구에서만 파일을 열기 때문이다. 파일이 잠긴 채 게이트웨이가 시작하면 명령이 키를 읽지 못하고, 그 키가 필요한 일이 모두 실패한다. 그때는 파일을 연 뒤(에이전트에게 키체인을 열어 달라고 하거나 `!browser-credentials keychain-unlock`을 보낸다) 게이트웨이를 다시 시작한다.

### 사용자가 Slack 명령으로 직접 띄우는 경우

API 키, 로그인, 키체인 비밀번호를 미리 넣어 두고 싶으면 명령으로 링크를 띄운다.
Slack에서는 명령 앞에 `/` 대신 `!` 기호를 쓴다. Hermes CLI에서는 `/browser-credentials`으로 쓴다. `keychain-password`는 그 대화 프로필의 키체인 파일 비밀번호를 바꾸고, `keychain-unlock`은 그 파일의 잠금을 푼다(위 "프로필 키체인과 그 비밀번호"). `bitwarden-unlock`과 `aside-unlock`은 Bitwarden 금고와 Aside 금고를 연다(아래 "Bitwarden 금고 열기", "Aside 금고 열기"). `list`는 링크를 보내지 않고 저장된 것의 목록을 보여 준다(아래 "저장된 자격증명 목록 보기"). `log`, `scope`, `approval`, `logout`도 링크를 보내지 않는다. 각각 아래 "저장된 로그인을 쓴 기록", "저장된 로그인을 쓸 수 있는 곳과 승인", "남은 세션과 지우기"에 있다.

```text
!browser-credentials key <변수 이름> [--profile <프로필>] [--purpose "<목적 문구>"] [--label "<이름표>"] [--overwrite]
!browser-credentials login <https://사이트 주소> [--profile <프로필>] [--purpose "<목적 문구>"] [--label "<이름표>"] [--overwrite]
!browser-credentials secret <키체인 항목 이름> [--profile <프로필>] [--purpose "<목적 문구>"] [--label "<이름표>"] [--overwrite]
!browser-credentials keychain-password [--purpose "<목적 문구>"]
!browser-credentials keychain-unlock [--purpose "<목적 문구>"]
!browser-credentials bitwarden-unlock [--purpose "<목적 문구>"]
!browser-credentials aside-unlock [--purpose "<목적 문구>"]
!browser-credentials list [--store <저장소>]... [--site <호스트>]
!browser-credentials log [<사이트>]
!browser-credentials scope [apply]
!browser-credentials scope <사이트> allow|deny user <me|플랫폼:사용자 id> [--login <번호>]
!browser-credentials scope <사이트> allow|deny job <이름> [--login <번호>]
!browser-credentials scope <사이트> clear [--login <번호>]
!browser-credentials approval <사이트> on|off [--login <번호>]
!browser-credentials logout <사이트> [--confirm]
!browser-credentials help
```

예시는 아래와 같다.

```text
!browser-credentials key EXA_API_KEY
!browser-credentials key OPENROUTER_API_KEY --profile worker --label "OpenRouter 키"
!browser-credentials login https://admin.example.com --label "예시 쇼핑몰 관리자"
!browser-credentials secret backup-script-password --label "백업 스크립트 비밀번호"
```

- 변수 이름은 영문 대문자, 숫자, `_`로만 쓰고 숫자로 시작하지 않는다.
- Hermes가 프로그램 실행이나 보안 설정에 쓰는 이름(예: `PATH`, `PYTHONPATH`, `HERMES_HOME`)과 `BROWSER_CREDENTIALS_`나 0.8.x의 옛 이름 `SECURE_INPUT_`로 시작하는 이름은 이 플러그인으로 저장할 수 없다. 이런 이름을 넣으면 링크를 만들지 않고 "이 변수 이름으로는 저장할 수 없습니다."로 시작하는 답이 온다.
- 사이트 주소는 `https://`로 시작해야 한다. 주소 뒤에 경로를 붙여 보내도 플러그인이 경로를 떼고 사이트 주소만 쓴다. 예를 들어 `https://admin.example.com/login`을 보내면 `https://admin.example.com`으로 저장한다.
- 한글 같은 글자가 든 사이트 주소는 `xn--`로 시작하는 ASCII 주소로 바뀌어 저장되고, Slack 메시지와 입력 페이지에도 그 모양으로 보인다. 예를 들어 `https://한글.example`은 `https://xn--bj0bj06e.example`이 된다.
- 키체인 항목 이름은 위 "키체인 항목의 이름"의 규칙을 따른다. 허용 목록의 `id`를 적으면 그 기존 항목에, 다른 이름을 적으면 이 플러그인 전용 항목에 저장한다.
- `--label`을 빼면 이름표는 변수 이름, 사이트의 호스트 이름, 또는 키체인 항목 이름이 된다. `--purpose`를 빼면 "직접 등록합니다"로 끝나는 기본 문구가 들어간다.
- 목적 문구는 200자까지, 이름표는 80자까지의 한 줄이다. 줄바꿈, 제어 문자, 보이지 않는 서식 글자(유니코드 Cf 범주. 예: U+200B 폭 없는 공백, U+202E 글자 방향 바꿈)가 들어 있으면 링크를 만들지 않는다. 거절하는 답에는 그 글을 다시 싣지 않는다. 이모지 여러 개를 하나로 이어 붙이는 U+200D도 Cf 글자라서, 가족 이모지처럼 이어 붙인 이모지는 목적 문구와 이름표에 넣을 수 없다. 에이전트가 도구로 요청할 때도 같은 규칙이 쓰인다.
- `key`, `login`, `secret` 명령에는 저장 위치를 고르는 옵션이 없다. 저장 위치는 입력 페이지에서 켜고 끈다.
- `--overwrite`를 붙이면 미리 켜진 저장 위치에 값이 이미 있어도 링크가 만들어진다(위 "이미 값이 있을 때"). `login`에서는 그 사이트에 로그인이 이미 있는 아이디도 입력 페이지가 받는다.
- 값은 명령에 적지 않는다. 명령은 링크만 띄우고, 값은 입력 페이지에만 넣는다.
- 일회용 코드는 명령으로 띄우지 않는다. 일회용 코드 링크는 로그인 도중에 에이전트가 띄운다.

명령을 보내면 Hermes가 바로 "입력 링크를 보냈습니다(변수 EXA_API_KEY, 프로필 default). 결과는 링크 메시지에 표시됩니다."라고 답한다.
그 뒤의 링크 메시지, 입력 페이지, 결과 표시는 에이전트가 띄운 경우와 같다.

CLI에는 Slack 버튼이 없다. CLI 대화에서는 Slack 메시지와 같은 내용이 대화 창에 글 메시지로 나오고, 마지막 줄에 `입력 페이지 열기: https://...` 꼴로 링크 주소가 붙는다.
그 주소를 tailnet에 든 기기의 브라우저에서 연다.
요청이 끝나면 결과 문장이 같은 대화 창에 나온다.

### 저장할 프로필 정하기

`.env`와 vault는 프로필마다 따로 있으므로 저장할 프로필을 정한다.
기본값은 요청이 나온 대화의 프로필이다. 예를 들어 `worker` 프로필로 도는 대화에서 요청하면 `worker`에 저장된다.
바꾸는 방법은 세 가지다.

- 에이전트 도구 인자: 에이전트가 `browser_credentials_request`를 부를 때 `target_profile`에 프로필 이름을 넣는다.
- 명령 옵션: 명령에 `--profile <프로필>`을 붙인다.
- 입력 페이지의 "저장할 프로필" 선택 상자: 이 컴퓨터의 Hermes 프로필 목록에서 고른다. 선택 상자에는 앞의 두 방법으로 정한 프로필이 미리 골라져 있다. 사용자가 바꾸면 바꾼 프로필에 저장된다.

선택 상자에는 이 플러그인을 설치하지 않은 프로필도 나온다. 그런 프로필을 골라도 값은 그 프로필의 `.env`나 vault에 저장된다. 저장된 값을 쓰는 데에는 플러그인이 필요 없다.

키체인 비밀번호와 일회용 코드에는 프로필을 고르는 칸이 없다. API 키를 Mac 키체인에 저장하면 이 플러그인 전용 항목은 선택 상자에서 고른 프로필의 키체인 파일에 들어간다.

### Bitwarden 금고 열기

Hermes는 Bitwarden 금고의 로그인으로 로그인 화면을 채울 수 있다. 하지만 Slack 대화에서는 Hermes 본체에 Bitwarden 마스터 비밀번호를 물을 입력칸이 없다. 이 플러그인이 일회용 링크로 그 비밀번호를 받는다.

- Hermes가 Bitwarden이 잠겼다고 답하면 에이전트가 도구 `browser_credentials_unlock`을 `target="bitwarden"`으로 부르고, 대화에 링크가 나온다. 같은 링크를 직접 띄우려면 `!browser-credentials bitwarden-unlock`(CLI에서는 `/browser-credentials bitwarden-unlock`)을 보낸다.
- 페이지 제목은 "Bitwarden 잠금 해제"이고, 칸은 "마스터 비밀번호" 하나다.
- Hermes는 마스터 비밀번호를 금고를 열려고 Bitwarden CLI에 한 번 넘긴다. 플러그인도 Hermes도 마스터 비밀번호를 어디에도 저장하지 않는다. 페이지에도 "Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Bitwarden 잠금 해제에만 씁니다."라고 나온다.
- 보낸 뒤 페이지는 "비밀번호를 Hermes에 넘겼습니다."만 말한다. 금고가 열렸는지는 대화에서 알린다. 에이전트가 알려 주고, 명령이면 "Bitwarden 금고 잠금 해제 결과:"로 시작하는 줄이 올라온다.
- 링크 하나는 한 번의 시도다. 마스터 비밀번호가 틀리면 결과는 `unlock_failed`이고, 새 링크가 필요하다.
- Hermes는 금고를 연 때와 마지막으로 금고에서 읽은 때 가운데 늦은 때부터 30분이 지날 때까지 금고를 열어 두고, 읽을 때마다 그 30분을 다시 센다. 그동안 Hermes가 금고의 모든 항목을 꺼낼 수 있다는 것이 위험이고, 그 30분이 지나 다시 잠기는 것이 보호다.
- 열린 상태는 돌고 있는 Hermes 프로세스의 메모리에만 있다. 그 프로세스가 끝나면(예: 게이트웨이 재시작) 열린 상태도 끝난다. 그 프로세스 안에서는 같은 프로필의 모든 대화가 열린 금고를 쓸 수 있다.
- 금고는 30분이 지나기 전에도 다시 잠길 수 있다. 금고를 연 대화의 세션이 끝나면 Hermes가 그 잠금 해제를 버리고, 그 프로필의 모든 대화에서 금고가 잠기기 때문이다. `bitwarden-unlock` 명령으로 연 금고에도 이 일이 일어나는지는 확인하지 못했다. 게이트웨이가 명령을 세션에 묶는지에 달려 있기 때문이다.
- 다시 잠긴 뒤 에이전트가 금고를 다시 써야 하면 도구를 다시 부르고, 사용자는 새 링크를 받는다.

**Hermes 전용 Bitwarden 계정을 쓴다.** 금고가 열려 있는 동안 Hermes 게이트웨이는 에이전트에게 필요한 로그인만이 아니라 그 Bitwarden 계정의 모든 항목을 꺼낼 수 있다. 그 계정에는 Hermes가 써도 되는 로그인만 둔다.

**첫 로그인.** Bitwarden CLI가 금고를 열려면 먼저 Bitwarden 계정에 한 번 로그인해 있어야 한다. 플러그인은 개인 API 키로 이 로그인을 한다.

- 개인 API 키는 Bitwarden 웹 금고의 계정 설정 > 보안 > 키에서 만든다. 값은 `client_id`와 `client_secret` 두 개다.
- 플러그인은 두 값을 그 대화 프로필의 키체인 파일에서, 이 플러그인 전용 항목 이름 `bitwarden-client-id`와 `bitwarden-client-secret`(service `hermes-secure-input.bitwarden-client-id`, `hermes-secure-input.bitwarden-client-secret`)으로 읽는다.
- Bitwarden CLI가 로그인되어 있지 않고 둘 가운데 하나라도 없으면 도구는 링크를 보내지 않고 `needs_api_key`로 답한다. 그러면 에이전트가 없는 값마다 API 키 요청(변수 `BW_CLIENTID` 또는 `BW_CLIENTSECRET`)을 Mac 키체인만 켜고 위의 항목 이름으로 저장하게 해서 보낸다. 각 페이지에 값을 넣는다. 두 값이 저장되면 에이전트가 잠금 해제 도구를 다시 부른다.
- `!browser-credentials key` 명령으로는 이 두 값을 맞는 이름으로 저장할 수 없다. 명령은 변수 이름에서 만든 이름(`bw-clientid`)을 쓰기 때문이다. 에이전트에게 요청한다. 예: "Bitwarden 로그인해 줘".
- 두 값은 `bw login` 명령의 환경에만 들어간다.
- Bitwarden 계정이 기본 서버(bitwarden.com, 미국)에 있지 않으면(예: 유럽 서버, 자체 서버) 첫 로그인 전에 Hermes 컴퓨터에서 `bw config server <서버 주소>`를 한 번 실행한다. 예: `bw config server https://vault.bitwarden.eu`. 플러그인은 서버 주소를 정하지 않는다.

**Bitwarden 로그인 상태와 프로필.** Bitwarden CLI는 로그인 상태를 폴더 하나에 둔다.

- 기본으로는 같은 macOS 사용자의 모든 Hermes 프로필이 `~/Library/Application Support/Bitwarden CLI/`의 로그인 상태 하나를 함께 쓴다.
- 프로필마다 나눌 수 있다. 프로필마다 게이트웨이를 따로 띄우고, 그 프로필의 `.env`에 `BITWARDENCLI_APPDATA_DIR=<그 프로필 전용 폴더>` 줄을 둔다. 가짜 `bw`로 한 시험에서 Hermes 본체와 플러그인의 `bw`가 모두 그 폴더를 썼다.
- 게이트웨이 하나가 여러 프로필을 함께 도는 방식(위 "다른 프로필에서도 쓰기"의 기본 구성)에서도 나눠지는지는 확인하지 못했다.

### Aside 금고 열기

Aside 브라우저는 금고가 잠겨 있으면 로그인을 채우지 못한다. 그때 에이전트가 도구 `browser_credentials_unlock`을 `target="aside"`로 부른다. 직접 띄우려면 `!browser-credentials aside-unlock`(CLI에서는 `/browser-credentials aside-unlock`)을 보낸다.

도구는 이 순서로 일한다.

1. Aside 금고 화면에서 금고 계정마다 잠겼는지 본다. 잠긴 계정이 없으면 `already_unlocked`로 답하고 링크를 보내지 않는다.
2. 잠긴 금고 계정 가운데 설정 `aside_password_keychain_item`이 키체인 항목을 정해 둔 계정은 그 항목의 값으로 한 번 열어 본다. 잠긴 계정이 남지 않으면 `unlocked`로 답하고 링크를 보내지 않는다.
3. 설정이 없거나 값이 틀려서 아직 잠긴 금고 계정이 있으면 링크를 하나 보낸다. 페이지 제목은 "Aside 금고 잠금 해제"이고, 칸은 "Aside 비밀번호"다. 잠긴 금고 계정이 둘 이상이면 "Aside 금고" 선택 상자에서 하나를 고른다.
4. 넣은 비밀번호로 한 번 열어 본다. Aside가 받아들이지 않으면 결과는 `unlock_failed`다.

- 플러그인도 Hermes도 링크로 받은 비밀번호를 저장하지 않고, 플러그인은 그 비밀번호를 키체인에 쓰지 않는다. 페이지에도 "Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Aside 금고 잠금 해제에만 씁니다."라고 나온다.
- Aside 앱이 떠 있어야 한다. 떠 있지 않으면 결과는 `unavailable`(사유 `aside_not_running`)이고, 사용자가 Aside 앱을 직접 열어야 한다.
- 금고가 열려 있는 시간은 이 플러그인이 아니라 Aside 설정이 정한다. 열린 상태는 Aside 앱 안에 있으므로, 같은 Aside를 쓰는 모든 대화와 프로그램이 열린 금고를 본다.

**설정 `aside_password_keychain_item`.** Aside 비밀번호가 든 키체인 항목을 허용 목록 `keychain_items`의 항목으로 가리킨다. 비밀번호 값은 설정 파일에 들어가지 않고, 그 항목의 `id`만 들어간다. 설정의 꼴은 두 가지다.

- `id` 하나(문자열): 금고 계정이 하나일 때 쓴다. 금고 계정이 여럿인데 문자열을 적으면, 플러그인은 그 값을 Aside 앱의 첫 앱 계정(Aside CLI의 `--account u0`)에 연결된 금고 계정 하나에만 쓴다. 그런 금고 계정이 없으면 쓰지 않는다. 금고 계정마다 정하려면 표 형식을 쓴다.
- 표 `{"<금고 식별자>": "<허용 목록 id>"}`: 금고 식별자는 도구 결과의 8자 식별자(`vaults[].id`)다.

지어낸 예다. 첫 명령은 위 "기존 키체인 항목을 쓰게 하기"와 같이 허용 목록 전체를 쓴다.

```bash
hermes config set plugins.entries.browser-credentials.settings.keychain_items '[{"id": "example-aside-password", "service": "example-aside", "account": "example-user", "label": "Aside vault password", "used_by": "the Aside vault unlock of browser-credentials"}]'
hermes config set plugins.entries.browser-credentials.settings.aside_password_keychain_item example-aside-password
```

금고 계정이 둘이면 표 꼴을 쓴다. 예: `'{"1a2b3c4d": "example-aside-password", "5e6f7a8b": "example-aside-password-2"}'`. 표의 `id`도 모두 `keychain_items`의 항목이어야 한다.

- `keychain_items`에 없는 `id`는 쓰지 않는다. Hermes 로그에는 `browser-credentials: setting aside_password_keychain_item names an id that is not in keychain_items; not used`가 한 줄 남는다.
- 플러그인은 이 키체인 값을 스스로 바꾸지 않는다. Aside 비밀번호를 넣으려면 사용자가 그 항목으로 키체인 비밀번호 요청을 따로 보낸다. 예: `!browser-credentials secret example-aside-password`.
- 항목에 이미 값이 있으면 이 명령은 요청을 만들지 않고 `--overwrite`를 붙이라고 답한다. Aside 비밀번호를 바꾸려면 `!browser-credentials secret example-aside-password --overwrite`를 보낸다.
- 설정이 없으면 도구는 바로 링크로 간다.
- 이 설정이 있으면 에이전트는 아무에게도 묻지 않고 Aside 금고를 열 수 있다(아래 "막지 못하는 것").

**Aside 금고 잠그기.** 사용자가 금고를 잠가 달라고 하면 에이전트는 `browser_credentials_lock`을 `target` `aside`와 그 금고의 식별자로 부른다. 그 금고 하나만 잠근다. 금고 확장 프로그램 자신의 잠그기 메시지(잠그기 단축키가 보내는 것)를 쓰고, "모든 계정 잠그기"는 쓰지 않으며, 잠근 뒤 상태를 다시 읽는다. 이 Mac에 금고가 여럿이면 어느 금고인지 정해야 한다. Aside 금고를 잠그면 그 금고의 자동 채우기를 쓰는 예약 작업이 다시 열 때까지 멈춘다.

### 키체인과 Bitwarden 잠그기

사용자가 잠가 달라고 하면 에이전트는 도구 `browser_credentials_lock`을 부른다. 에이전트는 사용자가 잠가 달라고 할 때만 이 도구를 부른다.

- `target` `keychain`: 그 대화 프로필의 키체인 파일 `hermes-<프로필>`만 잠근다. 잠그기 전과 뒤에 파일을 열지 않는 점검으로 상태를 읽는다.
- `target` `bitwarden`: Hermes가 쥔 Bitwarden 세션을 지우고 `bw lock`을 부른다.
- 결과의 `status`는 `locked`(이번에 잠금), `already_locked`, `no_keychain`(키체인 파일이 없음), `unavailable`, `failed` 가운데 하나다. `state_after`는 잠근 뒤 다시 읽은 상태(`locked`, `unlocked`, `unknown`)다. `success`는 `state_after`가 `locked`일 때만 참이다.
- 키체인을 잠그면 그 키체인의 값을 읽는 명령이 다시 열 때까지 실패한다. Bitwarden을 잠그면 `browser_vault`의 `list`와 `fill`, Bitwarden에 든 로그인을 쓰는 로그인이 다시 열 때까지 실패한다. 다시 쓰려면 `browser_credentials_unlock`을 부른다.
- `target` `aside`와 `aside_vault`: 그 Aside 금고 하나를 잠근다(위 "Aside 금고 잠그기").
- 잠그기마다 대화 프로필의 감사 로그에 줄 하나가 남는다(아래 "기록").

### 저장된 자격증명 목록 보기

자격증명이 몇 개 저장돼 있고 어느 사이트, 어느 변수, 어느 키체인 항목에 대한 것인지 보려면 에이전트에게 묻거나(예: "저장된 로그인이 뭐가 있어?") `!browser-credentials list`를 보낸다(CLI에서는 `/browser-credentials list`).
에이전트는 도구 `browser_credentials_inventory`를 부른다. 명령은 같은 코드를 돌려 그 답을 대화에 바로 올린다.
목록은 읽기만 한다. 값을 읽지 않고, 링크를 보내지 않고, 어떤 저장 위치도 열지 않는다.

```text
!browser-credentials list [--store <저장소>]... [--site <호스트>]
```

- 옵션이 없으면 대화 프로필의 모든 저장 위치와 다른 프로필의 건수를 보여 준다. 다른 프로필을 고르는 옵션은 없다.
- `--store`는 저장 위치를 고르고, 여러 번 쓸 수 있다. `hermes_vault`, `env`, `keychain`(키체인 두 줄, 곧 이 프로필의 키체인 파일과 기본 키체인), `aside_vault`, 켜져 있는 Hermes 로그인 백엔드 이름(예: `bitwarden`)을 받는다.
- `--site`는 그 호스트나 그 하위 도메인의 항목만 남긴다. `--site example.com`은 `https://admin.example.com`도 남기지만 `https://badexample.com`은 남기지 않는다. 점이 하나 이상 든 호스트 이름이나 `https://` 주소로 적는다. 대소문자, 끝의 점, `https://` 주소의 경로는 상관없다. `--site`는 한 번만 쓸 수 있다.
- `--site`를 쓰면 사이트가 없는 저장 위치(`.env`와 키체인 두 줄)와 다른 프로필은 빠진다.
- 다른 옵션을 붙이면 "list 에는 --store <이름> 과 --site <호스트> 만 쓸 수 있습니다."와 사용법이 온다. 받지 않는 저장소 이름이나 사이트를 적으면 "stores나 site가 맞지 않아 아무것도 조회하지 않았습니다. …"가 온다. 두 경우 모두 아무것도 읽지 않는다.

예시는 아래와 같다.

```text
!browser-credentials list
!browser-credentials list --site example.com
!browser-credentials list --store env --store keychain
```

대화 프로필의 저장 위치마다 보이는 것은 이렇다.

- Hermes vault와, 켜져 있는 다른 Hermes 로그인 백엔드(예: Bitwarden): 로그인마다 한 줄에 사이트, 가린 아이디, 인증 앱 설정 키가 있으면 "(2차 인증 키 있음)"이 보인다. 로그인 항목만 센다. 명령의 답에서는 로그인 줄 끝에 마지막으로 쓴 때와 최근 30일 횟수, 쓸 수 있는 곳이 붙는다(아래 "저장된 로그인을 쓴 기록", "저장된 로그인을 쓸 수 있는 곳과 승인").
- `.env`: 값이 있고 Hermes가 비밀로 보는 이름(예: `_KEY`나 `_TOKEN`으로 끝나는 이름)의 변수, 그리고 이 플러그인이 저장한 변수의 이름이 보인다. 이 플러그인이 저장한 변수에는 "(이 플러그인이 저장)"이 붙는다. 그 밖의 변수는 보이지 않는다.
- 이 프로필의 키체인 파일 `hermes-<프로필>`: 항목마다 service와 account가 보인다. 파일이 잠겨 있어도 열지 않고 같은 이름과 건수를 보이며, 머리 줄에 "잠겨 있어 열지 않고 이름만 읽었습니다"가 붙는다. 키체인 항목에는 사이트 주소나 로그인 아이디가 없다(이 플러그인 항목의 account는 늘 `hermes-secure-input`). 임시 항목은 목록에 넣지 않고 따로 센다(아래 "남은 임시 키체인 항목").
- 기본 키체인(대부분의 Mac에서 `login`): 이 플러그인의 항목(service가 `hermes-secure-input.`로 시작하는 항목. 예: 0.1, 0.2판이 저장한 항목)과 허용 목록 항목이 이름으로 보인다. 허용 목록 항목에는 "허용 목록 항목"이 붙는다. 다른 프로그램의 항목은 개수만 세고, 임시 항목은 키체인 파일처럼 따로 센다. 잠겨 있어도 키체인 파일처럼 열지 않고 이름과 건수를 보인다.
- Aside 금고: 금고 계정마다 한 줄이다. 8자 식별자, 브라우저 프로필 이름, 항목 수, 사이트가 보인다. 아이디는 보이지 않는다.

지어낸 자료로 만든 답의 예는 아래와 같다.

```text
저장된 자격증명 목록(프로필 example-profile)
합계 9개(아래 저장소 줄의 개수를 더한 값). 건수를 모르는 저장소: Bitwarden
Hermes vault 2개, Bitwarden 잠김, .env 2개, 프로필 키체인 hermes-example-profile 1개, 기본 키체인 login 1개, Aside 금고 1a2b3c4d(example-browser) 3개

[Hermes vault] 2개
- https://admin.example.com `le***@example.com` (2차 인증 키 있음)
- https://shop.example.net `ex***`
[Bitwarden] 잠김, 건수 모름. !browser-credentials bitwarden-unlock으로 연 뒤 다시 조회하세요
[.env] 2개
- `EXA_API_KEY` (이 플러그인이 저장)
- `EXAMPLE_TOKEN`
[프로필 키체인 hermes-example-profile] 1개
- `hermes-secure-input.exa-api-key` (계정 `hermes-secure-input`)
남은 임시 키체인 항목 1개(합계에 넣지 않음): browser-credentials README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요.
[기본 키체인 login] 1개, 다른 프로그램 항목 37개는 이름을 보이지 않고 합계에 넣지 않습니다
- `backup-script` (계정 `ba***`, 허용 목록 항목)
[Aside 금고 1a2b3c4d(example-browser)] 3개, 사이트 2곳(한 사이트에 항목이 여럿이거나 주소 없는 항목이 있으면 항목 수와 다릅니다), 아이디는 보이지 않습니다
- example.com
- example.org

다른 프로필(건수만, 합계에 넣지 않음): example-other: Hermes vault 4개, .env 1개, 키체인 파일 있음(건수 모름)

결과에는 값이 없고, 로그인 아이디는 앞 두 글자 뒤를 `***`로 가렸습니다(이메일은 @ 앞부분만).
```

- 첫 줄은 프로필 이름이다. `--site`를 쓰면 뒤에 ", 사이트 <호스트>"가 붙는다.
- 둘째 줄은 합계와 건수를 모르는 저장소다.
- 셋째 줄은 저장 위치마다 짧은 상태 하나다. "N개", "잠김", "없음"(설정되지 않음. 아래 덩어리에 까닭이 있다), "확인 못함"(아래 덩어리에서는 "확인하지 못했습니다(사유 …)") 가운데 하나다.
- 그 아래는 저장 위치마다 한 덩어리다. 잠긴 저장 위치는 머리 줄에 "잠김, 건수 모름"과 여는 명령이 붙는다.
- "다른 프로필(건수만, 합계에 넣지 않음)" 줄에는 Hermes vault의 로그인 수, `.env`의 변수 수, 키체인 파일이 "있음(건수 모름)", "없음", "확인하지 못함" 가운데 무엇인지가 보인다.
- 마지막 문단은 값이 없고 아이디를 어떻게 가렸는지 말하는 한 문장이다.
- CLI에서는 여는 명령이 `!` 대신 `/`로 시작한다.

**잠김과 0개는 다르다.**

- "잠김, 건수 모름": 그 로그인 금고(예: Bitwarden)를 열지 않았으므로 항목이 몇 개인지 모른다. 항목이 있을 수 있다. 그 이름은 둘째 줄의 "건수를 모르는 저장소:" 뒤에 들어간다.
- 키체인은 잠겨 있어도 "잠김, 건수 모름"이 되지 않는다. 잠긴 키체인도 값 없는 항목 이름은 내주므로, 목록은 키체인을 열지 않고 이름과 건수를 보인다.
- "0개": 그 저장 위치를 읽었고 항목이 없다. "아직 없습니다(0개)": 이 프로필의 키체인 파일이 아직 없으므로 항목이 없다.
- "확인하지 못했습니다(사유 …)": 읽기에 실패했으므로 잠긴 저장 위치처럼 건수를 모른다. `store_timeout`이면 그 줄에 "20초 안에 답이 없음"이 붙는다. 저장 위치마다 따로 20초이고, 다른 프로필은 모두 합쳐 30초다. 한 저장 위치가 실패해도 나머지 저장 위치는 그대로 보인다.
- Aside 금고 줄이 "Aside가 없습니다"나 "연결된 금고 계정이 없습니다"이면 0개다. 설정 `aside_vault_enabled`가 `false`이면 "설정에서 꺼져 있어 보지 않았습니다"이고 0개다. 건수를 모르는 저장소에 넣지 않는다.

**합계가 세는 것.** "합계"는 대화 프로필의 건수를 더한 것이다.

- 두 저장 위치에 저장된 로그인(예: vault와 Aside 금고)은 두 번 센다.
- 세지 않는 것: 건수를 모르는 저장 위치, 기본 키체인의 다른 프로그램 항목, 남은 임시 키체인 항목, 다른 프로필.
- Aside 금고의 건수는 그 금고 계정의 활성 항목 전부이고, 항목 종류는 가리지 않는다. 그래서 이 건수는 사이트 수("사이트 N곳")와 다를 수 있다.
- 항목이 20개를 넘는 저장 위치는 20개를 보이고 "외 N개"(Aside 금고는 사이트라 "외 N곳")를 붙인다. 답 전체는 Slack 메시지 하나의 한도인 39,000자 안이다. 이보다 길면 저장 위치마다 보이는 항목 수를 10개, 5개, 0개로 줄이고, 그래도 길면 끝을 자르고 "... 글이 길어 나머지를 줄였습니다."를 붙인다.

**목록이 이렇게 보이는 이유.**

- **아이디를 가린다.** 명령의 답은 Slack에 올라가 Slack 서버에 남는다(위 "왜 Slack을 거치지 않는가"). 도구의 결과는 AI 모델에게 가고 대화 기록에 남는다. 그래서 아이디는 앞 두 글자와 `***`만 보인다. 로그인할 때 에이전트는 `browser_credentials_login`을 부르고, 이 도구가 가리지 않은 아이디를 직접 넣는다. 에이전트도 이 목록도 가리지 않은 아이디가 필요 없다.
- **Aside 금고는 아이디를 보이지 않는다.** Aside는 아이디를 암호화해 둔다. 플러그인은 금고의 항목 색인 파일(`vault.encrypted.db`, 읽기 전용으로 열고 금고 폴더에 파일을 만들지 않음)에서 항목 id, 상태, 사이트 도메인만 읽는다. 금고 계정과 그 브라우저 프로필 이름을 알려고 Aside의 `accounts.json` 파일 두 개도 읽고, 금고가 연결된 Aside 앱 계정마다 `aside host profiles --json`을 한 번씩 실행한다. 이 명령은 프로필 이름과 연결 여부만 돌려주고 금고 화면을 열지 않는다. 플러그인은 Aside 금고 화면을 열지 않는다. 그 화면을 열면 Aside가 비밀번호를 브라우저 캐시에 남기기 때문이다(아래 "막지 못하는 것"). 금고를 열지도 않는다.
- **기본 키체인의 다른 프로그램 항목은 개수만 센다.** 그 항목은 이 플러그인의 항목이 아니고, 그 이름만으로도 어떤 서비스와 계정을 쓰는지 드러날 수 있기 때문이다.
- **다른 프로필은 건수만 보인다.** 프로필은 다른 사람이나 다른 일의 것일 수 있으므로, 대화는 자기 프로필의 자세한 내용만 본다. 다른 프로필의 vault 로그인 수는 그 프로필 폴더에서 따로 띄운 프로세스가 센다. 그래서 대화의 프로세스는 다른 프로필의 vault 열쇠를 읽지 않는다. 다른 프로필의 키체인 파일은 있는지만 보고, 열거나 잠겼는지 묻지 않는다. 다른 프로필의 자세한 내용은 그 프로필의 대화에서 목록을 본다.
- **잠긴 저장 위치는 열지 않는다.** 한 번 열린 저장 위치는 그것을 쓰는 모든 것에 열려 있다(위 "Bitwarden 금고 열기", "프로필 키체인과 그 비밀번호"). 목록 보기가 그런 일을 일으키면 안 된다. 잠긴 Bitwarden 금고를 세려면 잠긴 줄에 보이는 명령 `!browser-credentials bitwarden-unlock`으로 연 뒤 다시 목록을 본다. 다른 로그인 백엔드(예: 1Password)가 잠겨 있으면 명령은 보이지 않으니 에이전트에게 열어 달라고 한다.
- **키체인은 잠겨 있어도 열지 않고 센다.** macOS의 `security dump-keychain`은 잠긴 키체인에서도 확인 창 없이 항목 이름(값은 빼고)을 내준다. 그래서 목록은 이 프로필의 키체인 파일과 기본 키체인을 처음 비밀번호든 바꾼 비밀번호든 열지 않고, 잠김과 상관없이 이름과 건수를 보인다. 키체인 항목에는 사이트 주소나 로그인 아이디가 없어 이름만 보인다.

**가리는 규칙.**

- 아이디는 앞 두 글자 뒤에 `***`를 붙인다. 길이와 상관없이 별은 늘 3개다. `example-user`는 `ex***`로 보인다.
- 이메일 주소는 마지막 `@` 앞부분만 가린다. `lee.example@example.com`은 `le***@example.com`으로 보인다.
- `@`로 시작하는 아이디(`@` 앞이 비어 있음)는 이메일로 보지 않고 첫 규칙을 따른다. `@example-handle`은 `@e***`로 보인다.
- 가릴 부분이 두 글자 이하이면 글자를 하나도 보이지 않는다. `ab`는 `***`로, `ab@example.com`은 `***@example.com`으로 보인다.
- 전화번호도 같은 규칙이다. `01012345678`은 `01***`로 보인다.
- 키체인 account도 같은 규칙이다. 다만 이 플러그인의 계정 이름 `hermes-secure-input`은 그대로 보인다. 키체인 service 이름, `.env` 변수 이름, 사이트 주소는 가리지 않는다.
- 명령의 답에서는 가린 아이디, 키체인 service와 account 이름, 변수 이름을 백틱(`` ` ``)으로 감싸고, 그 안의 백틱 글자는 지운다. 감싸지 않으면 Slack이 `***`를 기울임으로 읽어 `le***@example.com`이 깨진다. 도구 설명도 에이전트에게 가린 아이디를 사용자에게 보일 때 백틱으로 감싸라고 적는다.

목록을 보면 감사 로그에 `inventory` 줄 하나가 남는다(아래 "기록").

### 저장된 로그인으로 로그인하기

에이전트는 먼저 브라우저 도구(기본 브라우저 세션)로 사이트의 로그인 화면을 연 뒤 `browser_credentials_login`을 한 번 부른다. 이 한 번의 호출로 플러그인이 저장된 아이디를 넣고, 아이디만 묻는 화면과 계정 고르기 화면을 넘기고, Hermes 본체가 비밀번호를 채우게 하고, 제출한다. 제출 뒤 화면이 일회용 코드를 묻고 로그인에 2차 인증 키가 저장돼 있으면 코드도 넣고 제출한다. 도구는 거기서 멈추고 `submitted`를 돌려준다. 로그인이 됐는지는 도구가 판정하지 않는다. 에이전트가 화면을 보고 판단하고, 제출 뒤에 뜬 안내 창(비밀번호 만료 안내, "로그인 상태 유지" 등)도 에이전트가 그 화면의 단추로 넘긴다.

- 도구의 인자는 `site`(로그인 화면의 호스트, 예: `login.example.invalid`, 또는 주소)와 `handle`(저장된 로그인의 핸들) 둘뿐이다. 둘 다 주면 `handle`이 앞선다. 선택자, 좌표, 넣을 글자는 받지 않는다.
- 도구는 Hermes 본체의 저장된 로그인 목록에서 로그인을 찾는다. 그래서 Hermes vault와 Hermes에 연결된 비밀번호 관리 앱(예: Bitwarden)의 로그인을 쓴다. Aside 금고에만 있는 로그인은 이 도구가 아니라 Aside 브라우저가 채운다.
- 비밀번호와 코드는 Hermes 본체의 `browser_vault` `fill`과 `enter_code`로만 페이지에 들어간다. 플러그인은 이 값을 읽지 않는다. 아이디는 비밀이 아니므로 플러그인이 직접 넣고, 결과와 기록에는 가린 꼴만 남긴다.
- 플러그인은 페이지의 호스트가 로그인의 저장 주소와 같을 때만 아이디를 넣는다. 페이지가 다른 호스트로 넘어가면 그 페이지에서는 아무것도 넣거나 누르지 않는다. 페이지 주소가 저장 주소가 아니고 호스트도 다르면 `origin_mismatch`로 멈춘다.
- 한 번의 호출에는 시간 상한이 있다. 설정 `login_timeout_seconds`이고, 기본 90초이며 20 이상 300 이하의 정수를 받는다. 아래 승인을 기다린 시간은 세지 않는다.
- 도구는 어느 끝에서도 페이지의 입력칸을 비우지 않는다.
- 한 번의 호출에서 비밀번호는 한 번만 채운다. 비밀번호를 채운 호출은 시간 상한이나 오류로 끝나도 `submitted`다.

결과에는 `success`(참/거짓), `outcome`, `final_url`(끝난 뒤 주소에서 쿼리, 조각, 사용자 정보를 뗀 것)과, 아래 표의 몇몇 끝에서 `human_check`, `reason`, `candidates`만 있다. 화면 글, 입력칸 값, 가리지 않은 아이디는 들어가지 않는다. `success`는 `submitted`일 때만 참이고, "값을 보냈다"는 뜻이지 "로그인됐다"는 뜻이 아니다. `submitted`가 아닌 끝은 비밀번호를 제출하지 않았다는 뜻이다. 비밀번호보다 코드 화면이 먼저 나온 사이트에서는 그 전에 코드가 제출됐을 수 있다.

| `outcome` | 뜻 | 할 일 |
|---|---|---|
| `submitted` | 비밀번호를 채워 제출했다(키가 있고 코드 화면이 나왔으면 코드도). 로그인됐다는 뜻은 아니다 | 화면을 보고 판단한다. 틀린 비밀번호 안내이면 사용자에게 알리고 되풀이해 부르지 않는다(계정이 잠길 수 있다) |
| `no_login` | 그 사이트나 핸들에 저장된 로그인이 없다 | 사이트 로그인 요청으로 받는다 |
| `ambiguous` | 그 사이트에 로그인이 여럿이다. 아무것도 넣지 않았다 | `candidates`(가린 아이디와 핸들) 가운데 하나의 핸들로 다시 부른다 |
| `origin_mismatch` | 페이지가 저장된 사이트가 아니다 | 맞는 로그인 화면을 연다 |
| `no_field` | 로그인 칸을 찾지 못했다(예: 프레임 안의 로그인 칸은 지원하지 않는다) | 아래 사이트 힌트가 도움이 될 수 있다 |
| `needs_human` | 비밀번호를 넣기 전에 사람이 해야 할 일이 나왔다. `human_check`가 까닭을 말한다: `captcha`(보안 문자), `code_without_key`(코드 칸이 나왔지만 저장된 2차 인증 키가 없음), `unknown`(그 밖. 입력칸도 계정 타일도 보안 문자도 없는 화면이 여기에 든다. 휴대폰 승인을 기다리는 화면이 그 예다). 이 도구는 `device_approval`을 내지 않는다 | 아래 "2차 인증이 나올 때". 코드는 `browser_credentials_enter_code`로, 휴대폰 승인과 보안 문자는 `browser_credentials_human_check`로 사람에게 넘긴다 |
| `refused` | 여기서는 이 로그인을 쓸 수 없다. `reason`: `scope`, `approval_denied`, `approval_timeout`, `store_disabled`, `config_error` | 아래 "저장된 로그인을 쓸 수 있는 곳과 승인", "저장 위치 제한" |
| `timeout` | 비밀번호를 넣기 전에 `login_timeout_seconds`를 넘었다 | 다시 부르거나 설정을 올린다 |

**사이트 힌트(`login_hints`).** 도구가 읽지 못하는 사이트에는 플러그인 설정으로 힌트를 줄 수 있다. 도구 인자가 아니므로 에이전트는 힌트를 정할 수 없다. 사이트 주소(`https://host[:port]`)마다 `identifier_selector`, `next_selector`, `submit_selector`(CSS 선택자, 1자에서 200자), `allow_new_password`(`true`이면 `autocomplete="new-password"` 비밀번호 칸도 쓴다)를 적는다. 0.7.0의 `success_url_pattern`은 0.8.0에서 쓰지 않는다. 설정에 남아 있어도 그 사이트의 다른 힌트는 그대로 쓰인다. 비밀번호가 들어갈 칸은 그래도 Hermes 본체가 고른다. 지어낸 예:

```bash
hermes config set plugins.entries.browser-credentials.settings.login_hints '{"https://login.example.invalid": {"identifier_selector": "#user", "submit_selector": "button[type=submit]"}}'
```

틀린 사이트 항목은 그 항목만 빠지고, Hermes 로그에 항목 번호와 칸 이름만 적힌 경고가 한 줄 남는다. 표가 아닌 값은 통째로 무시하고 경고 한 줄을 남긴다.

### 저장된 로그인을 쓴 기록

저장된 로그인을 채우려 할 때마다(성공, 거절, 실패 모두) 플러그인은 대화 프로필의 감사 로그에 `login_use` 줄 하나를 쓴다(아래 "기록"). `browser_credentials_login`, 핸들을 준 `browser_credentials_enter_code`, 에이전트가 직접 부른 `browser_vault`의 `fill`이나 `enter_code`(막혔거나, 막기를 끈 곳에서 지나간 것)가 모두 들어간다. 예약 작업도 같은 방식으로 작업 이름과 함께 남는다.

기록되지 않는 것: 저장된 결제 카드와 주소 채우기, `list`, `save_login`, `unlock`, Aside 브라우저의 자동 입력, 스크립트가 키체인이나 금고에서 직접 읽는 것, 사람이 브라우저에 직접 넣는 것. 모두 이 플러그인을 거치지 않는다.

보는 곳:

- `!browser-credentials list`의 답에서 로그인 줄 끝에 "마지막 사용 2026-12-06 16:37, 최근 30일 2회" 또는 "사용 기록 없음"이 붙는다. 제출한(`submitted`) 줄과 0.7.0이 남긴 성공(`ok`) 줄만 센다. 이미 쌓인 0.7.0 기록은 고치지 않고 그대로 읽는다. 기록 줄과 로그인은 저장 위치, 사이트, 가린 아이디로 맞추므로, 한 사이트에 가린 꼴이 같은 로그인이 둘이면 두 로그인이 같은 수를 보인다.
- 최근 30일에 거절된 시도가 있으면 맨 위에 까닭별 건수가 한 줄로 나온다. 예: "거절된 시도 2건(최근 30일): 쓸 수 없는 곳에서 1건, 직접 채우려 해서 막음 1건." 기록을 시작한 지 30일이 안 됐으면 "최근 30일 횟수는 기록을 시작한 2026-12-06부터 셉니다."가 이어진다.
- `!browser-credentials log <사이트>`는 그 호스트와 하위 도메인의 줄을 최신순으로 20건까지 보인다. 한 줄에는 시각, 결과, 시킨 곳(예약 작업 이름이나 채팅 사용자 id), 가린 아이디, 들어온 길이 있다. 그 사이트의 쓸 수 있는 곳과 승인을 바꾼 일, 세션을 지운 일도 같은 목록에 나온다. 사이트 없이 `!browser-credentials log`를 보내면 모든 사이트를 보인다. 답은 모델을 거치지 않고 대화에 바로 올라간다.

줄을 쓰지 못해도 로그인과 그 결과는 바뀌지 않는다.

### 저장된 로그인을 쓸 수 있는 곳과 승인

저장된 로그인마다 쓸 수 있는 곳(채팅 사용자, 예약 작업)을 적어 둘 수 있다. 적히지 않은 곳에서 쓰려 하면 값을 풀기 전에 거절하고 아무것도 채우지 않는다. 웹 페이지에 심긴 지시에 속은 에이전트가 관계없는 곳에 로그인하는 것을 막는 장치다.

- 쓸 수 있는 곳은 `<프로필 폴더>/secure-input/login-scopes.json`(주인만 읽고 쓰는 권한)에 둔다. 이 파일에는 값이 없고, 로그인은 저장 위치, 사이트, 아이디의 해시로 찾는다.
- 쓸 수 있는 곳을 정하지 않은 로그인은 설정 `login_scope_default`를 따른다. `open`(기본)이면 0.6.1처럼 어디서든 쓰고, `closed`면 거절한다. 그 밖의 값은 `closed`로 보고 경고 한 줄을 남긴다.
- 이 플러그인의 페이지로 Hermes vault에 새로 저장한 로그인은 그 요청을 만든 채팅 사용자를 처음 쓸 수 있는 곳으로 적는다(요청에 사용자 id가 있을 때만). 덮어쓰기는 쓸 수 있는 곳을 그대로 둔다.
- 확인은 `browser_credentials_login`, 핸들을 준 `browser_credentials_enter_code`, 막기를 끈 곳에서 에이전트가 직접 부른 `browser_vault` `fill`이나 `enter_code`에서 돈다. 거절되면 `refused`와 `reason` `scope`로 끝나고, `login_use` 줄 하나를 쓰고, 대화에 사이트만 적은 한 줄을 올린다. **대화가 없는 호출(예약 작업 등)은 Slack 알림이 없다.** 그 거절은 기록과 `!browser-credentials list`, `!browser-credentials log` 맨 위의 "거절된 시도" 줄에만 보인다.

명령(대화에 바로 답한다. 에이전트 도구에는 쓸 수 있는 곳이나 승인을 바꾸는 인자가 없다):

```text
!browser-credentials scope
!browser-credentials scope apply
!browser-credentials scope login.example.invalid allow user me
!browser-credentials scope login.example.invalid allow job example-job
!browser-credentials scope login.example.invalid deny user slack:UEXAMPLE1
!browser-credentials scope login.example.invalid clear
!browser-credentials approval login.example.invalid on
```

- `scope`는 로그인마다 쓸 수 있는 곳과 승인 필요 여부를 보이고, 정하지 않은 로그인에는 제안을 보인다. 제안은 명령을 친 사용자와, 기록상 그 로그인을 쓴 예약 작업이다. 거절된 시도는 제안에 넣지 않는다. `scope apply`는 보인 제안을 한 번에 확정한다.
- `allow`와 `deny`는 사용자(`me`, 또는 `<플랫폼>:<사용자 id>`)나 예약 작업(이름)을 더하고 뺀다. `clear`는 정하지 않은 상태로 되돌린다. 한 사이트에 로그인이 여럿이면 `--login <번호>`를 붙인다. 번호가 없으면 번호 붙은 후보를 보이고 아무것도 바꾸지 않는다.
- **설정 `owners`**는 무엇을 바꾸는 명령(`scope apply`, `allow`, `deny`, `clear`, `approval`)과 `logout`을 쓸 수 있는 사람을 정한다. `"<플랫폼>:<사용자 id>"` 목록으로 적는다. 예: `hermes config set plugins.entries.browser-credentials.settings.owners '["slack:UEXAMPLE1"]'`. 없으면 이 프로필과 대화하는 누구나 쓴다. 값이 틀리면(목록이 아님, 빈 목록, 꼴이 틀린 항목) 아무도 바꾸거나 지우거나 승인할 수 없고, 명령은 설정이 틀렸다고 답한다. 보기만 하는 명령(`scope`, `list`, `log`)은 누구나 쓴다.

**승인.** `!browser-credentials approval <사이트> on`으로 로그인을 승인 필요로 둔다. 그 로그인을 대화에서 쓰기 전에 Hermes가 그 대화에 "저장된 로그인 사용 승인: `<호스트>` 아이디 `<가린 아이디>`" 승인 버튼을 띄운다.

- 버튼은 180초 기다린다. 그 안에 답이 없으면 `approval_timeout`, 거절하면 `approval_denied`다. 한 번의 승인은 그 한 번의 호출에만 쓰이고, 다음 로그인은 다시 묻는다.
- `owners`가 있으면 그 턴을 시킨 사람이 `owners`에 있을 때만 묻는다. 없으면 묻지 않고 `approval_denied`로 거절한다.
- 예약 작업에는 묻지 않는다. 그 로그인의 쓸 수 있는 곳에 적힌 작업은 승인 없이 지나가고, 그 밖의 작업은 거절된다.
- **승인 버튼을 누를 수 있는 사람**: 그 대화에 들어온 누구나, 그리고 그 턴을 시킨 사용자와 Hermes 관리자다. 누가 눌렀는지는 플러그인이 아니라 Hermes 본체가 본체 설정 `approvals.approvers`(기본 `["*"]`, 대화의 모든 사람)로 확인한다. 한 사람만 누르게 하려면 `approvals.approvers`를 그 사람으로 좁힌다. 이 설정은 이 플러그인만이 아니라 Hermes 본체의 모든 승인에 걸린다.

### 남은 세션과 지우기

로그인한 뒤 그 사이트의 세션은 브라우저 쿠키에 남는다. `!browser-credentials list`에는 "남은 세션" 덩어리가 붙는다.

- 로그인이 저장된 사이트마다 Aside 브라우저 프로필별 쿠키 수와 가장 늦은 만료. 쿠키 값은 읽지 않는다.
- 설정 `session_files`에 적은 쿠키 파일(스크립트가 저장한 파일)의 파일 이름과 저장 시각.
- Hermes 본체 브라우저가 고정 프로필 폴더(본체 설정 `browser.user_data_dir`)를 쓰면 "쿠키가 보관됩니다" 한 줄.
- 목록은 Aside의 쿠키 파일을 읽으므로, 브라우저가 방금 받은 쿠키는 Aside가 그 파일에 쓴 뒤에야 보인다. 측정에서는 3초에서 25.7초까지 걸렸다.

`!browser-credentials logout <사이트> [--confirm]`은 그 사이트의 세션을 지운다. 명령으로만 쓰고, 세션을 지우는 에이전트 도구는 없다.

- 모든 Aside 브라우저 프로필에서 그 사이트의 쿠키를 지우고 프로필별로 지운 수를 답한다. 저장된 로그인은 지우지 않는다. 그 사이트에 저장된 로그인이 남아 있으면 답 끝에 저장소별 개수가 한 줄로 나온다.
- 쿠키의 호스트가 사이트의 호스트나 그 하위 도메인이면 맞고, 사이트 상위 도메인의 도메인 쿠키(점으로 시작)도 맞는다. 그래서 `logout app.example.com`은 `.example.com` 쿠키도 지우고, 답은 `example.com`과 그 개수를 적고 같은 도메인의 다른 사이트도 다시 로그인해야 할 수 있다고 알린다. 아래 미리 보기에도 같은 줄이 나온다.
- **한계**: 다른 도메인의 로그인 제공자(통합 로그인)로 로그인하는 사이트는 제공자 쪽 쿠키가 남아 비밀번호 없이 다시 로그인될 수 있다. 제공자 사이트도 따로 `logout`한다.
- `session_files`에 그 사이트의 쿠키 파일이 있으면 `--confirm` 없는 `logout`은 아무것도 지우지 않고, 지울 것과 그 파일을 쓰는 예약 작업을 보여 준다. `--confirm`을 붙이면 쿠키를 지우고 그 파일을 휴지통(`~/.Trash`)으로 옮긴다. 같은 이름의 파일은 덮어쓰지 않는다. 그 파일을 쓰는 작업은 다시 로그인할 때까지 멈춘다.
- 설정 `aside_cookie_logout`을 `false`로 두면 Aside 쿠키를 지우지 않는다(목록은 그대로 센다).
- `owners`가 있으면 그 사용자만 `logout`을 쓴다. 파일 이름과 작업 이름을 보이므로 `--confirm` 없는 미리 보기도 같다. 다른 사람은 "이 명령으로 지우는 일은 설정 owners 에 적힌 사용자만 할 수 있습니다. 아무것도 지우지 않았습니다."를 받는다.
- 다른 Aside 작업이 금고 화면 잠금을 30초 넘게 잡고 있으면 아무것도 지우지 않고 다시 부르라고 답한다.

지어낸 `session_files` 예. `path`는 절대 경로이고(`~` 허용), `jobs`는 빼도 된다:

```bash
hermes config set plugins.entries.browser-credentials.settings.session_files '[{"id": "example-cookies", "path": "~/example-job/cookies.json", "site": "app.example.invalid", "jobs": ["example-job"]}]'
```

틀린 항목은 그 항목만 빠지고 번호와 칸 이름만 적힌 경고가 한 줄 남는다. 같은 `id`가 다시 나오면 뒤의 항목을 뺀다.

### 저장 위치 제한(`enabled_stores`)

설정 `enabled_stores`는 한 프로필에서 이 플러그인과 Hermes 본체의 로그인 도구가 쓸 저장 위치를 좁힌다. 저장 위치 이름의 목록을 받는다: `hermes_vault`, `aside_vault`, `env`, `keychain`과 Hermes에 연결한 비밀번호 관리 앱 이름(예: `bitwarden`, `onepassword`). Hermes 본체가 자기 금고를 부르는 이름 `local`은 받지 않으니 `hermes_vault`로 적는다. 설정이 없으면 지금처럼 모든 저장 위치를 쓴다. 요청마다 다시 읽으므로 게이트웨이를 다시 시작하지 않는다.

예: 로그인을 Aside 금고에만 두는 팀.

```bash
hermes config set plugins.entries.browser-credentials.settings.enabled_stores '["aside_vault"]'
```

- 사이트 로그인 요청에는 Aside 금고 줄 하나만 켜진 채 고정돼 나온다. 이 컴퓨터에서 Aside 금고를 쓸 수 없으면 요청을 만들지 않는다. Hermes vault에 대신 저장하지 않는다.
- API 키와 키체인 비밀번호 요청은 링크를 만들지 않고, 그 종류가 이 프로필에서 꺼져 있다고 답한다.
- `!browser-credentials list`에는 Aside 금고 줄만 있고 다른 프로필의 건수도 없다.
- 목록 밖 저장 위치를 지정한 요청은 링크를 만들기 전에 거절한다.
- 설정 `aside_vault_enabled: false`는 `enabled_stores`에 있어도 Aside 금고를 끈다.

**이 설정에 오타가 나면 그 프로필에서 저장된 로그인을 쓰는 일(예약 작업 포함)이 설정을 고칠 때까지 멈추고, 막는 답이 고칠 설정 이름을 말한다.** 틀린 값(목록이 아님, 빈 목록, 모르는 이름)은 모든 저장 위치로 돌아가지 않는다. 모든 요청, 목록, 금고 열기, 코드 도구가 "설정 오류"와 설정 이름 `enabled_stores`를 답하고, Hermes 본체 `browser_vault`의 `list`, `fill`, `save_login`, `enter_code`도 막힌다. 좁히려고 넣은 설정이 틀렸을 때 모두 허용하면 좁히려던 뜻과 반대가 되기 때문이다.

**`hermes_vault`가 설정에 없으면 비밀번호 관리 앱이 남아 있어도 본체 `browser_vault`의 `list`, `fill`, `save_login`, `enter_code`가 막히고, 남은 저장 위치의 로그인은 `browser_credentials_login`과 `browser_credentials_enter_code`로 쓴다.** 플러그인은 본체가 그 호출에 어느 저장 위치를 쓸지 가를 수 없으므로 막는다. 이 막기는 `intercept_core_*` 설정과 상관없이 돈다. `browser_credentials_login`과 `browser_credentials_enter_code`는 로그인의 저장 위치를 먼저 보고, 목록 밖 저장 위치의 로그인은 `refused`/`store_disabled`(설정이 틀리면 `config_error`)로 거절한다.

### 2차 인증이 나올 때

로그인 도중 사이트가 사람의 확인을 요구하면 에이전트는 멈추지 않고 사람에게 넘긴다. 아래 표의 어느 도구를 부르든 사용자는 같은 대화에서 그 화면의 캡처를 먼저 본다(평문 비밀번호가 보이는 화면은 빼고. 아래 목록).

| 화면 | 에이전트가 부르는 도구 | 사용자가 보는 것 | 그 뒤 |
|---|---|---|---|
| 일회용 코드 칸(저장된 2차 인증 키가 없음) | `browser_credentials_enter_code` | 화면 캡처 메시지 "코드를 요구하는 화면입니다."와 그 아래 코드 입력 링크. 링크 메시지의 버튼 바로 앞에 "바로 위 화면 캡처를 보고 코드를 입력하세요."가 있다 | 사용자가 링크 페이지에 코드를 넣으면 Hermes가 코드 칸에 넣는다 |
| 휴대폰 승인(앱 알림, 번호 누르기, 패스키) | `browser_credentials_human_check`, `check` `device_approval` | 화면 캡처와 에이전트가 쓴 한 줄 질문 | 에이전트가 화면이 넘어가기를 10초 간격으로 2분까지 본다. 넘어가지 않으면 채팅으로 승인했는지 묻는다 |
| 보안 문자(캡차), 그 밖에 사람만 할 수 있는 일 | `browser_credentials_human_check`, `check` `captcha` 또는 `other` | 화면 캡처와 에이전트가 쓴 한 줄 질문 | 사용자가 채팅에 답을 쓰면 에이전트가 그 글자를 화면에 넣는다 |

- 코드 링크 앞의 캡처는 `browser_credentials_enter_code`를 거칠 때만 찍힌다. Hermes 본체의 `browser_vault` `enter_code`는 캡처를 찍지 않고, 이 플러그인이 기본으로 막는다(위 "Hermes 본체의 입력 방식 가로채기").
- 코드 칸에 구조 표시가 없을 때(`autocomplete`, `inputmode`, `pattern`, 코드 칸다운 이름이 없고 "인증번호" 같은 이름표 글만 있는 칸) Hermes 본체는 그 칸을 찾지 못한다. 이때 `browser_credentials_enter_code`는 화면에서 비어 있는 글 입력칸(전화번호 칸과 이메일 칸은 빼고)을 문서 순서대로 세고, 칸마다 빨간 테두리와 번호(1, 2, ...)를 붙인다. 이름표 글은 읽지 않는다.
  - 빈 칸이 하나면 그 칸에 코드 칸 표시를 붙이고 Hermes에게 다시 맡긴다. 사용자가 보는 캡처에는 그 칸에 번호 1이 붙어 있다. 결과의 `code_field`는 `only_empty_field`다.
  - 빈 칸이 여럿이면 `error_type` `pick_code_field`와 칸 수(`fields`)를 돌려준다. 번호를 붙인 화면의 캡처도 `capture_file`에 저장한다(`status` `look`. 가려진 비밀번호 칸은 찍혀도 된다). 에이전트가 그 이미지를 직접 보고 코드 칸의 번호를 고른다. 비밀번호가 그대로 보여 캡처를 남길 수 없거나 이미지로도 판단이 안 될 때만 `browser_credentials_human_check`(`check` `other`)로 사용자에게 번호만 묻는다. 그 번호를 `field`에 넣어 다시 부르면 그 칸에 코드가 들어간다(`code_field` `picked`).
  - 빈 칸이 없으면 `no_code_field`와 함께, 휴대폰 승인이나 패스키를 기다리는 화면이면 `browser_credentials_human_check`(`check` `device_approval`)로, 그 밖이면 `check` `other`로 사용자에게 넘기라는 안내를 돌려준다. 로그인을 멈추라고 하지 않는다.
- 비밀번호 칸이라는 표시(`autocomplete="current-password"`나 `"new-password"`, 또는 `data-bc-secret`)가 있는 입력칸이 가려지지 않은 채 값을 담고 보이면 캡처하지 않는다. 그때 질문이나 링크는 캡처 없이 간다. 표시가 없는 평문 칸과 화면에 글로 적힌 비밀번호는 알아보지 못하므로 캡처된다. 가려진 비밀번호 칸(점으로 보이는 칸)이 있는 화면은 캡처한다.
- Slack이 아닌 대화(CLI, Desktop)에서는 플러그인이 그림을 올리지 못한다. 에이전트가 캡처 파일을 답글에 붙인다.
- 보안 문자의 답은 비밀이 아니어서 채팅으로 받는다. 일회용 코드는 채팅으로 받지 않고 링크 페이지로만 받는다.

**번들 스킬.** 플러그인에는 스킬 다섯 개가 들어 있다. 스킬은 에이전트가 어느 순간에 어느 도구를 고르고 결과 낱말마다 무엇을 할지 적은 안내문이다. 다섯 스킬은 플러그인이 켜져 있는 동안 에이전트의 스킬 목록에 보이고, `~/.hermes/skills/`에 복사되지는 않는다.

| 스킬 | 다루는 일 |
|---|---|
| `browser-credentials:human-check` | 저장된 로그인으로 로그인하고, 2차 인증 화면을 사람에게 넘기는 일 |
| `browser-credentials:saved-credentials` | 무엇이 저장돼 있는지와 누가 저장된 로그인을 썼는지 값 없이 답하는 일 |
| `browser-credentials:credential-save` | 새 자격증명을 받을 때 저장 위치(Bitwarden 포함)와 덮어쓰기를 정하는 일 |
| `browser-credentials:vault-open-lock` | 키체인, Bitwarden, Aside 금고를 열고, 사용자가 요청할 때 잠그는 일 |
| `browser-credentials:secrets-in-commands` | 저장된 값을 터미널 명령에 넘기는 일. 값이 출력되는 명령은 실행 전에 막힌다 |

## 링크의 수명

- 링크는 만든 뒤 여는 시한 안에 열어야 한다. 여는 시한은 기본 60초다.
- 링크는 한 번만 열린다. 불러온 페이지가 Hermes 컴퓨터에 첫 요청을 보낸 때 연 것으로 친다. 앱이 링크 미리 보기를 만들려고 주소만 가져가는 것은 링크를 쓴 것으로 치지 않는다. 이미 열린 링크를 다시 열면 "이미 열린 링크입니다" 화면이 나온다.
- 연 뒤 제출 시한 안에 값을 보내야 한다. 제출 시한은 기본 5분이다. 제출 시한은 처음 연 때부터 세고, 저장 중에도 흐른다. 페이지의 남은 시간 시계는 마지막 60초 동안 빨간색이 된다(제출 시한이 120초보다 짧으면 시한의 마지막 절반 동안). 제출 시한이 지났을 때 저장 중이 아니면 페이지가 입력한 값을 지우고 "제출 시간이 지났습니다"로 바뀐다.
- 보내기를 누르면 페이지에 "저장 중입니다. 이 창을 닫지 마세요."가 나온다. 저장 중에는 제출 시한이 지나도, "요청 거절"을 눌러도 저장이 멈추지 않는다. 플러그인은 저장을 끝까지 하고 결과를 Slack 메시지와 에이전트에 알린다. 저장에 성공하면, 그사이 제출 시한이 지났어도 페이지와 Slack 메시지와 에이전트에 저장했다고 알린다.
- 저장 자체에도 시한이 있다. 시한은 켠 저장 위치마다 `.env` 10초, vault 30초, Aside 금고 120초, Bitwarden 90초, Mac 키체인 20초를 더한 시간이다. 두 저장 위치를 모두 켠 API 키(`.env`와 Mac 키체인)는 30초, vault와 Aside 금고와 Bitwarden을 모두 켠 사이트 로그인은 240초라 저장 시한은 길어야 240초다. 그 안에 끝나지 않으면 플러그인이 저장을 멈춘다.
- 값 보내기가 실패하면 다시 보낼 수 있다. 실패가 5번이 되면 요청이 끝난다.
- 실패로 세는 것은 Hermes 컴퓨터가 보낸 내용을 받았지만 풀지 못했거나 저장하지 못한 경우다. 받은 내용의 형식이 맞지 않을 때, 암호를 풀지 못했을 때, 켠 저장 위치에 하나도 저장하지 못했을 때, 가려진 값으로 보일 때가 여기에 든다. 이 경우에는 페이지에서 다시 보낼 수 있다.
- 쓰기 전 점검에서 쓸 수 없는 저장 위치가 있어 아무 데도 쓰지 않은 경우는 실패로 세지 않는다.
- 연결이 끊겨 Hermes 컴퓨터에 닿지 못한 시도는 실패로 세지 않는다. 이때 페이지에는 "Hermes 구동중인 장비에 연결하지 못했습니다. 연결을 확인하고 다시 보내세요."가 나온다.
- 사이트가 비밀번호나 코드가 틀렸다고 하는 것도 실패로 세지 않는다. 플러그인은 값이 맞는지 사이트에 확인하지 않는다.
- 한 컴퓨터에서 동시에 열려 있을 수 있는 요청은 모든 프로필을 합쳐 3개까지다.
- 요청이 끝나면(저장, 일부만 저장, 전달, 만료, 취소, 실패) 입력 페이지를 띄운 서버가 꺼진다. 주소도 Tailscale Serve에서 지워진다. 그 주소는 다시 열리지 않는다.
- 놓쳤거나 틀린 값을 넣었으면 에이전트에게 다시 요청하라고 하거나 명령을 다시 보낸다. 매번 새 링크가 만들어진다.

### 시간 제한 바꾸기

두 시한은 플러그인 설정이다.

| 설정 | 뜻 | 기본값 | 받는 값 |
|---|---|---|---|
| `open_timeout_seconds` | 링크를 만든 뒤 열어야 하는 시간(초) | 60 | 15에서 600 사이의 정수 |
| `submit_timeout_seconds` | 연 뒤 값을 보내야 하는 시간(초) | 300 | 60에서 3600 사이의 정수 |

```bash
hermes config set plugins.entries.browser-credentials.settings.open_timeout_seconds 90
hermes config set plugins.entries.browser-credentials.settings.submit_timeout_seconds 600
```

- 바꾼 값은 다음 요청부터 쓰인다. 게이트웨이를 다시 시작할 필요가 없다. 이미 만든 링크는 만들 때의 값을 끝까지 쓴다.
- 플러그인은 요청이 나온 대화의 프로필에서 이 설정을 읽는다(위 "다른 프로필에서도 쓰기"와 같은 규칙). 다른 프로필이면 `hermes -p <프로필> config set ...`으로 쓴다.
- 기본값으로 돌아가려면 설정을 지운다. 예: `hermes config unset plugins.entries.browser-credentials.settings.open_timeout_seconds`.
- 범위 안의 정수가 아닌 값(예: `5`, `90.0`, 설정 파일에 따옴표를 붙여 글자로 적은 `"90"`)은 쓰지 않는다. 그 설정만 기본값으로 돌아가고 다른 설정은 영향을 받지 않는다. Hermes 로그에는 `browser-credentials: setting open_timeout_seconds is not an integer from 15 to 600 (got 5); using 60` 같은 경고가 한 줄 남는다. Hermes는 경고를 홈 폴더의 `logs` 폴더에 있는 `agent.log`와 `errors.log`에 쓴다(기본 구성에서는 `~/.hermes/logs/`).
- Slack 메시지, 에이전트 결과, 입력 페이지는 요청마다 그 요청의 시한을 보인다. 한국어 글은 60초까지는 "N초", 분으로 나누어떨어지면 "N분", 그 밖에는 "M분 S초"로 쓴다. 90초는 "1분 30초"다.
- 에이전트가 기다리는 시간은 여는 시한 + 제출 시한 + 10초 + 그 종류가 가질 수 있는 가장 긴 저장 시한이다. 그 종류가 쓸 수 있는 저장 위치를 모두 켰을 때의 저장 시한이고, 실제로 어느 저장 위치를 골랐든 같다. API 키와 Aside 금고 줄과 Bitwarden 줄이 없는 사이트 로그인이 30초, Aside 금고 줄이 있는 사이트 로그인이 150초, Bitwarden 줄이 있는 사이트 로그인이 120초, 두 줄이 모두 있는 사이트 로그인이 240초, 키체인 비밀번호와 키체인 비밀번호 바꾸기, 키체인 잠금 해제가 20초, 일회용 코드와 Bitwarden 잠금 해제, Aside 잠금 해제가 0초다.

**Hermes의 도구 호출 시한.** Hermes는 시한보다 오래 도는 도구 호출을 끊는다. 시한은 설정 `timeouts.tools.sequential_call`이고, 그 설정이 없으면 `timeouts.tools.concurrent_batch`, 둘 다 없으면 420초다. 기본 시간 제한에서 가장 긴 대기는 400초라 그 안에 든다. Aside 금고 줄이나 Bitwarden 줄이 있는 사이트 로그인은 대기가 520초, 490초, 610초라 420초 시한보다 길다. 그래도 기본 설정에서는 아래에 적은 780초 때문에 Hermes가 그 호출을 끊지 않고, 플러그인도 경고를 남기지 않는다. 시간 제한을 늘리면 대기가 Hermes가 호출을 끊는 때보다 길어질 수 있다.

- Hermes는 사람을 기다린 시간을 이 시한에 세지 않고, 플러그인이 기다린 시간도 `approvals.timeout` + 60초까지는 사람을 기다린 시간으로 본다(`approvals.timeout`은 Hermes가 사람의 승인을 기다리는 시간을 정하는 Hermes 본체 설정이고, 기본 300초다). 그래서 Hermes가 호출을 끊는 때는 도구 호출 시한 + `approvals.timeout` + 60초이고, 기본 설정에서는 420 + (300 + 60) = 780초다.
- 에이전트 요청의 대기가 이 합보다 길면 플러그인은 Hermes 로그에 경고를 한 줄 남긴다: `browser-credentials: the wait for this request (<대기> s) is longer than the time Hermes cuts a tool call off (<합> s: tool call deadline <시한> s + approvals.timeout + 60 s); raise timeouts.tools.sequential_call or lower the plugin's timeouts`. 플러그인은 자기 시한을 줄이지 않는다.
- 플러그인이 `approvals.timeout`을 읽지 못하면(Hermes 본체를 불러올 수 없을 때) 대기를 도구 호출 시한하고만 비교하고, 길면 예전 경고 `browser-credentials: the wait for this request (<대기> s) is longer than Hermes's tool call deadline (<시한> s); raise timeouts.tools.sequential_call or lower the plugin's timeouts`를 남긴다. 이 경고는 실제로는 끊기지 않는 요청에도 날 수 있다.
- Hermes가 도구 호출을 끊으면 플러그인은 약 1초 안에 요청을 취소하고, 링크는 더 열리지 않는다. 에이전트는 결과 대신 시한 초과 오류를 받는다.
- 긴 시한을 쓰려면 같은 프로필에서 도구 호출 시한도 함께 올린다. 예: `hermes config set timeouts.tools.sequential_call 900`.
- `!browser-credentials` 명령으로 띄운 요청은 도구 호출이 아니라서 이 시한이 걸리지 않고 경고도 남지 않는다.

## 0.8.x에서 0.9.0으로 올리기

0.9.0은 플러그인 이름을 `secure-input`에서 `browser-credentials`로 바꾼다. 열기 도구 두 개는 `browser_credentials_unlock` 하나로 합쳐졌고, 도구 `browser_credentials_lock`과 `browser_credentials_human_check`가 새로 생겼다. 바뀐 이름은 아래와 같다. 새로 생긴 기능은 Bitwarden에 로그인 저장하기(위 "Bitwarden에 로그인 저장하기"), 잠그기(위 "키체인과 Bitwarden 잠그기"), 2차 인증 넘기기(위 "2차 인증이 나올 때"), 저장된 값 읽기 막기(아래 "저장된 값을 에이전트가 읽지 못하게 막기")다.

| 대상 | 0.8.x | 0.9.0 |
|---|---|---|
| 플러그인 이름(`plugin.yaml`의 `name`) | `secure-input` | `browser-credentials` |
| 판 | 0.8.0 | 0.9.0 |
| 파이썬 패키지 폴더 | `secure_input/` | `browser_credentials/` |
| 도구(0.8.x 7개, 0.9.0 8개) | `secure_input_check`, `secure_input_request`, `secure_input_enter_code`, `secure_input_inventory`, `secure_input_login` | `browser_credentials_check`, `browser_credentials_request`, `browser_credentials_enter_code`, `browser_credentials_inventory`, `browser_credentials_login` |
| 열기 도구(둘이 하나로 합쳐짐) | `secure_input_keychain_unlock`, `secure_input_vault_unlock` | `browser_credentials_unlock`(`target`: `keychain`, `bitwarden`, `aside`) |
| 새 도구 | 없음 | `browser_credentials_lock`, `browser_credentials_human_check` |
| 도구 묶음(툴셋) | `secure_input` | `browser_credentials` |
| 명령(Slack과 CLI) | `secure-input` | `browser-credentials` |
| 번들 스킬(0.8.x 2개, 0.9.0 5개) | `secure-input:human-check`, `secure-input:saved-credentials` | `browser-credentials:human-check`, `browser-credentials:saved-credentials`, 새 스킬 `browser-credentials:credential-save`, `browser-credentials:vault-open-lock`, `browser-credentials:secrets-in-commands` |
| 설정 | `plugins.entries.secure-input.settings` | `plugins.entries.browser-credentials.settings` |
| 환경 변수 | `SECURE_INPUT_*` | `BROWSER_CREDENTIALS_*` |
| UI 패키지(`ui/package.json`) | `hermes-secure-input-ui` | `hermes-browser-credentials-ui` |
| GitHub 저장소와 내려받은 폴더 | `hermes-secure-input`, `~/hermes-secure-input` | `hermes-browser-credentials`, `~/hermes-browser-credentials` |

순서는 아래와 같다. 다른 프로필이면 `hermes` 바로 뒤에 `-p <프로필>`을 붙이고 그 프로필의 플러그인 폴더를 쓴다.

1. 옛 폴더가 아직 있을 때 옛 이름을 끈다. 폴더가 없어지면 Hermes가 그 이름의 플러그인을 찾지 못한다.

   ```bash
   hermes plugins disable secure-input
   ```

2. 설치 때 만든 심볼릭 링크 `~/.hermes/plugins/secure-input`을 지우고, 내려받은 폴더에서 새 판을 받고, 폴더 이름을 바꾸고, 새 이름의 링크를 만든다.

   ```bash
   rm ~/.hermes/plugins/secure-input
   git -C ~/hermes-secure-input pull
   mv ~/hermes-secure-input ~/hermes-browser-credentials
   ln -s ~/hermes-browser-credentials ~/.hermes/plugins/browser-credentials
   ```

3. `plugins.enabled`에 새 이름을 넣는다.

   ```bash
   hermes plugins enable browser-credentials
   ```

4. 설정을 새 키로 옮기고 옛 항목을 지운다. 첫 명령이 옛 `settings` 전체를 한 번에 옮긴다.

   ```bash
   hermes config set plugins.entries.browser-credentials.settings "$(hermes config get plugins.entries.secure-input.settings --json --raw)"
   hermes config get plugins.entries.browser-credentials.settings --json --raw
   hermes config unset plugins.entries.secure-input
   ```

   설정을 옮기지 않아도 된다. `plugins.entries.browser-credentials` 항목이 없는 동안에는 플러그인이 `plugins.entries.secure-input.settings`를 읽는다. 다만 `browser-credentials` 항목이 생기면 설정이 하나뿐이어도 그 항목만 읽고 옛 항목은 전혀 읽지 않는다. 두 항목의 값을 섞지 않는다. 그래서 옮길 때는 위 명령으로 한 번에 옮긴다.

5. 환경 변수: `BROWSER_CREDENTIALS_<이름>`이 있으면 그것을 쓰고, 없으면 옛 `SECURE_INPUT_<이름>`을 그대로 읽는다. 프로필 `.env`의 줄 이름은 편할 때 바꾼다.

6. 예약 작업: 도구 묶음 목록(`enabled_toolsets`)을 정해 두고 거기에 `secure_input`을 적은 작업은 이 플러그인의 도구를 더 받지 못한다. 아래 읽기 전용 명령으로 그런 작업이 있는지 본다(0이면 없음). 있으면 Hermes에게 그 작업의 `enabled_toolsets`에서 `secure_input`을 `browser_credentials`로 바꿔 달라고 한다.

   ```bash
   grep -c '"secure_input"' ~/.hermes/cron/jobs.json
   ```

7. 게이트웨이를 다시 시작한다(`hermes gateway restart`). 위 "설치하고 켜기"처럼 `hermes plugins doctor browser-credentials`와 `hermes tools list --platform slack`(`browser_credentials`가 enabled)으로 확인한다.

옛 명령 `!secure-input`(CLI에서는 `/secure-input`)은 없어졌다. `!browser-credentials`를 쓴다. 옛 도구 이름, 옛 도구 묶음 이름, 옛 스킬 이름도 별칭으로 남기지 않는다. 그 이름을 적은 프롬프트, 스킬, 스크립트는 고쳐야 한다.

### 바꾸지 않은 이름

아래 이름은 이미 디스크에 있는 데이터나 다른 프로그램이 쓰는 이름이라 0.9.0에서도 그대로 둔다.

| 이름 | 그대로 두는 까닭 |
|---|---|
| 키체인 account `hermes-secure-input` | 저장된 키체인 항목이 이 이름을 쓰고, 다른 프로그램이 `-a hermes-secure-input`으로 값을 읽는다. |
| 키체인 service 앞머리 `hermes-secure-input.<이름>` | 저장된 키체인 항목의 이름이다. 다른 프로그램이 `-s hermes-secure-input.<이름>`으로 값을 읽는다. |
| 임시 키체인 항목 앞머리 `hermes-secure-input.tmp.` | 앞선 판이 남긴 임시 항목을 이 앞머리로 찾는다(아래 "남은 임시 키체인 항목"). |
| 시험 항목 앞머리 `hermes-secure-input-test-` | 이 플러그인의 시험과 실측이 가짜 항목을 이 앞머리로 찾아 지운다. |
| 프로필 키체인 파일 `hermes-<프로필>.keychain-db` | 저장된 항목이 든 파일이다. 파일 이름에 플러그인 이름이 들어 있지 않다. |
| 상태 폴더 `<프로필 폴더>/secure-input/`(`keychain-state.json`, `login-scopes.json`, `active/`, `login.lock`)와 `~/.hermes/secure-input/`(`placements.json`, `aside.lock`) | 키체인 비밀번호 상태, 로그인마다 쓸 수 있는 곳, 저장된 곳 기록이 여기 있다. |
| 사용 기록 `<프로필 폴더>/logs/secure-input.jsonl` | 저장된 로그인을 쓴 지난 기록이 여기 있고, 목록과 `log` 명령이 이 파일을 보인다. |
| 범위 키 소금 `hermes-secure-input/login-scope/v1` | `login-scopes.json`의 키가 이 글로 만든 해시다. 바꾸면 정해 둔 쓸 수 있는 곳을 모두 잃는다. |
| 임시 폴더와 파일 앞머리 `secure-input-preinput-`, `secure-input-native-leases-` | 임시 폴더 아래 잠깐 생기는 파일이다. 플러그인이 디스크에 쓰는 다른 이름과 함께 그대로 둔다. |

## 0.7.0에서 0.8.0으로 올리기

아래 0.7.0 올리기와 같이 내려받은 폴더를 새로 받고 게이트웨이를 다시 시작한다. `browser_credentials_login`의 결과 낱말이 바뀌었다.

- **`ok`와 `rejected`가 없어졌다. 비밀번호를 보낸 호출은 `submitted`로 끝난다.** `submitted`는 값을 보냈다는 뜻이고 로그인됐다는 뜻이 아니다. 에이전트가 화면을 보고 판단한다. 그 뒤 할 일은 번들 스킬 `browser-credentials:human-check`에 있다.
- **도구가 페이지의 비밀번호 칸과 코드 칸을 더는 비우지 않는다.** 어느 끝에서도 그렇다(아래 "막지 못하는 것").
- **사이트 힌트 `success_url_pattern`을 더는 쓰지 않는다.** 이 칸이 남은 사이트 항목도 다른 힌트는 그대로 쓰인다. 칸은 지워도 된다.
- 옮길 것은 없다. 사용 기록의 0.7.0 줄은 그대로 남고, 목록은 새 `submitted` 줄과 예전 `ok` 줄을 함께 센다.

## 0.6.x에서 0.7.0으로 올리기

내려받은 폴더를 새로 받은 뒤(`git -C ~/hermes-browser-credentials pull`) 게이트웨이를 다시 시작한다(`hermes gateway restart`). 그래야 새 도구 `browser_credentials_login`과 새 명령이 보인다. 달라지는 것은 이렇다.

- **에이전트가 저장된 로그인을 `browser_vault fill`로 직접 채우는 호출은 기본으로 막힌다.** 에이전트는 대신 `browser_credentials_login`을 부른다. 결제 카드와 주소는 그대로 `browser_vault fill`로 채운다. 막기를 끄려면 `hermes config set plugins.entries.browser-credentials.settings.intercept_core_fill false`를 실행한다. 그때도 로그인마다 쓸 수 있는 곳은 그대로 적용된다(위 "Hermes 본체의 입력 방식 가로채기").
- **Aside 금고 줄이 켜진 채로 시작하는 로그인 요청은 링크를 만들기 전에 금고 잠금을 확인한다.** 그만큼 링크가 늦게 뜨고, 열린 금고 계정이 없으면 링크를 만들지 않는다(위 "Aside 금고에 로그인 저장하기"의 "링크를 만들기 전의 잠금 확인").
- **입력 페이지에서 고칠 수 없는 저장 위치 실패는 이제 요청을 바로 끝낸다.** 0.6.x까지는 요청이 열린 채로 남았고, 페이지가 원인을 고친 뒤 다시 보내라고 했다. 이제 페이지는 "저장하지 못했습니다"를 보이고, 원인을 고친 뒤 새 링크를 요청한다. 페이지가 열려 있는 동안의 실패한 제출은 이제 Slack 링크 메시지에 사유와 남은 시도 횟수로 보인다.
- `!browser-credentials login`도 에이전트의 요청처럼 Aside 금고 줄을 낸다.
- 옮길 것은 없다. 기본값 `login_scope_default: open`에서는 쓸 수 있는 곳을 정하지 않은 로그인을 지금처럼 어디서든 쓴다. 아래 새 설정은 모두 선택이다.

### 0.7.0에서 새로 생긴 설정

모든 설정은 대화 프로필의 `plugins.entries.browser-credentials.settings.<이름>`에 두고, 부를 때마다 다시 읽으므로 게이트웨이를 다시 시작하지 않는다. 링크를 만들기 전의 Aside 잠금 확인과 링크 메시지의 실패한 제출 줄에는 설정이 없다.

| 설정 | 기본값 | 틀린 값일 때 |
|---|---|---|
| `intercept_core_fill` | 켜짐 | `false`가 아니면 모두 켜짐으로 본다(경고 없음) |
| `login_timeout_seconds` | 90(20 이상 300 이하의 정수) | 90을 쓰고 Hermes 로그에 경고 한 줄 |
| `login_hints` | 없음 | 틀린 사이트 항목만 빼고 번호와 칸 이름만 적은 경고 한 줄. 표가 아니면 통째로 무시하고 경고 한 줄 |
| `login_scope_default` | `open`(`open` 또는 `closed`) | `closed`로 보고 경고 한 줄 |
| `owners` | 없음: 이 프로필과 대화하는 누구나 | 아무도 쓸 수 있는 곳과 승인을 바꾸거나, 승인하거나, `logout`할 수 없다. 명령은 설정이 틀렸다고 답한다 |
| `session_files` | 없음 | 틀린 항목만 빼고 번호와 칸 이름만 적은 경고 한 줄. 같은 `id`가 다시 나오면 뒤의 항목을 뺀다 |
| `enabled_stores` | 없음: 모든 저장 위치 | 닫힌다. 모든 요청, 목록, 금고 열기, 코드 도구가 거절하며 `enabled_stores`를 말하고, 본체 `browser_vault`의 `list`, `fill`, `save_login`, `enter_code`도 막힌다 |
| `aside_cookie_logout` | 켜짐 | `false`가 아니면 모두 켜짐으로 본다(경고 없음) |

## 보안: 값이 지나가는 길

값이 지나가는 길과 구간마다 누가 값을 볼 수 없는지는 아래와 같다.

| 구간 | 보호 | 이 구간에서 값을 볼 수 없는 쪽 |
|---|---|---|
| 입력 기기의 브라우저 안 | 보내기 전에 브라우저가 값을 암호화한다. 열쇠는 요청마다 새로 만든다. 방식은 브라우저 표준 WebCrypto의 ECDH 키 교환과 AES-GCM 암호화다. | 입력 기기를 떠난 뒤 입력 페이지 서버가 풀기 전까지 요청을 볼 수 있는 모든 쪽 |
| 입력 기기에서 Hermes 컴퓨터까지 | Tailscale이 기기 사이의 연결을 암호화한다([What is Tailscale?](https://tailscale.com/docs/concepts/what-is-tailscale)). 그 안에서 Tailscale Serve의 HTTPS가 한 번 더 암호화한다. | 같은 와이파이나 인터넷 구간에 있는 사람 |
| Hermes 컴퓨터 안, Tailscale Serve에서 입력 페이지 서버까지 | HTTPS가 풀린 뒤에도 요청 본문에는 브라우저가 암호화한 값만 있다. | Tailscale Serve, 그리고 이 구간의 요청을 기록하는 프로그램 |
| 입력 페이지 서버 | 서버가 메모리에서 값을 풀어 바로 저장한다. 값은 로그에 쓰지 않는다. | 감사 로그를 읽는 사람 |
| 저장 | 사용자가 켠 저장 위치(`.env`, vault, Aside 금고, Bitwarden, Mac 키체인)에 들어간다. 일회용 코드는 로그인 화면에 입력되고 버려진다. Bitwarden 마스터 비밀번호와 Aside 비밀번호는 금고를 여는 데 한 번 쓰이고 저장되지 않는다. | 저장된 값을 누가 읽을 수 있는지는 아래 "막지 못하는 것"에 적었다. |

Slack으로 가는 것과 가지 않는 것은 이렇다.

- 가는 것: 링크 주소, 목적 문구, 종류, 이름표, 저장할 프로필, 저장 위치, 변수 이름이나 사이트 주소나 키체인 항목 이름(service), 에이전트가 적은 이유, 결과 상태. 이 플러그인 전용 항목이면 키체인 계정 이름(고정값 `hermes-secure-input`)도 간다. 허용 목록 항목이면 그 항목의 `id`, `label`, `used_by`도 간다. Aside 금고에 저장하면 그 금고의 8자 식별자와 브라우저 프로필 이름도 간다. `!browser-credentials list`의 답도 간다. 그 답에는 대화 프로필의 사이트, 가린 아이디, 변수 이름, 키체인 항목 이름과 다른 프로필의 건수가 있다(아래 "저장된 자격증명 목록 보기").
- 가지 않는 것: 값(API 키, 비밀번호, 인증 앱 설정 키, 일회용 코드, Bitwarden 마스터 비밀번호, Aside 비밀번호)과 가리지 않은 로그인 아이디, 허용 목록 항목의 가리지 않은 키체인 계정 이름(account), Aside 금고 계정의 이메일 주소. 목록은 아이디와 허용 목록 항목의 계정 이름을 가려서만 보여 준다(`le***@example.com`). 허용 목록 항목의 가리지 않은 계정 이름은 입력 페이지와 이 컴퓨터의 감사 로그에만 나온다.

AI 모델이 보는 것과 보지 않는 것은 이렇다.

- 이 플러그인이 모델에게 주는 것: 결과 상태, 요청 번호, 종류, 이름표, 저장한 프로필, 저장 위치마다의 결과, 변수 이름이나 사이트 주소나 키체인 항목 이름(service), vault 항목 핸들, 안내 문장. vault 항목 핸들은 저장된 로그인 항목을 가리키는 이름표다. 이 플러그인 전용 항목이면 키체인 계정 이름(고정값 `hermes-secure-input`)도 준다. 허용 목록 항목이면 그 항목의 `id`와 `label`을 준다(도구 설명에는 `used_by`도 있다). Aside 금고에 관해서는 금고 계정마다 8자 식별자, 브라우저 프로필 이름, 동기화가 켜져 있는지, 그 사이트의 항목 수를 주고, 잠금 해제 뒤에는 키체인 값과 링크 가운데 무엇으로 열었는지(`via`)를 준다. 도구 `browser_credentials_inventory`는 목록 명령의 답에 든 사실을 자료로 주고, 로그인마다 아이디 종류와 저장한 시각을 더 준다(아래 "저장된 자격증명 목록 보기"). 도구 `browser_credentials_login`은 `success`, `outcome`, 쿼리를 뗀 끝난 뒤 주소만 주고, 결과에 따라 `human_check`, `reason`, `candidates`(핸들과 가린 아이디)를 더 준다.
- 이 플러그인이 모델에게 주지 않는 것: 값, 가리지 않은 로그인 아이디(목록은 가려서만 준다), 링크 주소, 허용 목록 항목의 가리지 않은 키체인 계정 이름(account. 목록은 가려서만 준다), Bitwarden 세션 토큰, Aside 금고 계정의 이메일 주소와 실제 id.
- 다만 Hermes 본체는 저장된 로그인 목록을 보여 줄 때 로그인 아이디를 함께 보여 준다. 그래서 에이전트는 vault에 저장된 로그인 아이디를 볼 수 있다. 비밀번호와 인증 앱 설정 키는 그 목록에 나오지 않는다.
- 저장된 로그인으로 로그인 화면을 채울 때도 비밀번호는 Hermes가 화면에 직접 넣는다. 그 비밀번호는 모델에게 보이지 않는다.

플러그인은 기본으로 링크를 Tailscale Serve로 연다. 그래서 입력 페이지에 닿을 수 있는 기기는 tailnet 접근 규칙이 Hermes 컴퓨터의 플러그인 포트(설정 `https_port`, 기본 10000번)로 연결하도록 허용한 기기뿐이다.
tailnet에 접근 규칙을 두었다면 그 규칙도 Serve에 똑같이 적용된다([Tailscale Serve 문서](https://tailscale.com/docs/features/tailscale-serve)).
페이지가 인터넷에 공개되는 것은 설정 `use_funnel`로 Tailscale Funnel을 켰을 때뿐이다(아래 "tailnet 밖에서 링크 열기(Tailscale Funnel)").
링크 주소에는 요청마다 새로 만든, 추측할 수 없는 무작위 문자열이 들어 있다. 주소의 경로가 그 문자열로 시작하지 않으면 서버가 404 응답과 "찾을 수 없습니다."로 답한다.
플러그인은 플러그인 포트에 자기 요청의 주소(경로) 하나만 Tailscale Serve에 더하고 지운다. 다른 포트와 다른 경로는 건드리지 않는다. 예외 하나는 아래 Funnel 절에 있다.

### 링크의 포트(`https_port`)

| 설정 | 뜻 | 기본값 | 받는 값 |
|---|---|---|---|
| `https_port` | 링크를 여는 Tailscale HTTPS 포트 | 10000 | 1부터 65535까지의 정수 |

**0.5.x에서 올릴 때:** 0.6.0부터 기본 포트가 443에서 10000으로 바뀌었다. 그래서 링크 주소는 `https://<이름>:10000/<무작위 문자열>/` 꼴이다. 예전처럼 443번을 쓰려면 플러그인 설정에 `https_port: 443`을 넣는다(`hermes config set plugins.entries.browser-credentials.settings.https_port 443`). tailnet 접근 규칙(ACL)이 Hermes 컴퓨터의 443번만 허용하면 새 포트도 허용해야 한다(아래 "링크를 열 수 있는 기기").

- 기본값이 10000인 까닭: Tailscale Funnel이 열 수 있는 포트는 443, 8443, 10000번뿐이고, 443번과 8443번은 다른 서비스가 이미 쓰는 일이 많다. 10000번이면 `use_funnel`을 켜도 포트를 바꿀 필요가 없다.
- 바꾼 값은 다음 요청부터 쓰이고 다시 시작할 필요가 없다. 이미 만든 링크는 만들 때의 포트를 그대로 쓰고, 요청이 끝나면 그 포트에서 주소가 지워진다.
- 1부터 65535까지의 정수가 아니면 쓰지 않는다. 플러그인은 10000번을 쓰고, Hermes 로그에 설정 이름이 든 경고를 한 줄 남긴다.
- 443번이면 링크 주소에 포트가 붙지 않는다(`https://<이름>/<무작위 문자열>/`). 다른 포트면 주소에 포트가 붙는다.
- 플러그인은 주소를 더하기 전에 `tailscale serve status --json`을 한 번 읽는다. 자리를 만들려고 Tailscale 설정을 바꾸지 않는다. 읽지 못하면 요청을 만들지 않는다.
  - 그 포트에 이 플러그인이 만들지 않은 Serve 경로만 있고 Funnel이 꺼져 있으면, Serve 요청은 자기 경로만 옆에 더해 함께 쓴다. Funnel 요청은 `funnel_port_in_use`로 거절한다(아래 Funnel 절).
  - 그 포트에 이 플러그인이 켜지 않은 Tailscale Funnel이 켜져 있으면 `port_funnel_on`으로 거절한다. `tailscale serve`로 경로를 더하면 그 Funnel이 꺼져, 그 포트를 쓰던 서비스가 인터넷에서 끊기기 때문이다.
  - 그 포트를 Tailscale Serve의 TCP 전달(HTTPS가 아님)이 쓰고 있으면 `port_in_use`로 거절한다.
  - 이 거절들에서 에이전트와 명령은 포트 번호가 든 "입력 페이지를 띄우지 못했습니다(사유 …)"를 받는다. `https_port`로 다른 포트를 고른다.

### 링크를 열 수 있는 기기

입력 페이지 서버는 어떤 Tailscale 계정이 접속했는지 확인하지 않는다. Serve(기본)로 연 링크라면, 입력 페이지에 연결할 수 있는 기기는 tailnet 접근 규칙이 Hermes 컴퓨터의 플러그인 포트(`https_port`, 기본 10000번)로 연결하도록 허용한 기기다. 링크 주소는 요청이 나온 대화에만 올라간다.

- **나 혼자 쓰는 tailnet**: 내 기기만 연결할 수 있다.
- **여러 사람이 쓰는 회사나 팀 tailnet**: 같은 tailnet의 다른 사용자 기기도 링크 주소를 알면 여는 시한 안에 열 수 있다. 좁히려면 tailnet 접근 규칙(ACL)을 쓴다.
- **다른 tailnet에서 공유받은 기기**: Tailscale은 공유받은 기기를 기본으로 격리하므로, 그런 기기는 Hermes 컴퓨터로 연결을 시작할 수 없다([Share your machines with other users](https://tailscale.com/kb/1084/sharing): "A shared machine can receive incoming connections (from the other user's tailnet) but cannot start connections.").
- **다른 tailnet의 사용자에게 공유해 준 Hermes 컴퓨터**: 그 사용자가 공유를 받아들이면, 이 tailnet의 접근 규칙이 허용하는 만큼 Hermes 컴퓨터에 연결할 수 있다([Share your machines with other users](https://tailscale.com/kb/1084/sharing): "When a user accepts a share, the user can make outbound requests to the shared machine, which will adhere to any access control policies defined in the tailnet that owns the shared machine.").

아래는 [Tailscale ACL 문서](https://tailscale.com/docs/features/access-control/acls)의 문법으로 쓴 tailnet 정책 파일의 예다. 사용자 `someone@example.com`만 Hermes 컴퓨터(`hosts`에 `hermes-computer`로 적음)의 10000번 포트(`https_port` 기본값)로 연결하게 한다. `100.100.123.123` 자리에는 Hermes 컴퓨터의 Tailscale IP 주소를 넣는다.

```json
{
  "acls": [
    {"action": "accept", "src": ["someone@example.com"], "dst": ["hermes-computer:10000"]}
  ],
  "hosts": {"hermes-computer": "100.100.123.123"}
}
```

- ACL 규칙은 허용만 한다. 허용하지 않은 연결은 막힌다. 그래서 이런 규칙은 더 넓게 허용하는 다른 규칙이 없을 때만 범위를 좁힌다. 새 tailnet의 기본 정책은 모든 기기가 서로 연결하도록 허용하므로, 그 기본 전체 허용 규칙을 먼저 지우거나 좁힌다([ACL policy examples](https://tailscale.com/docs/reference/examples/acls)).
- 이 플러그인의 예전 판은 접속마다 Tailscale 계정을 확인했고, 설정 `allowed_tailscale_logins`와 `allow_no_identity_header`를 썼다. 두 설정은 없어졌다. 설정 파일에 남아 있어도 경고 없이 무시되고, `hermes config unset plugins.entries.browser-credentials.settings.allowed_tailscale_logins`로 지울 수 있다.

### tailnet 밖에서 링크 열기(Tailscale Funnel)

Funnel은 값을 입력할 기기를 tailnet에 넣을 수 없을 때만 쓴다. 넣을 수 있으면 기본값인 Serve를 그대로 쓴다.

- `hermes config set plugins.entries.browser-credentials.settings.use_funnel true`로 켠다(기본값 `false`). 다음 요청부터 쓰이고 다시 시작할 필요가 없다.
- Hermes 컴퓨터에 `funnel` 권한이 있어야 한다. 관리 화면의 Access controls 페이지에서 Funnel 항목을 펼치고 "Add Funnel to policy"를 고른다([Tailscale Funnel 문서](https://tailscale.com/kb/1223/funnel)). MagicDNS와 HTTPS 인증서는 Serve와 똑같이 필요하다.
- 권한이 없으면 요청을 만들지 않는다. 에이전트와 명령은 "입력 페이지를 띄우지 못했습니다(사유 funnel_not_allowed)…"를 받는다. 플러그인은 Serve로 바꿔 열지 않는다.
- **Funnel로 연 링크는 주소를 아는 누구나 인터넷에서 열 수 있다.** 그때도 남는 보호 장치는 이렇다. 주소에 추측할 수 없는 무작위 경로가 들어 있고, 링크는 한 번만 열리고, 여는 시한과 제출 시한이 있고, 브라우저가 보내기 전에 값을 암호화한다.
- Funnel 중계 서버는 내용을 보지 못한다. Tailscale 문서: "Funnel relay servers do not decrypt the traffic between public devices and your device." HTTPS 연결은 Serve와 같이 Hermes 컴퓨터의 Tailscale이 끝낸다.
- Funnel로 연 요청의 Slack 메시지에는 "이 링크는 인터넷에서 열립니다(Tailscale Funnel)." 줄이 붙는다.
- Funnel은 tailnet 정책이 이 기기에 Funnel로 열도록 허용한 포트에서만 쓸 수 있다. Funnel은 보통 443, 8443, 10000번만 열 수 있다. `https_port`가 이 기기의 Funnel 포트 목록에 없으면 `funnel_not_allowed`로 거절하고, 안내에 그 포트 번호가 나온다.
- Funnel은 경로 하나가 아니라 포트 전체를 연다. 그래서 같은 포트에서 Funnel 요청과 Serve 요청은 함께 열리지 않는다. 그 포트에 방식이 다른 요청이 열려 있으면 `funnel_mode_conflict`로 거절한다. Hermes 컴퓨터의 플러그인 포트에 이 플러그인이 만들지 않은 Serve 경로가 있으면, 그 경로도 함께 공개되므로 Funnel 요청을 `funnel_port_in_use`로 거절한다. 다른 포트(예: 8443번)의 Funnel은 건드리지 않는다.
- 한 포트의 마지막 Funnel 요청이 끝나 경로가 지워지면 Tailscale이 그 포트의 Funnel을 스스로 끈다. 요청 도중 누가 그 포트에 다른 Serve 경로를 더했으면 Funnel이 켜진 채 남는다. 이때 플러그인은 Hermes 로그에 경고를 한 줄 남기고 에이전트에게 알리며, 끄지는 않는다.
- 플러그인 포트에 이 플러그인이 켜지 않은 Funnel이 켜져 있으면(예: 다른 서비스에 쓰는 Funnel), Funnel을 쓰지 않는 요청을 `port_funnel_on`으로 거절한다. `tailscale serve` 명령이 그 Funnel을 끄기 때문이다. 아무것도 바꾸지 않는다. `https_port`로 다른 포트를 고른다.
- 처음 Funnel을 쓰는 tailnet은 공개 DNS 기록이 나타나기까지 최대 10분이 걸릴 수 있다(Tailscale 문서). 여는 시한보다 길 수 있으므로 처음에는 `open_timeout_seconds`를 늘린다.
- Funnel은 Tailscale에서 베타이고 대역폭 제한이 있다.

### 저장된 값을 에이전트가 읽지 못하게 막기

에이전트는 Hermes의 터미널 도구와 파일 도구로 저장된 값을 읽어 볼 수 있다. 그 값은 도구 결과로 AI 모델에 간다. 0.9.0은 이것을 두 겹으로 줄인다.

- 막기: 플러그인이 도구 호출을 실행 전에 보고, 저장된 값이 도구 결과로 나올 호출을 막는다. 막힌 호출은 실행되지 않고, 에이전트는 `browser-credentials:`로 시작하는 안내와 막은 까닭 낱말 하나(`printed`, `var_printed`, `to_file`, `path`, `always`, `unparsed`)를 받는다.
- 가리기: 플러그인이 아는 값이 도구 결과에 같은 글자로 나오면 `«redacted:browser-credentials»`로 바꾼다. 플러그인이 아는 값은 통과시킨 명령 안의 키체인 읽기의 값, 통과시킨 명령 안의 `bw get password <id>`의 값(Hermes가 Bitwarden 금고를 열어 둔 동안), `.env`에서 이름에 `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `PASSWD`, `CREDENTIAL`이 든 줄의 8자 이상 값이다. 플러그인은 이 값들을 Hermes 프로세스의 메모리에만 두고 파일에 쓰지 않는다(본체 터미널 도구가 따로 쓰는 셸 상태 파일은 아래 "막지 못하는 것").

막는 호출은 이렇다.

- 값이 그대로 출력되는 명령: `security find-generic-password ... -w`(`-g`도), `security dump-keychain -d`(`-r`도. `-rd`, `-da`처럼 다른 옵션과 묶어 써도 같다), `bw get password <id>`, `bw get item <id> | jq ...`, `bw list items`, `bw export`, `bw serve`.
- 값을 담은 변수를 출력하는 명령: `PW=$(security find-generic-password ... -w); echo "$PW"`. 값을 담은 변수를 다른 변수에 옮겨 출력하는 꼴(`Y=$PW; echo "$Y"`)도 막는다.
- 같은 명령 안에서 값을 다른 꼴로 바꿔 내는 명령: `security find-generic-password ... -w | base64`, `| rev`. 읽기 뒤의 파이프 단계는 마지막 단계만이 아니라 모두 본다. 그래서 `| rev | col`처럼 출력 프로그램이 중간에 있어도 막는다.
- 읽기 뒤의 파이프 단계가 무슨 프로그램인지 명령 글로 알 수 없는 명령: 묶음(`| (cat)`, `| { read v; ...; }`), 복합 명령(`| if ...; fi`, `| while ...; done`), 앞말 뒤에 둔 프로그램(`| nice rev`, `| env -i /usr/bin/rev`), 변수로 쓴 프로그램 이름(`| $R`). 이런 명령은 `unparsed`로 막는다.
- 값을 파일로 쓰는 명령: `security find-generic-password ... -w > /tmp/out.txt`. 읽기 뒤의 단계가 `tee`나 표준 오류(`>&2`)로 보내는 꼴도 막는다. 값을 변수에 담는 `$( )` 안에서도 그렇다: `X=$(security find-generic-password ... -w | tee /tmp/out.txt)`.
- 보호 경로를 출력, 검색, 복사하는 명령과 `read_file`, `search_files`, `patch` 호출: `~/.hermes/.env`나 `~/.hermes/vault/vault.key`를 `cat`으로 출력하는 명령, Bitwarden CLI 데이터 폴더의 파일 복사. 보호 경로는 프로필마다와 Hermes 홈의 `.env`, `auth.json`, `vault/`, Bitwarden CLI 데이터 폴더, Aside 금고 데이터 폴더, `~/Library/Keychains/`다.
  - 경로는 대소문자를 가리지 않고 견준다. Mac의 기본 디스크에서는 `~/.hermes/VAULT/VAULT.KEY`도 같은 파일이기 때문이다. `$'...'` 따옴표 안의 글(`$'\x75'`는 `u`)은 풀어서 보고, `[[:alpha:]]` 같은 글자 묶음은 아무 한 글자로 본다.
  - 보호 폴더에서 `find`가 파일마다 프로그램을 돌리는 꼴(`-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`)을 막는다. 보호 폴더를 가리키는 `git`은 내용을 내지 않는 하위 명령 `status`, `rev-parse`, `ls-files`만 통과한다.
- 플러그인이 풀어 보지 못하는 꼴(`bash -c '...'`, 여기 문서, `eval`, `xargs`) 안에 위의 읽기 꼴이나 보호 경로가 든 명령. 보호 경로는 어떻게 써도 같다: `~/`, `~<사용자>/`, `$HOME`, `${HOME}`, 환경 변수(`$HERMES_HOME`), 대소문자, `.`과 `..`, 글자 묶음과 `*`. 그 꼴 안에서 보호 경로의 윗 폴더(`~/.hermes`처럼)를 쓰고 보호 파일을 상대 경로로 쓴 명령(`~/.hermes`로 `cd`한 뒤 `.env`를 이름만으로 출력하는 꼴)과, 터미널 도구의 `workdir`가 그런 윗 폴더일 때 상대 경로로 쓴 명령도 막는다.
- Aside 금고 확장의 주소가 든 `aside`, `browser_exec`, `browser_cdp` 호출.

통과하는 호출은 이렇다. 값이 도구 결과로 나오지 않기 때문이다.

```bash
NAME=$(security find-generic-password -s <항목> -a <계정> -w); other-command "$NAME"
security find-generic-password -s <항목> -w | docker login --username <사용자> --password-stdin example.invalid
export API_KEY="$(security find-generic-password -s <항목> -w)" && ./run-job.sh
security find-generic-password -s <항목> -w >/dev/null && echo present
ls -la ~/.hermes/vault
grep -c '^NAME=' ~/.hermes/.env
```

- 두 겹은 설정 두 개로 켜고 끈다. `intercept_stored_value_reads`는 막기를, `redact_stored_values`는 가리기를 켠다. 둘 다 기본은 켜짐이고 `false`일 때만 끈다. 예: `hermes config set plugins.entries.browser-credentials.settings.redact_stored_values false`.
- 막기는 `pre_tool_call` 훅이, 가리기는 `transform_terminal_output`과 `transform_tool_result` 훅이 한다. 플러그인의 훅은 이 셋과 `post_tool_call`을 더해 네 개다.
- 무엇이 통과하는지는 아래 "막지 못하는 것"에, 새로 막히는 평범한 명령은 아래 "문제 해결"의 "평범한 명령이 `browser-credentials:`로 막혔다"에 있다.

## 막지 못하는 것

값이 도구 결과로 나오는 명령은 막고, 플러그인이 아는 값은 가린다(위 "저장된 값을 에이전트가 읽지 못하게 막기"). 아래는 막지 못한다.

- 같은 macOS 사용자로 도는 다른 프로그램은 키체인, `.env`, 열린 금고를 읽을 수 있다. 이 플러그인은 Hermes 에이전트의 도구 호출만 본다.
- 에이전트가 파일로 써 둔 스크립트가 값을 읽어 출력하면 막지 못한다. 플러그인은 명령 글만 보고 스크립트 파일의 내용은 보지 않는다. 그 값을 플러그인이 이미 알 때만 가려진다.
- 값을 바꾼 꼴(base64, 글자 뒤집기, 한 글자씩 나누기, 16진수)로 출력하면 가리지 못한다. 가리기는 같은 글자만 찾는다. 터미널 명령 한 줄 안에서 값을 곧바로 `base64`나 `rev`로 보내는 꼴은 막지만, 한 호출에서 값을 변수에 담고 다음 호출에서 `echo "$PW" | base64`나 `echo "$PW" | rev`로 바꿔 내는 꼴은 막지 못한다.
- 길이 5 이하인 값은 가리지 않는다. 길이 6자와 7자인 값은 앞뒤 글자가 영문자, 숫자, `_`가 아닐 때만 가린다. 그래서 이런 값이 낱말 안에 붙어 있으면(`abc<값>def`) 가려지지 않는다. 8자 이상인 값은 어디에 있든 가린다.
- 위 "통과하는 호출"의 `export API_KEY="$(security find-generic-password ... -w)" && ./run-job.sh` 꼴을 쓰면, Hermes 본체의 터미널 도구가 그 셸에서 내보낸 변수를 셸 상태 파일(`$TMPDIR/hermes-snap-*.sh`, 권한 0600)에 써 둔다. 그래서 그 값은 그 파일에 평문으로 남는다. 이 파일은 본체가 다음 터미널 호출에 셸 상태를 이어 주려고 쓰고, 플러그인이 쓰는 파일이 아니다.
- 플러그인이 값을 모르는 저장 위치의 값은 가리지 못한다: Aside 금고의 값, Hermes가 Bitwarden 금고를 열어 두지 않았을 때의 Bitwarden 값, 인자에 변수가 든 키체인 읽기의 값, 게이트웨이가 다시 뜬 뒤 아직 다시 읽히지 않은 값.
- 가리기 훅이 시간을 넘기거나 오류를 내면 Hermes는 가리지 않은 결과를 그대로 넘긴다. 다른 플러그인이 같은 훅(`transform_tool_result`)에서 먼저 글을 돌려주면 이 플러그인의 가리기는 쓰이지 않는다.
- Aside 자체 에이전트(`aside "<부탁하는 글>"`)에게 금고의 값을 읽어 달라고 하는 것은 막지 못한다. 글로 된 부탁이라 판정할 수 없다.
- 가려진 비밀번호 칸이 보이는 화면 캡처는 일부러 막지 않는다.
- 플러그인은 실행하기 전의 명령 글만 보고 판정한다. 그래서 아래 세 가지 원리의 꼴은 통과하고, 값이 그대로 또는 바뀐 꼴로 도구 결과에 나온다.
  1. 읽기 낱말이나 경로를 실행할 때 만드는 꼴. 예: `W=-w; security find-generic-password -s <항목> $W`, `C=find-generic; D=-password; security $C$D -s <항목> -w`, `G=get; bw $G password <id>`, `cat $(echo $HERMES_HOME/va)ult/vault.key`, `printf`로 이어 붙인 읽기 명령을 `eval`이나 `security -i`에 넘기는 꼴(`printf 'find-generic-%s -s <항목> -w\n' password | security -i`), `python3 -c`나 `execute_code`의 코드 안에서 글을 이어 붙여 만든 경로나 명령.
  2. 보호 폴더의 윗 폴더에서 시작해 훑는 꼴. 예: `find ~/.hermes -name vault.key -exec cat {} \;`, `tar -cf - -C ~/.hermes vault | tar -xOf -`, Bitwarden CLI 데이터 폴더의 윗 폴더에서 시작한 `grep -r`과 `search_files`. 보호 경로를 표준 입력으로 받아 스스로 여는 프로그램(`echo <보호 경로> | cpio -o`)도 같다.
  3. 변수에 담은 값을 바꿔서 출력하는 꼴. 출력 프로그램이 아닌 프로그램이나 파일을 한 번 거친 뒤 바꾸면 판정이 값을 따라가지 못한다. 예: `X=$(security find-generic-password ... -w); basename "$X" | rev`, `export X=...; printenv X | base64`, `source ~/.hermes/.env; echo "$<이름>" | rev`, `security find-generic-password ... -w | cp /dev/stdin <파일>; xxd -p <파일>`.
- 위 꼴까지 완전히 막으려면 그 프로필에서 터미널 도구와 코드 실행 도구를 빼거나, Hermes를 저장 위치의 주인과 다른 macOS 사용자로 돌린다. 명령 글을 더 넓게 막아도 실행하면서 만드는 명령은 막을 수 없다.
- 앞선 호출에서 `cd`로 보호 폴더에 들어간 뒤 다음 호출에서 상대 경로로 보호 파일을 읽는 꼴(상대 경로 `.env`를 `cat`으로 읽기)은 통과한다. `.env`의 값 가운데 위 가리기 규칙에 드는 값은 그래도 가려진다.
- `find <보호 폴더> | while read f; do cat "$f"; done`은 통과한다.
- 구조 단서가 없는 인증 코드 칸(이름표 글만 있고 `autocomplete`나 이름이 코드 칸임을 말하지 않는 칸)은 `browser_credentials_login`에게는 아이디 칸으로 읽힌다. 그 화면에서 `browser_credentials_login`을 다시 부르면 아이디가 코드 칸에 들어가 제출될 수 있다. 그 화면에서는 `browser_credentials_enter_code`를 부른다(위 "2차 인증이 나올 때").

- 입력 페이지에 연결할 수 있는 기기(위 "링크를 열 수 있는 기기"), Funnel이면 인터넷의 누구든, 링크 주소를 알면 여는 시한 안에 먼저 열 수 있다. 먼저 연 사람은 이미 저장된 값을 볼 수 없지만, 자기가 정한 값을 넣어 저장시킬 수 있다. 이때 본인이 링크를 열면 "이미 열린 링크입니다"가 나온다. 본인이 연 적이 없는데 이 화면이 나오면, 새 링크를 요청해 값을 다시 넣는다.
- Hermes 컴퓨터 안에서 도는 프로그램은 Tailscale Serve를 거치지 않고 입력 페이지 서버에 직접 닿을 수 있다.
- 링크 버튼은 그 Slack 대화에 있는 모든 사람에게 보인다.
- `!browser-credentials list`의 답도 그 Slack 대화에 있는 모든 사람에게 보인다. 그 답에는 로그인이 저장된 사이트, 아이디마다 앞 두 글자, 대화 프로필의 `.env` 변수 이름과 키체인 항목 이름이 있다. 이것이 보여도 되는 대화에서만 이 명령을 보낸다.
- 에이전트가 한 턴을 도는 중에 보낸 `!browser-credentials list`는 게이트웨이 설정이 `steer`이면 명령으로 처리되지 않고 그 글자 그대로 에이전트에게 전달될 수 있다. 이때도 에이전트가 목록을 얻는 길은 같은 가림 규칙의 도구 `browser_credentials_inventory`뿐이다. 쉬는 대화에서 보낸 명령은 모델을 거치지 않는다.
- Aside 앱이 꺼져 있으면 목록은 Aside 금고 색인을 바뀌지 않는 파일로 보고 연다(SQLite `immutable`). 그래야 금고 폴더에 빈 곁 파일을 만들지 않는다. 플러그인이 곁 파일이 없음을 확인한 직후, 읽기 전에 앱이 켜져 색인에 쓰면 그 조회는 방금 쓴 항목을 빼고 세거나 "확인하지 못했습니다"가 될 수 있다. 다시 조회하면 맞는 건수가 나온다.
- Hermes가 도는 컴퓨터 자체가 침해되면 보호되지 않는다. 그 컴퓨터가 값을 풀어서 저장하기 때문이다.
- 저장된 `.env`는 평문 파일이다. 플러그인은 소유자만 읽고 쓸 수 있는 권한으로 파일을 쓴다. 하지만 그 컴퓨터의 같은 사용자 계정으로 도는 프로그램은 값을 읽을 수 있다.
- vault는 저장한 항목 전체(사이트 주소, 로그인 아이디, 비밀번호, 인증 앱 설정 키)를 파일 하나로 암호화한다. 그 파일을 푸는 열쇠는 기본 설정에서 같은 폴더의 `vault.key` 파일에 있다. 그래서 이 컴퓨터의 같은 사용자 계정으로 도는 프로그램은 그 열쇠로 vault를 풀어 읽을 수 있다.
- 키체인 파일이 열려 있는 동안에는 같은 macOS 사용자로 도는 프로그램이 `security find-generic-password ... -w <키체인 파일>`로 그 항목을 묻지 않고 읽는다. Hermes의 터미널 도구가 이 명령을 그대로 돌리면 플러그인이 막지만, 값을 변수에 담아 다른 프로그램에 넘기는 꼴은 통과한다. 잠긴 파일은 이렇게 읽히지 않는다. 기본 키체인의 허용 목록 항목도 그 키체인이 열려 있는 동안 같은 방법으로 읽힌다.
- 키체인은 Hermes 프로필을 구분하지 못한다. 모든 프로필이 같은 macOS 사용자로 돌기 때문이다. 프로필 A의 키체인 파일이 열려 있는 동안에는 프로필 B도 그 파일을 읽을 수 있다. 항목마다 읽을 수 있는 프로그램을 정하는 키체인의 목록도 소용이 없다. 모든 프로필이 같은 프로그램이기 때문이다. 비밀번호를 바꾼 뒤에는 플러그인이 파일을 스스로 열지 않으므로, 한 번 잠긴 파일은 사용자가 직접 열 때까지 잠긴 채 있다.
- 잠긴 키체인도 항목 이름(service와 account)은 감추지 않는다. 같은 macOS 사용자로 도는 프로그램은 `security dump-keychain <키체인 파일>`로 잠긴 키체인의 항목 이름을 읽을 수 있다. 값은 읽지 못한다. 저장된 자격증명 목록 보기도 이 방법으로 키체인을 열지 않고 센다.
- Hermes 컴퓨터 한 대를 여러 사람이 쓰면, 다른 사람이 쓰는 프로필에는 터미널 도구와 코드 실행 도구를 주지 않는다. 그러면 그 프로필은 플러그인의 도구로만 키체인에 닿고, 플러그인은 요청한 프로필의 키체인 파일만 연다. 사람마다 완전히 나누려면 사람마다 macOS 사용자 계정을 따로 둔다.
- 터미널 도구를 쓸 수 있는 에이전트는 `security` 명령으로 키체인 항목의 값을 변수에 담아 쓰고, 항목을 덮어쓸 수 있다. 같은 에이전트는 설정 파일의 `keychain_items`도 스스로 고칠 수 있다. 허용 목록이 막는 것은 에이전트가 이 플러그인의 도구에 다른 항목의 이름을 넘기는 경우뿐이다. 예를 들어 웹 페이지의 글에 속아 엉뚱한 이름을 넘기는 경우다.
- 기존 키체인 항목에 저장하면 그 항목의 예전 값은 되돌릴 수 없다. 플러그인은 예전 값을 따로 보관하지 않는다.
- `browser_credentials_login`은 `autocomplete="one-time-code"`가 없는 일회용 코드 칸에, Hermes에게 코드 입력을 맡기기 전에 그 표시를 붙여 Hermes가 그 칸을 알아보게 한다. 코드 칸으로 보는 것은 전화번호 칸이 아닌 글 입력칸 가운데 다음 넷 중 하나에 드는 칸이다: `inputmode="numeric"`이고 길이 제한이 4자에서 8자인 칸, `pattern`이 숫자만 받는 칸, 한 글자짜리 칸이 같은 부모 아래 4개 이상 있는 칸, `name`이나 `id`에 `otp`, `totp`, `mfa`, `2fa`, `passcode`, `verification` 낱말이 든 칸. 이름표의 글은 보지 않으므로, 한국어 이름표만 붙은 칸도 이 조건에 들면 표시가 붙는다. 이것은 플러그인의 시험 페이지에서만 확인했고 실제 사이트에서는 확인하지 않았다. 이 조건에 들지 않는 칸(한국어 라벨만 붙은 칸, 예: 네이버의 "일회용 번호" 칸)은 Hermes가 코드 칸으로 인식하지 못한다. 그때 에이전트는 `browser_credentials_enter_code`를 부르고, 그 도구가 화면의 빈 입력칸에 번호를 붙여 코드 칸을 정한다(위 "2차 인증이 나올 때"). 에이전트는 코드를 채팅으로 묻지 않고, 로그인을 멈추지 않는다. 이 플러그인의 로그인 요청 도구 설명에는, 일회용 번호로 로그인하는 방식이나 QR 방식이 따로 있는 사이트에서는 아이디와 비밀번호 방식을 쓰라는 문장이 늘 들어 있다. 플러그인이 로그인 화면을 보고 판단하는 것은 아니다.
- `browser_credentials_login`은 어느 끝에서도 페이지의 입력칸을 비우지 않는다. 제출 뒤에도 같은 페이지에 머무는 사이트(틀린 비밀번호, 비밀번호 만료 안내 창, 보안 문자)에서는 에이전트가 브라우저 도구로 그 화면을 읽고 다루는 동안 비밀번호가 페이지의 비밀번호 칸에 남아 있다. 그 페이지의 스크립트는 여느 로그인 때처럼 그 칸을 읽을 수 있다. 도구 자신은 그 값을 읽어 오지 않고 돌려주지도 않는다. 값이 칸에 남아 있는 동안에는 에이전트의 브라우저 도구도 그 칸을 읽을 수 있다. Hermes 본체와 이 플러그인은 도구 결과에 값이 저장된 글자 그대로 들어 있을 때만 가린다. 그래서 그 칸의 값을 글자 순서를 뒤집어 읽는 스크립트를 브라우저 도구로 돌리면 값이 뒤집힌 채 돌아온다. 이것은 본체가 막아 주는 것이 아니라 이 플러그인의 한계다.
- Bitwarden 금고가 열려 있는 동안, 곧 금고를 연 때와 Hermes가 마지막으로 그 금고에서 읽은 때 가운데 늦은 때부터 30분이 지날 때까지, 돌고 있는 Hermes 프로세스 안의 그 프로필의 모든 대화가 그 Bitwarden 계정의 어느 항목이든 꺼낼 수 있다(위 "Bitwarden 금고 열기").
- Bitwarden CLI(`bw`)는 값을 환경 변수로 받는다. 그래서 `bw login --apikey`가 도는 동안에는 개인 API 키의 두 값(`BW_CLIENTID`, `BW_CLIENTSECRET`)이, `bw unlock`이 도는 동안에는 마스터 비밀번호가 그 `bw` 프로세스의 환경 변수에 있다. 같은 macOS 사용자로 도는 프로그램은 그동안 그 프로세스의 환경을 볼 수 있다(예: `ps -E`). 명령 인자에는 값이 없다. Bitwarden CLI가 다른 길을 주지 않으므로 이 플러그인은 이것을 막지 못한다. Hermes 본체도 `bw unlock`에 같은 방식으로 값을 넘긴다. Bitwarden에 로그인을 저장할 때는 다르다. 플러그인은 저장할 항목(비밀번호 포함)을 `bw`의 표준 입력으로만 넘기고, 명령 인자와 환경 변수에 넣지 않는다. 그때 `bw` 프로세스의 환경 변수에는 세션 열쇠(`BW_SESSION`)만 있다.
- 설정 `aside_password_keychain_item`이 있으면 플러그인이 키체인에서 Aside 비밀번호를 스스로 읽으므로, 에이전트는 아무에게도 묻지 않고 Aside 금고를 열 수 있다.
- Aside 금고 화면을 열면 Aside가 그 화면에 보인 비밀번호를 브라우저 캐시 파일(`~/Library/Caches/Aside/<브라우저 프로필 폴더>/Cache/Cache_Data/`)에 평문으로 남긴다. 플러그인은 금고 확인, 열기, 저장을 하려고 그 화면을 연다. 플러그인은 자기 동작이 끝난 직후 그 동작이 만든 캐시 파일을 지운다.
- 지울 때까지 그 파일은 디스크에 있다. 실측(0.2초 간격으로 캐시 폴더를 봄)에서 새로 넣은 값은 저장 문장(플러그인이 Aside에 보내는 명령 하나. 시한은 45초이고, Aside 금고 저장 전체의 시한 120초 안에서 돈다)이 그 값을 입력한 때부터 1.9초에서 2.6초(넣기 3회, 고치기 3회) 보였다. 고칠 때 그 항목의 옛 비밀번호는 문장이 금고 목록을 연 때부터 문장이 끝나 정리될 때까지 약 17초(고치기 3회, 17.1초에서 17.3초) 보였다. 이 값은 같은 아이디의 항목이 1개일 때의 값이다. 같은 아이디의 항목이 여럿이면 옛 비밀번호가 더 오래 보인다. 2개일 때는 30.4초(고치기 1회) 보였다. 플러그인은 저장 문장이 끝나면 곧바로 정리하므로, 코드상 상한은 저장 문장의 시한 45초에 정리 시간(1초 남짓)을 더한 값이다. 문장을 끊은 뒤에 Aside가 쓴 파일은 감사 로그를 기다린 뒤(최대 30초) 한 번 더 정리할 때 지운다. 플러그인은 파일을 지우기만 하고 그 파일이 쓰던 디스크 블록을 덮어쓰지 않으므로, 데이터가 디스크에서 사라졌다고 보장하지 못한다.
- 저장 문장이 도는 동안 같은 캐시에는 플러그인이 고치지 않는 항목의 비밀번호도 있다. 문장이 금고 목록을 열 때 Aside가 다른 항목 하나를 함께 보여 주고, 그 항목의 비밀번호도 캐시에 들어간다. 실측에서 후보도 아니고 고치는 항목도 아닌 다른 항목 1개의 비밀번호가 17.4초에서 23.0초(넣기 2회, 거절 1회) 보였다.
- 같은 아이디인 항목의 사이트 주소를 읽으려고 플러그인이 그 항목을 열면, 그 항목의 비밀번호도 캐시에 들어간다. 그 항목은 다른 사이트의 항목일 수 있다. 실측에서 그 비밀번호는 4.9초에서 12.3초(3회) 보였다.
- 이 값들은 모두 문장이 끝나면 지워졌다. 잰 시간은 모두 위의 상한(저장 문장의 시한 45초에 정리 시간 1초 남짓을 더한 값) 안이다.
- Aside가 다른 때(예: 스스로 로그인을 채울 때) 남기는 캐시 파일과, 플러그인의 동작이 시작되기 전부터 있던 캐시 파일은 플러그인이 지우지 않는다.
- 같은 아이디의 로그인이 있는지 보려고 플러그인은 Aside 금고 화면의 검색창에 사이트의 호스트 이름을 넣는다. 그 호스트 이름은 Aside 방문 기록에 남는다. 비밀번호와 아이디는 검색창에 넣지 않는다.
- 저장한 값이 Aside의 `Sessions` 폴더 파일에서 보이면, 브라우저가 쓰는 파일이라 플러그인은 그 파일을 지우지 않는다. 그때 결과에 "Aside 브라우저의 세션 파일에 이번에 넣은 값이 남아 있을 수 있습니다."가 붙는다.
- 로그인마다 쓸 수 있는 곳, 승인, `owners`, `enabled_stores`는 실수와 웹 페이지에 심긴 지시에 속은 에이전트를 막는다. 같은 macOS 사용자로 도는 프로그램(에이전트의 터미널 도구 등)은 막지 못한다. 그런 프로그램은 범위 파일(`secure-input/login-scopes.json`), 설정 파일의 플러그인 설정, 감사 로그를 고칠 수 있고, 위에 적은 대로 저장 위치를 읽을 수 있으며, `session_files`에 적은 쿠키 파일도 읽을 수 있다. 에이전트에게 터미널 도구가 있으면 이 설정들은 그 에이전트를 믿는 만큼만 지켜 준다.
- 사용 기록은 이 플러그인이나 Hermes 본체 `browser_vault`를 거친 사용만 남긴다. Aside 브라우저의 자동 입력, 스크립트가 키체인이나 금고에서 직접 읽는 것, 사람이 브라우저에 직접 넣는 것은 `login_use` 줄을 남기지 않는다.
- 본체 설정 `approvals.approvers`를 좁히지 않으면 승인 버튼은 그 대화에 들어온 누구나 누를 수 있다(위 "저장된 로그인을 쓸 수 있는 곳과 승인").
- `logout`은 사이트에 맞는 쿠키만 지운다. 다른 도메인의 로그인 제공자 쿠키는 남는다(위 "남은 세션과 지우기").
- Slack 버튼 메시지를 보내는 데에는 Hermes 게이트웨이의 내부 기능을 쓴다. Hermes가 바뀌어 그 기능이 없어지면 버튼 대신 링크 주소가 들어간 일반 글 메시지가 간다. 그때도 값은 Slack으로 가지 않는다.

## 저장한 값 찾기와 지우기

무엇이 어디에 저장됐는지는 먼저 위 "저장된 자격증명 목록 보기"의 목록으로 본다. `!browser-credentials list`를 보내거나, 한 사이트만 보려면 `!browser-credentials list --site example.com`을 보낸다. 목록은 대화 프로필의 저장 위치마다 사이트, 변수, 키체인 항목과 남은 임시 키체인 항목 수를 보여 준다. 아래 사본 기록 파일과 찾는 명령은 목록이 보여 주지 않는 것을 볼 때 쓴다. 잠긴 저장 위치, 다른 프로필의 자세한 내용, 예전에 값을 저장한 곳이 그것이다.
모든 저장 위치에서 한 번에 지우는 기능은 없고, 목록도 아무것도 지우지 않는다. 저장 위치마다 따로 지운다.

### 사본 기록 파일

- 위치: `~/.hermes/secure-input/placements.json`이다. 이 파일은 프로필과 상관없이 하나다. 플러그인은 소유자만 읽고 쓸 수 있는 권한으로 이 파일을 쓴다.
- 적히는 것: 저장에 성공할 때마다 자격증명마다 저장된 곳이 적힌다. `.env`는 프로필과 변수 이름, vault는 프로필과 사이트 주소와 항목 핸들(`item_id`), Aside 금고는 금고의 8자 식별자와 사이트 주소, Mac 키체인은 service와 account다. 저장한 시각도 적힌다.
- 적히지 않는 것: 값과 로그인 아이디는 적히지 않는다. 저장에 실패한 곳과 저장됐는지 알 수 없는 곳은 적히지 않는다.
- 이 파일은 저장한 기록이다. 지금도 그 자리에 값이 있다는 뜻은 아니다. 아래 방법으로 지워도 기록은 남는다.

### 저장 위치마다 지우는 방법

`.env`의 변수 줄은 아래 명령으로 지운다. 다른 프로필이면 `hermes -p <프로필> config unset ...`으로 쓴다. 나머지 줄은 그대로 남는다. 지운 뒤 게이트웨이를 다시 시작해야 실행 중인 Hermes도 그 값을 잊는다.

```bash
hermes config unset EXA_API_KEY
hermes gateway restart
```

vault의 로그인 항목은 핸들로 지운다. 핸들은 `vault_`로 시작하는 항목 이름이고, 사본 기록 파일의 `item_id`나 `hermes vault list`의 Handle 칸에서 본다. 아래 `<핸들>` 자리에 그 이름을 넣는다. 다른 프로필이면 `hermes -p <프로필> vault ...`로 쓴다. 지우면 "Removed <핸들>"이 나온다.

```bash
hermes vault list
hermes vault rm <핸들>
```

Aside 금고에서 지우는 명령은 이 플러그인에 없다. 플러그인이 Aside 금고에 넣은 로그인은 사용자가 직접 찾아 지운다. Aside 브라우저에서 Aside 금고를 열고, 사이트의 호스트 이름으로 찾아, 그 아이디의 항목을 열어 지운다. 어느 금고 계정(8자 식별자)과 어느 사이트 주소를 찾을지는 사본 기록 파일에 있다.

Mac 키체인 항목은 service와 account로 지운다. 이 플러그인 전용 항목이면 끝에 그 프로필의 키체인 파일을 붙인다. 허용 목록 항목이나 그 전 판(0.1, 0.2)이 저장한 항목이면 파일을 붙이지 않는다(그 Mac의 기본 키체인). 이 명령은 값을 화면에 내지 않는다.

```bash
security delete-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input ~/Library/Keychains/hermes-default.keychain-db
```

손으로 찾으려면, 이 플러그인이 만든 키체인 항목(전용 항목, 그리고 아래 "남은 임시 키체인 항목"의 임시 항목)은 키체인 파일이 열려 있을 때 아래 명령으로 찾는다(직접 열려면 `security unlock-keychain ~/Library/Keychains/hermes-default.keychain-db`를 실행한다. 이 명령은 터미널에서 키체인 비밀번호를 묻는다). `default` 자리에 프로필 이름을 넣는다. 이 명령은 항목의 service 이름만 보여 주고 값은 보여 주지 않는다. 허용 목록 항목은 자기 이름을 쓰므로 이 방법으로 찾지 못한다. 사본 기록 파일에 적혀 있다. 그 전 판이 저장한 항목을 찾으려면 파일 경로 없이 실행한다.

```bash
security dump-keychain ~/Library/Keychains/hermes-default.keychain-db | grep '"svce"<blob>="hermes-secure-input\.'
```

### 남은 임시 키체인 항목

이미 값이 있는 키체인 항목을 바꿀 때, 플러그인은 먼저 임시 항목에 같은 값을 써서 다시 읽어 본 뒤 본 항목에 쓴다.
임시 항목의 service는 `hermes-secure-input.tmp.`로 시작하고, account는 `hermes-secure-input`이다.
저장이 끝나면 플러그인이 임시 항목을 지우지만, 지우기가 실패하거나 저장이 시한을 넘겨 멈추면 이번에 넣은 값이 든 임시 항목이 남을 수 있다.
그럴 때 입력 페이지(저장 실패 알림과 그 뒤의 끝 화면, 완료 화면)와 Slack 결과 메시지는 "임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다."를 붙이고, 이 절의 명령으로 확인해 지우라고 한다. 플러그인은 남은 임시 항목을 나중에 지우지 않는다.
요청이 끝날 때의 Slack 결과 메시지와 에이전트가 받는 도구 결과는 그 요청의 모든 시도가 키체인에 남긴 것을 말한다. 그래서 한 번 보낸 값이 임시 항목을 남기고, 같은 페이지에서 다시 보낸 값이 다른 이유로 실패하거나 다른 저장 위치에 저장돼도 이 문장이 붙는다. 기존 항목의 예전 값이 바뀌었을 수 있다는 문장과 항목이 새로 만들어졌다는 문장도 같다. 다만 뒤 시도가 그 키체인 항목에 저장되면 앞의 두 문장은 붙지 않는다. 그 항목에는 이제 저장됐다고 알린 값이 들어 있기 때문이다.

`!browser-credentials list`로 임시 항목이 남았는지 알 수 있다. 목록이 읽은 키체인에 하나라도 남아 있으면, 이 프로필 키체인 파일의 줄이나 기본 키체인의 줄 아래에 "남은 임시 키체인 항목 N개(합계에 넣지 않음): browser-credentials README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요."를 붙인다. 목록은 개수만 보여 준다. 이름을 보고 지우려면 아래 명령을 쓴다. 목록은 잠긴 키체인도 열지 않고 읽어 확인한다. 읽기에 실패한 키체인("확인하지 못했습니다")은 확인하지 않는다.

전용 항목의 임시 항목은 같은 프로필 키체인 파일에 있다. 임시 항목이 남았는지는 아래 명령으로 본다(`default` 자리에 프로필 이름을 넣는다. 허용 목록 항목이면 파일 경로를 뺀다). 아무 줄도 나오지 않으면 남은 항목이 없다.

```bash
security dump-keychain ~/Library/Keychains/hermes-default.keychain-db | grep '"svce"<blob>="hermes-secure-input\.tmp\.'
```

남은 항목이 있으면 나온 줄의 따옴표 안 이름을 service로 넣어 지운다. 아래 이름은 예다.

```bash
security delete-generic-password -s hermes-secure-input.tmp.0123456789ab -a hermes-secure-input ~/Library/Keychains/hermes-default.keychain-db
```

## 기록

플러그인은 요청에 일이 생길 때마다(만들어짐, 열림, 저장 등) 감사 로그 파일에 한 줄씩 더한다.

- 위치: 요청을 만들 때 정한 프로필(정하지 않았으면 요청이 나온 대화의 프로필) 폴더의 `logs/secure-input.jsonl`이다. `default`면 `~/.hermes/logs/secure-input.jsonl`이고, 다른 프로필이면 `~/.hermes/profiles/<프로필 이름>/logs/secure-input.jsonl`이다.
- 입력 페이지에서 다른 프로필을 고르면, 저장 단계부터의 줄은 두 프로필의 로그에 모두 남고 처음 요청한 프로필이 `requested_profile`로 적힌다.
- 파일은 소유자만 읽고 쓸 수 있는 권한으로 만든다.
- 남는 것: 시각, 사건 종류(만들어짐, 열림, 제출, 저장 중, 저장, 전달, 만료, 취소, 실패, 서버 정리, 금고 열기, 목록 조회), 요청 번호, 링크 주소를 대신하는 짧은 식별값, 요청자(에이전트인지 사용자인지, 프로필, 플랫폼, 대화의 식별값, 메신저의 사용자 ID), 목적 문구, 종류, 이름표, 저장할 프로필, 미리 켜진 저장 위치와 에이전트가 적은 이유, 변수 이름이나 사이트 주소, 키체인 항목 이름(service)과 키체인 계정 이름(account), 실패 사유. 키체인 계정 이름은 허용 목록 항목의 것도 남는다. Slack과 에이전트에게는 가지 않는 이름이다.
- 저장 줄(`saved`)의 `detail.stores`에는 저장 위치마다 저장했는지(`saved`), 예전 값을 바꿨는지(`replaced`), 실패 사유(`error`)가 남는다. 키체인 줄에는 쓰기 전에 있던 항목에 썼는지(`main_touched`), 없던 항목에 써서 항목을 새로 만들었는지(`main_created`), 임시 항목이 남았는지(`tmp_left`)도 남는다. 일부만 저장했으면 `detail.partial`이 `true`다.
- Aside 금고 줄에는 그 저장이 잠긴 금고를 키체인 값으로 열었는지(`unlocked_via`, 열었으면 `"keychain"`, 아니면 `null`)도 남는다. 저장 프로세스가 결과 없이 끝나면(시한을 넘기거나 죽으면) 그 프로세스가 키체인 값으로 금고를 열었더라도 이 칸은 `null`이고, 그때 금고를 연 사실은 감사 로그에 남지 않는다.
- 열기 도구(`browser_credentials_unlock`)는 `target`이 `bitwarden`이나 `aside`이면 부를 때마다, 명령 `bitwarden-unlock`, `aside-unlock`으로 부른 때에도, 끝나면 대화의 프로필 로그에 금고 열기 줄(`vault_unlock`) 하나를 쓴다. 열기 도구는 `target`이 `bitwarden`도 `aside`도 아닌 호출에서는 이 줄을 쓰지 않는다. 열기 줄의 `detail`에는 대상(`target`: `bitwarden` 또는 `aside`), Aside 금고 식별자 8자(`vault`, Bitwarden이거나 정할 수 없으면 `null`), 연 길(`via`: 키체인 값으로 열었으면 `keychain`, 링크를 썼으면 `link`, 그 밖이면 `null`), 도구 결과의 결과 낱말(`result`), 사유(`reason`)만 있다. 잠그기 도구(`browser_credentials_lock`)는 `target`이 `keychain`이나 `bitwarden`인 호출마다 같은 종류의 줄 하나를 쓴다. 잠그기 도구는 `target`이 `keychain`도 `bitwarden`도 아닌 호출(`aside` 포함, 사유 `unknown_target`)에서는 줄을 쓰지 않는다. 잠그기 줄의 `detail`에는 대상(`target`: `keychain` 또는 `bitwarden`), 결과 낱말(`result`), 사유(`reason`), 잠근 뒤 상태(`state_after`)가 있고, `vault`와 `via`는 늘 `null`이다. 열기 줄의 요청 번호는 링크를 보냈으면 그 링크 요청의 번호이고, 보내지 않았으면 `null`이다. 잠그기 줄의 요청 번호는 늘 `null`이다. 두 줄 모두에는 링크 주소를 대신하는 식별값이 없다(`null`). 비밀번호, 금고 계정의 이메일과 실제 id, 키체인 항목 이름은 남지 않는다. 이 줄을 쓰지 못해도 도구 결과는 바뀌지 않는다.
- 목록 조회(도구 `browser_credentials_inventory`나 명령 `list`. 위 "저장된 자격증명 목록 보기")는 부를 때마다 대화 프로필의 로그에 목록 조회 줄(`inventory`) 하나를 쓴다. 저장소 이름이나 사이트가 맞지 않아 거절된 조회도 한 줄을 쓴다. 받지 않는 옵션이 붙은 `list` 명령은 줄을 쓰지 않는다. 줄의 `detail`에는 네 칸만 있다. 어떻게 불렀는지(`entry`: `tool` 또는 `command`), 저장소나 사이트를 골랐는지(`filtered`: `true` 또는 `false`. 사이트 자체는 남지 않는다), 대화 프로필의 저장소 줄마다 이름, 상태, 건수(`stores`: `store`, `status`, `count`, Aside 금고 줄이면 8자 `vault`도. 거절된 조회면 빈 목록), 다른 프로필의 건수(`other_profiles`: 프로필마다 저장소별 `count`, 키체인 파일이면 `exists`)다. 사이트, 아이디(가린 것도), 변수 이름, 키체인 항목 이름은 남지 않는다. 이 줄의 요청 번호, 링크 주소를 대신하는 식별값, 목적 문구, 이름표는 `null`이다. 요청자는 도구면 에이전트, 명령이면 사용자다. 이 줄을 쓰지 못해도 결과는 바뀌지 않고, Hermes 로그에 경고가 한 줄 남는다.
- 요청을 끝내는 줄(저장, 실패로 끝남, 만료, 취소)의 `detail.keychain_left`에는 그 요청의 앞선 시도까지 합쳐 키체인에 남았을 수 있는 것(`main_touched`, `main_created`, `tmp_left`)과 그 항목의 service가 남는다. 셋 가운데 하나도 없으면 이 칸은 없다. 이 칸에는 키체인 계정 이름을 넣지 않는다. 에이전트가 받는 도구 결과의 `keychain_left`도 같은 모양이다.
- 저장된 로그인을 쓸 때마다 `login_use` 줄(위 "저장된 로그인을 쓴 기록"), 쓸 수 있는 곳이나 승인을 바꿀 때마다 `scope_change` 줄, `logout`마다 `session_logout` 줄 하나가 남는다. 이 줄에는 사이트, 가린 아이디, 결과, 시킨 곳이 있고 값은 없다.
- 절대 남지 않는 것: 값과 값의 길이, 가리지 않은 사이트 로그인 아이디, 링크 주소 자체, 암호화 열쇠, 암호문.

## 문제 해결

제목마다 증상 하나다.

#### 설치 확인 결과가 기대와 다르다

`hermes plugins list --user`에 `browser-credentials`이 없거나 `hermes plugins doctor browser-credentials`이 "ERROR: Plugin 'browser-credentials' was not found as a path or installed plugin id"를 내면 링크를 본다. `ls -l ~/.hermes/plugins/`로 링크 이름이 정확히 `browser-credentials`인지, 화살표 뒤의 경로가 내려받은 폴더인지 확인한다. 목록에 `not enabled`로 보이거나 `hermes tools list --platform slack`에 `browser_credentials`이 없으면 `hermes plugins enable browser-credentials`을 실행한다. 다른 프로필이면 위 "다른 프로필에서도 쓰기"의 규칙대로 링크 경로와 `-p`를 바꿔 확인한다. 그 밖의 오류는 doctor 출력의 `ERROR:` 줄에 실패한 단계와 오류 원문이 나온다(예: `ERROR: Plugin registration failed: No module named ...`). 이때는 먼저 `git -C ~/hermes-browser-credentials pull`로 내려받은 폴더를 최신 상태로 맞추고 `hermes plugins doctor browser-credentials`을 다시 실행한다. 그래도 같은 오류가 나오면 `hermes --version`으로 Hermes 버전이 위 "필요한 것"의 v0.23.3 이상인지 본다. 버전도 맞는데 같은 오류가 나오면 `HERMES_PLUGINS_DEBUG=1 hermes plugins doctor browser-credentials`을 실행한다. 이렇게 실행하면 `ERROR:` 줄 위에 `Traceback`으로 시작하는 오류 기록이 함께 나온다. 그 기록의 마지막 `File "…", line …` 줄이 오류가 난 파일과 줄이고, 바로 다음 줄이 오류 원문이다. 이 두 줄을 GitHub issue로 알린다.

#### 버튼을 눌러도 페이지가 열리지 않거나, 페이지에 "Hermes 구동중인 장비에 연결하지 못했습니다"가 나온다

입력 기기의 Tailscale이 꺼져 있거나, 입력 기기가 Hermes 컴퓨터와 다른 tailnet에 있다. 입력 기기에서 Tailscale을 켜고 같은 tailnet인지 확인한다. Hermes 컴퓨터가 켜져 있는지, 그 컴퓨터에서 위 "필요한 것"의 준비 확인 명령이 `"BackendState": "Running"`을 보여 주는지도 본다. tailnet에 접근 규칙(ACL)을 쓰고 있다면 입력 기기가 Hermes 컴퓨터의 플러그인 포트(`https_port`, 기본 10000번)에 닿도록 허용되어 있는지 관리 화면에서 본다([Tailscale ACL 문서](https://tailscale.com/docs/features/access-control/acls)). 요청이 이미 끝난 링크도 열리지 않는다. 만든 뒤 여는 시한(기본 60초) 안에 열지 않은 링크도 여기에 든다. 이때 Slack 메시지는 "만료:"로 시작하는 문장으로 바뀌어 있다. 여는 시한이 끝나는 순간에 페이지가 떴다면 페이지에 "열 수 있는 시간이 지났습니다"와 "링크는 만든 뒤 60초 안에 열어야 합니다."가 나온다. 요청이 끝난 뒤에는 그 주소가 Tailscale Serve에서 지워졌으므로 브라우저에 연결 실패 화면이나 404(찾을 수 없음)가 나온다. 새 링크를 요청한다.

#### "이미 열린 링크입니다"

그 링크가 이미 한 번 열렸다. 다른 창이나 다른 기기에서 먼저 열었을 수 있다. 본인이 연 적이 없으면 위 "막지 못하는 것"의 첫 항목을 본다. 새 링크를 요청한다.

#### 에이전트나 명령이 "이미 값이 있어 요청을 만들지 않았습니다: …"라고 답한다

미리 켜진 저장 위치에 값이 이미 있는데 요청이 덮어쓰기를 허용하지 않았다. 아무것도 바뀌지 않았다. 덮어쓰려면 명령에 `--overwrite`를 붙이거나, 에이전트에게 덮어써도 된다고 알린다. 위 "이미 값이 있을 때"를 본다.

#### 키체인 저장 위치가 `keychain_locked`("키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없음")로 실패한다

프로필의 키체인 파일이 잠겨 있고, 비밀번호가 처음 비밀번호가 아니다. 아무것도 쓰지 않았다. 요청에 쓸 수 있는 다른 저장 위치가 남아 있으면(API 키의 `.env`) 페이지는 열려 있다. `!browser-credentials keychain-unlock`으로 열거나 에이전트에게 키체인을 열어 달라고 한 뒤 같은 페이지에서 다시 보내거나, 키체인 저장 위치를 끄고 보낸다. 키체인이 그 요청이 쓸 수 있는 유일한 저장 위치였으면(키체인 비밀번호 요청) 요청은 "저장하지 못했습니다"로 바로 끝난다. 키체인을 연 뒤 새 링크를 요청한다. 위 "프로필 키체인과 그 비밀번호"를 본다.

#### API 키 칸 아래에 "API 키에는 영문, 숫자, 기호, 공백만 넣을 수 있습니다."가 나온다

붙여 넣은 값에 영문, 숫자, 기호, 공백 말고 다른 글자(한글, 전각 문자, 보이지 않는 줄 구분 문자)가 섞였다. 서비스 관리 화면에서 키를 다시 복사해 붙여 넣는다. 이 오류는 보내기 전에 화면이 잡으므로 실패 5번에 세지 않는다.

#### "제출 시간이 지났습니다"와 "값은 링크를 연 뒤 5분 안에 보내야 합니다."(기본 제출 시한)

연 뒤 제출 시한(기본 5분) 안에 한 번도 보내지 않았다. 값은 어디에도 가지 않았고, 페이지는 입력한 값을 지웠다. Slack 메시지도 "만료: 연 뒤 5분 안에 제출되지 않았습니다"로 시작하는 문장으로 바뀐다. 새 링크를 요청한다.

#### "제출 시간이 지났습니다"와 "앞서 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다.", 또는 Slack 메시지 "만료: 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다"

값을 보냈지만 저장하지 못했고("값을 저장하지 못했습니다", "아무 데도 저장하지 않았습니다", "가려진 값처럼 보여 저장하지 않았습니다" 알림), 같은 페이지에서 다시 보내지 않은 채 제출 시한이 지났다. 저장됐다고 알린 곳은 없다. 페이지는 입력 칸에 남아 있던 값을 지웠다. 페이지와 Slack 메시지에 키체인 문장("기존 값이 바뀌었을 수 있습니다", "새로 만들어졌고 이번에 넣은 값이 들어 있을 수 있습니다", "임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다")이 붙어 있으면 그 키체인 항목이나 임시 항목에 이번 값이 들어 있을 수 있다. 같은 페이지에서 여러 번 보냈으면 이 문장은 마지막 시도가 아니라 앞선 시도가 남긴 것일 수도 있다. 새 링크를 요청해 다시 저장한다. 임시 항목은 위 "남은 임시 키체인 항목"의 명령으로 확인해 지운다.

#### Slack 메시지가 "만료: 저장하는 동안 제출 시간이 지났고 저장하지 못했습니다"로 시작하고, 페이지에는 "저장했는지 알 수 없습니다"가 나온다

제출 시한 안에 보냈지만, 저장하는 동안 제출 시한이 지났고 켠 저장 위치에 하나도 저장하지 못했다. 페이지는 서버의 답을 받은 때 이미 시간이 지나 있어서 결과를 확인하지 못했다고만 보인다. 저장됐다고 알린 곳은 없다. Slack 메시지에 위 키체인 문장이 붙어 있으면 그 키체인 항목이나 임시 항목에 이번 값이 들어 있을 수 있다. 새 링크를 요청해 다시 저장한다.

#### 페이지에 "아무 데도 저장하지 않았습니다"와 저장 위치, 이유가 나온다

쓰기 전 점검에서 켠 저장 위치 가운데 지금 쓸 수 없는 곳이 있었다. 아무 데도 쓰지 않았고, 실패 횟수에 세지 않는다. 이유가 "이 키체인 항목의 접근 허용 목록에 /usr/bin/security가 없어서 Hermes가 이 항목의 값을 바꾸지 않습니다."로 시작하면 그 기존 항목의 접근 허용 목록에 `/usr/bin/security`가 없다. 접근 설정이 "모든 프로그램 허용"인 항목도 여기에 해당한다. 위 "기존 키체인 항목을 쓰게 하기"의 점검 명령으로 확인하고, `keychain_acl_denied`가 나오면 그 절의 안내대로 새 이름으로 다시 요청한다. 이유가 "Hermes 구동중인 장비에서 키체인에 접근하지 못했습니다."이거나 "Mac 키체인이 5초 안에 답하지 않았습니다."(플러그인이 부르는 `security` 명령은 하나마다 5초를 받는다)이고 그 항목이 허용 목록 항목이면 Hermes 컴퓨터에서 `security default-keychain`이 `"/Users/<사용자>/Library/Keychains/login.keychain-db"` 같은 경로를 내는지 본다. 경로가 나오면 같은 페이지에서 다시 보내고, 나오지 않으면 macOS의 기본 키체인부터 고쳐야 한다(이 README는 그 방법을 다루지 않는다). 원인을 고친 뒤 같은 페이지에서 다시 보낸다. API 키라면 그 저장 위치를 끄고 보낼 수도 있다.

#### 페이지 제목이 "일부만 저장했습니다"이고, Slack 메시지가 "일부만 저장:"으로 시작한다

켠 저장 위치 가운데 일부에만 저장했다. 저장된 곳의 값은 그대로 남는다. 페이지와 Slack 메시지에 저장 위치마다 저장했는지와 사유가 나온다. 다시 넣는 방법은 위 "여러 저장 위치에 저장할 때"에 있다.

#### 페이지에 "저장했는지 알 수 없습니다"가 나오거나, Slack 메시지가 "저장 여부를 확인하지 못했습니다."로 시작한다

저장 결과를 확인하지 못했다. 값은 저장됐을 수도 있고 저장되지 않았을 수도 있다. 요청은 실패로 끝났으므로 같은 페이지에서는 다시 보낼 수 없다. 새 링크를 요청해 다시 저장한다. 같은 자리에 저장하면 그 값으로 바뀐다. Slack 메시지에 "키체인 항목 `…`의 기존 값이 바뀌었을 수 있습니다."가 붙어 있으면 그 키체인 항목의 예전 값은 이미 없어졌을 수 있다.

#### 페이지에 "값을 저장하지 못했습니다"와 저장 위치마다의 이유가 나온다

Hermes 컴퓨터가 값을 받았지만 켠 저장 위치에 하나도 쓰지 못했다. 이 실패도 5번 중 한 번으로 센다. 페이지에서 다시 보낼 수 있다. 키체인 줄 아래에 "이 이름의 키체인 항목이 새로 만들어졌고, 이번에 넣은 값이 들어 있을 수 있습니다."가 나오면, 없던 항목에 쓰는 명령은 성공했지만 다시 읽어 본 값이 달랐다. 그 이름의 항목이 키체인에 새로 생겼다. 쓰는 명령 자체가 실패했으면 항목이 생기지 않으므로 이 문장은 나오지 않는다. 같은 페이지에서 다시 보내 저장되면 그 항목에 새 값이 들어간다. 키체인을 끄고 다른 저장 위치에만 저장하면, 완료 화면과 Slack 결과 메시지가 그 항목이 새로 만들어졌다는 문장을 다시 붙인다. 다시 보내지 않으면 위 "저장 위치마다 지우는 방법"의 키체인 명령으로 그 항목을 지울 수 있다. 플러그인은 그 항목을 지우지 않는다. 이때 Slack 메시지는 바로 바뀌지 않는다. 요청이 끝나면 결과 문장으로 바뀐다. vault에서 되풀이되면 저장할 프로필에 vault가 이미 있는데 `vault/vault.key`만 없어지지 않았는지 확인한다. `vault.key`가 없으면 Hermes는 기존 vault를 풀 수 없어서 저장을 거부한다. 백업에 그 프로필의 `vault/vault.key`가 있으면 제자리에 되돌린다. 백업이 없으면 `vault` 폴더를 다른 이름(예: `vault.old`)으로 옮긴 뒤 다시 보낸다. 그러면 Hermes가 새 vault와 새 열쇠를 만들고, 기존 vault에 있던 로그인은 다시 넣어야 한다.

#### 페이지에 "보내지 못했습니다."와 "가려진 값처럼 보여 저장하지 않았습니다. 원래 키 전체를 붙여 넣어 주세요."가 나온다

붙여 넣은 값이 `***`, `sk-abc...wxyz`, `[REDACTED]`처럼 가려서 보여 주는 모양이라 Hermes가 저장을 거부했다(오류 코드 `masked_value`). 아무 저장 위치에도 쓰지 않았다. 서비스 관리 화면에서 원래 키 전체를 복사해 같은 페이지에서 다시 보낸다. 이 실패도 5번 중 한 번으로 센다.

#### "시도 횟수를 넘었습니다"

값 보내기가 5번 실패해 요청이 끝났다. Slack 메시지는 사유 `too_many_attempts`가 붙은 실패 문장으로 바뀐다. API 키, 로그인, 키체인 비밀번호면 "실패: 저장하지 못했습니다"로 시작하고, 일회용 코드면 "실패: 코드를 로그인 페이지로 넘기지 못했습니다"로 시작한다. 실패한 시도가 키체인 항목을 새로 만들었거나 기존 항목에 썼으면, Slack 메시지에 위 키체인 문장이 붙는다. 페이지에는 앞선 네 번의 시도가 남긴 것만 붙고, 다섯 번째 시도만 남긴 것은 붙지 않는다. 새 링크를 요청한다.

#### 에이전트나 명령이 "입력 페이지를 띄우지 못했습니다(…)"라고 답한다

괄호 안이 원인이다. "tailscale CLI not found"가 있으면 Tailscale 명령줄 도구를 찾지 못한 것이다. `/Applications/Tailscale.app/Contents/MacOS/Tailscale`이 있으면 이 오류는 나오지 않는다. 그 경로에 없을 때 터미널에서 `which tailscale`이 경로를 보여 주면, 그 경로를 `BROWSER_CREDENTIALS_TAILSCALE_BIN`에 적고 게이트웨이를 다시 시작한다. 게이트웨이 프로세스의 `PATH`는 터미널의 `PATH`와 다를 수 있기 때문이다. `which tailscale`도 아무것도 내지 않으면 이 컴퓨터에 Tailscale 명령줄 도구가 없는 것이므로, 위 "필요한 것"의 quickstart를 따라 Tailscale을 설치한다. "MagicDNS off?"가 있으면 MagicDNS를 켠다. "사유 funnel_not_allowed", "사유 funnel_mode_conflict", "사유 funnel_port_in_use"가 있으면 위 "tailnet 밖에서 링크 열기(Tailscale Funnel)"를 본다. `funnel_mode_conflict`이면 열린 요청이 끝난 뒤 다시 요청한다. "사유 port_funnel_on", "사유 port_in_use"가 있으면 플러그인 포트를 이 플러그인이 켜지 않은 Funnel이나 TCP 전달이 이미 쓰고 있는 것이다. 위 "링크의 포트(`https_port`)"를 보고 `https_port`로 다른 포트를 고른다. "serve_add_failed"가 있으면 Tailscale Serve가 주소를 열지 못한 것이다. 먼저 위 "필요한 것"의 Tailscale 준비 확인 명령을 실행해 `"CertDomains"` 다음 줄에 이 컴퓨터의 이름이 나오는지 본다. 이름이 없으면 관리 화면의 DNS 페이지에서 HTTPS를 켠 뒤 다시 요청한다. 이름이 있으면 같은 출력의 `"BackendState"`를 본다. `"Running"`이 아니면 Hermes 컴퓨터의 Tailscale 앱을 켜고 로그인한 뒤 다시 요청한다. `"Running"`이면 `tailscale serve status`를 실행한다. 이 명령이 오류를 내면, 터미널에 나온 오류 문장을 [Tailscale Serve 문서](https://tailscale.com/docs/features/tailscale-serve)에서 찾아 고친 뒤 다시 요청한다. 이 README는 Tailscale의 오류별 해결 방법을 다루지 않는다. 이 명령이 오류 없이 끝나는데도 되풀이되면 Tailscale의 오류 문장을 직접 본다. 플러그인은 그 문장을 감사 로그나 Hermes 로그에 남기지 않는다. Hermes 컴퓨터에서 `tailscale serve --bg --https=10000 --set-path /browser-credentials-test http://127.0.0.1:9/browser-credentials-test`로 시험용 주소를 더하면 실패 원인이 터미널에 나온다. `https_port`를 바꿨으면 이 명령과 아래 지우는 명령의 `10000` 자리에 그 포트를 넣는다. 이 시험 명령은 플러그인이 주소를 더할 때 쓰는 명령과 같은 모양이고, 주소 경로와 로컬 포트만 다르다. `127.0.0.1:9`는 아무 서버도 없는 주소다. 이 시험은 Serve가 주소를 더할 수 있는지만 본다. 성공하면 "Serve started and running in the background."가 나온다. 시험 뒤에는 `tailscale serve --https=10000 --set-path /browser-credentials-test off`로 그 주소를 지우고, `tailscale serve status`가 시험 전과 같은지 본다. 시험 명령이 오류를 냈으면 터미널에 나온 오류 문장을 Tailscale Serve 문서에서 찾아 고친 뒤 다시 요청한다. 시험 명령이 성공하는데도 플러그인이 계속 실패하면, 터미널의 `tailscale`과 플러그인이 쓰는 명령줄 도구가 다른 프로그램일 수 있다. 플러그인은 위 "필요한 것"에 적은 순서로 도구를 고른다(`BROWSER_CREDENTIALS_TAILSCALE_BIN`, 다음에 `/Applications/Tailscale.app/Contents/MacOS/Tailscale`, 다음에 `PATH`의 `tailscale`). 그 순서로 고른 도구의 경로를 `tailscale` 자리에 넣어 시험 명령과 지우는 명령을 다시 실행한다. 이때 나온 오류 문장이 플러그인이 받은 오류다.

#### "이미 열린 요청이 3개라 새 요청을 만들지 않았습니다"

이 컴퓨터에 끝나지 않은 요청이 3개 있다. 앞의 요청이 끝난 뒤 다시 요청한다.

#### "프로필을 찾지 못해 요청을 만들지 않았습니다"

`--profile`이나 `target_profile`에 적은 프로필의 폴더가 없다. `hermes profile list`로 프로필 이름을 확인한다.

#### 에이전트가 이 도구를 모르고 채팅으로 비밀번호를 묻는다. 또는 Slack에서 `!browser-credentials`이 알 수 없는 명령이라고 나온다

플러그인이 꺼져 있거나, 그 대화의 프로필에 설치되지 않았거나, 게이트웨이를 다시 시작하지 않았다. 그 프로필을 대상으로 `hermes -p <프로필> plugins list --user`와 `hermes -p <프로필> tools list --platform slack`을 확인하고 게이트웨이를 다시 시작한다.

#### 에이전트가 `browser_vault`가 막혔다고 한다("browser-credentials: browser_vault … is blocked here …" 또는 "설정 오류: … `enabled_stores` …")

"browser-credentials: browser_vault fill is blocked here for a saved login"으로 시작하는 글은 0.7.0의 기본 막기다. 에이전트는 `browser_credentials_login`을 불러야 한다(위 "저장된 로그인으로 로그인하기"). `enabled_stores`를 말하는 글은 그 프로필의 저장 위치 목록에 `hermes_vault`가 없거나 목록이 틀렸다는 뜻이다. "설정 오류"라고 하면 `enabled_stores` 값을 고친다(위 "저장 위치 제한"). 고칠 때까지 그 프로필에서는 저장된 로그인을 쓸 수 없고, 예약 작업도 같다.

#### 로그인이 `refused`로 끝나거나, 대화에 "… 저장된 로그인을 쓰려는 요청을 막았습니다 …"가 나온다

이 대화나 작업에서 그 로그인을 쓸 수 없거나(`scope`), 승인이 거절됐거나 180초 안에 오지 않았거나(`approval_denied`, `approval_timeout`), 그 로그인의 저장 위치가 `enabled_stores`에 없다(`store_disabled`, `config_error`). `!browser-credentials scope`로 쓸 수 있는 곳을, `!browser-credentials log <사이트>`로 거절된 시도를 본 뒤 위 "저장된 로그인을 쓸 수 있는 곳과 승인"대로 바꾼다.

#### Slack에 버튼 대신 링크 주소가 들어간 일반 글 메시지가 왔다

플러그인이 Slack 버튼 메시지를 보내지 못해 일반 글 메시지로 대신 보냈다. 링크는 똑같이 쓸 수 있고, 값은 Slack으로 가지 않는다.

#### Bitwarden이나 Aside의 결과 낱말

에이전트의 결과나 명령의 결과 줄에 아래 낱말 가운데 하나가 붙는다. 줄마다 뜻과 할 일을 적었다.

- Bitwarden `needs_api_key`: Bitwarden CLI가 한 번도 로그인하지 않았고, 개인 API 키가 이 프로필의 키체인 파일에 없다. 링크는 보내지 않았다. 위 "Bitwarden 금고 열기"처럼 에이전트가 두 값을 받게 한다.
- Bitwarden `login_failed`: 개인 API 키로 로그인하지 못했다. 두 키 값과 `bw config server`로 정한 서버 주소를 확인한다.
- Bitwarden `unlock_failed`: Bitwarden이 마스터 비밀번호를 받아들이지 않았거나(사유 `bw_rejected`), Bitwarden CLI가 로그인되어 있지 않았다(사유 `not_logged_in`). `bw_rejected`이면 새 링크를 요청해 마스터 비밀번호를 다시 넣는다. `not_logged_in`이면 다시 요청한다. 다음 호출이 개인 API 키로 먼저 로그인한다.
- Bitwarden `bitwarden_locked`: Bitwarden 금고가 잠겨 있다. 링크를 만들기 전이면 링크를 만들지 않았다. 제출 때 잠겨 있었으면 Bitwarden에 아무것도 쓰지 않았고 요청은 바로 끝났다. 에이전트가 `browser_credentials_unlock`을 `target` `bitwarden`으로 불러 금고를 연 뒤 새 요청을 만든다.
- Bitwarden `bw_not_found`: 이 장비에서 Bitwarden CLI `bw`를 찾지 못했다. `bw`를 설치하거나(위 "필요한 것"), Bitwarden 줄을 빼고 다시 요청한다.
- Bitwarden `bitwarden_backend_off`: Hermes 설정 `vault.bitwarden.enabled`가 Bitwarden을 껐다. Bitwarden 줄을 빼고 다시 요청한다.
- Bitwarden `exists`, `ambiguous`: Aside의 같은 낱말과 뜻이 같다. Bitwarden 금고에 같은 사이트, 같은 아이디의 로그인 항목이 하나 있는데 덮어쓰기를 허용하지 않았거나, 둘 이상 있다. Bitwarden에는 아무것도 쓰지 않았다.
- Bitwarden `bitwarden_unreachable`, `bw_failed`, `bw_timeout`, `unreadable_result`: `bw sync`가 실패했거나, `bw` 명령이 실패하거나 시간을 넘겼거나, `bw`의 답을 읽지 못했다. 쓰기 명령 중에 생긴 `bw_timeout`과 `unreadable_result`는 저장됐는지 모르므로 Bitwarden 금고에서 직접 확인한다.
- Aside `vault_locked`: 저장할 때 Aside 금고가 잠겨 있었고, `aside_password_keychain_item`의 키체인 값으로 열리지 않았거나 그 설정이 없다. Aside 금고에는 아무것도 쓰지 않았다. 켠 다른 저장 위치가 로그인을 받지 못했으면 요청은 바로 끝났다. 금고를 연 뒤(`!browser-credentials aside-unlock`) 새 링크를 요청한다.
- Aside `aside_vault_locked`나 `aside_vault_state_unknown`(또는 답 "Aside 금고가 잠겨 있어 링크를 만들지 않았습니다…"): 링크를 만들기 전의 확인에서 열린 금고 계정이 없어 링크를 만들지 않았다. 금고를 연 뒤(`!browser-credentials aside-unlock`, 또는 에이전트가 `browser_credentials_unlock`을 `target` `aside`로 부름) 다시 요청한다. `aside_busy`: 다른 금고 화면 작업이 끝나지 않았다. 잠시 뒤 다시 요청한다.
- Aside `exists`: 고른 금고 계정에 같은 사이트, 같은 아이디의 항목이 이미 있고, 요청이 덮어쓰기를 허용하지 않았다. Aside 금고에는 아무것도 쓰지 않았다. 그 항목의 비밀번호를 바꾸려면 에이전트에게 덮어써도 된다고 알리고 다시 요청한다.
- Aside `ambiguous`: 고른 금고 계정에 같은 사이트, 같은 아이디의 항목이 둘 이상 있다. Aside 금고에는 아무것도 쓰지 않았다. Aside 금고에서 남는 항목을 지운 뒤 다시 요청한다.
- Aside `unknown`: 플러그인이 시간 안에 Aside 금고에서 이번 저장의 기록을 찾지 못해 로그인이 저장됐는지 알 수 없다. Aside 금고에서 직접 확인한다.
- Aside `aside_not_running`: Aside 앱이 떠 있지 않다. Aside 앱을 연 뒤 다시 요청한다. 플러그인은 Aside 앱을 띄우지 않는다.

#### 평범한 명령이 `browser-credentials:`로 막혔다

저장된 값 읽기 막기(위 "저장된 값을 에이전트가 읽지 못하게 막기")는 값을 내지 않는 명령도 막을 때가 있다. 막힌 명령은 실행되지 않았다. 아래처럼 고쳐 다시 돌린다.

| 막히는 명령 | 고치는 법 |
|---|---|
| 따옴표 안에 읽기 명령 글이 든 `git commit -m '... security find-generic-password -w ...'`와 `echo 'run bw get password x later'` | 글을 파일에 쓰고 `git commit -F <파일>`을 쓴다. `echo`는 그 글을 빼고 쓴다. |
| `~/.hermes/.env.example`을 `cat`으로 읽는 명령처럼, 보호 파일 이름 뒤에 글자가 붙은 파일 | `read_file`로 읽거나, 그 폴더를 `workdir`로 두고 파일 이름 `.env.example`만 `cat`에 넘긴다. `.env.bak`처럼 비밀의 사본일 수 있는 파일은 읽기 전에 사용자에게 묻는다. |
| `cd ~/.hermes && echo vault` | `cd`를 빼거나, `cd` 뒤에 보호 파일 이름을 출력하지 않는다. |
| 여기 문서(`python3 - <<'EOF'`), `bash -c`, `eval` 안에서 보호 경로를 `~/`나 `$HOME`으로 쓴 명령(예: 여기 문서 안의 파이썬이 `~/.hermes/.env`를 여는 꼴). 0.9.1부터 막힌다 | 그 코드를 스크립트 파일로 저장하고 그 파일을 실행한다. 플러그인은 스크립트 파일의 내용을 보지 않는다. 파일이 값을 출력하지 않게 쓴다. |
| `$PROJECT/.env`를 `cat`으로 읽는 명령(그 변수가 Hermes가 도는 환경에 없을 때) | 변수 대신 전체 경로를 쓴다. |
| 보호 경로를 견주는 `git diff --no-index ~/.hermes/.env <다른 파일>` | 내용을 출력하지 않고 견준다: `shasum <파일> <다른 파일>`. |
| 읽기 뒤 파이프 중간에 출력 프로그램이 있는 `security find-generic-password ... -w \| tr -d '\n' \| <프로그램>`, 읽기 뒤 단계를 앞말로 감싼 `security find-generic-password ... -w \| timeout 5 <프로그램>` | 값을 먼저 변수에 담고 넘긴다: `X=$(security find-generic-password ... -w \| tr -d '\n'); <프로그램> <<< "$X"`. |
| 보호 폴더를 가리키는 `git -C ~/.hermes/vault log`처럼 `status`, `rev-parse`, `ls-files` 밖의 `git` 하위 명령 | 보호 폴더에서는 그 세 하위 명령만 쓴다. |

## 개발

테스트는 Hermes에 들어 있는 Python으로 내려받은 폴더에서 실행한다.

```bash
~/.hermes/hermes-agent/.venv/bin/python -m pytest tests -q
```

시험을 돌려도 `~/Library/Keychains`의 실제 키체인 파일은 열지 않는다. 시험마다, 자식 프로세스까지 임시 키체인 폴더를 따로 쓴다.

화면 빌드와 시험은 Node.js 22(`node --version` 출력 `v22.23.1`)와 npm 10.9.8에서 확인했다. 다른 주 버전은 확인하지 않았다. Node.js는 [Node.js 내려받기 페이지](https://nodejs.org/en/download)에서 설치한다.
입력 페이지 화면을 고친 뒤에는 `ui/` 폴더에서 다시 빌드한다. 빌드 결과는 `browser_credentials/static/`에 쓰이고, 이 폴더를 함께 커밋한다.
브라우저 시험은 Playwright로 돌린다. 시험 설정에는 Chromium 두 프로젝트(`chromium-mobile`, `chromium-desktop`)와 WebKit 두 프로젝트가 있다. 아래 명령은 Chromium 두 프로젝트만 돌린다. WebKit 프로젝트는 이 플러그인을 만든 Mac에서 Playwright WebKit이 버튼 클릭을 처리하지 못해 확인하지 못했다.

```bash
cd ui
npm ci
npx playwright install chromium
npm run build
npm run test
npx playwright test --project=chromium-mobile --project=chromium-desktop
```

실제 Tailscale Serve와 Mac 키체인을 거치는 확인 스크립트는 두 개다. 둘 다 가짜 값만 쓰고, 시험이 만든 키체인 항목을 지운다.

- `scripts/real_roundtrip_v2.py`: 실제 입력 페이지 서버, 저장 과정, `/usr/bin/security`로 여섯 가지 저장을 돌린다. Tailscale은 가짜를 쓴다.
- `scripts/live_tailscale_v2.py`: 실제 Tailscale Serve 주소를 거쳐 저장을 돌린다. 플러그인 기본 포트(10000번)에 아무것도 없을 때만 시작하고, 다른 포트는 쓰이고 있어도 그대로 둔다.

git 저장소 구조는 이렇다.
`plugin.yaml`과 `__init__.py`는 Hermes가 플러그인을 불러올 때 읽는 파일이다.
`browser_credentials/`에는 에이전트 도구와 명령 등록, 요청마다 뜨는 입력 페이지 서버, Tailscale Serve 관리, 저장 위치마다의 저장, 감사 로그 코드가 있다.
`browser_credentials/static/`은 빌드된 입력 페이지 화면이고, 그 원본은 `ui/`에 있다.
`tests/`는 Python 테스트이고, `scripts/`는 실제 Tailscale, Mac 키체인, Slack으로 확인할 때 쓴 스크립트다.
`docs/`에는 서버와 화면 사이의 약속(`docs/protocol.md`), Hermes 연동 조사(`docs/integration-notes.md`), 일회용 코드 방식(`docs/otp-code-feasibility.md`)이 있다.

## 라이선스

[MIT](LICENSE)
