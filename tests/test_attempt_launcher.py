"""The parent keeps every ``attempt_failed`` line of its server (docs/protocol.md 11) in ``handle.attempts``, in
order, without waking ``wait`` (which still waits for the end). A stand-in child process prints the lines."""

from __future__ import annotations

import io
import json
import threading

from browser_credentials.launcher import RequestHandle
from browser_credentials.spec import RequestSpec


class FakeProc:
    def __init__(self, lines, release):
        self.stdout = io.BytesIO(b"".join((json.dumps(x) + "\n").encode() for x in lines))
        self.stderr = io.BytesIO(b"")
        self.stdin = None
        self.pid = 4242
        self._release = release

    def wait(self):
        self._release.wait(10)
        return 0

    def poll(self):
        return 0


class FakeServe:
    def remove(self, token, port):
        return True


class PipeProc(FakeProc):
    """The child's stdout is a pipe the test writes lines into while the parent waits."""

    def __init__(self, release):
        import os
        r, self._w = os.pipe()
        super().__init__([], release)
        self.stdout = os.fdopen(r, "rb")

    def say(self, obj):
        import os
        os.write(self._w, (json.dumps(obj) + "\n").encode())

    def close(self):
        import os
        os.close(self._w)


def test_a_waiting_parent_hears_of_an_attempt_line_at_once(spec_dict, tmp_path):
    import time
    spec = RequestSpec.from_dict(spec_dict())
    release = threading.Event()
    proc = PipeProc(release)
    h = RequestHandle(spec, proc, "tok", "r", "host.example.invalid", tmp_path / "active.json", FakeServe())
    heard = []
    t = threading.Thread(target=lambda: h.wait(timeout=10, heartbeat=lambda: heard.append(len(h.attempts))),
                         daemon=True)
    t.start()
    time.sleep(0.3)
    sent = time.monotonic()
    proc.say({"event": "attempt_failed", "attempt": 1, "error_code": "invalid_payload", "stores": [],
              "failures": 1, "left": 4, "retryable": True})
    while 1 not in heard and time.monotonic() - sent < 3:
        time.sleep(0.01)
    assert 1 in heard and time.monotonic() - sent < 1.0  # not the 5 s heartbeat slice
    release.set()
    proc.close()
    t.join(5)
    assert h.done


def test_attempt_lines_are_kept_in_order_and_do_not_end_the_wait(spec_dict, tmp_path):
    spec = RequestSpec.from_dict(spec_dict())
    a1 = {"event": "attempt_failed", "attempt": 1, "error_code": "invalid_payload", "stores": [], "failures": 1,
          "left": 4, "retryable": True}
    a2 = dict(a1, attempt=2, error_code="store_unavailable", stores=[{"store": "env", "error": "env_not_writable"}],
              failures=1)
    release = threading.Event()
    proc = FakeProc([{"event": "ready", "port": 1, "url": "u", "request_id": "r"}, a1, a2], release)
    h = RequestHandle(spec, proc, "tok", "r", "host.example.invalid", tmp_path / "active.json", FakeServe())
    end = __import__("time").monotonic() + 5
    while len(h.attempts) < 2 and __import__("time").monotonic() < end:
        __import__("time").sleep(0.01)
    assert h.attempts == [a1, a2]
    assert not h.done  # attempt lines never end the request
    release.set()
    assert h.wait(timeout=5).status == "failed"  # no done line: child_exited


def _line(n):
    return {"event": "attempt_failed", "attempt": n, "error_code": "invalid_payload", "stores": [], "failures": n,
            "left": 5 - n, "retryable": True}


def test_a_line_that_comes_while_the_heartbeat_runs_is_shown_within_a_second(spec_dict, tmp_path):
    """Review round 1: the command path waits in 5 s slices. A second line that comes while the heartbeat (a Slack
    edit) runs must wake the next slice, not wait it out (7-7: every failure shown within 5 s)."""
    import time
    spec = RequestSpec.from_dict(spec_dict())
    release = threading.Event()
    proc = PipeProc(release)
    h = RequestHandle(spec, proc, "tok", "r", "host.example.invalid", tmp_path / "active.json", FakeServe())
    heard = []
    second_sent = []

    def heartbeat():
        heard.append((time.monotonic(), len(h.attempts)))
        if len(h.attempts) == 1 and not second_sent:
            proc.say(_line(2))  # the second line comes in during this heartbeat, after it read the attempts
            end = time.monotonic() + 3
            while len(h.attempts) < 2 and time.monotonic() < end:
                time.sleep(0.005)
            second_sent.append(time.monotonic())

    t = threading.Thread(target=lambda: h.wait(timeout=20, heartbeat=heartbeat), daemon=True)
    t.start()
    time.sleep(0.3)
    proc.say(_line(1))
    end = time.monotonic() + 8
    while not any(n == 2 for _, n in heard) and time.monotonic() < end:
        time.sleep(0.01)
    try:
        assert second_sent, heard
        seen = [ts for ts, n in heard if n == 2]
        assert seen and seen[0] - second_sent[0] < 1.0, (heard, second_sent)
    finally:
        release.set()
        proc.close()
        t.join(5)


def test_a_line_that_comes_before_the_wait_starts_is_shown_within_a_second(spec_dict, tmp_path):
    """The waiter thread may enter wait() after a line already came in; that line must not wait a 5 s slice."""
    import time
    spec = RequestSpec.from_dict(spec_dict())
    release = threading.Event()
    proc = PipeProc(release)
    h = RequestHandle(spec, proc, "tok", "r", "host.example.invalid", tmp_path / "active.json", FakeServe())
    proc.say(_line(1))
    end = time.monotonic() + 3
    while not h.attempts and time.monotonic() < end:
        time.sleep(0.005)
    assert h.attempts
    heard = []
    started = time.monotonic()
    t = threading.Thread(target=lambda: h.wait(timeout=20, heartbeat=lambda: heard.append(time.monotonic())),
                         daemon=True)
    t.start()
    end = time.monotonic() + 8
    while not heard and time.monotonic() < end:
        time.sleep(0.01)
    try:
        assert heard and heard[0] - started < 1.0, heard
    finally:
        release.set()
        proc.close()
        t.join(5)
