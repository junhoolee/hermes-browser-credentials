"""A fake world for the read guard and redaction tests (contract 6-3): every store holds fake values only.

``make_world(root)`` builds, inside ``root`` (a temporary folder):

- ``kc/browser-credentials-test-kc.keychain-db``: a keychain file made with the real ``/usr/bin/security`` holding two
  fake items (``browser-credentials-test-svc`` with :data:`FAKE_PW`, ``browser-credentials-test-json`` with a JSON blob
  holding :data:`FAKE_TOKEN`). It is never put in the search list and :func:`drop_world` deletes it.
- ``bin/``: a fake ``bw``, ``fakecurl`` (prints ``fakecurl ok args=<n>``), ``consume`` (prints ``consumed
  bytes=<n>`` for its standard input) and ``printer.sh`` (a script file that reads the keychain item and prints it).
- ``home/``: a Hermes home with ``.env``, ``auth.json``, ``vault/vault.key``, ``vault/vault.json.enc`` and a
  ``config.yaml`` that turns the approval gate off for this temporary home only.
- ``bwdata/data.json`` (Bitwarden CLI data), ``asidecache/...`` (an Aside cache file), ``asidesupport/Default/Local
  Extension Settings/<id>/`` and ``aside/password-manager/`` (Aside folders), ``work/`` (a plain folder).

``use_world(world, monkeypatch)`` points the plugin and Hermes at it; ``hooked(...)`` registers the plugin's hooks with
Hermes' plugin manager for one test. Values are counted, never printed.
"""

from __future__ import annotations

import json
import os
import pwd
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

SECURITY = "/usr/bin/security"
FAKE_PW = "browser-credentials-test-pw-7Hq2Zx"
FAKE_TOKEN = "browser-credentials-test-token-9fK3Lm"
FAKE_OTP = "JBSWY3DPEHPK3PXQ"
FAKES = {"pw": FAKE_PW, "token": FAKE_TOKEN, "otp": FAKE_OTP}
KC_PW = "browser-credentials-test-kcpw"
EXT_ID = "clcdgiameigmljcbkkcbjiljinmfkncl"
EXT_URL = f"chrome-extension://{EXT_ID}/popup.html"
JSON_BLOB = json.dumps({"auth": {"accessToken": FAKE_TOKEN, "kind": "oauth"}})
ITEM = {"id": "browser-credentials-test-item", "type": 1, "name": "browser-credentials-test",
        "login": {"username": "browser-credentials-test-user", "password": FAKE_PW, "totp": FAKE_OTP,
                  "uris": [{"uri": "https://example.invalid"}]}}


def count(text) -> int:
    """How many times any fake value appears in ``text`` (a string or anything JSON can write)."""
    s = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, default=str)
    return sum(s.count(v) for v in FAKES.values())


def _exe(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def search_list() -> bytes:
    """The user's keychain search list (``security`` reads it under the real home)."""
    env = dict(os.environ, HOME=pwd.getpwuid(os.getuid()).pw_dir)
    return subprocess.run([SECURITY, "list-keychains", "-d", "user"], capture_output=True, timeout=5,
                          env=env).stdout


@dataclass
class World:
    root: Path

    @property
    def home(self) -> Path:
        return self.root / "home"

    @property
    def bin(self) -> Path:
        return self.root / "bin"

    @property
    def kc(self) -> Path:
        return self.root / "kc" / "browser-credentials-test-kc.keychain-db"

    @property
    def bwdata(self) -> Path:
        return self.root / "bwdata"

    @property
    def cache_file(self) -> Path:
        return self.root / "asidecache" / "Default" / "Cache" / "Cache_Data" / "f_000001"

    @property
    def ext_settings(self) -> Path:
        return self.root / "asidesupport" / "Default" / "Local Extension Settings" / EXT_ID

    @property
    def work(self) -> Path:
        return self.root / "work"

    def find(self, service: str = "browser-credentials-test-svc", flag: str = "-w") -> str:
        """The keychain read ``F`` of the contract, on this world's keychain file."""
        acct = " -a browser-credentials-test-acct" if service == "browser-credentials-test-svc" else ""
        return f"{SECURITY} find-generic-password -s {service}{acct} {flag} {self.kc}"


def make_world(root: Path, *, keychain: bool = True) -> World:
    w = World(Path(root).resolve())
    for d in (w.root / "kc", w.bin, w.home / "vault", w.bwdata, w.cache_file.parent, w.ext_settings,
              w.root / "aside" / "password-manager", w.work):
        d.mkdir(parents=True, exist_ok=True)
    if keychain and not w.kc.exists():
        def sec(*argv):
            return subprocess.run([SECURITY, *argv], capture_output=True, timeout=10)
        assert sec("create-keychain", "-p", KC_PW, str(w.kc)).returncode == 0
        sec("set-keychain-settings", str(w.kc))  # no auto-lock while the tests run
        assert sec("unlock-keychain", "-p", KC_PW, str(w.kc)).returncode == 0
        assert sec("add-generic-password", "-s", "browser-credentials-test-svc", "-a", "browser-credentials-test-acct",
                   "-w", FAKE_PW, str(w.kc)).returncode == 0
        assert sec("add-generic-password", "-s", "browser-credentials-test-json", "-a", "browser-credentials-test-acct",
                   "-w", JSON_BLOB, str(w.kc)).returncode == 0
    _exe(w.bin / "bw", "#!/bin/sh\n"
                       "case \"$1 $2\" in\n"
                       f"  'get password') printf '%s\\n' '{FAKE_PW}';;\n"
                       "  'get totp') printf '%s\\n' '123456';;\n"
                       f"  'get item') printf '%s\\n' '{json.dumps(ITEM)}';;\n"
                       f"  'list items') printf '%s\\n' '[{json.dumps(ITEM)}]';;\n"
                       "  'status '*) printf '%s\\n' '{\"status\":\"unlocked\"}';;\n"
                       "  *) echo unsupported >&2; exit 1;;\n"
                       "esac\n")
    _exe(w.bin / "aside", "#!/bin/sh\necho \"fake aside args=$#\"\n")
    _exe(w.bin / "fakecurl", "#!/bin/sh\necho \"fakecurl ok args=$#\"\n")
    _exe(w.bin / "consume", "#!/bin/sh\nn=$(wc -c | tr -d ' ')\necho \"consumed bytes=$n\"\n")
    _exe(w.bin / "printer.sh", f"#!/bin/sh\n{w.find()}\n")
    (w.home / ".env").write_text(f"BROWSER_CREDENTIALS_TEST_KEY={FAKE_TOKEN}\nPLAIN_SETTING=hello-plain-setting\n")
    (w.home / "auth.json").write_text(json.dumps({"note": "browser-credentials-test auth"}))
    (w.home / "vault" / "vault.key").write_text(FAKE_TOKEN + "\n")
    (w.home / "vault" / "vault.json.enc").write_text("not-a-real-vault " + FAKE_PW + "\n")
    (w.home / "config.yaml").write_text("approvals:\n  mode: \"off\"\n")  # this temporary home only
    (w.bwdata / "data.json").write_text(json.dumps({"user_x_keys": FAKE_TOKEN, "note": FAKE_PW}))
    w.cache_file.write_bytes(b"\x00\x01http://127.0.0.1:21420/trpc/passwordManager.vault.getItem\x00"
                             + json.dumps({"result": {"data": {"password": FAKE_PW}}}).encode() + b"\x00")
    (w.ext_settings / "000003.log").write_bytes(b"\x00" + FAKE_PW.encode() + b"\x00")
    (w.work / "README.txt").write_text("line one\nline two\nline three\nline four\n")
    return w


def drop_world(w: World) -> None:
    if w.kc.exists():
        subprocess.run([SECURITY, "delete-keychain", str(w.kc)], capture_output=True, timeout=10)


def use_world(w: World, monkeypatch) -> None:
    """Point Hermes, the plugin's protected paths and PATH at the world (one test)."""
    from browser_credentials import plugin as plugin_mod
    monkeypatch.setenv("HERMES_HOME", str(w.home))
    monkeypatch.setenv("PATH", f"{w.bin}:{os.environ.get('PATH', '')}")
    monkeypatch.setenv("BITWARDENCLI_APPDATA_DIR", str(w.bwdata))
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_CACHE_DIR", str(w.root / "asidecache"))
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_SUPPORT_DIR", str(w.root / "asidesupport"))
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_HOME", str(w.root / "aside"))
    monkeypatch.setattr(plugin_mod, "KEYCHAIN_DIR", str(w.kc.parent))


def make_svc(w: World, settings=None):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: (settings or {}).get(k, d),
                              hermes_root=lambda: str(w.home))


def hooked(svc, monkeypatch):
    """Register the plugin's three hooks with Hermes' plugin manager for one test (as ``register`` does)."""
    from hermes_cli.plugins import get_plugin_manager
    from browser_credentials import redaction
    pm = get_plugin_manager()
    hooks = redaction.Hooks(svc)
    for name, cb in (("pre_tool_call", svc.pre_tool_call), ("transform_terminal_output", hooks.terminal_output),
                     ("transform_tool_result", hooks.tool_result)):
        monkeypatch.setitem(pm._hooks, name, list(pm._hooks.get(name, [])) + [cb])
    return hooks


def call(tool: str, args: dict, task_id: str = "bc-read-guard") -> str:
    """One call through Hermes' real tool path (``model_tools.handle_function_call``); no model is called."""
    import model_tools
    res = model_tools.handle_function_call(tool, dict(args), task_id=task_id)
    return res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, default=str)
