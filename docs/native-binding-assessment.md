# Native AX binding assessment — observed, uninspected, unimplemented

## Decision

**Insufficient observed evidence to authorize the real Aside consumer today;
NOT a demonstrated missing AX API or platform impossibility.** The real
`AsideOrigin` adapter is unimplemented. Its denial is not evidence that a
request-ID/audit-token field is required. The actual CoreAuth window/field
supported metadata has not been inventoried, and this worker cannot safely
invent it or trigger a new real authentication request under its permission.

The generic private consumer is executable and tested. Its nonce-bearing
`AXIdentifier` fixture contract is not presented as CoreAuth's actual contract.

## Actual observations and limits

The task evidence `ax-metadata-inventory.json` hashes the inherited proof files
and contains the exact new read-only own-process result. No historical PID or
window handle was reused.

| Signal | Observation | Decision value |
| --- | --- | --- |
| OS process/path, exact window ID/title, secure field role/subrole, settable/write/clear | Coordinator's historical exact-field proof records these | Proves where the public sentinel went, not the origin of a new request |
| App/child/window roles | Earlier capability script queried only AXRole, AXSubrole, AXChildren, AXWindows | Other attributes were not queried, so cannot be called absent |
| Earlier two windows/two secure fields | Recorded by that traversal | Could include the same AX element reached through both Children/Windows with pointer-based deduplication; not sufficient proof of two distinct prompts |
| This worker's dynamic code/UID/birth | Real libproc/Security.framework on an owned signed child | Running-process identity implementation works; not real Aside provenance |
| Supported attribute/action/parameterized names | New API executed on this inventory script's own application root only | All three returned `-25208` (`kAXErrorNotImplemented`, SDK AXError.h). This non-UI interpreter root does not expose AX; **does not describe CoreAuth** |
| CoreAuth window/field names inventory and requester/parent association | **UNINSPECTED** | Cannot conclude metadata is absent or sufficient |
| Trusted origin action time + baseline + unique newly created auth window | **UNINSPECTED** in inherited receipt | Cannot retroactively bind the historical prompt to a newly minted operation |
| Actual Aside adapter | **UNIMPLEMENTED** | Remaining feature work, not a platform result |

`AXProbe.names()` now calls `AXUIElementCopyAttributeNames`,
`AXUIElementCopyActionNames` and `AXUIElementCopyParameterizedAttributeNames`.
It reads names only, records query failure separately from an empty supported
list, and never reads AXValue or parameterized contents. This enables the next
narrow inspection without logging values. It does not automatically enumerate
other processes/windows.

## Evaluate the proposed lower-cost binding signals

These are design analyses/counterexamples, not simulated native tests advertised
as real measurements.

| Candidate | What it can establish | Unresolved counterexample / necessary check |
| --- | --- | --- |
| Exact signed CoreAuth PID + UID/session + field handle | Identity of the OS input receiver | CoreAuth hosts authentication for applications other than the intended Aside context |
| Prompt title/app label equals Aside | Intended-looking requester label | Labels alone do not prove the actual originating executable/context; another process or old prompt may have the same label |
| Request-start baseline excludes old windows; only one new window arrives inside a bounded interval | Strong causal correlation candidate, rejects known old prompts | A concurrent unrelated authentication may win the interval. Need observed originating-application metadata or a justified exclusive creation protocol, not time alone |
| One semantically unique AX window/field/button | Removes target ambiguity at that observation | Does not identify which application requested that window; deduplicate by CFEqual/window ID, not pointer count |
| Retained AX objects and immediate stable recheck | Detects many replacements and prevents focus fallback | Preserves the identity that was first selected; cannot repair an incorrect initial origin selection |
| Requester PID/application relation exposed by supported AX metadata + verified originating app + trusted request-start correlation + semantic uniqueness + retained rechecks | Potentially sufficient non-audit-token design | Must actually inspect that relation, establish its semantics and reject conflicting/unknown association; this evidence is not yet collected |
| Trusted originating application's explicit newly created prompt registration + verified native receiver and operation lifetime | Another potentially sufficient design | Requires a real authenticated app integration, not an agent-supplied dictionary |

Thus requester identity/correlation must be investigated before deciding the
adapter shape. No undocumented token API is declared the only acceptable path.
Current refusal is justified by **uncompleted measurement and adapter work**, not
by a claim that AX cannot establish enough identity.

## Exact remaining parent-approved inspection

The historical owned prompt was cancelled. If no newly authorized owned prompt
is present, obtaining its instance-specific names/relations requires the parent
to authorize one **empty, no-submit, no-password** real Aside authentication
request and its cancellation. This worker did not create it. Do not unlock the
console, grant permissions, read another profile or reuse historical handles to
obtain evidence.

In a permitted unlocked session, the parent should do only the following:

1. Bind the initiating Aside executable/code/UID/process birth and the verified
   current profile/vault context. Record a monotonic request-start value and an
   exact pre-action window baseline before the one authorized action.
2. Observe newly created CoreAuth window(s) by semantic window IDs and AX object
   equality, owning PID/process birth/code identity, local UID/session and the
   event/observation interval. A WindowCreated observer is one candidate; its
   notification support must be checked, not assumed.
3. On only the newly owned window, secure field and bound buttons, collect the
   supported attribute, action and parameterized **names**. Never read AXValue,
   selected text, text ranges, number of characters or secret-bearing labels.
4. Read only supported nonsecret identity/relationship metadata: role/subrole,
   AXIdentifier if present, PID, Parent/Window/TopLevelUIElement relations and
   a window-number mapping if actually supported. For title/description/help/
   document/URL or custom requester metadata, first classify the value as safe;
   record an expected-identity match/hash or availability flag, not raw content
   that could contain credentials, identity text or authorization URLs.
5. Determine whether any supported relation identifies the real requesting Aside
   app rather than only the CoreAuth renderer. Evaluate concurrent/old/multiple
   prompt rejection and stable retained object comparisons. If evidence is still
   insufficient, report exactly the inspected names/relations and why the
   correlation cannot disambiguate; if sufficient, implement that adapter with
   strict TDD rather than retaining an unnecessary stub.
6. Cancel only the owned empty request. No secret request, value input, submit,
   authentication result or production enablement is authorized by inventory.

The already compiled task-only public fixture can exercise names, event timing
and native/HTTP transport once separately allowed in an unlocked console; it
cannot prove real CoreAuth requester provenance. This worker stopped that UI
branch on observed console lock, so its field names/event correlation are also
NOT RUN here.
