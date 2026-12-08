"""Per-request link time limits and the ``use_funnel`` and ``https_port`` settings (docs/protocol.md 1.4, 2, 6, 7).

The plugin, the launcher and the server all use these functions, so each check exists once:

- :func:`parse_setting`, :func:`from_settings`, :func:`parse_use_funnel`: the plugin settings, read once per
  request. A refused value falls back to its default and logs one warning line (once per setting and shown value).
- :func:`server_ttl`: what the server accepts in its config's ``ttls`` (upper bound only; tests use 1-4 s).
- :func:`stale_after_s`, :func:`record_stale_after`: how old an active-request record may get before a sweep.
- :func:`duration_ko`: the Korean duration in every sentence about the limits (tests/fixtures/duration_ko_cases.json).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable

from .config import (OPEN_TTL_MAX_S, OPEN_TTL_MIN_S, OPEN_TTL_S, STALE_MARGIN_S, SUBMIT_TTL_MAX_S, SUBMIT_TTL_MIN_S,
                     SUBMIT_TTL_S)

log = logging.getLogger(__name__)

SETTING_OPEN = "open_timeout_seconds"
SETTING_SUBMIT = "submit_timeout_seconds"
SETTING_FUNNEL = "use_funnel"
# setting name -> (default, minimum, maximum)
RANGES = {SETTING_OPEN: (OPEN_TTL_S, OPEN_TTL_MIN_S, OPEN_TTL_MAX_S),
          SETTING_SUBMIT: (SUBMIT_TTL_S, SUBMIT_TTL_MIN_S, SUBMIT_TTL_MAX_S)}
SERVER_TTLS = {"open": (OPEN_TTL_S, OPEN_TTL_MAX_S), "submit": (SUBMIT_TTL_S, SUBMIT_TTL_MAX_S)}
DEFAULT_STALE_AFTER_S = OPEN_TTL_S + SUBMIT_TTL_S + STALE_MARGIN_S
MAX_STALE_AFTER_S = OPEN_TTL_MAX_S + SUBMIT_TTL_MAX_S + STALE_MARGIN_S

_warned: set = set()
_warned_lock = threading.Lock()


@dataclass(frozen=True)
class Timeouts:
    """The two limits of one request, in whole seconds."""
    open_s: int = OPEN_TTL_S
    submit_s: int = SUBMIT_TTL_S


def _shown(value: Any) -> str:
    """A refused value in a log line: a number as itself, anything else by its type name only (never its text)."""
    if isinstance(value, (bool, int, float)):
        return repr(value)
    return type(value).__name__


def _warn_once(key: tuple, message: str, *args: Any) -> None:
    with _warned_lock:
        if key in _warned:
            return
        _warned.add(key)
    log.warning(message, *args)


def _reset_warnings() -> None:
    """Tests only: forget which warnings were logged."""
    with _warned_lock:
        _warned.clear()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_setting(name: str, value: Any) -> int:
    """``open_timeout_seconds`` or ``submit_timeout_seconds``: an integer in its range, else the default (unset:
    the default without a warning)."""
    default, low, high = RANGES[name]
    if value is None:
        return default
    if _is_int(value) and low <= value <= high:
        return int(value)
    shown = _shown(value)
    _warn_once((name, shown), "browser-credentials: setting %s is not an integer from %d to %d (got %s); using %d",
               name, low, high, shown, default)
    return default


def from_settings(setting: Callable[[str, Any], Any]) -> Timeouts:
    """Both limits from ``setting(key, default)``; a refused setting does not touch the other one."""
    return Timeouts(open_s=parse_setting(SETTING_OPEN, setting(SETTING_OPEN, None)),
                    submit_s=parse_setting(SETTING_SUBMIT, setting(SETTING_SUBMIT, None)))


def parse_use_funnel(value: Any) -> bool:
    """``use_funnel``: on only for ``True``; unset and ``False`` are off; anything else is off with a warning."""
    if value is True:
        return True
    if value is None or value is False:
        return False
    shown = _shown(value)
    _warn_once((SETTING_FUNNEL, shown), "browser-credentials: setting %s is not true or false (got %s); using false",
               SETTING_FUNNEL, shown)
    return False


SETTING_HTTPS_PORT = "https_port"
HTTPS_PORT_DEFAULT = 10000  # Funnel can open 443, 8443 and 10000 only; 443 and 8443 are often taken


def parse_https_port(value: Any) -> int:
    """``https_port``: the Tailscale HTTPS port the link opens on, an integer from 1 to 65535; unset is 10000 without
    a warning; anything else (``True``, ``"8444"``, ``8444.0`` included) is 10000 with one warning line."""
    if value is None:
        return HTTPS_PORT_DEFAULT
    if _is_int(value) and 1 <= value <= 65535:
        return int(value)
    shown = _shown(value)
    _warn_once((SETTING_HTTPS_PORT, shown), "browser-credentials: setting %s is not an integer from 1 to 65535 (got %s); "
               "using %d", SETTING_HTTPS_PORT, shown, HTTPS_PORT_DEFAULT)
    return HTTPS_PORT_DEFAULT


SETTING_KEYCHAIN_LOCK_AFTER = "keychain_lock_after_seconds"
KEYCHAIN_LOCK_AFTER_DEFAULT_S = 300
KEYCHAIN_LOCK_AFTER_MIN_S = 30
KEYCHAIN_LOCK_AFTER_MAX_S = 86400


def parse_keychain_lock_after(value: Any) -> int:
    """``keychain_lock_after_seconds`` (docs/protocol.md 1.4): 0 (never by time) or an integer from 30 to 86400; unset
    is 300 without a warning; anything else (``True``, ``"300"``, ``90.0`` included) is 300 with one warning line."""
    if value is None:
        return KEYCHAIN_LOCK_AFTER_DEFAULT_S
    if _is_int(value) and (value == 0 or KEYCHAIN_LOCK_AFTER_MIN_S <= value <= KEYCHAIN_LOCK_AFTER_MAX_S):
        return int(value)
    shown = _shown(value)
    _warn_once((SETTING_KEYCHAIN_LOCK_AFTER, shown),
               "browser-credentials: setting %s is not 0 or an integer from %d to %d (got %s); using %d",
               SETTING_KEYCHAIN_LOCK_AFTER, KEYCHAIN_LOCK_AFTER_MIN_S, KEYCHAIN_LOCK_AFTER_MAX_S, shown,
               KEYCHAIN_LOCK_AFTER_DEFAULT_S)
    return KEYCHAIN_LOCK_AFTER_DEFAULT_S


SETTING_LOGIN_TIMEOUT = "login_timeout_seconds"
LOGIN_TIMEOUT_DEFAULT_S = 90  # well under Hermes' 420 s tool-call deadline
LOGIN_TIMEOUT_MIN_S = 20
LOGIN_TIMEOUT_MAX_S = 300


def parse_login_timeout(value: Any) -> int:
    """``login_timeout_seconds``: the whole ``browser_credentials_login`` call, an integer from 20 to 300; unset is 90 without a
    warning; anything else (``True``, ``"90"``, ``90.0`` included) is 90 with one warning line."""
    if value is None:
        return LOGIN_TIMEOUT_DEFAULT_S
    if _is_int(value) and LOGIN_TIMEOUT_MIN_S <= value <= LOGIN_TIMEOUT_MAX_S:
        return int(value)
    shown = _shown(value)
    _warn_once((SETTING_LOGIN_TIMEOUT, shown), "browser-credentials: setting %s is not an integer from %d to %d (got %s); "
               "using %d", SETTING_LOGIN_TIMEOUT, LOGIN_TIMEOUT_MIN_S, LOGIN_TIMEOUT_MAX_S, shown,
               LOGIN_TIMEOUT_DEFAULT_S)
    return LOGIN_TIMEOUT_DEFAULT_S


def server_ttl(key: str, value: Any) -> float:
    """The server's check of one ``ttls`` entry (``open``/``submit``): not a number (``bool`` included) or not above
    0 -> the default; above the maximum -> the maximum. No lower bound here: tests shorten windows to 1-4 s."""
    default, high = SERVER_TTLS[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        return float(default)
    return float(min(value, high))


def stale_after_s(t: Timeouts) -> int:
    """What a new request's active record carries as ``stale_after_s``."""
    return int(t.open_s + t.submit_s + STALE_MARGIN_S)


def record_stale_after(value: Any) -> float:
    """``stale_after_s`` read back from a record (any profile, any settings): missing or bad -> the default-limit
    value (480 s); above the largest possible request (4320 s) -> that."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        return float(DEFAULT_STALE_AFTER_S)
    return float(min(value, MAX_STALE_AFTER_S))


def duration_ko(seconds: int) -> str:
    """``59`` -> ``59초``, ``60`` -> ``60초``, ``90`` -> ``1분 30초``, ``120`` -> ``2분``, ``3600`` -> ``60분``.
    Up to 60 s in seconds, so the default open limit reads "60초" as it always did; no hour unit."""
    s = int(seconds)
    if s <= 60:
        return f"{s}초"
    if s % 60 == 0:
        return f"{s // 60}분"
    return f"{s // 60}분 {s % 60}초"
