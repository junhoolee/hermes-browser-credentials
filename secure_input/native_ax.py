"""Exact native AX policy, independent of focus and with no secret subprocess.

The origin is a *trusted internal adapter*, not a dictionary from a tool/page.
It must authenticate the native request to its originating operation. App titles,
vault labels, a DOM native_auth_required result and an Apple signature alone do
not do that. Shipped AsideOrigin is UNIMPLEMENTED pending inspection/design of a
sufficient AX identity + request correlation binding; its refusal is NOT evidence
that an audit-token API is required or that AX association metadata is absent.
"""
from __future__ import annotations
import os
import threading
import weakref
from .native_consumer import NativeCleanupUnknown, NativeDenied, Target

_LEASE_LOCK = threading.RLock()
_LEASES = weakref.WeakValueDictionary()


class AsideOrigin:
    def bind(self, operation_id, scope):
        raise NativeDenied("origin_binding_unavailable")

    def close(self):
        pass


class MacAXBackend:
    def __init__(self, origin, *, probe=None):
        self.origin = origin
        self.probe = probe
        self.binding = None
        self.snapshot = None
        self.target = None
        self.closed = False
        self.lease_key = None
        self.cleanup_evidence = None

    def acquire(self, operation_id, scope):
        self.binding = self.origin.bind(operation_id, scope)
        b = self.binding
        if (type(b) is not dict or b.get("operation_id") != operation_id
                or b.get("context_id") != scope.context_id
                or b.get("provenance") not in ("origin-bound-ax", "fixture-owned-child")
                or not all(type(b.get(k)) is str and b[k] for k in
                           ("executable", "code_identity", "window_id", "field_id", "button_id"))
                or type(b.get("pid")) is not int or b["pid"] <= 0):
            raise NativeDenied("origin_binding_unavailable")
        if self.probe is None:
            from .native_ax_bridge import AXProbe
            self.probe = AXProbe()
        row = self.probe.inspect(b)
        if not self._safe(row):
            raise NativeDenied("native_target_unverified")
        key = (row["pid"], row["process_birth"], row["session_id"], b["window_id"], b["field_id"])
        with _LEASE_LOCK:
            if key in _LEASES:
                raise NativeDenied("native_target_already_leased")
            _LEASES[key] = self
            self.lease_key = key
        self.snapshot = row
        self.target = Target(operation_id=operation_id, context_id=scope.context_id,
                             **{k: row[k] for k in ("pid", "process_birth", "executable", "code_identity", "uid", "session_id")},
                             window_id=b["window_id"], field_id=b["field_id"], provenance=b["provenance"])
        return self.target

    def _safe(self, row):
        b = self.binding
        return (type(row) is dict and self.origin.revalidate(b) is True
                and all(row.get(k) is True for k in ("trusted", "console_unlocked", "field_secure", "field_enabled", "value_settable"))
                and all(type(row.get(k)) is int and row[k] == 1 for k in ("windows", "secure_fields", "buttons"))
                and row.get("pid") == b["pid"] and row.get("uid") == os.getuid()
                and row.get("executable") == b["executable"] and row.get("code_identity") == b["code_identity"]
                and bool(row.get("process_birth")) and bool(row.get("session_id"))
                and len(row.get("refs", ())) == 3)

    def revalidate(self, target):
        if self.closed or target != self.target or self.snapshot is None:
            return False
        try:
            row = self.probe.inspect(self.binding)
            return (self._safe(row)
                    and all(row[k] == self.snapshot[k] for k in ("process_birth", "session_id"))
                    and all(self.probe.same(a, b) for a, b in zip(row["refs"], self.snapshot["refs"])))
        except Exception:
            return False

    def consume(self, target, value, *, deadline, clock, authorized=None):
        self.cleanup_evidence = None
        if (not self.revalidate(target)
                or (authorized is not None and authorized() is not True) or clock() >= deadline):
            return False
        field, button = self.snapshot["refs"][1:]
        owned = True
        press_acknowledged = False
        try:
            if self.probe.write(field, value) is not True:
                raise NativeCleanupUnknown("native_cleanup_unknown") from None
            owned = self.revalidate(target) is True
            if (not owned or (authorized is not None and authorized() is not True)
                    or clock() >= deadline):
                # Input was already written. An expired/revoked request must not
                # press; clearing an owned field is not a pre-input rejection.
                raise NativeCleanupUnknown("native_cleanup_unknown") from None
            if self.probe.press(button) is not True:
                raise NativeCleanupUnknown("native_cleanup_unknown") from None
            press_acknowledged = True
            return True
        except Exception:
            # Once write/press was attempted, a lost/error response cannot prove
            # no effect. Successful field clearing cannot undo an auth action.
            raise NativeCleanupUnknown("native_cleanup_unknown") from None
        finally:
            # Reused AX refs alone do not prove this request still owns the field.
            # Once ownership is lost/unknown, never clear it even if a later check recovers.
            if not owned:
                raise NativeCleanupUnknown("native_cleanup_unknown") from None
            if self.revalidate(target) is not True:
                if (press_acknowledged and clock() < deadline
                        and (authorized is None or authorized() is True)
                        and self.original_target_destroyed(target) is True
                        and clock() < deadline and (authorized is None or authorized() is True)):
                    # This is lifetime evidence, NOT a false clear acknowledgment
                    # or a claim of successful authentication.
                    self.cleanup_evidence = "original_target_destroyed"
                else:
                    raise NativeCleanupUnknown("native_cleanup_unknown") from None
            # Clear ONLY the original retained field (never a newly found/focused field).
            # No readback, length, screenshots or authentication-success assertion.
            if self.cleanup_evidence is None:
                try:
                    cleared = self.probe.write(field, "") is True  # type: ignore[union-attr]
                except Exception:
                    cleared = False
                if not cleared:
                    raise NativeCleanupUnknown("native_cleanup_unknown") from None

    def original_target_destroyed(self, target) -> bool:
        # Ordinary backends retain the original strict clear-required contract.
        return False

    def close(self):
        if self.closed:
            return
        self.closed = True
        with _LEASE_LOCK:
            if self.lease_key is not None and _LEASES.get(self.lease_key) is self:
                del _LEASES[self.lease_key]
        try:
            self.origin.close()
        finally:
            if self.probe is not None:
                self.probe.close()
            self.binding = self.snapshot = self.target = None
