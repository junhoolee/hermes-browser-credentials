# 원창 종료와 입력 정리의 판정 (한정 수리)

## 재현과 한계

기준 `79dfd46aa3a447364dc8b8beb41bebe5e790a6af`에서 공개 시험값과 synthetic OS seam을 사용해 기존 RequestSpec 직렬화→ServerContext→실제 WebCrypto→default NativeDelivery→_HumanBackend→MacAXBackend.consume 경로를 실행했다. write/press가 각각 정확한 True로 응답한 후 원창이 닫히면 마지막 revalidate가 False여서 finally에서 NativeCleanupUnknown이 발생한다. 이 재현의 stage trace는 원 live 사건의 trace가 아니다. 실제 사건에는 write/press 내부 ack trace가 없으므로 실제 UNKNOWN의 원인까지 확정하지 않는다.

## 추가되는 좁은 예외

일반 MacAXBackend의 clear-required 계약은 그대로다. human-confirmed private backend만 다음 모두를 만족할 때 입력 전달 완료를 반환할 수 있다.

1. write와 press가 각각 `is True`로 ack됨. write 후 소유권 검사가 한 번이라도 실패했다면 예외 불가.
2. final revalidate가 **성공한 exact-PID window enumeration에서 원창이 없음**으로 실패함. 임의 inspect 예외는 불가.
3. process PID/UID/birth/executable/running code identity 및 unlocked console/session/trust/Apple renderer가 descriptor와 일치함.
4. 같은 PID의 AXWindows가 실제 빈 배열로 조회됨. 원래 보유한 window ref의 AXRole 조회가 정확한 `kAXErrorInvalidUIElement(-25202)`이고 반환 객체가 없음. 이어 두 번째 AXWindows도 빈 배열이며 process/session/trust가 다시 일치함.
5. 이 검사 전후에도 요청이 유효하고 최소 만료 시각 전임. teardown/release 실패가 없음.

어느 조건이든 불명/실패면 UNKNOWN. 창 ID만 사라짐, 원창 ref가 여전히 유효함, NoValue/Unsupported/CannotComplete/null success, 권한/console/PID birth/UID 변경, query 오류, 다른 창이 있거나 검사 중 새 창/원창이 돌아온 경우는 성공 아님. 새 창/필드 트리를 탐색하거나 값/길이를 읽거나 입력/clear하지 않는다. 원창 확인을 위한 기존 window-number enumeration은 기존 revalidate 경로이며, 새 proof는 빈 window 목록과 원래 보유한 window ref만 사용한다. 프로세스 자체 종료는 PID exit와 query 실패를 확실히 구분하는 계약이 없으므로 현재 지원하지 않는다.

## private receipt와 외부 상태

정상 clear 경로의 기존 private result는 변경하지 않는다. 새 경로만 `input_delivered_target_destroyed`와 `write_acknowledged/press_acknowledged/original_target_destroyed=True`를 갖는 정확한 5개 키의 private receipt를 낸다. server는 각 flag가 `is True`여야 받아들인다(1/1.0 불가). 외부 상태는 기존 `input_delivered/delivered`로 유지하고 `native_cleanup: original_target_destroyed`를 덧붙인다. clear를 실행하지 않았으므로 cleared=true를 만들지 않는다. 인증 성공/금고 잠금 해제의 증거가 아니며 `authentication_verified`를 true로 설정하지 않는다. 기존 UI 전달 완료 문구도 인증 성공을 뜻하지 않는다고 명시하므로 UI/crypto/CSP/static은 변경하지 않았다.

F2(press 효과 뒤 오류 응답)는 창이 실제 파괴됐더라도 press ack가 없으므로 UNKNOWN/no-retry다. F1, partial write, 소유권 상실 후 refs 회복, clear 실패, 손상된 receipt/확인 flag, 취소·만료는 기존 계약을 보존한다. 새 예외는 현재 창이 교체된 실제 사건을 소급 성공으로 바꾸지 않으며, 같은 PID에 교체 창이 남는 경우도 보수적으로 UNKNOWN을 유지한다.

## 검증 범위

두 sequential slice의 RED→GREEN과 추가 회귀행렬은 분리 기록한다. pytest는 critical/integration/backend/native_adapter 디렉터리만 실행하며 `tests/conftest.py`는 실행/우회/수정하지 않는다. 별도 bounded callable runner로 target-end 전체를 재실행한다. 원 ordinary/F1/F2 oracle의 assertions는 byte 보존하고 import 경로만 task-owned evidence로 바꿔 기준/후속 양쪽에서 실행한다. frozen/QA의 실패는 제거하지 않는다. 실 계정/실 OS UI/실 암호/운영 설치/권한/외부 게시 시험은 수행하지 않는다.
