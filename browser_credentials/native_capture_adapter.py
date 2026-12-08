"""Private exact-window capture via the existing approved Hermes tool.

No raw driver calls, path-based image handoff or whole-screen fallback. The
transport receipt echoes a dispatched target; it is not an OS attestation.
"""
from __future__ import annotations
import base64
import hashlib
import time
from .native_consumer import NativeDenied

import json
import os
from pathlib import Path
import selectors
import subprocess
import sys

MAX_PNG = 8 * 1024 * 1024
MAX_FRAME = (MAX_PNG+2)//3*4 + 4096
TIMEOUT = 10


def _spawn():
    # Fixed module/current interpreter; never accept a command, shell or image path.
    root = str(Path(__file__).resolve().parents[1])
    paths = list(dict.fromkeys([root] + [p for p in sys.path if os.path.isabs(p) and os.path.isdir(p)]))
    env = {k:os.environ[k] for k in ('HOME','HERMES_HOME','TMPDIR','PATH','LANG') if k in os.environ}
    env.update(PYTHONPATH=os.pathsep.join(paths),PYTHONDONTWRITEBYTECODE='1',HERMES_DISABLE_LAZY_INSTALLS='1')
    return subprocess.Popen([sys.executable,'-m','browser_credentials.native_capture_worker'],
                            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                            cwd=root,env=env)


def _exchange(request):
    child = None
    deadline = time.monotonic() + TIMEOUT
    try:
        child = _spawn()
        wire = json.dumps(request,separators=(',',':')).encode('ascii') + b'\n'
        if len(wire) > 1024:
            raise ValueError('invalid frame')
        child.stdin.write(wire)
        child.stdin.close()  # EOF before capture starts; no interactive secret input.
        out = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout,selectors.EVENT_READ)
            while True:
                remaining = deadline-time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError()
                chunk = os.read(child.stdout.fileno(),min(65536,MAX_FRAME+1-len(out)))
                if not chunk:
                    break
                out.extend(chunk)
                if len(out) > MAX_FRAME:
                    raise ValueError('oversized frame')
        remaining = deadline-time.monotonic()
        if remaining <= 0 or child.wait(timeout=remaining) != 0:
            raise ValueError('capture failed')
        if not out.endswith(b'\n') or out.count(b'\n') != 1:
            raise ValueError('incomplete frame')
        result = json.loads(out)
        if type(result) is not dict:
            raise ValueError('invalid frame')
        return result
    except Exception:
        raise NativeDenied('native_capture_unavailable') from None
    finally:
        if child is not None:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=.2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=1)
            for stream in (child.stdin,child.stdout):
                if stream is not None:
                    stream.close()


def capture_png(*, pid, window_id, request_id):
    request = dict(v=1, pid=pid, window_id=window_id, request_id=request_id)
    started = time.monotonic()
    response = _exchange(request)
    finished = time.monotonic()
    expected = set(request) | {'started_at', 'finished_at', 'png_b64', 'sha256'}
    if (type(response) is not dict or set(response) != expected
            or any(type(response.get(k)) is not type(v) or response[k] != v for k, v in request.items())
            or any(type(response[k]) not in (int, float) for k in ('started_at', 'finished_at'))
            or not started <= response['started_at'] <= response['finished_at'] <= finished
            or finished - started > 10
            or type(response['png_b64']) is not str or len(response['png_b64']) > (MAX_PNG+2)//3*4
            or type(response['sha256']) is not str):
        raise NativeDenied('native_capture_unavailable')
    raw = base64.b64decode(response['png_b64'], validate=True)
    if not 45 <= len(raw) <= MAX_PNG or hashlib.sha256(raw).hexdigest() != response['sha256']:
        raise NativeDenied('native_capture_unavailable')
    return raw
