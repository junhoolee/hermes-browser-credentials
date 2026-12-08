"""The value registry and the two ``transform_*`` hooks (contract 6-3 "가릴 값을 아는 곳", "길이 규칙").

Re-reads use a fake ``security`` (a shell script that prints the file named by ``BC_FAKE_SECURITY_OUT``) or, in
``test_read_guard_paths.py``, the real ``/usr/bin/security`` on a temporary keychain file. Values are fake.
"""

from __future__ import annotations

import json
import random
import stat
import string
import time
from pathlib import Path

import pytest

from browser_credentials import read_guard, redaction
from helpers.read_guard_world import FAKE_PW, FAKE_TOKEN

MASK = "«redacted:browser-credentials»"


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    """A Hermes home per test, an empty plugin registry and an empty core registry."""
    import agent.redact_vault_values as core
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(core, "_VAULT_REDACTION_VALUES", {})
    redaction.reset()
    yield home
    redaction.reset()


@pytest.fixture
def fake_security(tmp_path, monkeypatch):
    """A stand-in for ``/usr/bin/security``: prints ``$BC_FAKE_SECURITY_OUT``'s file, after ``$BC_FAKE_SECURITY_SLEEP``
    seconds, and appends its arguments to ``calls.txt``."""
    out = tmp_path / "security-out.txt"
    calls = tmp_path / "calls.txt"
    script = tmp_path / "fake-security"
    script.write_text("#!/bin/sh\n"
                      f"printf '%s\\n' \"$*\" >> '{calls}'\n"
                      "[ -n \"$BC_FAKE_SECURITY_SLEEP\" ] && sleep \"$BC_FAKE_SECURITY_SLEEP\"\n"
                      "cat \"$BC_FAKE_SECURITY_OUT\"\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(redaction, "SECURITY_BIN", str(script))
    monkeypatch.setenv("BC_FAKE_SECURITY_OUT", str(out))

    class Fake:
        def value(self, text: str) -> None:
            out.write_text(text + "\n")

        def calls(self) -> list:
            return calls.read_text().splitlines() if calls.exists() else []
    return Fake()


def svc(home: Path, settings=None):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: (settings or {}).get(k, d),
                              hermes_root=lambda: str(home))


KC = "/tmp/bc-none/browser-credentials-test-kc.keychain-db"


def keychain_cmd(service="browser-credentials-test-svc", flag="-w"):
    return f"security find-generic-password -s {service} -a browser-credentials-test-acct {flag} {KC}"


def learn_through_hooks(s, command: str, output: str = "done"):
    """What Hermes does for one allowed terminal call: pre_tool_call, then the terminal output hook."""
    assert s.pre_tool_call("terminal", {"command": command}) is None
    return redaction.Hooks(s).terminal_output(command=command, output=output, returncode=0, task_id="t")


# ---- the registry ---------------------------------------------------------------------------------------------

def test_len5_not_registered():
    assert redaction.register_value("abcde") is False
    assert redaction.known_values() == []
    assert redaction.mask_text("x abcde y") == "x abcde y"


def test_len6_masked_only_on_word_boundary():
    assert redaction.register_value("Ab3x9Q") is True
    assert redaction.mask_text("pw: Ab3x9Q.") == f"pw: {MASK}."
    assert redaction.mask_text("\"Ab3x9Q\"") == f"\"{MASK}\""
    assert redaction.mask_text("zAb3x9Qz and Ab3x9Q_1 and 9Ab3x9Q") == "zAb3x9Qz and Ab3x9Q_1 and 9Ab3x9Q"
    assert redaction.register_value("Ab3x9Q7Z") is True  # 8: everywhere
    assert redaction.mask_text("zzAb3x9Q7Zzz") == f"zz{MASK}zz"


def test_mask_json_escaped_form():
    value = 'pa"ss\\word-browser-credentials-test'
    redaction.register_value(value)
    blob = json.dumps({"output": f"the value is {value}"})
    assert value not in blob  # the tool result holds the escaped form only
    masked = redaction.mask_text(blob)
    assert json.dumps(value)[1:-1] not in masked and MASK in masked
    assert redaction.mask_text(f"raw {value}") == f"raw {MASK}"


def test_newline_stripped_form_and_longest_first():
    redaction.register_value("browser-credentials-test-line\n")
    redaction.register_value("browser-credentials-test")
    assert redaction.mask_text("a browser-credentials-test-line b") == f"a {MASK} b"
    assert redaction.mask_text("a browser-credentials-test b") == f"a {MASK} b"


def test_registry_holds_at_most_256_and_drops_the_least_recently_used():
    for i in range(300):
        redaction.register_value(f"browser-credentials-test-{i:04d}")
    values = redaction.known_values()
    assert len(values) == 256
    assert "browser-credentials-test-0000" not in values and "browser-credentials-test-0299" in values


def test_registry_is_per_profile_home(tmp_path, monkeypatch):
    redaction.register_value(FAKE_PW)
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(other))
    assert redaction.known_values() == []
    assert redaction.mask_text(FAKE_PW) == FAKE_PW


def test_mask_1mb_with_256_values_under_1s():
    rnd = random.Random(20261207)
    values = ["".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(rnd.randint(6, 40)))
              for _ in range(256)]
    for v in values:
        redaction.register_value(v)
    filler = "".join(rnd.choice(string.ascii_lowercase + " \n") for _ in range(1_000_000))
    present = values[:20]
    text = filler[:500_000] + " " + " ".join(present) + " " + filler[500_000:]
    assert len(text) > 1_000_000
    start = time.perf_counter()
    masked = redaction.mask_text(text)
    elapsed = time.perf_counter() - start
    assert elapsed < 1.0, elapsed
    assert all(v not in masked.split() for v in present)
    assert masked.count(MASK) >= len(present)


# ---- the hooks ------------------------------------------------------------------------------------------------

def test_transform_returns_none_when_unchanged(fresh):
    redaction.register_value(FAKE_PW)
    hooks = redaction.Hooks(svc(fresh))
    assert hooks.terminal_output(command="echo hi", output="hi\n", returncode=0, task_id="t") is None
    assert hooks.tool_result(tool_name="terminal", args={"command": "echo hi"},
                             result=json.dumps({"output": "hi", "exit_code": 0}), task_id="t") is None
    assert hooks.tool_result(tool_name="web_extract", args={}, result={"_multimodal": True, "content": []}) is None
    assert hooks.terminal_output(command="x", output=f"v={FAKE_PW}", returncode=0) == f"v={MASK}"


def test_non_string_result_with_a_value_becomes_masked_text(fresh):
    redaction.register_value(FAKE_PW)
    got = redaction.Hooks(svc(fresh)).tool_result(tool_name="browser_vision", args={},
                                                  result={"_multimodal": True, "text_summary": f"pw {FAKE_PW}",
                                                          "content": []})
    assert isinstance(got, str) and FAKE_PW not in got and MASK in got


def test_keychain_read_is_relearned_once_with_w(fresh, fake_security):
    fake_security.value(FAKE_PW)
    s = svc(fresh)
    cmd = f"{keychain_cmd(flag='-g')} | wc -c"  # -g blocks nothing here: the output goes to wc
    assert s.pre_tool_call("terminal", {"command": cmd}) is None
    hooks = redaction.Hooks(s)
    assert hooks.terminal_output(command=cmd, output="35", returncode=0) is None
    assert FAKE_PW in redaction.known_values()
    calls = fake_security.calls()
    assert len(calls) == 1 and " -w " in f" {calls[0]} " and " -g" not in f" {calls[0]}"
    hooks.tool_result(tool_name="terminal", args={"command": cmd}, result="{}")
    assert len(fake_security.calls()) == 1  # the first hook took it: no second read


def test_bundled_g_flag_is_relearned_with_w(fresh, fake_security):
    """Review round 1 (c): ``-gs svc`` is re-read with the same arguments and ``g`` turned into ``w`` (``-ws svc``)."""
    fake_security.value(FAKE_PW)
    s = svc(fresh)
    cmd = f"security find-generic-password -a browser-credentials-test-acct -gs browser-credentials-test-svc {KC} | wc -c"
    assert s.pre_tool_call("terminal", {"command": cmd}) is None
    assert redaction.Hooks(s).terminal_output(command=cmd, output="35", returncode=0) is None
    assert FAKE_PW in redaction.known_values()
    calls = fake_security.calls()
    assert len(calls) == 1 and " -ws browser-credentials-test-svc " in f" {calls[0]} " and "g" not in \
        [c for c in calls[0].split() if c.startswith("-") and "s" in c][0]


def test_pending_reads_expire_after_10_minutes(fresh, fake_security, monkeypatch):
    fake_security.value(FAKE_PW)
    s = svc(fresh)
    cmd = f"{keychain_cmd()} | wc -c"
    clock = [1000.0]
    monkeypatch.setattr(redaction, "_now", lambda: clock[0])
    assert s.pre_tool_call("terminal", {"command": cmd}) is None
    clock[0] += 601
    redaction.Hooks(s).terminal_output(command=cmd, output="35", returncode=0)
    assert fake_security.calls() == [] and redaction.known_values() == []


def test_mask_json_leaf_token(fresh, fake_security):
    fake_security.value(json.dumps({"auth": {"accessToken": FAKE_TOKEN, "short": "abc", "n": 5}}))
    s = svc(fresh)
    cmd = f"TOKEN=$({keychain_cmd('browser-credentials-test-json')} | python3 -c 'x'); fakecurl \"$TOKEN\""
    learn_through_hooks(s, cmd)
    assert FAKE_TOKEN in redaction.known_values()
    assert "abc" not in redaction.known_values()
    got = redaction.Hooks(s).terminal_output(command="echo", output=f"Bearer {FAKE_TOKEN}", returncode=0)
    assert got == f"Bearer {MASK}"


def test_core_registry_gets_at_most_8_per_item(fresh, fake_security, monkeypatch):
    import agent.redact_vault_values as core
    pushed = []
    monkeypatch.setattr(core, "register_vault_redaction_value", lambda v: pushed.append(v))
    leaves = {f"k{i}": f"browser-credentials-test-leaf-{i:02d}" for i in range(20)}
    fake_security.value(json.dumps(leaves))
    s = svc(fresh)
    cmd = f"{keychain_cmd('browser-credentials-test-json')} | consume"
    learn_through_hooks(s, cmd)
    assert len(redaction.known_values()) == 21  # the blob and its 20 leaves (at most 32)
    assert 1 <= len(pushed) <= 8 and len(set(pushed)) == len(pushed)
    learn_through_hooks(s, cmd)  # the same item read again: nothing pushed twice
    assert len(set(pushed)) == len(pushed) and len(pushed) <= 8


def test_env_only_secret_names_registered(fresh):
    (fresh / ".env").write_text("API_TOKEN=browser-credentials-test-tok-1\nMODEL_NAME=some-long-model-name-x\n"
                                "SHORT_KEY=abc1234\nmy_password='browser-credentials-test-pw-2'\n"
                                "export GH_CREDENTIAL=\"browser-credentials-test-cred-3\"\n# SECRET_X=not-a-line\n")
    redaction.Hooks(svc(fresh)).terminal_output(command="true", output="", returncode=0)
    assert sorted(redaction.known_values()) == ["browser-credentials-test-cred-3", "browser-credentials-test-pw-2",
                                                "browser-credentials-test-tok-1"]
    assert redaction.mask_text("some-long-model-name-x") == "some-long-model-name-x"


def test_env_values_are_not_pushed_to_the_core_registry(fresh, monkeypatch):
    import agent.redact_vault_values as core
    pushed = []
    monkeypatch.setattr(core, "register_vault_redaction_value", lambda v: pushed.append(v))
    (fresh / ".env").write_text(f"BROWSER_CREDENTIALS_TEST_KEY={FAKE_TOKEN}\n")
    redaction.Hooks(svc(fresh)).terminal_output(command="true", output="", returncode=0)
    assert FAKE_TOKEN in redaction.known_values() and pushed == []


def test_relearn_env_after_restart(fresh):
    (fresh / ".env").write_text(f"BROWSER_CREDENTIALS_TEST_KEY={FAKE_TOKEN}\n")
    hooks = redaction.Hooks(svc(fresh))
    assert hooks.terminal_output(command="x", output=FAKE_TOKEN, returncode=0) == MASK
    redaction.reset()  # a new process: the registry is empty
    assert redaction.known_values() == []
    assert redaction.Hooks(svc(fresh)).terminal_output(command="x", output=FAKE_TOKEN, returncode=0) == MASK
    (fresh / ".env").write_text("BROWSER_CREDENTIALS_TEST_KEY=browser-credentials-test-new-value\n")
    got = hooks.tool_result(tool_name="terminal", args={}, result="v=browser-credentials-test-new-value")
    assert got == f"v={MASK}"


def test_learn_timeout_does_not_block_result(fresh, fake_security, monkeypatch):
    fake_security.value(FAKE_PW)
    monkeypatch.setenv("BC_FAKE_SECURITY_SLEEP", "30")
    assert redaction.REREAD_TIMEOUT_S == 5.0
    s = svc(fresh)
    cmd = f"{keychain_cmd()} | consume"
    assert s.pre_tool_call("terminal", {"command": cmd}) is None
    start = time.monotonic()
    got = redaction.Hooks(s).terminal_output(command=cmd, output="consumed bytes=35", returncode=0)
    elapsed = time.monotonic() - start
    assert got is None
    assert 4.5 <= elapsed < 8.0, elapsed
    assert redaction.known_values() == []


def test_bw_password_relearned_with_the_core_session(fresh, tmp_path, monkeypatch):
    bw = tmp_path / "bw"
    bw.write_text("#!/bin/sh\n[ \"$BW_SESSION\" = sess-123 ] || exit 3\n"
                  f"[ \"$1 $2 $3\" = 'get password browser-credentials-test-item' ] && printf '%s\\n' '{FAKE_PW}'\n")
    bw.chmod(bw.stat().st_mode | stat.S_IXUSR)
    from browser_credentials import vault_unlock
    monkeypatch.setattr(vault_unlock, "_core_bitwarden", lambda: None)
    monkeypatch.setattr(vault_unlock, "bw_path", lambda backend: str(bw))
    tokens = {"bitwarden": None}
    monkeypatch.setattr(redaction, "_core_session_token", lambda: tokens["bitwarden"])
    s = svc(fresh)
    cmd = "SESSION=$(bw get password browser-credentials-test-item); fakecurl -u \"user:$SESSION\" x"
    learn_through_hooks(s, cmd)
    assert redaction.known_values() == []  # no session in Hermes: nothing learned
    tokens["bitwarden"] = "sess-123"
    learn_through_hooks(s, cmd)
    assert FAKE_PW in redaction.known_values()


def test_settings_turn_layers_off(fresh, fake_security):
    fake_security.value(FAKE_PW)
    (fresh / ".env").write_text(f"BROWSER_CREDENTIALS_TEST_KEY={FAKE_TOKEN}\n")
    block_cmd = keychain_cmd()
    on = svc(fresh)
    assert on.pre_tool_call("terminal", {"command": block_cmd})["action"] == "block"
    assert redaction.Hooks(on).terminal_output(command="x", output=FAKE_TOKEN, returncode=0) == MASK
    redaction.reset()
    off = svc(fresh, {"intercept_stored_value_reads": False, "redact_stored_values": False})
    assert off.pre_tool_call("terminal", {"command": block_cmd}) is None
    hooks = redaction.Hooks(off)
    assert hooks.terminal_output(command=block_cmd, output=FAKE_PW, returncode=0) is None
    assert hooks.tool_result(tool_name="terminal", args={"command": block_cmd}, result=FAKE_TOKEN) is None
    assert redaction.known_values() == []
    only_guard = svc(fresh, {"redact_stored_values": False})
    assert only_guard.pre_tool_call("terminal", {"command": block_cmd})["action"] == "block"
    assert redaction.Hooks(only_guard).terminal_output(command="x", output=FAKE_TOKEN, returncode=0) is None
    only_mask = svc(fresh, {"intercept_stored_value_reads": False})
    assert only_mask.pre_tool_call("terminal", {"command": block_cmd}) is None
    assert redaction.Hooks(only_mask).terminal_output(command="x", output=FAKE_TOKEN, returncode=0) == MASK


def test_guard_reasons_are_the_six_words():
    assert set(read_guard.REASONS) == {"printed", "var_printed", "to_file", "path", "always", "unparsed"}
