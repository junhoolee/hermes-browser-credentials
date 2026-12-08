"""ctypes AX bridge. No keyboard/clipboard, subprocess secrets, or value reads."""
from __future__ import annotations
import ctypes as c
import sys
import os
import hashlib
import plistlib
import subprocess
from .native_consumer import NativeDenied

P = c.c_void_p
UTF8 = 0x08000100


class AttributeAbsent(NativeDenied):
    """Unsupported attribute or confirmed empty children/unset ID, never a query failure."""


class WindowAbsent(NativeDenied):
    """Successful exact-PID enumeration lacks the original; NOT destruction proof."""


class AXProbe:
    def __init__(self):
        if sys.platform != "darwin":
            raise RuntimeError("native_platform_unavailable")
        self.cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.cf.CFStringCreateWithCString.argtypes = [P, c.c_char_p, c.c_uint32]
        self.cf.CFStringCreateWithCString.restype = P
        self.cf.CFStringGetCString.argtypes = [P, c.c_char_p, c.c_long, c.c_uint32]
        self.cf.CFStringGetCString.restype = c.c_bool
        self.cf.CFGetTypeID.argtypes = [P]
        self.cf.CFGetTypeID.restype = c.c_ulong
        self.cf.CFStringGetTypeID.restype = c.c_ulong
        self.cf.CFRelease.argtypes = [P]
        self.refs = []

    def string(self, text):
        ref = self.cf.CFStringCreateWithCString(None, text.encode("utf-8", "strict"), UTF8)
        if not ref:
            raise RuntimeError("native_string_failed")
        self.refs.append(ref)
        return ref

    def text(self, ref):
        if not ref or self.cf.CFGetTypeID(ref) != self.cf.CFStringGetTypeID():
            return None
        buf = c.create_string_buffer(8192)
        if not self.cf.CFStringGetCString(ref, buf, len(buf), UTF8):
            return None
        return buf.value.decode("utf-8", "strict")

    def inspect(self, binding):
        # All enumeration is under exactly the authorized PID, never system-wide.
        row = self.process_identity(binding["pid"])
        sid = self.console()
        if not self.trusted() or sid is None:
            raise NativeDenied("native_permissions_or_console")
        app = self.app(binding["pid"])
        windows = self.array_attr(app, "AXWindows")
        if len(windows) != 1 or self.text_attr(windows[0], "AXIdentifier") != binding["window_id"]:
            raise NativeDenied("native_window_ambiguous")
        nodes = []
        def walk(node, depth=0):
            if depth > 12 or len(nodes) >= 256:
                raise NativeDenied("native_tree_ambiguous")
            nodes.append(node)
            for child in self.array_attr(node, "AXChildren"):
                walk(child, depth+1)
        walk(windows[0])
        fields = [n for n in nodes if self.text_attr(n, "AXSubrole") == "AXSecureTextField"]
        buttons = [n for n in nodes if self.text_attr(n, "AXIdentifier") == binding["button_id"]]
        if len(fields) != 1 or len(buttons) != 1:
            raise NativeDenied("native_field_ambiguous")
        field, button = fields[0], buttons[0]
        if (self.text_attr(field, "AXIdentifier") != binding["field_id"]
                or self.text_attr(field, "AXRole") != "AXTextField"
                or self.text_attr(button, "AXRole") != "AXButton"
                or any(self.element_pid(n) != binding["pid"] for n in (windows[0], field, button))
                or not self.enabled(button)):
            raise NativeDenied("native_field_unverified")
        row.update(session_id=sid, console_unlocked=True, trusted=True, windows=1,
                   secure_fields=1, buttons=1, field_secure=True, field_enabled=self.enabled(field),
                   value_settable=self.settable(field), refs=(windows[0], field, button))
        return row

    def window_number(self, window):
        """Captured WindowServer identity; never choose by focus/list position."""
        fn = self._ax()._AXUIElementGetWindow
        fn.argtypes = [P, c.POINTER(c.c_uint32)]
        fn.restype = c.c_int
        number = c.c_uint32()
        if fn(window, c.byref(number)) != 0 or not number.value:
            raise NativeDenied("native_window_identity_unavailable")
        return number.value

    @staticmethod
    def apple_renderer(pid):
        """Validate the running guest against Apple's anchor, not a display name."""
        cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        sec = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
        for name, args, result in (
                ("CFNumberCreate", [P, c.c_int, P], P),
                ("CFDictionaryCreate", [P, c.POINTER(P), c.POINTER(P), c.c_long, P, P], P),
                ("CFStringCreateWithCString", [P, c.c_char_p, c.c_uint32], P),
                ("CFRelease", [P], None)):
            fn = getattr(cf, name); fn.argtypes = args; fn.restype = result
        sec.SecCodeCopyGuestWithAttributes.argtypes = [P, P, c.c_uint32, c.POINTER(P)]
        sec.SecCodeCopyGuestWithAttributes.restype = c.c_int32
        sec.SecRequirementCreateWithString.argtypes = [P, c.c_uint32, c.POINTER(P)]
        sec.SecRequirementCreateWithString.restype = c.c_int32
        sec.SecCodeCheckValidity.argtypes = [P, c.c_uint32, P]
        sec.SecCodeCheckValidity.restype = c.c_int32
        number = attrs = text = None
        code, requirement = P(), P()
        try:
            number = cf.CFNumberCreate(None, 3, c.byref(c.c_int(pid)))
            keys = (P * 1)(P.in_dll(sec, "kSecGuestAttributePid"))
            values = (P * 1)(number)
            attrs = cf.CFDictionaryCreate(None, keys, values, 1, None, None)
            text = cf.CFStringCreateWithCString(None, b"anchor apple", UTF8)
            return bool(number and attrs and text
                        and sec.SecCodeCopyGuestWithAttributes(None, attrs, 0, c.byref(code)) == 0
                        and sec.SecRequirementCreateWithString(text, 0, c.byref(requirement)) == 0
                        and sec.SecCodeCheckValidity(code, 0, requirement) == 0)
        finally:
            for ref in (requirement.value, code.value, text, attrs, number):
                if ref:
                    cf.CFRelease(ref)

    def inspect_human_window(self, binding):
        """Identifier-less CoreAuth targeting, NOT automatic operation provenance."""
        row = self.process_identity(binding["pid"])
        sid = self.console()
        if not self.trusted() or sid is None or self.apple_renderer(binding["pid"]) is not True:
            raise NativeDenied("native_permissions_or_console")
        app = self.app(binding["pid"])
        matches = [w for w in self.array_attr(app, "AXWindows")
                   if self.window_number(w) == binding["window_id"]]
        if not matches:
            raise WindowAbsent("native_window_absent")
        if len(matches) != 1:
            raise NativeDenied("native_window_ambiguous")
        window = matches[0]
        if (self.text_attr(window, "AXRole") != "AXWindow"
                or self.text_attr(window, "AXTitle") != binding["window_title"]
                or not self.same(self.attr(window, "AXParent"), app)):
            raise NativeDenied("native_window_unverified")
        nodes = []
        def walk(node, depth=0):
            if (depth > 12 or len(nodes) >= 256 or any(self.same(node, n) for n in nodes)
                    or self.element_pid(node) != binding["pid"]):
                raise NativeDenied("native_tree_ambiguous")
            nodes.append(node)
            for child in self.array_attr(node, "AXChildren"):
                if not self.same(self.attr(child, "AXParent"), node):
                    raise NativeDenied("native_relation_unverified")
                walk(child, depth + 1)
        walk(window)
        fields = [n for n in nodes if self.text_attr(n, "AXRole") == "AXTextField"
                  and self.text_attr(n, "AXSubrole") == "AXSecureTextField"]
        button = self.attr(window, "AXDefaultButton")
        cancel = self.attr(window, "AXCancelButton")
        if (len(fields) != 1 or self.same(button, cancel)
                or any(sum(self.same(b, n) for n in nodes) != 1 for b in (button, cancel))):
            raise NativeDenied("native_field_ambiguous")
        field = fields[0]
        if (self.text_attr(field, "AXRole") != "AXTextField"
                or any(self.text_attr(b, "AXRole") != "AXButton" or not self.enabled(b)
                       for b in (button, cancel))
                or any(self.element_pid(n) != binding["pid"] for n in (app, window, field, button, cancel))
                or any(not self.same(self.attr(n, key), window) for n in (field, button, cancel)
                       for key in ("AXWindow", "AXTopLevelUIElement"))):
            raise NativeDenied("native_relation_unverified")
        row.update(session_id=sid, console_unlocked=True, trusted=True, windows=1,
                   secure_fields=1, buttons=1, field_secure=True, field_enabled=self.enabled(field),
                   value_settable=self.settable(field), refs=(window, field, button), cancel_ref=cancel)
        return row

    def original_window_destroyed(self, binding, snapshot):
        """Empty exact-PID lists + invalid original AX window, never value reads.

        Process/session/trust stay exact around observations. Replacement windows,
        query errors, unsupported attributes and PID exit are not destruction proof.
        """
        def identity_matches():
            row = self.process_identity(binding["pid"])
            return (all(type(row.get(k)) is type(binding[k]) and row[k] == binding[k]
                        for k in ("pid", "uid", "process_birth", "executable", "code_identity"))
                    and self.console() == binding["session_id"]
                    and self.trusted() is True and self.apple_renderer(binding["pid"]) is True)
        if not identity_matches():
            return False
        app = self.app(binding["pid"])
        if self.array_attr(app, "AXWindows") != []:
            return False
        # Only kAXErrorInvalidUIElement for the retained original is sufficient.
        out = P()
        rc = self._ax().AXUIElementCopyAttributeValue(
            snapshot["refs"][0], self.string("AXRole"), c.byref(out))
        try:
            invalid = type(rc) is int and rc == -25202 and not out.value
        finally:
            if out.value:
                self.cf.CFRelease(out.value)
        return (invalid and self.array_attr(app, "AXWindows") == [] and identity_matches())

    @staticmethod
    def console():
        proc = subprocess.run(["/usr/sbin/ioreg", "-n", "Root", "-d", "1", "-a"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=True)
        roots = plistlib.loads(proc.stdout)
        if type(roots) is dict:
            roots = [roots]
        if type(roots) is not list or any(type(root) is not dict for root in roots):
            return None
        users = []
        for root in roots:
            rows = root.get("IOConsoleUsers", [])
            if type(rows) is not list or any(type(row) is not dict for row in rows):
                return None
            users.extend(rows)
        sessions = [s for s in users if s.get("kCGSSessionOnConsoleKey") is True]
        if len(sessions) != 1:
            return None
        s = sessions[0]
        if (s.get("kCGSessionLoginDoneKey") is not True or s.get("CGSSessionScreenIsLocked") not in (None, False)
                or s.get("kCGSSessionUserIDKey") != os.getuid()):
            return None
        identity = {k: s.get(k) for k in ("kCGSSessionUserIDKey", "kCGSSessionAuditIDKey", "kCGSSessionIDKey")}
        # Local policy for these IOConsole identity keys: unsigned 32-bit,
        # excluding -1. This is not a claim that all SDK session keys share a type.
        # Never coerce booleans, floats, strings or containers into an identity.
        if (type(identity["kCGSSessionUserIDKey"]) is not int
                or any(type(v) is not int or not 0 <= v < 2**32 - 1
                       for v in identity.values() if v is not None)
                or (identity["kCGSSessionAuditIDKey"] is None and identity["kCGSSessionIDKey"] is None)):
            return None
        return hashlib.sha256(repr(identity).encode()).hexdigest()

    @staticmethod
    def process_identity(pid):
        # proc_bsdinfo gives UID and microsecond process birth, detecting PID reuse.
        class BSD(c.Structure):
            _fields_ = [(k, c.c_uint32) for k in ("flags", "status", "xstatus", "pid", "ppid", "uid", "gid", "ruid", "rgid", "svuid", "svgid", "rfu")]
            _fields_ += [("comm", c.c_char * 16), ("name", c.c_char * 32)]
            _fields_ += [(k, c.c_uint32) for k in ("nfiles", "pgid", "pjobc", "e_tdev", "e_tpgid", "nice")]
            _fields_ += [("startsec", c.c_uint64), ("startusec", c.c_uint64)]
        lib = c.CDLL("/usr/lib/libproc.dylib")
        lib.proc_pidpath.argtypes = [c.c_int, P, c.c_uint32]
        lib.proc_pidinfo.argtypes = [c.c_int, c.c_int, c.c_uint64, P, c.c_int]
        info = BSD()
        buf = c.create_string_buffer(4096)
        if (lib.proc_pidinfo(pid, 3, 0, c.byref(info), c.sizeof(info)) != c.sizeof(info)
                or lib.proc_pidpath(pid, buf, len(buf)) <= 0 or info.pid != pid):
            raise NativeDenied("native_process_unavailable")
        exe = buf.value.decode("utf-8", "strict")
        identity = AXProbe.running_code_identity(pid)
        after = BSD()
        if (lib.proc_pidinfo(pid, 3, 0, c.byref(after), c.sizeof(after)) != c.sizeof(after)
                or (after.pid, after.uid, after.startsec, after.startusec) != (info.pid, info.uid, info.startsec, info.startusec)):
            raise NativeDenied("native_process_replaced")
        return dict(pid=pid, uid=info.uid, process_birth=f"{info.startsec}:{info.startusec}",
                    executable=exe, code_identity=identity)

    @staticmethod
    def user_process_paths():
        """``{pid: executable path}`` of the current user's processes (libproc metadata only, no arguments or
        environment)."""
        lib = c.CDLL("/usr/lib/libproc.dylib")
        lib.proc_listpids.argtypes = [c.c_uint32, c.c_uint32, P, c.c_int]
        lib.proc_listpids.restype = c.c_int
        lib.proc_pidpath.argtypes = [c.c_int, P, c.c_uint32]
        size = lib.proc_listpids(4, os.getuid(), None, 0)  # PROC_UID_ONLY
        if size <= 0:
            raise NativeDenied("native_process_unavailable")
        pids = (c.c_int * (size // c.sizeof(c.c_int) + 64))()
        got = lib.proc_listpids(4, os.getuid(), pids, c.sizeof(pids))
        if got <= 0:
            raise NativeDenied("native_process_unavailable")
        out = {}
        buf = c.create_string_buffer(4096)
        for pid in pids[:got // c.sizeof(c.c_int)]:
            if pid > 0 and lib.proc_pidpath(pid, buf, len(buf)) > 0:
                out[pid] = buf.value.decode("utf-8", "replace")
        return out

    def running_name(self, pid):
        """The name the system shows for the running app ``pid`` now (``NSRunningApplication.localizedName``, in
        the user's language), or ``None``."""
        objc = c.CDLL("/usr/lib/libobjc.A.dylib")
        c.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.argtypes = [c.c_char_p]
        objc.objc_getClass.restype = P
        objc.sel_registerName.argtypes = [c.c_char_p]
        objc.sel_registerName.restype = P
        objc.objc_autoreleasePoolPush.restype = P
        objc.objc_autoreleasePoolPop.argtypes = [P]
        send = c.cast(objc.objc_msgSend, P).value
        by_pid = c.CFUNCTYPE(P, P, P, c.c_int)(send)
        plain = c.CFUNCTYPE(P, P, P)(send)
        pool = objc.objc_autoreleasePoolPush()
        try:
            cls = objc.objc_getClass(b"NSRunningApplication")
            app = by_pid(cls, objc.sel_registerName(b"runningApplicationWithProcessIdentifier:"), int(pid)) if cls else None
            name = plain(app, objc.sel_registerName(b"localizedName")) if app else None
            return self.text(name) if name else None  # an NSString is a CFString
        finally:
            objc.objc_autoreleasePoolPop(pool)

    @staticmethod
    def running_code_identity(pid):
        # macOS Security.framework dynamic guest: validate the *running* code.
        cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        sec = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
        signatures = {"CFNumberCreate": ([P, c.c_int, P], P),
                      "CFDictionaryCreate": ([P, c.POINTER(P), c.POINTER(P), c.c_long, P, P], P),
                      "CFDictionaryGetValue": ([P, P], P), "CFDataGetLength": ([P], c.c_long),
                      "CFDataGetBytePtr": ([P], P), "CFRelease": ([P], None)}
        for name, (args, result) in signatures.items():
            fn=getattr(cf,name);fn.argtypes=args;fn.restype=result
        sec.SecCodeCopyGuestWithAttributes.argtypes=[P,P,c.c_uint32,c.POINTER(P)]
        sec.SecCodeCopyGuestWithAttributes.restype=c.c_int32
        sec.SecCodeCheckValidity.argtypes=[P,c.c_uint32,P];sec.SecCodeCheckValidity.restype=c.c_int32
        sec.SecCodeCopySigningInformation.argtypes=[P,c.c_uint32,c.POINTER(P)]
        sec.SecCodeCopySigningInformation.restype=c.c_int32
        number=attributes=None;code=P();info=P()
        try:
            number=cf.CFNumberCreate(None,3,c.byref(c.c_int(pid)))  # kCFNumberSInt32Type
            keys=(P*1)(P.in_dll(sec,"kSecGuestAttributePid"))
            values=(P*1)(number)
            attributes=cf.CFDictionaryCreate(None,keys,values,1,None,None)
            if (not attributes or sec.SecCodeCopyGuestWithAttributes(None,attributes,0,c.byref(code)) != 0
                    or sec.SecCodeCheckValidity(code,0,None) != 0
                    or sec.SecCodeCopySigningInformation(code,0,c.byref(info)) != 0):
                raise NativeDenied("native_code_identity_unavailable")
            unique=cf.CFDictionaryGetValue(info,P.in_dll(sec,"kSecCodeInfoUnique"))
            length=cf.CFDataGetLength(unique) if unique else 0
            if not 16 <= length <= 64:
                raise NativeDenied("native_code_identity_unavailable")
            return hashlib.sha256(c.string_at(cf.CFDataGetBytePtr(unique),length)).hexdigest()
        finally:
            for ref in (info.value, code.value, attributes, number):
                if ref:
                    cf.CFRelease(ref)

    def _ax(self):
        if hasattr(self, "ax"):
            return self.ax
        ax = c.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        signatures = {"AXUIElementCreateApplication": ([c.c_int], P),
                      "AXUIElementCopyAttributeValue": ([P, P, c.POINTER(P)], c.c_int),
                      "AXUIElementGetPid": ([P, c.POINTER(c.c_int)], c.c_int),
                      "AXUIElementIsAttributeSettable": ([P, P, c.POINTER(c.c_bool)], c.c_int),
                      "AXUIElementSetAttributeValue": ([P, P, P], c.c_int),
                      "AXUIElementPerformAction": ([P, P], c.c_int),
                      "AXUIElementSetMessagingTimeout": ([P, c.c_float], c.c_int),
                      "AXIsProcessTrusted": ([], c.c_bool)}
        for name, (args, result) in signatures.items():
            fn = getattr(ax, name); fn.argtypes = args; fn.restype = result
        self.cf.CFArrayGetTypeID.restype = c.c_ulong
        self.cf.CFArrayGetCount.argtypes = [P]; self.cf.CFArrayGetCount.restype = c.c_long
        self.cf.CFArrayGetValueAtIndex.argtypes = [P, c.c_long]; self.cf.CFArrayGetValueAtIndex.restype = P
        self.cf.CFBooleanGetValue.argtypes = [P]; self.cf.CFBooleanGetValue.restype = c.c_bool
        self.cf.CFBooleanGetTypeID.restype = c.c_ulong
        self.cf.CFEqual.argtypes = [P, P]; self.cf.CFEqual.restype = c.c_bool
        self.ax = ax
        return ax

    def trusted(self):
        return bool(self._ax().AXIsProcessTrusted())  # never request/grant permissions

    def app(self, pid):
        ref = self._ax().AXUIElementCreateApplication(pid)
        if not ref:
            raise NativeDenied("native_process_unavailable")
        self.refs.append(ref)
        self.ax.AXUIElementSetMessagingTimeout(ref, 0.5)
        return ref

    def attr(self, el, key):
        if key == "AXValue":
            raise NativeDenied("native_value_read_forbidden")
        out = P()
        rc = self._ax().AXUIElementCopyAttributeValue(el, self.string(key), c.byref(out))
        # AppKit can explicitly report no children or an unset identifier.
        # Required target identifiers still fail exact matching in inspect().
        if rc == -25205 or (key in ("AXChildren", "AXIdentifier") and rc == -25212):
            raise AttributeAbsent("native_attribute_absent")
        if rc != 0 or not out.value:
            raise NativeDenied("native_attribute_unavailable")
        self.refs.append(out.value)
        return out.value

    def text_attr(self, el, key):
        try:
            return self.text(self.attr(el, key))
        except AttributeAbsent:
            return None

    def array_attr(self, el, key):
        try:
            ref = self.attr(el, key)
        except AttributeAbsent:
            # Missing children means leaf; unavailable window list is not absence.
            if key == "AXChildren":
                return []
            raise
        if self.cf.CFGetTypeID(ref) != self.cf.CFArrayGetTypeID():
            raise NativeDenied("native_attribute_malformed")
        count = self.cf.CFArrayGetCount(ref)
        if count > 256:
            raise NativeDenied("native_tree_ambiguous")
        return [self.cf.CFArrayGetValueAtIndex(ref, n) for n in range(count)]

    def enabled(self, el):
        ref = self.attr(el, "AXEnabled")
        return self.cf.CFGetTypeID(ref) == self.cf.CFBooleanGetTypeID() and bool(self.cf.CFBooleanGetValue(ref))

    def element_pid(self, el):
        pid = c.c_int()
        if self._ax().AXUIElementGetPid(el, c.byref(pid)) != 0:
            raise NativeDenied("native_process_unavailable")
        return pid.value

    def settable(self, el):
        flag = c.c_bool()
        return self._ax().AXUIElementIsAttributeSettable(el, self.string("AXValue"), c.byref(flag)) == 0 and flag.value

    def same(self, a, b):
        self._ax()
        return bool(self.cf.CFEqual(a, b))

    def names(self, element):
        """Supported names only, never attribute contents or parameterized reads.

        A failed query is explicitly unknown (rc), NOT proof an attribute/action
        is absent. Calling this on an app root does not inventory its windows.
        """
        ax = self._ax()
        result = {}
        for kind, api in (("attributes", "AXUIElementCopyAttributeNames"),
                          ("actions", "AXUIElementCopyActionNames"),
                          ("parameterized_attributes", "AXUIElementCopyParameterizedAttributeNames")):
            fn = getattr(ax, api)
            fn.argtypes = [P, c.POINTER(P)]
            fn.restype = c.c_int
            out = P()
            rc = fn(element, c.byref(out))
            names = []
            try:
                if rc == 0 and out.value:
                    if self.cf.CFGetTypeID(out) != self.cf.CFArrayGetTypeID():
                        raise NativeDenied("native_names_malformed")
                    count = self.cf.CFArrayGetCount(out)
                    if not 0 <= count <= 512:
                        raise NativeDenied("native_names_malformed")
                    for n in range(count):
                        text = self.text(self.cf.CFArrayGetValueAtIndex(out, n))
                        if text is None:
                            raise NativeDenied("native_names_malformed")
                        names.append(text)
                result[kind] = {"rc": int(rc), "names": sorted(set(names))}
            finally:
                if out.value:
                    self.cf.CFRelease(out)
        return result

    def write(self, field, value):
        # CF values holding a credential are not retained with discovery refs.
        key = val = None
        try:
            key = self.cf.CFStringCreateWithCString(None, b"AXValue", UTF8)
            val = self.cf.CFStringCreateWithCString(None, value.encode("utf-8", "strict"), UTF8)
            return bool(key and val and self._ax().AXUIElementSetAttributeValue(field, key, val) == 0)
        finally:
            if val:
                self.cf.CFRelease(val)
            if key:
                self.cf.CFRelease(key)

    def press(self, button):
        action = self.cf.CFStringCreateWithCString(None, b"AXPress", UTF8)
        try:
            return bool(action and self._ax().AXUIElementPerformAction(button, action) == 0)
        finally:
            if action:
                self.cf.CFRelease(action)

    def close(self):
        for ref in reversed(self.refs):
            self.cf.CFRelease(ref)
        self.refs.clear()
