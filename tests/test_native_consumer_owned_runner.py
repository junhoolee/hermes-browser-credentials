"""Owned-runner receipt assertions, not live-native acceptance."""
import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).parent/'helpers/run_native_consumer_owned_ui.py'
spec = importlib.util.spec_from_file_location('owned_runner', path)
assert spec is not None and spec.loader is not None
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerReceiptTests(unittest.TestCase):
    def test_nonexposure_check_fails_on_any_plaintext_boundary_without_echo(self):
        runner.assert_nonexposure({'ciphertext': 'opaque'}, {'public_sentinel_matched': True})
        for boundary in ({'password': runner.PUBLIC}, runner.PUBLIC.encode(), [runner.PUBLIC]):
            with self.subTest(boundary_type=type(boundary).__name__):
                with self.assertRaisesRegex(AssertionError, '^public_sentinel_exposed$'):
                    runner.assert_nonexposure({'status': 'input_delivered'}, boundary)

    def test_only_delivered_matched_cleared_normal_child_exit_is_complete(self):
        ack = [{"event": "consumed", "public_sentinel_matched": True, "field_cleared": True}]
        self.assertTrue(runner.completion_confirmed({"status": "input_delivered"}, ack, 0, False))
        for result, events, returncode, forced in (
                ({"status": "denied"}, ack, 0, False),
                ({"status": "input_delivered"}, ack, 7, False),
                ({"status": "input_delivered"}, ack, None, False),
                ({"status": "input_delivered"}, ack, 0, True),
                ({"status": "input_delivered"}, [], 0, False),
                ({"status": "input_delivered"}, ack*2, 0, False),
                ({"status": "input_delivered"}, [dict(ack[0], field_cleared=False)], 0, False),
                ({"status": "input_delivered"}, [dict(ack[0], public_sentinel_matched=False)], 0, False)):
            with self.subTest(result=result, events=events, returncode=returncode, forced=forced):
                self.assertFalse(runner.completion_confirmed(result, events, returncode, forced))


if __name__ == '__main__':
    unittest.main()
