"""Post-implementation safety matrix; not sequential feature RED evidence."""
from __future__ import annotations
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from browser_credentials import native_auth
from browser_credentials.native_consumer import NativeDenied
from browser_credentials.native_ax import AsideOrigin, MacAXBackend
from test_native_consumer import BoundBackend, PUBLIC, envelope, scope
from test_native_consumer_ax import Origin, Probe


class NativeSafetyMatrix(unittest.TestCase):
    def make(self, backend=None, **kw):
        b = backend or BoundBackend()
        return native_auth.prepare_native(scope(), backend=b, capability="native-login-once", **kw), b

    def test_no_valid_origin_denies_before_key_or_page_exists(self):
        with patch('browser_credentials.native_consumer.ServerKey') as key:
            with self.assertRaises(NativeDenied):
                self.make(MacAXBackend(AsideOrigin()))
        key.assert_not_called()

    def test_ordinary_capability_cannot_acquire_native_target(self):
        for capability in (None, "aside_unlock", "bitwarden_unlock", "macos_login_password", True):
            with self.subTest(capability=capability):
                backend = BoundBackend()
                with self.assertRaises(NativeDenied):
                    native_auth.prepare_native(scope(), backend=backend, capability=capability)
                self.assertIsNone(backend.target)
                self.assertEqual(backend.writes, [])

    def test_ordinary_secret_kinds_are_not_routed_to_native_consumer(self):
        for kind in ("aside_unlock", "bitwarden_unlock", "login", "secret", "native_auth_required"):
            with self.subTest(kind=kind):
                s,b = self.make(); opened = s.open()
                result = s.submit(envelope(s, opened, kind=kind))
                self.assertEqual(result["status"], "denied")
                self.assertEqual(b.writes, [])
                self.assertIsNone(s.key)

    def test_scope_and_storage_tampering_never_calls_native_write(self):
        for change in ({"operation_id":"old"}, {"context_id":"wrong"}, {"profile":"other"},
                       {"vault_id":"other"}, {"stores":["keychain"]}, {"password":""},
                       {"password":"x\x00y"}, {"password":"\ud800"}, {"password":"x"*1025},
                       {"password":None}, {"password":123}):
            with self.subTest(change=repr(change)[:80]):
                s,b=self.make(); opened=s.open()
                result=s.submit(envelope(s, opened, **change))
                self.assertEqual(result["status"], "denied")
                self.assertEqual(b.writes, [])
                self.assertTrue(b.closed)
                self.assertIsNone(s.key)

    def test_malformed_envelopes_end_once_without_write_or_retry(self):
        for mutate in (lambda b: b.update(v=2), lambda b: b.update(sid="wrong"),
                       lambda b: b.update(iv="bad"), lambda b: b.update(ciphertext="bad"),
                       lambda b: b.update(client_public_key="bad")):
            s,b=self.make(); opened=s.open(); body=envelope(s,opened); mutate(body)
            self.assertEqual(s.submit(body)["status"], "denied")
            self.assertEqual(s.submit(body)["status"], "rejected")
            self.assertEqual(b.writes, [])

    def test_swapped_or_stale_identity_after_open_denies_before_native_write(self):
        for changes in ({"process_birth":"new"}, {"session_id":"new"}, {"windows":2},
                        {"secure_fields":2}, {"code_identity":"wrong"}, {"uid":os.getuid()+1},
                        {"executable":"/wrong"}, {"console_unlocked":False},
                        {"refs":("replacement-window","replacement-field","replacement-button")}):
            with self.subTest(changes=changes):
                probe=Probe(); backend=MacAXBackend(Origin(),probe=probe)
                s,_=self.make(backend); opened=s.open(); probe.changed=changes
                self.assertEqual(s.submit(envelope(s,opened))["status"], "denied")
                self.assertEqual(probe.writes, [])
                self.assertIsNone(s.key)

    def test_expired_submit_never_reaches_consumer(self):
        now=[0.0]; s,b=self.make(clock=lambda:now[0],ttl=1); opened=s.open(); body=envelope(s,opened)
        now[0]=2.0
        self.assertEqual(s.submit(body)["status"], "denied")
        self.assertEqual(b.writes, [])
        self.assertIsNone(s.key)

    def test_invalid_cancel_does_not_cancel_someone_elses_request(self):
        s,b=self.make(); opened=s.open()
        self.assertEqual(s.cancel("bad")["status"], "rejected")
        self.assertFalse(b.closed)
        self.assertEqual(s.cancel(opened["sid"])["status"], "cancelled")
        self.assertEqual(s.submit(envelope(s,opened))["status"], "rejected")

    def test_concurrent_duplicate_envelope_has_exactly_one_consumer_call(self):
        s,b=self.make(); opened=s.open(); body=envelope(s,opened)
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows=list(pool.map(s.submit,[body,body]))
        self.assertEqual(sorted(r["status"] for r in rows), ["input_delivered","rejected"])
        self.assertEqual(b.writes,[PUBLIC])
        self.assertEqual([r["status"] for r in s.audit], ["created","opened","input_delivered"])

    def test_consumer_exception_never_escapes_to_result_log_or_receipt(self):
        class Broken(BoundBackend):
            def consume(self,target,value, **limits):
                raise RuntimeError(value)
        s,b=self.make(Broken()); opened=s.open()
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            result=s.submit(envelope(s,opened))
        self.assertEqual(result["status"], "denied")
        self.assertNotIn(PUBLIC,repr(result)+repr(s.audit)+out.getvalue()+err.getvalue())
        self.assertTrue(b.closed)
        self.assertIsNone(s.key)

    def test_failed_native_submit_clears_only_original_retained_field(self):
        class FailedPress(Probe):
            def press(self,ref):
                return False
        probe=FailedPress(); s,_=self.make(MacAXBackend(Origin(),probe=probe)); opened=s.open()
        result=s.submit(envelope(s,opened))
        # A non-positive press reply after the write cannot prove the press had no effect: the outcome is
        # cleanup-unknown (never a retryable denial), and the still-owned original field is cleared.
        self.assertEqual(result["status"],"input_cleanup_unknown")
        self.assertEqual(probe.writes,[("field-ref",PUBLIC),("field-ref","")])
        self.assertIsNone(s.key)

    def test_expiry_during_final_native_recheck_prevents_private_write(self):
        now=[0.0]
        class SlowProbe(Probe):
            inspections=0
            def inspect(self,binding):
                row=super().inspect(binding)
                self.inspections += 1
                if self.inspections == 5:
                    now[0] = 2.0
                return row
        probe=SlowProbe()
        s,_=self.make(MacAXBackend(Origin(),probe=probe),clock=lambda:now[0],ttl=1)
        opened=s.open()
        self.assertEqual(s.submit(envelope(s,opened))["status"],"denied")
        self.assertEqual(probe.writes,[])

    def test_actual_temporary_jsonl_receipt_has_nonsecret_native_provenance(self):
        from browser_credentials.audit import append_jsonl
        s,b=self.make(); opened=s.open(); result=s.submit(envelope(s,opened))
        with tempfile.TemporaryDirectory(prefix="native-consumer-audit-",dir=os.environ["TMPDIR"]) as folder:
            path=Path(folder)/"receipt.jsonl"
            for row in s.audit:
                append_jsonl(path,row)
            text=path.read_text(); rows=[json.loads(line) for line in text.splitlines()]
            self.assertNotIn(PUBLIC,text)
            self.assertNotIn("ciphertext",text)
            self.assertNotIn(opened["sid"],text)
            self.assertEqual(rows[-1]["request_id"],result["request_id"])
            self.assertEqual(rows[-1]["via"],"native_private_link")
            self.assertEqual(rows[-1]["provenance"],"fixture-owned-child")
            self.assertEqual(rows[-1]["kind"],"macos_login_password")
            self.assertEqual(path.stat().st_mode & 0o777,0o600)


if __name__ == "__main__":
    unittest.main()
