"""IOConsole plist boundary regressions; no AX target or fake console identity."""
import hashlib
import os
import plistlib
import subprocess
import unittest
from unittest.mock import patch

from browser_credentials.native_ax_bridge import AXProbe


class ConsoleTests(unittest.TestCase):
    def session(self):
        return {"kCGSSessionOnConsoleKey": True, "kCGSessionLoginDoneKey": True,
                "CGSSessionScreenIsLocked": False, "kCGSSessionUserIDKey": os.getuid(),
                "kCGSSessionAuditIDKey": 77, "kCGSSessionIDKey": 88}

    def console_from(self, document):
        # Only the external ioreg transport is replaced. Execute real console().
        completed = subprocess.CompletedProcess([], 0, stdout=plistlib.dumps(document))
        with patch("browser_credentials.native_ax_bridge.subprocess.run", return_value=completed) as transport:
            result = AXProbe.console()
        transport.assert_called_once_with(
            ["/usr/sbin/ioreg", "-n", "Root", "-d", "1", "-a"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=True)
        return result

    def test_malformed_plist_structure_is_denied_not_filtered(self):
        valid = self.session()
        documents = ("Root", 7, True, ["Root"],
                     [{"IOConsoleUsers": [valid]}, "bad-root"],
                     {"IOConsoleUsers": "bad-users"},
                     {"IOConsoleUsers": {"unexpected": valid}},
                     {"IOConsoleUsers": [valid, "bad-user"]})
        for document in documents:
            with self.subTest(document=document):
                self.assertIsNone(self.console_from(document))

    def test_list_root_preserves_same_identity_and_ignores_offconsole_users(self):
        session = self.session()
        offconsole = dict(session, kCGSSessionOnConsoleKey=False)
        self.assertEqual(self.console_from([{"IOConsoleUsers": [offconsole, session]}]),
                         self.console_from({"IOConsoleUsers": [session]}))

    def test_ambiguous_or_missing_console_is_denied(self):
        valid = self.session()
        documents = ({}, [], {"IOConsoleUsers": []},
                     {"IOConsoleUsers": [valid, valid]},
                     [{"IOConsoleUsers": [valid]}, {"IOConsoleUsers": [valid]}],
                     {"IOConsoleUsers": [dict(valid, kCGSSessionOnConsoleKey=False)]})
        for document in documents:
            with self.subTest(document=document):
                self.assertIsNone(self.console_from(document))

    def test_locked_unlogged_mismatched_uid_and_missing_identity_are_denied(self):
        for changes in ({"CGSSessionScreenIsLocked": True}, {"kCGSessionLoginDoneKey": False},
                        {"kCGSSessionUserIDKey": os.getuid()+1},
                        {"kCGSSessionAuditIDKey": None, "kCGSSessionIDKey": None},
                        {"kCGSessionLoginDoneKey": None}, {"kCGSSessionUserIDKey": None}):
            session = self.session()
            for key, value in changes.items():
                if value is None:
                    session.pop(key)
                else:
                    session[key] = value
            for root in ({"IOConsoleUsers": [session]}, [{"IOConsoleUsers": [session]}]):
                with self.subTest(changes=changes, root_type=type(root).__name__):
                    self.assertIsNone(self.console_from(root))

    def test_one_supported_session_identity_key_is_sufficient(self):
        for missing in ("kCGSSessionAuditIDKey", "kCGSSessionIDKey"):
            session = self.session()
            session.pop(missing)
            with self.subTest(missing=missing):
                self.assertIsNotNone(self.console_from({"IOConsoleUsers": [session]}))

    def test_transport_and_invalid_plist_errors_cannot_return_identity(self):
        for error in (subprocess.TimeoutExpired("ioreg", 5),
                      subprocess.CalledProcessError(1, "ioreg"), OSError("not available")):
            with self.subTest(error=type(error).__name__):
                with patch("browser_credentials.native_ax_bridge.subprocess.run", side_effect=error):
                    with self.assertRaises(type(error)):
                        AXProbe.console()
        completed = subprocess.CompletedProcess([], 0, stdout=b"not-a-plist")
        with patch("browser_credentials.native_ax_bridge.subprocess.run", return_value=completed):
            with self.assertRaises(plistlib.InvalidFileException):
                AXProbe.console()

    def test_ioreg_root_dictionary_returns_verified_session_digest(self):
        # Parent's actual ioreg output is a dict, not a one-element root list.
        session = self.session()
        identity = {k: session[k] for k in
                    ("kCGSSessionUserIDKey", "kCGSSessionAuditIDKey", "kCGSSessionIDKey")}
        expected = hashlib.sha256(repr(identity).encode()).hexdigest()
        self.assertEqual(self.console_from({"IOConsoleUsers": [session]}), expected)


if __name__ == "__main__":
    unittest.main()
