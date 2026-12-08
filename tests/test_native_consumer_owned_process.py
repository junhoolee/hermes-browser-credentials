"""Real runner teardown, only child processes created here; never UI/auth."""
import contextlib
import io
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from browser_credentials.native_consumer import Scope
from test_native_consumer_owned_runner import runner


class OwnedProcessSecurityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='native-consumer-close-', dir=os.environ['TMPDIR'])
        self.addCleanup(self.directory.cleanup)
        self.exe = Path(self.directory.name)/'native-consumer-task-nonui'
        self.exe.write_text('#!'+sys.executable+'\nimport signal,time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(\'{"event":"not-ready"}\', flush=True)\ntime.sleep(30)\n')
        self.exe.chmod(0o700)
        self.children = []
        self.addCleanup(self.reap_all)

    def reap_all(self):
        # Preserve RED evidence without leaving even an intentionally stubborn child.
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=3)

    def origin(self):
        captured = {}
        def before_bind(*args, **kwargs):
            captured['origin'] = kwargs['backend'].origin
            raise RuntimeError('offline-stop-before-ui')
        with patch.object(runner.AXProbe, 'console', return_value='offline-session'), \
             patch.object(runner, 'prepare_native', side_effect=before_bind), \
             patch.object(sys, 'argv', [str(runner.__file__), str(self.exe)]), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runner.main(), 1)
        origin = captured['origin']
        origin.closed = False
        origin.events = []
        return origin

    def child(self, source):
        child = subprocess.Popen([sys.executable, '-B', '-u', '-c', source], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.children.append(child)
        self.assertTrue(select.select([child.stdout], [], [], 3)[0])
        self.assertEqual(child.stdout.readline().strip(), 'READY')
        return child

    def stubborn(self):
        return self.child('import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print("READY",flush=True); time.sleep(30)')

    def assert_reaped_failure(self, origin, child, started):
        self.assertIsNotNone(child.poll(), 'runner left its owned child running')
        self.assertLess(time.monotonic()-started, 8)
        self.assertTrue(origin.closed)
        self.assertTrue(origin.forced_termination)
        self.assertFalse(runner.completion_confirmed({'status': 'input_delivered'}, origin.events,
                                                    child.returncode, origin.forced_termination))
        events = list(origin.events)
        origin.close()
        self.assertEqual(origin.events, events)
        # Popen has already reaped this exact PID; no process-wide search/kill.
        with self.assertRaises(ChildProcessError):
            os.waitpid(child.pid, os.WNOHANG)

    def test_sigterm_ignoring_owned_child_is_killed_reaped_and_not_passed(self):
        origin = self.origin()
        child = self.stubborn()
        origin.child = child
        started = time.monotonic()
        error = None
        try:
            origin.close()
        except subprocess.TimeoutExpired as exc:
            error = exc
        self.assert_reaped_failure(origin, child, started)
        self.assertIsNone(error)

    def test_terminate_os_failure_still_kills_and_reaps_only_owned_child(self):
        origin = self.origin()
        child = self.stubborn()
        origin.child = child
        started = time.monotonic()
        with patch.object(child, 'terminate', side_effect=OSError('PUBLIC-TERMINATE-ERROR')):
            origin.close()
        self.assert_reaped_failure(origin, child, started)

    def test_readiness_failure_releases_the_spawned_nonui_child(self):
        for readiness_timeout in (False, True):
            with self.subTest(timeout=readiness_timeout):
                origin = self.origin()
                # Only readiness syscall is mocked for the timeout branch.
                gate = patch.object(runner.select, 'select', return_value=([], [], [])) if readiness_timeout else contextlib.nullcontext()
                with gate:
                    with self.assertRaises((RuntimeError, json.JSONDecodeError)):
                        origin.bind('operation', Scope('profile', 'context', 'vault'))
                self.children.append(origin.child)
                started = time.monotonic()
                origin.close()
                self.assert_reaped_failure(origin, origin.child, started)

    def test_normal_exit_ack_control_is_idempotent_without_forcing(self):
        origin = self.origin()
        child = self.child('import json,sys; print("READY",flush=True); sys.stdin.read(); print(json.dumps(dict(event="consumed",public_sentinel_matched=True,field_cleared=True)),flush=True)')
        origin.child = child
        origin.close()
        self.assertTrue(origin.closed)
        self.assertFalse(origin.forced_termination)
        self.assertTrue(runner.completion_confirmed({'status': 'input_delivered'}, origin.events,
                                                   child.returncode, origin.forced_termination))
        events = list(origin.events)
        origin.close()
        self.assertEqual(origin.events, events)
        with self.assertRaises(ChildProcessError):
            os.waitpid(child.pid, os.WNOHANG)

    def test_empty_origin_cleanup_is_idempotent(self):
        origin = self.origin()
        origin.close()
        origin.close()
        self.assertIsNone(origin.child)
        self.assertEqual(origin.events, [])
        self.assertFalse(origin.forced_termination)


if __name__ == '__main__':
    unittest.main()
