"""Adversarial native-private regressions; PUBLIC data, mocked OS calls only."""
import os
import plistlib
import subprocess
import unittest
from unittest.mock import patch

from browser_credentials.native_ax_bridge import AXProbe


class ConsoleIdentitySecurityTests(unittest.TestCase):
    def console(self, session, *, list_root=False):
        root = {'IOConsoleUsers': [session]}
        document = [root] if list_root else root
        completed = subprocess.CompletedProcess([], 0, stdout=plistlib.dumps(document))
        with patch('browser_credentials.native_ax_bridge.subprocess.run', return_value=completed):
            return AXProbe.console()

    def session(self):
        return dict(kCGSSessionOnConsoleKey=True, kCGSessionLoginDoneKey=True,
                    CGSSessionScreenIsLocked=False, kCGSSessionUserIDKey=os.getuid(),
                    kCGSSessionAuditIDKey=77, kCGSSessionIDKey=88)

    def test_malformed_scalar_identity_is_rejected_before_hashing(self):
        original = dict(self.session(), kCGSSessionAuditIDKey={}, kCGSSessionIDKey=[])
        for list_root in (False, True):
            with self.subTest(original=True, list_root=list_root):
                self.assertIsNone(self.console(original, list_root=list_root))
        bad = ({}, [], True, False, 1.0, float('nan'), float('inf'), '77', -1, 2**32-1, 2**40)
        for key in ('kCGSSessionAuditIDKey', 'kCGSSessionIDKey'):
            for value in bad:
                for list_root in (False, True):
                    with self.subTest(key=key, value=value, list_root=list_root):
                        self.assertIsNone(self.console(dict(self.session(), **{key: value}), list_root=list_root))
        for value in ({}, [], True, False, float(os.getuid()), float('nan'), '0', -1, 2**32-1):
            with self.subTest(uid=value):
                self.assertIsNone(self.console(dict(self.session(), kCGSSessionUserIDKey=value)))
        # bool must not become a UID even when Python equality matches a real UID.
        with patch('browser_credentials.native_ax_bridge.os.getuid', return_value=1):
            self.assertIsNone(self.console(dict(self.session(), kCGSSessionUserIDKey=True)))

    def test_unique_well_formed_integer_identity_controls(self):
        for absent in ('kCGSSessionAuditIDKey', 'kCGSSessionIDKey'):
            session = self.session()
            session.pop(absent)
            for list_root in (False, True):
                with self.subTest(absent=absent, list_root=list_root):
                    digest = self.console(session, list_root=list_root)
                    self.assertIs(type(digest), str)
                    self.assertEqual(len(digest), 64)
        for identity in (0, 2**32-2):
            self.assertIsNotNone(self.console(dict(self.session(), kCGSSessionAuditIDKey=identity,
                                                   kCGSSessionIDKey=identity)))


class AcknowledgementSecurityTests(unittest.TestCase):
    def test_numeric_acknowledgements_are_not_true_booleans(self):
        from test_native_consumer_owned_runner import runner
        for key in ('public_sentinel_matched', 'field_cleared'):
            for value in (1, 1.0):
                ack = dict(event='consumed', public_sentinel_matched=True, field_cleared=True)
                ack[key] = value
                with self.subTest(key=key, type=type(value).__name__):
                    self.assertFalse(runner.completion_confirmed({'status': 'input_delivered'}, [ack], 0, False))

    def test_single_exact_true_ack_and_normal_exit_control(self):
        from test_native_consumer_owned_runner import runner
        ack = dict(event='consumed', public_sentinel_matched=True, field_cleared=True)
        self.assertTrue(runner.completion_confirmed({'status': 'input_delivered'}, [ack], 0, False))
        for events in ([dict(ack, extra=True)], [dict(event='consumed', field_cleared=True)],
                       [ack, ack], [], [dict(ack, event='ready')]):
            with self.subTest(events=events):
                self.assertFalse(runner.completion_confirmed({'status': 'input_delivered'}, events, 0, False))
        for rc, forced in ((True, False), (0.0, False), (-9, True), (0, True), (0, 0)):
            with self.subTest(rc=rc, forced=forced):
                self.assertFalse(runner.completion_confirmed({'status': 'input_delivered'}, [ack], rc, forced))


if __name__ == '__main__':
    unittest.main()
