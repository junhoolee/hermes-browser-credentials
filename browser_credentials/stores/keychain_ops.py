"""The work of ``keychain_password`` and ``keychain_unlock`` in the storage process (docs/protocol.md 8.6).

Three functions, each a few calls of the profile keychain file functions (:mod:`keychain_file`); none of them makes
its own ``security`` call, raises, or returns a password:

- :func:`inspect` -> ``{"exists", "password_state", "locked", "opened", "error"}``: ``keychain_file.ensure`` without
  making a file (it opens a locked file whose password is still the first one).
- :func:`change_password` -> ``{"ok", "error", "action", "password_state"}``: ``keychain_password``.
- :func:`unlock` -> the same shape: ``keychain_unlock``.

``request`` is read for ``profile``, ``home`` (the storage process' own ``HERMES_HOME``), ``lock_after_seconds`` and
the passwords (``new_password``, ``current_password``; ``password``), and ``expected``: what the open answer told
the page (``{"exists", "needs_current"}``). ``security_path``, ``keychain_dir`` and ``lock_probe`` are keyword
arguments only (tests), as in :mod:`keychain_file`.

Standard library only.
"""

from __future__ import annotations

from pathlib import Path

from . import keychain_file as kf

PASSWORD_CHANGED = "password_changed"
UNLOCKED = "unlocked"
STATE_CHANGED = "keychain_state_changed"


def _kw(security_path, keychain_dir, lock_probe) -> dict:
    return {"security_path": security_path, "keychain_dir": keychain_dir, "lock_probe": lock_probe}


def _done(error=None, action=None, state=None) -> dict:
    return {"ok": error is None, "error": error, "action": action if error is None else None,
            "password_state": state if error is None else None}


def _home(request):
    home = request.get("home")
    return Path(home) if isinstance(home, str) and home else None


def inspect(request: dict, *, security_path: str = kf.SECURITY_PATH, keychain_dir=None,
            lock_probe=kf.framework_lock_state) -> dict:
    """The profile's keychain file as ``ensure(create=False)`` leaves it. ``opened``: this call unlocked it.

    ``report_lock_after`` (the unlock tool, docs/protocol.md 11.5): on a file left open, the current lock setting is
    applied when the file was already open (``ensure`` applied it when this call opened it), then
    ``lock_after_seconds`` is the time the file really has (``show-keychain-info``; ``None``: not known or locked)."""
    lock = kf.lock_after(request.get("lock_after_seconds"))
    try:
        got = kf.ensure(request.get("profile"), _home(request), lock,
                        create=False, **_kw(security_path, keychain_dir, lock_probe))
    except Exception:  # noqa: BLE001 - ensure does not raise; this is belt and braces
        got = {"error": "internal_error"}
    out = {"exists": got.get("exists") is True, "password_state": got.get("password_state"),
           "locked": got.get("locked"), "opened": got.get("opened") is True, "error": got.get("error"),
           "lock_after_seconds": None}
    if request.get("report_lock_after") is True and out["exists"] and out["locked"] is False and out["error"] is None:
        try:
            path = kf.path_for(request.get("profile"), keychain_dir=keychain_dir)
            if not out["opened"]:
                kf._apply_lock_after(security_path, path, lock)
            out["lock_after_seconds"] = kf.read_lock_after(path, security_path=security_path)
        except Exception:  # noqa: BLE001
            out["lock_after_seconds"] = None
    return out


def _checked(request, *names):
    """``(error, profile, home)``: the profile, the folder and every password named are checked before any call."""
    profile, home = request.get("profile"), _home(request)
    if not kf.valid_profile(profile):
        return "keychain_unavailable", None, None
    if home is None or not home.is_dir():
        return "bad_home", None, None
    if not all(kf.password_ok(request.get(n)) for n in names):
        return "keychain_password_unsupported", None, None
    return None, profile, home


def change_password(request: dict, *, security_path: str = kf.SECURITY_PATH, keychain_dir=None,
                    lock_probe=kf.framework_lock_state) -> dict:
    """``keychain_password`` (docs/protocol.md 8.6): re-read the file's state; a state other than the open answer's
    (``expected``) changes nothing (``keychain_state_changed``). A missing file is made (first password), then its
    password changed. ``changed``: the current password is checked first (``unlock``, so ``set-keychain-password``
    only meets an open file). Success leaves the file open with the lock setting applied and the state file saying
    ``initial`` (the new password is the profile name) or ``changed``."""
    kw = _kw(security_path, keychain_dir, lock_probe)
    try:
        names = ("new_password",) + (("current_password",) if request.get("current_password") is not None else ())
        error, profile, home = _checked(request, *names)
        if error:
            return _done(error)
        new, current = request["new_password"], request.get("current_password")
        lock = kf.lock_after(request.get("lock_after_seconds"))
        exp = request.get("expected") if isinstance(request.get("expected"), dict) else {}
        exists, needs = exp.get("exists") is True, exp.get("needs_current") is True
        if kf.path_for(profile, keychain_dir=keychain_dir).is_file() != exists:
            return _done(STATE_CHANGED)
        if not exists:
            if current is not None:
                return _done(STATE_CHANGED)
            made = kf.ensure(profile, home, lock, create=True, **kw)
            if made["error"]:
                return _done(made["error"])
            if not made["created"]:  # someone made it in between
                return _done(STATE_CHANGED)
            old = profile
        else:
            state, opened = kf.read_state(home, profile), False
            if state is None:  # unknown: ensure tells (one unlock with the first password, which also opens it)
                got = kf.ensure(profile, home, lock, create=False, **kw)
                if got["error"] not in (None, "keychain_locked"):
                    return _done(got["error"])
                state, opened = got["password_state"], got["error"] is None
            if (state == kf.CHANGED) != needs or (current is not None) != needs:
                return _done(STATE_CHANGED)
            if needs:
                checked = kf.unlock(profile, home, current, **kw)
                if not checked["ok"]:
                    return _done(checked["error"])
                old = current
            else:
                if not opened:
                    got = kf.ensure(profile, home, lock, create=False, **kw)
                    if got["error"] == "keychain_locked":  # the first password was refused: changed outside
                        return _done(STATE_CHANGED)
                    if got["error"]:
                        return _done(got["error"])
                old = profile
        changed = kf.set_password(profile, home, old, new, lock_after_seconds=lock, **kw)
        if changed["ok"]:
            return _done(action=PASSWORD_CHANGED, state=kf.INITIAL if new == profile else kf.CHANGED)
        if changed["error"] == "wrong_password":
            if not needs:  # the first password stopped working between the two calls
                kf.write_state(home, profile, kf.CHANGED)
                return _done(STATE_CHANGED)
            return _done("wrong_password")
        # Did the change happen? Only the new password can tell (it also opens the file and writes the state).
        confirm = kf.unlock(profile, home, new, lock_after_seconds=lock, **kw)
        if confirm["ok"]:
            return _done(action=PASSWORD_CHANGED, state=kf.INITIAL if new == profile else kf.CHANGED)
        if confirm["error"] == "wrong_password" and changed["error"] != "keychain_timeout":
            return _done(changed["error"])  # the new password does not open it: nothing changed
        return _done("keychain_timeout")  # not known
    except Exception:  # noqa: BLE001
        return _done("internal_error")


def unlock(request: dict, *, security_path: str = kf.SECURITY_PATH, keychain_dir=None,
           lock_probe=kf.framework_lock_state) -> dict:
    """``keychain_unlock`` (docs/protocol.md 8.6): ``keychain_file.unlock`` with the user's password. It also checks
    the password of a file that is already open (measured: 0 or 51 either way)."""
    try:
        error, profile, home = _checked(request, "password")
        if error:
            return _done(error)
        password = request["password"]
        if not kf.path_for(profile, keychain_dir=keychain_dir).is_file():
            return _done("keychain_missing")
        got = kf.unlock(profile, home, password, lock_after_seconds=kf.lock_after(request.get("lock_after_seconds")),
                        **_kw(security_path, keychain_dir, lock_probe))
        if not got["ok"]:
            return _done(got["error"])
        done = _done(action=UNLOCKED, state=kf.INITIAL if password == profile else kf.CHANGED)
        done["lock_after_seconds"] = kf.read_lock_after(kf.path_for(profile, keychain_dir=keychain_dir),
                                                        security_path=security_path)
        return done
    except Exception:  # noqa: BLE001
        return _done("internal_error")
