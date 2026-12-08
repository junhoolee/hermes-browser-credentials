"""Private, transient native input specialization of the one-time ECDH protocol.

Not a store, a RequestSpec kind, or a tool accepting a password. Only a trusted
in-process origin adapter can provide a native backend. The existing ordinary
request/server and its parent-code delivery channel are deliberately not used.
"""
from __future__ import annotations

import json
import math
import re
import os
import threading
import time
import uuid
from dataclasses import dataclass

from .crypto import ServerKey, b64u_decode, b64u_encode
from .lifecycle import Lifecycle

KIND = "macos_login_password"
CAPABILITY = "native-login-once"
LABEL = "Mac 로그인 비밀번호 — 금고 비밀번호가 아닙니다. 저장하지 않고 이 인증창에 한 번만 입력합니다."


class NativeDenied(Exception):
    """Fixed nonsecret reason only; never wrap a backend exception."""


class NativeCleanupUnknown(NativeDenied):
    """Input may have occurred; clearing the retained field is unconfirmed."""


@dataclass(frozen=True)
class Scope:
    profile: str
    context_id: str
    vault_id: str


@dataclass(frozen=True)
class Target:
    operation_id: str
    context_id: str
    pid: int
    process_birth: str
    executable: str
    code_identity: str
    uid: int
    session_id: str
    window_id: str
    field_id: str
    provenance: str


class NativeSession:
    """One private request; never returns a credential to a parent/model channel."""
    def __init__(self, scope, backend, *, capability, clock=time.monotonic, ttl=60):
        if (type(capability) is not str or capability != CAPABILITY or type(scope) is not Scope
                or not all(type(v) is str and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", v)
                           for v in (scope.profile, scope.context_id, scope.vault_id))
                or type(ttl) not in (int, float) or not math.isfinite(ttl) or not 1 <= ttl <= 120):
            raise NativeDenied("native_capability_required")
        self.scope = scope
        self.backend = backend
        self.operation_id = uuid.uuid4().hex
        self.request_id = uuid.uuid4().hex
        self.aad = ("native-login-once:" + self.request_id).encode()
        self.clock = clock
        self.expires = clock() + min(max(ttl, 1), 120)
        self.lock = threading.RLock()
        self.key = None
        self.audit = []
        try:
            self.target = backend.acquire(self.operation_id, scope)
            if not self._valid_target(self.target) or backend.revalidate(self.target) is not True:
                raise NativeDenied("native_target_unverified")
        except Exception:
            self._close_backend()
            raise NativeDenied("native_target_unverified") from None
        self.lc = Lifecycle(clock, open_ttl=min(ttl, 120), submit_ttl=min(ttl, 120))
        self.key = ServerKey()
        self._event("created")

    def _valid_target(self, target):
        return (type(target) is Target
                and target.operation_id == self.operation_id
                and target.context_id == self.scope.context_id
                and type(target.pid) is int and target.pid > 0
                and type(target.uid) is int and target.uid == os.getuid()
                and target.provenance in ("origin-bound-ax", "fixture-owned-child")
                and all(type(getattr(target, k)) is str and 0 < len(getattr(target, k)) <= 4096
                        for k in ("process_birth", "executable", "code_identity", "session_id", "window_id", "field_id")))

    def __repr__(self):
        return f"NativeSession(request_id={self.request_id}, kind={KIND})"

    def _event(self, status):
        row = dict(status=status, request_id=self.request_id, operation_id=self.operation_id,
                   kind=KIND, via="native_private_link", profile=self.scope.profile,
                   target_pid=self.target.pid, provenance=self.target.provenance)
        self.audit.append(row)
        return dict(row)

    def _close_backend(self):
        try:
            self.backend.close()
        except Exception:
            pass

    def _finish(self, status):
        self.key = None
        self._close_backend()
        return self._event(status)

    def page_allowed(self):
        with self.lock:
            self.tick()
            if self.lc.is_terminal:
                return False
            try:
                valid = self.backend.revalidate(self.target) is True
            except Exception:
                valid = False
            if not valid:
                self.lc.abort("failed", "native_target_unverified")
                self._finish("denied")
            return valid

    def open(self):
        with self.lock:
            try:
                verified = self.backend.revalidate(self.target) is True
            except Exception:
                verified = False
            if self.clock() >= self.expires or not verified or self.lc.is_terminal or self.key is None:
                self.lc.abort("failed", "native_target_unverified")
                if self.key is not None:
                    self._finish("denied")
                raise NativeDenied("native_target_unverified") from None
            sid = os.urandom(32)
            self.lc.open(sid)
            self._event("opened")
            return dict(v=1, request_id=self.request_id, operation_id=self.operation_id,
                        kind=KIND, label=LABEL, sid=b64u_encode(sid),
                        server_public_key=self.key.public_b64, profile=self.scope.profile,
                        context_id=self.scope.context_id, vault_id=self.scope.vault_id)

    def tick(self):
        with self.lock:
            if not self.lc.is_terminal and self.clock() >= self.expires:
                self.lc.abort("expired", "native_lifetime_passed")
                return self._finish("expired")
            return dict(status=self.lc.state, request_id=self.request_id)

    def cancel(self, sid):
        with self.lock:
            try:
                self.lc.cancel(b64u_decode(sid, length=32))
            except Exception:
                return dict(status="rejected", request_id=self.request_id)
            return self._finish("cancelled")

    def submit(self, body):
        value = payload = plain = None
        with self.lock:
            if self.lc.is_terminal:
                return dict(status="rejected", request_id=self.request_id)
            try:
                if type(body) is not dict or set(body) != {"v", "sid", "client_public_key", "iv", "ciphertext"}:
                    raise NativeDenied("invalid_native_payload")
                self.lc.check_submit(b64u_decode(body.get("sid"), length=32))
                if self.clock() >= self.expires or self.backend.revalidate(self.target) is not True:
                    raise NativeDenied("native_target_unverified")
                if body.get("v") != 1:
                    raise NativeDenied("invalid_native_payload")
                public = b64u_decode(body.get("client_public_key"), length=65)
                iv = b64u_decode(body.get("iv"), length=12)
                self.lc.mark_seen(public, iv)
                plain = self.key.decrypt(public, b64u_decode(body["sid"], length=32), iv,
                                         b64u_decode(body.get("ciphertext")), self.aad)
                payload = json.loads(plain)
                required = {"kind", "operation_id", "context_id", "profile", "vault_id", "password"}
                if not isinstance(payload, dict) or set(payload) != required:
                    raise NativeDenied("invalid_native_payload")
                expected = dict(kind=KIND, operation_id=self.operation_id, context_id=self.scope.context_id,
                                profile=self.scope.profile, vault_id=self.scope.vault_id)
                if any(payload[k] != v for k, v in expected.items()):
                    raise NativeDenied("native_scope_mismatch")
                value = payload["password"]
                if not isinstance(value, str) or not value or len(value) > 1024 or "\x00" in value:
                    raise NativeDenied("invalid_native_payload")
                value.encode("utf-8", "strict")
                if self.backend.consume(self.target, value, deadline=self.expires, clock=self.clock) is not True:
                    raise NativeDenied("native_input_failed")
                self.lc.succeed("delivered")
                return self._finish("input_delivered")
            except NativeCleanupUnknown:
                self.lc.abort("failed", "native_cleanup_unknown")
                return self._finish("input_cleanup_unknown")
            except Exception:
                self.lc.abort("failed", "native_submit_stopped")
                return self._finish("denied")
            finally:
                value = payload = plain = None
