# Private native consumer protocol

This is an in-process specialization of the existing one-time ECDH service, NOT
an extra generic `RequestSpec.kind` or an extension of its `code`/password return
channel. The ordinary protocol is unchanged.

## Trust and scope

`BrowserCredentials.native_auth_session(vault_id, capability=..., origin=...)` requires
nonempty current profile, platform, session key and requester ID. Their canonical
JSON SHA-256 becomes the context ID. `Scope` fixes that profile/context/vault;
the page cannot edit them. `NativeSession` mints a random operation ID and request
ID and a maximum 120-second **absolute** lifetime (default 60, not reset by open).
The capability is the distinct literal `native-login-once`; a vault kind or
permission flag is not a substitute.

`origin` is trusted plugin code, never serialized model/page data. Its `bind`
returns exact expected process, signing-code identity, window/field/button IDs
and the current operation/context association. `revalidate` must reprove that
association, not merely compare labels. Code identity is necessary but not equivalent to request provenance. A sufficient
AX requester/application association combined with trusted request-start/window-
creation correlation may establish it; an audit-token API is not mandatory.
Current default `AsideOrigin` is unimplemented, and the real CoreAuth association
metadata remains uninspected, so it refuses. See native-binding-assessment.md.
The task-owned fixture origin is a separate public-only child-launch authority,
not production Aside authorization.

The backend checks dynamic SecCode validity/unique-code digest, actual executable
path, local UID, process birth, on-console unlocked/login-complete session,
Accessibility trust, exactly one window and secure field, enabled controls and
settable secure `AXValue`. Console UID and each supplied audit/session identity
must be actual non-bool integers in `0..2^32-2` (unsigned 32-bit excluding the -1
sentinel), with at least one session identity; no coercion or invented ID is used.
Dictionary and list plist roots retain the same uniqueness checks.
It compares retained AX objects during rechecks, but object equality alone is not
request-generation/provenance proof: the trusted origin must still attest ownership.
Unknown attribute/permission errors deny; only documented unsupported attributes
can represent absent optional AX metadata. No global AX search or focused-field
fallback exists. Leases prevent competing requests in this process; there is no
cross-process lock or claim of hostile same-UID isolation.

## Collection

Only after acquisition and revalidation does the session create its ephemeral
P-256 key. `NativeLink` is loopback-only (`127.0.0.1`, random port, 256-bit random
path token). It validates exact Host and mandatory same-Origin POST headers,
accepts JSON only, caps the body at 16 KiB, suppresses all HTTP access/body logs,
and sends no-store, no-referrer, frame denial and restrictive CSP headers.

The native entry page checks target validity before being served and again on
open; it enables no password input before open succeeds. It is not publicly
published. Reverse proxies, HTTPS/Funnel delivery, remote link notification and
operational lifetime integration are **not enabled or tested** here. Do not feed
a loopback link into a Slack notification as if it were remotely reachable.

Open response: `v=1`, immutable profile/context/vault/operation/request IDs,
`kind=macos_login_password`, explicit Mac-not-vault label, random 32-byte `sid`,
and uncompressed P-256 server public key.

Submit outer object has EXACTLY `v`, `sid`, `client_public_key`, `iv`, `ciphertext`.
The existing crypto implementation is reused:

- ECDH P-256 → HKDF-SHA256, salt raw sid, info `hermes-browser-credentials/v1/submit`.
- AES-256-GCM, random 12-byte IV; AAD is `native-login-once:<request_id>`.
- Decrypted object has EXACTLY `kind`, `operation_id`, `context_id`, `profile`,
  `vault_id`, `password`, matching every immutable request scope field.
- Password is nonempty valid UTF-8, at most 1024 characters, no NUL; no attempt is
  made to normalize or guess a Mac/vault password from its text.

The same envelope with `aside_unlock`, `bitwarden_unlock`, `login`, storage
fields, wrong scope, wrong sid/key/nonce or extra plaintext fields is rejected.
Canonical base64url validation and lifecycle nonce tracking are reused. Only one
submission attempt is consumable: any validation/consumer failure ends the
session and drops its key. No implicit retry, storage or keychain read follows.

## Private use and terminal state

Submission rechecks before decryption and the backend rechecks immediately before
write and press, including deadline. Writes use exact retained field AXValue;
presses use only its bound submit button. Before clearing, trusted origin
ownership, session/process identity and the retained target are revalidated.
If ownership becomes false/unknown or the target/session changes, no further
write (including clearing the old refs) is permitted, even if a later check could
recover. Otherwise clearing is attempted once on the original retained field;
success requires its write to return exactly `True`. There is no secret
value/length readback, field reselection or focus fallback. The gap between
final AX checks and an OS call cannot be atomic across processes; real CoreAuth
acceptance is still an independent gate. If the target exits or ends the request
before the clearing revalidation, the result remains `input_cleanup_unknown`;
a fixture's own clear acknowledgement cannot substitute for trusted ownership.

The PUBLIC-only manual runner requires exactly one acknowledgement with exact
keys and literal `True` match/clear flags, delivered status, normal child exit 0,
nonexposure and no forced termination. Timeout cleanup escalates termination to
kill/reap of only its own child; forced cleanup is never a completion PASS.
The unchanged Swift fixture stops immediately after pressing submit, so its older
UI PASS does not establish acceptance under the stricter ownership/clear policy.

Open/cancel/submit/tick share a request lock. Duplicate/concurrent submissions
have at most one consumer call. Cancellation validates the original sid. An idle
listener ticks absolute expiry; exiting its context cancels outstanding work and
closes its socket/backend. The host must use the context manager and must not
retain an unserved session. No daemon, persistence or automatic host restart is
installed.

Outputs contain only `status`, request/operation/scope identifiers, target PID,
`kind`, provenance and `via=native_private_link`. `input_delivered` means AX input,
bound press and the original-field clearing write were affirmatively successful,
NEVER OS authentication success or vault-unlocked. `input_cleanup_unknown` is a
terminal failure: input/press may already have occurred and clearing was refused
on lost/unknown ownership or was not affirmatively successful. Its key is dropped
and backend closed; never infer an empty field, no input, or permission to retry.
A `denied` result after an attempted OS call can also mean partial input/unknown
action outcome; do not claim nothing happened or retry. The page
uses cautious failure wording. The in-memory audit records the same sanitized
provenance; the hosting plugin may serialize these rows with its approved audit
writer, never encrypted bodies, sid, keys, values or lengths. Raw exceptions are
not included in any model/page result.

## Parent-only integration gate

Do not edit the parallel repair's `vault_unlock.py` until its final UNKNOWN
whole-operation fix is integrated. Keep all existing exported `denial()` calls
until an authenticated Aside origin adapter is available. The new private plugin
API is ready to consume that adapter; replacing denial with a title/PID lookup
would be a security regression, not integration.

For later authorized integration, acquire a native session only after a whole-
operation native-only eligibility check and explicit native capability. Start its
private hosted UI, consume the encrypted value internally and return only the
sanitized outcome; then independently re-probe actual vault state before any
`unlocked` success. Do not invoke `aside_unlock_prompt`, `_read_listed_item`, DOM
fill or the ordinary `start_request`. Mixed/unknown/malformed states remain
whole-operation refusal. Retain pre-existing link request provenance separately
from a later native request. Default missing-origin failure must still produce
no page and no credential read. See the task's untracked parent-integration
instructions for the exact withheld call sites and acceptance gap.
