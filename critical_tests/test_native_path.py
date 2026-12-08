"""Bounded vertical controls. Public pixels/input and OS-observation seams only."""
import json
import os
from pathlib import Path
import plistlib
import tempfile
import time
import uuid
from unittest.mock import patch

import httpx
import pytest

from native_adapter_tests.test_native_delivery import PublicProbe, REQUESTER, PUBLIC, png
from integration_tests.test_joined_contract import child_wrapper, encrypt, plaintext, FakeTailscale
from browser_credentials.launcher import start_request
from browser_credentials.serve import ServeManager
from browser_credentials.spec import RequestSpec, SpecError

ROOT = Path(os.environ['QA_REPO'])

# A daemon app bundle on disk (path folder AsideDaemon, Info.plist with the daemon's bundle identifier), removed when
# the test process ends: the capture reads that Info.plist as it would the installed one.
_DAEMON_HOME = tempfile.TemporaryDirectory(prefix='bc-native-daemon-')
_DAEMON_BUNDLE = Path(_DAEMON_HOME.name) / 'AsideDaemon' / 'Aside Daemon.app'
(_DAEMON_BUNDLE / 'Contents' / 'MacOS').mkdir(parents=True)
with open(_DAEMON_BUNDLE / 'Contents' / 'Info.plist', 'wb') as _f:
    plistlib.dump({'CFBundleIdentifier': 'at.studio.AsideBrowser.daemon', 'CFBundleExecutable': 'x'}, _f)
DAEMON_EXE = str(_DAEMON_BUNDLE / 'Contents' / 'MacOS' / 'x')


class CaptureProbe(PublicProbe):
    def array_attr(self, ref, key):
        if (ref, key) == (100, 'AXWindows'):
            return [101]
        return super().array_attr(ref, key)

    def user_process_paths(self):  # the one Aside daemon process of this user (path folder AsideDaemon)
        return {777: DAEMON_EXE}

    def running_name(self, pid):  # what the system calls it now: the window's title in this fixture
        return 'Aside Daemon' if pid == 777 else None


def test_trusted_producer_launcher_default_child_delivers_once(tmp_path):
    from browser_credentials import native_capture
    probe = CaptureProbe()
    request_id = uuid.uuid4().hex
    root = tmp_path/'home'
    (root/'profiles/owner1').mkdir(parents=True)
    with patch.object(native_capture, 'AXProbe', return_value=probe), \
         patch.object(native_capture, '_renderer_pids', return_value=[4242]), \
         patch.object(native_capture, '_capture_png', return_value=png()):
        d = native_capture.capture_aside(requester=dict(REQUESTER), request_id=request_id)
    assert probe.closed_count == 1 and not probe.calls and not probe.refs
    assert d['request_id'] == request_id and d['requester'] == REQUESTER
    spec = RequestSpec.for_native(descriptor=d, requester=REQUESTER,
                                 purpose='PUBLIC Aside unlock control', label='Aside Daemon', hermes_root=str(root))
    ts = FakeTailscale(tmp_path/'fake-ts', dns_name='integration.invalid')
    handle = start_request(spec, serve=ServeManager(bin=str(ts.bin)), python=str(child_wrapper(tmp_path)))
    try:
        assert handle.request_id == request_id
        with httpx.Client(base_url=handle.local_url, timeout=10) as http:
            opened = http.post('api/open', json={}).json()
            assert opened['request_id'] == request_id
            assert http.get('api/native-preview').content == png()
            wire = encrypt(opened, plaintext(opened))
            response = http.post('api/submit', json=wire)
            assert response.status_code == 200, response.text
            assert response.json()['result']['status'] == 'delivered'
        result = handle.wait(timeout=10)
        assert handle.returncode == 0 and result.status == 'delivered' and result.code is None
        assert result.meta['storage'] == {'type':'native_window'}
        summary = json.loads(next(x.removeprefix('INTEGRATION_BOUNDARY ') for x in handle.stderr_text.splitlines()
                                  if x.startswith('INTEGRATION_BOUNDARY ')))
        assert summary['calls'] == [[['write',102],['press',103],['clear',102]]]
        assert summary['store_count'] == 0 and summary['closed'] == [1] and summary['refs_empty']
        exposed = response.text + repr(result) + json.dumps(handle.events) + handle.stderr_text
        assert all(x not in exposed for x in (PUBLIC, 'preview_png_b64', 'process_birth', d['preview_png_b64']))
        for file in root.rglob('*'):
            if file.is_file():
                assert PUBLIC.encode() not in file.read_bytes() and png() not in file.read_bytes()
    finally:
        handle.cancel()
        assert handle._proc.poll() is not None


def test_capture_expiry_bounds_open_countdown_tick_and_close(tmp_path):
    from native_adapter_tests.test_native_delivery import descriptor
    from browser_credentials import native_delivery
    from browser_credentials.server import ServerContext, create_app
    from starlette.testclient import TestClient
    from contextlib import closing
    now = [time.monotonic()]
    d = descriptor()
    d.update(request_id=uuid.uuid4().hex, captured_at=now[0], expires_at=now[0]+1)
    spec = RequestSpec.for_native(descriptor=d, requester=REQUESTER, purpose='PUBLIC expiry',
                                 label='Aside Daemon', hermes_root=str(tmp_path))
    cfg = spec.to_server_config(d['request_id'])
    parsed = RequestSpec.from_server_config(cfg, request_id=d['request_id'])
    probe = PublicProbe()
    with patch.object(native_delivery, 'AXProbe', return_value=probe):
        ctx = ServerContext(parsed, token='expiry-token', request_id=d['request_id'], static_dir=ROOT/'browser_credentials/static',
                            public_host='integration.invalid', port=45678, clock=lambda: now[0], profiles=[])
        ctx.run_create_preflight()
    try:
        assert not ctx.lc.is_terminal
        assert 0 < ctx.lc.open_ttl <= 1
        with closing(TestClient(create_app(ctx))) as http:
            opened = http.post(ctx.prefix+'api/open', json={}).json()
            assert 0 <= opened['submit_deadline_s'] <= 1
            assert http.get(ctx.prefix+'api/native-preview').status_code == 200
            now[0] += 2
            ctx.tick()
            assert ctx.lc.state == 'expired' and ctx.lc.detail == 'native_window_passed'
            assert ctx.key is None and ctx._native_png is None
            assert not probe.calls and probe.closed_count == 1 and not probe.refs
    finally:
        ctx.abort('cancelled', 'fixture_cleanup')
