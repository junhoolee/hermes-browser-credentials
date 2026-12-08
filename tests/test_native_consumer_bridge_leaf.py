"""Real bridge error-code classification; no target/window enumeration."""
import unittest

from browser_credentials.native_ax_bridge import AXProbe
from browser_credentials.native_consumer import NativeDenied


class LeafTests(unittest.TestCase):
    def probe_with_returncode(self, code):
        probe = AXProbe()
        class Transport:
            def AXUIElementCopyAttributeValue(self, _element, _key, _out):
                return code
        setattr(probe, "ax", Transport())
        self.addCleanup(probe.close)
        return probe

    def test_confirmed_no_value_children_is_an_empty_leaf(self):
        # Observed on this task-owned AppKit fixture; AXError.h: -25212=noValue.
        self.assertEqual(self.probe_with_returncode(-25212).array_attr(12345, "AXChildren"), [])

    def test_confirmed_unset_identifier_returns_none_for_candidate_filtering(self):
        # AppKit's unrelated label has an unset ID; not an unavailable query.
        self.assertIsNone(self.probe_with_returncode(-25212).text_attr(12345, "AXIdentifier"))

    def test_no_value_does_not_imply_missing_windows_or_identity(self):
        probe = self.probe_with_returncode(-25212)
        for key in ("AXWindows", "AXIdentifier", "AXEnabled"):
            with self.subTest(key=key):
                with self.assertRaises(NativeDenied):
                    probe.attr(12345, key)

    def test_unknown_children_errors_remain_denials(self):
        for code in (-25204, -25211, -25206, -25208, 0):
            with self.subTest(code=code):
                with self.assertRaises(NativeDenied):
                    self.probe_with_returncode(code).array_attr(12345, "AXChildren")


if __name__ == "__main__":
    unittest.main()
