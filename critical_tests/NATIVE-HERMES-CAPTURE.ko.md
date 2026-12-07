# Official Hermes exact-window capture integration

## Private product API and caller obligations

The retained private Python entry is
`svc.native_password_prompt(purpose=..., label='Aside Daemon', aside_account_checked=True, capture_backend='hermes')`.
Before calling it, the authorized human-session integration must independently
verify the intended Aside account (documentation example: `owner@example.invalid`),
the human requester and enabled-store policy. The flag is a caller attestation,
not independent account verification. OS targets are not exposed in the public
tool schema. The default Python capture backend remains compatible; callers
selecting official Hermes capture must explicitly use `capture_backend='hermes'`.

The company-specific parent CLI, account/installation checks and link-delivery
glue are intentionally not distributed. This patch does not introduce a generic
replacement launcher or claim that the private company command is reproducible.

## Implementation and trust boundary

`native_capture.capture_aside` validates the preissued request ID, signed process
lifetime/UID/console, one exact window and retained secure-field/default/cancel
references. It sends only the exact pid/window/request ID to a fixed child over
JSON stdin plus EOF. The child invokes only the installed public
`tools.computer_use.tool.handle_computer_use(action='capture', mode='vision', pid=..., window_id=...)`
API. Cua-only/schema preflight, `HERMES_DISABLE_LAZY_INSTALLS=1` and an environment
allowlist forbid secret/driver-command overrides. No driver/input/permission,
installation, focus, fullscreen or other-window fallback is added.

Only one inline PNG is accepted; path-only, auxiliary text, JPEG, duplicate,
invalid or oversized output is refused without opening a returned file. The
receipt's target echo is transport binding, not independent OS attestation. The
parent checks timestamps, digest, PNG decode/metadata stripping, unchanged target
references/identity and the minimum capture deadline again. Complete stdout plus
EOF and normal child exit have a monotonic deadline and byte limit; only the
captured owned child may be terminated/killed/reaped.

## Public regression scope and omissions

Retained tests cover product capture selection, receipt/identity drift rejection,
fixed worker transport with a public synthetic provider, private spec binding,
launcher/server/crypto/default-adapter boundaries, one-shot expiry and terminal
UNKNOWN. Synthetic pixels and input are not live Cua capture or authentication.
Two parent-command functions in the capture test and two functions in the omitted
parent-command test file are deliberately absent: four company-only functions,
not four public PASS cases. Shared adapter/joined helpers and their imports remain.

Use the task-owned `QA_TASK_ROOT`/`TMPDIR` setup in `docs/native-delivery.md` for
bounded offline runs. Do not invoke the full product pytest population: its
unchanged `tests/conftest.py` snapshots other real profiles. Public source tests,
fixture-only standalone runs, live OS input and actual authentication are separate
coverage levels. Historical handoff counts or a partial runner are not a claim
that this public revision passed all suites. UI test dependencies must already be
available; absence is a verification gap, not permission to install or skip silently.

The publication-copy bounded run executed 223 pytest cases: 222 passed and one
unchanged backend assertion failed because it forbids the substring `native` even
inside the task's filesystem path. The exact same node failed on the immutable
source candidate under that path; the assertion was not edited. A separate
standalone frozen unittest population executed 68 methods: 66 passed and two
failed (five failed assertions/subcases), retaining the older `denied` expectations
where the stricter consumer reports `input_cleanup_unknown`. Its public QA driver
also exits nonzero because failed subtests are not fully accounted by its original
result recorder; this reporting defect was not repaired as part of privacy cleanup.
The live self-AX inventory method remains explicitly excluded from that population.
Original ordinary/F1/F2 oracle assertions passed with an evidence-only source,
output and temporary-directory path binding; the frozen file itself was unchanged.
Four standalone TypeScript fixture-callable probes passed with real product
WebCrypto/validation/copy code, but the original Vitest suites and full UI build
were not run because their local dependencies were absent. None of these bounded
results is a full product, live capture or authentication certification.
