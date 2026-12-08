"""Manual, PUBLIC-only HTTP -> actual task-owned AX acceptance runner.

Requires an explicitly supplied freshly built task-owned executable and unlocked
console. NOT an agent tool and never applicable to real Aside/CoreAuth windows.
All native handles are obtained anew under this runner's spawned child PID.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time
import urllib.request

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1])]
from browser_credentials.native_auth import prepare_native
from browser_credentials.native_ax import MacAXBackend
from browser_credentials.native_ax_bridge import AXProbe
from browser_credentials.native_consumer import Scope
from browser_credentials.native_http import NativeLink, CLIENT_JS
from test_native_consumer import envelope, PUBLIC


def completion_confirmed(result, events, child_returncode, forced_termination):
    return (result.get('status') == 'input_delivered'
            and type(events) is list and len(events) == 1 and type(events[0]) is dict
            and set(events[0]) == {'event', 'public_sentinel_matched', 'field_cleared'}
            and events[0]['event'] == 'consumed'
            and events[0]['public_sentinel_matched'] is True and events[0]['field_cleared'] is True
            and type(child_returncode) is int and child_returncode == 0
            and forced_termination is False)


def assert_nonexposure(*boundaries):
    if any(PUBLIC in repr(boundary) for boundary in boundaries):
        raise AssertionError('public_sentinel_exposed')


def _read_ready_line(stream, *, timeout=5, max_bytes=4096):
    """Bound the COMPLETE line, not merely the first readable byte."""
    deadline = time.monotonic() + timeout
    fd = stream.fileno()
    blocking = os.get_blocking(fd)
    line = bytearray()
    os.set_blocking(fd, False)
    try:
        while len(line) < max_bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
                raise RuntimeError('fixture_start_timeout')
            try:
                byte = os.read(fd, 1)  # Never buffer bytes belonging to the later acknowledgment.
            except BlockingIOError:
                continue
            if not byte:
                raise RuntimeError('fixture_start_incomplete')
            line.extend(byte)
            if byte == b'\n':
                return bytes(line)
        raise RuntimeError('fixture_start_oversize')
    finally:
        os.set_blocking(fd, blocking)


def main():
    # No UI launch or input attempt at all when console identity/lock is unknown.
    if AXProbe.console() is None:
        print(json.dumps(dict(status="NOT_RUN",reason="console_locked_or_unverified",native_ui_launched=False)))
        return 2
    exe = Path(sys.argv[1]).resolve(strict=True)
    if "native-consumer" not in str(exe) or not exe.name.startswith("native-consumer-task"):
        raise SystemExit("only task-owned fixture executable is permitted")
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()

    class OwnedOrigin:
        child = None
        binding = None
        events = []
        forced_termination = False
        closed = False
        readiness_failed = False
        def bind(self, operation_id, scope):
            self.child = subprocess.Popen([str(exe),"--native-consumer-task-fixture",operation_id,scope.context_id],
                                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            try:
                event = json.loads(_read_ready_line(self.child.stdout))
                if event != dict(event="ready",pid=self.child.pid,operation=operation_id,context=scope.context_id):
                    raise RuntimeError("fixture_origin_mismatch")
            except Exception:
                self.readiness_failed = True
                self.close()
                raise
            identity=AXProbe.process_identity(self.child.pid)
            self.binding=dict(pid=self.child.pid,executable=str(exe),code_identity=identity['code_identity'],
                              operation_id=operation_id,context_id=scope.context_id,provenance="fixture-owned-child",
                              window_id="native-window-"+operation_id,field_id="native-field-"+operation_id,
                              button_id="native-submit-"+operation_id)
            time.sleep(.25)
            return dict(self.binding)
        def revalidate(self,binding):
            return (binding==self.binding and self.child is not None and self.child.poll() is None
                    and hashlib.sha256(exe.read_bytes()).hexdigest()==digest)
        def close(self):
            if self.child is not None and not self.closed:
                try:
                    output,_=self.child.communicate(timeout=0 if self.readiness_failed else 2)
                except subprocess.TimeoutExpired:
                    self.forced_termination = True
                    try:
                        self.child.terminate()
                    except OSError:
                        pass  # Still escalate/reap this exact owned Popen child.
                    try:
                        output,_=self.child.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        self.child.kill()
                        output,_=self.child.communicate(timeout=2)
                self.closed = True
                if not self.readiness_failed:
                    self.events += [json.loads(line) for line in output.splitlines()]

    class PublicOnly(MacAXBackend):
        def consume(self,target,value,**limits):
            if value != PUBLIC:
                return False
            return super().consume(target,value,**limits)

    origin=OwnedOrigin()
    session=None
    try:
        session=prepare_native(Scope("task-fixture","task-origin-context","fixture-vault"),
                               backend=PublicOnly(origin),capability="native-login-once",ttl=20)
        native_names = {kind: session.backend.probe.names(ref) for kind, ref in
                        zip(('window','secure_field','submit_button'), session.backend.snapshot['refs'])}
        with NativeLink(session) as link:
            def post(name,body):
                wire = json.dumps(body).encode()
                assert_nonexposure(body, wire)
                req=urllib.request.Request(link.url+'api/'+name,data=wire,
                    headers={'Origin':link.origin,'Content-Type':'application/json'})
                with urllib.request.urlopen(req,timeout=10) as response:
                    raw = response.read()
                    assert_nonexposure(raw)
                    return json.loads(raw)
            opened=post('open',{})
            result=post('submit',envelope(session,opened))
        child_returncode = origin.child.poll() if origin.child is not None else None
        complete = completion_confirmed(result, origin.events, child_returncode, origin.forced_termination)
        receipt = dict(status='PASS' if complete else 'NOT_CONFIRMED',
                       native_task_ui=True,actual_authentication=False,public_sentinel_only=True,
                       child_exited=origin.closed and child_returncode is not None,
                       child_returncode=child_returncode,forced_termination=origin.forced_termination,
                       result=result,events=origin.events,supported_names=native_names,executable_sha256=digest,
                       nonexposure_boundaries=['http_request','http_response','session_repr','audit','receipt'])
        assert_nonexposure(session, session.audit, receipt)
        print(json.dumps(receipt))
        return 0 if complete else 1
    except Exception:
        origin.close()
        print(json.dumps(dict(status='NOT_CONFIRMED',reason='native_fixture_stopped',actual_authentication=False)))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
