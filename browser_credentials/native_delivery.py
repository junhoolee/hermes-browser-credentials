"""Private existing-server-child consumer for a human-reviewed CoreAuth window.

Only a trusted capture path may supply the descriptor. JSON shape/digest checks
are not authentication of an agent/web-supplied target. No transport, credential
storage, crypto keys, screenshots, AXValue reads or automatic Vault-operation proof.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import math
import os
import re
import stat
import struct
import threading
import time
import zlib
from typing import cast

from .native_ax import MacAXBackend, _LEASE_LOCK, _LEASES
from .native_ax_bridge import AXProbe, WindowAbsent
from .native_consumer import NativeCleanupUnknown, NativeDenied, Target

PROVENANCE = "human_confirmed_window"
_KEYS = {"v", "provenance", "request_id", "requester", "app_name", "pid", "uid", "process_birth",
         "executable", "code_identity", "session_id", "window_id", "window_title", "preview_id",
         "preview_sha256", "preview_png_b64", "captured_at", "expires_at"}
_REQUESTER_KEYS = {"type", "profile", "platform", "session_key", "user_id"}
_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")


def _deny():
    raise NativeDenied("native_delivery_unavailable") from None


def _line(value, limit):
    return (type(value) is str and 0 < len(value) <= limit
            and all(ch.isprintable() for ch in value) and value == value.strip())


def _png(raw):
    # Capture producer must strip text/EXIF before digesting. Preserve exact
    # approved bytes; never rescreenshot after input or silently change a digest.
    if not 45 <= len(raw) <= 8 * 1024 * 1024 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        _deny()
    pos, kinds = 8, []
    while pos < len(raw):
        if pos + 12 > len(raw):
            _deny()
        size = struct.unpack_from(">I", raw, pos)[0]
        kind = raw[pos + 4:pos + 8]
        data = raw[pos + 8:pos + 8 + size]
        end = pos + 12 + size
        if (end > len(raw) or kind not in (b"IHDR", b"IDAT", b"IEND", b"PLTE", b"tRNS",
                                           b"sRGB", b"gAMA", b"cHRM", b"pHYs")
                or zlib.crc32(kind + data) != struct.unpack_from(">I", raw, end - 4)[0]):
            _deny()
        kinds.append(kind)
        if kind == b"IHDR":
            if len(kinds) != 1 or size != 13:
                _deny()
            width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", data)
            if (not 1 <= width <= 8192 or not 1 <= height <= 8192 or width * height > 32_000_000
                    or depth != 8 or color not in (0, 2, 3, 4, 6)
                    or compression != 0 or filtering != 0 or interlace != 0):
                _deny()
        if kind == b"IEND" and (size != 0 or end != len(raw)):
            _deny()
        pos = end
    if not kinds or kinds[0] != b"IHDR" or kinds[-1] != b"IEND" or b"IDAT" not in kinds:
        _deny()
    return raw


def _descriptor(descriptor, requester, request_id, clock):
    if type(descriptor) is not dict or set(descriptor) != _KEYS:
        _deny()
    d = dict(descriptor)
    r = d["requester"]
    if (type(requester) is not dict or type(r) is not dict
            or set(r) != _REQUESTER_KEYS or set(requester) != _REQUESTER_KEYS
            or any(not _line(r[k], 256) or type(requester[k]) is not str or r[k] != requester[k] for k in r)
            or r["type"] not in ("agent", "user") or not _TOKEN.fullmatch(r["profile"])
            or type(request_id) is not str or not _TOKEN.fullmatch(request_id)
            or type(d["request_id"]) is not str or d["request_id"] != request_id
            or type(d["v"]) is not int or d["v"] != 1 or d["provenance"] != PROVENANCE):
        _deny()
    for key in ("code_identity", "session_id", "preview_sha256"):
        if type(d[key]) is not str or not _HEX.fullmatch(d[key]):
            _deny()
    if (any(type(d[k]) is not int or not 0 < d[k] < 2**32 for k in ("pid", "window_id"))
            or type(d["uid"]) is not int or d["uid"] != os.getuid()
            or not _line(d["app_name"], 128) or d["app_name"] != d["window_title"]
            or type(d["process_birth"]) is not str or not re.fullmatch(r"[0-9]{1,20}:[0-9]{1,6}", d["process_birth"])
            or type(d["preview_id"]) is not str or not _TOKEN.fullmatch(d["preview_id"])
            or type(d["executable"]) is not str or not d["executable"].startswith("/System/Library/")
            or os.path.basename(d["executable"]) != "coreautha"
            or os.path.normpath(d["executable"]) != d["executable"]):
        _deny()
    now = clock()
    if (any(type(t) not in (int, float) or not math.isfinite(t)
            for t in (now, d["captured_at"], d["expires_at"]))
            or not d["captured_at"] <= now < d["expires_at"] <= d["captured_at"] + 120):
        _deny()
    encoded = d["preview_png_b64"]
    if type(encoded) is not str or len(encoded) > 12 * 1024 * 1024:
        _deny()
    raw = _png(base64.b64decode(encoded, validate=True))
    if hashlib.sha256(raw).hexdigest() != d["preview_sha256"]:
        _deny()
    d["requester"] = dict(r)
    return d, raw


def _lease_file(key):
    # Same inherited TMPDIR across existing server children. Nonsecret lease /
    # one-byte tombstone metadata only. Never unlink an active flock inode.
    root = os.environ.get("TMPDIR", "")
    if not os.path.isabs(root):
        _deny()
    parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    directory = fd = None
    try:
        name = f"secure-input-native-leases-{os.getuid()}"
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
        directory = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            _deny()
        name = hashlib.sha256(repr(key).encode("utf-8")).hexdigest()
        fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=directory)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            _deny()
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result, fd = fd, None
        return result
    finally:
        for handle in (fd, directory, parent):
            if handle is not None:
                os.close(handle)


class _CapturedOrigin:
    def close(self):
        pass


class _HumanBackend(MacAXBackend):
    """Reuse retained-handle consume/cleanup and shared in-process lease policy."""
    def __init__(self, origin):
        super().__init__(origin)
        self._window_fd = None
        self._window_absent = False

    def close(self):
        try:
            super().close()
        finally:
            fd, self._window_fd = self._window_fd, None
            self.binding = self.snapshot = self.target = None
            if fd is not None:
                os.close(fd)

    def acquire_capture(self, binding):
        self.binding = binding
        self.probe = AXProbe()
        row = self.probe.inspect_human_window(binding)
        if not self._safe(row):
            _deny()
        key = (row["pid"], row["process_birth"], row["session_id"], str(binding["window_id"]), "secure-field")
        with _LEASE_LOCK:
            if key in _LEASES:
                _deny()
            self._window_fd = _lease_file(("window",) + key)
            _LEASES[key] = self
            self.lease_key = key
        self.snapshot = row
        self.target = Target(operation_id=binding["request_id"], context_id=binding["requester"]["session_key"],
                             **{k: row[k] for k in ("pid", "uid", "process_birth", "executable", "code_identity", "session_id")},
                             window_id=str(binding["window_id"]), field_id="secure-field", provenance=PROVENANCE)

    def _safe(self, row):
        binding = cast(dict, self.binding)
        return (type(row) is dict
                and all(row.get(k) is True for k in ("trusted", "console_unlocked", "field_secure", "field_enabled", "value_settable"))
                and all(type(row.get(k)) is int and row[k] == 1 for k in ("windows", "secure_fields", "buttons"))
                and all(type(row.get(k)) is type(binding[k]) and row[k] == binding[k]
                        for k in ("pid", "uid", "process_birth", "executable", "code_identity", "session_id"))
                and len(row.get("refs", ())) == 3 and row.get("cancel_ref") is not None)

    def revalidate(self, target):
        self._window_absent = False
        if self.closed or self.snapshot is None or target != self.target:
            return False
        # Initial snapshot retains original refs. Release only each fresh scan's
        # temporary CF objects; never invalidate the original retained handles.
        mark = len(self.probe.refs)
        try:
            row = self.probe.inspect_human_window(self.binding)
            return (self._safe(row)
                    and all(self.probe.same(a, b) for a, b in zip(row["refs"], self.snapshot["refs"]))
                    and self.probe.same(row["cancel_ref"], self.snapshot["cancel_ref"]))
        except WindowAbsent:
            self._window_absent = True
            return False
        except Exception:
            return False
        finally:
            fresh = self.probe.refs[mark:]
            del self.probe.refs[mark:]
            for ref in reversed(fresh):
                self.probe.cf.CFRelease(ref)

    def original_target_destroyed(self, target):
        if (self.closed or not self._window_absent or self.snapshot is None
                or target != self.target):
            return False
        mark = len(self.probe.refs)
        try:
            return self.probe.original_window_destroyed(self.binding, self.snapshot) is True
        except Exception:
            return False
        finally:
            fresh = self.probe.refs[mark:]
            del self.probe.refs[mark:]
            for ref in reversed(fresh):
                self.probe.cf.CFRelease(ref)


class NativeDelivery:
    def __init__(self, descriptor, requester, request_id, clock):
        self._lock = threading.RLock()
        self._closed = False
        self._close_failed = False
        self._clock = clock
        self._backend = _HumanBackend(_CapturedOrigin())
        try:
            self._descriptor, self._png = _descriptor(descriptor, requester, request_id, clock)
            self._backend.acquire_capture(self._descriptor)
            # Burn this trusted requester/request capability once at preparation,
            # including cancel/failure. Only nonsecret one-byte tombstones live in
            # scratch; expiry rejects old descriptors even after scratch pruning.
            claim = _lease_file(("request", tuple(sorted(requester.items())), request_id))
            try:
                if os.fstat(claim).st_size != 0:
                    _deny()
                if os.write(claim, b"1") != 1:
                    _deny()
                os.fsync(claim)
            finally:
                os.close(claim)
        except Exception:
            self.close()
            _deny()

    def preflight(self):
        with self._lock:
            if self._closed:
                return False
            d = self._descriptor
            try:
                valid = (type(d) is dict and d["captured_at"] <= self._clock() < d["expires_at"]
                         and self._backend.revalidate(self._backend.target) is True)
            except Exception:
                valid = False
            if not valid:
                self.close()
            return valid is True

    def preview_metadata(self):
        with self._lock:
            if not self.preflight():
                _deny()
            d = cast(dict, self._descriptor)
            return dict(app_name=d["app_name"], preview_id=d["preview_id"],
                        preview_sha256=d["preview_sha256"], preview_path="api/native-preview")

    def preview_bytes(self):
        with self._lock:
            if not self.preflight():
                _deny()
            return self._png

    def consume(self, password, confirmation, *, deadline=None, authorized=None):
        # Plaintext remains in this existing server child. Never retain it in an
        # attribute/result/exception; Python strings cannot promise zeroization.
        with self._lock:
            status = "denied"
            attempted = False
            try:
                if not self.preflight():
                    return dict(status=status, provenance=PROVENANCE)
                d = cast(dict, self._descriptor)
                if (type(confirmation) is not dict
                        or set(confirmation) != {"preview_id", "preview_sha256", "human_confirmed"}
                        or confirmation["human_confirmed"] is not True
                        or any(type(confirmation[k]) is not str or confirmation[k] != d[k]
                               for k in ("preview_id", "preview_sha256"))):
                    return dict(status=status, provenance=PROVENANCE)
                if (type(password) is not str or not 0 < len(password) <= 1024 or "\x00" in password):
                    return dict(status=status, provenance=PROVENANCE)
                password.encode("utf-8", "strict")
                if deadline is None:
                    deadline = d["expires_at"]  # standalone private consumer control
                if type(deadline) not in (int, float) or not math.isfinite(deadline):
                    return dict(status=status, provenance=PROVENANCE)
                attempted = True
                if self._backend.consume(self._backend.target, password,
                                         deadline=min(deadline, d["expires_at"]), clock=self._clock,
                                         authorized=authorized) is True:
                    status = "input_delivered"
                    if self._backend.cleanup_evidence == "original_target_destroyed":
                        status = "input_delivered_target_destroyed"
            except NativeCleanupUnknown:
                status = "input_cleanup_unknown"
            except Exception:
                status = "denied"
            finally:
                password = confirmation = None
                self.close()
                if attempted and self._close_failed:
                    status = "input_cleanup_unknown"
            result: dict = dict(status=status, provenance=PROVENANCE)
            if status == "input_delivered_target_destroyed":
                result.update(write_acknowledged=True, press_acknowledged=True,
                              original_target_destroyed=True)
            return result

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._png = None
            self._descriptor = None
            try:
                self._backend.close()
            except Exception:
                # Never leak an OS release exception or retry uncertain handles.
                self._close_failed = True


def prepare_native_delivery(descriptor, *, requester, request_id, clock=time.monotonic):
    """INTERNAL only: trusted capture descriptor, existing request's requester/id."""
    return NativeDelivery(descriptor, requester, request_id, clock)
