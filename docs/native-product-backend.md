# Existing product backend: human-confirmed macOS window input

## Private caller contract

`BrowserCredentials.native_password_prompt(descriptor, *, purpose, label)` is an internal Python service entry, not a registered tool, command, schema field or arbitrary PID/window selector. A trusted caller supplies the OS owner's nonsecret, pre-input capture descriptor as a JSON-compatible dict. This does not itself certify the descriptor: `browser_credentials.native_delivery.prepare_native_delivery` must validate its exact signed renderer/process/session/window capture and prepare the owned AX handles in the server child.

The backend wraps the descriptor with the current requester (profile/platform/session_key/user_id), a one-shot capability and at most 60 seconds of same-host monotonic lifetime. This is the entire capture capability window, not a 300-second native submission promise: the server clamps api/open submit_deadline_s to the remaining capability lifetime and its supervisor expires it without waiting for another submit. Existing normal-mode TTL behavior is unchanged. `RequestSpec.for_native` freezes a JSON copy. `launcher.start_request` assigns its real UUID and calls `to_server_config(request_id)` once, before spawning. Only the existing inherited stdin configuration carries `native_request = {request_id, requester, expires_at, descriptor}`. Neither `RequestSpec.from_dict` nor `to_dict` accepts/emits the capability. `RequestSpec.from_server_config` checks the exact request ID/requester/lifetime and all the ordinary spec constraints. Native mode cannot change profile or choose any store. No descriptor/PNG is put into active JSON, audit, environment, argv, results or stdout.

This is a process-local trusted-caller boundary, not a cryptographic signature over a public web descriptor. Do not expose the private producer/parser as a tool or HTTP endpoint. The OS owner is responsible for validating the descriptor's own shape and provenance. A copied public native-kind spec without the private capability is rejected.

## Existing server/encryption path

The implementation stays on `launcher.start_request` → existing `browser_credentials.server.main` / `ServerContext` → existing ASGI `api/open`, `api/submit`, `api/cancel`, existing serving helpers and v2 ECDH/HKDF/AES-GCM envelope. It does not call `NativeLink`, `native_http`, a prototype listener, new HTML or a second encryption implementation.

Inside the SAME server child, create preflight imports the actual `native_delivery.prepare_native_delivery` by default. `native_factory` may only be supplied by Python callers to `ServerContext` or `main` for tests; it is never loaded from JSON, environment, a module path argument or the web. After merge the default must reach the OS owner's real module; this backend tree alone does not contain that module.

`target.native` is exactly `{app_name, preview_id, preview_sha256, preview_path:'api/native-preview'}`. The backend snapshots the adapter's pre-input bytes/metadata in memory and checks PNG magic/hash. `target.stores=[]`, `target.profiles=[]`, `profile_editable=false`. The same ASGI prefix serves only that snapshot via GET/HEAD after open and before a terminal outcome, with existing no-store/security headers. A GET (not HEAD) is required before accepting the human confirmation. Nothing captures a screen after input.

Decrypted JSON has exactly `{kind:'macos_login_password', password, preview_id, preview_sha256, human_confirmed:true}`. Exact `is True`, matching preview ID/hash, native preflight and request scope/lifetime are required. It rejects extra store/profile/PID/window fields. `consume(password, confirmation)` executes in this child and is never routed to a storage process or the launcher. The returned adapter object is reduced to fixed status/provenance words; extra fields and exception strings are discarded.

## Result semantics

- `input_delivered` + `human_confirmed_window` → existing `status:'delivered'`, `storage.type:'native_window'`, no `code`/password callback. This proves delivery/confirmed cleanup at the adapter boundary, **not authentication**.
- `denied` → terminal failed/native_denied, no storage fallback.
- `input_cleanup_unknown`, malformed status/provenance, `authenticated` (unsupported claim), or an exception after calling consume → terminal failed with `reason/error_code:'result_unknown'`, `native_status:'input_cleanup_unknown'`, HTTP 422. Never retry.
- Missing child `done` → conservative native result_unknown, not a safe no-input claim.
- Cancellation, expiry, preflight denial and attempt exhaustion dispose the native key/preview and close the owned adapter. Native consumption is one-shot. Ordinary existing kinds retain their existing parent-value/storage behavior.

The plugin's model-facing native result/finish notification explicitly separates delivery from authentication (`authentication_verified:false`) and never returns the secret. The initial generic LinkCard still needs coordinator-owned native wording in `notify.py`: its legacy fallback incorrectly says a storage profile/site. This file was outside the backend's approved edit list and was not modified.

## Verification boundary

`backend_tests/` avoids the existing `tests/conftest.py` real-home snapshot fixture. It exercises the private producer → JSON serialization → parser → actual existing ASGI/crypto consumer, plus actual `start_request` → real server child → loopback HTTP → owned synthetic fake OS boundary. The child invokes `server.main(native_factory=...)`, not a different HTTP stack. A test-only Python wrapper supplies that internal function dependency; fake Tailscale only models old serving CLI calls and never changes networking settings.

All values are synthetic. The bounded suite additionally executes the **unchanged actual `ui/src/lib/crypto.ts::encryptSubmission`** with Node's WebCrypto (built-in TypeScript stripping, import-path relinking only) over real loopback into the existing child server. This is not a browser/UI acceptance claim. No real native UI/capture/input/authentication, browser or installed plugin was used. Default module dispatch is tested with a temporary Python module double, not a claim that the OS adapter is present here. Legacy api_key/login/secret controls exercise real backend storage dispatch with a recording fake store (the api_key env-name policy is limited to the owned synthetic name); otp/Bitwarden/Aside controls preserve their existing parent delivery. Those are not real credential-store acceptance.

The full existing pytest suite is **not run**: its unchanged autouse fixture enumerates/snapshots every real profile and its audit hook rejects required scratch writes under real `~/.hermes`. `probe_safety_fixture.py` executes the unchanged hook against a never-written scratch filename without invoking snapshots; no guard was weakened. Bounded suite passes are not full-suite/product acceptance. UI integration, real OS adapter merge, initial notification wording, independent review and authorized product acceptance remain coordinator work.
