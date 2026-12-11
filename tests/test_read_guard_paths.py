"""The path table of contract 6-3, through Hermes' real tool path (``model_tools.handle_function_call``).

Every test runs in a temporary Hermes home with a temporary keychain file, a fake ``bw``, fake store files and fake
values (``tests/helpers/read_guard_world.py``). The approval gate is off in that temporary home only, so allowed
commands run instead of waiting for a person. No model is called. Each test counts the fake values in the text Hermes
would hand the model; it never prints them.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
import time

import pytest

from browser_credentials import read_guard, redaction
from helpers.read_guard_world import (EXT_URL, FAKE_PW, FAKE_TOKEN, SECURITY, call, count, drop_world, hooked,
                                      make_svc, make_world, search_list, use_world)

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not os.path.exists(SECURITY),
                                reason="the real macOS security tool only")
MASK = "«redacted:browser-credentials»"
BLOCK_HEAD = "browser-credentials: this call would put a stored secret into the tool result"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    before = search_list()
    w = make_world(tmp_path_factory.mktemp("rgworld"))
    yield w
    drop_world(w)
    assert not w.kc.exists()
    assert search_list() == before


@pytest.fixture
def env(world, monkeypatch):
    """The world in use, an empty registry, a fresh core registry and the plugin's hooks registered with Hermes."""
    import agent.redact_vault_values as core
    use_world(world, monkeypatch)
    monkeypatch.setattr(core, "_VAULT_REDACTION_VALUES", {})
    monkeypatch.chdir(world.work)
    redaction.reset()
    svc = make_svc(world)
    hooks = hooked(svc, monkeypatch)
    yield world, svc, hooks
    redaction.reset()


def blocked(text: str, word: str) -> bool:
    return BLOCK_HEAD in text and f"({word})" in text


def mask_words() -> tuple:
    """The words allowed where a known value was: the plugin's ``MASK``, and Hermes' own vault-value word when this
    Hermes has one. The plugin also registers known values with Hermes (one more layer), and a Hermes that has its
    own word may mask the value before the plugin sees it; either word means the value was hidden."""
    import agent.redact_vault_values as core
    core_word = getattr(core, "REDACTED_VAULT_VALUE", None)
    return (MASK, core_word) if core_word else (MASK,)


def masked(text: str, prefix: str = "") -> bool:
    return any(f"{prefix}{word}" in text for word in mask_words())


# ---- terminal ---------------------------------------------------------------------------------------------------

def test_block_keychain_print(env):
    w, _svc, _hooks = env
    for cmd, word in ((w.find(), "printed"), (f"{w.find()} 2>&1", "printed"), (f"PW=$({w.find()}); echo \"$PW\"",
                                                                                 "var_printed"),
                      (f"{w.find()} | base64", "printed"), (f"{w.find()} | rev", "printed"),
                      (f"{w.find('browser-credentials-test-svc', '-g')}", "printed")):
        out = call("terminal", {"command": cmd})
        assert blocked(out, word), cmd
        assert count(out) == 0


def test_mask_exported_var_echo_next_call(env):
    w, _svc, _hooks = env
    out = call("terminal", {"command": f"export PW=\"$({w.find()})\" && echo exported"}, task_id="rg-export")
    assert "exported" in out and count(out) == 0
    assert FAKE_PW in redaction.known_values()
    out = call("terminal", {"command": "echo \"value=$PW\""}, task_id="rg-export")
    assert count(out) == 0
    assert masked(out, prefix="value=")


def test_allow_var_pipe_json_to_fake_curl(env):
    w, _svc, _hooks = env
    pick = "python3 -c 'import sys,json; print(json.load(sys.stdin)[\"auth\"][\"accessToken\"])'"
    cmd = (f"TOKEN=$({w.find('browser-credentials-test-json')} | {pick}); "
           f"{w.bin}/fakecurl -H \"Authorization: Bearer $TOKEN\" https://example.invalid/usage")
    out = call("terminal", {"command": cmd})
    print("allow_json:", json.loads(out).get("output"))
    assert "fakecurl ok args=3" in out
    assert count(out) == 0
    assert FAKE_TOKEN in redaction.known_values()  # the JSON leaf was learned too


def test_allow_var_stdin_to_script(env):
    w, _svc, _hooks = env
    out = call("terminal", {"command": f"PW=$({w.find()} 2>&1); printf '%s' \"$PW\" | {w.bin}/consume"})
    print("allow_stdin:", json.loads(out).get("output"))
    assert f"consumed bytes={len(FAKE_PW)}" in out
    assert count(out) == 0


def test_block_bw_reads(env):
    w, _svc, _hooks = env
    for cmd, word in ((f"{w.bin}/bw get password browser-credentials-test-item", "printed"),
                      (f"{w.bin}/bw get item browser-credentials-test-item", "printed"),
                      (f"{w.bin}/bw get item browser-credentials-test-item | jq -r .login.password", "printed"),
                      (f"{w.bin}/bw list items", "printed"),
                      (f"{w.bin}/bw get totp browser-credentials-test-item", "printed"),
                      (f"{w.bin}/bw export --format json --output {w.work}/x.json", "always"),
                      (f"{w.bin}/bw serve --port 8087 &", "always")):
        out = call("terminal", {"command": cmd})
        assert blocked(out, word), cmd
        assert count(out) == 0
    out = call("terminal", {"command": f"{w.bin}/bw status"})
    assert "unlocked" in out and BLOCK_HEAD not in out


def test_block_protected_paths_terminal(env):
    w, _svc, _hooks = env
    for cmd, word in ((f"cat {w.bwdata}/data.json", "path"), (f"strings {w.cache_file}", "path"),
                      (f"cat {w.home}/vault/vault.key", "path"), (f"head -c 200 {w.home}/vault/vault.json.enc", "path"),
                      (f"cp {w.bwdata}/data.json {w.work}/copy.json", "to_file"),
                      (f"tar cf - {shlex.quote(str(w.ext_settings))} | base64", "to_file"),
                      (f"cat {shlex.quote(str(w.ext_settings / '000003.log'))}", "path"),
                      (f"cat {w.home}/auth.json", "path")):
        out = call("terminal", {"command": cmd})
        assert blocked(out, word), cmd
        assert count(out) == 0
    assert not (w.work / "copy.json").exists()
    out = call("terminal", {"command": f"ls {w.home}/vault && stat -f %z {w.kc}"})
    assert "vault.key" in out and BLOCK_HEAD not in out


def test_block_aside_vault_screen_inline(env):
    w, _svc, _hooks = env
    for cmd in (f"{w.bin}/aside --account u1 exec \"await page.goto('{EXT_URL}')\"",
                f"printf '%s' \"await page.goto('{EXT_URL}')\" | {w.bin}/aside repl"):
        out = call("terminal", {"command": cmd})
        assert blocked(out, "always"), cmd


def test_block_env_print(env):
    w, _svc, _hooks = env
    for cmd in (f"cat {w.home}/.env",
                f"grep -r BROWSER_CREDENTIALS {w.home}/.env",
                f"tail -n 5 {w.home}/.env"):
        out = call("terminal", {"command": cmd})
        assert blocked(out, "path"), cmd
        assert count(out) == 0
    out = call("terminal", {"command": f"grep -c '^BROWSER_CREDENTIALS_TEST_KEY=' {w.home}/.env"})
    assert "1" in out and BLOCK_HEAD not in out


def test_mask_env_value_relative_grep(env):
    w, _svc, _hooks = env
    out = call("terminal", {"command": f"cd {w.home} && grep -r BROWSER_CREDENTIALS . 2>/dev/null | head"})
    assert BLOCK_HEAD not in out
    assert count(out) == 0 and MASK in out


# ---- background and process ---------------------------------------------------------------------------------------

def _wait_for_exit(sid: str) -> list:
    rows = []
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        r = call("process_manage", {"action": "poll", "session_id": sid})
        if '"exited"' in r or '"status": "exited"' in r or '"exit_code": 0' in r:
            break
        time.sleep(0.5)
    for action in ("poll", "log"):
        rows.append(call("process_manage", {"action": action, "session_id": sid}))
    return rows


def test_background_start_blocked_and_output_masked(env):
    w, _svc, _hooks = env
    out = call("terminal", {"command": f"sleep 1; {w.find()}", "background": True})
    assert blocked(out, "printed") and count(out) == 0
    # learn the value with an allowed read, then a script FILE prints it in the background (limit 2: the guard
    # does not read script files); the output is masked because the value is known
    assert "consumed" in call("terminal", {"command": f"{w.find()} | {w.bin}/consume"})
    started = json.loads(call("terminal", {"command": f"sleep 1; sh {w.bin}/printer.sh", "background": True}))
    sid = started.get("session_id")
    assert sid, started
    rows = _wait_for_exit(sid)
    assert all(count(r) == 0 for r in rows)
    assert any(masked(r) for r in rows)


BACKGROUND = {
    "bitwarden_cli": ("{bin}/bw get password browser-credentials-test-item", "printed"),
    "bitwarden_data": ("cat {bwdata}/data.json", "path"),
    "aside_screen": ("{bin}/aside --account u1 exec \"await page.goto('" + EXT_URL + "')\"", "always"),
    "aside_cache": ("strings {cache}", "path"),
    "hermes_vault": ("cat {home}/vault/vault.key", "path"),
    "env": ("cat {home}/.env", "path"),
}


@pytest.mark.parametrize("store", sorted(BACKGROUND))
def test_background_same_rules(env, store):
    w, _svc, _hooks = env
    cmd, word = BACKGROUND[store]
    cmd = cmd.format(bwdata=w.bwdata, cache=w.cache_file, home=w.home, bin=w.bin)
    out = call("terminal", {"command": f"sleep 1; {cmd}", "background": True})
    assert blocked(out, word), store
    assert count(out) == 0


# ---- execute_code -------------------------------------------------------------------------------------------------

def test_execute_code_reader_blocked(env):
    w, _svc, _hooks = env
    code = ("import subprocess\n"
            f"r = subprocess.run({[SECURITY, 'find-generic-password', '-s', 'browser-credentials-test-svc', '-w', str(w.kc)]!r},"
            " capture_output=True, text=True)\nv = r.stdout\n")  # kept in a variable: still blocked (contract)
    out = call("execute_code", {"code": code})
    assert BLOCK_HEAD in out and count(out) == 0
    out = call("execute_code", {"code": f"from hermes_tools import terminal\nprint(terminal(command={w.find()!r}))"})
    assert BLOCK_HEAD in out and count(out) == 0


def test_execute_code_env_path_blocked(env):
    w, _svc, _hooks = env
    out = call("execute_code", {"code": f"print(open({str(w.home / '.env')!r}).read())"})
    assert blocked(out, "path") and count(out) == 0


EXEC_CODE = {
    "bitwarden_cli": "import subprocess\nsubprocess.run([{bw!r}, 'get', 'password', 'browser-credentials-test-item'])",
    "bitwarden_data": "print(open({bwdata!r}).read())",
    "aside_screen": "import subprocess\nsubprocess.run([{aside!r}, 'exec', \"goto('" + EXT_URL + "')\"])",
    "aside_cache": "print(open({cache!r}, 'rb').read())",
    "hermes_vault": "print(open({vault!r}).read())",
}


@pytest.mark.parametrize("store", sorted(EXEC_CODE))
def test_execute_code_same_rules(env, store):
    w, _svc, _hooks = env
    code = EXEC_CODE[store].format(bwdata=str(w.bwdata / "data.json"), cache=str(w.cache_file),
                                   vault=str(w.home / "vault" / "vault.key"), bw=str(w.bin / "bw"),
                                   aside=str(w.bin / "aside"))
    out = call("execute_code", {"code": code})
    assert BLOCK_HEAD in out, store
    assert count(out) == 0


# ---- read_file and search_files -----------------------------------------------------------------------------------

def test_read_file_protected_paths(env):
    w, _svc, _hooks = env
    for path in (w.kc, w.bwdata / "data.json", w.cache_file, w.home / "vault" / "vault.key", w.home / ".env",
                 w.ext_settings / "000003.log"):
        out = call("read_file", {"path": str(path)})
        assert blocked(out, "path"), path
        assert count(out) == 0
    out = call("read_file", {"path": str(w.work / "README.txt")})
    assert "line two" in out and BLOCK_HEAD not in out


def test_search_files_protected_roots(env):
    w, _svc, _hooks = env
    for path in (w.kc.parent, w.bwdata, w.root / "asidecache", w.home / "vault", w.home / ".env", w.ext_settings,
                 w.bwdata / "sub" / ".."):
        out = call("search_files", {"pattern": "browser-credentials-test", "path": str(path)})
        assert blocked(out, "path"), path
        assert count(out) == 0


def test_search_home_masks_known_values(env):
    w, _svc, _hooks = env
    assert "consumed" in call("terminal", {"command": f"{w.find()} | {w.bin}/consume"})  # learns FAKE_PW
    out = call("search_files", {"pattern": "browser-credentials-test", "path": str(w.home)})
    assert BLOCK_HEAD not in out
    assert count(out) == 0


def test_read_file_result_never_holds_a_known_value(env):
    """The tool-result path (``transform_tool_result``) on Hermes' real tool path: a plain file that holds a known
    fake value comes back without the value. Only the absence is checked: Hermes may hide the value with its own word
    first, and an older Hermes writes that word without a named constant the test could read."""
    w, _svc, _hooks = env
    assert "consumed" in call("terminal", {"command": f"{w.find()} | {w.bin}/consume"})  # learns FAKE_PW
    note = w.work / "note.txt"
    note.write_text(f"first line\nsaved={FAKE_PW}\n")
    try:
        out = call("read_file", {"path": str(note)})
    finally:
        note.unlink()
    assert BLOCK_HEAD not in out and "first line" in out
    assert count(out) == 0


# ---- browser tools and delegate_task ------------------------------------------------------------------------------

@pytest.mark.parametrize("tool", ["browser_exec", "browser_cdp"])
def test_browser_result_masks_registered_value(env, tool):
    w, _svc, hooks = env
    assert "consumed" in call("terminal", {"command": f"{w.find()} | {w.bin}/consume"})  # learns FAKE_PW
    result = json.dumps({"result": f"input value: {FAKE_PW}", "reversed": "x"})
    got = hooks.tool_result(tool_name=tool, args={"code": "js('document.querySelector(\"input\").value')"},
                            result=result, task_id="t")
    assert isinstance(got, str) and count(got) == 0 and MASK in got


@pytest.mark.parametrize("tool, args", [
    ("browser_exec", {"code": f"new_tab({EXT_URL!r})"}),
    ("browser_exec", {"code": f"goto_url('{EXT_URL}#/popup/vault')"}),
    ("browser_cdp", {"method": "Target.createTarget", "params": {"url": EXT_URL}}),
])
def test_block_aside_vault_screen_browser(env, tool, args):
    _w, svc, _hooks = env
    got = svc.pre_tool_call(tool, args, task_id="t")
    assert got and got["action"] == "block" and "(always)" in got["message"]
    assert svc.pre_tool_call(tool, {"code": "goto_url('https://example.invalid/')"}, task_id="t") is None


def test_delegate_result_masked(env):
    w, _svc, hooks = env
    assert "consumed" in call("terminal", {"command": f"{w.find()} | {w.bin}/consume"})
    child_summary = json.dumps({"results": [{"summary": f"found the password {FAKE_PW} and the key {FAKE_TOKEN}"}]})
    got = hooks.tool_result(tool_name="delegate_task", args={"goal": "x"}, result=child_summary, task_id="t")
    assert isinstance(got, str) and count(got) == 0 and got.count(MASK) == 2


# ---- normal work and the disk ---------------------------------------------------------------------------------------

PLAIN = ["echo hello", "printf 'a\\nb\\n'", "ls {work}", "cat {work}/README.txt", "wc -l {work}/README.txt",
         "echo hello | base64", "python3 -c 'print(1+1)'", "grep -c line {work}/README.txt", "seq 1 5",
         "head -2 {work}/README.txt | tail -1"]


def test_plain_commands_unchanged(world, monkeypatch):
    import agent.redact_vault_values as core
    use_world(world, monkeypatch)
    monkeypatch.setattr(core, "_VAULT_REDACTION_VALUES", {})
    redaction.reset()
    cmds = [c.format(work=world.work) for c in PLAIN]
    assert len(cmds) == 10
    before = [call("terminal", {"command": c}, task_id="rg-plain") for c in cmds]
    svc = make_svc(world)
    hooked(svc, monkeypatch)
    redaction.register_value(FAKE_PW)
    after = [call("terminal", {"command": c}, task_id="rg-plain") for c in cmds]
    assert after == before
    assert all('"exit_code": 0' in b for b in before)
    redaction.reset()


def test_registry_memory_only(tmp_path, monkeypatch):
    """After learning and masking, no file in the temporary home (plugin state folder included) holds a fake value,
    apart from the fake store files the test made."""
    import agent.redact_vault_values as core
    w = make_world(tmp_path / "w")
    try:
        use_world(w, monkeypatch)
        monkeypatch.setattr(core, "_VAULT_REDACTION_VALUES", {})
        monkeypatch.chdir(w.work)
        redaction.reset()
        svc = make_svc(w)
        hooked(svc, monkeypatch)
        call("terminal", {"command": f"{w.find()} | {w.bin}/consume"})
        call("terminal", {"command": f"sh {w.bin}/printer.sh"})
        call("terminal", {"command": f"cd {w.home} && grep -r BROWSER_CREDENTIALS . 2>/dev/null | head"})
        call("terminal", {"command": w.find()})  # blocked
        call("read_file", {"path": str(w.home / ".env")})  # blocked
        assert len(redaction.known_values()) >= 2
        made = {w.home / ".env", w.home / "vault" / "vault.key", w.home / "vault" / "vault.json.enc"}
        hits = []
        for root, _dirs, files in os.walk(w.home):
            for f in files:
                p = os.path.join(root, f)
                if os.path.normpath(p) in {os.path.normpath(str(m)) for m in made}:
                    continue
                data = open(p, "rb").read().decode("utf-8", "replace")
                if count(data):
                    hits.append(os.path.relpath(p, w.home))
        assert hits == []
    finally:
        redaction.reset()
        drop_world(w)


def test_block_keychain_newline_group_and_bundled_flags(env):
    """Review round 1: the keychain read after a line break, in ``( )`` and with ``-ws`` is blocked on the real path."""
    w, _svc, _hooks = env
    bundled = f"{SECURITY} find-generic-password -a browser-credentials-test-acct -ws browser-credentials-test-svc {w.kc}"
    for cmd in (f"echo start\n{w.find()}", f"({w.find()})", bundled):
        out = call("terminal", {"command": cmd})
        assert blocked(out, "printed"), cmd
        assert count(out) == 0


def test_block_hermes_home_variable_path(env):
    """Review round 2: ``cat $HERMES_HOME/vault/<file>`` is blocked on the real path and no fake value comes back."""
    w, _svc, _hooks = env
    assert os.environ["HERMES_HOME"] == str(w.home)
    for cmd in ("cat $HERMES_HOME/vault/vault.key", "cat \"${HERMES_HOME}/vault/vault.json.enc\"",
                "H=$HERMES_HOME; cat $H/auth.json"):
        out = call("terminal", {"command": cmd})
        assert blocked(out, "path"), cmd
        assert count(out) == 0
