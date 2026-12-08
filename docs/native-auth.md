# Native authentication: private consumer and remaining Aside binding gate

## Implemented, not installed

`native_auth_required` is a structural extension mode, not a verified OS prompt.
The ordinary `browser_credentials_unlock target="aside"` still returns the
compatible `native_input_unsupported` outcome. No OS credential is accepted by an
agent-facing tool, generic `RequestSpec`, ordinary vault page or store. The
existing ordinary Aside/Bitwarden behavior is unchanged.

A separate **working private service** now exists:

- `BrowserCredentials.native_auth_session(...)` derives a context fingerprint from the
  current profile/platform/session/requester, then creates a private native
  session, only with the explicit `native-login-once` capability.
- `native_auth.prepare_native` / `NativeSession` preflight an authenticated origin
  adapter and exact target **before generating a collection key or page**.
- `NativeLink` hosts only an ephemeral loopback entry page. Its label explicitly
  says “Mac 로그인 비밀번호 — 금고 비밀번호가 아닙니다” and promises no storage.
  The page's real WebCrypto client sends an encrypted, type/scope-bound envelope.
- `MacAXBackend` revalidates the origin, running process/code identity, UID,
  unlocked console session, process birth, unique window, secure field and submit
  button. It retains exact AX objects and compares them again, rather than
  selecting the focused field. It checks lifetime immediately before AX write
  and button press. A private, in-process lease prevents concurrent sessions from
  owning the same native target in this service.
- `AXProbe` implements real `AXValue` writes and `AXPress` on those retained
  handles. It never reads `AXValue`, types globally, uses a clipboard or asks for
  Accessibility permission. Dynamic `SecCodeCopyGuestWithAttributes` and
  `SecCodeCheckValidity` validate the **running** process, not just a file named
  like the expected app. Microsecond process birth is checked around that query.

These are executable components, not a simulated `delivered` marker or a route
that returns the password to the parent process. The actual OS password stays
inside the transient browser/service/AX path. Nothing is passed in argv, env,
plaintext files, keychain, tool results or audit records. Python/JavaScript and
OS UI frameworks can internally copy immutable strings; no claim of cryptographic
RAM erasure or resistance to a compromised same-UID process is made. References
are dropped, mutable client plaintext bytes zeroed, CF secret references released
immediately, input fields cleared, and terminal requests discard their private
key. Clearing the retained native field is best effort, not a verified OS-memory
wipe. No value/length readback or screenshots are used for success.

## Exact unresolved production signal

The shipped `AsideOrigin.bind()` is **UNIMPLEMENTED**, not evidence of API
impossibility. Existing receipts establish exact OS field identity/input, but do
not inventory the supported CoreAuth window/field attribute/action names or
record a trusted request-start baseline and window-creation association. Those
signals are **UNINSPECTED**, not demonstrated absent. A title alone is not proof;
identity, creation correlation, uniqueness and retained object stability must be
evaluated together. An undocumented audit-token/request-ID interface is **not**
the only acceptable design.

Consequently the private plugin method's **default real Aside path denies before
collection**, while actual Aside origin adapter work and its AX inventory remain
unfinished. See [native-binding-assessment.md](native-binding-assessment.md) for
observed fields, the limited real self-process names query, correlation
counterexamples and the precise parent-approved empty-prompt inspection needed.
The current fixture nonce/AXIdentifier design is not asserted to be CoreAuth's
actual metadata contract. No opt-in setting bypasses this gap. The internal
adapter and `probe` injection points are trusted-code/test seams, not MCP/browser
arguments. Never forward an OS credential through `computer_use`, an ordinary
unlock request, keychain item or a model-selected random PID/window.

The coordinator separately proved public-sentinel input/clear in an actual Apple
LocalAuthentication dialog, and an unlocked task-owned secure field. That proves
AX input feasibility, **not** this origin binding, this private transport, or a
successful real-password authentication. Historical handles must never be reused.

## Protocol and verification levels

See [native-consumer-protocol.md](native-consumer-protocol.md) for the envelope,
lifecycle, trust boundaries and parent integration requirements.

| Level | Verification in this change |
| --- | --- |
| Private request → encrypted submission → native policy → nonsecret status | Executed through actual loopback HTTP, real Node WebCrypto and generated page JS on linkedom; native field boundary is a deterministic fixture |
| Running code identity | Executed with real libproc/Security.framework on a task-owned signed `/bin/sleep` child; not an authentication process |
| Exact AX write function | Executed with real CF strings and an instrumented AX call boundary, including immediate release and exact-handle assertion; not live secure-field I/O |
| Real task-owned NSSecureTextField with this service | **NOT RUN**: console was locked at the prerequisite check; the UI branch was stopped. A public-only fixture and manual runner are supplied; compiling it is not running it |
| Real Aside origin/request binding | Missing signal described above; default safe refusal |
| Real password / authentication acceptance | **NOT RUN, not authorized** |

The native tests cover wrong type/capability/scope, absent origin, malformed
identity, permission/lock failures, multiple/stale/swapped targets, deadline
crossing during final recheck, cancellation, duplicates, failures and sanitized
receipts. These bounded passes are not a full pytest pass. The unchanged guard
rejects required scratch writes on immutable base and candidate; the full
fixture also snapshots other profiles, outside this worker's permission. This
worker runs collection plus direct unchanged-guard comparison, not that snapshot
or the full suite, and does not weaken the safety guard.
