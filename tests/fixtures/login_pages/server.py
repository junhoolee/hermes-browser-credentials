"""Fake login pages on 127.0.0.1 for ``browser_credentials_login`` (the 15 screen shapes of docs/protocol.md 11.11.4).
Every page also has a copy whose text is Japanese (``ja/``) and one whose text is German (``de/``); they are served
under ``/ja/c/<NN>/`` and ``/de/c/<NN>/``.

Two ports serve the same pages: ``main`` and ``alt`` (case 3 moves from the id screen on ``main`` to the password screen
on ``alt``). Each case lives under ``/c/<NN>/``; ``/c/<NN>/home`` is the signed-in page. The pages post what was typed
to ``/c/<NN>/api/*``; the server asks ``checker(case, kind, value)`` and answers ``{"ok": bool}`` only. The server keeps
no value and logs nothing.

    srv = LoginPageServer(checker)
    srv.start(); srv.url(1) ... srv.stop()
"""

from __future__ import annotations

import http.server
import json
import socketserver
import threading
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "cases.json").read_text())

HOME_HTML = ("<!doctype html><html lang=ko><head><meta charset=utf-8><title>home</title></head>"
             "<body><h1>Signed in</h1><p>example dashboard</p><input type=search name=q placeholder=Search></body></html>")


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LoginPageServer:
    def __init__(self, checker: Callable[[int, str, str], bool]):
        self.checker = checker
        self.servers: dict = {}

    def _handler(self):
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):  # values travel in request bodies; nothing is logged
                pass

            def _send(self, status, body, ctype="text/html; charset=utf-8"):
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                parts = [p for p in self.path.split("?")[0].split("/") if p]
                if parts == ["common.js"]:
                    return self._send(200, (HERE / "common.js").read_text(), "text/javascript; charset=utf-8")
                lang = parts[0] if parts[:1] in (["ja"], ["de"]) else None
                if lang:  # the same page with its text in Japanese or German: /<lang>/c/<NN>/...
                    parts = parts[1:]
                if len(parts) >= 2 and parts[0] == "c" and parts[1].isdigit():
                    case = int(parts[1])
                    rest = parts[2:]
                    if rest == ["home"]:
                        return self._send(200, HOME_HTML)
                    name = f"case{case:02d}" + ("-" + "-".join(rest) if rest else "") + ".html"
                    path = (HERE / lang / name) if lang else (HERE / name)
                    if path.is_file():
                        html = path.read_text().replace("__ALT__", outer.origin("alt")).replace(
                            "__MAIN__", outer.origin("main"))
                        return self._send(200, html)
                return self._send(404, "not found")

            def do_POST(self):
                parts = [p for p in self.path.split("?")[0].split("/") if p]
                if parts and parts[0] in ("ja", "de"):  # the translated copies post to /<lang>/c/<NN>/api/<kind>
                    parts = parts[1:]
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    body = {}
                if len(parts) == 4 and parts[0] == "c" and parts[1].isdigit() and parts[2] == "api":
                    case, kind = int(parts[1]), parts[3]
                    ok = all(outer.checker(case, k, str(body.get(k) or "")) for k in body) if body else False
                    del body
                    return self._send(200, json.dumps({"ok": bool(ok), "kind": kind}), "application/json")
                return self._send(404, "{}", "application/json")

        return H

    def start(self) -> None:
        for name in ("main", "alt"):
            srv = _Server(("127.0.0.1", 0), self._handler())
            threading.Thread(target=srv.serve_forever, name=f"login-pages-{name}", daemon=True).start()
            self.servers[name] = srv

    def stop(self) -> None:
        for srv in self.servers.values():
            srv.shutdown()
            srv.server_close()

    def origin(self, name: str = "main") -> str:
        return f"http://127.0.0.1:{self.servers[name].server_address[1]}"

    def url(self, case: int, lang: str | None = None) -> str:
        """The page of ``case``; ``lang`` ``ja`` or ``de`` gives its copy whose text is in that language."""
        return f"{self.origin('main')}/{lang + '/' if lang else ''}c/{case:02d}/"

    def saved_origin(self, case: int) -> str:
        """Where the login of ``case`` is saved: the password screen's origin."""
        return self.origin(CASES[str(case)].get("saved_on", "main"))
