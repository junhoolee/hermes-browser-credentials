#!/usr/bin/env python3
"""Run ``browser_credentials_login`` against the fake login pages in Hermes' real browser (docs/protocol.md 13.4).

    <hermes python with browser_harness> scripts/live_login_flow.py --out <folder> [--public]

- Makes a throwaway ``HERMES_HOME`` under ``/tmp/si-*`` (and ``TMPDIR`` beside it) before Hermes is imported, so the
  real ``~/.hermes`` is never read for config, vault or logs, and deletes it at the end (``--keep`` keeps it).
- Saves fake logins (fake passwords, fake authenticator keys) in that home's Hermes vault, serves the 15 screen shapes
  of ``tests/fixtures/login_pages`` (plus a time-limit page) on 127.0.0.1, opens each page with ``browser_exec`` the
  way an agent would, then calls the tool handler directly (no model).
- Writes ``live_login_flow.json`` and ``live_login_flow.md`` to ``--out``: per case the outcome and the expected
  outcome, and how many times each fake password, fake key, code the server received and the full fake login id
  appears in the tool results, the home's Hermes logs and session records (for the login id also which log files and
  loggers). The same counts are taken in the browser's own folders (the throwaway Chromium profile under the home's
  ``cache/browser``, ``~/.config/browser-harness``, ``/private/tmp/hbh-*``) while the browser runs and after it
  stopped; a fake password or key there fails the run. Values themselves are never printed or written.
- A case with ``then_click`` (16) does what the agent would do after the tool: it checks in the page that the login
  form's password field is not empty (a true/false computed in the page), presses that button and records whether the
  page reached the signed-in address.
- ``--public``: also opens two public login pages (Microsoft, Google) and records only the screen reading (which
  fields the page shows). Nothing is typed or sent there.
"""

from __future__ import annotations

import argparse
import atexit
import base64
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True

PUBLIC_PAGES = {"microsoft": "https://login.microsoftonline.com/", "google": "https://accounts.google.com/"}
IDENTIFIER = "example-user@example.invalid"
TASK = "live-login"


def _fresh_home() -> Path:
    home = Path(tempfile.mkdtemp(prefix="si-", dir="/tmp"))
    (home / "tmp").mkdir()
    os.environ["HERMES_HOME"] = str(home)
    os.environ["TMPDIR"] = str(home / "tmp")
    return home


def _count(markers: dict, texts: list) -> dict:
    return {name: sum(t.count(m) for t in texts for m in values) for name, values in markers.items()}


def _sources(marker: str, home: Path) -> list:
    """Where a marker shows up in the home's logs: per file, the count and the logger names of those lines (the
    line format is ``<date> <time> <LEVEL> <logger>: ...``). The lines themselves are not kept."""
    out = []
    root = home / "logs"
    for p in sorted(root.rglob("*")) if root.is_dir() else []:
        if not p.is_file():
            continue
        hits = [ln for ln in p.read_bytes().decode("utf-8", "replace").splitlines() if marker in ln]
        if hits:
            loggers = sorted({(ln.split()[3].rstrip(":") if len(ln.split()) > 3 else "?") for ln in hits})
            out.append({"file": str(p.relative_to(home)), "count": len(hits), "loggers": loggers})
    return out


def _home_texts(home: Path) -> dict:
    """Every file under the home's logs/ and sessions/, plus state databases, as text (bytes decoded leniently)."""
    out: dict = {"logs": [], "sessions": []}
    for sub, key in (("logs", "logs"), ("sessions", "sessions")):
        root = home / sub
        if root.is_dir():
            out[key] += [p.read_bytes().decode("utf-8", "replace") for p in root.rglob("*") if p.is_file()]
    out["sessions"] += [p.read_bytes().decode("utf-8", "replace") for p in home.glob("*.db*") if p.is_file()]
    return out


def _browser_roots(home: Path) -> dict:
    """The folders outside logs/ and sessions/ that the browser and its harness write to: the throwaway Chromium
    profiles under the home (``cache/browser``), the harness's own folder (``~/.config/browser-harness`` or
    ``BH_HOME``/``BROWSER_HARNESS_HOME``/``XDG_CONFIG_HOME``) and its short socket folders (``/private/tmp/hbh-*``)."""
    harness = os.environ.get("BH_HOME") or os.environ.get("BROWSER_HARNESS_HOME") or (
        str(Path(os.environ["XDG_CONFIG_HOME"]) / "browser-harness") if os.environ.get("XDG_CONFIG_HOME")
        else str(Path.home() / ".config" / "browser-harness"))
    return {"browser_profile": [home / "cache" / "browser"], "browser_harness_home": [Path(harness).expanduser()],
            "harness_tmp": sorted(Path("/private/tmp").glob("hbh-*"))}


def _tree_counts(markers: dict, roots: list) -> dict:
    """How many times each marker group occurs in the bytes of every regular file under ``roots`` (counts only; a
    file that cannot be read is skipped and counted under ``unreadable``)."""
    counts = {name: 0 for name in markers}
    files = unreadable = 0
    needles = {name: [m.encode("utf-8") for m in values] for name, values in markers.items()}
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, _dirs, names in os.walk(root):
            for leaf in names:
                p = Path(dirpath) / leaf
                try:
                    if not p.is_file() or p.is_symlink():
                        continue
                    data = p.read_bytes()
                except OSError:
                    unreadable += 1
                    continue
                files += 1
                for name, values in needles.items():
                    counts[name] += sum(data.count(v) for v in values if v)
    return dict(counts, files=files, unreadable=unreadable)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--public", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--cases", default="")
    opts = ap.parse_args()
    out_dir = Path(opts.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    home = _fresh_home()
    if not opts.keep:
        # Registered before Hermes is imported, so it runs after Hermes' own exit handlers (the browser lifecycle
        # writes a lock file under the home's cache/ at exit, which would bring the deleted home back).
        atexit.register(shutil.rmtree, home, True)
    agent_dir = Path(os.environ.get("BROWSER_CREDENTIALS_HERMES_AGENT_DIR") or Path.home() / ".hermes" / "hermes-agent")
    sys.path.insert(0, str(REPO))
    sys.path.insert(0, str(REPO / "tests" / "fixtures" / "login_pages"))
    sys.path.append(str(agent_dir))
    try:
        import browser_harness  # noqa: F401
    except ImportError:
        print("browser_harness is not importable: run this with the python of the installed Hermes")
        shutil.rmtree(home, ignore_errors=True)
        return 2

    import hermes_logging
    hermes_logging.setup_logging(hermes_home=home, log_level="DEBUG", force=True)
    import model_tools  # noqa: F401  (registers Hermes' tools)
    from agent.vault_store import get_vault_store, totp_now
    from tools.registry import registry

    from browser_credentials import login_flow
    from browser_credentials.plugin import BrowserCredentials
    from server import CASES, LoginPageServer

    passwords: dict = {}
    seeds: dict = {}
    codes_seen: set = set()

    def checker(case: int, kind: str, value: str) -> bool:
        if kind == "identifier":
            return value == IDENTIFIER
        if kind == "password":
            return case != 9 and value == passwords.get(case)
        if kind == "code":
            codes_seen.add(value)
            seed = seeds.get(case)
            now = time.time()
            return bool(seed) and value in {totp_now(seed, at=now + d) for d in (-30, 0, 30)}
        return False

    srv = LoginPageServer(checker)
    srv.start()
    settings: dict = {"login_hints": {srv.origin("main"): {"allow_new_password": True}}}

    class LiveCtx:
        plugin_id = "browser-credentials"
        profile_name = "default"

        def get_config(self, key, default=None):
            return settings.get(key, default)

        def dispatch_tool(self, name, args, **kw):
            return registry.dispatch(name, args, **kw)

    ctx = LiveCtx()
    svc = BrowserCredentials(ctx, settings=lambda k, d: settings.get(k, d))
    store = get_vault_store()
    wanted = {int(c) for c in opts.cases.split(",") if c.strip()} if opts.cases else None
    handles: dict = {}
    for key, case in CASES.items():
        n = int(key)
        passwords[n] = "hsi-fake-pw-" + secrets.token_hex(8)
        data = {"identifier_type": "email", "identifier": IDENTIFIER, "password": passwords[n]}
        if case.get("otp"):
            seeds[n] = base64.b32encode(secrets.token_bytes(10)).decode()
            data["otp_secret"] = seeds[n]
        handles[n] = store.add_item("login", f"example-case-{n:02d}", data, origin=srv.saved_origin(n)).id

    def open_page(url: str) -> dict:
        code = f"goto_url({url!r})\nwait_for_load()\nprint('opened')"
        if not getattr(open_page, "started", False):
            code = f"new_tab({url!r})\nwait_for_load()\nprint('opened')"
            open_page.started = True  # type: ignore[attr-defined]
        return json.loads(registry.dispatch("browser_exec", {"code": code, "timeout_s": 60}, task_id=TASK))

    def then_click(selector: str) -> dict:
        """The agent's next step on case 16: is the login form's password field filled (true/false only), then press
        ``selector`` and read where the page went. No value comes back."""
        code = "\n".join([
            "import json, time",
            "_kept = js(\"!!(document.querySelector('#p') && document.querySelector('#p').value)\")",
            f"js(\"document.querySelector({selector!r}).click()\")",
            "_end = time.time() + 10",
            "_path = ''",
            "while time.time() < _end:",
            "    try:",
            "        _path = js('location.pathname')",
            "    except Exception:",
            "        _path = ''",
            "    if str(_path).endswith('/home'):",
            "        break",
            "    time.sleep(0.25)",
            "print('@@then@@ ' + json.dumps({'kept': bool(_kept), 'path': _path}))",
        ])
        raw = json.loads(registry.dispatch("browser_exec", {"code": code, "timeout_s": 30}, task_id=TASK))
        for line in str(raw.get("output") or "").splitlines():
            if line.startswith("@@then@@ "):
                return json.loads(line[len("@@then@@ "):])
        return {}

    rows, results = [], []
    try:
        for key, case in CASES.items():
            n = int(key)
            if wanted and n not in wanted:
                continue
            settings["login_timeout_seconds"] = case.get("timeout_s")
            opened = open_page(srv.url(n))
            started = time.monotonic()
            raw = svc.tool_login({"handle": handles[n]}, task_id=TASK)
            took = round(time.monotonic() - started, 1)
            results.append(raw)
            res = json.loads(raw)
            row = {"case": n, "title": case["title"], "expected": case["expected"], "outcome": res.get("outcome"),
                   "human_check": res.get("human_check"), "final_path": (res.get("final_url") or "").split("/", 3)[-1],
                   "match": res.get("outcome") == case["expected"]
                   and (case.get("human_check") is None or res.get("human_check") == case["human_check"]),
                   "seconds": took, "opened": bool(opened.get("success")), "result_keys": sorted(res)}
            if case.get("then_click"):
                after = then_click(case["then_click"])
                row["password_kept"] = after.get("kept")
                row["after_click_path"] = after.get("path")
                row["match"] = row["match"] and after.get("kept") is True and str(after.get("path")).endswith("/home")
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False))
        # Several logins for one site and no handle: nothing is filled, the candidates come back masked.
        open_page(srv.url(1))
        raw = svc.tool_login({"site": "127.0.0.1"}, task_id=TASK)
        results.append(raw)
        amb = json.loads(raw)
        rows.append({"case": "ambiguous", "title": "site with several saved logins, no handle",
                     "expected": "ambiguous", "outcome": amb.get("outcome"), "match": amb.get("outcome") == "ambiguous",
                     "candidates": len(amb.get("candidates") or []),
                     "masked_only": IDENTIFIER not in raw})
        public = {}
        if opts.public:
            for name, url in PUBLIC_PAGES.items():
                opened = open_page(url)
                reads = []
                try:
                    page = login_flow.ExecPage(ctx, TASK)
                    st = page.state(None)
                    reads.append(st)
                    reads.append(page.wait_change(login_flow.signature(st), 8.0))  # a single-page app may still load
                except login_flow.PageError:
                    reads.append({})
                public[name] = {"opened": bool(opened.get("success")),
                                "reads": [{"origin": login_flow.origin_of(r.get("url")),
                                           **{k: r.get(k) for k in login_flow.STATE_KEYS if k != "url"}}
                                          for r in reads]}
                print(name, json.dumps(public[name]))
    finally:
        srv.stop()
        # The browser's own folders while it still runs, then again after the harness stopped it.
        browser_markers = {"fake_password": list(passwords.values()), "fake_key": list(seeds.values()),
                           "code_received": sorted(codes_seen), "fake_identifier": [IDENTIFIER]}
        browser_open = {k: _tree_counts(browser_markers, v) for k, v in _browser_roots(home).items()}
        try:
            from tools.browser_use_cli import stop_harness_daemons
            stop_harness_daemons()
        except Exception:  # health: allow BLE001
            pass

    markers = {"fake_password": list(passwords.values()), "fake_key": list(seeds.values()),
               "code_received": sorted(codes_seen), "fake_identifier": [IDENTIFIER]}
    texts = _home_texts(home)
    exposure = {"tool_results": _count(markers, results), "hermes_logs": _count(markers, texts["logs"]),
                "session_records": _count(markers, texts["sessions"]),
                "log_files": len(texts["logs"]), "session_files": len(texts["sessions"]),
                "identifier_log_sources": _sources(IDENTIFIER, home),
                "browser_files_while_open": browser_open,
                "browser_files_after_stop": {k: _tree_counts(markers, v) for k, v in _browser_roots(home).items()}}
    main_rows = [r for r in rows if isinstance(r["case"], int) and not CASES[str(r["case"])].get("extra")]
    summary = {"cases": len(main_rows), "matched": sum(1 for r in main_rows if r["match"]),
               "extra_matched": sum(1 for r in rows if r["match"]) - sum(1 for r in main_rows if r["match"]),
               "extra_cases": len(rows) - len(main_rows), "codes_received": len(codes_seen)}
    report = {"summary": summary, "rows": rows, "exposure": exposure, "public": public}
    (out_dir / "live_login_flow.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    lines = ["| case | expected | outcome | human_check | final path | then | match | s |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        then = (f"password kept {r['password_kept']}, after click {r['after_click_path']}"
                if "password_kept" in r else "")
        lines.append(f"| {r['case']} | {r['expected']} | {r['outcome']} | {r.get('human_check') or ''} | "
                     f"{r.get('final_path', '')} | {then} | {r['match']} | {r.get('seconds', '')} |")
    (out_dir / "live_login_flow.md").write_text("\n".join(lines) + "\n\n" + json.dumps(
        {"summary": summary, "exposure": exposure, "public": public}, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({"summary": summary, "exposure": exposure}, ensure_ascii=False))
    if not opts.keep:
        import logging
        logging.shutdown()  # the log files live in the home: close them before it goes
        for h in list(logging.getLogger().handlers):
            logging.getLogger().removeHandler(h)
        shutil.rmtree(home, ignore_errors=True)
    ok = summary["matched"] == summary["cases"] and summary["extra_matched"] == summary["extra_cases"] and all(
        v == 0 for part in ("tool_results", "hermes_logs", "session_records") for v in exposure[part].values()) and all(
        counts[name] == 0 for when in ("browser_files_while_open", "browser_files_after_stop")
        for counts in exposure[when].values() for name in ("fake_password", "fake_key"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
