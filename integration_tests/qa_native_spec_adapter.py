"""Fixture-only QA bridge to the REAL private RequestSpec factory/config parser.

All descriptor data are public synthetic; no capture or authentication occurs.
No validation, capability, requester or permission checks are patched/relaxed.
"""
from browser_credentials.spec import RequestSpec, SpecError
from native_adapter_tests.test_native_delivery import descriptor


def make_spec(data):
    if not hasattr(RequestSpec, 'for_native'):
        raise SpecError('native_request', 'baseline private native factory absent')
    captured = descriptor()
    captured['request_id'] = 'public-qa-request'
    captured['requester'] = dict(data['requester'])
    spec = RequestSpec.for_native(descriptor=captured, purpose=data['purpose'], label=data['label'],
                                  requester=data['requester'], hermes_root=data['hermes_root'])
    config = spec.to_server_config('public-qa-request')
    # Preserve QA's explicit invalid-scope inputs, so the REAL parser refuses them.
    config['spec'].update(data)
    return RequestSpec.from_server_config(config, request_id='public-qa-request')
