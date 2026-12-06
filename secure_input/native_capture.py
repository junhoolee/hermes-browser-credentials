"""Private, target-only pre-input capture for the human-reviewed Aside flow.

No public targeting API and no Vault/LAContext correlation claim. The caller has
already checked its Aside account and human-session policy. No credential reads,
focus/coordinates, permission requests, or logging. All OS handles are released.
"""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time
import uuid
import zlib

from .native_ax_bridge import AXProbe
from .native_consumer import NativeDenied
from .native_delivery import _descriptor, _png, _REQUESTER_KEYS

ASIDE_APP = "Aside Daemon"


def _renderer_pids():
    # Process metadata only. Never select a renderer by frontmost/focused app.
    p = subprocess.run(['/usr/bin/pgrep', '-x', 'coreautha'], stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, timeout=3)
    if p.returncode != 0:
        raise NativeDenied('native_renderer_unavailable')
    rows = p.stdout.decode('ascii', 'strict').splitlines()
    if len(rows) != 1 or not rows[0].isdigit() or not 0 < int(rows[0]) < 2**31:
        raise NativeDenied('native_renderer_ambiguous')
    return [int(rows[0])]


def _sanitize_png(raw):
    # Strip all ancillary metadata before binding the digest; preserve pixels.
    if type(raw) is not bytes or not 45 <= len(raw) <= 8 * 1024 * 1024 or raw[:8] != b'\x89PNG\r\n\x1a\n':
        raise NativeDenied('native_capture_invalid')
    out = bytearray(raw[:8])
    pos = 8
    while pos < len(raw):
        if pos + 12 > len(raw):
            raise NativeDenied('native_capture_invalid')
        size = struct.unpack_from('>I', raw, pos)[0]
        end = pos + size + 12
        kind = raw[pos+4:pos+8]
        if end > len(raw) or zlib.crc32(raw[pos+4:end-4]) != struct.unpack_from('>I', raw, end-4)[0]:
            raise NativeDenied('native_capture_invalid')
        if kind in (b'IHDR', b'PLTE', b'IDAT', b'IEND', b'tRNS', b'sRGB', b'gAMA', b'cHRM', b'pHYs'):
            out.extend(raw[pos:end])
        elif not kind[0] & 32:
            raise NativeDenied('native_capture_invalid')
        if kind == b'IEND' and end != len(raw):
            raise NativeDenied('native_capture_invalid')
        pos = end
    return _png(bytes(out))


def _capture_png(window_id):
    """macOS's supported target-window capture CLI; never a whole-screen fallback.

    Temporary raw pixels exist only in a 0700 directory under the approved scratch
    root and are removed on every exit. No screenshot path escapes this function.
    """
    if type(window_id) is not int or not 0 < window_id < 2**32:
        raise NativeDenied('native_capture_invalid')
    root = os.environ.get('TMPDIR', '')
    if not os.path.isabs(root):
        raise NativeDenied('native_capture_scratch_required')
    with tempfile.TemporaryDirectory(prefix='secure-input-preinput-', dir=root) as folder:
        path = Path(folder)/'window.png'
        p = subprocess.run(['/usr/sbin/screencapture', '-x', '-o', '-t', 'png',
                            '-l', str(window_id), str(path)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
        if p.returncode != 0 or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
            raise NativeDenied('native_capture_unavailable')
        with path.open('rb') as stream:
            return _sanitize_png(stream.read(8 * 1024 * 1024 + 1))


def capture_aside(*, requester, request_id, clock=time.monotonic, capture_backend=None):
    """Trusted Python caller only. Return a private immutable-request descriptor.

    Current renderer/session/window are discovered now; never accept a cached
    PID/window or an agent-selected target. This function does not open the page.
    """
    probe = None
    try:
        if (type(requester) is not dict or set(requester) != _REQUESTER_KEYS
                or requester.get('type') not in ('agent', 'user')
                or any(type(v) is not str or not v.strip() for v in requester.values())
                or type(request_id) is not str or not request_id):
            raise NativeDenied('native_context_required')
        captured_at = clock()
        probe = AXProbe()
        pids = _renderer_pids()
        if len(pids) != 1:
            raise NativeDenied('native_renderer_ambiguous')
        pid = pids[0]
        identity = probe.process_identity(pid)
        session = probe.console()
        if (identity['uid'] != os.getuid() or session is None or probe.trusted() is not True
                or probe.apple_renderer(pid) is not True):
            raise NativeDenied('native_identity_unavailable')
        app = probe.app(pid)
        windows = probe.array_attr(app, 'AXWindows')
        if len(windows) != 1:
            raise NativeDenied('native_window_ambiguous')
        window = windows[0]
        title = probe.text_attr(window, 'AXTitle')
        # The observed CoreAuth window has this app label, not element IDs or
        # fixture-only button titles. The human still judges the actual image.
        if title != ASIDE_APP:
            raise NativeDenied('native_aside_window_required')
        d = dict(v=1, provenance='human_confirmed_window', request_id=request_id,
                 requester=dict(requester), app_name=title, **identity, session_id=session,
                 window_id=probe.window_number(window), window_title=title,
                 captured_at=captured_at, expires_at=captured_at + 60,
                 preview_id=uuid.uuid4().hex)
        before = probe.inspect_human_window(d)
        def safe(row):
            return (all(row.get(k) is True for k in ('trusted','console_unlocked','field_secure','field_enabled','value_settable'))
                    and all(type(row.get(k)) is int and row[k] == 1 for k in ('windows','secure_fields','buttons'))
                    and all(type(row.get(k)) is type(d[k]) and row[k] == d[k]
                            for k in ('pid','uid','process_birth','executable','code_identity','session_id'))
                    and len(row.get('refs', ())) == 3 and row.get('cancel_ref') is not None)
        if not safe(before):
            raise NativeDenied('native_target_unavailable')
        if capture_backend == 'hermes':
            from .native_capture_adapter import capture_png
            raw = _sanitize_png(capture_png(pid=pid, window_id=d['window_id'], request_id=request_id))
        elif capture_backend is None:
            raw = _sanitize_png(_capture_png(d['window_id']))
        else:
            raise NativeDenied('native_capture_unavailable')
        after = probe.inspect_human_window(d)
        if (not safe(after) or any(not probe.same(a,b) for a,b in zip(before['refs'], after['refs']))
                or not probe.same(before['cancel_ref'], after['cancel_ref'])):
            raise NativeDenied('native_target_changed')
        d.update(preview_png_b64=base64.b64encode(raw).decode('ascii'), preview_sha256=hashlib.sha256(raw).hexdigest())
        _descriptor(d, requester, request_id, clock)
        return d
    except Exception:
        # Never expose OS exceptions, pixels or targeting metadata to callers.
        raise NativeDenied('native_capture_unavailable') from None
    finally:
        if probe is not None:
            probe.close()
