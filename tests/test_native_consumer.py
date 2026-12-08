"""Private native service tests. PUBLIC values; no real OS authentication."""
from __future__ import annotations

import json
import os
import unittest
from dataclasses import replace
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from browser_credentials import native_auth
from browser_credentials.crypto import b64u_decode, b64u_encode
from browser_credentials.config import HKDF_INFO

PUBLIC = "PUBLIC-NATIVE-CONSUMER-SENTINEL"


class BoundBackend:
    """Deterministic native boundary, NOT real AX. Joined HTTP/AX is separate."""
    def __init__(self):
        self.writes = []
        self.closed = False
        self.target = None

    def acquire(self, operation_id, scope):
        from browser_credentials.native_consumer import Target
        self.target = Target(operation_id=operation_id, context_id=scope.context_id,
                             pid=4242, process_birth="birth", executable="/fixture/native",
                             code_identity="fixture-code", uid=os.getuid(), session_id="console-1",
                             window_id="window-1", field_id="field-1", provenance="fixture-owned-child")
        return self.target

    def revalidate(self, target):
        return target == self.target and not self.closed

    def consume(self, target, value, *, deadline, clock):
        if not self.revalidate(target) or clock() >= deadline:
            return False
        self.writes.append(value)
        return True

    def close(self):
        self.closed = True


def scope():
    from browser_credentials.native_consumer import Scope
    return Scope(profile="test-profile", context_id="test-origin-context", vault_id="1234abcd")


def envelope(session, opened, *, kind="macos_login_password", value=PUBLIC, **over):
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64u_decode(opened["server_public_key"]))
    sid = b64u_decode(opened["sid"])
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=sid, info=HKDF_INFO).derive(private.exchange(ec.ECDH(), peer))
    iv = os.urandom(12)
    payload = dict(kind=kind, operation_id=session.operation_id, context_id=session.scope.context_id,
                   profile=session.scope.profile, vault_id=session.scope.vault_id, password=value)
    payload.update(over)
    ciphertext = AESGCM(key).encrypt(iv, json.dumps(payload).encode(), session.aad)
    return dict(v=1, sid=opened["sid"], client_public_key=b64u_encode(public), iv=b64u_encode(iv), ciphertext=b64u_encode(ciphertext))


class NativeConsumerTests(unittest.TestCase):
    def test_preflight_rejects_scope_and_identity_mismatch_before_open(self):
        from browser_credentials.native_consumer import NativeDenied
        changes = ({"operation_id": "stale"}, {"context_id": "other-context"},
                   {"uid": os.getuid() + 1}, {"pid": 0}, {"code_identity": ""},
                   {"session_id": ""}, {"process_birth": ""}, {"window_id": ""},
                   {"field_id": ""}, {"provenance": "app-label-only"})
        for change in changes:
            with self.subTest(change=change):
                class Wrong(BoundBackend):
                    def acquire(self, operation_id, sc):
                        target = super().acquire(operation_id, sc)
                        self.target = replace(target, **change)
                        return self.target
                backend = Wrong()
                with self.assertRaisesRegex(NativeDenied, "native_target_unverified"):
                    native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
                self.assertEqual(backend.writes, [])
                self.assertTrue(backend.closed)

    def test_cancellation_discards_keys_and_blocks_later_submission(self):
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
        opened = session.open()
        body = envelope(session, opened)
        self.assertEqual(session.cancel(opened["sid"])["status"], "cancelled")
        self.assertEqual(session.submit(body)["status"], "rejected")
        self.assertEqual(backend.writes, [])
        self.assertIsNone(session.key)
        self.assertTrue(backend.closed)
        self.assertEqual([r["status"] for r in session.audit], ["created", "opened", "cancelled"])

    def test_expired_idle_request_drops_key_and_closes_native_backend(self):
        now = [10.0]
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once", clock=lambda: now[0], ttl=5)
        session.open()
        now[0] = 15.0
        self.assertEqual(session.tick()["status"], "expired")
        self.assertIsNone(session.key)
        self.assertTrue(backend.closed)
        self.assertEqual(backend.writes, [])

    def test_open_recheck_exception_never_escapes_with_backend_details(self):
        from browser_credentials.native_consumer import NativeDenied
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
        def broken(_target):
            raise RuntimeError("PUBLIC-EXCEPTION-DETAIL")
        backend.revalidate = broken
        with self.assertRaises(NativeDenied) as failure:
            session.open()
        self.assertNotIn("PUBLIC-EXCEPTION-DETAIL", str(failure.exception))
        self.assertIsNone(session.key)
        self.assertTrue(backend.closed)

    def test_invalid_scope_or_lifetime_is_rejected_before_target_acquisition(self):
        from browser_credentials.native_consumer import NativeDenied, Scope
        class Counted(BoundBackend):
            calls = 0
            def acquire(self, operation_id, scope):
                self.calls += 1
                return super().acquire(operation_id, scope)
        for sc, ttl in ((Scope('', 'context', 'vault'),60), (Scope('test','', 'vault'),60),
                        (scope(), float('nan')), (scope(), float('inf')), (scope(), -1),
                        (scope(), True), (scope(), '60')):
            with self.subTest(scope=sc, ttl=ttl):
                backend = Counted()
                with self.assertRaises(NativeDenied):
                    native_auth.prepare_native(sc, backend=backend, capability="native-login-once", ttl=ttl)
                self.assertEqual(backend.calls, 0)

    def test_plaintext_or_storage_fields_in_outer_envelope_are_rejected(self):
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
        opened = session.open()
        body = envelope(session, opened)
        body['password'] = PUBLIC
        self.assertEqual(session.submit(body)['status'], 'denied')
        self.assertEqual(backend.writes, [])

    def test_malformed_consumer_success_marker_is_not_delivery(self):
        class Malformed(BoundBackend):
            def consume(self,target,value, **limits):
                return "true"
        backend=Malformed()
        session=native_auth.prepare_native(scope(),backend=backend,capability="native-login-once")
        opened=session.open()
        self.assertEqual(session.submit(envelope(session,opened))["status"],"denied")
        self.assertIsNone(session.key)

    def test_unknown_pre_submit_revalidation_never_reaches_consumer(self):
        backend=BoundBackend()
        session=native_auth.prepare_native(scope(),backend=backend,capability="native-login-once")
        opened=session.open()
        backend.revalidate=lambda target: "unknown"
        self.assertEqual(session.submit(envelope(session,opened))["status"],"denied")
        self.assertEqual(backend.writes,[])

    def test_private_native_request_consumes_encrypted_value_without_returning_it(self):
        backend = BoundBackend()
        session = native_auth.prepare_native(scope(), backend=backend, capability="native-login-once")
        opened = session.open()
        result = session.submit(envelope(session, opened))
        self.assertEqual(result["status"], "input_delivered")
        self.assertEqual(backend.writes, [PUBLIC])
        self.assertTrue(backend.closed)
        self.assertNotIn(PUBLIC, repr(result) + repr(session) + repr(session.audit))
        self.assertEqual(result["via"], "native_private_link")
        self.assertEqual(result["request_id"], session.request_id)
        self.assertEqual(opened["kind"], "macos_login_password")
        self.assertIn("금고 비밀번호가 아닙니다", opened["label"])
        self.assertIsNone(session.key)


if __name__ == "__main__":
    unittest.main()
