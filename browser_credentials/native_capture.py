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

DAEMON_PATH_PART = "/AsideDaemon/"  # a folder of the Aside daemon's executable path (not a displayed text)
DAEMON_BUNDLE_ID = "at.studio.AsideBrowser.daemon"  # CFBundleIdentifier of the daemon's app bundle (not a displayed text)


def _main_bundle(path):
    """The app bundle whose main executable ``path`` is (``<bundle>.app/Contents/MacOS/<file>``), or ``None``. An app
    bundled inside another app's ``Contents/Applications/`` (the daemon's own helper apps) is not counted."""
    parts = path.split('/')
    if len(parts) < 5 or parts[-2] != 'MacOS' or parts[-3] != 'Contents' or not parts[-4].endswith('.app'):
        return None
    for i, part in enumerate(parts[:-4]):
        if part.endswith('.app') and parts[i + 1:i + 3] == ['Contents', 'Applications']:
            return None
    return '/'.join(parts[:-3])


def _bundle_info(bundle):
    """``(CFBundleIdentifier, CFBundleExecutable)`` from the bundle's ``Contents/Info.plist``, or ``None``."""
    import plistlib
    try:
        with open(os.path.join(bundle, 'Contents', 'Info.plist'), 'rb') as f:
            info = plistlib.load(f)
    except Exception:  # health: allow BLE001 - an unreadable bundle is not the daemon
        return None
    if not isinstance(info, dict):
        return None
    return info.get('CFBundleIdentifier'), info.get('CFBundleExecutable')


def _is_daemon_executable(path):
    """``path`` is the main executable of an outermost app bundle whose identifier is the Aside daemon's."""
    if type(path) is not str or DAEMON_PATH_PART not in path:
        return False
    bundle = _main_bundle(path)
    return bundle is not None and _bundle_info(bundle) == (DAEMON_BUNDLE_ID, os.path.basename(path))


def _aside_daemon_name(probe):
    """The name the system gives, right now and in the user's language, to this user's one running Aside daemon
    process (the app that asks for the authentication). Not exactly one such process: refused."""
    pids = [pid for pid, path in probe.user_process_paths().items()
            if type(pid) is int and _is_daemon_executable(path)]
    if len(pids) != 1:
        raise NativeDenied('native_aside_window_required')
    name = probe.running_name(pids[0])
    if type(name) is not str or not name.strip():
        raise NativeDenied('native_aside_window_required')
    return name


def running_daemon_name():
    """:func:`_aside_daemon_name` with a probe of its own; raises ``NativeDenied`` like it."""
    probe = AXProbe()
    try:
        return _aside_daemon_name(probe)
    finally:
        probe.close()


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
        # The observed CoreAuth window is titled with the name of the app that asked
        # for it. That name is read from the running Aside daemon now (any language),
        # never a fixed text. The human still judges the actual image.
        running_name = _aside_daemon_name(probe)
        if title != running_name:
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
