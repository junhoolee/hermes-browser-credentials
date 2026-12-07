# Native 0.7 F1/F2 소비 경계 수정

이 문서는 로컬 F1/F2 수정 계약이다. 실제 인증 성공·제품 승인·운영 배포를 의미하지 않는다.

서버는 immutable descriptor/request ID를 그대로 유지한다. `submit_native`가 capture/wrapper 잔여 수명과 **실제로 열린** `opened_at + submit_ttl`의 최솟값을 소비 시점의 deadline으로 전달한다. private `consume(password, confirmation, *, deadline, authorized)`의 추가 인자는 같은 서버 프로세스 안에서만 전달하며 HTTP/공개 schema/IPC는 바꾸지 않는다. `authorized`는 원 요청자/ID, saving 상태, deferred 취소·만료 및 private 수명을 재검사한다.

기존 AX backend는 원 retained target을 재검사한 다음 write 전과 write 뒤 press 직전에 권한·deadline을 검사한다. 시간이 지나거나 철회되면 새 press를 하지 않는다. 이미 write한 뒤의 중단은 pre-input 거절로 표시하지 않는다. 원 refs의 소유권을 잃었거나 확인할 수 없으면 나중에 회복해도 blind clear하지 않는다. 여전히 소유한 원 field만 정리하며 AXValue/길이 readback, 다른 창 재탐색, focus/좌표 fallback은 없다.

write/press 호출 뒤의 예외·비긍정 응답은 효과가 없었다는 증거가 아니다. 성공한 clear도 이미 발생한 인증 action을 되돌리지 않는다. 이 경우 `NativeCleanupUnknown` → terminal `result_unknown` / `input_cleanup_unknown`으로 끝내고 키·lease·refs를 폐기한다. 자동 재시도는 하지 않는다. 확실한 pre-write 거절과 정상 affirmative write/press/clear 대조군은 유지한다.

## 회귀 결과의 범위

F1 RED → GREEN 뒤에 F2 RED → GREEN을 실행했다. 별도 negative-ack RED → GREEN도 남겼다. 실제 server/default adapter/product WebCrypto와 공개 합성 OS seam을 사용한다. 원 독립 반례는 assertions를 바꾸지 않고 import A만 후보 tree로 바꿔 재실행한다.

backend fake consumer 2파일만 새 keyword 인자를 받아 검사하도록 적응했다. native_adapter의 기존 write/press 오류→denied 기대 2 method는 새 truthfulness 계약에 맞춰 unknown으로 바꿨으며 원 실패 로그를 보존했다. 일반 거절·정리·비노출 assertions는 유지한다.

**Frozen oracle은 바꾸지 않았다.** shared backend의 안전한 unknown 분류 때문에 아래 과거 denied 기대가 충돌한다. 원 baseline 68 PASS와 후보 66 PASS / 2 FAIL(method 기준; 실패 assertion 5개)을 구분한다. 이는 후보의 새 회귀 실패이며 전체 suite PASS가 아니다.

`test_native_consumer_cleanup.CleanupSecurityTests.test_partial_os_failures_still_clear_only_while_owned`: clear 성공 뒤 write/press 오류를 denied로 기대하는 subcase 4개.

`test_native_consumer_safety.NativeSafetyMatrix.test_failed_native_submit_clears_only_original_retained_field`: press False를 denied로 기대하는 1개.

원 `qa/run_qa.py`의 Result는 subtest 실패 method를 rows에 넣지 않아 `population_not_fully_accounted`로 끝났다. 제품/QA 파일을 수정하지 않은 별도 evidence observer가 실행된 68 method를 한 번씩 집계한다.

원 QA는 소스·이미지 helper·assertions를 보존했다. 새 private consume keyword를 모르는 원 fake seam은 5 FAIL이다. evidence에만 둔 signature-only wrapper로 원 consume 본문을 그대로 호출한 결과는 기존과 같은 48 PASS / 3 FAIL이다. 이 overlay는 실제 제품/브라우저 검증이 아니며 원 QA source의 성공으로 주장하지 않는다. 원 환경 미지정 첫 실행의 prerequisite 실패도 로그에 남긴다.

전체 UI build/offline320은 이번에 재실행하지 않았다. UI/static/crypto/policy/saved-login 불변 hash와 종전 증거를 구분한다. 실제 브라우저·PNG decode·CSP·계정·OS 인증·운영 설치·외부 발송은 실행하지 않았다.

상세 SHA/tree/clean/diff/file hashes, commands/rc, 실패 ID와 NOT_RUN은 task evidence의 HANDOFF.ko.md와 RECEIPT.json에 있다.
