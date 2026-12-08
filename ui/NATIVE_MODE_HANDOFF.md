# Native Mac password UI — 전체 App 빌드 인계

> **범위 고정:** 이 결과는 454 기반 OLD source의 UI/build 호환 근거이며 upstream 0.7.0 최종 PASS가 아닙니다. 부모가 전달한 upstream main `5a081dbdf2af83b76e395fab3ac1be5868148663`과의 차이는 별도 담당 검토 대상입니다. 이 worker는 reset/rebase/생산 의존성 변경/운영 업데이트를 하지 않았으며 추가 개선 없이 현 후보를 인계합니다.

## 현재 판정

- NEW `R/reuse-ui-build`, 고정 부모 `45458317bfcf2a3cd485324fa79fe290e62ff1c6`의 후속입니다. 이전 `R/reuse-ui`와 증거는 보존했습니다.
- **실제 기존 React App의 `npm run build` (`tsc -b && vite build`) 성공, `browser_credentials/static/**` 재생성 완료.** 별도 component slice를 전체 App으로 부르지 않습니다.
- 전체 허용 Vitest/오프라인 DOM population과 타입 검사 통과. 실제 브라우저·PNG 디코딩·합쳐진 Python backend/native adapter·실제 인증은 **NOT_RUN**이며 제품 인수 완료가 아닙니다.
- 정확한 commit/입력·출력·patch SHA-256, 명령/종료코드/원출력/전체 test ID는 `R/evidence/reuse-team/ui-build/{COMMIT,VERIFY,BUILD_HASHES,TEST_COMPARISON}.json`에 있습니다.

## 의존성과 범위

- 실제 원본 lockfile의 root 선언 일치·공식 public registry URL·SHA-512 SRI 구조를 먼저 확인하고 **`npm ci --ignore-scripts` 1회로 원래 고정 의존성 설치에 성공**했습니다. 버전 대체·다운그레이드·가짜 패키지·이전 symlink 재사용 없음.
- fresh task-local HOME/npm user+global config/cache를 사용했고, 상속된 인증/npm 환경은 전달하지 않았습니다. 운영 설정·전역 설치·다른 프로필 변경 없음. install lifecycle은 전부 비활성화했으며 build/test에 별도 lifecycle 실행이 필요하지 않았습니다.
- 개발 시험에만 `jsdom=26.1.0`, `@types/jsdom=21.1.7`을 정확한 버전으로 추가했습니다. 기존 DOM fixture 실행과 새 offline 타입 검사에 필요합니다. 기존 고정 package entry의 버전·resolved·integrity는 바꾸지 않았고 원래 의존성 문서 validator도 그대로입니다. 문서에 두 항목만 추가했습니다.
- product 변경은 `NativePasswordForm.tsx`의 이미지 표현/정리와 실제 생성 static뿐입니다. `crypto.ts`, 원래 crypto/hash/confirmation/loaded/no-retry/no-password assertions, Python/CSP/backend/notify/AX/testhelper는 변경하지 않았습니다.

## CSP 수정: 헤더 확대 없음

- 기존 `config.py`의 `img-src 'self' data:`를 그대로 유지합니다. **이전 blob: 허용 요청은 폐기**합니다.
- 실제 form을 렌더링하는 policy/parser/DOM 회귀에서 원래 objectURL이 CSP에 막힘을 먼저 확인했습니다(실패 `08-csp-red`, 원출력 보존). jsdom이 CSP를 실제 실행한 것이 아닙니다.
- no-store로 받은 PNG의 시그니처와 SHA-256을 검증하고 **그 정확한 bytes**를 `data:image/png;base64,`로 인코딩해 같은 form의 `<img>`에 표시합니다. 추가 refetch/헤더/API/암호 방식은 없습니다.
- load/complete/naturalWidth가 확인되기 전에는 password input이 없습니다. submit에서 소스·요청/preview identity·deadline을 재검사합니다. 불일치·decode error·취소·만료·제출·unmount에서는 input을 비우고 이미지 src를 제거합니다. DOM fixture에서 detached input/image 정리도 검사합니다. JS 문자열·브라우저 메모리의 확정 zeroization은 주장하지 않습니다.

## 유지한 wire/암호/사람 확인

- Open `target.native={app_name,preview_id,preview_sha256,preview_path:'api/native-preview'}`, `stores=[]`, `profile_editable=false` 그대로.
- 평문은 정확히 `{kind:'macos_login_password',password,preview_id,preview_sha256,human_confirmed:true}`이며 숫자 confirmation·store/profile/임의 target은 허용하지 않습니다.
- 기존 byte-unchanged `encryptSubmission`의 ECDH/HKDF/AES-GCM과 `api/open`, `api/submit`, `api/cancel`을 사용합니다. 앱 이름/입력 전 이미지를 본 사람의 submit 자체가 확인이며 별도 승인 화면/저장 경로/자동 재시도는 없습니다.
- `delivered + native_window`는 전달일 뿐 인증 성공이 아닙니다. submit 후 정리 미확인·응답 유실·replay·잘못된 응답/보통 retryable error도 native에서는 terminal `result_unknown`으로 끝납니다. 이미 입력됐을 수 있다는 안내와 자동 재전송 금지를 표시합니다.

## 실제 전체 산출물 검증과 한계

- `offline/native-app-generated.test.ts`는 Vite가 생성한 실제 `static/index.html`의 JS entry를 읽어 전체 App을 실행합니다. 모드 선택 → preview → 기존 form/actions → 실제 암호 envelope → 기존 API → Done/End/aria-live까지 연결합니다.
- peer는 **명시된 in-memory wire-contract fixture**이며 독립 WebCrypto 복호화로 정확한 평문/암호화 HTTP body/one-shot을 확인합니다. 공개 합성 PNG만 사용하고 load/naturalWidth는 모사합니다. 실제 ASGI/backend/native adapter가 연결됐다는 증거는 아닙니다.
- 전체 built App native 18 cases, 원래 8모드 렌더링+실제 OTP 암호 전송 9 controls, native source 17 cases와 원래 source 전체를 포함해 **310/310 PASS**. 기본 `npm test` **266/266 PASS**. 두 수치는 중복 population이므로 합산하지 않습니다.
- 정확한 454 immutable archive를 같은 실제 의존성/Vitest runtime으로 실행하면 원래 offline **289/289 PASS**. 이전 5개 import-blocked suites는 이제 실제 의존성으로 실행돼 통과했습니다. 초기 archive 누락·test fixture 오판·문서 갱신 전 실패도 증거에서 삭제하지 않았습니다.
- `npm run typecheck:tests`, `tsc -p tsconfig.offline.json`, 전체 App build의 tsc 모두 통과.
- 원래 ordinary OTP control의 detached input zeroization은 여전히 주장하지 않습니다. visible form 종료/암호 envelope/전달 control이며 기존 동작은 고치지 않았습니다. native detached input 비우기는 별도 검증입니다.

## 재실행 (owned ui/)

```sh
# 설치는 반드시 승인된 task-local cache/config/HOME + public registry로만 수행.
# 증거 run.py는 상속 auth/npm config를 제거하고 해당 경계를 명시합니다.
npm run build
npm test
npm run typecheck:tests
node node_modules/typescript/bin/tsc -p tsconfig.offline.json
node node_modules/vitest/vitest.mjs run --config vitest.offline.config.ts
```

## 통합 담당자 연결점 / NOT_RUN

- 이 tree의 부모 454는 UI-only입니다. 다른 owner의 backend/native/QA commit을 읽거나 합치지 않았습니다.
- 부모는 자신의 통합 tree에서 이 commit의 실제 static을 사용하고, 동일 token prefix의 request-bound PNG endpoint와 실제 open/decrypt/cancel/native_factory를 연결해 실제 HTTP를 검증해야 합니다. fixture PASS를 joined backend PASS로 승격하지 마세요.
- 실제 browser CSP enforcement/PNG decode/레이아웃, live backend/native window/AX, 실제 screenshot/비밀번호/로그인/잠금 해제, 전수 Python pytest, 배포·운영 플러그인 설치는 **NOT_RUN**입니다. 이 worker가 추가 실행·publish·새 agent를 예약하지 않습니다.
