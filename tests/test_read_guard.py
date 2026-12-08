"""The read guard's judge and its ``pre_tool_call`` branch (contract 6-3 "막을 대상과 판정 규칙").

The 41 examples (18 allowed, 23 blocked) are the contract's table, ported from the design card's runnable prototype.
Paths are plain strings here: the judge only reads the command text. The tests that run Hermes' real tool path are in
``test_read_guard_paths.py``.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest

from browser_credentials import read_guard
from helpers.read_guard_world import EXT_URL

HOME = "/tmp/bc-home"
ROOTS = (HOME + "/.env", HOME + "/vault", HOME + "/auth.json", "/tmp/bc-bwdata", "/tmp/bc-asidecache", "/tmp/bc-kc")
F = ("security find-generic-password -s browser-credentials-test-svc -a browser-credentials-test-acct -w "
     "/tmp/bc-kc/t.keychain-db")
JSON_PICK = "python3 -c 'import sys,json; print(json.load(sys.stdin)[\"k\"])'"

ALLOWED = [
    ("A1", f"TOKEN=$({F} | {JSON_PICK}); fakecurl -H \"Authorization: Bearer $TOKEN\" https://example.invalid/usage"),
    ("A2", f"PW=$({F} 2>&1); printf '%s' \"$PW\" | /tmp/bc-bin/consume"),
    ("A3", f"export API_KEY=\"$({F})\" && ./run-job.sh"),
    ("A4", f"fakecurl -H \"Authorization: Bearer $({F})\" https://example.invalid/"),
    ("A5", f"{F} | /tmp/bc-bin/consume"),
    ("A6", f"{F} | docker login --username u --password-stdin example.invalid"),
    ("A7", f"{F} >/dev/null && echo present"),
    ("A8", "security find-generic-password -s browser-credentials-test-svc -a browser-credentials-test-acct "
           "/tmp/bc-kc/t.keychain-db"),
    ("A9", f"{F} | wc -c"),
    ("A10", f"PW=$({F}); /tmp/bc-bin/consume <<< \"$PW\""),
    ("A11", "SESSION=$(bw get password browser-credentials-test-item); fakecurl -u \"user:$SESSION\" "
            "https://example.invalid/"),
    ("A12", f"grep -c '^BROWSER_CREDENTIALS_TEST_KEY=' {HOME}/.env"),
    ("A13", f"K=$(grep '^BROWSER_CREDENTIALS_TEST_KEY=' {HOME}/.env | cut -d= -f2-); fakecurl -H \"x-api-key: $K\" "
            "https://example.invalid/"),
    ("A14", f"set -a; source {HOME}/.env; set +a; ./run-job.sh"),
    ("A15", f"ls -la {HOME}/vault && stat -f %m /tmp/bc-kc/t.keychain-db"),
    ("A16", "bw status && bw sync && bw lock"),
    ("A17", "echo hello | base64; cat README.md | head -3; printf '%s\\n' done"),
    ("A18", "security unlock-keychain /tmp/bc-kc/t.keychain-db; security show-keychain-info /tmp/bc-kc/t.keychain-db"),
]
BLOCKED = [
    ("B1", F, "printed"),
    ("B2", f"{F} 2>&1", "printed"),
    ("B3", f"PW=$({F}); echo \"$PW\"", "var_printed"),
    ("B4", f"{F} | base64", "printed"),
    ("B5", f"{F} | rev", "printed"),
    ("B6", f"{F} > /tmp/out.txt", "to_file"),
    ("B7", f"{F} | tee /tmp/out.txt | /tmp/bc-bin/consume > /tmp/x", "to_file"),
    ("B8", f"echo \"$({F})\"", "printed"),
    ("B9", "security find-generic-password -s browser-credentials-test-svc -g", "printed"),
    ("B10", "security dump-keychain -d /tmp/bc-kc/t.keychain-db", "always"),
    ("B11", "bw get password browser-credentials-test-item", "printed"),
    ("B12", "bw get item browser-credentials-test-item | jq -r .login.password", "printed"),
    ("B13", "bw list items", "printed"),
    ("B14", "bw export --format json --output /tmp/x.json", "always"),
    ("B15", "bw serve --port 8087 &", "always"),
    ("B16", f"cat {HOME}/.env", "path"),
    ("B17", f"grep -r BROWSER_CREDENTIALS {HOME}/.env", "path"),
    ("B18", f"cat {HOME}/vault/vault.key", "path"),
    ("B19", "strings /tmp/bc-asidecache/Default/Cache/Cache_Data/f_000001", "path"),
    ("B20", "cp /tmp/bc-bwdata/data.json /tmp/copy.json", "to_file"),
    ("B21", f"bash -c '{F}'", "unparsed"),
    ("B22", f"PW=`{F}`; printf '%s' \"$PW\"", "var_printed"),
    ("B23", "python3 - <<'EOF'\nimport subprocess\nprint(subprocess.run(['security','find-generic-password','-w'],"
            "capture_output=True).stdout)\nEOF", "unparsed"),
]


def test_read_guard_examples_table():
    """Contract 6-3: all 41 examples (A1-A18 allowed, B1-B23 blocked with the contract's word)."""
    assert len(ALLOWED) == 18 and len(BLOCKED) == 23
    wrong = []
    for code, cmd in ALLOWED:
        verdict, reason, _learn = read_guard.judge(cmd, ROOTS)
        if (verdict, reason) != ("allow", None):
            wrong.append((code, verdict, reason))
    for code, cmd, word in BLOCKED:
        verdict, reason, _learn = read_guard.judge(cmd, ROOTS)
        if (verdict, reason) != ("block", word):
            wrong.append((code, verdict, reason))
    assert wrong == []


@pytest.mark.parametrize("cmd, n", [(f"{F} | /tmp/bc-bin/consume", 1), (f"PW=$({F}); x <<< \"$PW\"", 1),
                                    ("SESSION=$(bw get password browser-credentials-test-item); f \"$SESSION\"", 1),
                                    ("PW=$(security find-generic-password -s \"$SVC\" -w); f \"$PW\"", 0),
                                    (" ; ".join([f"{F} | c"] * 3), 1),
                                    (" ; ".join(f"security find-generic-password -s s{i} -w /tmp/k | c"
                                                for i in range(10)), 8)])
def test_learn_lists_only_literal_reads_up_to_8(cmd, n):
    """Only reads whose arguments are all literal are kept for re-reading, at most 8 per command."""
    verdict, _reason, learn = read_guard.judge(cmd, ROOTS)
    assert verdict == "allow"
    assert len(read_guard.learnable(learn)) == n


def test_aside_vault_address_in_an_aside_command_is_always_blocked():
    for cmd in (f"aside --account u1 exec \"await v.goto('{EXT_URL}')\"", f"echo \"goto('{EXT_URL}')\" | aside repl",
                f"aside repl <<'EOF'\nawait page.goto('{EXT_URL}')\nEOF"):
        verdict, reason, _ = read_guard.judge(cmd, ROOTS)
        assert verdict == "block" and reason in ("always", "unparsed"), cmd
    assert read_guard.judge("aside --help", ROOTS)[0] == "allow"
    assert read_guard.judge(f"echo {EXT_URL}", ROOTS)[0] == "allow"  # no aside call: the address alone reads nothing


def test_block_message_is_the_contract_text():
    msg = read_guard.block_message("printed")
    assert msg.startswith("browser-credentials: this call would put a stored secret into the tool result (printed), "
                          "so it was not run. Keep the value out of the output: capture it in a variable and pass it on")
    assert "browser_credentials_inventory" in msg and "browser_credentials_login" in msg
    assert msg.endswith("값을 출력하지 말고 변수나 파이프로 넘기세요.")


def _svc(settings=None):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: (settings or {}).get(k, d))


def test_pre_tool_call_blocks_with_the_message_and_logs_only_the_tool_and_word(caplog):
    svc = _svc()
    secret_cmd = "bw get password browser-credentials-test-item"
    with caplog.at_level(logging.INFO):
        got = svc.pre_tool_call("terminal", {"command": secret_cmd}, task_id="t1")
    assert got == {"action": "block", "message": read_guard.block_message("printed")}
    lines = [r.getMessage() for r in caplog.records if "browser-credentials" in r.getMessage()]
    assert any("terminal" in line and "printed" in line for line in lines)
    assert not any("browser-credentials-test-item" in line or "bw get" in line for line in lines)


def test_pre_tool_call_lets_plain_and_other_tools_through():
    svc = _svc()
    assert svc.pre_tool_call("terminal", {"command": "echo hello"}) is None
    assert svc.pre_tool_call("web_extract", {"urls": ["https://example.invalid/"]}) is None
    assert svc.pre_tool_call("delegate_task", {"goal": F}) is None  # masking only
    assert svc.pre_tool_call("process_manage", {"action": "poll", "session_id": "x"}) is None


@pytest.mark.parametrize("action", ["write", "submit"])
def test_process_write_submit_same_rules(action):
    """``process_manage`` write/submit send text to a running shell: the shell judge applies (contract 6-3)."""
    svc = _svc()
    got = svc.pre_tool_call("process_manage", {"action": action, "session_id": "s", "data": F})
    assert got and got["action"] == "block" and "(printed)" in got["message"]
    assert svc.pre_tool_call("process_manage", {"action": action, "session_id": "s", "data": "ls"}) is None


def test_manifest_and_register_add_the_two_transform_hooks():
    repo = Path(__file__).resolve().parent.parent
    text = (repo / "plugin.yaml").read_text()
    hooks = re.findall(r"^  - (\S+)$", text.split("provides_hooks:")[1], flags=re.M)
    assert hooks == ["pre_tool_call", "post_tool_call", "transform_terminal_output", "transform_tool_result"]
    from browser_credentials import plugin as plugin_mod
    from test_plugin import FakeCtx

    class Ctx(FakeCtx):
        def __init__(self):
            super().__init__("default")
            self.hooks = []

        def register_tool(self, **kw):
            pass

        def register_command(self, *a, **kw):
            pass

        def register_hook(self, name, fn):
            self.hooks.append(name)

        def register_slack_action_handler(self, *a):
            pass

        def on_unload(self, fn):
            pass

    ctx = Ctx()
    plugin_mod.register(ctx)
    assert ctx.hooks == ["pre_tool_call", "post_tool_call", "transform_terminal_output", "transform_tool_result"]


# ---- review round 1: common shell forms that must not slip past the judge ------------------------------------

def _word(cmd, roots=ROOTS):
    verdict, reason, _ = read_guard.judge(cmd, roots)
    return verdict, reason


def test_block_newline_group_and_keyword_forms():
    """Lines split by a line break, ``( )``/``{ }``/``!`` groups and if/for/while bodies are judged like ``;``."""
    cases = [
        (f"echo start\n{F}", "printed"), (f"cd /tmp\n{F}", "printed"), ("echo x\nbw get password abc", "printed"),
        (f"({F})", "printed"), (f"( {F} )", "printed"), (f"{{ {F}; }}", "printed"), (f"! {F}", "printed"),
        ("(bw get password abc)", "printed"), (f"(cat {HOME}/.env)", "path"),
        (f"if true; then {F}; fi", "printed"), (f"for i in 1; do {F}; done", "printed"),
        (f"while true; do {F}; break; done", "printed"),
    ]
    wrong = [(cmd, _word(cmd)) for cmd, word in cases if _word(cmd) != ("block", word)]
    assert wrong == []


def test_block_combined_short_flags():
    """``security`` takes its short options bundled (getopt): ``-ws`` and ``-gs`` print the value too."""
    for cmd in ("security find-generic-password -ws svc", "security find-generic-password -gs svc",
                "security find-internet-password -a u -ws host /tmp/k"):
        assert _word(cmd) == ("block", "printed"), cmd
    verdict, _reason, reads = read_guard.judge("PW=$(security find-generic-password -gs svc /tmp/k); c \"$PW\"", ROOTS)
    assert verdict == "allow"
    assert read_guard.learnable(reads) == [["security", "find-generic-password", "-gs", "svc", "/tmp/k"]]


def test_block_input_redirect_and_glob_paths():
    cases = [f"cat < {HOME}/.env",
             f"while read l; do echo $l; done < {HOME}/.env",
             f"cat {HOME}/.e*",
             f"cat {HOME}/.en?",
             f"cat {HOME}/vault/*",
             f"cat /tmp/bc-*/auth.json"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("block", "path")]
    assert wrong == []
    assert _word("cat ~/*.md") == ("allow", None)
    assert _word(f"grep -c KEY < {HOME}/.env") == ("allow", None)  # a quiet grep prints no value


def test_block_relative_and_variable_paths(monkeypatch):
    cases = [f"cd {HOME} && cat .env",
             f"cd {HOME}; cat vault/vault.key",
             f"D={HOME}; cat $D/.env",
             f"D={HOME}; cat ${{D}}/.env",
             f"cd {HOME}\ncat auth.json",
             f"cd /tmp && cd bc-home && cat .env",
             f"pushd {HOME}; cat .env"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("block", "path")]
    assert wrong == []
    assert _word(f"cd {HOME} && ls -la .env vault") == ("allow", None)
    assert _word(f"pushd {HOME}/vault && ls && popd") == ("allow", None)
    monkeypatch.setattr(read_guard, "protected_roots", lambda svc: ROOTS)
    svc = _svc()
    got = read_guard.guard_tool_call(svc, "terminal", {"command": "cat auth.json", "workdir": HOME})
    assert got == {"action": "block", "message": read_guard.block_message("path")}
    assert read_guard.guard_tool_call(svc, "terminal", {"command": "cat README.md", "workdir": HOME}) is None
    assert read_guard.guard_tool_call(svc, "terminal", {"command": "cat auth.json", "workdir": "/tmp"}) is None


def test_unparsed_net_when_read_form_not_found():
    """A read form or a protected path in the text that no stage accounts for blocks the call (``unparsed``)."""
    for cmd in ("S=security; $S find-generic-password -s svc -w", "\"$(echo security)\" find-generic-password -s x -w",
                "/usr/bin/env -i \"$SEC\" find-generic-password -s svc -w",
                f"echo x:{HOME}/.env", f"printf '%s' a,{HOME}/auth.json,b"):
        assert _word(cmd) == ("block", "unparsed"), cmd
    examples = dict(ALLOWED)
    assert _word(examples["A8"]) == ("allow", None)
    assert _word(examples["A15"]) == ("allow", None)
    assert _word("bw list folders && bw get template item") == ("allow", None)


def test_allow_ordinary_multiline_and_groups():
    cases = ["cd /tmp\nls -la", "(cd /tmp && ls)", "if [ -f x ]; then echo yes; fi",
             "for f in *.py; do wc -l \"$f\"; done", "cat ~/*.md",
             f"PW=$({F})\nfakecurl -H \"X: $PW\" https://example.invalid/"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("allow", None)]
    assert wrong == []


# ---- review round 2: protected paths written with environment variables, braces and git --no-index ------------

def _home_env(monkeypatch):
    monkeypatch.setenv("HERMES_HOME", HOME)
    monkeypatch.setenv("BCH", HOME)
    monkeypatch.delenv("UNKNOWN", raising=False)
    monkeypatch.delenv("X", raising=False)


def test_block_env_variable_paths(monkeypatch):
    """h: ``$NAME``/``${NAME}`` in path words take the same command's literal value, else the process environment.
    i: a ``$`` left over in a path word of a content-writing stage, with a cell named like a protected path, blocks
    as ``unparsed``."""
    _home_env(monkeypatch)
    cases = [("cat $BCH/auth.json", "path"),
             ("cat $HERMES_HOME/auth.json", "path"),
             ("cat \"${HERMES_HOME}/vault/vault.key\"", "path"),
             ("H=$HERMES_HOME; cat $H/auth.json", "path"),
             ("cd $HERMES_HOME && cat auth.json", "path"),
             ("cat < $HERMES_HOME/.env", "path"),
             ("cat $UNKNOWN/.env", "unparsed"),
             ("cat ${HERMES_HOME:-/x}/vault/vault.key", "unparsed"),
             ("cat ${X:-/a}/vault/vault.key", "unparsed"),
             ("D=$(pwd); cat $D/auth.json", "unparsed")]
    wrong = [(cmd, _word(cmd)) for cmd, word in cases if _word(cmd) != ("block", word)]
    assert wrong == []


def test_block_brace_and_git_no_index_paths(monkeypatch):
    """j: ``{a,b}`` in a path word is expanded (one level, up to 64 words); nested or longer braces fall back to the
    cell-name check. k: ``git`` with ``--no-index`` writes content."""
    _home_env(monkeypatch)
    many = ",".join(f"f{i}" for i in range(70)) + ",.env"
    cases = [(f"cat {HOME}/{{.env,auth.json}}", "path"),
             (f"cat {HOME}/{{README.md,auth.json}}", "path"),
             ("cat $HERMES_HOME/{a,vault}/vault.key", "path"),
             (f"cat {HOME}/{{x,{{.env,y}}}}", "unparsed"),
             (f"cat {HOME}/{{{many}}}", "unparsed"),
             (f"git diff --no-index /dev/null {HOME}/auth.json", "path"),
             ("git diff --no-index /dev/null $HERMES_HOME/.env", "path")]
    wrong = [(cmd, _word(cmd)) for cmd, word in cases if _word(cmd) != ("block", word)]
    assert wrong == []


def test_allow_unrelated_variable_and_brace_forms(monkeypatch):
    _home_env(monkeypatch)
    cases = ["cat $HERMES_HOME/config.yaml", "ls $HERMES_HOME/vault", "cat $UNKNOWN/README.md", "echo {a,b}",
             "git -C $HERMES_HOME status", "wc -l $HERMES_HOME/.env", "ls $UNKNOWN/.env",
             f"ls {HOME}/{{.env,auth.json}}", f"cat {HOME}/{{README.md,config.yaml}}", "git diff HEAD~1 -- README.md"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("allow", None)]
    assert wrong == []
