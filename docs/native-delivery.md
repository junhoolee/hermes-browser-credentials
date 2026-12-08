# Human-confirmed native delivery — private Python boundary

This is an **existing `server.py` child consumer**, not a new listener, input page,
launcher, storage mode or encryption protocol. `native_delivery.py` reuses
`MacAXBackend.consume()` and its retained-field cleanup policy. The original
identifier-bound fixture/automatic-origin path is unchanged.

## Caller contract

```python
from browser_credentials.native_delivery import prepare_native_delivery

delivery = prepare_native_delivery(trusted_capture_descriptor,
                                   requester=spec.requester,
                                   request_id=existing_request_id)
try:
    native = delivery.preview_metadata()
    png_bytes = delivery.preview_bytes()
    # Serve these original pre-input bytes ONLY from the existing request's
    # api/native-preview endpoint with Cache-Control: no-store.
    # Existing encrypted submission is decrypted in THIS SAME child.
    result = delivery.consume(decrypted_password, {
        "preview_id": submitted_preview_id,
        "preview_sha256": submitted_preview_sha256,
        "human_confirmed": submitted_human_confirmed,  # preserve exact type/value
    })
finally:
    delivery.close()
    # Existing backend owns/discards its ServerKey/plaintext on ALL terminal paths.
```

`preflight()` returns an exact bool and never inputs. Preview getters raise only
`NativeDenied('native_delivery_unavailable')` after denial/expiry/cancel/consume.
`close()` is idempotent. The existing backend must call it when lifecycle expiry,
cancel or child shutdown occurs, even when there are no further adapter calls.
The adapter owns no cryptographic keys and starts no timer, server or thread.

`consume()` returns exactly:

```json
{"status":"input_delivered","provenance":"human_confirmed_window"}
```

Other statuses are `denied` and `input_cleanup_unknown`. Delivery means the AX
write/press succeeded **and the still-owned original field was cleared**. It is
NOT authentication success, Vault unlock success, or automatic requester/LAContext
correlation. A disappearing window after possible write/press is cleanup-unknown,
not evidence that no input occurred. The backend maps it to terminal
`result_unknown`, disposes its existing key, and never retries/falls through to a
store. It must not turn an unknown outcome into “nothing was entered.” An OS
handle-release exception after a possible input is also sanitized to terminal
cleanup-unknown; uncertain releases are not retried or represented as confirmed.

## Trusted descriptor v1 (exact keys)

- `v`: exact integer `1`; `provenance`: `human_confirmed_window`.
- `request_id`: exact existing request ID, 1–128 ASCII token characters
  `[A-Za-z0-9_.:-]`.
- `requester`: exactly the existing five keys `type`, `profile`, `platform`,
  `session_key`, `user_id`, all nonempty clean strings up to 256 characters;
  `type` is `agent`/`user`, profile is a 1–128 ASCII token. Must match the trusted
  caller's requester byte-for-byte, including profile/session. This is request
  scoping, NOT authentication of arbitrary web/agent target dictionaries.
- `pid`, `uid`, `process_birth`, `executable`, `code_identity`: renderer capture
  metadata. PID/window integers exclude booleans. Birth is `seconds:microseconds`.
  The current running process must have the same UID as this child, birth, exact
  executable and running-code digest. Executable is a normalized `/System/Library/`
  path ending in `coreautha`; dynamic running code is also validated against
  `anchor apple`. No invented real AXIdentifier or unobserved signing identifier
  is required.
- `session_id`: current `AXProbe.console()` SHA-256 digest, 64 lowercase hex.
  Its chosen IOConsole scalar range is a **local policy for those specific keys**,
  not proof that all macOS SDK session-identity keys have the same semantics.
- `window_id`: exact captured WindowServer CGWindowID, positive uint32;
  `window_title`: exact captured AX title; `app_name`: same clean displayed title.
  This label is what the person judges, not automatic operation-origin proof.
- `preview_id`: unique request-bound 1–128 ASCII token; `preview_sha256`: SHA-256
  of the actual pre-input PNG; `preview_png_b64`: standard strict base64 PNG bytes.
  Capture is made by the trusted coordinator, never a web target selector.
- `captured_at`, `expires_at`: same-host `time.monotonic()` values, finite strict
  int/float; `captured_at <= now < expires_at <= captured_at + 120`. No wall-clock
  timestamps, booleans or nonfinite values.

PNG policy: original digest-bound bytes, max 8 MiB, 8-bit noninterlaced image,
width/height ≤8192 and ≤32 million pixels. CRCs/chunks are checked. Text/EXIF,
unknown ancillary metadata and trailing bytes are refused. The capture producer
must strip ancillary text/EXIF/ICC metadata **before** calculating the approved
hash (for example re-encode the target-only RGB/RGBA image without copied `info`).
Pixel contents and “pre-input” timing are trusted capture obligations, not claims
that a generic PNG parser can prove. The adapter never captures after input.

## Exact AX target and cleanup

The actual bridge enumerates only the captured renderer PID's `AXWindows` and
matches `_AXUIElementGetWindow` to the captured CGWindowID, plus exact title and
window→app parent relation. It walks the matched window only, requires one secure
text field, same PID/parent chain, field/default/cancel `AXWindow` and
`AXTopLevelUIElement` relations, and distinct enabled `AXDefaultButton` /
`AXCancelButton` descendants. It does **not** choose the first button, focus,
coordinates or any AXIdentifier. Unrelated windows do not become fallback targets.

Original window/field/default/cancel refs are retained through the existing bridge
and compared with CFEqual on every revalidation. Temporary revalidation CF refs
are released separately. Lost/unknown ownership never clears even an old retained
field; failed clearing never reports delivered. Same retained objects do not prove
an unobservable operation-generation or selected Vault identity: this mode is
intentionally `human_confirmed_window`, not `origin-bound-ax`. Selected-Vault
authentication verification is a separate coordinator task.

## One-shot / concurrency

A per-instance lock serializes submissions. The original in-process native lease
is retained. Nonblocking `flock` leases additionally exclude two existing server
children targeting the same process birth/session/window. Requester/request IDs
are burned once with a nonsecret **one-byte tombstone**, including cancel/failure,
so preparing the same descriptor again does not create a retry route.

These files live under the existing inherited `$TMPDIR` in an owner-only 0700
directory, filenames are SHA-256 digests, files are 0600, nofollow, regular,
single-link, and contain no credential/PNG/requester text. Handles are close-on-exec
and released on terminal close; active lease inodes are not unlinked. All server
children for this profile must inherit the same approved TMPDIR. This does not
claim isolation from malicious code running as the same OS UID or exclusion
across unrelated TMPDIR namespaces. Do not prune active leases; scratch's ordinary
idle retention can remove expired tombstones after the descriptor TTL has passed.

## Public-only verification

Prepare a dedicated canonical absolute directory, owned by the current UID,
with mode 0700. Its fixed `tmp` child must also be mode 0700 and must not be a
symlink. Set `QA_TASK_ROOT` to that directory and `TMPDIR="$QA_TASK_ROOT/tmp"`.
The bounded joined fixture and `qa/run_qa.py` reject unset, relative, symlinked,
non-owned, group/world-accessible or mismatched roots. They do not relax the
product-wide autouse safety guard. Example (new task-owned directory only):

```sh
export QA_TASK_ROOT="<absolute-new-task-owned-directory>"
mkdir -m 700 "$QA_TASK_ROOT"
mkdir -m 700 "$QA_TASK_ROOT/tmp"
export TMPDIR="$QA_TASK_ROOT/tmp"
```

```sh
TMPDIR="$QA_TASK_ROOT/tmp" \
PYTHONDONTWRITEBYTECODE=1 <supported-python> -m unittest \
  native_adapter_tests.test_native_delivery -v
```

These tests execute the real adapter, enumeration policy and CF write/press code
at mocked OS call seams, plus an owned **non-UI** `/bin/sleep` running-signature
control and an owned Python child for cross-process lease rejection. They use
only public nonsecret control text. They do not assert a live CoreAuth input or
actual authentication pass. Prior Swift/oracle files are byte-unchanged.

Do not invoke the full pytest suite here: `tests/conftest.py` snapshots every real
profile's secret/log paths and forbids writes beneath the required real-profile
scratch root. This safety/scope conflict is reported, not bypassed. The coordinator
handoff script runs a named frozen offline unittest population separately, excludes
the live self-AX inventory test explicitly, and records exact IDs/hashes/results.
