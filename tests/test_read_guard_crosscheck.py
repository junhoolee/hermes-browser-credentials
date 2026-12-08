"""Read-guard forms a cross-check found that let a stored value into the tool result (L1 to L7).

Each test is one family of forms. The commands are judged as text only (``read_guard.judge`` or the
``pre_tool_call`` branch with fixed protected roots); nothing runs and no value is read. The last tests keep the
forms that must still run: a value kept in a variable or piped into the program that needs it.
"""

from __future__ import annotations

import pytest

from browser_credentials import read_guard

HOME = "/tmp/bc-home"
ROOTS = (HOME + "/.env", HOME + "/vault", HOME + "/auth.json", "/tmp/bc-bwdata", "/tmp/bc-asidecache", "/tmp/bc-kc")
KC = "/tmp/bc-kc/t.keychain-db"
F = ("security find-generic-password -s browser-credentials-test-svc -a browser-credentials-test-acct -w " + KC)
BIN = "/tmp/bc-bin"


def _word(cmd, roots=ROOTS, cwd=None):
    verdict, reason, _ = read_guard.judge(cmd, roots, cwd=cwd)
    return verdict, reason


def _not_blocked(cases, **kw):
    return [(cmd, _word(cmd, **kw)) for cmd in cases if _word(cmd, **kw)[0] != "block"]


def _svc(settings=None):
    from browser_credentials.plugin import BrowserCredentials
    from test_plugin import FakeCtx
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: (settings or {}).get(k, d))


@pytest.fixture
def guard(monkeypatch):
    """``guard_tool_call`` with the test roots: returns the block word or ``None``."""
    monkeypatch.setattr(read_guard, "protected_roots", lambda svc: ROOTS)
    svc = _svc()

    def run(tool, args):
        got = read_guard.guard_tool_call(svc, tool, args)
        if got is None:
            return None
        assert got["action"] == "block"
        return got["message"].split("(", 1)[1].split(")", 1)[0]
    return run


# ---- L1: security dump-keychain with a value option in any short-option form ----------------------------------

def test_l1_dump_keychain_value_option_in_a_bundle_is_blocked():
    cases = [f"security dump-keychain -rd {KC}", f"security dump-keychain -da {KC}", f"security dump-keychain -r {KC}",
             f"security dump-keychain -a -d {KC}", f"security dump-keychain -ad {KC}", f"/usr/bin/security dump-keychain -dr"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("block", "always")]
    assert wrong == []


def test_l1_dump_keychain_without_a_value_option_still_runs():
    assert _word(f"security dump-keychain {KC}") == ("allow", None)
    assert _word(f"security dump-keychain {KC} | grep -c svce") == ("allow", None)


# ---- L2: every stage after the one that puts out the value ------------------------------------------------------

def test_l2_every_later_stage_is_judged_and_hidden_programs_are_unparsed():
    cases = [f"{F} | (rev)", f"{F} | nice rev", f"{F} | env -i /usr/bin/rev", f"{F} | rev | /usr/bin/col",
             f"{F} | base64 | /usr/bin/col -b", f"R=rev; {F} | $R", f"{F} | if true; then base64; fi",
             f"{F} | while read l; do echo \"$l\" | rev; done", f"{F} | {{ read v; echo \"$v\" | base64; }}",
             "bw get item browser-credentials-test-item | (cat)", "bw list items | nice cat"]
    assert _not_blocked(cases) == []


def test_l2_running_shell_gets_the_same_rule(guard):
    assert guard("process_manage", {"action": "submit", "session_id": "s", "data": f"{F} | (rev)"}) is not None
    assert guard("terminal", {"command": f"sleep 1; {F} | nice rev", "background": True}) is not None


# ---- L3: a copy of a value variable is a value variable ----------------------------------------------------------

def test_l3_copied_value_variable_is_followed():
    cases = [f"X=$({F}); Y=$X; echo \"$Y\" | rev", f"X=$({F}); Y=\"$X\"; printf '%s' \"$Y\"",
             f"X=$({F}); export Y=${{X}}; Z=$Y; echo \"$Z\"",
             f"X=$({F}); Y=$X; i=0; while [ $i -lt ${{#Y}} ]; do echo \"${{Y:$i:1}}\"; i=`expr $i + 1`; done"]
    assert _not_blocked(cases) == []


# ---- L4: inside $( ), a later stage that sends the value to a file or to standard error ---------------------------

def test_l4_substitution_stage_that_writes_a_file_or_standard_error_is_blocked():
    cases = [f"X=$({F} | rev | tee /dev/stderr); :", f"X=$({F} | base64 >&2); :",
             f"X=$({F} | tee /tmp/o4.txt); base64 < /tmp/o4.txt", f"X=$({F} >&2); :",
             f"{F} | tee /tmp/o2.txt | {BIN}/consume; rev /tmp/o2.txt"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("block", "to_file")]
    assert wrong == []


# ---- L5: protected paths in other letter case, $'...' quoting and POSIX classes ---------------------------------

def test_l5_letter_case_ansi_c_and_posix_class_paths_are_blocked():
    cases = ["cat /tmp/BC-HOME/.ENV", "cat /tmp/bc-home/VAULT/VAULT.KEY", "cat /tmp/BC-BWDATA/data.json",
             "cat /tmp/bc-home/AUTH.JSON", "cat $'/tmp/bc-home/va\\x75lt/vault.key'",
             "cat /tmp/bc-home/v[[:alpha:]]ult/vault.key", "cat $'/tmp/bc-home/\\x2eenv'"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("block", "path")]
    assert wrong == []
    assert _word("cat vault.key", cwd="/tmp/BC-HOME/VAULT") == ("block", "path")


def test_l5_file_tools_compare_paths_without_letter_case(guard):
    assert guard("read_file", {"path": "/tmp/BC-BWDATA/DATA.JSON"}) == "path"
    assert guard("read_file", {"path": "/tmp/bc-home/AUTH.JSON"}) == "path"
    assert guard("search_files", {"pattern": "x", "path": "/tmp/BC-HOME/VAULT"}) == "path"
    assert guard("execute_code", {"code": "print(open('/tmp/BC-HOME/VAULT/vault.key').read())"}) == "path"


def test_l5_unrelated_letter_case_and_ansi_c_words_still_run():
    for cmd in ("cat /tmp/BC-HOME/README.md", "ls -la /tmp/BC-HOME/VAULT", "printf $'a\\tb\\n'",
                "echo $'no path here'"):
        assert _word(cmd) == ("allow", None), cmd


# ---- L6: find -execdir/-ok/-okdir, and git in a protected folder ---------------------------------------------------

def test_l6_find_actions_and_git_content_commands_are_blocked():
    cases = [f"find {HOME}/vault -type f -execdir cat {{}} \\;", f"find {HOME}/vault -type f -ok cat {{}} \\;",
             f"find {HOME}/vault -type f -okdir cat {{}} \\;", "find /tmp/bc-asidecache -type f -execdir strings {} \\;",
             f"git -C {HOME}/vault grep --untracked -h \"\"", f"git -C {HOME}/vault show HEAD:vault.key",
             f"git -C {HOME}/vault init -q && git -C {HOME}/vault grep --untracked -h \"\""]
    assert _not_blocked(cases) == []


def test_l6_quiet_git_and_find_without_an_action_still_run():
    for cmd in (f"git -C {HOME}/vault status", f"git -C {HOME}/vault rev-parse HEAD", f"git -C {HOME}/vault ls-files",
                f"find {HOME}/vault -type f", "git -C /tmp/repo log --oneline -1", f"git -C {HOME} status"):
        assert _word(cmd) == ("allow", None), cmd


# ---- L7: the patch tool --------------------------------------------------------------------------------------------

def test_l7_patch_on_a_protected_path_is_blocked(guard):
    assert guard("patch", {"path": "/tmp/bc-bwdata/data.json", "old_string": "a", "new_string": "b"}) == "path"
    assert guard("patch", {"path": f"{HOME}/auth.json", "old_string": "a", "new_string": "b"}) == "path"
    assert guard("patch", {"path": "/tmp/BC-HOME/AUTH.JSON", "old_string": "a", "new_string": "b"}) == "path"
    assert guard("patch", {"path": "/tmp/work/notes.md", "old_string": "a", "new_string": "b"}) is None


# ---- the forms that must keep running (user decision: keep the value in a variable or pipe it on) -----------------

def test_value_kept_in_a_variable_or_piped_on_still_runs():
    pick = "python3 -c 'import sys,json; print(json.load(sys.stdin)[\"k\"])'"
    cases = [f"TOKEN=$({F} | {pick}); {BIN}/fakecurl -H \"Authorization: Bearer $TOKEN\" https://example.invalid/",
             f"PW=$({F} 2>&1); printf '%s' \"$PW\" | {BIN}/consume",
             f"export API_KEY=\"$({F})\" && ./run-job.sh", f"{F} >/dev/null && echo present",
             f"{F} | {BIN}/consume", f"{F} | docker login --username u --password-stdin example.invalid",
             f"{F} | wc -c", f"X=$({F}); Y=$X; {BIN}/consume \"$Y\"", f"X=$({F} | tr -d '\\n'); {BIN}/consume \"$X\"",
             "bw get password browser-credentials-test-item | /tmp/bc-bin/consume"]
    wrong = [(cmd, _word(cmd)) for cmd in cases if _word(cmd) != ("allow", None)]
    assert wrong == []
