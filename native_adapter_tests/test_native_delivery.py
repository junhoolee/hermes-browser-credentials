"""Public-only OS call seams. No live AX, captures, credentials or product APIs."""
import base64
import contextlib
import hashlib
import io
import importlib
import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from unittest.mock import patch

from browser_credentials.native_ax_bridge import AXProbe

PUBLIC = "PUBLIC-NONSECRET-ADAPTER-CONTROL"
EXE = "/System/Library/Frameworks/LocalAuthentication.framework/Support/coreautha"
REQUESTER = dict(type="agent", profile="owner1", platform="fixture",
                 session_key="public-session", user_id="public-user")


def png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b""))


def descriptor():
    raw = png()
    return dict(v=1, provenance="human_confirmed_window", request_id="public-request",
                requester=dict(REQUESTER), app_name="Aside Daemon", pid=4242, uid=os.getuid(),
                process_birth="123:456", executable=EXE, code_identity="a" * 64,
                session_id="b" * 64, window_id=99, window_title="Aside Daemon",
                preview_id="public-preview", preview_sha256=hashlib.sha256(raw).hexdigest(),
                preview_png_b64=base64.b64encode(raw).decode(), captured_at=10.0, expires_at=70.0)


class PublicProbe(AXProbe):
    """Replace only OS observations/actions; run real enumerate/policy/CF write code."""
    def __init__(self):
        super().__init__()  # CoreFoundation only; no app/window/UI access.
        self.calls = []
        self.queries = []
        self.closed_count = 0
        self.changed = None
        self.clear = True
        self.press_ok = True
        self.after = lambda stage: None
        probe = self

        class Calls:
            def AXUIElementSetAttributeValue(self, ref, key, val):
                assert ref == 102 and probe.text(key) == "AXValue"
                value = probe.text(val)
                probe.calls.append(("clear" if value == "" else "write", ref))
                assert value in (PUBLIC, "")
                probe.after("clear" if value == "" else "write")
                if value == "" and probe.clear == "raise":
                    raise RuntimeError(PUBLIC)
                return 0 if value or probe.clear is True else -25204

            def AXUIElementPerformAction(self, ref, action):
                assert ref == 103 and probe.text(action) == "AXPress"
                probe.calls.append(("press", ref))
                probe.after("press")
                return 0 if probe.press_ok is True else -25204
        self.ax = Calls()

    def process_identity(self, pid):
        return dict(pid=pid, uid=os.getuid(), process_birth="123:456", executable=EXE,
                    code_identity="a" * 64)

    def apple_renderer(self, pid):
        return True

    def console(self):
        return "b" * 64

    def trusted(self):
        return True

    def app(self, pid):
        assert pid == 4242
        return 100

    def window_number(self, ref):
        return 99 if ref == 101 else 98

    def array_attr(self, ref, key):
        self.queries.append(key)
        return {(100, "AXWindows"): [105, 101],
                (101, "AXChildren"): [102, 104, 103]}.get((ref, key), [])

    def text_attr(self, ref, key):
        self.queries.append(key)
        assert key not in ("AXValue", "AXIdentifier", "AXNumberOfCharacters")
        return {(101, "AXRole"): "AXWindow", (101, "AXTitle"): "Aside Daemon",
                (102, "AXRole"): "AXTextField", (102, "AXSubrole"): "AXSecureTextField",
                (103, "AXRole"): "AXButton", (104, "AXRole"): "AXButton"}.get((ref, key))

    def attr(self, ref, key):
        self.queries.append(key)
        assert key not in ("AXValue", "AXIdentifier", "AXNumberOfCharacters")
        if self.changed == "field" and ref == 102 and key == "AXWindow":
            return 105
        return {(101, "AXParent"): 100, (101, "AXDefaultButton"): 103,
                (101, "AXCancelButton"): 104,
                **{(n, k): 101 for n in (102, 103, 104) for k in
                   ("AXParent", "AXWindow", "AXTopLevelUIElement")}}[(ref, key)]

    def enabled(self, ref):
        return True

    def settable(self, ref):
        return True

    def element_pid(self, ref):
        return 4242

    def same(self, a, b):
        return a == b

    def close(self):
        self.closed_count += 1
        super().close()


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="native-adapter-test-", dir=os.environ["TMPDIR"])
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, TMPDIR=self.temp.name)
        env.start()
        self.addCleanup(env.stop)

    def module(self):
        self.assertIsNotNone(importlib.util.find_spec("browser_credentials.native_delivery"),
                             "real native delivery adapter is missing")
        return importlib.import_module("browser_credentials.native_delivery")

    def prepare(self, probe=None, desc=None, clock=lambda: 11.0):
        module = self.module()
        probe = probe or PublicProbe()
        if desc is None:
            desc = descriptor()
            self._serial = getattr(self, "_serial", 0) + 1
            desc["request_id"] += f"-{self._serial}"
        with patch.object(module, "AXProbe", return_value=probe):
            delivery = module.prepare_native_delivery(desc, requester=REQUESTER,
                                                      request_id=desc["request_id"], clock=clock)
        self.addCleanup(delivery.close)
        return delivery, probe

    def confirm(self):
        d = descriptor()
        return {k: d[k] for k in ("preview_id", "preview_sha256")} | {"human_confirmed": True}

    def test_human_submission_delivers_once_and_disposes_refs_no_secret_output(self):
        delivery, probe = self.prepare()
        result = delivery.consume(PUBLIC, self.confirm())
        self.assertEqual(result, dict(status="input_delivered", provenance="human_confirmed_window"))
        self.assertEqual(probe.calls, [("write", 102), ("press", 103), ("clear", 102)])
        self.assertEqual(probe.closed_count, 1)
        self.assertEqual(probe.refs, [])
        self.assertIsNone(delivery._backend.target)
        self.assertIsNone(delivery._backend.snapshot)
        self.assertIsNone(delivery._descriptor)
        self.assertIsNone(delivery._png)
        self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "denied")
        self.assertIs(delivery.preflight(), False)
        self.assertNotIn(PUBLIC, repr((result, delivery, delivery.__dict__)))
        self.assertNotIn("AXValue", probe.queries)

    def test_unconfirmed_or_mismatched_preview_is_terminal_before_input(self):
        confirmations = [None, {}, self.confirm() | {"preview_id": "other"},
                         self.confirm() | {"preview_sha256": "0" * 64},
                         self.confirm() | {"extra": True}]
        confirmations += [self.confirm() | {"human_confirmed": x} for x in (False, None, 1, 1.0, "true")]
        for confirmation in confirmations:
            with self.subTest(confirmation=confirmation):
                delivery, probe = self.prepare()
                result = delivery.consume(PUBLIC, confirmation)
                self.assertEqual(result, dict(status="denied", provenance="human_confirmed_window"))
                self.assertEqual(probe.calls, [])
                self.assertEqual(probe.closed_count, 1)
                self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "denied")
                self.assertNotIn(PUBLIC, repr((result, delivery.__dict__)))

    def test_separate_server_child_cannot_lease_same_window_concurrently(self):
        delivery, probe = self.prepare()
        code = '''from unittest.mock import patch
from native_adapter_tests.test_native_delivery import PublicProbe, descriptor, REQUESTER
from browser_credentials import native_delivery as m
from browser_credentials.native_consumer import NativeDenied
d = descriptor(); d["request_id"] = "other-server-request"
with patch.object(m, "AXProbe", return_value=PublicProbe()):
    try:
        result = m.prepare_native_delivery(d, requester=REQUESTER, request_id=d["request_id"], clock=lambda:11.0)
    except NativeDenied:
        print("denied")
    else:
        result.close(); print("incorrectly-acquired")
'''
        child = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                               timeout=15, check=True)
        self.assertEqual(child.stdout.strip(), "denied")
        self.assertEqual(child.stderr, "")
        self.assertEqual(probe.calls, [])
        self.assertIs(delivery.preflight(), True)

    def test_repreparing_spent_request_cannot_replay_after_handles_released(self):
        d = descriptor()
        delivery, probe = self.prepare(desc=d)
        self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "input_delivered")
        with self.assertRaises(self.module().NativeDenied):
            self.prepare(desc=d)
        self.assertEqual(probe.calls, [("write", 102), ("press", 103), ("clear", 102)])
        # A different request remains possible after the original lease closes.
        control, control_probe = self.prepare()
        self.assertEqual(control.consume(PUBLIC, self.confirm())["status"], "input_delivered")
        self.assertEqual(control_probe.closed_count, 1)

    def test_default_button_resolution_does_not_query_unset_nonfield_subrole(self):
        class NoButtonSubrole(PublicProbe):
            def text_attr(self, ref, key):
                if ref != 102 and key == "AXSubrole":
                    raise self_test.module().NativeDenied("native_attribute_unavailable")
                return super().text_attr(ref, key)
        self_test = self
        delivery, probe = self.prepare(probe=NoButtonSubrole())
        self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "input_delivered")
        self.assertEqual(probe.calls[1], ("press", 103))  # First tree button is cancel (104).

    def test_cross_pid_parent_container_is_denied_before_input(self):
        class ForeignGroup(PublicProbe):
            def array_attr(self, ref, key):
                if (ref, key) == (101, "AXChildren"):
                    return [106, 104, 103]
                if (ref, key) == (106, "AXChildren"):
                    return [102]
                return super().array_attr(ref, key)
            def attr(self, ref, key):
                if (ref, key) == (102, "AXParent"):
                    return 106
                if (ref, key) == (106, "AXParent"):
                    return 101
                return super().attr(ref, key)
            def element_pid(self, ref):
                return 4243 if ref == 106 else 4242
        probe = ForeignGroup()
        with self.assertRaises(self.module().NativeDenied):
            self.prepare(probe=probe)
        self.assertEqual(probe.calls, [])
        self.assertEqual(probe.closed_count, 1)

    def test_clear_uncertainty_and_target_loss_after_input_remain_unknown(self):
        for stage in ("write", "press"):
            for reason in ("field", "session", "gone", "exception"):
                with self.subTest(stage=stage, reason=reason):
                    probe = PublicProbe()
                    original_console = probe.console
                    original_array = probe.array_attr
                    def after(actual):
                        if actual != stage:
                            return
                        if reason == "field":
                            probe.changed = "field"
                        elif reason == "session":
                            probe.console = lambda: "c" * 64
                        elif reason == "gone":
                            probe.array_attr = lambda ref, key: [] if key == "AXWindows" else original_array(ref, key)
                        else:
                            def unavailable():
                                raise RuntimeError(PUBLIC)
                            probe.console = unavailable
                    probe.after = after
                    delivery, _ = self.prepare(probe=probe)
                    result = delivery.consume(PUBLIC, self.confirm())
                    self.assertEqual(result["status"], "input_cleanup_unknown")
                    self.assertEqual(probe.calls, [("write", 102)] + ([("press", 103)] if stage == "press" else []))
                    self.assertEqual(probe.closed_count, 1)
                    self.assertNotIn(PUBLIC, repr((result, delivery.__dict__)))
                    self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "denied")
        for clear in (False, "raise"):
            with self.subTest(clear=clear):
                probe = PublicProbe(); probe.clear = clear
                delivery, _ = self.prepare(probe=probe)
                self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "input_cleanup_unknown")
                self.assertEqual(probe.calls, [("write", 102), ("press", 103), ("clear", 102)])
                self.assertEqual(probe.closed_count, 1)

    def test_expiry_cancel_and_changed_target_deny_without_input_and_preview(self):
        for cause in ("expire", "cancel", "field"):
            with self.subTest(cause=cause):
                now = [11.0]
                delivery, probe = self.prepare(clock=lambda: now[0])
                if cause == "expire":
                    now[0] = 70.0
                elif cause == "cancel":
                    delivery.close()
                else:
                    probe.changed = "field"
                self.assertIs(delivery.preflight(), False)
                for method in (delivery.preview_metadata, delivery.preview_bytes):
                    with self.assertRaises(self.module().NativeDenied) as caught:
                        method()
                    self.assertEqual(str(caught.exception), "native_delivery_unavailable")
                self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "denied")
                self.assertEqual(probe.calls, [])
                self.assertEqual(probe.closed_count, 1)

    def test_two_concurrent_submissions_have_one_actual_consumer(self):
        delivery, probe = self.prepare()
        barrier = threading.Barrier(3)
        results = []
        def submit():
            barrier.wait(timeout=5)
            results.append(delivery.consume(PUBLIC, self.confirm()))
        threads = [threading.Thread(target=submit) for _ in range(2)]
        for thread in threads:
            thread.start()
        barrier.wait(timeout=5)
        for thread in threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
        self.assertEqual(sorted(r["status"] for r in results), ["denied", "input_delivered"])
        self.assertEqual(probe.calls, [("write", 102), ("press", 103), ("clear", 102)])
        self.assertNotIn(PUBLIC, repr(results))

    def test_descriptor_shape_scope_integrity_and_time_are_strict_before_os_calls(self):
        base = descriptor()
        cases = [{}, base | {"extra": PUBLIC}, base | {"v": True},
                 base | {"provenance": "origin-bound-ax"}, base | {"request_id": "wrong-request"},
                 base | {"requester": REQUESTER | {"profile": "other-profile"}},
                 base | {"requester": REQUESTER | {"session_key": "other-session"}},
                 base | {"app_name": "name\n"}, base | {"window_title": "Other"},
                 base | {"pid": True}, base | {"uid": True}, base | {"uid": os.getuid() + 1},
                 base | {"window_id": 0}, base | {"window_id": 1.0}, base | {"process_birth": ""},
                 base | {"executable": "/tmp/coreautha"}, base | {"executable": EXE + "/../coreautha"},
                 base | {"code_identity": "a" * 63}, base | {"session_id": []},
                 base | {"preview_id": ""}, base | {"preview_png_b64": "invalid"},
                 base | {"preview_sha256": "0" * 64}, base | {"expires_at": 11.0},
                 base | {"captured_at": 12.0}, base | {"expires_at": 131.0},
                 base | {"expires_at": float("inf")}, base | {"captured_at": float("nan")},
                 base | {"expires_at": True}]
        module = self.module()
        for index, d in enumerate(cases):
            with self.subTest(index=index), patch.object(module, "AXProbe") as os_probe:
                with self.assertRaises(module.NativeDenied) as caught:
                    module.prepare_native_delivery(d, requester=REQUESTER, request_id="public-request", clock=lambda:11.0)
                self.assertEqual(str(caught.exception), "native_delivery_unavailable")
                self.assertIsNone(caught.exception.__cause__)
                os_probe.assert_not_called()
                self.assertNotIn(PUBLIC, str(caught.exception))

    def test_process_console_permission_relations_and_ambiguity_fail_closed(self):
        cases = ("apple", "trust", "session", "birth", "code", "uid", "exe", "window", "duplicate-window",
                 "field", "duplicate-field", "button", "cancel", "parent", "pid", "enabled", "settable", "default-changed")
        module = self.module()
        for case in cases:
            with self.subTest(case=case):
                probe = PublicProbe()
                if case == "apple":
                    probe.apple_renderer = lambda pid: False
                elif case == "trust":
                    probe.trusted = lambda: False
                elif case == "session":
                    probe.console = lambda: None
                elif case in ("birth", "code", "uid", "exe"):
                    original = probe.process_identity
                    key = {"birth":"process_birth", "code":"code_identity", "uid":"uid", "exe":"executable"}[case]
                    probe.process_identity = lambda pid, key=key, original=original: original(pid) | {key: -1 if key == "uid" else "changed"}
                elif case in ("window", "duplicate-window", "duplicate-field"):
                    original = probe.array_attr
                    def array(ref, key, original=original):
                        if key == "AXWindows":
                            return [] if case == "window" else [101, 101] if case == "duplicate-window" else [101]
                        if case == "duplicate-field" and (ref, key) == (101, "AXChildren"):
                            return [102, 102, 103, 104]
                        return original(ref, key)
                    probe.array_attr = array
                elif case in ("field", "button", "cancel", "parent", "default-changed"):
                    original = probe.attr
                    def attr(ref, key, original=original):
                        overrides = {"field": ((102, "AXWindow"), 105),
                                     "button": ((101, "AXDefaultButton"), 107),
                                     "cancel": ((101, "AXCancelButton"), 103),
                                     "parent": ((102, "AXParent"), 105),
                                     "default-changed": ((101, "AXDefaultButton"), 104)}
                        pair, value = overrides[case]
                        return value if (ref, key) == pair else original(ref, key)
                    probe.attr = attr
                elif case == "pid":
                    probe.element_pid = lambda ref: 4243
                elif case == "enabled":
                    probe.enabled = lambda ref: False
                else:
                    probe.settable = lambda ref: False
                with self.assertRaises(module.NativeDenied):
                    self.prepare(probe=probe)
                self.assertEqual(probe.calls, [])
                self.assertEqual(probe.closed_count, 1)

    def test_failed_press_clears_only_original_retained_field_no_secret_error(self):
        probe = PublicProbe(); probe.press_ok = False
        delivery, _ = self.prepare(probe=probe)
        # AX error acknowledgment is not proof that the press had no effect.
        self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "input_cleanup_unknown")
        self.assertEqual(probe.calls, [("write", 102), ("press", 103), ("clear", 102)])
        self.assertEqual(probe.closed_count, 1)

    def test_invalid_plaintexts_do_not_reach_ax_or_escape(self):
        for value in (None, 1, [], "", "\x00", "x" * 1025, "\ud800"):
            with self.subTest(kind=type(value).__name__):
                delivery, probe = self.prepare()
                self.assertEqual(delivery.consume(value, self.confirm())["status"], "denied")
                self.assertEqual(probe.calls, [])
                self.assertEqual(probe.closed_count, 1)

    def test_descriptor_mutation_cannot_retarget_prepared_request(self):
        d = descriptor()
        delivery, probe = self.prepare(desc=d)
        d["requester"]["session_key"] = "changed"
        d["preview_id"] = "changed"
        d["window_id"] = 1
        result = delivery.consume(PUBLIC, self.confirm())
        self.assertEqual(result["status"], "input_delivered")
        self.assertEqual(probe.calls[1], ("press", 103))

    def test_clock_regression_revokes_prepared_target_without_input(self):
        now = [11.0]
        delivery, probe = self.prepare(clock=lambda: now[0])
        now[0] = 9.0
        self.assertIs(delivery.preflight(), False)
        self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "denied")
        self.assertEqual(probe.calls, [])
        self.assertEqual(probe.closed_count, 1)

    def test_transient_cf_refs_are_released_but_original_snapshot_survives(self):
        class AllocatingProbe(PublicProbe):
            def inspect_human_window(self, binding):
                self.string("PUBLIC-SCAN-REF")
                return super().inspect_human_window(binding)
        delivery, probe = self.prepare(probe=AllocatingProbe())
        original = tuple(probe.refs)
        self.assertTrue(original)
        for _ in range(16):
            self.assertIs(delivery.preflight(), True)
            self.assertEqual(tuple(probe.refs), original)
        probe.changed = "field"
        self.assertIs(delivery.preflight(), False)
        self.assertEqual(probe.refs, [])
        self.assertEqual(probe.closed_count, 1)

    def test_backend_errors_do_not_reveal_plaintext_in_results_stdout_or_stderr(self):
        for stage in ("write", "press", "clear"):
            with self.subTest(stage=stage):
                probe = PublicProbe()
                def after(actual):
                    if actual == stage:
                        raise RuntimeError(PUBLIC)
                probe.after = after
                delivery, _ = self.prepare(probe=probe)
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    result = delivery.consume(PUBLIC, self.confirm())
                # A write/press response error may follow an effect; clearing
                # the original field cannot prove the action never occurred.
                self.assertEqual(result["status"], "input_cleanup_unknown")
                self.assertEqual(out.getvalue() + err.getvalue(), "")
                self.assertNotIn(PUBLIC, repr((result, delivery.__dict__)))
                self.assertEqual(probe.closed_count, 1)

    def test_png_text_metadata_corruption_trailing_bytes_are_refused_before_ax(self):
        raw = png()
        payload = b"note\x00PUBLIC-UNTRUSTED-METADATA"
        text_chunk = struct.pack(">I", len(payload)) + b"tEXt" + payload + struct.pack(">I", zlib.crc32(b"tEXt" + payload))
        for data in (raw[:-12] + text_chunk + raw[-12:], raw + b"trailing", raw[:40] + b"x" + raw[41:]):
            d = descriptor()
            d["preview_png_b64"] = base64.b64encode(data).decode()
            d["preview_sha256"] = hashlib.sha256(data).hexdigest()
            with self.subTest(size=len(data)), patch.object(self.module(), "AXProbe") as probe:
                with self.assertRaises(self.module().NativeDenied):
                    self.module().prepare_native_delivery(d, requester=REQUESTER,
                                                          request_id=d["request_id"], clock=lambda: 11.0)
                probe.assert_not_called()

    def test_release_exception_is_sanitized_terminal_unknown_after_input(self):
        class FailedRelease(PublicProbe):
            def close(self):
                super().close()
                raise RuntimeError(PUBLIC)
        delivery, probe = self.prepare(probe=FailedRelease())
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = delivery.consume(PUBLIC, self.confirm())
        self.assertEqual(result, dict(status="input_cleanup_unknown", provenance="human_confirmed_window"))
        self.assertNotIn(PUBLIC, repr((result, delivery.__dict__)) + out.getvalue() + err.getvalue())
        self.assertIsNone(delivery._backend.target)
        self.assertIsNone(delivery._backend.snapshot)
        self.assertIsNone(delivery._backend.binding)
        self.assertIsNone(delivery._backend._window_fd)
        delivery.close()
        self.assertEqual(probe.closed_count, 1)
        self.assertEqual(delivery.consume(PUBLIC, self.confirm())["status"], "denied")

    def test_identifierless_exact_window_preflight_and_original_preview(self):
        delivery, probe = self.prepare()
        self.assertIs(delivery.preflight(), True)
        self.assertEqual(delivery.preview_bytes(), png())
        self.assertEqual(delivery.preview_metadata(), dict(app_name="Aside Daemon", preview_id="public-preview",
                         preview_sha256=hashlib.sha256(png()).hexdigest(), preview_path="api/native-preview"))
        self.assertEqual(probe.calls, [])
        self.assertNotIn("AXIdentifier", probe.queries)
        self.assertNotIn("AXValue", probe.queries)
        delivery.close()
        delivery.close()
        self.assertEqual(probe.closed_count, 1)


class RealNonUITests(unittest.TestCase):
    def test_owned_apple_child_running_guest_anchor_and_birth(self):
        child = subprocess.Popen(["/bin/sleep", "10"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            row = AXProbe.process_identity(child.pid)
            self.assertEqual(row["pid"], child.pid)
            self.assertEqual(row["uid"], os.getuid())
            self.assertIs(AXProbe.apple_renderer(child.pid), True)
            self.assertIs(AXProbe.apple_renderer(-1), False)
        finally:
            child.terminate()
            child.wait(timeout=3)
        self.assertIsNotNone(child.returncode)

    def test_window_identity_uses_exact_bridge_output_and_denies_query_errors(self):
        import ctypes as c
        class WindowCall:
            rc = 0
            number = 99
            def __call__(self, ref, pointer):
                assert ref == 101
                c.cast(pointer, c.POINTER(c.c_uint32))[0] = self.number
                return self.rc
        class OS:
            _AXUIElementGetWindow = WindowCall()
        probe = AXProbe()
        probe.ax = OS()
        try:
            self.assertEqual(probe.window_number(101), 99)
            probe.ax._AXUIElementGetWindow.rc = -25204
            with self.assertRaises(Exception):
                probe.window_number(101)
            probe.ax._AXUIElementGetWindow.rc = 0
            probe.ax._AXUIElementGetWindow.number = 0
            with self.assertRaises(Exception):
                probe.window_number(101)
        finally:
            probe.close()


if __name__ == "__main__":
    unittest.main()
