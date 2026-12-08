"""Parent-side API (docs/protocol.md 6, 9).

    handle = start_request(spec, static_dir=None, serve=None, python=sys.executable)
    handle.url, handle.request_id
    outcome = handle.wait(timeout=None, heartbeat=None)   # Outcome(status, meta, code)
    handle.cancel()
    sweep_stale(hermes_root) -> int

One child server process per request. The launcher keeps an active-request record at
``<requester profile home>/secure-input/active/<request_id>.json`` (0600) and, however the child
ends, runs ``serve ... off`` for the token once more and deletes the record.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .audit import AuditLog
from .config import CANCEL_MARGIN_S, MAX_ACTIVE_REQUESTS, READY_TIMEOUT_S, kind_store_timeout_s
from .profiles import ProfileError, all_profile_homes, resolve_profile_home
from .serve import FunnelNotAllowed, ServeError, ServeManager, https_port_of, link_url
from .spec import RequestSpec, SpecError
from . import storage as _storage
from .storage import hermes_agent_dir
from .timeouts import (DEFAULT_STALE_AFTER_S, HTTPS_PORT_DEFAULT, Timeouts, record_stale_after, server_ttl,
                       stale_after_s)

log = logging.getLogger(__name__)

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"
STALE_AFTER_S = DEFAULT_STALE_AFTER_S  # a record without its own stale_after_s (written before it existed)
LEGACY_HTTPS_PORT = 443  # a record without its own https_port (written by 0.5.x)
HEARTBEAT_INTERVAL_S = 5.0
STDERR_KEEP = 64 * 1024

# Error codes of StartError (docs/protocol.md 7).
FUNNEL_NOT_ALLOWED = "funnel_not_allowed"
FUNNEL_MODE_CONFLICT = "funnel_mode_conflict"
FUNNEL_PORT_IN_USE = "funnel_port_in_use"
PORT_FUNNEL_ON = "port_funnel_on"
PORT_IN_USE = "port_in_use"
FUNNEL_LEFT_ON_LOG = ("browser-credentials: port %d still has Tailscale Funnel on after the last request (another Serve "
                      "path was added to it); that path is open to the internet")


class TooManyActive(RuntimeError):
    pass


class StartError(RuntimeError):
    """The request did not start. ``code``: ``funnel_not_allowed``, ``funnel_mode_conflict``,
    ``funnel_port_in_use``, ``port_funnel_on``, ``port_in_use`` or ``None``. ``port``: the request's Tailscale HTTPS
    port (the notes name it)."""

    def __init__(self, message: str, code: Optional[str] = None, port: Optional[int] = None):
        super().__init__(message)
        self.code = code
        self.port = port


@dataclass
class Outcome:
    status: str  # saved | delivered | expired | cancelled | failed
    meta: dict = field(default_factory=dict)
    code: Optional[str] = field(default=None, repr=False)  # otp_code only

    def __repr__(self) -> str:
        return f"Outcome(status={self.status!r}, meta={self.meta!r}, code={'<set>' if self.code else None})"


def _row_names(spec) -> Optional[tuple]:
    """The store names of a request's rows (``None``: no rows, the kind's own stores count)."""
    rows = getattr(spec, "stores", None)
    return tuple(r["store"] for r in rows) if isinstance(rows, list) and rows else None


def cancel_grace_s(kind: str, stores=None) -> float:
    """How long the parent waits after closing the child's stdin before SIGTERM (plan appendix A.1): the sum of
    ``STORE_TIMEOUT_S`` over the stores the kind can use, plus ``CANCEL_MARGIN_S`` (api_key 35, login 35, secret 25,
    otp_code 5, keychain_password and keychain_unlock 25 seconds: ``config.kind_store_timeout_s``), so a save in
    progress can finish and be reported. ``stores``: the request's rows (a login offering the Aside vault adds its
    120 seconds, docs/protocol.md 1.1)."""
    return float(kind_store_timeout_s(kind, stores) + CANCEL_MARGIN_S)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _write_private_json(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, json.dumps(data).encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _active_dirs(hermes_root) -> list[Path]:
    try:
        return [h / "secure-input" / "active" for h in all_profile_homes(hermes_root)]
    except ProfileError:
        return []


def _iter_active(hermes_root):
    for d in _active_dirs(hermes_root):
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                data = json.loads(p.read_text())
                if not isinstance(data, dict):
                    raise ValueError
            except (OSError, ValueError):
                data = None
            yield p, data


def sweep_stale(hermes_root, serve: Optional[ServeManager] = None) -> int:
    """Remove Serve paths and records of requests whose server process is gone (or far too old)."""
    serve = serve or ServeManager()
    removed = 0
    now = time.time()
    for path, data in _iter_active(hermes_root):
        if data is not None:
            alive = _pid_alive(data.get("pid"))
            # The record's own limit: it may come from another profile or other settings than the sweeper's.
            too_old = now - _created_at(data) > record_stale_after(data.get("stale_after_s"))
            if alive and not too_old:
                continue
            token = data.get("token")
            if isinstance(token, str):
                try:
                    serve.remove(token, record_https_port(data))
                except ServeError:
                    pass
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        removed += 1
    return removed


def _created_at(data: dict) -> float:
    try:
        return float(data.get("created_at") or 0)
    except (TypeError, ValueError):
        return 0.0


def count_active(hermes_root) -> int:
    return sum(1 for _p, d in _iter_active(hermes_root) if d is not None and _pid_alive(d.get("pid")))


def record_https_port(data: dict) -> int:
    """The Tailscale HTTPS port of an active-request record; a record without one was written by 0.5.x, which always
    used port 443."""
    return https_port_of(data.get("https_port"), LEGACY_HTTPS_PORT)


def active_funnel_modes(hermes_root, https_port: int) -> set:
    """``True``/``False`` for each live request's mode on ``https_port`` (a record without ``funnel`` is a Serve
    request). Funnel is on or off for a whole port, so only requests on the same port can clash."""
    return {d.get("funnel") is True for _p, d in _iter_active(hermes_root)
            if d is not None and _pid_alive(d.get("pid")) and record_https_port(d) == https_port}


def active_tokens(hermes_root, https_port: int) -> set:
    """The path tokens of live browser-credentials requests on ``https_port`` (every profile)."""
    return {d["token"] for _p, d in _iter_active(hermes_root)
            if d is not None and isinstance(d.get("token"), str) and _pid_alive(d.get("pid"))
            and record_https_port(d) == https_port}


def foreign_paths(cfg: dict, host: str, tokens: set, https_port: int) -> set:
    """Handler paths on ``<host>:<https_port>`` that are not ``/<token>`` of a live browser-credentials request."""
    ours = {f"/{t}" for t in tokens} | {f"/{t}/" for t in tokens}
    return {p for p in ServeManager.web_paths(cfg, host, https_port) if p not in ours}


class RequestHandle:
    def __init__(self, spec: RequestSpec, proc: subprocess.Popen, token: str, request_id: str, public_host: str,
                 active_file: Path, serve: ServeManager, open_s: float = server_ttl("open", None),
                 submit_s: float = server_ttl("submit", None), funnel: bool = False,
                 https_port: int = HTTPS_PORT_DEFAULT):
        self.spec = spec
        # The limits the server uses and the Serve mode: every sentence about this request is made from these,
        # never from the settings again (they may change while the request runs).
        self.open_s = int(open_s) if float(open_s).is_integer() else open_s
        self.submit_s = int(submit_s) if float(submit_s).is_integer() else submit_s
        self.funnel = funnel
        self.https_port = int(https_port)  # the Tailscale HTTPS port this request's path is on
        # True when this was the last live Funnel request and its port still had Funnel on after its path went
        # (someone added a Serve path to that port meanwhile): that path is on the internet.
        self.funnel_left_on = False
        self._host = public_host
        self._proc = proc
        self._token = token
        self.request_id = request_id
        self.url = link_url(public_host, self.https_port, token)
        self.port: Optional[int] = None
        self.pid = proc.pid
        self._active_file = active_file
        self._serve = serve
        self._audit = AuditLog(spec, token, request_id)
        self.events: list[dict] = []  # parsed stdout events, ``code`` removed
        # docs/protocol.md 11: the server's ``attempt_failed`` lines, in order (a failed submit, the request still
        # open). Only appended to; a waiter reads ``attempts[seen:]`` without the end being involved.
        self.attempts: list[dict] = []
        self._news = threading.Event()  # set for each attempt line and at the end: wakes wait() for its heartbeat
        self._stderr = bytearray()
        self._ready = threading.Event()
        self._finished = threading.Event()
        self._finalize_lock = threading.Lock()
        self._outcome: Optional[Outcome] = None
        self._done_seen = False
        self.returncode: Optional[int] = None
        threading.Thread(target=self._read_stderr, daemon=True).start()
        threading.Thread(target=self._read_stdout, daemon=True).start()

    def __repr__(self) -> str:
        return f"RequestHandle(request_id={self.request_id}, pid={self.pid})"

    @property
    def local_url(self) -> str:
        """Loopback address of this request's page (tests, diagnostics)."""
        return f"http://127.0.0.1:{self.port}/{self._token}/"

    @property
    def stderr_text(self) -> str:
        return self._stderr.decode("utf-8", "replace")

    # -- child I/O ----------------------------------------------------------------------
    def _read_stderr(self) -> None:
        for chunk in iter(lambda: self._proc.stderr.read1(4096) if self._proc.stderr else b"", b""):
            self._stderr += chunk
            if len(self._stderr) > STDERR_KEEP:
                del self._stderr[: len(self._stderr) - STDERR_KEEP]

    def _read_stdout(self) -> None:
        assert self._proc.stdout is not None
        for raw in self._proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            finally:
                raw = b""
            if not isinstance(ev, dict):
                continue
            code = ev.pop("code", None)
            self.events.append(ev)
            if ev.get("event") == "ready":
                self.port = int(ev["port"])
                self._update_active(port=self.port)
                self._ready.set()
            elif ev.get("event") == "attempt_failed":
                self.attempts.append(dict(ev))
                self._news.set()
            elif ev.get("event") == "done":
                self._done_seen = True
                status = str(ev.get("status") or "failed")
                self._outcome = Outcome(status=status, meta=dict(ev.get("meta") or {}),
                                        code=code if status == "delivered" else None)
            code = None
        self.returncode = self._proc.wait()
        self._finalize()

    def _update_active(self, **fields) -> None:
        try:
            data = json.loads(self._active_file.read_text())
            data.update(fields)
            _write_private_json(self._active_file, data)
        except (OSError, ValueError):
            pass

    def _finalize(self) -> None:
        with self._finalize_lock:
            if self._finished.is_set():
                return
            removed = False
            try:
                removed = self._serve.remove(self._token, self.https_port)
            except ServeError:
                pass
            try:
                self._active_file.unlink()
            except FileNotFoundError:
                pass
            if self._outcome is None:
                native = self.spec.kind == "macos_login_password"
                reason = "result_unknown" if native else "child_exited"
                extra = {"storage": {"type": "native_window"}, "native_status": "input_cleanup_unknown"} if native else {}
                self._outcome = Outcome(status="failed", meta={
                    "request_id": self.request_id, "kind": self.spec.kind, "label": self.spec.label,
                    "target_profile": self.spec.target_profile, "reason": reason,
                    "returncode": self.returncode, **extra})
                self._audit.write("failed", detail={"reason": reason, "returncode": self.returncode, **extra})
            self._audit.write("cleanup", detail={"by": "launcher", "serve_removed": removed})
            if self.funnel:
                self._check_funnel_left_on()
            log.info("browser-credentials request %s ended: %s", self.request_id, self._outcome.status)
            self._ready.set()
            self._finished.set()
            self._news.set()
            for s in (self._proc.stdin,):
                try:
                    if s:
                        s.close()
                except OSError:
                    pass

    def _check_funnel_left_on(self) -> None:
        """After the last live Funnel request on this port: read ``serve status --json`` once; the port still on
        Funnel means a Serve path was added there meanwhile. Logged and kept in :attr:`funnel_left_on`; never
        switched off here (that path is not this plugin's). A failed read is skipped."""
        try:
            if True in active_funnel_modes(self.spec.hermes_root, self.https_port):
                return
            if ServeManager.funnel_on(self._serve.serve_config(), self._host, self.https_port):
                self.funnel_left_on = True
                log.warning(FUNNEL_LEFT_ON_LOG, self.https_port)
        except Exception:  # health: allow BLE001 - only the report is skipped
            return

    # -- public API ------------------------------------------------------------------------
    @property
    def done(self) -> bool:
        return self._finished.is_set()

    def wait(self, timeout: Optional[float] = None, heartbeat: Optional[Callable[[], None]] = None) -> Outcome:
        """Block until the request ends. Raises ``TimeoutError`` if ``timeout`` passes first
        (the request keeps running; call again or ``cancel()``). ``heartbeat`` runs every ``HEARTBEAT_INTERVAL_S``
        and at once when an ``attempt_failed`` line comes in (docs/protocol.md 11), so a waiter can show it."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._finished.is_set():
            slice_s = HEARTBEAT_INTERVAL_S
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("browser-credentials request still open")
                slice_s = min(slice_s, remaining)
            # A line that came in before this call (or during the last heartbeat) left _news set: wake at once.
            self._news.wait(slice_s)
            if self._finished.is_set():
                break
            # Cleared just before the heartbeat reads handle.attempts: a line that comes in while the heartbeat runs
            # sets _news again, so the next wait returns at once instead of after a whole slice (7-7).
            self._news.clear()
            if heartbeat is not None:
                heartbeat()
        assert self._outcome is not None
        return self._outcome

    def cancel(self, grace: Optional[float] = None) -> Outcome:
        """Ask the child to stop (stdin EOF); escalate to SIGTERM/SIGKILL if it does not. ``grace`` ``None`` = the
        kind's wait after a cancel (:func:`cancel_grace_s`): a save in progress ends first and is reported."""
        if grace is None:
            grace = cancel_grace_s(self.spec.kind, _row_names(self.spec))
        if not self._finished.is_set():
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except OSError:
                pass
            if not self._finished.wait(grace):
                self._proc.terminate()
                if not self._finished.wait(3.0):
                    self._proc.kill()
                    self._finished.wait(5.0)
        if not self._finished.is_set():  # pragma: no cover - reader thread stuck
            self.returncode = self._proc.poll()
            self._finalize()
        assert self._outcome is not None
        return self._outcome


def start_request(spec: RequestSpec, *, static_dir=None, serve: Optional[ServeManager] = None,
                  python: str = sys.executable, timeouts: Optional[Timeouts] = None, funnel: bool = False,
                  keychain_lock_after_s: int = 300, https_port: int = HTTPS_PORT_DEFAULT,
                  _test_ttls: Optional[dict] = None, keychain_dir=None,
                  bitwarden_session: Optional[str] = None) -> RequestHandle:
    """``timeouts``: the request's limits (default 60 and 300 s). ``funnel``: add the path with Tailscale Funnel
    (the link opens on the internet). ``keychain_lock_after_s``: the setting ``keychain_lock_after_seconds``, read for
    this request (docs/protocol.md 1.4). ``https_port``: the setting ``https_port``, read for this request; the path
    is added, removed and checked on that port only (docs/protocol.md 7). ``_test_ttls`` (tests only) overrides the
    keys it has. ``keychain_dir`` (tests only, docs/protocol.md 8.2): the keychain folder the server's storage
    processes use instead of ``~/Library/Keychains`` (``storage.child_keychain_dir``); the plugin never passes it.
    ``bitwarden_session`` (contract 6-1): Hermes' Bitwarden session key for a login whose page offers the Bitwarden
    row; it goes in the server's config line on its standard input only, never in the active-request record."""
    if not isinstance(spec, RequestSpec):
        raise TypeError("spec must be a RequestSpec")
    static = Path(static_dir) if static_dir is not None else DEFAULT_STATIC_DIR
    if not (static / "index.html").is_file():
        raise StartError("static_dir has no index.html (build the UI first)")
    serve = serve or ServeManager()
    timeouts = timeouts or Timeouts()
    funnel = funnel is True
    https_port = https_port_of(https_port)
    ttls = {"open": timeouts.open_s, "submit": timeouts.submit_s}
    if _test_ttls:
        ttls.update({k: v for k, v in _test_ttls.items() if k in ttls})
    if spec.kind == "macos_login_password":
        remaining = spec.native_remaining_s()
        if remaining <= 0:
            raise SpecError("native_request", "capture expired")
        ttls = {k: min(server_ttl(k, v), remaining) for k, v in ttls.items()}
    root = spec.hermes_root
    requester_home = resolve_profile_home(spec.requester["profile"], root)
    resolve_profile_home(spec.target_profile, root)

    sweep_stale(root, serve=serve)
    if count_active(root) >= MAX_ACTIVE_REQUESTS:
        raise TooManyActive(f"at most {MAX_ACTIVE_REQUESTS} browser-credentials requests may be open at once")
    # Funnel is on or off for a whole port (docs/protocol.md 7): one mode at a time on the request's port.
    if active_funnel_modes(root, https_port) - {funnel}:
        raise StartError("a browser-credentials request in the other Serve mode is open", code=FUNNEL_MODE_CONFLICT,
                         port=https_port)

    try:
        host = serve.dns_name()
        if funnel:
            serve.check_funnel(https_port)
        # What already uses the port, read once before the path is added (a failed read starts nothing). Nothing
        # here changes the Serve configuration.
        serve_cfg = serve.serve_config()
        if ServeManager.tcp_not_https(serve_cfg, https_port):
            raise StartError(f"port {https_port} is used by a Tailscale Serve TCP listener", code=PORT_IN_USE,
                             port=https_port)
        if funnel:
            # Funnel opens the whole port: a Serve path there that no live request of this plugin made would go
            # on the internet with it (and keep the port public after the last request).
            if foreign_paths(serve_cfg, host, active_tokens(root, https_port), https_port):
                raise StartError(f"port {https_port} has a Tailscale Serve path this plugin did not make",
                                 code=FUNNEL_PORT_IN_USE, port=https_port)
        elif ServeManager.funnel_on(serve_cfg, host, https_port):
            # A serve add switches the port's Funnel off (Tailscale 1.102.3 serve_v2.go applyFunnel), cutting off
            # whatever someone else serves there on the internet. (Our own live Funnel requests on this port were
            # refused above as funnel_mode_conflict.)
            raise StartError(f"port {https_port} has Tailscale Funnel on that this plugin did not switch on",
                             code=PORT_FUNNEL_ON, port=https_port)
    except FunnelNotAllowed as exc:
        raise StartError(str(exc), code=FUNNEL_NOT_ALLOWED, port=https_port) from None
    except ServeError as exc:
        raise StartError(str(exc), port=https_port) from None

    token = new_token()
    request_id = spec.native_request_id() if spec.kind == "macos_login_password" else uuid.uuid4().hex
    private_config = spec.to_server_config(request_id)  # claim before starting any child
    active_file = requester_home / "secure-input" / "active" / f"{request_id}.json"

    folder = _storage.child_keychain_dir(keychain_dir)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # The server rebuilds the RequestSpec, whose env-name check imports hermes_cli.config: put Hermes'
    # source folder on its path (with -P the plugin folder alone does not reach it).
    agent_dir = hermes_agent_dir()
    env["PYTHONPATH"] = os.pathsep.join([str(PLUGIN_ROOT)] + ([str(agent_dir)] if agent_dir else [])
                                        + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen([python, "-P", "-m", "browser_credentials.server"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(PLUGIN_ROOT))
    try:
        _write_private_json(active_file, {"request_id": request_id, "token": token, "pid": proc.pid, "port": None,
                                          "created_at": time.time(), "stale_after_s": stale_after_s(timeouts),
                                          "funnel": funnel, "https_port": https_port})
    except OSError as exc:
        proc.kill()
        proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream:
                stream.close()
        raise StartError(f"could not write active record ({type(exc).__name__})") from None
    cfg = {**private_config, "token": token, "request_id": request_id, "static_dir": str(static.resolve()),
           "public_host": host, "tailscale_bin": serve.bin, "parent_pid": os.getpid(),
           "active_file": str(active_file), "python": python, "ttls": ttls, "funnel": funnel,
           "keychain_lock_after_s": keychain_lock_after_s, "https_port": https_port, "keychain_dir": folder}
    if bitwarden_session and spec.kind == "login" and spec.bitwarden is True:
        cfg["bitwarden_session"] = bitwarden_session
    bitwarden_session = None
    handle = RequestHandle(spec, proc, token, request_id, host, active_file, serve,
                           open_s=server_ttl("open", ttls["open"]), submit_s=server_ttl("submit", ttls["submit"]),
                           funnel=funnel, https_port=https_port)
    try:
        assert proc.stdin is not None
        proc.stdin.write((json.dumps(cfg) + "\n").encode("utf-8"))
        proc.stdin.flush()
    except (OSError, ValueError):
        pass
    cfg = private_config = {}
    if not handle._ready.wait(READY_TIMEOUT_S) or handle.port is None:
        outcome = handle.cancel(grace=1.0)
        reason = outcome.meta.get("reason") or outcome.status
        raise StartError(f"browser-credentials server did not start ({reason})",
                         code=FUNNEL_NOT_ALLOWED if reason == FUNNEL_NOT_ALLOWED else None, port=https_port)
    return handle
