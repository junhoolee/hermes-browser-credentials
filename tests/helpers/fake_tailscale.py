"""A fake ``tailscale`` CLI for tests: an executable script that records argv.

``status --json`` reports ``Self.DNSName``, like the real CLI, and ``Self.CapMap`` with the three Funnel
capabilities (``funnel_mode="no_caps"``: none). ``status_mode`` makes ``status --json`` misbehave: ``exit_1``,
``not_json``. ``funnel_mode="refuse"``: a ``funnel`` add fails the way the real CLI does without the node attribute.
``serve status --json`` prints the modelled configuration in the real CLI's shape (``{"TCP": ..., "Web":
{"<host>:<port>": {"Handlers": {path: {"Proxy": target}}}}, "AllowFunnel": {"<host>:<port>": true}}``, ``{}`` when
empty); ``serve_status_mode`` makes it misbehave: ``exit_1``, ``not_json``. A seeded ``"TCP": {port: {...}}`` (a
listener without a web path, such as ``{"TCPForward": "127.0.0.1:9"}``) is printed as it is.

The script also keeps a small model of the Serve configuration in ``state.json`` (handlers and ``AllowFunnel`` per
port), following Tailscale 1.102.3 (``cmd/tailscale/cli/serve_v2.go`` ``applyFunnel``, ``ipn/serve.go``
``RemoveWebHandler``): ``serve`` adding a path clears the port's Funnel flag, ``funnel`` adding a path sets it, and
removing a port's last path clears it.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_SCRIPT = """#!{python}
import fcntl, json, sys
argv = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(json.dumps(argv) + "\\n")
state_path = {state!r}
funnel_mode = {funnel_mode!r}
if argv[:2] == ["status", "--json"]:
    mode = {mode!r}
    if mode == "exit_1":
        sys.exit(1)
    if mode == "not_json":
        print("not json")
        sys.exit(0)
    caps = {{}} if funnel_mode == "no_caps" else {{
        "funnel": None, "https": None, "https://tailscale.com/cap/funnel-ports?ports=443,8443,10000": None}}
    print(json.dumps({{"Self": {{"DNSName": {dns!r} + ".", "CapMap": caps}}, "BackendState": "Running"}}))
elif argv[:3] == ["serve", "status", "--json"]:
    smode = {serve_status_mode!r}
    if smode == "exit_1":
        sys.exit(1)
    if smode == "not_json":
        print("not json")
        sys.exit(0)
    try:
        with open(state_path) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {{"Web": {{}}, "AllowFunnel": {{}}}}
    host = {dns!r}
    out = {{}}
    if st.get("Web") or st.get("TCP"):
        out["TCP"] = dict(st.get("TCP") or {{}})  # seeded non-HTTPS listeners (e.g. a TCP forward)
        out["TCP"].update({{p: {{"HTTPS": True}} for p in st.get("Web") or {{}}}})
        out["Web"] = {{host + ":" + p: {{"Handlers": {{path: {{"Proxy": t}} for path, t in h.items()}}}}
                      for p, h in st["Web"].items()}}
    if st.get("AllowFunnel"):
        out["AllowFunnel"] = {{host + ":" + p: v for p, v in st["AllowFunnel"].items()}}
    print(json.dumps(out, indent=2))
elif argv[:2] == ["serve", "status"]:
    print("No serve config")
elif argv and argv[0] in ("serve", "funnel") and "--set-path" in argv:
    if argv[0] == "funnel" and argv[-1] != "off" and funnel_mode == "refuse":
        sys.stderr.write('Funnel not available; "funnel" node attribute not set. '
                         'See https://tailscale.com/s/no-funnel.\\n')
        sys.exit(1)
    port = next(a.split("=", 1)[1] for a in argv if a.startswith("--https="))
    path = argv[argv.index("--set-path") + 1]
    with open(state_path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(state_path) as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = {{"Web": {{}}, "AllowFunnel": {{}}}}
        if argv[-1] == "off":
            handlers = st["Web"].get(port, {{}})
            handlers.pop(path, None)
            if handlers:
                st["Web"][port] = handlers
            else:
                st["Web"].pop(port, None)
                st["AllowFunnel"].pop(port, None)
        else:
            st["Web"].setdefault(port, {{}})[path] = argv[-1]
            if argv[0] == "funnel":
                st["AllowFunnel"][port] = True
            else:
                st["AllowFunnel"].pop(port, None)
        with open(state_path, "w") as f:
            json.dump(st, f)
sys.exit(0)
"""


class FakeTailscale:
    def __init__(self, folder: Path, dns_name: str, status_mode: str = "ok", funnel_mode: str = "ok",
                 serve_status_mode: str = "ok"):
        folder.mkdir(parents=True, exist_ok=True)
        self.dns_name = dns_name
        self.log = folder / "calls.jsonl"
        self.state = folder / "state.json"
        self.bin = folder / "tailscale"
        self.bin.write_text(_SCRIPT.format(python=sys.executable, log=str(self.log), dns=dns_name, mode=status_mode,
                                           state=str(self.state), funnel_mode=funnel_mode,
                                           serve_status_mode=serve_status_mode))
        os.chmod(self.bin, 0o755)

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]

    def off_calls(self, token: str) -> list[list[str]]:
        return [c for c in self.calls() if c and c[0] == "serve" and c[-1] == "off" and f"/{token}" in c]

    def add_calls(self, token: str) -> list[list[str]]:
        return [c for c in self.calls() if c and c[0] in ("serve", "funnel") and "--set-path" in c
                and c[-1] != "off" and f"/{token}" in c]

    def serve_config(self) -> dict:
        """The modelled ``{"Web": {port: {path: target}}, "AllowFunnel": {port: true}}``."""
        if not self.state.exists():
            return {"Web": {}, "AllowFunnel": {}}
        return json.loads(self.state.read_text())

    def seed(self, config: dict) -> None:
        self.state.write_text(json.dumps(config))
