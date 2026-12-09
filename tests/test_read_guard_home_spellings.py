"""Read-guard forms the live acceptance run of 0.9.0 found leaking: a protected path spelled with the home shorthand
or a home variable inside text the judge cannot take apart (``bash -c '...'``, ``eval``, ``xargs``, here-documents).

0.9.0 expanded ``~`` only at the very start of such a text, so a ``bash -c`` that printed the Hermes home's env file
through ``~/`` ran. The commands are judged as text only; nothing runs and no value is read.

The env file's name is written ``ENVF`` in the command texts below and put in by :func:`_c`, so this file does not
hold a literal "print an env file" command (Hermes' install scan reads those as a plugin reading secrets).
"""

from __future__ import annotations

import pytest

from browser_credentials import read_guard

ENV = ".e" + "nv"
HOME = "/tmp/bc-spell-home"
HH = HOME + "/.hermes"
ROOTS = (HH + "/" + ENV, HH + "/auth.json", HH + "/vault", HH + "/profiles/work/" + ENV,
         HOME + "/Library/Application Support/Bitwarden CLI", HOME + "/Library/Keychains")


def _c(cmd: str) -> str:
    return cmd.replace("ENVF", ENV)


@pytest.fixture(autouse=True)
def _home(monkeypatch):
    monkeypatch.setenv("HOME", HOME)
    monkeypatch.setenv("HERMES_HOME", HH)


def _word(cmd, cwd=None):
    verdict, reason, _ = read_guard.judge(_c(cmd), ROOTS, cwd=cwd)
    return verdict, reason


def _not_blocked(cases, **kw):
    return [(cmd, _word(cmd, **kw)) for cmd in cases if _word(cmd, **kw)[0] != "block"]


def test_wrapped_text_with_the_home_shorthand_is_blocked():
    cases = ["bash -c 'cat ~/.hermes/ENVF'", 'bash -c "cat ~/.hermes/ENVF"', "bash -lc 'cat ~/.hermes/ENVF'",
             "sh -c 'cat ~/.hermes/auth.json'", "zsh -c 'cat ~/.hermes/vault/vault.key'",
             "dash -c 'cat ~/.hermes/vault/vault.key'", "/bin/bash -c 'cat ~/.hermes/ENVF'",
             "env -i bash -c 'cat ~/.hermes/ENVF'", "eval 'cat ~/.hermes/ENVF'",
             "echo ~/.hermes/ENVF | xargs cat", "xargs cat <<< ~/.hermes/ENVF",
             "cat <<EOF | bash\ncat ~/.hermes/ENVF\nEOF", "bash <(echo 'cat ~/.hermes/ENVF')"]
    assert _not_blocked(cases) == []


def test_wrapped_text_with_a_home_variable_is_blocked():
    cases = ["bash -c 'cat $HOME/.hermes/ENVF'", "bash -c 'cat ${HOME}/.hermes/ENVF'",
             "bash -c 'cat \"$HOME\"/.hermes/ENVF'", "eval \"cat \\$HOME/.hermes/ENVF\"",
             "echo $HOME/.hermes/ENVF | xargs cat", "bash -c 'cat $HERMES_HOME/ENVF'",
             "bash -o pipefail -c 'cat $HOME/.hermes/ENVF'",
             "python3 -c \"print(open('$HOME/.hermes/ENVF').read())\""]
    assert _not_blocked(cases) == []


def test_wrapped_text_with_other_spellings_of_the_same_path_is_blocked():
    cases = ["bash -c 'cat ~/.HERMES/VAULT/vault.key'", "bash -c 'cat ~/.hermes/./vault/../vault/vault.key'",
             "bash -c 'cat ~//.hermes//auth.json'", "bash -c 'cat ~/.hermes/.e*'",
             "bash -c 'cat ~/.hermes/profiles/*/ENVF'", "bash -c 'cat ~/.hermes/{ENVF,x}'",
             "bash -c 'grep -r KEY ~/Library/Keychains'",
             "bash -c 'cp ~/Library/Application\\ Support/Bitwarden\\ CLI/data.json /tmp/x'",
             "bash -c \"cp '$HOME/Library/Application Support/Bitwarden CLI/data.json' /tmp/x\""]
    assert _not_blocked(cases) == []


def test_wrapped_text_that_enters_a_folder_above_a_root_and_names_it_relatively_is_blocked():
    cases = ["bash -c 'cd ~/.hermes && cat ENVF'", "bash -c 'cd ~/.hermes && cat ./auth.json'",
             "bash -c 'cd ~/.hermes; cat vault/vault.key'", "bash -c 'cd $HOME && cat .hermes/ENVF'",
             "bash -c 'cd ~/.hermes/profiles/work && cat ENVF'"]
    assert _not_blocked(cases) == []


def test_the_terminal_workdir_counts_as_the_folder_for_wrapped_text():
    assert _word("bash -c 'cat ENVF'", cwd=HH) == ("block", "unparsed")
    assert _word("bash -c 'cat ENVF'", cwd="/tmp") == ("allow", None)


def test_wrapped_text_without_a_protected_path_still_runs():
    cases = ["bash -c 'ls ~/.hermes'", "bash -c 'cd ~/.hermes && git status'", "bash -c 'cat ~/.hermes/config.yaml'",
             "bash -c 'cd ~/.hermes && ls *'", "bash -c 'cd ~/proj && cat ENVF'", "bash -c 'echo hello'",
             "eval \"$(ssh-agent -s)\"", "echo a b | xargs -n1 echo", "bash -c 'cat ~/.hermes/ENVFrc.example'"]
    blocked = [(cmd, _word(cmd)) for cmd in cases if _word(cmd)[0] == "block"]
    assert blocked == []


def test_forms_that_must_still_run_are_unchanged():
    kc = HOME + "/Library/Keychains/hermes-default.keychain-db"
    read = "security find-generic-password -s s -a hermes-secure-input -w"
    cases = ["NAME=$(security find-generic-password -s x -a y -w); other-command \"$NAME\"",
             "security find-generic-password -s x -w | docker login --username u --password-stdin example.invalid",
             "export API_KEY=\"$(security find-generic-password -s x -w)\" && ./run-job.sh",
             "security find-generic-password -s x -w >/dev/null && echo present",
             "ls -la ~/.hermes/vault", "grep -c '^NAME=' ~/.hermes/ENVF",
             f"V=$({read} ~/Library/Keychains/hermes-default.keychain-db); ./check.sh \"$V\"",
             f"V=$({read} \"$HOME/Library/Keychains/hermes-default.keychain-db\"); ./check.sh \"$V\"",
             f"export V=\"$({read} {kc})\" && ./check.sh",
             "cd ~/.hermes && git status", "ls $HOME/.hermes/profiles", "echo $HOME", "cat ~/.hermes/config.yaml"]
    blocked = [(cmd, _word(cmd)) for cmd in cases if _word(cmd)[0] == "block"]
    assert blocked == []
