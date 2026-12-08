"""Native-auth entry boundary and compatible fail-closed public outcome.

``native_auth_required`` alone is NOT an input capability. The ordinary tool
continues to return denial(). prepare_native() is a private, transient service
API for an explicitly authorized, origin-bound native consumer; it has no secret
argument and does not reuse an ordinary vault request or storage destination.
The current Aside/CoreAuth origin association is unverified and denies before
collection. See docs/native-auth.md for exact implemented and unverified levels.
"""

STATE = "native_auth_required"


def prepare_native(scope, *, backend, capability, **limits):
    """Private service API; no credential argument and no ordinary store route."""
    from .native_consumer import NativeSession
    return NativeSession(scope, backend, capability=capability, **limits)


def denial() -> dict:
    """A deterministic unsupported outcome, before collecting any credential."""
    return {
        "status": "unavailable",
        "reason": "native_input_unsupported",
        "note": (
            "Aside가 macOS 로그인 비밀번호로 인증하는 모드입니다. 금고 비밀번호가 아닙니다. "
            "플러그인은 앱·인증창·로컬 사용자·세션에 묶인 안전한 입력 대상을 검증하지 못하므로 "
            "OS 비밀번호 입력 요청을 만들지 않았습니다. "
            "OS 비밀번호를 채팅이나 금고 비밀번호 입력 페이지에 적지 마세요. "
            "사용자가 직접 macOS 인증을 완료한 뒤 다시 시도하세요."
        ),
    }
