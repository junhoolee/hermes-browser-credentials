"""Offline QA: actual prototype JS/HTTP and exact owned-runner methods, no UI."""
from __future__ import annotations
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('QA_REPO', Path(__file__).resolve().parents[1])).resolve()
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from browser_credentials import native_auth
from browser_credentials.native_ax import MacAXBackend
from browser_credentials.native_consumer import Scope
from browser_credentials.native_http import CLIENT_JS, NativeLink, PAGE
from test_native_consumer import PUBLIC, scope
from test_native_consumer_ax import Origin, Probe
import importlib.util
_spec = importlib.util.spec_from_file_location('qa_exact_owned_runner', ROOT / 'tests/helpers/run_native_consumer_owned_ui.py')
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)


class PrototypeTruthTests(unittest.TestCase):
    def test_unknown_after_write_and_press_is_not_no_input(self):
        class ClearFails(Probe):
            presses = 0
            def write(self, ref, value):
                self.writes.append((ref, value))
                return value != ''
            def press(self, ref):
                self.presses += 1
                return True
        probe = ClearFails()
        session = native_auth.prepare_native(scope(), backend=MacAXBackend(Origin(), probe=probe), capability='native-login-once')
        with NativeLink(session) as link:
            proc = subprocess.run(['node', str(ROOT / 'tests/helpers/native_consumer_browser.cjs')],
                input=json.dumps(dict(page=PAGE, script=CLIENT_JS, url=link.url, origin=link.origin)),
                text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(session.audit[-1]['status'], 'input_cleanup_unknown')
            self.assertEqual(probe.writes, [('field-ref', PUBLIC), ('field-ref', '')])
            self.assertEqual(probe.presses, 1)
            self.assertTrue(result['field_empty'])
            self.assertTrue(result['field_disabled'])
            self.assertFalse(result['plaintext_on_wire'])
            self.assertNotIn(PUBLIC, proc.stdout + proc.stderr + repr(session.audit))
            self.assertNotIn('입력하지 않았습니다', result['message'])
            self.assertIn('확인하지 못', result['message'])
            self.assertIn('재시도하지', result['message'])
        self.assertIsNone(session.key)


class ReadinessDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='native-consumer-qa-', dir=os.environ['TMPDIR'])
        self.addCleanup(self.temp.cleanup)
        self.exe = Path(self.temp.name) / 'native-consumer-task-nonui'

    def origin(self):
        captured = {}
        def stop(*args, **kwargs):
            captured['origin'] = kwargs['backend'].origin
            raise RuntimeError('offline-stop-before-ui')
        with patch.object(runner.AXProbe, 'console', return_value='offline'), \
             patch.object(runner, 'prepare_native', side_effect=stop), \
             patch.object(sys, 'argv', [str(runner.__file__), str(self.exe)]), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runner.main(), 1)
        return captured['origin']

    def exercise(self, source, *, ready=False, bound=6.0):
        self.exe.write_text('#!' + sys.executable + '\n' + source)
        self.exe.chmod(0o700)
        origin = self.origin()
        errors, returned = [], []
        def bind():
            try:
                returned.append(origin.bind('operation', Scope('profile', 'context', 'vault')))
            except BaseException as exc:
                errors.append(exc)
        started = time.monotonic()
        worker = threading.Thread(target=bind, daemon=True)
        with patch.object(runner.AXProbe, 'process_identity', return_value={'code_identity': 'public-fixture'}):
            worker.start()
            worker.join(bound)
            completed = not worker.is_alive()
            acquisition_s = time.monotonic() - started
            # RED cleanup never searches/kills globally; reap only this Popen child.
            try:
                if completed:
                    origin.close()
                elif origin.child is not None:
                    origin.child.kill()
                    worker.join(2)
                    origin.child.communicate(timeout=3)
            finally:
                if origin.child is not None:
                    if origin.child.poll() is None:
                        origin.child.kill()
                    origin.child.communicate(timeout=3)
                worker.join(2)
        self.assertTrue(completed, 'complete readiness line acquisition exceeded deadline')
        self.assertLess(acquisition_s, bound)
        self.assertFalse(worker.is_alive())
        self.assertIsNotNone(origin.child.returncode)
        with self.assertRaises(ChildProcessError):
            os.waitpid(origin.child.pid, os.WNOHANG)
        if ready:
            self.assertEqual(errors, [])
            self.assertEqual(len(returned), 1)
            self.assertEqual(returned[0]['pid'], origin.child.pid)
        else:
            self.assertEqual(returned, [])
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], (RuntimeError, ValueError))
            self.assertTrue(origin.closed, 'readiness failure did not clean its child')
            self.assertFalse(runner.completion_confirmed({'status':'input_delivered'}, origin.events,
                                                        origin.child.returncode, origin.forced_termination))
        events = list(origin.events)
        origin.close()
        self.assertEqual(origin.events, events)

    def test_partial_line_stall_is_bounded_and_reaped(self):
        self.exercise("import sys,time\nsys.stdout.write('{'); sys.stdout.flush(); time.sleep(30)\n")

    def test_complete_json_without_newline_stall_is_bounded_and_reaped(self):
        self.exercise("import json,os,sys,time\nsys.stdout.write(json.dumps(dict(event='ready',pid=os.getpid(),operation='operation',context='context'))); sys.stdout.flush(); time.sleep(30)\n")

    def test_oversize_valid_ready_line_is_rejected_and_reaped(self):
        self.exercise("import json,os,sys,time\nprint(' '*10000+json.dumps(dict(event='ready',pid=os.getpid(),operation='operation',context='context')),flush=True); time.sleep(30)\n", bound=3)

    def test_never_ready_is_bounded_and_reaped(self):
        self.exercise('import time\ntime.sleep(30)\n')

    def test_normal_ready_control(self):
        self.exercise("import json,os\nprint(json.dumps(dict(event='ready',pid=os.getpid(),operation='operation',context='context')),flush=True)\n", ready=True, bound=3)

    def test_fragmented_complete_ready_control(self):
        self.exercise("import json,os,sys,time\nline=json.dumps(dict(event='ready',pid=os.getpid(),operation='operation',context='context'))+'\\n'\nfor part in (line[:7],line[7:]):\n sys.stdout.write(part); sys.stdout.flush(); time.sleep(.05)\n", ready=True, bound=3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
