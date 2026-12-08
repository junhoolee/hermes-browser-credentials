"""Native adapter policy tests; deterministic snapshots, not live AX evidence."""
import os
import unittest
from dataclasses import replace
from browser_credentials import native_auth
from test_native_consumer import scope


class Origin:
    def bind(self, operation_id, scope):
        return dict(pid=4242, executable="/fixture/native", code_identity="fixture-code",
                    context_id=scope.context_id, operation_id=operation_id,
                    window_id="nonce-window", field_id="nonce-field", button_id="nonce-button",
                    provenance="fixture-owned-child")
    def revalidate(self, binding):
        return True
    def close(self):
        pass


class Probe:
    def __init__(self):
        self.changed = {}
        self.writes = []
        self.refs = ("window-ref", "field-ref", "button-ref")
    def inspect(self, binding):
        row = dict(pid=4242, process_birth="birth", executable="/fixture/native", code_identity="fixture-code",
                   uid=os.getuid(), session_id="console-1", console_unlocked=True, trusted=True,
                   windows=1, secure_fields=1, buttons=1, field_secure=True, field_enabled=True,
                   value_settable=True, refs=self.refs)
        row.update(self.changed)
        return row
    def same(self, a, b):
        return a == b
    def write(self, ref, value):
        self.writes.append((ref, value)); return True
    def press(self, ref):
        return True
    def close(self):
        pass


class NativeBackendTests(unittest.TestCase):
    def test_native_bridge_cf_string_roundtrip_is_private_and_transient(self):
        import sys
        if sys.platform != "darwin":
            self.skipTest("macOS bridge")
        from browser_credentials.native_ax_bridge import AXProbe
        bridge = AXProbe()
        try:
            ref = bridge.string("PUBLIC-CF-SENTINEL")
            self.assertEqual(bridge.text(ref), "PUBLIC-CF-SENTINEL")
            self.assertNotIn("PUBLIC-CF-SENTINEL", repr(bridge))
        finally:
            bridge.close()
        self.assertEqual(bridge.refs, [])

    def test_real_inspector_uses_unique_secure_descendant_without_value_reads(self):
        from browser_credentials.native_ax_bridge import AXProbe
        class Inspector(AXProbe):
            def __init__(self):
                self.refs = []
                self.keys = []
            def process_identity(self, pid):
                return dict(pid=pid, uid=os.getuid(), process_birth="birth", executable="/fixture/native", code_identity="fixture-code")
            def console(self):
                return "console-1"
            def trusted(self):
                return True
            def app(self, pid):
                return "app"
            def array_attr(self, el, key):
                self.keys.append(key)
                return {("app", "AXWindows"): ["window"], ("window", "AXChildren"): ["field", "button"]}.get((el,key), [])
            def text_attr(self, el, key):
                self.keys.append(key)
                return {("window", "AXIdentifier"): "nonce-window", ("field", "AXIdentifier"): "nonce-field",
                        ("button", "AXIdentifier"): "nonce-button", ("field", "AXRole"): "AXTextField",
                        ("field", "AXSubrole"): "AXSecureTextField", ("button", "AXRole"): "AXButton"}.get((el,key))
            def enabled(self, el):
                return True
            def settable(self, el):
                return True
            def element_pid(self, el):
                return 4242
        probe = Inspector()
        row = probe.inspect(Origin().bind("operation", scope()))
        self.assertEqual(row["refs"], ("window", "field", "button"))
        self.assertTrue(row["field_secure"])
        self.assertEqual(row["secure_fields"], 1)
        self.assertNotIn("AXValue", probe.keys)

    def test_ax_write_and_press_use_exact_handle_with_immediate_cf_release(self):
        from browser_credentials.native_ax_bridge import AXProbe
        probe = AXProbe()
        calls = []
        class Transport:
            def AXUIElementSetAttributeValue(self, el, key, value):
                calls.append((el, probe.text(key), probe.text(value)))
                return 0
            def AXUIElementPerformAction(self, el, action):
                calls.append((el, probe.text(action)))
                return 0
        probe.ax = Transport()
        try:
            count = len(probe.refs)
            self.assertTrue(probe.write(12345, "PUBLIC-AX-TRANSPORT"))
            self.assertEqual(len(probe.refs), count)
            self.assertTrue(probe.press(67890))
            self.assertEqual(calls, [(12345, "AXValue", "PUBLIC-AX-TRANSPORT"), (67890, "AXPress")])
        finally:
            probe.close()

    def test_unknown_ax_children_is_not_treated_as_confirmed_absence(self):
        from browser_credentials.native_ax_bridge import AXProbe
        from browser_credentials.native_consumer import NativeDenied
        class Unknown(AXProbe):
            def __init__(self):
                pass
            def attr(self, el, key):
                raise NativeDenied("native_attribute_unavailable")
        with self.assertRaises(NativeDenied):
            Unknown().array_attr(12345, "AXChildren")

    def test_same_native_target_cannot_be_leased_by_two_one_shot_requests(self):
        from browser_credentials.native_ax import MacAXBackend
        from browser_credentials.native_consumer import NativeDenied
        first = native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=Probe()), capability="native-login-once")
        try:
            with self.assertRaises(NativeDenied):
                native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=Probe()), capability="native-login-once")
            self.assertTrue(first.backend.revalidate(first.target))
        finally:
            first.backend.close()
        control = native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=Probe()), capability="native-login-once")
        control.backend.close()

    def test_owned_signed_process_identity_uses_real_libproc_and_codesign(self):
        import subprocess
        from browser_credentials.native_ax_bridge import AXProbe
        child = subprocess.Popen(["/bin/sleep", "10"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            row = AXProbe.process_identity(child.pid)
            self.assertEqual(row["pid"], child.pid)
            self.assertEqual(row["uid"], os.getuid())
            self.assertTrue(row["executable"].endswith("/sleep"))
            self.assertEqual(len(row["code_identity"]), 64)
            self.assertIn(":", row["process_birth"])
        finally:
            child.terminate(); child.wait(timeout=3)

    def test_process_identity_checks_running_code_not_only_on_disk_codesign(self):
        import subprocess
        from unittest.mock import patch
        from browser_credentials.native_ax_bridge import AXProbe
        child = subprocess.Popen(["/bin/sleep", "10"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with patch('browser_credentials.native_ax_bridge.subprocess.run', side_effect=AssertionError('disk-only-signature-not-allowed')):
                row=AXProbe.process_identity(child.pid)
            self.assertEqual(row["pid"],child.pid)
            self.assertEqual(len(row["code_identity"]),64)
        finally:
            child.terminate();child.wait(timeout=3)

    def test_self_process_ax_names_inventory_never_reads_attribute_values(self):
        from browser_credentials.native_ax_bridge import AXProbe
        probe=AXProbe()
        try:
            root=probe.app(os.getpid())
            report=probe.names(root)
            self.assertEqual(set(report),{'attributes','actions','parameterized_attributes'})
            for row in report.values():
                self.assertIsInstance(row['rc'],int)
                self.assertIsInstance(row['names'],list)
                self.assertTrue(all(isinstance(name,str) for name in row['names']))
                if row['rc'] != 0:
                    self.assertEqual(row['names'],[])
        finally:
            probe.close()

    def test_backend_rejects_unlocked_identity_or_target_conflicts(self):
        from browser_credentials.native_ax import MacAXBackend
        from browser_credentials.native_consumer import NativeDenied
        changes = ({"trusted": False}, {"console_unlocked": False}, {"uid": os.getuid()+1},
                   {"executable": "/wrong"}, {"code_identity": "wrong"}, {"windows": 2},
                   {"secure_fields": 2}, {"buttons": 2}, {"field_secure": False},
                   {"field_enabled": False}, {"value_settable": False}, {"pid": 1})
        for change in changes:
            with self.subTest(change=change):
                probe = Probe(); probe.changed = change
                with self.assertRaises(NativeDenied):
                    native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=probe),
                                               capability="native-login-once")
                self.assertEqual(probe.writes, [])


if __name__ == "__main__":
    unittest.main()
