"""A capture can expire between child-ready and notification; never leak ownership."""
from types import SimpleNamespace
from unittest.mock import patch
import pytest

from critical_tests.test_native_entry import plugin, captured
from native_adapter_tests.test_native_delivery import REQUESTER
from browser_credentials.spec import RequestSpec, SpecError


def test_card_expiry_after_child_ready_cancels_and_forgets_handle(tmp_path, monkeypatch):
    p = plugin(tmp_path, monkeypatch, ['aside_vault'])
    d = captured()
    spec = RequestSpec.for_native(descriptor=d,requester=REQUESTER,purpose='PUBLIC',label='Aside Daemon',hermes_root=str(tmp_path))
    cancelled = []
    h = SimpleNamespace(request_id=d['request_id'],url='https://fixture.invalid/',cancel=lambda:cancelled.append(True))
    p._start = lambda *args, **kwargs: h
    with patch.object(p,'_card',side_effect=SpecError('native_request','scope or lifetime mismatch')):
        with pytest.raises(SpecError):
            p.launch(spec)
    assert cancelled == [True] and p._live == {}
