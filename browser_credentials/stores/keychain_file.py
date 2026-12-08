"""One Mac keychain file per Hermes profile (docs/protocol.md 8.4).

The plugin's own keychain items (``listed: false``) live in ``~/Library/Keychains/hermes-<profile>.keychain-db``.
The file is made by the first save into it, with the profile name as its first password. Whether the password is
still that one is kept in ``<profile folder>/secure-input/keychain-state.json``
(``{"keychain_file", "password_state": "initial" | "changed", "updated_at"}``, 0600, folder 0700); no password is
ever written there.

Functions (``browser_credentials.stores.keychain`` and the keychain password requests call them):

- :func:`name_for`, :func:`path_for`, :func:`valid_profile`, :func:`lock_after`, :func:`read_state`
- :func:`status` -> ``{"exists", "password_state", "locked", "lock_after_seconds"}``
- :func:`ensure` -> ``{"ok", "error", "created", "opened", "exists", "password_state", "locked"}``: makes the file
  (``create=True``) and opens it with the first password while the state is ``initial``.
- :func:`unlock`, :func:`set_password`, :func:`lock` -> ``{"ok", "error"}``

None of them raises; a failure is one word in ``error``. Every one takes ``security_path`` and ``keychain_dir`` as
keyword arguments only (no environment variable or setting changes them), and the lock probe as ``lock_probe``
(tests). The one exception is the storage process' ``keychain_dir`` request field (docs/protocol.md 8.2; only tests
send it): while that process runs the request, :func:`sent_folder` makes :func:`path_for` without a ``keychain_dir``
use it, when :func:`usable_keychain_dir` accepts it (an existing folder under the temporary folder, never
``~/Library/Keychains``). A password reaches ``security`` only on the standard input of ``security -i``, on a line
of its own, in double quotes with ``\\`` and ``"`` escaped (measured: every character from 0x20 to 0x7E arrives as
it is); never in an argument or the environment.

Whether a file is locked is read with the Security framework (``SecKeychainOpen`` + ``SecKeychainGetStatus``
through ``ctypes``): every ``security`` command that tells a locked file from an open one (``show-keychain-info``,
``dump-keychain -a``, ``find-generic-password -w``) starts SecurityAgent, which can show a password dialog on the
Mac's screen (measured). That call takes a path and returns a status word; no value and no password pass it.

Standard library only.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import pwd
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

SECURITY_PATH = "/usr/bin/security"
CALL_TIMEOUT_S = 5.0
MAX_LINE_BYTES = 2400
MAX_PASSWORD_CHARS = 1024
FILE_PREFIX = "hermes-"
FILE_SUFFIX = ".keychain-db"
STATE_DIR = "secure-input"
STATE_FILE = "keychain-state.json"
INITIAL = "initial"
CHANGED = "changed"
LOCK_AFTER_DEFAULT_S = 300
LOCK_AFTER_MIN_S = 30
LOCK_AFTER_MAX_S = 86400
PROFILE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")  # profiles.PROFILE_NAME_RE, and "default"

_RC_WRONG_PASSWORD = 51
_RC_DUPLICATE = 48
_ERR_NO_SUCH_KEYCHAIN = -25294
_UNLOCKED_BIT = 0x1

LockProbe = Callable[[str], Optional[str]]


# ---- names ---------------------------------------------------------------------------------------

def valid_profile(profile) -> bool:
    return isinstance(profile, str) and (profile == "default" or PROFILE_NAME_RE.fullmatch(profile) is not None)


def name_for(profile: str) -> str:
    """``hermes-<profile>``: the file name without ``.keychain-db``."""
    return FILE_PREFIX + profile


def default_keychain_dir() -> Path:
    """``~/Library/Keychains`` of the user this process runs as (from the user database, not ``HOME``)."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Keychains"


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def usable_keychain_dir(value) -> Optional[str]:
    """A keychain folder one process sends another (docs/protocol.md 8.2, 8.4; only tests send one): the folder's
    resolved absolute path when ``value`` is an absolute path of an existing folder under the system temporary folder
    and is not ``~/Library/Keychains`` or a folder under it; else ``None``, which is the same as sending nothing (the
    child uses ``~/Library/Keychains``)."""
    try:
        if isinstance(value, Path):
            value = str(value)
        if not isinstance(value, str) or not value or not os.path.isabs(value) or not os.path.isdir(value):
            return None
        folder = os.path.realpath(value)
        if _inside(folder, os.path.realpath(default_keychain_dir())):
            return None
        temp_roots = {os.path.realpath(tempfile.gettempdir()), os.path.realpath("/tmp")}
        return folder if any(_inside(folder, root) for root in temp_roots) else None
    except Exception:  # noqa: BLE001 - anything odd is "no folder"
        return None


# The folder the storage process was sent for the request it is running (``sent_folder``); ``None``: none was sent.
_SENT_DIR: Optional[str] = None


@contextlib.contextmanager
def sent_folder(value):
    """While the storage process runs one request (docs/protocol.md 8.2): every call of this module and of the
    keychain store without a ``keychain_dir`` argument uses the request's ``keychain_dir`` instead of
    ``~/Library/Keychains``, when :func:`usable_keychain_dir` accepts it. An explicit ``keychain_dir`` still wins."""
    global _SENT_DIR
    before, _SENT_DIR = _SENT_DIR, usable_keychain_dir(value)
    try:
        yield _SENT_DIR
    finally:
        _SENT_DIR = before


def path_for(profile: str, *, keychain_dir=None) -> Path:
    if keychain_dir is None and _SENT_DIR is not None:
        keychain_dir = _SENT_DIR
    folder = Path(keychain_dir) if keychain_dir is not None else default_keychain_dir()
    return folder / (name_for(profile) + FILE_SUFFIX)


def lock_after(value) -> int:
    """The setting ``keychain_lock_after_seconds`` checked again (the plugin warns about a refused value): an integer,
    0 (never by time) or 30 to 86400; anything else is 300."""
    if isinstance(value, int) and not isinstance(value, bool):
        if value == 0 or LOCK_AFTER_MIN_S <= value <= LOCK_AFTER_MAX_S:
            return int(value)
    return LOCK_AFTER_DEFAULT_S


def password_ok(password) -> bool:
    """The keychain value rule (``validation.is_keychain_value``): 1 to 1,024 characters from 0x20 to 0x7E, no
    space first or last. No character of that range is refused (measured, docs/protocol.md 14)."""
    if not isinstance(password, str) or not 1 <= len(password) <= MAX_PASSWORD_CHARS:
        return False
    if any(not 0x20 <= ord(ch) <= 0x7E for ch in password):
        return False
    return password[0] != " " and password[-1] != " "


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---- state file ----------------------------------------------------------------------------------

def _state_path(home) -> Path:
    return Path(home) / STATE_DIR / STATE_FILE


def read_state(home, profile: str) -> Optional[str]:
    """``initial``, ``changed`` or ``None`` (no file, a broken one, or one about another keychain file)."""
    if home is None:
        return None
    try:
        data = json.loads(_state_path(home).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("keychain_file") != name_for(profile):
        return None
    state = data.get("password_state")
    return state if state in (INITIAL, CHANGED) else None


def write_state(home, profile: str, password_state: str) -> bool:
    """Write the state file (temp file, then ``os.replace``, as ``placements.py`` does)."""
    if home is None or password_state not in (INITIAL, CHANGED):
        return False
    path = _state_path(home)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        data = {"keychain_file": name_for(profile), "password_state": password_state,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(data).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


# ---- lock probe (Security framework, read only) -----------------------------------------------------

def framework_lock_state(path: str) -> Optional[str]:
    """``locked``, ``unlocked``, ``missing`` or ``None`` (the framework could not answer). Never shows a dialog."""
    try:
        sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        sec.SecKeychainOpen.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
        sec.SecKeychainOpen.restype = ctypes.c_int32
        sec.SecKeychainGetStatus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        sec.SecKeychainGetStatus.restype = ctypes.c_int32
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        ref = ctypes.c_void_p()
        if sec.SecKeychainOpen(os.fsencode(str(path)), ctypes.byref(ref)) != 0 or not ref.value:
            return None
        try:
            status = ctypes.c_uint32()
            err = sec.SecKeychainGetStatus(ref, ctypes.byref(status))
        finally:
            cf.CFRelease(ref)
    except Exception:  # noqa: BLE001 - not a Mac, or no framework: unknown
        return None
    if err == _ERR_NO_SUCH_KEYCHAIN:
        return "missing"
    if err != 0:
        return None
    return "unlocked" if status.value & _UNLOCKED_BIT else "locked"


# ---- security calls -------------------------------------------------------------------------------

def _run(security_path: str, argv: list, *, stdin: Optional[bytes] = None, capture: bool = False) -> dict:
    """Run ``security`` once (as ``keychain._run``): ``{"rc", "out", "err", "timeout"}``; SIGKILL past the limit."""
    proc = subprocess.Popen([security_path, *argv],
                            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                            stderr=subprocess.PIPE if capture else subprocess.DEVNULL, close_fds=True)
    try:
        out, err = proc.communicate(stdin, timeout=CALL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return {"rc": None, "out": b"", "err": b"", "timeout": True}
    return {"rc": proc.returncode, "out": out or b"", "err": err or b"", "timeout": False}


def _password_line(verb_and_options: str, path: Path) -> Optional[bytes]:
    line = f"{verb_and_options} {_q(str(path))}\n".encode("utf-8")
    return line if len(line) <= MAX_LINE_BYTES else None


def _apply_lock_after(security_path: str, path: Path, seconds: int) -> bool:
    """``set-keychain-settings -l -u -t N`` (lock on sleep and after N s unused) or ``-l`` alone for 0 (measured:
    ``-t 0`` locks the file at once and fails)."""
    seconds = lock_after(seconds)
    argv = (["set-keychain-settings", "-l", "-u", "-t", str(seconds), str(path)] if seconds
            else ["set-keychain-settings", "-l", str(path)])
    r = _run(security_path, argv)
    return not r["timeout"] and r["rc"] == 0


def _unlock_rc(security_path: str, path: Path, password: str) -> dict:
    line = _password_line(f"unlock-keychain -p {_q(password)}", path)
    if line is None:
        return {"rc": None, "timeout": False, "too_long": True}
    r = _run(security_path, ["-i"], stdin=line)
    line = b""
    return {"rc": r["rc"], "timeout": r["timeout"], "too_long": False}


def _state_after(password: str, profile: str) -> str:
    return INITIAL if password == profile else CHANGED


# ---- ensure ----------------------------------------------------------------------------------------

def ensure(profile, home, lock_after_seconds, *, create: bool = True, security_path: str = SECURITY_PATH,
           keychain_dir=None, lock_probe: LockProbe = framework_lock_state) -> dict:
    """Make the file when it is missing (``create``) and open it with the first password while the state is
    ``initial`` (or unknown). ``created``: this call made the file. ``opened``: this call unlocked it."""
    out = {"ok": False, "error": None, "created": False, "opened": False, "exists": None, "password_state": None,
           "locked": None}
    try:
        _ensure(out, profile, home, lock_after_seconds, create, security_path, keychain_dir, lock_probe)
    except Exception:  # noqa: BLE001
        out.update(ok=False, error="internal_error")
    if out["error"] is None:
        out["ok"] = True
    return out


def _ensure(out, profile, home, lock_after_seconds, create, security_path, keychain_dir, lock_probe) -> None:
    if not valid_profile(profile):
        out["error"] = "keychain_unavailable"
        return
    if home is None:
        out["error"] = "bad_home"
        return
    path = path_for(profile, keychain_dir=keychain_dir)
    if not path.is_file():
        out["exists"] = False
        if not create:
            return
        line = _password_line(f"create-keychain -p {_q(profile)}", path)
        if line is None:
            out["error"] = "keychain_create_failed"
            return
        r = _run(security_path, ["-i"], stdin=line)
        if r["timeout"]:
            out["error"] = "keychain_timeout"
            return
        if r["rc"] == 0:
            out.update(created=True, exists=True, locked=False, password_state=INITIAL)
            _apply_lock_after(security_path, path, lock_after_seconds)
            write_state(home, profile, INITIAL)
            return
        if r["rc"] != _RC_DUPLICATE:
            out["error"] = "keychain_create_failed"
            return
        # made in between by someone else: an existing file from here on
    out["exists"] = True
    state = read_state(home, profile)
    probe = lock_probe(str(path))
    if probe not in ("locked", "unlocked"):
        out["error"] = "keychain_unavailable"
        return
    locked = probe == "locked"
    out.update(password_state=state, locked=locked)
    if state == CHANGED:
        if locked:
            out["error"] = "keychain_locked"
        return
    if state == INITIAL and not locked:
        return
    # unknown (open or locked), or initial and locked: one unlock with the first password tells and opens
    r = _unlock_rc(security_path, path, profile)
    if r["timeout"]:
        out["error"] = "keychain_timeout"
        return
    if r["rc"] == 0:
        if state is None:
            write_state(home, profile, INITIAL)
        out.update(password_state=INITIAL, locked=False, opened=locked)
        if locked:
            _apply_lock_after(security_path, path, lock_after_seconds)
        return
    if r["rc"] == _RC_WRONG_PASSWORD:
        write_state(home, profile, CHANGED)  # changed outside the plugin, or never known
        out["password_state"] = CHANGED
        if not locked:
            # Was open: ask the lock state again (the probe, not a security call) so a file that the wrong try
            # locked is never read or written without its password (that would show a dialog).
            again = lock_probe(str(path))
            if again not in ("locked", "unlocked"):
                out.update(locked=None, error="keychain_unavailable")
                return
            locked = again == "locked"
            out["locked"] = locked
        if locked:
            out["error"] = "keychain_locked"
        return
    out["error"] = "keychain_unavailable"


# ---- status ----------------------------------------------------------------------------------------

_TIMEOUT_RE = re.compile(r"\btimeout=(\d+)s\b")


def status(profile, home, *, lock_after_seconds=None, security_path: str = SECURITY_PATH, keychain_dir=None,
           lock_probe: LockProbe = framework_lock_state) -> dict:
    """``{"exists", "password_state", "locked", "lock_after_seconds"}`` (``None``: not known). An unknown state is
    found as :func:`ensure` does (one unlock with the first password, which also opens the file). The lock setting is
    read with ``show-keychain-info`` only while the file is open (on a locked file it starts SecurityAgent)."""
    out = {"exists": False, "password_state": None, "locked": None, "lock_after_seconds": None}
    try:
        got = ensure(profile, home, lock_after_seconds if lock_after_seconds is not None else LOCK_AFTER_DEFAULT_S,
                     create=False, security_path=security_path, keychain_dir=keychain_dir, lock_probe=lock_probe)
        out.update(exists=got["exists"] is True, password_state=got["password_state"], locked=got["locked"])
        if out["exists"] and got["locked"] is False:
            out["lock_after_seconds"] = read_lock_after(path_for(profile, keychain_dir=keychain_dir),
                                                        security_path=security_path)
    except Exception:  # noqa: BLE001
        pass
    return out


def read_lock_after(path: Path, *, security_path: str = SECURITY_PATH) -> Optional[int]:
    """The auto-lock seconds the file really has (``show-keychain-info``): N, 0 (``no-timeout``) or ``None`` (not
    known). Call it on an open file only: on a locked one ``show-keychain-info`` starts SecurityAgent."""
    try:
        r = _run(security_path, ["show-keychain-info", str(path)], capture=True)
        if r["timeout"] or r["rc"] != 0:
            return None
        text = (r["out"] + r["err"]).decode("utf-8", "replace")
        m = _TIMEOUT_RE.search(text)
        return int(m.group(1)) if m else (0 if "no-timeout" in text else None)
    except Exception:  # noqa: BLE001
        return None


# ---- unlock, set_password, lock -------------------------------------------------------------------------

def _guard(profile, keychain_dir, *passwords) -> tuple[Optional[str], Optional[Path]]:
    if not valid_profile(profile):
        return "keychain_unavailable", None
    if not all(password_ok(p) for p in passwords):
        return "keychain_password_unsupported", None
    path = path_for(profile, keychain_dir=keychain_dir)
    if not path.is_file():
        return "keychain_missing", None
    return None, path


def unlock(profile, home, password, *, lock_after_seconds=None, security_path: str = SECURITY_PATH,
           keychain_dir=None, lock_probe: LockProbe = framework_lock_state) -> dict:
    """Open the file with ``password`` (also checks it on an open file: measured 0 or 51 either way). On success the
    state file says whether that password is the first one; the lock setting is applied when given."""
    try:
        error, path = _guard(profile, keychain_dir, password)
        if error:
            return {"ok": False, "error": error}
        r = _unlock_rc(security_path, path, password)
        if r["too_long"]:
            return {"ok": False, "error": "keychain_password_unsupported"}
        if r["timeout"]:
            return {"ok": False, "error": "keychain_timeout"}
        if r["rc"] == _RC_WRONG_PASSWORD:
            return {"ok": False, "error": "wrong_password"}
        if r["rc"] != 0:
            return {"ok": False, "error": "keychain_unavailable"}
        write_state(home, profile, _state_after(password, profile))
        if lock_after_seconds is not None:
            _apply_lock_after(security_path, path, lock_after_seconds)
        return {"ok": True, "error": None}
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "internal_error"}
    finally:
        password = None


def set_password(profile, home, old, new, *, lock_after_seconds=None, security_path: str = SECURITY_PATH,
                 keychain_dir=None, lock_probe: LockProbe = framework_lock_state) -> dict:
    """Change the file's password from ``old`` to ``new``, then open it with ``new`` (it stays open). The state file
    says ``initial`` when ``new`` is the profile name, else ``changed``."""
    try:
        error, path = _guard(profile, keychain_dir, old, new)
        if error:
            return {"ok": False, "error": error}
        line = _password_line(f"set-keychain-password -o {_q(old)} -p {_q(new)}", path)
        if line is None:
            return {"ok": False, "error": "keychain_password_unsupported"}
        r = _run(security_path, ["-i"], stdin=line)
        line = b""
        if r["timeout"]:
            return {"ok": False, "error": "keychain_timeout"}
        if r["rc"] == _RC_WRONG_PASSWORD:
            return {"ok": False, "error": "wrong_password"}
        if r["rc"] != 0:
            return {"ok": False, "error": "keychain_unavailable"}
        write_state(home, profile, _state_after(new, profile))
        opened = unlock(profile, home, new, lock_after_seconds=lock_after_seconds, security_path=security_path,
                        keychain_dir=keychain_dir, lock_probe=lock_probe)
        return {"ok": True, "error": None} if opened["ok"] else opened
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "internal_error"}
    finally:
        old = new = None


def lock(profile, *, security_path: str = SECURITY_PATH, keychain_dir=None) -> dict:
    """``security lock-keychain <file>``."""
    try:
        if not valid_profile(profile):
            return {"ok": False, "error": "keychain_unavailable"}
        path = path_for(profile, keychain_dir=keychain_dir)
        if not path.is_file():
            return {"ok": False, "error": "keychain_missing"}
        r = _run(security_path, ["lock-keychain", str(path)])
        if r["timeout"]:
            return {"ok": False, "error": "keychain_timeout"}
        return {"ok": r["rc"] == 0, "error": None if r["rc"] == 0 else "keychain_unavailable"}
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "internal_error"}
