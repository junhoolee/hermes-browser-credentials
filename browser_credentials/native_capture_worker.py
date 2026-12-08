"""Fixed private helper. Never a general command/targeting tool."""
from __future__ import annotations
import base64
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from .native_consumer import NativeDenied

MAX_PNG = 8 * 1024 * 1024


def produce(request, *, tool):
    if (type(request) is not dict or set(request) != {'v','pid','window_id','request_id'}
            or type(request['v']) is not int or request['v'] != 1
            or type(request['pid']) is not int or not 0 < request['pid'] < 2**31
            or type(request['window_id']) is not int or not 0 < request['window_id'] < 2**32
            or type(request['request_id']) is not str or not re.fullmatch('[0-9a-f]{32}',request['request_id'])):
        raise NativeDenied('native_capture_unavailable')
    started = time.monotonic()
    result = tool(dict(action='capture',mode='vision',pid=request['pid'],window_id=request['window_id']),
                  session_id='native-preview-'+request['request_id'])
    if type(result) is not dict or result.get('_multimodal') is not True or result.get('error'):
        raise NativeDenied('native_capture_unavailable')
    images = [x for x in result.get('content',[]) if type(x) is dict and x.get('type') == 'image_url']
    if len(images) != 1:
        raise NativeDenied('native_capture_unavailable')
    url = images[0].get('image_url',{}).get('url')
    prefix = 'data:image/png;base64,'
    if type(url) is not str or not url.startswith(prefix) or len(url) > len(prefix)+(MAX_PNG+2)//3*4:
        raise NativeDenied('native_capture_unavailable')
    raw = base64.b64decode(url[len(prefix):],validate=True)
    from .native_capture import _sanitize_png
    raw = _sanitize_png(raw)
    return dict(request,started_at=started,finished_at=time.monotonic(),
                png_b64=base64.b64encode(raw).decode('ascii'),sha256=hashlib.sha256(raw).hexdigest())


def require_runtime(schema, backend):
    if backend != 'cua' or not {'pid','window_id'} <= set(schema.get('parameters',{}).get('properties',{})):
        raise NativeDenied('native_capture_unavailable')


def main():
    try:
        data = sys.stdin.buffer.read(1025)
        if len(data) > 1024 or not data.endswith(b'\n') or data.count(b'\n') != 1:
            raise ValueError('invalid request frame')
        request = json.loads(data)
        # Public tool/schema only. Missing old-version targeting fails closed.
        from tools.computer_use.schema import COMPUTER_USE_SCHEMA
        from plugins.computer_use import configured_backend_name
        require_runtime(COMPUTER_USE_SCHEMA, configured_backend_name())
        from tools.computer_use.tool import handle_computer_use, release_computer_use_session
        try:
            with open(os.devnull,'w') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                result = produce(request,tool=handle_computer_use)
        finally:
            if type(request) is dict and type(request.get('request_id')) is str:
                release_computer_use_session('native-preview-'+request['request_id'])
        sys.stdout.write(json.dumps(result,separators=(',',':'))+'\n')
        return 0
    except Exception:
        # No OS errors, paths, tool results or pixels in error output.
        sys.stdout.write('{"error":"native_capture_unavailable"}\n')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
