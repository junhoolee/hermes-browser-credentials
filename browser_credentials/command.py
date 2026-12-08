"""Argument parsing for the ``/browser-credentials`` command (Slack: ``!browser-credentials``).

    /browser-credentials key <ENV_VAR> [--profile <프로필>] [--purpose "<문구>"] [--label "<이름표>"]
    /browser-credentials login <https://사이트> [--label "<이름표>"] [--profile <프로필>] [--purpose "<문구>"]
    /browser-credentials secret <keychain_item> [--label "<이름표>"] [--profile <프로필>] [--purpose "<문구>"]
    /browser-credentials keychain-password [--purpose "<문구>"]
    /browser-credentials keychain-unlock [--purpose "<문구>"]
    /browser-credentials bitwarden-unlock [--purpose "<문구>"]
    /browser-credentials aside-unlock [--purpose "<문구>"]
    /browser-credentials help

``keychain-password`` and ``keychain-unlock`` act on this conversation's profile keychain only (docs/protocol.md
11.6); they take no ``--profile``, ``--label`` or ``--overwrite``. ``bitwarden-unlock`` and ``aside-unlock`` open
the Bitwarden or Aside vault for this conversation's profile with the same steps as ``browser_credentials_unlock``
(docs/protocol.md 11.6); they take ``--purpose`` only.

Only names travel through here (variable names, a site address, a keychain item name, a profile name). No value
is ever typed on the command line: the value goes into the one-time page. There is no option that picks stores:
the page preselects the kind's default and the user turns stores on or off there. The ``<keychain_item>`` name goes
through the plugin's plan 3.2 rules 3-8, the same as the tool argument.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from .profiles import PROFILE_NAME_RE
from .spec import ENV_VAR_RE, SpecError, normalize_origin

USAGE = """사용법:
  /browser-credentials key <ENV_VAR> [--profile <프로필>] [--purpose "<문구>"] [--label "<이름표>"] [--overwrite]
  /browser-credentials login <https://사이트> [--label "<이름표>"] [--profile <프로필>] [--purpose "<문구>"] [--overwrite]
  /browser-credentials secret <keychain_item> [--label "<이름표>"] [--profile <프로필>] [--purpose "<문구>"] [--overwrite]
  /browser-credentials keychain-password [--purpose "<문구>"]
  /browser-credentials keychain-unlock [--purpose "<문구>"]
  /browser-credentials bitwarden-unlock [--purpose "<문구>"]
  /browser-credentials aside-unlock [--purpose "<문구>"]
  /browser-credentials list [--store <이름>]... [--site <호스트>]
  /browser-credentials log [<사이트>]
  /browser-credentials scope [apply]
  /browser-credentials scope <사이트> allow|deny user <me|플랫폼:사용자 id> [--login <번호>]
  /browser-credentials scope <사이트> allow|deny job <예약 작업 이름> [--login <번호>]
  /browser-credentials scope <사이트> clear [--login <번호>]
  /browser-credentials approval <사이트> on|off [--login <번호>]
  /browser-credentials logout <사이트> [--confirm]
  /browser-credentials help
Slack에서는 / 대신 ! 를 씁니다(!browser-credentials key EXA_API_KEY).
값은 명령에 적지 않습니다. 명령은 일회용 입력 페이지 링크를 보내고, 값은 그 페이지에만 입력합니다.
--profile 을 생략하면 이 대화의 프로필에 저장합니다.
secret 은 Mac 키체인에 저장할 비밀번호입니다. <keychain_item> 에는 허용 목록의 id 나 새 이름(영문 소문자, 숫자, -)을 적습니다.
저장 위치는 입력 페이지에서 고릅니다.
이미 값이 있으면 요청을 만들지 않습니다. 덮어쓰려면 --overwrite 를 붙입니다(login 은 같은 아이디의 로그인을 덮어씁니다).
keychain-password 는 이 대화 프로필의 키체인 비밀번호를 바꾸고, keychain-unlock 은 잠긴 그 키체인을 엽니다.
bitwarden-unlock 과 aside-unlock 은 잠긴 Bitwarden 금고와 Aside 금고를 엽니다. 비밀번호가 필요하면 입력 링크를 보냅니다.
list 는 저장된 자격증명의 건수와 사이트, 변수 이름을 값 없이 보여 줍니다. --store 는 hermes_vault, env, keychain, aside_vault 나 켜진 로그인 백엔드 이름(예: bitwarden)입니다.
log 는 그 사이트에서 저장된 로그인을 쓴 기록 최근 20건을 보여 줍니다. 사이트는 호스트 이름이나 주소로 적고, 빼면 모든 사이트(사이트를 모르는 기록 포함)의 최근 20건을 보여 줍니다.
scope 는 저장된 로그인마다 쓸 수 있는 곳(사용자 대화, 예약 작업)과 승인 필요 표시를 보여 주고, 아직 정하지 않은 로그인에는 제안을 보입니다. scope apply 는 그 제안을 한 번에 확정합니다.
scope <사이트> allow/deny 는 쓸 수 있는 곳을 더하거나 빼고, clear 는 쓸 수 있는 곳을 지워 정하지 않은 상태로 돌립니다. me 는 명령을 친 사용자입니다.
approval <사이트> on 이면 대화에서 그 로그인을 쓰기 전에 승인 버튼이 뜹니다(3분 안에 누르지 않으면 거절). 적어 둔 예약 작업은 승인 없이 씁니다.
같은 사이트에 로그인이 여럿이면 --login <번호> 로 고릅니다. 번호를 빼면 번호가 붙은 목록만 보이고 아무것도 바꾸지 않습니다.
logout 은 그 사이트의 Aside 브라우저 쿠키를 지웁니다. 설정 session_files 에 적힌 그 사이트의 쿠키 파일이 있으면 먼저 보여 주기만 하고, --confirm 을 붙여 다시 부르면 휴지통으로 옮깁니다. 저장된 로그인은 지우지 않습니다.
scope 와 approval 로 바꾸는 일은 설정 owners 에 적힌 사용자만 할 수 있습니다(owners 가 없으면 이 프로필과 대화하는 누구나)."""

_OPTIONS = ("--profile", "--purpose", "--label")
_FLAGS = ("--overwrite",)


class CommandError(ValueError):
    """A bad command line. ``str()`` is a Korean reason followed by the usage text."""

    def __init__(self, reason: str):
        super().__init__(f"{reason}\n\n{USAGE}")
        self.reason = reason

    def usage_text(self) -> str:
        return str(self)


@dataclass(frozen=True)
class ParsedCommand:
    action: str  # "key" | "login" | "secret" | "keychain-password" | "keychain-unlock" | "bitwarden-unlock" |
    #   "aside-unlock" | "help"
    kind: Optional[str] = None
    env_var: Optional[str] = None
    origin: Optional[str] = None
    keychain_item: Optional[str] = None
    profile: Optional[str] = None  # None: the session's profile
    purpose: str = ""
    label: str = ""
    overwrite: bool = False  # --overwrite: the user agrees to overwrite a value that is already there
    target: Optional[str] = None  # bitwarden-unlock / aside-unlock: "bitwarden" | "aside"
    stores: tuple = ()  # list: the --store names (checked by browser_credentials.inventory)
    site: Optional[str] = None  # list: --site; log: the site; scope / approval: the login's site; logout: the host
    scope_op: Optional[str] = None  # scope: "show" | "apply" | "allow" | "deny" | "clear"
    place_type: Optional[str] = None  # scope allow/deny: "user" | "job"
    place: Optional[str] = None  # "me", "<platform>:<user id>" or a job name
    login_no: Optional[int] = None  # --login <번호>: which login of the site (1 = first)
    approval: Optional[bool] = None  # approval: on (True) / off (False)
    confirm: bool = False  # logout: --confirm (cookie files named in session_files are moved only with it)


def https_origin(value: str) -> Optional[str]:
    """``https://host[:port]`` for an https URL (path, query and fragment dropped; a non-ASCII host in
    its ``xn--`` punycode form), else None."""
    if not isinstance(value, str) or not value.startswith("https://"):
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    host = parts.hostname
    if "." not in host and host != "localhost":
        return None
    try:
        return normalize_origin(f"https://{host}" + (f":{port}" if port and port != 443 else ""))
    except SpecError:  # host has no ASCII (punycode) form
        return None


KEYCHAIN_FILE_ACTIONS = {"keychain-password": "keychain_password", "keychain-unlock": "keychain_unlock"}
VAULT_UNLOCK_ACTIONS = {"bitwarden-unlock": "bitwarden", "aside-unlock": "aside"}


def _parse_purpose_only(action: str, rest: list) -> ParsedCommand:
    """``keychain-password`` / ``keychain-unlock`` / ``bitwarden-unlock`` / ``aside-unlock`` [``--purpose``]: nothing
    else (docs/protocol.md 11.6). An empty ``purpose`` means the plugin's default sentence."""
    purpose = ""
    if rest:
        if rest[0] != "--purpose" or len(rest) != 2:
            raise CommandError(f"{action} 에는 --purpose 만 쓸 수 있습니다.")
        purpose = rest[1]
        if not purpose.strip() or len(purpose) > 200 or "\n" in purpose:
            raise CommandError("--purpose 는 한 줄 1-200자로 적습니다.")
    if action in VAULT_UNLOCK_ACTIONS:
        return ParsedCommand(action=action, target=VAULT_UNLOCK_ACTIONS[action], purpose=purpose)
    return ParsedCommand(action=action, kind=KEYCHAIN_FILE_ACTIONS[action], purpose=purpose)


def _parse_list(rest: list) -> ParsedCommand:
    """``list [--store <이름>]... [--site <호스트>]`` (docs/protocol.md 11.10): the names are checked by the
    inventory, the same as the tool's arguments."""
    stores: list = []
    site = None
    i = 0
    while i < len(rest):
        word = rest[i]
        if word not in ("--store", "--site") or i + 1 >= len(rest):
            raise CommandError("list 에는 --store <이름> 과 --site <호스트> 만 쓸 수 있습니다.")
        if word == "--store":
            stores.append(rest[i + 1])
        else:
            if site is not None:
                raise CommandError("--site 는 한 번만 씁니다.")
            site = rest[i + 1]
        i += 2
    return ParsedCommand(action="list", stores=tuple(stores), site=site)


_USER_PLACE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}:[^\s:]{1,128}$")


def _login_no(rest: list) -> tuple:
    """``(rest without --login N, N or None)``."""
    if "--login" not in rest:
        return rest, None
    i = rest.index("--login")
    if i + 1 >= len(rest) or not rest[i + 1].isdigit() or int(rest[i + 1]) < 1:
        raise CommandError("--login 뒤에는 1 이상의 번호를 적습니다.")
    return rest[:i] + rest[i + 2:], int(rest[i + 1])


def _parse_scope(rest: list) -> ParsedCommand:
    """``scope`` | ``scope apply`` | ``scope <사이트> allow|deny user <me|플랫폼:사용자 id>`` |
    ``scope <사이트> allow|deny job <이름>`` | ``scope <사이트> clear``, each with ``--login <번호>`` (docs 11.13)."""
    if not rest:
        return ParsedCommand(action="scope", scope_op="show")
    if rest[0] == "apply":
        if len(rest) != 1:
            raise CommandError("scope apply 뒤에는 아무것도 적지 않습니다.")
        return ParsedCommand(action="scope", scope_op="apply")
    rest, number = _login_no(rest)
    if len(rest) == 2 and rest[1] == "clear":
        return ParsedCommand(action="scope", scope_op="clear", site=rest[0], login_no=number)
    if len(rest) != 4 or rest[1] not in ("allow", "deny") or rest[2] not in ("user", "job"):
        raise CommandError("scope <사이트> allow|deny user <me|플랫폼:사용자 id>, scope <사이트> allow|deny job <이름>, "
                           "scope <사이트> clear 중 하나로 적습니다.")
    place = rest[3]
    if rest[2] == "user" and place != "me" and not _USER_PLACE_RE.fullmatch(place):
        raise CommandError("사용자는 me 또는 플랫폼:사용자 id(예: slack:U0123456)로 적습니다.")
    if rest[2] == "job" and (len(place) > 100 or not place.strip()):
        raise CommandError("예약 작업 이름은 1-100자로 적습니다.")
    return ParsedCommand(action="scope", scope_op=rest[1], site=rest[0], place_type=rest[2], place=place,
                         login_no=number)


def _parse_approval(rest: list) -> ParsedCommand:
    rest, number = _login_no(rest)
    if len(rest) != 2 or rest[1] not in ("on", "off"):
        raise CommandError("approval <사이트> on|off 로 적습니다.")
    return ParsedCommand(action="approval", site=rest[0], approval=rest[1] == "on", login_no=number)


def _parse_logout(rest: list) -> ParsedCommand:
    """``logout <사이트> [--confirm]`` (docs/protocol.md 11.15): the site's host, checked by browser_credentials.sessions."""
    from .sessions import SiteError, parse_site
    confirm = rest.count("--confirm")
    words = [w for w in rest if w != "--confirm"]
    if confirm > 1 or len(words) != 1 or words[0].startswith("--"):
        raise CommandError("logout 뒤에는 사이트 하나와 --confirm 만 적습니다.")
    try:
        site = parse_site(words[0])
    except SiteError:
        raise CommandError("사이트는 호스트 이름이나 주소로 적습니다(예: example.com, https://example.com).") from None
    return ParsedCommand(action="logout", site=site, confirm=bool(confirm))


def parse_command(raw: str) -> ParsedCommand:
    try:
        words = shlex.split(raw or "")
    except ValueError:
        raise CommandError("따옴표가 닫히지 않았습니다.") from None
    if not words or words[0] in ("help", "-h", "--help", "도움말"):
        if len(words) > 1:
            raise CommandError("help 뒤에는 인자를 붙이지 않습니다.")
        return ParsedCommand(action="help")
    action, rest = words[0], words[1:]
    if action in KEYCHAIN_FILE_ACTIONS or action in VAULT_UNLOCK_ACTIONS:
        return _parse_purpose_only(action, rest)
    if action == "list":
        return _parse_list(rest)
    if action == "log":  # docs/protocol.md 11.12: the site is checked by browser_credentials.usage; none: every site
        if len(rest) > 1 or (rest and rest[0].startswith("--")):
            raise CommandError("log 뒤에는 사이트(호스트 이름이나 주소)를 하나만 적거나, 모든 사이트를 보려면 아무것도 적지 않습니다.")
        return ParsedCommand(action="log", site=rest[0] if rest else None)
    if action == "scope":
        return _parse_scope(rest)
    if action == "approval":
        return _parse_approval(rest)
    if action == "logout":
        return _parse_logout(rest)
    if action not in ("key", "login", "secret"):
        raise CommandError("알 수 없는 하위 명령입니다. key, login, secret, keychain-password, keychain-unlock, "
                           "bitwarden-unlock, aside-unlock, list, log, scope, approval, logout, help 중 하나를 쓰세요.")
    positional: list[str] = []
    opts: dict[str, str] = {}
    overwrite = False
    i = 0
    while i < len(rest):
        w = rest[i]
        if w in _FLAGS:
            overwrite = True
            i += 1
            continue
        if w.startswith("--"):
            if w not in _OPTIONS:
                raise CommandError("알 수 없는 옵션이 있습니다. --profile, --purpose, --label, --overwrite 만 쓸 수 있습니다.")
            if i + 1 >= len(rest):
                raise CommandError(f"{w} 뒤에 값이 없습니다.")
            opts[w[2:]] = rest[i + 1]
            i += 2
            continue
        positional.append(w)
        i += 1
    if len(positional) != 1:
        what = {"key": "변수 이름", "login": "사이트 주소", "secret": "키체인 항목 이름"}[action]
        raise CommandError(f"{action} 뒤에는 {what} 하나만 적습니다.")
    target = positional[0]

    profile = opts.get("profile")
    if profile is not None and profile != "default" and not PROFILE_NAME_RE.fullmatch(profile):
        raise CommandError("프로필 이름 형식이 맞지 않습니다(영문 소문자, 숫자, -, _).")

    keychain_item = None
    if action == "key":
        if not ENV_VAR_RE.fullmatch(target):
            raise CommandError("변수 이름은 영문 대문자, 숫자, _ 로만 쓰고 숫자로 시작하지 않습니다(예: EXA_API_KEY).")
        kind, env_var, origin = "api_key", target, None
        default_purpose, default_label = f"{target} 값을 직접 등록합니다", target
    elif action == "secret":
        kind, env_var, origin, keychain_item = "secret", None, None, target
        default_purpose, default_label = f"Mac 키체인 항목 {target} 의 값을 직접 등록합니다", target[:80]
    else:
        origin = https_origin(target)
        if origin is None:
            raise CommandError("사이트 주소는 https:// 로 시작하는 주소여야 합니다(예: https://admin.example.com).")
        kind, env_var = "login", None
        default_purpose, default_label = f"{origin} 로그인 정보를 직접 등록합니다", str(urlsplit(origin).hostname)

    purpose = opts.get("purpose", default_purpose)
    label = opts.get("label", default_label)
    if not purpose.strip() or len(purpose) > 200:
        raise CommandError("--purpose 는 1-200자로 적습니다.")
    if not label.strip() or len(label) > 80:
        raise CommandError("--label 은 1-80자로 적습니다.")
    return ParsedCommand(action=action, kind=kind, env_var=env_var, origin=origin, keychain_item=keychain_item,
                         profile=profile, purpose=purpose, label=label, overwrite=overwrite)
