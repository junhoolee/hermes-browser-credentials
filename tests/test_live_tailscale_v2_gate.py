"""scripts/live_tailscale_v2.py runs on a computer whose Serve already has other ports: it only needs port 443 free
and checks at the end that the other ports and their Funnel flags are as they were."""

from __future__ import annotations

import importlib.util

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "live_tailscale_v2.py"
HOST = "box.example-tailnet.ts.net"


def load():
    spec = importlib.util.spec_from_file_location("live_tailscale_v2", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


OTHER = {"TCP": {"8443": {"HTTPS": True}, "9443": {"HTTPS": True}},
         "Web": {f"{HOST}:8443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:5173"}}},
                 f"{HOST}:9443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8080"}}}},
         "AllowFunnel": {f"{HOST}:8443": True}}


def with_443(cfg: dict, funnel: bool = False) -> dict:
    out = {k: dict(v) for k, v in cfg.items()}
    out.setdefault("TCP", {})["443"] = {"HTTPS": True}
    out.setdefault("Web", {})[f"{HOST}:443"] = {"Handlers": {"/tok": {"Proxy": "http://127.0.0.1:9"}}}
    if funnel:
        out.setdefault("AllowFunnel", {})[f"{HOST}:443"] = True
    return out


def test_empty_config_leaves_443_free():
    assert load().port_443_in_use({}) is False


def test_other_ports_leave_443_free():
    assert load().port_443_in_use(OTHER) is False


def test_a_443_path_or_listener_is_in_use():
    mod = load()
    assert mod.port_443_in_use(with_443(OTHER)) is True
    assert mod.port_443_in_use({"TCP": {"443": {"HTTPS": True}}}) is True
    assert mod.port_443_in_use({"AllowFunnel": {f"{HOST}:443": True}}) is True


def test_other_ports_ignore_443_and_keep_the_rest():
    mod = load()
    assert mod.other_ports(with_443(OTHER, funnel=True)) == mod.other_ports(OTHER)
    changed = {k: dict(v) for k, v in OTHER.items()}
    changed["AllowFunnel"] = {}
    assert mod.other_ports(changed) != mod.other_ports(OTHER)
