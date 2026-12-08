"""Only OS-observation/action seams are synthetic; server.main and factory are real.

Executed by a task-owned non-UI Python child. No plaintext is sent back to parent.
"""
import json
import os
import sys
from unittest.mock import patch
from native_adapter_tests.test_native_delivery import PublicProbe
from browser_credentials import native_delivery, server

probes = []
store_calls = []


def probe_factory():
    probe = PublicProbe()
    probes.append(probe)
    if os.environ.get('INTEGRATION_CLEAR') == 'false':
        probe.clear = False
    return probe


def forbid_storage(*args, **kwargs):
    store_calls.append(True)
    raise AssertionError('native_storage_forbidden')


if __name__ == '__main__':
    # Sanctioned low-level OS seam only; default prepare_native_delivery is unchanged.
    with patch.object(native_delivery, 'AXProbe', side_effect=probe_factory), patch.object(server, 'run_storage', forbid_storage):
        rc = server.main()
    summary = dict(owned_child=True, probe_count=len(probes), store_count=len(store_calls),
                   calls=[p.calls for p in probes], closed=[p.closed_count for p in probes],
                   refs_empty=all(not p.refs for p in probes))
    sys.stderr.write('INTEGRATION_BOUNDARY '+json.dumps(summary)+'\n')
    sys.exit(rc if not store_calls and all(p.closed_count == 1 for p in probes) else 71)
