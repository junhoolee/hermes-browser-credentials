"""Default capture implementation at its owned OS/subprocess seams only."""
import os
from pathlib import Path
import struct
from types import SimpleNamespace
from unittest.mock import patch
import uuid
import zlib

import pytest
from critical_tests.test_native_path import CaptureProbe
from native_adapter_tests.test_native_delivery import REQUESTER, png
from browser_credentials import native_capture
from browser_credentials.native_consumer import NativeDenied


def test_target_window_capture_strips_ancillary_and_cleans_raw_pixels(tmp_path, monkeypatch):
    monkeypatch.setenv('TMPDIR',str(tmp_path))
    data = b'Public fixture metadata, never kept'
    kind = b'tEXt'
    chunk = struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
    raw = png()[:-12]+chunk+png()[-12:]
    paths=[]
    def capture(argv, **kwargs):
        assert argv[:-1] == ['/usr/sbin/screencapture','-x','-o','-t','png','-l','99']
        path=Path(argv[-1]);paths.append(path)
        assert path.parent.parent == tmp_path and path.parent.stat().st_mode & 0o777 == 0o700
        path.write_bytes(raw)
        return SimpleNamespace(returncode=0)
    with patch.object(native_capture.subprocess,'run',side_effect=capture):
        assert native_capture._capture_png(99) == png()
    assert len(paths)==1 and not paths[0].exists() and not paths[0].parent.exists()


@pytest.mark.parametrize('problem',['unsigned','wrong_uid','locked','ambiguous','wrong_app','changed','expired'])
def test_default_capture_denies_invalid_identity_or_changed_target_and_closes(tmp_path,monkeypatch,problem):
    monkeypatch.setenv('TMPDIR',str(tmp_path))
    probe=CaptureProbe()
    if problem=='unsigned':probe.apple_renderer=lambda pid:False
    if problem=='wrong_uid':
        identity=probe.process_identity
        probe.process_identity=lambda pid:dict(identity(pid),uid=os.getuid()+1)
    if problem=='locked':probe.console=lambda:None
    if problem=='ambiguous':probe.array_attr=lambda ref,key:[101,105] if key=='AXWindows' else []
    if problem=='wrong_app':
        text=probe.text_attr
        probe.text_attr=lambda ref,key:'Other app' if key=='AXTitle' else text(ref,key)
    shots=[]
    def pixels(window):
        shots.append(window)
        if problem=='changed':probe.changed='field'
        return png()
    moments=iter([10.,71.]) if problem=='expired' else iter([10.,11.])
    with patch.object(native_capture,'AXProbe',return_value=probe), \
         patch.object(native_capture,'_renderer_pids',return_value=[4242]), \
         patch.object(native_capture,'_capture_png',side_effect=pixels):
        with pytest.raises(NativeDenied,match='^native_capture_unavailable$'):
            native_capture.capture_aside(requester=REQUESTER,request_id=uuid.uuid4().hex,clock=lambda:next(moments))
    assert probe.closed_count==1 and not probe.refs and not probe.calls
    assert not any(q in probe.queries for q in ('AXValue','AXNumberOfCharacters'))
    if problem not in ('changed','expired'):assert not shots
