"""Stop tool calls that would put a stored secret into the tool result (contract 6-3, the first layer).

``guard_tool_call`` runs at the top of the plugin's ``pre_tool_call``. It judges the text of a tool call before Hermes
runs it and returns ``{"action": "block", "message": ...}`` for a call whose result would hold a stored value, else
``None``. The judge reads only the call's text: it does not open script files and it does not follow what a program
does with a value it was handed. The second layer (:mod:`.redaction`) masks known values in every result.

When the judge is unsure it leans this way: a command that holds a read form it cannot take apart is blocked; a
command with no read form it can see is let through (masking still applies); a command that keeps the value in a
variable or hands it to another program is let through.

Which tools are judged (contract 6-3 "판정하는 도구"):

- ``terminal`` (foreground and background): the shell judge on ``command``.
- ``execute_code``: blocked when the code text holds a read form or a protected path, even when the code keeps the
  value in a variable (code cannot be taken apart like a shell line). Calls the code makes through ``hermes_tools``
  come back through ``pre_tool_call`` and are judged on their own.
- ``read_file`` and ``patch``: blocked when ``path`` is a protected path or under one (``patch`` answers with the
  changed lines of the file).
- ``search_files``: blocked when the starting ``path`` is a protected path or under one (a search of a folder that
  holds a protected path, such as the whole home, is masked instead).
- ``process_manage`` ``write`` and ``submit``: the shell judge on ``data``.
- ``browser_exec`` and ``browser_cdp``: blocked when the call holds the Aside vault extension's id.

The block words are :data:`REASONS`. A blocked call is logged as one line with the tool name and the word only.
"""

from __future__ import annotations

import fnmatch
import glob
import hashlib
import json
import logging
import os
import re
import shlex
from pathlib import Path
from typing import Any, Iterable, Optional

log = logging.getLogger(__name__)

SETTING_INTERCEPT = "intercept_stored_value_reads"
SETTING_REDACT = "redact_stored_values"
REASONS = ("printed", "var_printed", "to_file", "path", "always", "unparsed")
MAX_READS_PER_COMMAND = 8

# The Aside vault extension (aside.POPUP_URL): its pages show the vault's values.
EXT_ID = "clcdgiameigmljcbkkcbjiljinmfkncl"

BLOCK_MESSAGE = ("browser-credentials: this call would put a stored secret into the tool result ({reason}), so it was "
                 "not run. Keep the value out of the output: capture it in a variable and pass it on "
                 "(NAME=$(security find-generic-password ... -w); other-command \"$NAME\"), pipe it straight into the "
                 "program that needs it, or let a script file read it itself (write that file with the file-writing "
                 "tool, not through a here-document or bash -c, whose text is judged like this call). To see what "
                 "is stored without values "
                 "call browser_credentials_inventory; to sign in with a saved login call browser_credentials_login. "
                 "값을 출력하지 말고 변수나 파이프로 넘기세요.")

# Programs that write what they are given (contract "출력 명령 목록"). Anything else is taken to use the value.
PRINTERS = frozenset({
    "echo", "printf", "print", "cat", "tee", "head", "tail", "less", "more", "base64", "xxd", "od", "hexdump", "rev",
    "tr", "sed", "awk", "cut", "grep", "egrep", "fgrep", "rg", "sort", "uniq", "fold", "fmt", "nl", "strings", "jq",
    "yq", "python", "python3", "perl", "ruby", "node", "column", "paste", "tac", "iconv", "openssl", "gzip", "zcat",
    "zstd", "bat", "pbpaste", "dd", "expand", "cmp", "diff", "open", "vim", "nano"})
# Programs that copy or send a protected path somewhere else.
COPIERS = frozenset({"cp", "mv", "rsync", "scp", "tar", "zip", "ditto", "ln", "install", "curl", "nc", "sftp"})
# Programs that take a protected path without writing its content (contract "내용을 내지 않는 명령").
META_ONLY = frozenset({"ls", "stat", "test", "[", "du", "file", "mkdir", "chmod", "chown", "find", "touch", "source",
                       ".", "security", "bw", "aside", "hermes", "cd", "pushd", "wc", "shasum", "md5", "sha256sum", "git"})
GREPS = frozenset({"grep", "egrep", "fgrep", "rg"})
WRAP = frozenset({"command", "exec", "sudo", "env", "nohup", "time", "builtin", "noglob"})
# Programs that run another program named after them: in a stage after a read the real program is hidden.
PREFIXES = frozenset({"nice", "caffeinate", "stdbuf", "arch", "timeout", "gtimeout", "unbuffer", "script", "taskpolicy",
                      "ionice", "chroot", "doas"})
# find actions that run a program on each file found.
FIND_ACTIONS = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete"})
# git sub-commands that put out no file content: the only ones let through on a protected folder.
GIT_QUIET = frozenset({"status", "rev-parse", "ls-files"})
# git options that take the next word as their value.
GIT_VALUE_OPTS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace"})
ANSI_C = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S)
POSIX_CLASS = re.compile(r"\[\[:[a-z]+:\]\]")
DECL = frozenset({"export", "local", "declare", "readonly", "typeset"})
ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)
SUB = "__BCSUB%d__"
SUB_RE = re.compile(r"__BCSUB(\d+)__")
# A read form somewhere in a text (used when the text cannot be taken apart).
SIG = re.compile(r"find-(?:generic|internet)-password|dump-keychain|(?:^|[\s;|&(/])bw\s+(?:get|list|export|unlock|serve)\b")
# The same in program code: bw called with a list of words.
CODE_SIG = re.compile(r"""["'](?:[^"'\s]*/)?bw["']\s*,\s*["'](?:get|list|export|unlock|serve)["']""")
UNMODELED = re.compile(r"<<-?\s*['\"\\]?[A-Za-z_]|\beval\b|\b(?:ba|z|da)?sh\s+-[a-z]*c\b|\bxargs\b|<\(|>\(")
QUIET_GREP = re.compile(r"^-[a-zA-Z]*[cqlL][a-zA-Z]*$|^--(?:count|quiet|silent|files-with-matches|files-without-match)$")
ASIDE_CALL = re.compile(r"(?:^|[\s;|&(/'\"])aside(?:\s|$)")
EXT_SETTINGS_PART = os.sep + os.path.join("Local Extension Settings", EXT_ID)
# Words in the command position that start a group or a compound command: the next word is the program.
KEYWORDS = frozenset({"!", "if", "then", "elif", "else", "do", "while", "until", "{", "}"})
# The net (review round 1, g): read forms counted in the raw text, to compare with the reads the judge found.
KC_TEXT = re.compile(r"find-(?:generic|internet)-password\b([^;|&\n()`]*)")
KC_PRINT_OPT = re.compile(r"(?:^|[\s\"'])-(?!-)[A-Za-z]*[wg]")
BW_TEXT = re.compile(r"(?:^|[\s;|&(/'\"`])bw\s+(?:get\s+(?:password|item|totp|notes|attachment|send)|"
                     r"list\s+(?:items|sends)|export|serve|unlock)\b")
VAR_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
GLOB_CHARS = frozenset("*?[")


class Unparsed(Exception):
    """The command holds a form the judge does not take apart."""


def block_message(reason: str) -> str:
    return BLOCK_MESSAGE.format(reason=reason)


# ---- the shell judge (contract 6-3 "셸 판정 순서") ------------------------------------------------------------

def extract_subs(cmd: str) -> tuple[str, list[str]]:
    """Step 1: every ``$( ... )`` and backtick part becomes a placeholder; returns (outer text, [inner texts])."""
    out, subs, i, n, quote = [], [], 0, len(cmd), None
    while i < n:
        c = cmd[i]
        if quote == "'":
            out.append(c)
            quote = None if c == "'" else quote
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            out.append(cmd[i:i + 2])
            i += 2
            continue
        if c == "'" and quote is None:
            quote = "'"
        elif c == '"':
            quote = None if quote == '"' else '"'
        elif c == "$" and cmd[i + 1:i + 3] == "((":
            raise Unparsed()
        elif c == "$" and cmd[i + 1:i + 2] == "(":
            depth, j, q2 = 1, i + 2, None
            while j < n and depth:
                d = cmd[j]
                if q2:
                    q2 = None if d == q2 else q2
                elif d in "'\"":
                    q2 = d
                elif d == "(":
                    depth += 1
                elif d == ")":
                    depth -= 1
                j += 1
            if depth:
                raise Unparsed()
            subs.append(cmd[i + 2:j - 1])
            out.append(SUB % (len(subs) - 1))
            i = j
            continue
        elif c == "`":
            j = cmd.find("`", i + 1)
            if j < 0:
                raise Unparsed()
            subs.append(cmd[i + 1:j])
            out.append(SUB % (len(subs) - 1))
            i = j + 1
            continue
        out.append(c)
        i += 1
    if quote:
        raise Unparsed()
    return "".join(out), subs


def lines_to_separators(text: str) -> str:
    """A line break outside quotes ends a pipeline like ``;`` (after ``|``, ``&&``, ``||``, ``;`` or ``(`` it is a
    space); a backslash before a line break joins the lines; a ``#`` comment is dropped up to the line break."""
    out: list[str] = []
    quote, last, i, n = None, "", 0, len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            out.append(c)
            quote = None if c == "'" else quote
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            if text[i + 1] == "\n" and quote is None:
                i += 2
                continue
            out.append(text[i:i + 2])
            last = text[i + 1]
            i += 2
            continue
        if quote == '"':
            out.append(c)
            quote = None if c == '"' else quote
            i += 1
            continue
        if c in "'\"":
            quote = c
        elif c == "#" and (not out or out[-1][-1:] in " \t\n;|&()"):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif c == "\n":
            out.append(" " if last in ("", "|", "&", ";", "(") else ";")
            last = ";" if out[-1] == ";" else last
            i += 1
            continue
        out.append(c)
        if not c.isspace():
            last = c
        i += 1
    return "".join(out)


def _split_parens(toks: list[str]) -> list[str]:
    """``shlex`` joins a run of punctuation into one token (``);``): give each ``(`` and ``)`` its own token."""
    out: list[str] = []
    for t in toks:
        if t and ("(" in t or ")" in t) and set(t) <= set(";&|<>()"):
            out.extend(re.findall(r"[()]|[^()]+", t))
        else:
            out.append(t)
    return out


def stages_of(text: str) -> list[list[dict]]:
    """Step 2: pipelines split on ``;`` ``&&`` ``||`` ``&``, a line break, ``(`` and ``)``; stages split on ``|``. A
    stage is ``{"argv", "assigns", "out" (where standard output is sent, or None), "herestr" (the ``<<<`` word, or
    None), "inputs" (the ``<`` words)}``. Group and compound-command words (:data:`KEYWORDS`) before the program are
    dropped like ``command``."""
    lex = shlex.shlex(lines_to_separators(text), posix=True, punctuation_chars=";&|<>()")
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        toks = _split_parens(list(lex))
    except ValueError:
        raise Unparsed() from None

    def new() -> dict:
        return {"argv": [], "assigns": [], "out": None, "herestr": None, "inputs": [], "kw": False}

    pipelines: list[list[dict]] = []
    cur: list[dict] = []
    st, i = new(), 0
    while i < len(toks):
        t = toks[i]
        if t in (";", "&&", "||", "&", ";;", "(", ")", ";&", ";;&"):
            cur.append(st)
            pipelines.append(cur)
            cur, st = [], new()
        elif t in ("|", "|&"):
            cur.append(st)
            st = new()
        elif t in (">", ">>", ">|", "&>", "&>>"):
            # "2>" arrives as the word "2" then ">": a trailing 2 is standard error, not output
            fd = st["argv"].pop() if st["argv"] and st["argv"][-1] in ("1", "2") else "1"
            target = toks[i + 1] if i + 1 < len(toks) else ""
            if target == "&":  # 2>&1
                i += 1
            elif fd != "2" or t.startswith("&"):
                st["out"] = target
            i += 1
        elif t == ">&":
            # "N>&M" arrives as "N", ">&", "M": standard output sent to standard error is written out like a file
            fd = st["argv"].pop() if st["argv"] and st["argv"][-1] in ("1", "2") else "1"
            target = toks[i + 1] if i + 1 < len(toks) else ""
            if fd == "1" and target != "1":
                st["out"] = "/dev/stderr" if target == "2" else target
            i += 1
        elif t == "<<<":
            st["herestr"] = toks[i + 1] if i + 1 < len(toks) else ""
            i += 1
        elif t in ("<", "<<"):
            if t == "<" and i + 1 < len(toks):
                st["inputs"].append(toks[i + 1])
            i += 1
        else:
            st["argv"].append(t)
        i += 1
    cur.append(st)
    pipelines.append(cur)
    for p in pipelines:
        for s in p:
            while s["argv"] and (ASSIGN.match(s["argv"][0]) or s["argv"][0] in WRAP | DECL | KEYWORDS):
                w = s["argv"].pop(0)
                if ASSIGN.match(w):
                    s["assigns"].append(w)
                elif w in KEYWORDS:
                    s["kw"] = True
    return [p for p in pipelines if any(s["argv"] or s["assigns"] for s in p)]


def _norm(path: str) -> str:
    return os.path.normpath(os.path.expanduser(path.replace("${HOME}", "~").replace("$HOME", "~")))


def _glob_hits(path: str, roots: Iterable[str]) -> set:
    """Roots a glob word may name: split both on ``/`` and match cell by cell; every cell of the root must match.
    Letter case is not compared (the Mac's disk does not compare it), and a POSIX class such as ``[[:alpha:]]``
    counts as any one character."""
    wp = POSIX_CLASS.sub("?", path).casefold().split(os.sep)
    hits = set()
    for r in roots:
        rp = r.casefold().split(os.sep)
        if len(wp) >= len(rp) and all(fnmatch.fnmatchcase(rp[k], wp[k]) for k in range(len(rp))):
            hits.add(r)
    return hits


def root_hits(path: str, roots: Iterable[str]) -> set:
    """The protected roots ``path`` is, or is under (as written, with links followed, and as a glob pattern). Letter
    case is not compared: on the Mac's disk ``~/.hermes/VAULT`` is ``~/.hermes/vault``."""
    if not path:
        return set()
    roots = tuple(roots)
    p = _norm(path)
    forms = {p}
    try:
        forms.add(os.path.realpath(p))
    except (OSError, ValueError):
        pass
    hits = set()
    for f in (f.casefold() for f in forms):
        if (EXT_SETTINGS_PART + os.sep).casefold() in f + os.sep:
            hits.add(EXT_SETTINGS_PART)
        for r in roots:
            rf = r.casefold()
            if f == rf or f.startswith(rf.rstrip(os.sep) + os.sep):
                hits.add(r)
    if GLOB_CHARS & set(p):
        hits |= _glob_hits(p, roots)
    return hits


def under(path: str, roots: Iterable[str]) -> bool:
    """``path`` is a protected path or under one."""
    return bool(root_hits(path, roots))


def _new_ctx(cwd: Optional[str] = None) -> dict:
    """What the judge knows while it walks one command: the folder (``cd`` / ``workdir``), the literal variables,
    the reads it found and the protected roots its stages named (for the net)."""
    return {"cwd": _norm(cwd) if isinstance(cwd, str) and cwd and "$" not in cwd else None, "vars": {}, "found": 0,
            "captured": set(), "unknown": set()}


def _subst(word: str, ctx: dict) -> str:
    """Put in ``$NAME`` and ``${NAME}``: the same command's literal value first, else the environment of the process
    the hook runs in (review round 2, h). A name the command set to something not literal stays as written."""
    def one(m: re.Match) -> str:
        name = m.group(1) or m.group(2)
        if name in ctx["vars"]:
            return ctx["vars"][name]
        if name in ctx["unknown"]:
            return m.group(0)
        return os.environ.get(name, m.group(0))
    return VAR_REF.sub(one, word) if "$" in word else word


MAX_BRACE_WORDS = 64


def _braces(word: str) -> Optional[list[str]]:
    """``{a,b}`` groups expanded (one level, several groups allowed); ``None`` for a nested group or more than
    :data:`MAX_BRACE_WORDS` words (review round 2, j). ``${...}`` is a variable, not a group."""
    pieces: list[list[str]] = []
    buf, i, n = "", 0, len(word)
    while i < n:
        c = word[i]
        if c == "{":
            j = word.find("}", i + 1)
            if j < 0:
                buf += word[i:]
                break
            body = word[i + 1:j]
            if i and word[i - 1] == "$":
                buf += word[i:j + 1]
            elif "{" in body:
                return None
            elif "," in body:
                pieces += [[buf], body.split(",")]
                buf = ""
            else:
                buf += word[i:j + 1]
            i = j + 1
            continue
        buf += c
        i += 1
    pieces.append([buf])
    out = [""]
    for alts in pieces:
        out = [o + a for o in out for a in alts]
        if len(out) > MAX_BRACE_WORDS:
            return None
    return out


def _path_words(rest: list[str], ctx: Optional[dict] = None) -> tuple[list[str], list[str]]:
    """``(paths, doubtful)`` for the words of a stage. ``paths``: the words that may be paths, with variables put in
    (:func:`_subst`), braces expanded and relative words made absolute when the folder is known (``cd`` in the same
    command, else ``workdir``). ``doubtful``: words still holding ``$`` or a ``$( )`` part after that, and words
    whose braces are nested or too many (review round 2, i and j)."""
    ctx = ctx or _new_ctx()
    out: list[str] = []
    doubtful: list[str] = []
    for a in rest:
        for part in (a, a.split("=", 1)[1] if "=" in a else ""):
            if not part:
                continue
            p0 = _subst(part, ctx)
            if "$" in p0 or SUB_RE.search(p0):
                doubtful.append(p0)
            expanded = _braces(p0)
            if expanded is None:
                doubtful.append(p0)
                expanded = [p0]
            for p in expanded:
                if p.startswith(("/", "~", "$HOME", "${HOME}")):
                    out.append(p)
                elif ctx["cwd"] and not p.startswith("-") and "$" not in p and not SUB_RE.search(p):
                    out.append(os.path.normpath(os.path.join(ctx["cwd"], p)))
                elif "/" in p:
                    out.append(p)
    return out, doubtful


def _names_a_root(word: str, roots: Iterable[str]) -> bool:
    """A cell of ``word`` (split on ``/``, braces and commas) is the last cell name of a protected path."""
    names = {os.path.basename(r.rstrip(os.sep)).casefold() for r in roots} | {EXT_ID}
    return any(cell.casefold() in names for cell in re.split(r"[/{},]", word))


def _short_opt(rest: list[str], letters: str) -> bool:
    """One of ``letters`` is a short option, alone or in a bundle (``-rd``, ``-ws``)."""
    return any(a.startswith("-") and not a.startswith("--") and any(c in a[1:] for c in letters) for a in rest)


def _prints_value(rest: list[str]) -> bool:
    """``security find-*-password`` options that print the value: ``-w``, ``-g`` and bundles such as ``-ws``."""
    return _short_opt(rest, "wg")


def _git_sub(rest: list[str]) -> str:
    """The git sub-command: the first word that is not an option (``-C <dir>``, ``-c <k=v>`` take the next word)."""
    skip = False
    for a in rest:
        if skip:
            skip = False
        elif a in GIT_VALUE_OPTS:
            skip = True
        elif not a.startswith("-"):
            return a
    return ""


def reader_kind(argv: list[str], roots, inputs: Iterable[str] = (), ctx: Optional[dict] = None) -> Optional[str]:
    """``None``, ``"keychain"``, ``"bw"``, ``"always"`` or ``"path"`` for one stage's words (``inputs``: the ``<``
    words, judged as path arguments)."""
    if not argv and not inputs:
        return None
    ctx = ctx if ctx is not None else _new_ctx()
    name = os.path.basename(argv[0]) if argv else ""
    rest = list(argv[1:]) + list(inputs)
    hits: set = set()
    paths, doubtful = _path_words(rest, ctx)
    for p in paths:
        hits |= root_hits(p, roots)
    ctx["captured"] |= hits
    words = [a for a in argv[1:] if not a.startswith("-")]
    if name == "security" and words:
        if words[0] in ("find-generic-password", "find-internet-password") and _prints_value(argv[1:]):
            return "keychain"
        if words[0] == "dump-keychain" and _short_opt(argv[1:], "dr"):  # -d decrypted data, -r raw data
            return "always"
        return None
    if name == "bw" and words:
        if words[0] in ("export", "serve"):
            return "always"
        if words[0] == "unlock":
            return "bw"
        if words[0] == "get" and len(words) > 1 and words[1] in ("password", "item", "totp", "notes", "attachment",
                                                                  "send"):
            return "bw"
        if words[0] == "list" and len(words) > 1 and words[1] in ("items", "sends"):
            return "bw"
        return None
    if not hits and not any(_names_a_root(w, roots) for w in doubtful):
        return None
    # find runs a program on each file with its actions; git on a protected path puts out file content with every
    # sub-command but the quiet ones (review round 2, k: --no-index)
    if name in META_ONLY and not (name == "find" and any(a in FIND_ACTIONS for a in rest)) \
            and not (name == "git" and _git_sub(argv[1:]) not in GIT_QUIET):
        return None
    if name in GREPS and any(QUIET_GREP.match(a) for a in rest):
        return None
    if name == "cut" and "-d=" in rest and "-f1" in rest:
        return None
    return "path" if hits else "unparsed"


def _text_reads(command: str) -> int:
    """Read forms written in the text: ``find-*-password`` with a value-printing option, and ``bw`` reads."""
    kc = sum(1 for m in KC_TEXT.finditer(command) if KC_PRINT_OPT.search(m.group(1)))
    return kc + len(BW_TEXT.findall(command))


def _text_roots(command: str, roots: Iterable[str]) -> set:
    """Protected roots written in the text (as is, or with ``~/`` for the home folder)."""
    out = set()
    home = str(Path.home()).rstrip(os.sep)
    for r in roots:
        forms = [r] + (["~" + r[len(home):]] if r.startswith(home + os.sep) else [])
        if any(re.search(re.escape(f) + r"(?![\w-])", command, re.I) for f in forms):
            out.add(r)
    return out


TEXT_TILDE = re.compile(r"(^|[\s=:;|&(<>{,])~([A-Za-z_][\w.-]*)?(?=[/\s;|&)<>},]|$)")
TEXT_SPLIT = re.compile(r"[\s;|&<>()=:]+")
MAX_TEXT_WORDS = 50000


def _spelled_out(command: str) -> str:
    """The command text with the home folder written out the way an inner shell would see it: backslash escapes and
    quote marks dropped, ``$NAME`` and ``${NAME}`` put in from the environment the hook runs in (``$HOME``,
    ``$HERMES_HOME``), and ``~`` or ``~user`` at the start of a word made the home folder. Used on text the judge
    cannot take apart (``bash -c '...'``, ``eval``, ``xargs``, here-documents), where the shell expands these only
    when the inner command runs."""
    t = re.sub(r"\\(.)", r"\1", command, flags=re.S)
    t = t.replace('"', "").replace("'", "")
    if "$" in t:
        t = VAR_REF.sub(lambda m: os.environ.get(m.group(1) or m.group(2), m.group(0)), t)
    if "~" in t:
        t = TEXT_TILDE.sub(lambda m: m.group(1) + os.path.expanduser("~" + (m.group(2) or "")), t)
    return t


def _text_path_hits(command: str, roots: Iterable[str], cwd: Optional[str] = None, relative: bool = True) -> set:
    """Protected roots a command text names, in any spelling of the home folder (:func:`_spelled_out`): written out
    whole, as a word (letter case, ``..`` and globs as in :func:`root_hits`), and, when ``relative``, as a relative
    word after a folder above a protected root that the text or ``cwd`` names (a ``cd`` into ``~/.hermes`` followed by
    a reader of the env file by its bare name)."""
    roots = tuple(roots)
    t = _spelled_out(command)
    hits = {r for r in roots if re.search(re.escape(r) + r"(?![\w-])", t, re.I)}
    words: list[str] = []
    for chunk in TEXT_SPLIT.split(t):
        if chunk:
            words += [w for w in (_braces(chunk) or re.split(r"[{},]", chunk)) if w]
        if len(words) > MAX_TEXT_WORDS:
            break
    folded = [r.casefold().rstrip(os.sep) + os.sep for r in roots]
    above = [_norm(cwd)] if relative and isinstance(cwd, str) and cwd and "$" not in cwd else []
    for w in words:
        if w.startswith(os.sep):
            hits |= root_hits(w, roots)
            nw = os.path.normpath(w).casefold().rstrip(os.sep) + os.sep
            if relative and any(r.startswith(nw) for r in folded):
                above.append(os.path.normpath(w))
    # a relative word counts when its first cell is written with a letter (``.env``, ``vault/x``); a bare glob such
    # as ``*`` next to a folder is too common in harmless text (``--include=*``) to say what the command reads
    rel = [w for w in words if not w.startswith((os.sep, "-")) and "$" not in w
           and re.search(r"[A-Za-z0-9_]", os.path.normpath(w).split(os.sep, 1)[0])]
    for d in dict.fromkeys(above):
        for w in rel:
            p = os.path.normpath(os.path.join(d, w))
            pf = p.casefold() + os.sep
            if any(pf.startswith(r) for r in folded) or GLOB_CHARS & set(p):  # cheap test before the link check
                hits |= root_hits(p, roots)
    return hits


def _ansi_c(command: str) -> str:
    """Every ``$'...'`` word written as the plain quoted word the shell makes of it (``\\x75`` is ``u``). Raises
    :class:`Unparsed` when an escape cannot be worked out."""
    def one(m: re.Match) -> str:
        try:
            text = m.group(1).encode("latin-1", "backslashreplace").decode("unicode_escape")
        except (UnicodeError, ValueError):
            raise Unparsed() from None
        return shlex.quote(text)
    return ANSI_C.sub(one, command) if "$'" in command else command


def judge(command: str, roots: Iterable[str] = (), cwd: Optional[str] = None) -> tuple[str, Optional[str], list]:
    """``(verdict, reason, reads)`` for a shell command: verdict ``"allow"`` or ``"block"``, reason one of
    :data:`REASONS` or ``None``, reads the keychain and ``bw`` reads found (see :func:`learnable`). ``cwd`` is the
    folder the command starts in when the caller knows it (``terminal``'s ``workdir``)."""
    roots = tuple(roots)
    if EXT_ID in command and ASIDE_CALL.search(command):
        return "block", "always", []
    try:
        command = _ansi_c(command)
        if UNMODELED.search(command):
            raise Unparsed()
        ctx = _new_ctx(cwd)
        verdict, reason, learn = _judge(command, roots, top=True, secret_vars=set(), learn=[], ctx=ctx)
    except Unparsed:
        low, norm = command.casefold(), _norm(command).casefold()
        sig = (SIG.search(command) or EXT_ID in command
               or any(r.casefold() in norm or r.casefold() in low for r in roots)
               or _text_path_hits(command, roots, cwd))
        return ("block", "unparsed", []) if sig else ("allow", None, [])
    if verdict == "allow":
        # the net: a read form or a protected path in the text that no stage accounted for
        named = _text_roots(command, roots) | _text_path_hits(command, roots, relative=False)
        if _text_reads(command) > ctx["found"] or named - ctx["captured"]:
            return "block", "unparsed", []
    return verdict, reason, learn


def _uses_var(words: list[str], secret_vars: set) -> bool:
    return any(re.search(r"\$\{?" + re.escape(v) + r"\b", w) for v in secret_vars for w in words)


def _after_stage(st: dict, ctx: dict) -> None:
    """Keep the folder (literal ``cd``) and the literal variables for the stages that follow."""
    for a in st["assigns"]:
        m = ASSIGN.match(a)
        value = _subst(m.group(2), ctx)
        if "$" in value or SUB_RE.search(value):
            ctx["vars"].pop(m.group(1), None)
            ctx["unknown"].add(m.group(1))  # not the environment's value either
        else:
            ctx["vars"][m.group(1)] = value
            ctx["unknown"].discard(m.group(1))
    argv = st["argv"]
    if argv and argv[0] in ("cd", "pushd"):
        target = _subst(argv[1], ctx) if len(argv) > 1 else "~"
        if "$" in target or SUB_RE.search(target) or target == "-":
            ctx["cwd"] = None
        elif target.startswith(("/", "~")):
            ctx["cwd"] = _norm(target)
        else:
            ctx["cwd"] = os.path.normpath(os.path.join(ctx["cwd"], target)) if ctx["cwd"] else None


def _judge(text: str, roots, *, top: bool, secret_vars: set, learn: list,
           ctx: dict) -> tuple[str, Optional[str], list]:
    outer, subs = extract_subs(text)
    for pipeline in stages_of(outer):
        for idx, st in enumerate(pipeline):
            argv = st["argv"]
            name = os.path.basename(argv[0]) if argv else ""
            here = [st["herestr"]] if st["herestr"] else []
            # step 3: the substitutions this stage uses
            for where, words in (("assign", st["assigns"]), ("arg", argv[1:] + here), ("cmd", argv[:1])):
                for w in words:
                    for m in SUB_RE.finditer(w):
                        inner = subs[int(m.group(1))]
                        v, why, _ = _judge(inner, roots, top=False, secret_vars=secret_vars, learn=learn, ctx=ctx)
                        if v == "block":
                            return v, why, learn
                        if not _has_reader(inner, roots, secret_vars, ctx):
                            continue
                        if where == "assign":
                            secret_vars.add(ASSIGN.match(w).group(1))
                        elif where == "cmd" or name in PRINTERS:
                            return "block", "printed", learn
            # steps 4-6: this stage reads a store, or writes a variable that holds a value
            kind = reader_kind(argv, roots, st["inputs"], ctx)
            for a in st["assigns"]:  # Y=$X copies a value variable: Y holds the value too
                m = ASSIGN.match(a)
                if m and _uses_var([m.group(2)], secret_vars):
                    secret_vars.add(m.group(1))
            _after_stage(st, ctx)
            if kind in ("keychain", "bw", "always"):
                ctx["found"] += 1
            uses_var = _uses_var(argv[1:] + here, secret_vars)
            if kind in ("always", "unparsed"):
                return "block", kind, learn
            if kind == "path" and name in COPIERS:
                return "block", "to_file", learn
            emits = kind is not None or (uses_var and name in PRINTERS)
            if not emits:
                continue
            if kind in ("keychain", "bw") and not any("$" in a or SUB_RE.search(a) for a in argv):
                learn.append(list(argv))
            if st["out"] not in (None, "/dev/null"):
                return "block", "to_file", learn
            if st["out"] == "/dev/null":
                continue
            if not top:
                # inside $( ): the caller decides what happens to standard output, but no later stage may write
                # the text to a file or to standard error
                if any(_writes_out(nxt) for nxt in pipeline[idx + 1:]):
                    return "block", "to_file", learn
                continue
            if idx == len(pipeline) - 1:
                return "block", ("var_printed" if kind is None else "path" if kind == "path" else "printed"), learn
            why = _later_stages(pipeline[idx + 1:])
            if why:
                return "block", why, learn
    return "allow", None, learn


def _stage_name(st: dict) -> str:
    return os.path.basename(st["argv"][0]) if st["argv"] else ""


def _writes_out(st: dict) -> bool:
    """The stage sends its text to a file or to standard error (``> f``, ``>&2``, ``tee``)."""
    return st["out"] not in (None, "/dev/null") or _stage_name(st) == "tee"


def _later_stages(later: list[dict]) -> Optional[str]:
    """The block word for the stages after the one that puts out a value, or ``None`` when every one of them only
    uses it. A stage whose program cannot be named is ``unparsed``: a group ``( )`` or ``{ }``, a compound command
    (``if``, ``while``), a program behind a prefix such as ``nice`` or ``env -i``, and a program name held in a
    variable or a substitution."""
    for nxt in later:
        nm = _stage_name(nxt)
        if not nxt["argv"] or nxt["kw"] or nm.startswith("-") or nm in PREFIXES or "$" in nm or SUB_RE.search(nm):
            return "unparsed"
        if _writes_out(nxt):
            return "to_file"
        if nm in PRINTERS and not (nm in GREPS and any(QUIET_GREP.match(a) for a in nxt["argv"][1:])):
            return "printed"
    return None


def _has_reader(text: str, roots, secret_vars: set, ctx: Optional[dict] = None) -> bool:
    probe = dict(ctx or _new_ctx(), captured=set())  # a second look: it must not count reads or roots again
    outer, subs = extract_subs(text)
    for p in stages_of(outer):
        for st in p:
            if reader_kind(st["argv"], roots, st["inputs"], probe) is not None:
                return True
            if st["argv"] and os.path.basename(st["argv"][0]) in PRINTERS and _uses_var(st["argv"][1:], secret_vars):
                return True
    return any(_has_reader(s, roots, secret_vars, ctx) for s in subs)


def learnable(reads: list) -> list[list[str]]:
    """The reads the plugin may repeat to learn the value (contract 6-3 "가릴 값을 아는 곳" 1 and 2): keychain reads
    and ``bw get password <id>``, with literal arguments only, without repeats, at most 8."""
    out: list[list[str]] = []
    for argv in reads:
        name = os.path.basename(argv[0]) if argv else ""
        words = [a for a in argv[1:] if not a.startswith("-")]
        if name == "bw" and not (len(words) == 3 and words[:2] == ["get", "password"]):
            continue
        if name not in ("security", "bw") or argv in out:
            continue
        out.append(list(argv))
        if len(out) >= MAX_READS_PER_COMMAND:
            break
    return out


# ---- protected paths (contract 6-3 "보호 경로"), worked out on every call ------------------------------------

def _forms(paths: Iterable[Path]) -> list[str]:
    out: list[str] = []
    for p in paths:
        for f in (os.path.normpath(str(p)), os.path.realpath(str(p))):
            if f not in out:
                out.append(f)
    return out


def protected_roots(svc: Any) -> tuple[str, ...]:
    paths: list[Path] = []
    homes: list[Path] = []
    try:
        from hermes_constants import get_hermes_home
        homes.append(Path(get_hermes_home()))
    except Exception:  # health: allow BLE001 - Hermes not importable
        pass
    try:
        root = Path(svc.hermes_root())
        homes.append(root)
        from .profiles import all_profile_homes
        homes.extend(all_profile_homes(root))
    except Exception:  # health: allow BLE001 - no profile list: the homes above still count
        pass
    for h in homes:
        paths += [h / ".env", h / "auth.json", h / "vault"]
    import pwd
    user_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    for base in {user_home, Path.home()}:
        paths += [base / "Library" / "Application Support" / "Bitwarden CLI", base / "Library" / "Keychains"]
    if os.environ.get("BITWARDENCLI_APPDATA_DIR"):
        paths.append(Path(os.environ["BITWARDENCLI_APPDATA_DIR"]))
    try:
        from . import aside
        paths += [aside.aside_home() / "password-manager", aside.caches_root()]
        support = aside.support_root()
        paths.append(support / "Default" / "Local Extension Settings" / EXT_ID)
        paths += [Path(p) for p in glob.glob(str(support / "*" / "Local Extension Settings" / EXT_ID))]
    except Exception:  # health: allow BLE001
        pass
    try:
        from .stores import keychain_file
        paths.append(keychain_file.default_keychain_dir())
        from . import plugin as _plugin
        if _plugin.KEYCHAIN_DIR:
            paths.append(Path(_plugin.KEYCHAIN_DIR))
    except Exception:  # health: allow BLE001
        pass
    return tuple(_forms(paths))


def _home_forms(roots: Iterable[str]) -> list[str]:
    """Each root as written with ``~/`` when it is under the home folder (a code text may write it that way)."""
    out = []
    for base in {str(Path.home())}:
        for r in roots:
            if r.startswith(base.rstrip(os.sep) + os.sep):
                out.append("~" + r[len(base.rstrip(os.sep)):])
    return out


# ---- the pre_tool_call branch --------------------------------------------------------------------------------

def _command_of(tool_name: str, args: dict) -> Optional[str]:
    if tool_name == "terminal":
        cmd = args.get("command")
    elif tool_name in ("process_manage", "process") and args.get("action") in ("write", "submit"):
        cmd = args.get("data")
    else:
        return None
    return cmd if isinstance(cmd, str) else None


def _verdict(tool_name: str, args: dict, roots: tuple) -> tuple[Optional[str], list]:
    """``(reason or None, reads to learn)`` for one call."""
    cmd = _command_of(tool_name, args)
    if cmd is not None:
        workdir = args.get("workdir") if tool_name == "terminal" else None
        verdict, reason, reads = judge(cmd, roots, cwd=workdir if isinstance(workdir, str) else None)
        return (reason if verdict == "block" else None), ([] if verdict == "block" else learnable(reads))
    if tool_name == "execute_code":
        code = args.get("code")
        if not isinstance(code, str):
            return None, []
        if EXT_ID in code:
            return "always", []
        if SIG.search(code) or CODE_SIG.search(code):
            return "unparsed", []
        low = code.casefold()
        if any(r.casefold() in low for r in roots) or any(r.casefold() in low for r in _home_forms(roots)):
            return "path", []
        return None, []
    if tool_name in ("read_file", "patch"):
        path = args.get("path")
        return ("path" if isinstance(path, str) and (under(path, roots) or under(os.path.abspath(_norm(path)), roots))
                else None), []
    if tool_name == "search_files":
        path = args.get("path")
        path = path if isinstance(path, str) and path else "."
        return ("path" if under(path, roots) or under(os.path.abspath(_norm(path)), roots) else None), []
    if tool_name in ("browser_exec", "browser_cdp"):
        try:
            text = json.dumps(args, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(args)
        return ("always" if EXT_ID in text else None), []
    return None, []


JUDGED = frozenset({"terminal", "process_manage", "process", "execute_code", "read_file", "search_files", "patch",
                    "browser_exec", "browser_cdp"})


def guard_tool_call(svc: Any, tool_name: str = "", args: Optional[dict] = None, **_kw) -> Optional[dict]:
    """The plugin's ``pre_tool_call`` branch for stored values: a block directive, or ``None``."""
    if tool_name not in JUDGED or not isinstance(args, dict):
        return None
    intercept = svc.setting(SETTING_INTERCEPT, True) is not False
    redact = svc.setting(SETTING_REDACT, True) is not False
    if not (intercept or redact):
        return None
    reason, reads = _verdict(tool_name, args, protected_roots(svc))
    if reason is not None and intercept:
        log.info("browser-credentials: blocked a %s call (%s)", tool_name, reason)
        return {"action": "block", "message": block_message(reason)}
    if redact and reads:
        from . import redaction
        redaction.remember(_command_of(tool_name, args) or "", reads)
    return None


def command_key(command: str) -> str:
    return hashlib.sha256(command.encode("utf-8", "surrogatepass")).hexdigest()
