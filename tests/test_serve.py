import json
import subprocess

import pytest

from browser_credentials import serve as serve_mod
from browser_credentials.serve import FunnelNotAllowed, ServeError, ServeManager, find_tailscale_bin


FUNNEL_CAPS = {"funnel": None, "https": None, "https://tailscale.com/cap/funnel-ports?ports=443,8443,10000": None}


class FakeRunner:
    def __init__(self, dns="box.tailnet.ts.net.", rc=0, caps=None, funnel_rc=None, funnel_err=""):
        self.calls = []
        self.dns, self.rc = dns, rc
        self.caps = FUNNEL_CAPS if caps is None else caps
        self.funnel_rc, self.funnel_err = funnel_rc, funnel_err

    def __call__(self, argv):
        self.calls.append(argv[1:])
        if argv[1:3] == ["status", "--json"]:
            out = json.dumps({"Self": {"DNSName": self.dns, "CapMap": self.caps}})
        else:
            out = ""
        if argv[1] == "funnel" and self.funnel_rc is not None:
            return subprocess.CompletedProcess(argv, self.funnel_rc, "", self.funnel_err)
        return subprocess.CompletedProcess(argv, self.rc, out, "")


def test_bin_lookup_order(tmp_path, monkeypatch):
    env_bin = tmp_path / "ts-env"
    env_bin.write_text("")
    env_bin.chmod(0o755)
    monkeypatch.setenv("BROWSER_CREDENTIALS_TAILSCALE_BIN", str(env_bin))
    assert find_tailscale_bin() == str(env_bin)

    monkeypatch.delenv("BROWSER_CREDENTIALS_TAILSCALE_BIN")
    app = tmp_path / "Tailscale"
    app.write_text("")
    app.chmod(0o755)
    monkeypatch.setattr(serve_mod, "MACOS_APP_BIN", str(app))
    assert find_tailscale_bin() == str(app)

    monkeypatch.setattr(serve_mod, "MACOS_APP_BIN", str(tmp_path / "missing"))
    path_dir = tmp_path / "bin"
    path_dir.mkdir()
    (path_dir / "tailscale").write_text("")
    (path_dir / "tailscale").chmod(0o755)
    monkeypatch.setenv("PATH", str(path_dir))
    assert find_tailscale_bin() == str(path_dir / "tailscale")

    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert find_tailscale_bin() is None


def test_dns_name_from_status_json():
    r = FakeRunner(dns="box.tailnet.ts.net.")
    assert ServeManager(bin="/x/tailscale", runner=r).dns_name() == "box.tailnet.ts.net"
    assert r.calls == [["status", "--json"]]


def test_add_and_remove_commands():
    r = FakeRunner()
    sm = ServeManager(bin="/x/tailscale", runner=r)
    sm.add("TOKEN123", 4567)
    sm.remove("TOKEN123")
    assert r.calls == [
        ["serve", "--bg", "--https=10000", "--set-path", "/TOKEN123", "http://127.0.0.1:4567/TOKEN123"],
        ["serve", "--https=10000", "--set-path", "/TOKEN123", "off"],
    ]


def test_add_failure_raises_without_token():
    sm = ServeManager(bin="/x/tailscale", runner=FakeRunner(rc=1))
    with pytest.raises(ServeError) as ei:
        sm.add("TOKEN123", 1)
    assert "TOKEN123" not in str(ei.value)


def test_remove_failure_returns_false():
    assert ServeManager(bin="/x/tailscale", runner=FakeRunner(rc=1)).remove("TOKEN123") is False


@pytest.mark.parametrize("bad", ["", "a/b", "a b", "../x"])
def test_bad_token_rejected(bad):
    with pytest.raises(ServeError):
        ServeManager(bin="/x/tailscale", runner=FakeRunner()).add(bad, 1)


def test_source_never_resets_or_turns_a_funnel_off():
    """Funnel is only ever turned on by adding this request's own path; it goes off by itself when the port's
    last path is removed (docs/protocol.md 7). No command here resets Serve or switches Funnel off."""
    import inspect
    src = inspect.getsource(serve_mod)
    assert '"reset"' not in src
    sm = ServeManager(bin="/x/tailscale", runner=FakeRunner())
    for name in ("remove", "status_text", "dns_name", "serve_config"):  # every call but add and check_funnel
        r = FakeRunner()
        sm._runner = r
        try:
            getattr(sm, name)(*(["TOKEN123"] if name == "remove" else []))
        except ServeError:  # serve_config: the fake runner answers no JSON; only the commands matter here
            pass
        assert r.calls, name
        assert all(c[0] != "funnel" for c in r.calls), name


def test_funnel_off_add_is_the_serve_command_letter_for_letter():
    r = FakeRunner()
    sm = ServeManager(bin="/x/tailscale", runner=r)
    sm.add("TOKEN123", 4567, funnel=False)
    sm.remove("TOKEN123")
    assert r.calls == [
        ["serve", "--bg", "--https=10000", "--set-path", "/TOKEN123", "http://127.0.0.1:4567/TOKEN123"],
        ["serve", "--https=10000", "--set-path", "/TOKEN123", "off"],
    ]


def test_funnel_on_add_and_remove_commands():
    r = FakeRunner()
    sm = ServeManager(bin="/x/tailscale", runner=r)
    sm.add("TOKEN123", 4567, funnel=True)
    sm.remove("TOKEN123")
    assert r.calls == [
        ["funnel", "--bg", "--https=10000", "--set-path", "/TOKEN123", "http://127.0.0.1:4567/TOKEN123"],
        ["serve", "--https=10000", "--set-path", "/TOKEN123", "off"],  # same removal: never a separate funnel off
    ]


def test_check_funnel_passes_with_the_three_capabilities():
    r = FakeRunner()
    ServeManager(bin="/x/tailscale", runner=r).check_funnel()
    assert r.calls == [["status", "--json"]]


@pytest.mark.parametrize("caps", [
    {},
    {"https": None, "https://tailscale.com/cap/funnel-ports?ports=443": None},  # no funnel node attribute
    {"funnel": None, "https://tailscale.com/cap/funnel-ports?ports=443": None},  # HTTPS off
    {"funnel": None, "https": None},  # no port list
    {"funnel": None, "https": None, "https://tailscale.com/cap/funnel-ports?ports=443,8443": None},  # no 10000
])
def test_check_funnel_refuses_without_permission(caps):
    r = FakeRunner(caps=caps)
    with pytest.raises(FunnelNotAllowed):
        ServeManager(bin="/x/tailscale", runner=r).check_funnel()
    assert all(c[0] != "funnel" for c in r.calls)


def test_check_funnel_reads_port_ranges():
    caps = {"funnel": None, "https": None, "https://tailscale.com/cap/funnel-ports?ports=9000-11000": None}
    ServeManager(bin="/x/tailscale", runner=FakeRunner(caps=caps)).check_funnel()


def test_check_funnel_status_failure_is_a_serve_error_not_a_permission_error():
    with pytest.raises(ServeError) as ei:
        ServeManager(bin="/x/tailscale", runner=FakeRunner(rc=1)).check_funnel()
    assert not isinstance(ei.value, FunnelNotAllowed)


def test_funnel_add_refused_by_the_cli_is_funnel_not_allowed():
    err = 'Funnel not available; "funnel" node attribute not set. See https://tailscale.com/s/no-funnel.\n'
    sm = ServeManager(bin="/x/tailscale", runner=FakeRunner(funnel_rc=1, funnel_err=err))
    with pytest.raises(FunnelNotAllowed):
        sm.add("TOKEN123", 4567, funnel=True)


def test_funnel_add_other_failure_is_a_plain_serve_error():
    sm = ServeManager(bin="/x/tailscale", runner=FakeRunner(funnel_rc=1, funnel_err="something else\n"))
    with pytest.raises(ServeError) as ei:
        sm.add("TOKEN123", 4567, funnel=True)
    assert not isinstance(ei.value, FunnelNotAllowed) and "TOKEN123" not in str(ei.value)


# -- serve status --json (review round 1: Funnel and Serve paths this plugin did not make) ---------

class StatusRunner:
    def __init__(self, out, rc=0):
        self.out, self.rc, self.calls = out, rc, []

    def __call__(self, argv):
        self.calls.append(argv[1:])
        return subprocess.CompletedProcess(argv, self.rc, self.out, "")


REAL_SHAPE = {"TCP": {"443": {"HTTPS": True}, "8443": {"HTTPS": True}},
              "Web": {"box.tailnet.ts.net:443": {"Handlers": {"/app": {"Proxy": "http://127.0.0.1:3000"}}},
                      "box.tailnet.ts.net:8443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3101"}}}},
              "AllowFunnel": {"box.tailnet.ts.net:8443": True}}


@pytest.mark.parametrize("out", ["{}\n", "null\n"])
def test_serve_config_empty_answers_are_an_empty_config(out):
    r = StatusRunner(out)
    cfg = ServeManager(bin="/x/tailscale", runner=r).serve_config()
    assert cfg == {} and r.calls == [["serve", "status", "--json"]]
    assert ServeManager.web_paths(cfg, "box.tailnet.ts.net", 443) == set()
    assert ServeManager.funnel_on(cfg, "box.tailnet.ts.net", 443) is False


@pytest.mark.parametrize("out,rc", [("{}", 1), ("not json", 0), ("[1]", 0)])
def test_serve_config_failed_or_odd_answers_raise(out, rc):
    with pytest.raises(ServeError):
        ServeManager(bin="/x/tailscale", runner=StatusRunner(out, rc)).serve_config()


def test_serve_config_paths_and_funnel_flag_per_host_port():
    cfg = ServeManager(bin="/x/tailscale", runner=StatusRunner(json.dumps(REAL_SHAPE))).serve_config()
    assert ServeManager.web_paths(cfg, "box.tailnet.ts.net", 443) == {"/app"}
    assert ServeManager.web_paths(cfg, "box.tailnet.ts.net", 8443) == {"/"}
    assert ServeManager.funnel_on(cfg, "box.tailnet.ts.net", 443) is False
    assert ServeManager.funnel_on(cfg, "box.tailnet.ts.net", 8443) is True
