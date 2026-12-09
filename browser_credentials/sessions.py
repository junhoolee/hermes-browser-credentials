"""Remaining login sessions (docs/protocol.md 11.15): the ``sessions`` block of ``/browser-credentials list`` and the
``/browser-credentials logout <site>`` command.

The site rule (:func:`cookie_matches`) is the one rule for counting and for removing: a cookie counts for a site,
and ``logout`` removes it, exactly when it matches.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, urlsplit

log = logging.getLogger(__name__)

_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


class SiteError(ValueError):
    """Not a site: a host name, ``host:port`` or an ``http(s)://`` address."""


def parse_site(site: Any) -> str:
    """The lower-case ASCII host of ``site`` without its port (cookies are not kept per port)."""
    if not isinstance(site, str) or not site.strip():
        raise SiteError("site")
    text = site.strip()
    if "://" in text:
        try:
            parts = urlsplit(text)
            parts.port
        except ValueError:
            raise SiteError("site") from None
        if parts.scheme not in ("http", "https") or parts.username or parts.password or not parts.hostname:
            raise SiteError("site")
        text = parts.hostname
    else:
        m = re.fullmatch(r"([^:/\s]+)(?::(\d{1,5}))?", text)
        if not m:
            raise SiteError("site")
        text = m.group(1)
    from .spec import SpecError, normalize_hostname
    try:
        host = normalize_hostname(text.rstrip("."))
    except SpecError:
        raise SiteError("site") from None
    if not _HOST_RE.fullmatch(host):
        raise SiteError("site")
    return host


def cookie_matches(host_key: str, site: str) -> bool:
    """Does a cookie whose ``host_key`` is this belong to ``site`` (a host from :func:`parse_site`)?

    - the same host, with or without the leading dot of a domain cookie;
    - a host under the site (``app.example.invalid`` for ``example.invalid``);
    - a domain cookie (leading dot) of a parent of the site, which the browser sends to the site; never a parent of
      one label.
    """
    key = str(host_key or "").lower().rstrip(".")
    domain = key.startswith(".")
    key = key.lstrip(".")
    if not key:
        return False
    if key == site or key.endswith("." + site):
        return True
    return domain and "." in key and site.endswith("." + key)


def parent_domains(site: str) -> list:
    """The parent domains of ``site`` whose domain cookies :func:`cookie_matches` takes, nearest first; never a
    parent of one label (``app.example.com`` -> ``["example.com"]``); none for an IPv4 address (a browser sets no
    domain cookie on one)."""
    labels = site.split(".")
    if labels[-1].isdigit():
        return []
    return [".".join(labels[i:]) for i in range(1, len(labels) - 1)]


def parent_of(host_key: str, site: str) -> Optional[str]:
    """The parent domain of ``site`` a cookie belongs to when it matches only as a parent's domain cookie (the third
    case of :func:`cookie_matches`), else ``None``."""
    key = str(host_key or "").lower().rstrip(".")
    if not key.startswith("."):
        return None
    key = key.lstrip(".")
    return key if key in parent_domains(site) else None


# --- Aside browser cookies (read only) -----------------------------------------------------------------------

_CHROME_EPOCH_S = 11644473600  # 1601-01-01 to 1970-01-01


def expiry_text(expires_utc: int) -> str:
    """A Chromium ``expires_utc`` (microseconds since 1601, UTC) as local ``YYYY-MM-DD HH:MM``."""
    from datetime import datetime
    return datetime.fromtimestamp(expires_utc / 1_000_000 - _CHROME_EPOCH_S).strftime("%Y-%m-%d %H:%M")


@dataclass(frozen=True)
class BrowserProfile:
    """One Aside browser profile: its readable name, its folder under the Aside support folder and the ``--account``
    word a statement runs in."""
    label: str
    folder: str
    cli_account: str


def browser_profiles() -> list:
    """The Aside browser profiles of ``<aside home>/accounts.json`` (``profileAccountBindings``) in their order; a
    readable name from ``aside host profiles`` when the app account has that one profile, else the folder name."""
    from . import aside
    app = aside._read_json(aside.aside_home() / "accounts.json") or {}
    bindings = [b for b in (app.get("profileAccountBindings") or {}).values() if isinstance(b, dict)]

    def index(b: dict) -> int:
        i = b.get("profileIndex")
        return i if isinstance(i, int) and not isinstance(i, bool) else 0

    rows = []
    for b in sorted(bindings, key=index):
        n = aside._app_number(b.get("accountId"))
        path, pid = b.get("profilePath"), b.get("profileId")
        if n is None or not isinstance(path, str) or not path.strip("/"):
            continue
        folder = os.path.basename(path.rstrip("/"))
        if folder in (".", "..") or "/" in folder:
            continue
        rows.append((n, pid if isinstance(pid, str) else "", folder))
    per_account: dict = {}
    for n, _pid, _folder in rows:
        per_account[n] = per_account.get(n, 0) + 1
    bin_path = aside.aside_bin()
    out = []
    for n, pid, folder in rows:
        label = folder
        cli = f"u{n}"
        if per_account[n] == 1:
            got = aside.host_profiles(bin_path, n) if bin_path else None
            labels = (got or {}).get("labels") or []
            if len(labels) == 1:
                label = labels[0]
        elif pid and re.fullmatch(r"[A-Za-z0-9-]{1,80}", pid):
            cli = f"u{n}:{pid}"
        out.append(BrowserProfile(label=label, folder=folder, cli_account=cli))
    return out


def _cookie_rows(folder: str) -> Optional[list]:
    """``[(host_key, expires_utc)]`` of one profile's ``Cookies`` file, opened ``mode=ro``; ``None`` when it is
    missing or cannot be read (locked, not a cookie file). Only these two columns are ever selected."""
    from . import aside
    db = aside.support_root() / folder / "Cookies"
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = con.execute("select host_key, expires_utc from cookies").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return [(h, e) for h, e in rows if isinstance(h, str) and isinstance(e, int)]


def _count(rows: list, site: str, now_us: int) -> dict:
    live = [e for h, e in rows if cookie_matches(h, site) and (e == 0 or e > now_us)]
    dated = [e for e in live if e != 0]
    return {"count": len(live), "no_expiry": len(live) - len(dated),
            "latest_expiry": expiry_text(max(dated)) if dated else None}


def aside_cookies(sites: list, *, now: Optional[float] = None) -> dict:
    """``{"status", "reason", "sites": [{"site", "profiles": [{"profile", "status", "count", "no_expiry",
    "latest_expiry"}]}]}``: for each site, the live cookies (no expiry, or not yet expired) of each Aside browser
    profile that match it. A profile whose file cannot be read is ``unavailable`` with no count."""
    from . import aside
    if not (aside.aside_home() / "accounts.json").is_file():
        return {"status": "not_set_up", "reason": "aside_not_found", "sites": []}
    profiles = browser_profiles()
    if not profiles:
        return {"status": "not_set_up", "reason": "no_browser_profile", "sites": []}
    now_us = int(((time.time() if now is None else now) + _CHROME_EPOCH_S) * 1_000_000)
    files = {p.folder: _cookie_rows(p.folder) for p in profiles}
    out = []
    for site in sites:
        per = []
        for p in profiles:
            rows = files[p.folder]
            if rows is None:
                per.append({"profile": p.label, "status": "unavailable", "count": None, "no_expiry": None,
                            "latest_expiry": None})
            else:
                per.append({"profile": p.label, "status": "ok", **_count(rows, site, now_us)})
        out.append({"site": site, "profiles": per})
    return {"status": "ok", "reason": None, "sites": out}


# --- cookie files named in the setting session_files ----------------------------------------------------------

SETTING_SESSION_FILES = "session_files"
_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


@dataclass(frozen=True)
class SessionFile:
    """One entry of ``session_files``: a cookie file a script keeps, the site it logs in to and the scheduled jobs
    that use it. The file is never opened: only its name and modification time are shown."""
    id: str
    path: Path
    site: str
    jobs: tuple = ()


def _entry(raw: Any) -> tuple:
    """``(SessionFile, None)`` or ``(None, the first wrong field)``."""
    if not isinstance(raw, dict):
        return None, "entry"
    fid = raw.get("id")
    if not isinstance(fid, str) or not _ID_RE.fullmatch(fid):
        return None, "id"
    path = raw.get("path")
    if not isinstance(path, str) or "\x00" in path or not path.strip():
        return None, "path"
    full = Path(os.path.expanduser(path.strip()))
    if not full.is_absolute() or full.name in ("", ".", ".."):
        return None, "path"
    try:
        site = parse_site(raw.get("site"))
    except SiteError:
        return None, "site"
    jobs = raw.get("jobs", [])
    if not isinstance(jobs, list) or not all(isinstance(j, str) and j.strip() and len(j) <= 80 and "\n" not in j
                                             for j in jobs):
        return None, "jobs"
    return SessionFile(id=fid, path=full, site=site, jobs=tuple(j.strip() for j in jobs)), None


def parse_session_files(raw: Any) -> list:
    """The setting ``session_files`` (a list of ``{id, path, site, jobs}``). A wrong entry is left out alone and
    logged by its number and field name only, never by its text; anything but a list is no entry."""
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for i, item in enumerate(raw):
        got, bad = _entry(item)
        if got is not None and got.id in seen:
            got, bad = None, "id"
        if got is None:
            log.warning("browser-credentials: session_files item %s left out (field %s)", i, bad)
            continue
        seen.add(got.id)
        out.append(got)
    return out


def local_text(unix_s: float) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(unix_s).strftime("%Y-%m-%d %H:%M")


def file_rows(files: list, site: Optional[str] = None) -> list:
    """``[{id, name, site, jobs, status: ok|missing, saved_at}]`` from ``lstat`` only (a link or a folder is
    ``missing``: it is not a cookie file the plugin would move)."""
    out = []
    for f in files:
        if site is not None and f.site != site:
            continue
        st = None
        try:
            st = os.lstat(f.path)
            ok = stat.S_ISREG(st.st_mode)
        except OSError:
            ok = False
        out.append({"id": f.id, "name": f.path.name, "site": f.site, "jobs": list(f.jobs),
                    "status": "ok" if ok else "missing",
                    "saved_at": local_text(st.st_mtime) if ok and st is not None else None})
    return out


# --- removing Aside browser cookies (aside repl) ------------------------------------------------------------

def match_js() -> str:
    """:func:`cookie_matches` in JavaScript: ``__matchFor(site)`` gives the test for one cookie ``domain``. The
    statement uses it; a test runs it against the same table as the Python rule."""
    return ("const __matchFor = (h) => (d) => { let k = String(d || '').toLowerCase().replace(/\\.+$/, '');"
            " const dom = k.startsWith('.'); k = k.replace(/^\\.+/, ''); if (!k) return false;"
            " if (k === h || k.endsWith('.' + h)) return true;"
            " return dom && k.includes('.') && h.endsWith('.' + k); };"
            " const __parentAt = (ps) => (d) => { let k = String(d || '').toLowerCase().replace(/\\.+$/, '');"
            " if (!k.startsWith('.')) return -1; return ps.indexOf(k.replace(/^\\.+/, '')); };")


def logout_statement(site: str) -> str:
    """ONE line of JavaScript for ``aside repl`` (the way of ``aside.build_statement``: one line, then EOF; marks;
    its own tab closed in ``finally``). It lists the profile's cookies in the browser, removes those whose domain
    matches ``site`` one by one (``Network.deleteCookies`` by name, exact domain and path), lists again and prints
    only counts: ``M_MATCHED``, ``M_DELETED``, one ``M_PARENT:<index>_<count>`` for each of
    :func:`parent_domains` (the removed cookies of that parent's domain), ``M_LEFT``, ``M_DONE:ok`` or ``M_ERR``.
    No cookie name, domain or content is printed."""
    import json
    host = parse_site(site)
    if host != site:
        raise SiteError("site")
    j = json.dumps
    parents = parent_domains(host)
    return ("/*hsi:" + j({"op": "cookies_delete", "host": host}) + "*/ " + match_js() +
            f"const __m1 = __matchFor({j(host)}); const __ps = {j(parents)}; const __pa = __parentAt(__ps);"
            " let v = null;"
            "try { v = await openTab('about:blank'); await sleep(300);"
            " const __r = await v._sendToTarget('Storage.getCookies', {}); let __n = 0, __d = 0;"
            " const __pc = __ps.map(() => 0);"
            " for (const c of (__r && __r.cookies) || []) { if (!__m1(c.domain)) continue; __n++;"
            "  const __p = {name: c.name, domain: c.domain, path: c.path};"
            "  if (c.partitionKey) __p.partitionKey = c.partitionKey;"
            "  await v._sendToTarget('Network.deleteCookies', __p); __d++;"
            "  const __i = __pa(c.domain); if (__i >= 0) __pc[__i]++; }"
            " console.log('M_MATCHED:' + __n); console.log('M_DELETED:' + __d);"
            " __pc.forEach((x, i) => console.log('M_PARENT:' + i + '_' + x));"
            " const __r2 = await v._sendToTarget('Storage.getCookies', {}); let __left = 0;"
            " for (const c of (__r2 && __r2.cookies) || []) if (__m1(c.domain)) __left++;"
            " console.log('M_LEFT:' + __left); console.log('M_DONE:ok'); }"
            " catch (e) { console.log('M_ERR:' + String(e && e.message || e).slice(0, 200)); }"
            " finally { try { if (v) await v.close(); } catch (e) {} }")


def _one_number(marks: dict, key: str) -> Optional[int]:
    got = marks.get(key) or []
    return int(got[0]) if len(got) == 1 and got[0].isdigit() else None


def _remove_in(profile: BrowserProfile, site: str) -> dict:
    """One profile: ``ok`` only when the CLI ended with code 0 inside its time, printed no ``M_ERR``, ``M_DONE:ok``
    exactly once, one ``M_DELETED`` number and ``M_LEFT:0`` (the same standard as ``aside._operation``); ``left``
    when it removed some but the browser still lists matching cookies; else ``failed`` with no count."""
    from . import aside
    got = aside.run_statement(profile.cli_account, logout_statement(site))
    marks = got.get("marks") or {}
    deleted, left = _one_number(marks, "DELETED"), _one_number(marks, "LEFT")
    parents = _parent_marks(marks, parent_domains(site))
    complete = (got.get("rc") == 0 and not got.get("timed_out") and not marks.get("ERR")
                and marks.get("DONE") == ["ok"] and deleted is not None and left is not None
                and parents is not None)
    if not complete:
        return {"profile": profile.label, "status": "failed", "deleted": None, "parents": None}
    return {"profile": profile.label, "status": "ok" if left == 0 else "left", "deleted": deleted,
            "parents": parents}


def _parent_marks(marks: dict, parents: list) -> Optional[dict]:
    """``{parent domain: removed count}`` (zeros left out) from the ``M_PARENT:<index>_<count>`` marks; ``None``
    unless there is exactly one mark for every parent domain of the site (none for a site without one)."""
    words = marks.get("PARENT") or []
    if len(words) != len(parents):
        return None
    got: dict = {}
    for w in words:
        m = re.fullmatch(r"(\d{1,2})_(\d{1,9})", w)
        if not m or int(m.group(1)) >= len(parents) or int(m.group(1)) in got:
            return None
        got[int(m.group(1))] = int(m.group(2))
    return {parents[i]: n for i, n in sorted(got.items()) if n}


def _add_parents(rows: list) -> dict:
    out: dict = {}
    for r in rows:
        for d, n in (r.get("parents") or {}).items():
            out[d] = out.get(d, 0) + n
    return out


def aside_parent_cookies(site: str, *, now: Optional[float] = None) -> dict:
    """``{parent domain: live cookie count}`` (zeros left out) over every Aside browser profile's cookie file, read
    the same way as :func:`aside_cookies` (``mode=ro``, ``host_key`` and ``expires_utc`` only): the preview before
    ``--confirm`` counts from the same file as its total."""
    from . import aside
    if not (aside.aside_home() / "accounts.json").is_file():
        return {}
    now_us = int(((time.time() if now is None else now) + _CHROME_EPOCH_S) * 1_000_000)
    out: dict = {}
    for p in browser_profiles():
        for h, e in _cookie_rows(p.folder) or []:
            d = parent_of(h, site)
            if d and (e == 0 or e > now_us):
                out[d] = out.get(d, 0) + 1
    return {d: out[d] for d in parent_domains(site) if out.get(d)}


def _parent_line(parents: dict, *, done: bool) -> Optional[str]:
    """The line naming the parent-domain cookies of the answer (``done``) or the preview; ``None`` when there are
    none."""
    if not parents:
        return None
    named = ", ".join(f"{_code(d)} {n}개" for d, n in parents.items())
    tail = "같은 도메인의 다른 사이트도 다시 로그인해야 할 수 있습니다."
    return f"- 상위 도메인 쿠키: {named}도 지웠습니다. {tail}" if done else f"- 이 가운데 상위 도메인 쿠키: {named}. {tail}"


def remove_aside_cookies(site: str, *, lock_path: Path) -> dict:
    """Remove ``site``'s cookies in every Aside browser profile, one statement at a time under the plugin's Aside
    lock (the vault-screen operations' lock). ``{"status": ok|partial|failed|not_set_up, "reason", "profiles":
    [{"profile", "status", "deleted"}], "deleted": the sum of the counted profiles}``."""
    from . import aside
    if not aside.aside_bin():
        return {"status": "not_set_up", "reason": "aside_not_found", "profiles": [], "deleted": 0}
    profiles = browser_profiles()
    if not profiles:
        return {"status": "not_set_up", "reason": "no_browser_profile", "profiles": [], "deleted": 0}
    try:
        with aside.exclusive(lock_path):
            rows = [_remove_in(p, site) for p in profiles]
    except aside.AsideBusy:
        return {"status": "failed", "reason": "aside_busy", "profiles": [], "deleted": 0}
    good = [r for r in rows if r["status"] == "ok"]
    status = "ok" if len(good) == len(rows) else "failed" if not any(r["deleted"] for r in rows) and not good \
        else "partial"
    return {"status": status, "reason": None, "profiles": rows,
            "deleted": sum(r["deleted"] or 0 for r in rows), "parents": _add_parents(rows)}


# --- the logout command ---------------------------------------------------------------------------------------

SETTING_COOKIE_LOGOUT = "aside_cookie_logout"  # default on: the removal passed its measurement (docs 14.5)


def move_to_trash(path: Path, trash_dir: Path) -> Path:
    """Move ``path`` into ``trash_dir`` (made if missing) and return where it went. Never overwrites: a name already
    there gets the time added. Nothing is deleted for good, so the user can put the file back."""
    trash_dir.mkdir(parents=True, exist_ok=True)
    dest = trash_dir / path.name
    if dest.exists() or dest.is_symlink():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for n in range(1000):
            dest = trash_dir / f"{path.stem} {stamp}{'-' + str(n) if n else ''}{path.suffix}"
            if not (dest.exists() or dest.is_symlink()):
                break
        else:
            raise FileExistsError("trash")
    try:
        os.rename(path, dest)
    except OSError:
        import shutil
        shutil.move(str(path), str(dest))
    return dest


def _names(items: list) -> str:
    return ", ".join(_code(x) for x in items)


def _per_profile(rows: list, key: str) -> str:
    return ", ".join(f"{_code(r.get('profile'))} {r.get(key)}개" for r in rows)


def _remaining_logins(svc: Any, site: str) -> Optional[list]:
    """``[(store name, count)]`` of the logins still saved for ``site`` (the list's rows), ``None`` when not known."""
    from . import inventory
    try:
        if svc.policy().state == "error":
            return None
        result = inventory.build(svc.inventory_deps(), site=site)
    except Exception:  # health: allow BLE001 - the line is left out
        return None
    out = []
    for r in result.get("stores") or []:
        if r.get("store") in _NO_SITE_STORES or r.get("status") != "ok" or not r.get("count"):
            continue
        out.append((inventory._store_ko(r) if r.get("store") != "aside_vault" else "Aside 금고", r["count"]))
    return out


def logout_command(svc: Any, cmd: Any, requester: dict, *, prefix: str = "!") -> str:
    """``/browser-credentials logout <site> [--confirm]`` (docs/protocol.md 11.15). With a cookie file of ``session_files``
    for the site and no ``--confirm``: show what would go and which jobs stop, change nothing. Otherwise remove the
    site's Aside browser cookies (unless ``aside_cookie_logout`` is off), move the cookie files to the trash, write
    one ``session_logout`` line and tell whether logins are still saved for the site."""
    site = cmd.site
    aside_on = svc.setting(SETTING_COOKIE_LOGOUT, True) is not False
    files = [f for f in parse_session_files(svc.setting(SETTING_SESSION_FILES, None)) if f.site == site]
    present = [f for f, row in zip(files, file_rows(files)) if row["status"] == "ok"]
    if present and not cmd.confirm:
        lines = ["아직 아무것도 지우지 않았습니다. `--confirm`을 붙여 다시 부르면 아래를 지웁니다."]
        if aside_on:
            got = aside_cookies([site])
            if got["status"] == "ok":
                per = got["sites"][0]["profiles"]
                total = sum(p["count"] or 0 for p in per)
                lines.append(f"- Aside 브라우저 쿠키 {total}개({_per_profile(per, 'count')})")
                parent_line = _parent_line(aside_parent_cookies(site), done=False)
                if parent_line:
                    lines.append(parent_line)
        for f in present:
            jobs = f"이 파일을 쓰는 예약 작업 {_names(list(f.jobs))}이(가) 다시 로그인할 때까지 멈춥니다." if f.jobs \
                else "이 파일을 쓴다고 적힌 예약 작업은 없습니다."
            lines.append(f"- 쿠키 파일 {_code(f.path.name)}: 휴지통으로 옮깁니다. {jobs}")
        lines.append(f"{_code(site)}의 세션을 지우려면: `{prefix}browser-credentials logout {site} --confirm`")
        return "\n".join(lines)
    lines = [f"{_code(site)} 세션 지우기 결과입니다."]  # each line below says what was and was not removed
    detail: dict = {"site": site, "aside_status": "off", "aside_cookies": None, "session_files": 0}
    if not aside_on:
        lines.append(f"- Aside 브라우저: 설정 {SETTING_COOKIE_LOGOUT}이 꺼져 있어 지우지 않았습니다.")
    else:
        from pathlib import Path as _P
        got = remove_aside_cookies(site, lock_path=_P(svc.hermes_root()) / "secure-input" / "aside.lock")
        detail["aside_status"], detail["aside_cookies"] = got["status"], got["deleted"]
        if got["status"] == "not_set_up":
            lines.append(f"- Aside 브라우저: {ASIDE_NOT_SET_UP_KO.get(got['reason'], 'Aside가 없습니다')}")
        elif got["reason"] == "aside_busy":
            lines.append("- Aside 브라우저: 다른 Aside 작업이 끝나지 않아 지우지 못했습니다. 잠시 뒤 다시 부르세요.")
        else:
            done = [r for r in got["profiles"] if r["deleted"] is not None]
            line = f"- Aside 브라우저: 쿠키 {got['deleted']}개를 지웠습니다" + (
                f"({_per_profile(done, 'deleted')})." if done else ".")
            failed = [r["profile"] for r in got["profiles"] if r["status"] == "failed"]
            left = [r["profile"] for r in got["profiles"] if r["status"] == "left"]
            if failed:
                line += f" {_names(failed)}에서는 끝까지 지웠는지 확인하지 못했습니다. 다시 부르세요."
            if left:
                line += f" {_names(left)}에는 아직 쿠키가 남아 있습니다. 다시 부르세요."
            lines.append(line)
            parent_line = _parent_line(got.get("parents") or {}, done=True)
            if parent_line:
                lines.append(parent_line)
    trash = Path(getattr(svc, "trash_dir", None) or (Path.home() / ".Trash"))
    for f in present:
        try:
            move_to_trash(f.path, trash)
        except OSError as exc:
            log.warning("browser-credentials: a session file could not be moved to the trash (%s)", type(exc).__name__)
            lines.append(f"- 쿠키 파일: {_code(f.path.name)}을(를) 옮기지 못했습니다.")
            continue
        detail["session_files"] += 1
        stop = f" 예약 작업 {_names(list(f.jobs))}은(는) 다시 로그인할 때까지 멈춥니다." if f.jobs else ""
        lines.append(f"- 쿠키 파일: {_code(f.path.name)}을(를) 휴지통으로 옮겼습니다.{stop}")
    remaining = _remaining_logins(svc, site)
    if remaining:
        total = sum(n for _s, n in remaining)
        lines.append(f"이 사이트에 저장된 로그인이 아직 {total}개 남아 있습니다("
                     + ", ".join(f"{s} {n}개" for s, n in remaining) + "). 이 명령은 저장된 로그인을 지우지 않습니다.")
    elif remaining == []:
        lines.append("이 사이트에 저장된 로그인은 목록에 없습니다.")
    from . import audit
    try:
        if not audit.write_unbound(svc.hermes_root(), svc.session_profile(), "session_logout", request_id=None,
                                   requester=requester, purpose=None, kind="session_logout", label=None,
                                   storage={"type": "session"}, detail=detail):
            log.warning("browser-credentials: the session_logout audit line could not be written")
    except Exception as exc:  # health: allow BLE001 - the audit line never changes the answer
        log.warning("browser-credentials: the session_logout audit line could not be written (%s)", type(exc).__name__)
    return "\n".join(lines)


def hermes_browser_kept() -> Optional[bool]:
    """Does this profile's Hermes browser use a fixed profile folder (core setting ``browser.user_data_dir``,
    ``tools/browser_session_cloud.py``), so its cookies outlive the browser? ``None``: not known."""
    try:
        from tools.browser_session_cloud import user_data_dir
        return bool(str(user_data_dir() or "").strip())
    except Exception:  # health: allow BLE001 - outside a Hermes install, or the core changed
        return None


# --- the list's block -------------------------------------------------------------------------------------------

_NO_SITE_STORES = ("env", "keychain_file", "keychain_default")


def login_sites(rows: list, site: Optional[str] = None) -> list:
    """The hosts of the saved logins in the list's store rows (Hermes' login backends and the Aside vault, already
    narrowed by ``enabled_stores``), sorted; with a site filter, that host alone."""
    if site is not None:
        return [site]
    hosts = set()
    for r in rows:
        if not isinstance(r, dict) or r.get("store") in _NO_SITE_STORES:
            continue
        for item in r.get("items") or []:
            try:
                hosts.add(parse_site((item or {}).get("site")))
            except SiteError:
                continue
    return sorted(hosts)


def list_view(aside_part: Any) -> Any:
    """The list's view of :func:`aside_cookies` (docs/protocol.md 11.15): a site keeps only the browser profiles that
    hold live cookies for it, a site with no such profile is left out, ``sites_checked`` counts every site looked at,
    and ``unreadable_profiles`` names once each profile whose cookie file could not be read. Without this, every site
    carried one row per browser profile, most of them empty (measured: 372 sites x 16 profiles = 5,952 rows, 178
    with cookies). The logout preview reads :func:`aside_cookies` itself and keeps its full per-profile rows."""
    if not isinstance(aside_part, dict) or aside_part.get("status") != "ok":
        return aside_part
    unreadable: list = []
    sites = []
    checked = 0
    for s in aside_part.get("sites") or []:
        checked += 1
        live = []
        for p in s.get("profiles") or []:
            if p.get("status") != "ok":
                if p.get("profile") not in unreadable:
                    unreadable.append(p.get("profile"))
            elif p.get("count"):
                live.append(p)
        if live:
            sites.append({"site": s.get("site"), "profiles": live})
    return {**aside_part, "sites": sites, "sites_checked": checked, "unreadable_profiles": unreadable}


def block(sites: list, *, files: list, browser_kept: Optional[bool], site: Optional[str] = None,
          now: Optional[float] = None) -> dict:
    """The raw ``sessions`` block (docs/protocol.md 11.15): (가) the Aside browser cookies of ``sites``, (나) the
    configured cookie files, (다) whether the profile's Hermes browser keeps a fixed profile folder."""
    try:
        aside_part = list_view(aside_cookies(sites, now=now))
    except Exception:  # health: allow BLE001 - the reason word only
        aside_part = {"status": "unavailable", "reason": "internal_error", "sites": []}
    return {"aside": aside_part, "files": file_rows(files, site=site), "hermes_browser_kept": browser_kept}


def _scalar(v: Any) -> Any:
    return v if v is None or isinstance(v, (str, int, float, bool)) else None


def _pick(raw: Any, keys: tuple) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {k: _scalar(raw.get(k)) for k in keys}


def public_block(raw: Any) -> Optional[dict]:
    """The block through allow lists only (no cookie name, no path, no file content); ``None`` when absent."""
    if not isinstance(raw, dict):
        return None
    got_aside = raw.get("aside")
    aside_raw: dict = got_aside if isinstance(got_aside, dict) else {}
    sites = []
    for s in aside_raw.get("sites") or []:
        if isinstance(s, dict):
            sites.append({"site": _scalar(s.get("site")), "profiles": [
                _pick(p, ("profile", "status", "count", "no_expiry", "latest_expiry"))
                for p in s.get("profiles") or [] if isinstance(p, dict)]})
    files = []
    for f in raw.get("files") or []:
        if isinstance(f, dict):
            row = _pick(f, ("id", "name", "site", "status", "saved_at"))
            row["jobs"] = [j for j in f.get("jobs") or [] if isinstance(j, str)]
            files.append(row)
    kept = raw.get("hermes_browser_kept")
    checked = aside_raw.get("sites_checked")
    aside_out = {"status": _scalar(aside_raw.get("status")), "reason": _scalar(aside_raw.get("reason")),
                 "sites": sites}
    if isinstance(checked, int) and not isinstance(checked, bool):
        aside_out["sites_checked"] = checked
    if isinstance(aside_raw.get("unreadable_profiles"), list):
        aside_out["unreadable_profiles"] = [u for u in aside_raw["unreadable_profiles"] if isinstance(u, str)]
    return {"aside": aside_out, "files": files, "hermes_browser_kept": kept if isinstance(kept, bool) else None}


# --- the Slack text ---------------------------------------------------------------------------------------------

ASIDE_NOT_SET_UP_KO = {"aside_not_found": "Aside가 없습니다", "no_browser_profile": "브라우저 프로필이 없습니다"}


def _code(v: Any) -> str:
    inner = str(v if v is not None else "").replace("`", "")
    return f"`{inner}`" if inner else "``"


def _profile_ko(p: dict) -> str:
    name = _code(p.get("profile"))
    if p.get("status") != "ok":
        return f"{name} 확인 못 함"
    extra = []
    if p.get("latest_expiry"):
        extra.append(f"가장 늦은 만료 {p['latest_expiry']}")
    if p.get("no_expiry"):
        extra.append(f"만료 없는 세션 쿠키 {p['no_expiry']}개")
    return f"{name} {p.get('count')}개" + (f"({', '.join(extra)})" if extra else "")


def text_lines(blk: Optional[dict], prefix: str = "!", fold: int = 20) -> list:
    """The list's "남은 세션" lines. Site addresses, profile names, file names and job names are code spans."""
    if not isinstance(blk, dict):
        return []
    lines = ["남은 세션(쿠키 값은 읽지 않고 개수만 셉니다)"]
    a = blk.get("aside") or {}
    if a.get("status") == "ok":
        sites = a.get("sites") or []
        checked = a.get("sites_checked")
        checked = checked if isinstance(checked, int) and not isinstance(checked, bool) else len(sites)
        lines.append(f"[Aside 브라우저] 로그인이 저장된 사이트 {checked}곳 중 세션이 남은 곳 {len(sites)}곳")
        for s in sites[:fold]:
            lines.append(f"- {_code(s.get('site'))}: " + ", ".join(_profile_ko(p) for p in s.get("profiles") or []))
        if len(sites) > fold:
            lines.append(f"- 외 {len(sites) - fold}곳")
        unreadable = [u for u in a.get("unreadable_profiles") or [] if isinstance(u, str)]
        if unreadable:
            lines.append(f"- 쿠키 파일을 읽지 못한 브라우저 프로필 {len(unreadable)}개: "
                         + ", ".join(_code(u) for u in unreadable))
    elif a.get("status") == "not_set_up":
        lines.append(f"[Aside 브라우저] {ASIDE_NOT_SET_UP_KO.get(a.get('reason'), 'Aside가 없습니다')}")
    else:
        lines.append("[Aside 브라우저] 확인 못 함")
    files = blk.get("files") or []
    if files:
        lines.append(f"[쿠키 파일] 설정에 적힌 파일 {len(files)}개(내용은 읽지 않습니다)")
        for f in files[:fold]:
            jobs = ", ".join(_code(j) for j in f.get("jobs") or []) or "없음"
            when = f"저장 {f['saved_at']}" if f.get("status") == "ok" else "파일 없음"
            lines.append(f"- {_code(f.get('name'))}: 사이트 {_code(f.get('site'))}, {when}, 쓰는 예약 작업 {jobs}")
    if blk.get("hermes_browser_kept") is True:
        lines.append("[Hermes 브라우저] 고정 프로필 폴더를 쓰도록 설정되어 쿠키가 보관됩니다")
    # In a code span: Slack's formatter would turn a bare <사이트> into &lt;사이트&gt;
    lines.append(f"사이트의 세션을 지우려면 `{prefix}browser-credentials logout <사이트>`")
    return lines
