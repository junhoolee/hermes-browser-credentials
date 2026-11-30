"""docs/protocol.md says what the code does after the review fixes of card t_e5f5a534 (P2, P5)."""

from pathlib import Path

DOC = (Path(__file__).resolve().parent.parent / "docs" / "protocol.md").read_text(encoding="utf-8")


def test_the_keychain_store_is_the_profile_file_or_the_login_keychain():
    assert ("`keychain`은 macOS 키체인이다. 플러그인 전용 항목은 프로필별 키체인 파일(`hermes-<프로필>.keychain-db`)에 있고, "
            "허용 목록 항목은 로그인 키체인에 있다.") in DOC
    assert "이 Mac의 기본(login) 키체인이다" not in DOC


def test_the_overwrite_warning_is_above_the_send_button_with_the_store_name():
    row = next(line for line in DOC.splitlines()
               if line.startswith("| API 키, 비밀번호 |") and "`overwrite_allowed`가 참" in line)
    assert "그 줄에 \"덮어씁니다\" 경고" not in row
    assert "보내기 버튼 바로 위" in row and "저장 위치 이름" in row
    assert "설정 파일(.env): 이 변수에는 이미 값이 있습니다." in row and "Mac 키체인: 이 이름의 항목에 이미 값이 있습니다." in row


def test_the_password_help_says_going_back_to_the_profile_name():
    row = next(line for line in DOC.splitlines() if line.startswith("| 키체인 비밀번호 바꾸기 | 새 비밀번호를 정하는 칸 옆 |"))
    assert "비밀번호를 프로필 이름으로 되돌리면 잠겨도 Hermes가 다시 스스로 연다" in row


def test_the_lock_setting_is_also_applied_when_the_unlock_tool_meets_an_open_file():
    assert "잠금 해제 도구가 이미 열린 파일을 만났을 때(11.5절)" in DOC
