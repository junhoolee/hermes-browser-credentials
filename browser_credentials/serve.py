"""Tailscale Serve path management (docs/protocol.md 7).

Adds ``/<token>`` on the HTTPS listener of the request's port (the setting ``https_port``, default 10000) and
removes exactly that path again. Other Serve configuration is never touched. With the setting ``use_funnel`` the path
is added with ``tailscale funnel`` instead, which opens that whole port to the internet; the removal is the
same ``serve ... off``, and Tailscale clears the port's Funnel flag by itself when its last path
goes (1.102.3 ``ipn/serve.go`` ``RemoveWebHandler``), so nothing here ever switches Funnel off.
Measured on Tailscale 1.102.3: Serve strips the ``--set-path`` prefix before proxying, so the
proxy target carries the token path again (``http://127.0.0.1:<port>/<token>``) and the backend always receives ``/<token>/...``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from typing import Callable, Optional, Sequence

from . import compat
from .timeouts import HTTPS_PORT_DEFAULT

MACOS_APP_BIN = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class ServeError(RuntimeError):
    pass


class FunnelNotAllowed(ServeError):
    """``use_funnel`` is on but this device may not use Funnel on the request's port (the tailnet admin must grant
    it; Funnel can usually open only 443, 8443 and 10000)."""


# Tailscale's capability names (tailcfg.CapabilityHTTPS, NodeAttrFunnel, CapabilityFunnelPorts).
CAP_HTTPS = "https"
CAP_FUNNEL = "funnel"
CAP_FUNNEL_PORTS = "https://tailscale.com/cap/funnel-ports"
FUNNEL_REFUSED_TEXT = "Funnel not available"  # ipn/serve.go NodeCanFunnel


def _port_listed(port: int, spec: str) -> bool:
    """``443,8443`` or ``400-500`` (Tailscale's funnel-ports list) holds ``port``."""
    for part in spec.split(","):
        first, dash, last = part.strip().partition("-")
        try:
            if (int(first) <= port <= int(last)) if dash else int(first) == port:
                return True
        except ValueError:
            continue
    return False


def https_port_of(value, default: int = HTTPS_PORT_DEFAULT) -> int:
    """A port read back from a server config or an active-request record: an integer from 1 to 65535, else
    ``default`` (silently: the plugin checked the setting when it made the request)."""
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535:
        return value
    return default


def link_origin(host: str, https_port: int) -> str:
    """``https://<host>:<port>``; port 443, the default HTTPS port, is left out (browsers send it without one)."""
    port = int(https_port)
    return f"https://{host}" + ("" if port == 443 else f":{port}")


def link_url(host: str, https_port: int, token: str) -> str:
    """The input page's link, ``https://<host>:<port>/<token>/`` (the one function every link is made with)."""
    return f"{link_origin(host, https_port)}/{token}/"


def find_tailscale_bin() -> Optional[str]:
    env = compat.env_value("TAILSCALE_BIN")
    if env:
        return env
    if os.path.isfile(MACOS_APP_BIN) and os.access(MACOS_APP_BIN, os.X_OK):
        return MACOS_APP_BIN
    return shutil.which("tailscale")


def _default_runner(argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)


class ServeManager:
    def __init__(self, bin: Optional[str] = None, runner: Optional[Runner] = None):
        self.bin = bin or find_tailscale_bin()
        self._runner = runner or _default_runner

    def _run(self, *args: str) -> "subprocess.CompletedProcess[str]":
        if not self.bin:
            raise ServeError("tailscale CLI not found (set BROWSER_CREDENTIALS_TAILSCALE_BIN)")
        try:
            return self._runner([self.bin, *args])
        except (OSError, subprocess.SubprocessError) as exc:
            raise ServeError(f"tailscale CLI failed to run: {type(exc).__name__}") from None

    @staticmethod
    def _check_token(token: str) -> None:
        if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
            raise ServeError("invalid path token")

    def dns_name(self) -> str:
        proc = self._run("status", "--json")
        if proc.returncode != 0:
            raise ServeError("tailscale status failed")
        try:
            name = json.loads(proc.stdout)["Self"]["DNSName"]
        except (ValueError, KeyError, TypeError):
            raise ServeError("tailscale status has no Self.DNSName") from None
        name = str(name).rstrip(".")
        if not name:
            raise ServeError("tailscale DNS name is empty (MagicDNS off?)")
        return name

    def check_funnel(self, https_port: int = HTTPS_PORT_DEFAULT) -> None:
        """Raise :class:`FunnelNotAllowed` unless this device may open ``https_port`` with Funnel: ``Self.CapMap`` of
        ``status --json`` has ``https``, the ``funnel`` node attribute and a funnel-ports list with that port. Checked
        before any ``funnel`` command, because without them the CLI may wait for an admin's approval or exit 0
        having added nothing (Tailscale 1.102.3 ``cmd/tailscale/cli/serve_legacy.go`` ``enableFeatureInteractive``).
        """
        proc = self._run("status", "--json")
        if proc.returncode != 0:
            raise ServeError("tailscale status failed")
        try:
            caps = json.loads(proc.stdout)["Self"].get("CapMap") or {}
            if not isinstance(caps, dict):
                raise TypeError
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ServeError("tailscale status has no Self.CapMap") from None
        if CAP_HTTPS not in caps or CAP_FUNNEL not in caps:
            raise FunnelNotAllowed("this device has no funnel node attribute or HTTPS")
        ports = [str(k).partition("?ports=")[2] for k in caps if str(k).startswith(CAP_FUNNEL_PORTS + "?")]
        if not any(_port_listed(int(https_port), p) for p in ports):
            raise FunnelNotAllowed(f"port {int(https_port)} is not allowed for funnel on this device")

    def add(self, token: str, port: int, funnel: bool = False, https_port: int = HTTPS_PORT_DEFAULT) -> None:
        """Add ``/<token>`` on ``https_port``. ``funnel``: with ``tailscale funnel`` (that whole port opens to the
        internet), else with ``tailscale serve`` (the command this plugin always used)."""
        self._check_token(token)
        proc = self._run("funnel" if funnel else "serve", "--bg", f"--https={int(https_port)}", "--set-path",
                         f"/{token}", f"http://127.0.0.1:{int(port)}/{token}")
        if proc.returncode != 0:
            if funnel and FUNNEL_REFUSED_TEXT in ((proc.stderr or "") + (proc.stdout or "")):
                raise FunnelNotAllowed(f"tailscale funnel refused (exit {proc.returncode})")
            raise ServeError(f"tailscale {'funnel' if funnel else 'serve'} add failed (exit {proc.returncode})")

    def remove(self, token: str, https_port: int = HTTPS_PORT_DEFAULT) -> bool:
        """Remove ``/<token>`` from ``https_port`` (the port the request added it on)."""
        self._check_token(token)
        try:
            proc = self._run("serve", f"--https={int(https_port)}", "--set-path", f"/{token}", "off")
        except ServeError:
            return False
        return proc.returncode == 0

    def serve_config(self) -> dict:
        """``serve status --json`` (read only). The CLI prints ``{}`` when there is no Serve configuration (1.102.3
        ``client/local/serve.go`` ``GetServeConfig`` turns none into an empty ``ServeConfig``, whose fields are all
        ``omitempty``); ``null`` is read as empty too. Raises :class:`ServeError` on a failed or non-JSON answer."""
        proc = self._run("serve", "status", "--json")
        if proc.returncode != 0:
            raise ServeError("tailscale serve status failed")
        try:
            cfg = json.loads(proc.stdout or "")
        except ValueError:
            raise ServeError("tailscale serve status is not JSON") from None
        if cfg is None:
            return {}
        if not isinstance(cfg, dict):
            raise ServeError("tailscale serve status is not a JSON object")
        return cfg

    @staticmethod
    def web_paths(cfg: dict, host: str, port: int) -> set:
        """The handler paths of ``<host>:<port>`` in a :meth:`serve_config` answer."""
        web = cfg.get("Web") if isinstance(cfg, dict) else None
        if not isinstance(web, dict):
            return set()
        entry = web.get(f"{host}:{int(port)}")
        handlers = entry.get("Handlers") if isinstance(entry, dict) else None
        return set(handlers) if isinstance(handlers, dict) else set()

    @staticmethod
    def funnel_on(cfg: dict, host: str, port: int) -> bool:
        """``AllowFunnel["<host>:<port>"]`` of a :meth:`serve_config` answer is true."""
        allow = cfg.get("AllowFunnel") if isinstance(cfg, dict) else None
        return isinstance(allow, dict) and allow.get(f"{host}:{int(port)}") is True

    @staticmethod
    def tcp_not_https(cfg: dict, port: int) -> bool:
        """``TCP["<port>"]`` of a :meth:`serve_config` answer exists without ``HTTPS: true``: the port is a TCP
        forward or a plain HTTP listener, where no HTTPS path can be added."""
        tcp = cfg.get("TCP") if isinstance(cfg, dict) else None
        entry = tcp.get(str(int(port))) if isinstance(tcp, dict) else None
        return entry is not None and not (isinstance(entry, dict) and entry.get("HTTPS") is True)

    def status_text(self) -> str:
        proc = self._run("serve", "status")
        return (proc.stdout or "").strip()
