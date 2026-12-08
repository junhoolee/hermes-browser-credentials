"""Encrypted submission -> real AX policy/bridge, with only OS calls replaced."""
import os
import unittest

from browser_credentials import native_auth
from browser_credentials.native_ax import MacAXBackend
from browser_credentials.native_ax_bridge import AXProbe
from browser_credentials.native_consumer import NativeDenied
from test_native_consumer import PUBLIC, envelope, scope
from test_native_consumer_ax import Origin

DETAIL = 'PUBLIC-BACKEND-ERROR-DETAIL'


class OSProbe(AXProbe):
    """Task-only OS boundary: real inspect/write/press, no live AX calls."""
    def __init__(self, clear='ok', press='ok', initial='ok'):
        super().__init__()  # Real CoreFoundation, no Accessibility/UI interaction.
        self.clear_result, self.press_result, self.initial_result = clear, press, initial
        self.field_value = ''
        self.calls = []
        self.keys = []
        self.closed = False
        probe = self

        class OS:
            def AXUIElementSetAttributeValue(self, ref, key, value):
                assert ref == 102 and probe.text(key) == 'AXValue'
                text = probe.text(value)
                probe.calls.append(('write', ref, text))
                mode = probe.clear_result if text == '' else probe.initial_result
                if mode == 'raise':
                    raise RuntimeError(DETAIL + PUBLIC)
                if mode != 'ok':
                    return -25204
                probe.field_value = text
                return 0

            def AXUIElementPerformAction(self, ref, action):
                assert ref == 103 and probe.text(action) == 'AXPress'
                probe.calls.append(('press', ref))
                if probe.press_result == 'raise':
                    raise RuntimeError(DETAIL + PUBLIC)
                return 0 if probe.press_result == 'ok' else -25204

        self.ax = OS()

    # OS queries only: actual AXProbe.inspect still verifies unique target shape.
    def process_identity(self, pid):
        return dict(pid=pid, uid=os.getuid(), process_birth='birth',
                    executable='/fixture/native', code_identity='fixture-code')

    def console(self):
        return 'fixture-session'

    def trusted(self):
        return True

    def app(self, pid):
        assert pid == 4242
        return 100

    def array_attr(self, ref, key):
        self.keys.append(key)
        return {(100, 'AXWindows'): [101], (101, 'AXChildren'): [102, 103]}.get((ref, key), [])

    def text_attr(self, ref, key):
        self.keys.append(key)
        assert key != 'AXValue'
        return {(101, 'AXIdentifier'): 'nonce-window', (102, 'AXIdentifier'): 'nonce-field',
                (103, 'AXIdentifier'): 'nonce-button', (102, 'AXRole'): 'AXTextField',
                (102, 'AXSubrole'): 'AXSecureTextField', (103, 'AXRole'): 'AXButton'}.get((ref, key))

    def enabled(self, ref):
        return True

    def settable(self, ref):
        return True

    def element_pid(self, ref):
        return 4242

    def same(self, a, b):
        return a == b

    def close(self):
        self.closed = True
        super().close()


class CleanupSecurityTests(unittest.TestCase):
    def submit(self, probe, origin=None):
        session = native_auth.prepare_native(scope(), backend=MacAXBackend(origin or Origin(), probe=probe),
                                             capability='native-login-once')
        opened = session.open()
        body = envelope(session, opened)
        result = session.submit(body)
        return session, opened, body, result

    def assert_terminal_private(self, session, opened, body, result, probe):
        self.assertTrue(session.lc.is_terminal)
        self.assertIsNone(session.key)
        self.assertTrue(probe.closed)
        self.assertIsNone(session.backend.snapshot)
        self.assertIsNone(session.backend.target)
        before = list(probe.calls)
        self.assertEqual(session.submit(body)['status'], 'rejected')
        self.assertEqual(session.cancel(opened['sid'])['status'], 'rejected')
        with self.assertRaises(NativeDenied):
            session.open()
        self.assertEqual(probe.calls, before)  # No retry / next credential / alternate target.
        self.assertNotIn('AXValue', probe.keys)
        boundaries = repr((body, result, session, session.audit))
        self.assertNotIn(PUBLIC, boundaries)
        self.assertNotIn(DETAIL, boundaries)

    def test_failed_clearing_reports_cleanup_unknown_not_false_delivery(self):
        for clear in ('false', 'raise'):
            with self.subTest(clear=clear):
                probe = OSProbe(clear=clear)
                session, opened, body, result = self.submit(probe)
                self.assertEqual(probe.field_value, PUBLIC)  # Actual counterexample: remains populated.
                self.assertEqual(probe.calls, [('write', 102, PUBLIC), ('press', 103), ('write', 102, '')])
                self.assertEqual(result['status'], 'input_cleanup_unknown')
                self.assertEqual(session.lc.state, 'failed')
                self.assertEqual(session.audit[-1]['status'], 'input_cleanup_unknown')
                self.assert_terminal_private(session, opened, body, result, probe)

    def test_lost_or_unknown_origin_never_clears_even_reused_retained_refs(self):
        for stage in ('write', 'press'):
            for loss in ('false', 'unknown', 'raise', 'transient'):
                with self.subTest(stage=stage, loss=loss):
                    probe = OSProbe()
                    class LostOrigin(Origin):
                        failed = False
                        def revalidate(self, binding):
                            if not any(call[0] == stage for call in probe.calls):
                                return True
                            if loss == 'transient' and self.failed:
                                return True
                            self.failed = True
                            if loss == 'raise':
                                raise RuntimeError(DETAIL + PUBLIC)
                            return None if loss == 'unknown' else False
                    session, opened, body, result = self.submit(probe, LostOrigin())
                    self.assertEqual(probe.calls, [('write', 102, PUBLIC)] +
                                     ([('press', 103)] if stage == 'press' else []))
                    self.assertEqual(probe.field_value, PUBLIC)
                    self.assertEqual(result['status'], 'input_cleanup_unknown')
                    self.assert_terminal_private(session, opened, body, result, probe)

    def test_replaced_session_or_target_is_not_cleared_after_press(self):
        for changed in ('session', 'field'):
            with self.subTest(changed=changed):
                class Replaced(OSProbe):
                    def console(self):
                        return 'replacement-session' if changed == 'session' and any(c[0] == 'press' for c in self.calls) else 'fixture-session'
                    def array_attr(self, ref, key):
                        if changed == 'field' and ref == 101 and key == 'AXChildren' and any(c[0] == 'press' for c in self.calls):
                            return [104, 103]
                        return super().array_attr(ref, key)
                probe = Replaced()
                session, opened, body, result = self.submit(probe)
                self.assertEqual(probe.calls, [('write', 102, PUBLIC), ('press', 103)])
                self.assertEqual(result['status'], 'input_cleanup_unknown')
                self.assert_terminal_private(session, opened, body, result, probe)

    def test_non_boolean_clear_markers_cannot_report_delivery(self):
        for marker in (False, None, 1, 1.0, 'true'):
            with self.subTest(marker=marker):
                class MalformedClear(OSProbe):
                    def write(self, field, value):
                        if value == '':
                            self.calls.append(('write', field, ''))
                            return marker
                        return super().write(field, value)
                probe = MalformedClear()
                session, opened, body, result = self.submit(probe)
                self.assertEqual(result['status'], 'input_cleanup_unknown')
                self.assertEqual(probe.field_value, PUBLIC)
                self.assert_terminal_private(session, opened, body, result, probe)

    def test_partial_os_failures_still_clear_only_while_owned(self):
        for initial, press in (('false', 'ok'), ('raise', 'ok'), ('ok', 'false'), ('ok', 'raise')):
            for clear in ('ok', 'false', 'raise'):
                with self.subTest(initial=initial, press=press, clear=clear):
                    probe = OSProbe(clear=clear, initial=initial, press=press)
                    session, opened, body, result = self.submit(probe)
                    # Once a write or press was attempted, a false or raised reply cannot prove it had no
                    # effect, so every case ends cleanup-unknown (no retry), even after a clean clear.
                    self.assertEqual(result['status'], 'input_cleanup_unknown')
                    self.assertEqual(probe.calls[-1], ('write', 102, ''))
                    self.assertEqual(sum(c == ('write', 102, '') for c in probe.calls), 1)
                    self.assert_terminal_private(session, opened, body, result, probe)

    def test_affirmative_clear_delivery_public_control(self):
        probe = OSProbe()
        session, opened, body, result = self.submit(probe)
        self.assertEqual(probe.field_value, '')
        self.assertEqual(probe.calls, [('write', 102, PUBLIC), ('press', 103), ('write', 102, '')])
        self.assertEqual(result['status'], 'input_delivered')
        self.assertEqual(session.lc.state, 'delivered')
        self.assert_terminal_private(session, opened, body, result, probe)


if __name__ == '__main__':
    unittest.main()
