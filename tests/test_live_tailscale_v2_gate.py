"""scripts/live_tailscale_v2.py runs on a computer whose Serve already has other ports: it only needs the plugin's
port (the setting ``https_port``, default 10000) free and checks at the end that the other ports and their Funnel
flags are as they were."""

from __future__ import annotations

import importlib.util

import pytest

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


def with_port(cfg: dict, port: int, funnel: bool = False) -> dict:
    out = {k: dict(v) for k, v in cfg.items()}
    out.setdefault("TCP", {})[str(port)] = {"HTTPS": True}
    out.setdefault("Web", {})[f"{HOST}:{port}"] = {"Handlers": {"/tok": {"Proxy": "http://127.0.0.1:9"}}}
    if funnel:
        out.setdefault("AllowFunnel", {})[f"{HOST}:{port}"] = True
    return out


def test_the_script_uses_the_plugins_default_port():
    assert load().PORT == 10000


def test_empty_config_leaves_the_port_free():
    assert load().port_in_use({}, 10000) is False


@pytest.mark.parametrize("port", [10000, 443])
def test_other_ports_leave_the_port_free(port):
    mod = load()
    assert mod.port_in_use(OTHER, port) is False
    assert mod.port_in_use(with_port(OTHER, 443 if port != 443 else 10000), port) is False


@pytest.mark.parametrize("port", [10000, 10001, 443])
def test_a_path_listener_or_funnel_flag_on_the_port_is_in_use(port):
    mod = load()
    assert mod.port_in_use(with_port(OTHER, port), port) is True
    assert mod.port_in_use({"TCP": {str(port): {"TCPForward": "127.0.0.1:9"}}}, port) is True
    assert mod.port_in_use({"AllowFunnel": {f"{HOST}:{port}": True}}, port) is True


def test_other_ports_ignore_the_port_and_keep_the_rest():
    mod = load()
    assert mod.other_ports(with_port(OTHER, 10000, funnel=True), 10000) == mod.other_ports(OTHER, 10000)
    assert mod.other_ports(with_port(OTHER, 443), 10000) != mod.other_ports(OTHER, 10000)  # 443 is someone's
    changed = {k: dict(v) for k, v in OTHER.items()}
    changed["AllowFunnel"] = {}
    assert mod.other_ports(changed, 10000) != mod.other_ports(OTHER, 10000)
