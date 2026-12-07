# Aside native-auth recognition (recognition-only)

The screen state `native_auth_required` is distinct from `locked`, `unlocked`
and `unknown`. It does **not** authorize entering a vault master password,
clicking an authentication button, collecting an OS password, or declaring a
native dialog ready. Native input requires a separate capability/identity check.

## Positive mode evidence

In the inspected shipped Aside Vault UI (2.0.2649.138), the keyless component
receives `state`, `standalone` and `onUnlocked` props. Its native-backed,
`state.kind === "keyless"`, `state.locked === true` branch renders one direct
button (`data-slot="button"`); its handler invokes `auth.biometricUnlock`.
While pending, that button is disabled and contains an `svg.animate-spin`.
The standalone recovery and migrating/needs-key branches are different modes.

The probe requires the exact extension document/authentication route, complete
and visible DOM, no password/forms/other inputs, no global busy/error/dialog
signals, and the positive mode props **bound to that button**. Positive mode
evidence is discovered independently through DOM-attached React roots/ancestors
and their current tree, before validating the button. Missing slots, unresolved
or ambiguous button Fibers, malformed controls or conflicting password/search
UI then return `unknown`, never ordinary `locked`/`unlocked`. Only a valid single
native control may return `native_auth_required`. Traversal examines at most
2,000 DOM elements, 2,000 Fibers per distinct current root and 128 ancestors;
exceeding a DOM/tree bound returns `unknown`. It never uses a stale alternate.
It reads no hooks, passwords, field values, account identifiers or translated
labels. Missing/changed evidence fails closed.
The stable-observation and successful-CLI-completion checks remain in force.

This intentionally depends on provider React internals. A provider change can
produce `unknown`; there is no text-only, route-only or global-keyboard fallback.
A disabled spinner is evidence of the pending **web mode**, not proof that an OS
authentication prompt exists or belongs to the intended process/user/session.

## Tests

`tests/helpers/native_auth_screen.mjs` reconstructs sanitized markup and mode
props using real React DOM on linkedom. The generated statement and all its DOM
queries execute. React itself creates its Fiber metadata; it is not a fake CLI
returning expected state markers. Non-browser geometry/form ownership are
explicit shims, so these are offline DOM tests, **not real browser/native-auth
acceptance**. No requester screenshot, real account data or secret is used.

Install development-only dependencies in an isolated prefix:

```sh
npm install --prefix /path/to/task-deps linkedom react react-dom
NODE_PATH=/path/to/task-deps/node_modules python -m unittest discover -s tests -p test_aside_native_auth.py -v
```

Use an approved `TMPDIR`. The existing pytest lifecycle guard rejects any test
temporary directory under the real `~/.hermes`; that harness limitation must be
reported rather than disabling the guard or declaring the whole suite green.

Ordinary DOM unlock still rechecks before fill and preserves a newly observed
native state; native mode neither fills nor clicks. `ensure_unlocked` returns
native mode without reading a saved vault master password. `save` stops before
form actions unless the state is `unlocked`. The integration tests execute the
generated producer through the real parser/operation and multi-vault consumer,
checking no later password read/request and correct post-link result/audit
provenance. They remain offline fixtures, not live CLI/native acceptance.
