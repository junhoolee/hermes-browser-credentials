"""Per-request HTTP server (docs/protocol.md 3-6, 9; plan appendix A.2-A.9).

Run as ``python -m browser_credentials.server`` by :mod:`browser_credentials.launcher`. The first stdin line
is the JSON config; stdin then stays open and EOF means the parent is gone. stdout carries
exactly two JSON lines: ``ready`` and ``done``. Nothing secret is ever written to stderr.

A submit that passes every check moves the request to ``saving`` and hands the save to a *storage thread*
(:meth:`ServerContext.start_save`). That thread runs the storage process and applies its result to the request
state, the audit log and the parent's outcome; the submit coroutine only sends the answer it gets back. SIGTERM
is handled by :func:`main` itself (uvicorn's signal capture is turned off): while saving it is only the deferred
end reason; otherwise the request ends ``cancelled``/``terminated``. Either way the server writes ``done`` and
exits 0.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import json
import hashlib
import mimetypes
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import unquote

from .attempts import (ENDED_CODE, KEYCHAIN_FILE_END_WORDS, attempt_entry, attempt_event, ends_request,
                       store_words)
from .audit import AuditLog
from .config import (ASIDE_PASSWORD_MAX_CHARS, BITWARDEN_PASSWORD_MAX_CHARS, KEYCHAIN_FILE_KINDS, KIND_STORES,
                     LOGIN_IDENTIFIER_TYPES, MAX_BODY_BYTES, PROTOCOL_VERSION, SECURITY_HEADERS, STORE_NAMES)
from .crypto import CryptoFormatError, DecryptError, ServerKey, b64u_decode, b64u_encode
from .lifecycle import HTTP_STATUS, Lifecycle, LifecycleError
from .profiles import ProfileError, list_profiles, resolve_profile_home
from .spec import RequestSpec
from .storage import _masked_value_check, keychain_ident, run_storage, save_outcome, store_fields
from .stores import placements
from .stores.base import PARENT_ONLY_FIELDS
from .stores.keychain_file import lock_after as keychain_lock_after
from .stores.keychain_file import name_for as keychain_file_name
from .stores.keychain_file import password_ok as keychain_password_ok
from .notify import tmp_may_be_left
from .serve import link_origin, link_url
from .timeouts import HTTPS_PORT_DEFAULT, server_ttl
from .validation import is_clean_single_line, is_keychain_value

MESSAGES = {
    "already_opened": "이 링크는 이미 열렸습니다. 새 링크를 요청하세요.",
    "expired": "링크가 만료되었습니다. 새 링크를 요청하세요.",
    "bad_sid": "세션이 맞지 않습니다. 페이지를 새로 열어 주세요.",
    "decrypt_failed": "암호화된 값을 풀지 못했습니다. 다시 제출해 주세요.",
    "invalid_payload": "입력 형식이 올바르지 않습니다. 입력값을 확인해 주세요.",
    "result_unknown": "입력 또는 정리 결과를 확인할 수 없습니다. 자동으로 재시도하지 마세요. 인증 완료를 뜻하지 않습니다.",
    "native_denied": "대상 확인을 통과하지 못해 이 요청을 종료했습니다.",
    "storage_failed": "값을 저장하지 못했습니다. 다시 시도해 주세요.",
    "masked_value": "가려진 값처럼 보여 저장하지 않았습니다. 원래 키 전체를 붙여 넣어 주세요.",
    "replayed": "이미 받은 제출입니다. 다시 제출해 주세요.",
    "deadline_passed": "제출 시간이 지났습니다. 새 링크를 요청하세요.",
    "too_many_attempts": "실패가 너무 많아 이 요청을 끝냈습니다. 새 링크를 요청하세요.",
    "already_submitted": "이미 제출이 끝난 요청입니다.",
    "saving_in_progress": "저장 중입니다. 저장이 끝날 때까지 기다려 주세요.",
    "store_unavailable": "지금 쓸 수 없는 저장 위치가 있어 아무 데도 저장하지 않았습니다.",
    "wrong_password": "비밀번호가 맞지 않습니다. 다시 입력해 주세요.",
    "store_failed": "저장 위치를 쓸 수 없어 이 요청을 끝냈습니다. 새 링크를 요청하세요.",
    "not_found": "찾을 수 없습니다.",
    "gone": "이 링크는 더 이상 쓸 수 없습니다.",
    "bad_origin": "허용되지 않은 출처의 요청입니다.",
    "unsupported_media_type": "JSON 요청만 받습니다.",
    "payload_too_large": "요청이 너무 큽니다.",
    "method_not_allowed": "허용되지 않은 요청 방식입니다.",
    "internal_error": "서버 오류가 났습니다. 다시 시도해 주세요.",
}
EXTRA_STATUS = {"not_found": 404, "gone": 410, "bad_origin": 403, "unsupported_media_type": 415,
                "payload_too_large": 413, "method_not_allowed": 405, "internal_error": 500}

MAX_VALUE_CHARS = 8192


class PayloadError(ValueError):
    pass


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _wall_now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _error_body(code: str) -> tuple[int, dict]:
    return HTTP_STATUS.get(code) or EXTRA_STATUS[code], {"ok": False, "error_code": code, "message": MESSAGES[code]}


def _public_row(row: dict) -> dict:
    """A.8: the parent-only fields of the vault row stay out of the page's answer."""
    return {k: v for k, v in row.items() if k not in PARENT_ONLY_FIELDS}


def _audit_row(row: dict) -> dict:
    """Plan 5.6: per store ``saved``, ``replaced``, ``error`` (and the keychain's ``main_touched``, A.2/A.13,
    ``main_created``, RC-1: the main write may have made the item, and ``tmp_left``, R3-3: a temporary item that
    may still hold the new value; the Aside vault's ``unlocked_via``, docs/protocol.md 9.4: the save opened the
    locked vault with the keychain value)."""
    out = {k: row[k] for k in ("store", "saved", "replaced", "error")}
    if row["store"] == "aside_vault":
        out["unlocked_via"] = row.get("unlocked_via") if row.get("unlocked_via") == "keychain" else None
    if row["store"] == "keychain":
        out["main_touched"] = row.get("main_touched")
        out["main_created"] = row.get("main_created")
        out["tmp_left"] = row.get("tmp_left")
    return out


TerminalCallback = Callable[[str, dict, Optional[str]], None]
StoreFn = Callable[[Path, dict], dict]  # run_storage(python, home, request) with python bound
_NO_RESULT = {"preflight": {}, "stores": {}, "done": None, "timed_out": False}
_PRE_WRITE_STOPS = ("store_unavailable", "masked_value")


def _stopped_before_writing(raw: dict) -> bool:
    """The storage process said it stopped in its check before writing (docs/protocol.md 6.3): nothing was written
    and no Aside statement ran, so there is no Aside row to recover."""
    done = raw.get("done")
    return isinstance(done, dict) and done.get("ok") is False and done.get("error") in _PRE_WRITE_STOPS


class ServerContext:
    """Everything one request's server needs. Secrets live only in memory here."""

    def __init__(self, spec: RequestSpec, *, token: str, request_id: str, static_dir, public_host: str, port: int,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], datetime] = _wall_now,
                 store: Optional[StoreFn] = None, on_terminal: Optional[TerminalCallback] = None,
                 python: str = sys.executable, profiles: Optional[list[str]] = None,
                 ttls: Optional[dict] = None, masked_check: Optional[Callable] = None,
                 keychain_lock_after_s: Any = None, https_port: int = HTTPS_PORT_DEFAULT,
                 keychain_dir: Optional[str] = None, on_attempt: Optional[Callable[[dict], None]] = None,
                 native_factory=None, bitwarden_session: Optional[str] = None):
        self.spec = spec
        # contract 6-1: Hermes' Bitwarden session key from the config line, for a save's storage request only.
        self._bitwarden_session = bitwarden_session if isinstance(bitwarden_session, str) and bitwarden_session \
            and spec.kind == "login" and getattr(spec, "bitwarden", False) is True else None
        self._native_factory = native_factory  # private dependency injection, never from config/web input
        self._native_delivery = None
        self._native_metadata = None
        self._native_png = None
        self._native_preview_seen = False
        self._clock = clock
        # docs/protocol.md 1.4: the plugin read and checked the setting; checked again here (silently: 300).
        self.keychain_lock_after_s = keychain_lock_after(keychain_lock_after_s)
        # Reasons a store was not usable at the create-time check or a submit (e.g. keychain_locked): the end report
        # carries them so the agent's note can say why (docs/protocol.md 11).
        self.unavailable_reasons: set = set()
        self.token = token
        self.request_id = request_id
        self.static_dir = Path(static_dir).resolve()
        self.public_host = public_host
        self.port = port
        self.prefix = f"/{token}/"
        self.https_port = https_port  # the Tailscale HTTPS port of the link: the browser's Origin carries it
        self.allowed_origins = {link_origin(public_host, https_port), f"http://127.0.0.1:{port}"}
        ttls = ttls if isinstance(ttls, dict) else {}
        # The request's limits (launcher: settings, or test overrides); timeouts.server_ttl cuts them to the maximum.
        self.lc = Lifecycle(clock, open_ttl=server_ttl("open", ttls.get("open")),
                            submit_ttl=server_ttl("submit", ttls.get("submit")))
        if spec.kind == "macos_login_password":
            self.lc.open_ttl = min(self.lc.open_ttl, spec.native_remaining_s(clock=clock))
        self.key = ServerKey()
        self.wall = wall
        self.profiles = [] if spec.kind == "macos_login_password" else (profiles if profiles is not None else list_profiles(spec.hermes_root))
        # Preserve 0.7's storage worker scope for ordinary requests; native never calls it.
        self.store: StoreFn = store or (lambda home, req: run_storage(python, home, req, keychain_dir=keychain_dir))
        self.masked_check = masked_check or _masked_value_check  # returns Hermes' check or None
        self.on_terminal = on_terminal
        # docs/protocol.md 11: one ``attempt_failed`` line per failed submit that leaves the request open, and every
        # failed submit in order for the end result (``attempts``). Reason words and store names only.
        self.on_attempt = on_attempt
        self.attempts: list = []
        self.audit = AuditLog(spec, token, request_id, now=wall)
        self.submit_lock = asyncio.Lock()
        self._terminal_lock = threading.Lock()
        # Held from the end of a save to its report, and by tick/abort: the supervisor cannot report in between.
        self._end_lock = threading.RLock()
        self.terminal_reported = False
        # Create-time check (A.6): until it ran, a store counts as available with an unknown ``exists``.
        self.store_status = {s: {"available": True, "reason": None, "exists": None} for s in KIND_STORES[spec.kind]}
        # Login ids of the requested profile and origin the create-time check found (docs/protocol.md 8.3): sent to
        # the page as ``existing_identifiers`` and the ids a permitted overwrite may replace. Never logged.
        self.existing_identifiers: list = []
        # The name of the Mac's default keychain the create-time check read for an allow-list item (docs/protocol.md
        # 3.1): ``target.keychain.default_keychain``. ``None``: not read.
        self.default_keychain: Optional[str] = None
        self.save_thread: Optional[threading.Thread] = None
        self.written_rows: Optional[list] = None  # rows of the last save that reached the write phase (A.13)
        self.made_items: set = set()  # keychain services a failed save of this request made (RC-1)
        # RC2-1: what any save of this request left in its keychain item, for the end report (memory only).
        self.kc_left = {"main_touched": False, "main_created": False, "tmp_left": False}
        # keychain_password, keychain_unlock (docs/protocol.md 3.1): what the open answer tells the page about the
        # profile's keychain file; a keychain_password save is refused when the file no longer matches it.
        unlock = spec.kind == "keychain_unlock"
        self.keychain_file = {"exists": unlock, "needs_current": unlock}

    def __repr__(self) -> str:
        return f"ServerContext(request_id={self.request_id})"

    # -- terminal handling ----------------------------------------------------------
    def report_terminal(self, *, meta: Optional[dict] = None, code: Optional[str] = None,
                        profile: Optional[str] = None, detail: Optional[dict] = None) -> bool:
        """Audit the terminal state once and notify the owner. Returns True the first time."""
        with self._terminal_lock:
            if not self.lc.is_terminal or self.terminal_reported:
                return False
            self.terminal_reported = True
        state = self.lc.state
        if self.spec.kind == "macos_login_password":
            self.close_native()
            self.key = None  # no native request key survives any terminal outcome
        det = dict(detail or {})
        if self.lc.detail and "reason" not in det:
            det["reason"] = self.lc.detail
        left = self.keychain_left()
        if left is not None:
            det["keychain_left"] = left
        self.audit.write(state, detail=det, profile=profile)
        full: dict = {"request_id": self.request_id, "kind": self.spec.kind, "label": self.spec.label,
                      "target_profile": profile or self.spec.target_profile}
        full.update(meta or {})
        if self.written_rows is not None:
            full.setdefault("stores", self.written_rows)
        if left is not None:
            full["keychain_left"] = dict(left)
        if self.unavailable_reasons:
            full["unavailable_reasons"] = sorted(self.unavailable_reasons)
        if self.attempts:
            full["attempts"] = [dict(a, stores=[dict(x) for x in a["stores"]]) for a in self.attempts]
        if state not in ("saved", "delivered"):
            full.setdefault("reason", self.lc.detail)
        if self.on_terminal:
            self.on_terminal(state, full, code)
        return True

    def report_end(self) -> bool:
        """The argument-less report of a page call that found the request ended: under ``_end_lock``, so a save
        that just ended is reported by its storage thread, with its stores, partial and profile."""
        with self._end_lock:
            return self.report_terminal()

    def tick(self) -> bool:
        with self._end_lock:
            if self.spec.kind == "macos_login_password" and self.spec.native_remaining_s(clock=self._clock) <= 0:
                self.lc.abort("expired", "native_window_passed")
            self.lc.tick()
            return self.report_terminal()

    def abort(self, state: str, reason: str) -> bool:
        """End the request (parent gone, SIGTERM, internal error). While saving this only records the deferred
        reason and returns False."""
        with self._end_lock:
            self.lc.abort(state, reason)
            return self.report_terminal()

    # -- private human-confirmed native adapter (same server child, no storage worker) --
    def close_native(self):
        delivery, self._native_delivery = self._native_delivery, None
        self._native_metadata = self._native_png = None
        if delivery is not None:
            try:
                delivery.close()
            except Exception:
                pass  # do not expose adapter exception messages or retained objects

    def prepare_native(self):
        try:
            descriptor = self.spec.native_descriptor(self.request_id)
            factory = self._native_factory
            if factory is None:
                from .native_delivery import prepare_native_delivery
                factory = prepare_native_delivery
            self._native_delivery = factory(descriptor, requester=dict(self.spec.requester),
                                            request_id=self.request_id, clock=self._clock)
            meta = self._native_delivery.preview_metadata()
            png = self._native_delivery.preview_bytes()
            if (type(meta) is not dict
                    or set(meta) != {"app_name", "preview_id", "preview_sha256", "preview_path"}
                    or not all(type(meta[k]) is str and meta[k] and is_clean_single_line(meta[k])
                               for k in meta)
                    or len(meta["app_name"]) > 200 or len(meta["preview_id"]) > 200
                    or meta["preview_path"] != "api/native-preview"
                    or type(png) is not bytes or not png.startswith(b"\x89PNG\r\n\x1a\n")
                    or len(png) > 8 * 1024 * 1024
                    or hashlib.sha256(png).hexdigest() != meta["preview_sha256"]
                    or self._native_delivery.preflight() is not True):
                raise ValueError("native preflight refused")
            self._native_metadata, self._native_png = dict(meta), png
        except Exception:
            self.abort("failed", "native_denied")

    def native_ready(self):
        try:
            self.spec.native_descriptor(self.request_id)  # profile/session/request/lifetime still bound
            return self._native_delivery is not None and self._native_delivery.preflight() is True
        except Exception:
            return False

    def submit_native(self, payload):
        # Password never leaves this server process or enters any storage dispatch.
        self.lc.begin_saving()  # concurrent submit/cancel cannot start a second native consumption
        # Preserve the immutable capture. Carry the minimum private wrapper/capture
        # lifetime in this clock domain plus the *actual opened* submit deadline.
        opened_at = self.lc.opened_at
        assert opened_at is not None  # begin_saving requires an opened request
        deadline = min(self._clock() + self.spec.native_remaining_s(clock=self._clock),
                       opened_at + self.lc.submit_ttl)

        def authorized():
            with self._end_lock:
                try:
                    self.spec.native_descriptor(self.request_id)
                    return (self.lc.state == "saving" and self.lc.deferred is None
                            and self.spec.native_remaining_s(clock=self._clock) > 0)
                except Exception:
                    return False
        confirmation = {k: payload[k] for k in ("preview_id", "preview_sha256", "human_confirmed")}
        try:
            raw = self._native_delivery.consume(payload["password"], confirmation,
                                                deadline=deadline, authorized=authorized)
        except Exception:
            raw = None  # consumption may already have written/pressed; never retry or echo exceptions
        finally:
            payload.clear()
        status = raw.get("status") if type(raw) is dict and raw.get("provenance") == "human_confirmed_window" else None
        target_destroyed = (type(raw) is dict and status == "input_delivered_target_destroyed"
                            and set(raw) == {"status", "provenance", "write_acknowledged",
                                             "press_acknowledged", "original_target_destroyed"}
                            and all(raw[k] is True for k in ("write_acknowledged", "press_acknowledged",
                                                            "original_target_destroyed")))
        raw = None  # return only the fixed, sanitized status vocabulary
        with self._end_lock:
            delivered = status == "input_delivered" or target_destroyed
            denied = status == "denied"
            native_status = "input_delivered" if delivered else ("denied" if denied else "input_cleanup_unknown")
            meta = {"storage": {"type": "native_window"}, "native_status": native_status,
                    "provenance": "human_confirmed_window"}
            if target_destroyed:
                meta["native_cleanup"] = "original_target_destroyed"
            if delivered:
                self.lc.succeed("delivered")
            else:
                self.lc.end_saving("failed", "native_denied" if denied else "result_unknown")
            self.report_terminal(meta=meta, detail={"native_status": native_status,
                                                  "provenance": "human_confirmed_window"})
            if delivered:
                return 200, {"ok": True, "result": {"status": "delivered", "label": self.spec.label, **meta}}
            code, body = _error_body("native_denied" if denied else "result_unknown")
            return code, dict(body, result_unknown=not denied, **meta)

    # -- stores ------------------------------------------------------------------------
    def _store_fields(self, chosen) -> dict:
        """The naming fields of the chosen stores for the storage process (A.9). Never a value."""
        return store_fields(self.spec, chosen)

    def _keychain_fields(self, profile: str) -> dict:
        """The profile whose keychain file the plugin's own item goes to, and the lock setting (docs/protocol.md
        8.4): every storage request carries them."""
        return {"profile": profile, "keychain_lock_after_seconds": self.keychain_lock_after_s}

    def run_create_preflight(self) -> None:
        """The create-time check (A.6): one storage process with ``phase: "preflight"`` over every store of the
        kind, in the requested profile, limited to ``PREFLIGHT_AT_CREATE_TIMEOUT_S``. A store without a check line
        is ``available: false``, ``store_timeout``. The open window starts when this returns. ``keychain_password``
        instead reads the profile's keychain file once (``phase: "inspect"``, docs/protocol.md 8.6)."""
        if self.spec.kind == "macos_login_password":
            self.prepare_native()
            self.lc.restart_open_clock()
            return
        if self.spec.kind == "keychain_password":
            self.keychain_file = self._inspect_keychain_file()
        chosen = [r["store"] for r in self.spec.stores or []]  # the offered rows (aside_vault only when offered)
        if chosen:
            request = {"phase": "preflight", "kind": self.spec.kind, "stores": chosen, "request_id": self.request_id,
                       **self._store_fields(chosen), **self._keychain_fields(self.spec.target_profile)}
            missing = "store_timeout"
            try:
                raw = self.store(resolve_profile_home(self.spec.target_profile, self.spec.hermes_root), request)
            except ProfileError:
                raw, missing = _NO_RESULT, "bad_home"
            except Exception:  # health: allow BLE001 - the reason word only
                raw, missing = _NO_RESULT, "internal_error"
            for s in chosen:
                line = (raw.get("preflight") or {}).get(s)
                if line is None:
                    self.store_status[s] = {"available": False, "reason": missing, "exists": None}
                else:
                    ok = line.get("available") is True
                    if not ok and isinstance(line.get("reason"), str):
                        self.unavailable_reasons.add(line["reason"])
                    self.store_status[s] = {"available": ok, "reason": None if ok else line.get("reason"),
                                            "exists": line.get("exists") if line.get("exists") in (True, False)
                                            else None}
                    ids = line.get("identifiers")
                    if s == "hermes_vault" and isinstance(ids, list):
                        self.existing_identifiers = [i for i in ids if isinstance(i, str)]
                    name = line.get("default_keychain")
                    if s == "keychain" and ok and isinstance(name, str) and name:
                        self.default_keychain = name
        self.lc.restart_open_clock()

    def _inspect_keychain_file(self) -> dict:
        """``{"exists", "needs_current"}`` of the requested profile's keychain file: ``needs_current`` when its state
        is ``changed``. A check that does not answer counts as no file; the save compares again (8.6)."""
        request = {"phase": "inspect", "kind": self.spec.kind, "stores": [], "request_id": self.request_id,
                   **self._keychain_fields(self.spec.target_profile)}
        try:
            raw = self.store(resolve_profile_home(self.spec.target_profile, self.spec.hermes_root), request)
        except Exception:  # health: allow BLE001 - ProfileError or a storage failure: not known
            raw = {}
        line = (raw or {}).get("keychain_file") or {}
        return {"exists": line.get("exists") is True, "needs_current": line.get("password_state") == "changed"}

    def open_keychain_file(self) -> dict:
        """``target.keychain_file`` of the open answer for the keychain-file kinds (docs/protocol.md 3.1)."""
        return {"name": keychain_file_name(self.spec.target_profile), **self.keychain_file}

    def _row_exists(self, name: str):
        """``exists`` of an open answer row: what the create-time check found (``None``: not known)."""
        kc = self.spec.keychain or {}
        if name == "keychain" and kc.get("id") is None:
            return None
        return self.store_status[name]["exists"]

    def open_stores(self) -> list[dict]:
        """``target.stores`` of the open answer (A.6). ``overwrite_allowed``: an ``env`` or ``keychain`` row that
        holds a value and a request that may overwrite it (docs/protocol.md 6); a ``hermes_vault`` row never (the
        page compares the login id with ``target.existing_identifiers``)."""
        kc = self.spec.keychain or {}
        out = []
        for row in self.spec.stores:
            name = row["store"]
            st = self.store_status[name]
            ident = {"env": self.spec.env_var, "hermes_vault": self.spec.origin, "aside_vault": self.spec.origin,
                     "bitwarden": self.spec.origin, "keychain": kc.get("service")}[name]
            exists = self._row_exists(name)
            allowed = name in ("env", "keychain") and exists is True and self.spec.overwrite
            out.append(dict(row, scope="mac" if name in ("keychain", "aside_vault", "bitwarden") else "profile",
                            ident=ident,
                            available=st["available"], unavailable_reason=None if st["available"] else st["reason"],
                            exists=exists, overwrite_allowed=allowed))
        return out

    def overwrite_permission(self, profile: str, vault: Optional[str] = None) -> dict:
        """What a save may overwrite (docs/protocol.md 6): only what the page was told about. A target may be
        overwritten when the request has ``overwrite``, the save goes to the requested profile and the create-time
        check found the target (a login: its id). A keychain item an earlier failed save of this request made
        (``made_items``) held no value before this request and may always be written again."""
        same = self.spec.overwrite and profile == self.spec.target_profile
        kc = self.spec.keychain or {}
        made = kc.get("service") is not None and kc.get("service") in self.made_items
        out = {"env": bool(same and "env" in self.store_status and self._row_exists("env") is True),
               "keychain": bool(made or (same and "keychain" in self.store_status
                                         and self._row_exists("keychain") is True)),
               "login_identifiers": list(self.existing_identifiers) if same else []}
        if self.spec.kind == "login" and self.spec.aside is not None:  # 9.4: only a vault the page warned about
            out["aside_vault"] = bool(self.spec.overwrite and self._aside_count(vault) >= 1)
        if self.spec.kind == "login" and self.spec.bitwarden is True:  # contract 6-1: the request's overwrite only
            out["bitwarden"] = self.spec.overwrite is True
        return out

    def _aside_count(self, vault) -> int:
        """``count`` of the chosen vault account's choice (``-1``: not known or not a choice)."""
        for c in (self.spec.aside or {}).get("choices") or []:
            if c.get("id") == vault:
                return c["count"] if isinstance(c.get("count"), int) else -1
        return -1

    def aside_overwrite_shown(self) -> bool:
        """docs/protocol.md 3.1 ``target.aside.overwrite``: the request has ``overwrite`` and some vault account has
        an item for the site. A save may only edit (overwrite) in a vault account whose ``count`` is 1 or more."""
        return bool(self.spec.overwrite and any(isinstance(c.get("count"), int) and c["count"] >= 1
                                                for c in (self.spec.aside or {}).get("choices") or []))

    def open_keychain(self) -> dict:
        """``target.keychain`` of the open answer (A.6)."""
        kc = self.spec.keychain
        exists = self.store_status["keychain"]["exists"]
        new_item = kc["id"] is not None and not kc["listed"] and exists is False
        own_file = None if kc["listed"] or kc["id"] is None else f"hermes-{self.spec.target_profile}"
        default = self.default_keychain if kc["listed"] and kc["id"] is not None else None
        return {"id": kc["id"], "service": kc["service"], "account": kc["account"], "listed": kc["listed"],
                "new_item": new_item, "label": kc["label"], "used_by": kc["used_by"], "keychain_file": own_file,
                "default_keychain": default}

    def save_request(self, payload: dict, masked_checked: bool) -> dict:
        """The storage process' stdin for a submit (A.9). Holds the value: pass it on and drop it."""
        kind = self.spec.kind
        chosen = payload["stores"]
        if kind in KEYCHAIN_FILE_KINDS:  # docs/protocol.md 8.2, 8.6
            req = {"phase": "save", "kind": kind, "stores": [], "request_id": self.request_id,
                   **self._keychain_fields(payload["target_profile"])}
            if kind == "keychain_password":
                req["expected"] = dict(self.keychain_file)
            req.update({k: payload[k] for k in ("new_password", "current_password", "password") if k in payload})
            return req
        vault = payload.get("aside_vault")
        req = {"phase": "save", "kind": kind, "stores": chosen, "request_id": self.request_id,
               **self._store_fields(chosen), **self._keychain_fields(payload["target_profile"]),
               "overwrite": self.overwrite_permission(payload["target_profile"], vault)}
        if "aside_vault" in chosen:  # docs/protocol.md 9.4: the page's vault and its keychain item (a name only)
            req["aside_vault"] = vault
            req["aside_keychain"] = (self.spec.aside_keychain or {}).get(vault)
        if "bitwarden" in chosen:  # contract 6-1: the session key goes on with the values, on stdin only
            req["bitwarden_session"] = self._bitwarden_session
        if kind == "api_key":
            req.update(env_var=self.spec.env_var, value=payload["value"], masked_check=masked_checked)
        elif kind == "secret":
            req["value"] = payload["value"]
        else:
            req.update({k: payload[k] for k in ("identifier_type", "identifier", "password", "otp_secret")})
        return req

    def _row_ident(self, profile: str) -> dict:
        kc = self.spec.keychain or {}
        return {"env": {"env_var": self.spec.env_var, "profile": profile},
                "hermes_vault": {"origin": self.spec.origin, "profile": profile},
                "aside_vault": {"origin": self.spec.origin}, "bitwarden": {"origin": self.spec.origin},
                "keychain": keychain_ident(kc if kc.get("id") is not None else {}, profile)}

    def start_save(self, home: Path, request: dict, chosen: list, profile: str) -> concurrent.futures.Future:
        """Run the save in the storage thread. The future gets ``(http status, answer body)``."""
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self.save_thread = threading.Thread(target=self._save_worker, args=(home, request, chosen, profile, fut),
                                            name="browser-credentials-save", daemon=True)
        self.save_thread.start()
        return fut

    def _save_worker(self, home: Path, request: dict, chosen: list, profile: str,
                     fut: concurrent.futures.Future) -> None:
        result = _error_body("internal_error")
        try:
            started = time.time()
            try:
                raw = self.store(home, request)
            except Exception:  # health: allow BLE001 - same as a storage process that said nothing
                raw = dict(_NO_RESULT)
            if ("aside_vault" in chosen and "aside_vault" not in (raw.get("stores") or {})
                    and not _stopped_before_writing(raw)):
                raw = self._recover_aside(raw, request, started)
            request.clear()
            with self._end_lock:
                if self.spec.kind in KEYCHAIN_FILE_KINDS:
                    result = self._apply_keychain_file(raw, profile)
                else:
                    result = self._apply_save(save_outcome(chosen, raw, self._row_ident(profile)), profile)
        except Exception:  # health: allow BLE001 - never leave the request in saving
            with self._end_lock:
                if self.lc.state == "saving":
                    self.lc.end_saving("failed", "no_result")
                    self.report_terminal(profile=profile)
        finally:
            fut.set_result(result)

    @staticmethod
    def _recover_aside(raw: dict, request: dict, started: float) -> dict:
        """docs/protocol.md 6.3: the storage process ended without an ``aside_vault`` row (its time limit, or it
        died). Aside may still have finished the statement, so this process reads the vault account's audit log
        itself and runs the cache clean-up (``stores.aside_vault.recover``: ``saved`` true, or null with
        ``unknown`` / ``wrong_vault``). When that check itself fails, the row stays missing and becomes
        ``store_timeout`` / ``no_result``."""
        from .stores import aside_vault
        from .storage import store_request
        sub = store_request("aside_vault", request)
        try:
            row = aside_vault.recover(sub, started)
        except Exception:  # health: allow BLE001 - the reason word only
            row = None
        finally:
            sub.clear()
        if not isinstance(row, dict):
            return raw
        raw = dict(raw, stores=dict(raw.get("stores") or {}))
        raw["stores"]["aside_vault"] = {k: v for k, v in row.items() if k != "store"}
        return raw

    def _storage_of(self, rows: list, profile: str) -> tuple[dict, dict]:
        """The ``storage`` of the answer and of the parent's result (5.3, W-15): the first saved store in the
        order env, hermes_vault, keychain. The parent's copy keeps the vault's ``has_otp``, ``replaced``,
        ``replace_error``."""
        first = next(r for r in rows if r["saved"] is True)
        base = {"profile": profile, "origin": None, "env_var": None, "item_id": None}
        if first["store"] == "env":
            out = dict(base, type="env", env_var=first["env_var"])
            return out, dict(out)
        if first["store"] == "hermes_vault":
            out = dict(base, type="vault", origin=first["origin"], item_id=first["item_id"])
            return out, dict(out, has_otp=bool(first.get("has_otp")), replaced=first.get("replaced") is True,
                             replace_error=first.get("replace_error") is True)
        if first["store"] == "aside_vault":  # 9.4: the vault id only, never the vault account's real id
            out = dict(base, type="aside_vault", origin=first["origin"], vault=first.get("vault"))
            return out, dict(out, replaced=first.get("replaced") is True)
        if first["store"] == "bitwarden":  # contract 6-1: Hermes' handle bw:<item id>
            out = dict(base, type="bitwarden", origin=first["origin"], item_id=first.get("item_id"))
            return out, dict(out, replaced=first.get("replaced") is True)
        out = dict(base, type="keychain", service=first["service"], account=first["account"])
        return out, dict(out)

    def _record_placements(self, rows: list) -> None:
        s = self.spec
        key = placements.key_for(s.kind, env_var=s.env_var, origin=s.origin,
                                 keychain_item=(s.keychain or {}).get("id"))
        try:
            placements.record(s.hermes_root, key, rows, when=_iso(self.wall()))
        except OSError:
            pass

    def _mark_made_items(self, rows: list) -> None:
        """RC-1: a keychain item made by an earlier, failed save of this request (``main_created``) held no value
        before this request. A later save to it is reported as a new item: ``replaced`` false and, outside the
        allow list, ``new_item`` true. A later save to it that fails again is reported as the item made by this
        request: ``main_touched`` false (no earlier value could change) and ``main_created`` true, so the end
        result keeps saying the item was made. Kept in this process' memory only."""
        for r in rows:
            if r.get("store") != "keychain":
                continue
            made_before = r.get("service") in self.made_items
            if r.get("saved") is True and made_before:
                r["replaced"] = False
                if r.get("listed") is not True:
                    r["new_item"] = True
            elif r.get("saved") is not True and made_before:
                r["main_touched"], r["main_created"] = False, True
            elif r.get("main_created") is True:
                self.made_items.add(r.get("service"))

    def _note_keychain_left(self, rows: list) -> None:
        """RC2-1: keep, for the whole request, what this save's keychain line says it left. A line that did not
        save marks ``main_touched`` and ``main_created``; a line that saved clears both (the item now holds the
        value reported as saved). A temporary item that may be left (``notify.tmp_may_be_left``) stays marked."""
        for r in rows:
            if r.get("store") != "keychain":
                continue
            if r.get("saved") is True:
                self.kc_left["main_touched"] = self.kc_left["main_created"] = False
            else:
                for k in ("main_touched", "main_created"):
                    if r.get(k) is True:
                        self.kc_left[k] = True
            if tmp_may_be_left([r]):
                self.kc_left["tmp_left"] = True

    def keychain_left(self) -> Optional[dict]:
        """The end report's ``keychain_left`` (RC2-1): the request's keychain item by service and ``listed``, never
        its account, and the three facts. ``None`` when none of them holds."""
        if not any(self.kc_left.values()):
            return None
        kc = self.spec.keychain or {}
        return {"service": kc.get("service"), "listed": kc.get("listed") is True, **self.kc_left}

    def _apply_save(self, out: dict, profile: str) -> tuple[int, dict]:
        """A.2 "저장 프로세스가 끝났을 때의 갈림" for the storage thread: request state, log, parent result, answer."""
        cat, rows = out["category"], out["rows"]
        self._mark_made_items(rows)
        self._note_keychain_left(rows)
        public = [_public_row(r) for r in rows]
        deferred = self.lc.deferred
        if out["wrote"]:
            self.written_rows = rows
        if cat in ("saved", "unknown"):
            detail: dict = {"stores": [_audit_row(r) for r in rows], "partial": out["partial"]}
            if deferred is not None:
                detail["deferred"] = deferred[0]
            if cat == "saved":
                self.lc.end_saving("saved")
                answer, kept = self._storage_of(rows, profile)
                self._record_placements(rows)
                self.report_terminal(meta={"partial": out["partial"], "stores": rows, "storage": kept},
                                     profile=profile, detail=detail)
                return 200, {"ok": True, "result": {"status": "saved", "partial": out["partial"], "stores": public,
                                                    "storage": answer, "label": self.spec.label}}
            self.lc.end_saving("failed", out["detail"])
            self.report_terminal(meta={"partial": False, "stores": rows}, profile=profile, detail=detail)
            return 422, {"ok": False, "error_code": "storage_failed", "message": MESSAGES["storage_failed"],
                         "result_unknown": True, "stores": public}
        if self.lc.end_saving("retry") != "opened":  # outside the window: the deferred reason, or expired
            self.report_terminal(meta={"stores": rows} if out["wrote"] else None, profile=profile,
                                 detail={"stores": [_audit_row(r) for r in rows]} if out["wrote"] else None)
            return _error_body("deadline_passed")
        if cat == "unavailable":
            self.unavailable_reasons.update(u["reason"] for u in out["unavailable"] if isinstance(u.get("reason"), str))
            failed = store_words(out["unavailable"], "reason")
            word = ends_request(failed, self.spec.stores, self._usable())
            if word is not None:  # 7-8: nothing on the page can fix it
                return self._end_now(word, failed, profile)
            self._attempt_failed("store_unavailable", stores=failed, audit_detail={"stores": out["unavailable"]},
                                 audit_profile=profile)
            return 422, {"ok": False, "error_code": "store_unavailable", "message": MESSAGES["store_unavailable"],
                         "stores": out["unavailable"]}
        if cat == "masked":
            return self.fail("masked_value", profile)
        failed = store_words(rows, "error")
        word = ends_request(failed, self.spec.stores, self._usable())
        if word is not None:  # 7-8: every store it went to refused it on the store's side, nothing else to use
            return self._end_now(word, failed, profile, rows=rows)
        return self.fail("storage_failed", profile, body_extra={"result_unknown": False, "stores": public},
                         audit_extra={"stores": [_audit_row(r) for r in rows]}, stores=failed)

    def _usable(self) -> dict:
        """Store name -> whether the create-time check found it usable (``store_status``)."""
        return {s: st.get("available") is True for s, st in self.store_status.items()}

    def _end_now(self, word: str, failed: list, profile: Optional[str], rows: Optional[list] = None,
                 code: str = ENDED_CODE) -> tuple:
        """docs/protocol.md 6.3 (7-8): a submit the page cannot fix ends the request ``failed`` with ``word`` as the
        end reason, at once. The page gets 422 ``store_failed`` (``code``: the answer word the page gets); the
        parent gets the end report with this attempt last in ``attempts``. Called back in ``opened`` (after
        ``end_saving("retry")``)."""
        self.attempts.append(attempt_entry(len(self.attempts) + 1, code, failed))
        self.lc.end_now(word)
        detail: dict = {"error_code": code,
                        "stores": [_audit_row(r) for r in rows] if rows is not None else [dict(f) for f in failed]}
        self.report_terminal(meta={"stores": rows} if rows is not None else None, profile=profile, detail=detail)
        return 422, {"ok": False, "error_code": ENDED_CODE, "message": MESSAGES[ENDED_CODE],
                     "stores": [{"store": f["store"], "reason": f["error"]} for f in failed]}

    def _attempt_failed(self, code: str, *, stores=(), audit_detail: Optional[dict] = None,
                        audit_profile: Optional[str] = None) -> None:
        """A failed submit that leaves the request open (docs/protocol.md 6.3, 11): its log line (``failed``,
        ``final: false``), its entry in ``attempts`` and one ``attempt_failed`` line for the parent."""
        entry = attempt_entry(len(self.attempts) + 1, code, list(stores))
        self.attempts.append(entry)
        det = {"error_code": code, **(audit_detail or {}), "attempt": self.lc.failures, "final": False}
        self.audit.write("failed", detail=det, profile=audit_profile)
        if self.on_attempt is not None:
            try:
                self.on_attempt(attempt_event(entry, self.lc.failures))
            except Exception:  # health: allow BLE001 - a lost line must not fail the submit
                pass

    def _apply_keychain_file(self, raw: dict, profile: str) -> tuple[int, dict]:
        """docs/protocol.md 6.3 for ``keychain_password`` and ``keychain_unlock``: the storage process' one
        ``keychain_file`` line. Done: ``saved`` with ``storage.action``. Not known (no line, the time limit, a
        ``security`` call past its limit): ``failed``. Otherwise nothing changed and the request goes back to
        ``opened``: ``wrong_password`` (counts), ``keychain_state_changed`` / ``keychain_missing`` (422
        ``store_unavailable``, does not count), any other word (``storage_failed``, counts)."""
        line = raw.get("keychain_file") if isinstance(raw.get("keychain_file"), dict) else None
        deferred = self.lc.deferred
        detail: dict = {"stores": [], "partial": False}
        if deferred is not None:
            detail["deferred"] = deferred[0]
        name = keychain_file_name(profile)
        if line is not None and line.get("ok") is True:
            action = line.get("action")
            self.lc.end_saving("saved")
            storage = {"type": "keychain_file", "keychain_file": name, "action": action, "profile": profile}
            state = line.get("password_state") if line.get("password_state") in ("initial", "changed") else None
            file_meta: dict = {"name": name, "password_state": state}
            if self.spec.kind == "keychain_unlock":  # the auto-lock time the file has (docs/protocol.md 11.5)
                secs = line.get("lock_after_seconds")
                file_meta["lock_after_seconds"] = (secs if isinstance(secs, int) and not isinstance(secs, bool)
                                                   and secs >= 0 else None)
            self.report_terminal(meta={"partial": False, "stores": [], "storage": storage,
                                       "keychain_file": file_meta},
                                 profile=profile, detail=dict(detail, action=action))
            return 200, {"ok": True, "result": {"status": "saved", "partial": False, "stores": [],
                                                "storage": storage, "label": self.spec.label}}
        error = line.get("error") if line is not None and isinstance(line.get("error"), str) else None
        if line is None or error in (None, "keychain_timeout"):
            unknown = "store_timeout" if raw.get("timed_out") or error == "keychain_timeout" else "no_result"
            self.lc.end_saving("failed", unknown)
            self.report_terminal(meta={"partial": False, "stores": []}, profile=profile, detail=detail)
            return 422, {"ok": False, "error_code": "storage_failed", "message": MESSAGES["storage_failed"],
                         "result_unknown": True, "stores": []}
        if self.lc.end_saving("retry") != "opened":  # outside the window: the deferred reason, or expired
            self.report_terminal(profile=profile)
            return _error_body("deadline_passed")
        if error in KEYCHAIN_FILE_END_WORDS:  # 7-8: the page cannot fix a keychain that changed or went away
            # The page keeps its own answer for this (it already stops offering to send, ui/src/App.tsx stale);
            # the request ends so the agent and the link message know at once.
            self._end_now(error, [], profile, code="store_unavailable")
            return 422, {"ok": False, "error_code": "store_unavailable", "message": MESSAGES["store_unavailable"],
                         "stores": [], "reason": error}
        if error == "wrong_password":
            return self.fail("wrong_password", profile)
        return self.fail("storage_failed", profile, body_extra={"result_unknown": False, "stores": []},
                         audit_extra={"reason": error})

    def fail(self, code: str, profile: Optional[str], body_extra: Optional[dict] = None,
             audit_extra: Optional[dict] = None, stores=()) -> tuple[int, dict]:
        """A failed submit that counts toward the five (A.3). Returns ``(status, body)``. ``stores``: ``[{"store",
        "error"}]`` of the stores the submit went to (its ``attempts`` entry, docs/protocol.md 11). Under the end
        lock, like the save's result: the deadline watcher cannot end and report the request between counting this
        failure and recording its attempt (the end report would miss it)."""
        with self._end_lock:
            return self._fail(code, profile, body_extra, audit_extra, stores)

    def _fail(self, code: str, profile: Optional[str], body_extra: Optional[dict], audit_extra: Optional[dict],
              stores) -> tuple[int, dict]:
        final = self.lc.record_failure(code)
        if final == code:
            self._attempt_failed(code, stores=stores, audit_detail=audit_extra,
                                 audit_profile=profile if code in ("storage_failed", "masked_value") else None)
            status, body = _error_body(code)
            body.update(body_extra or {})
            return status, body
        self.attempts.append(attempt_entry(len(self.attempts) + 1, code, list(stores)))
        det = {"error_code": code, **(audit_extra or {}), "attempt": self.lc.failures, "final": True}
        self.report_terminal(detail=det)
        return _error_body(final)

    # -- payload validation ------------------------------------------------------------
    def _check_stores(self, value) -> list[str]:
        """A.7: required, one or more, no repeats, a subset of the open answer's stores, every ``fixed`` one."""
        names = [r["store"] for r in self.spec.stores]
        fixed = {r["store"] for r in self.spec.stores if r["fixed"]}
        if (not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value)
                or len(set(value)) != len(value) or not set(value) <= set(names) or not fixed <= set(value)):
            raise PayloadError("stores")
        return [s for s in STORE_NAMES if s in value]

    def validate_plain(self, raw: bytes) -> dict:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise PayloadError("not json") from None
        if not isinstance(data, dict) or data.get("kind") != self.spec.kind:
            raise PayloadError("kind mismatch")
        kind = self.spec.kind

        def text(name: str, *, required: bool = True, limit: int = MAX_VALUE_CHARS, single_line: bool = True) -> str:
            v = data.get(name, "" if not required else None)
            if not isinstance(v, str) or (required and not v) or len(v) > limit or "\x00" in v:
                raise PayloadError(name)
            # One line as str.splitlines() sees it, no control/line/paragraph separators (S-2).
            # An optional field may stay empty.
            if single_line and v and not is_clean_single_line(v):
                raise PayloadError(name)
            return v

        if kind == "macos_login_password":
            if set(data) != {"kind", "password", "preview_id", "preview_sha256", "human_confirmed"}:
                raise PayloadError("fields")
            meta = self._native_metadata
            if (data.get("human_confirmed") is not True or meta is None or not self._native_preview_seen
                    or type(data.get("preview_id")) is not str or data["preview_id"] != meta["preview_id"]
                    or type(data.get("preview_sha256")) is not str
                    or data["preview_sha256"] != meta["preview_sha256"]):
                raise PayloadError("confirmation")
            password = text("password", limit=1024)
            return {"kind": kind, "target_profile": self.spec.target_profile, "password": password,
                    **{k: data[k] for k in ("preview_id", "preview_sha256", "human_confirmed")}}
        if kind == "otp_code":
            if set(data) != {"kind", "code"}:
                raise PayloadError("fields")
            code = text("code", limit=64).strip()
            if not code or any(ord(c) < 32 or ord(c) == 127 for c in code):
                raise PayloadError("code")
            return {"kind": kind, "target_profile": self.spec.target_profile, "code": code}
        if kind == "bitwarden_unlock":  # docs/protocol.md 4: one line, 1-1024 characters, nothing trimmed
            password = data.get("password")
            if set(data) != {"kind", "password"} or not isinstance(password, str) \
                    or not 1 <= len(password) <= BITWARDEN_PASSWORD_MAX_CHARS or "\x00" in password \
                    or password.splitlines() != [password]:
                raise PayloadError("password")
            return {"kind": kind, "target_profile": self.spec.target_profile, "password": password}
        if kind == "aside_unlock":  # docs/protocol.md 4: the Aside password and the chosen vault id
            password, chosen = data.get("password"), data.get("aside_vault")
            if set(data) != {"kind", "password", "aside_vault"}:
                raise PayloadError("fields")
            if not isinstance(chosen, str) or chosen not in self.spec.aside_ids():
                raise PayloadError("aside_vault")
            if not isinstance(password, str) or not 1 <= len(password) <= ASIDE_PASSWORD_MAX_CHARS \
                    or "\x00" in password or password.splitlines() != [password]:
                raise PayloadError("password")
            return {"kind": kind, "target_profile": self.spec.target_profile, "password": password,
                    "aside_vault": chosen}
        if kind in KEYCHAIN_FILE_KINDS:
            return self._validate_keychain_file(data)

        allowed = {"api_key": {"kind", "target_profile", "value", "stores"},
                   "secret": {"kind", "target_profile", "value", "stores"},
                   "login": {"kind", "target_profile", "identifier_type", "identifier", "password", "otp_secret",
                             "stores", "aside_vault"}}[kind]
        required = allowed - ({"otp_secret", "aside_vault"} if kind == "login" else set())
        if not required <= set(data) <= allowed:
            raise PayloadError("fields")
        profile = data.get("target_profile")
        if profile not in self.profiles:
            raise PayloadError("target_profile")
        if (not self.spec.profile_editable or kind == "secret") and profile != self.spec.target_profile:
            raise PayloadError("target_profile")  # A.7: the page sends the requested profile for secret
        stores = self._check_stores(data.get("stores"))
        if kind == "api_key":
            value = text("value")
            if not value.isascii():  # Hermes' save_env_value would silently drop non-ASCII characters
                raise PayloadError("value")
            return {"kind": kind, "target_profile": profile, "value": value, "stores": stores}
        if kind == "secret":
            if not is_keychain_value(data.get("value")):  # plan 3.1
                raise PayloadError("value")
            return {"kind": kind, "target_profile": profile, "value": data["value"], "stores": stores}
        if data.get("identifier_type") not in LOGIN_IDENTIFIER_TYPES:
            raise PayloadError("identifier_type")
        # docs/protocol.md 4: aside_vault is there exactly when the Aside row is on, and is one of the choices
        if ("aside_vault" in stores) != ("aside_vault" in data):
            raise PayloadError("aside_vault")
        if "aside_vault" in data and (not isinstance(data["aside_vault"], str)
                                      or data["aside_vault"] not in self.spec.aside_ids()):
            raise PayloadError("aside_vault")
        out = {"kind": kind, "target_profile": profile, "identifier_type": data["identifier_type"],
               "identifier": text("identifier", limit=512).strip() or self._raise("identifier"),
               "password": text("password", limit=4096), "otp_secret": text("otp_secret", required=False, limit=1024),
               "stores": stores}
        if "aside_vault" in data:
            out["aside_vault"] = data["aside_vault"]
        return out

    def _validate_keychain_file(self, data: dict) -> dict:
        """docs/protocol.md 4: ``keychain_password`` sends ``new_password`` and, only when the open answer said
        ``needs_current``, ``current_password``; ``keychain_unlock`` sends ``password``. Every one keeps the keychain
        password rule; ``target_profile`` is the requested profile. The confirmation box stays on the page."""
        if self.spec.kind == "keychain_password":
            names = ("new_password",) + (("current_password",) if self.keychain_file["needs_current"] else ())
        else:
            names = ("password",)
        if set(data) != {"kind", "target_profile", *names}:
            raise PayloadError("fields")
        if data.get("target_profile") != self.spec.target_profile:
            raise PayloadError("target_profile")
        if not all(keychain_password_ok(data.get(n)) for n in names):
            raise PayloadError("password")
        return {"kind": self.spec.kind, "target_profile": self.spec.target_profile, "stores": [],
                **{n: data[n] for n in names}}

    @staticmethod
    def _raise(name: str):
        raise PayloadError(name)


# --- ASGI app --------------------------------------------------------------------------------

def _json_response(status: int, body: dict, background: Optional[Callable[[], Any]] = None):
    from starlette.background import BackgroundTask
    from starlette.responses import JSONResponse

    return JSONResponse(body, status_code=status, background=BackgroundTask(background) if background else None)


def _error(code: str, background=None):
    status, body = _error_body(code)
    return _json_response(status, body, background)


class SecurityHeaders:
    """Pure ASGI middleware: the 5.5 headers on every HTTP response, no Server header."""

    def __init__(self, app):
        self.app = app
        self._headers = [(k.lower().encode(), v.encode()) for k, v in SECURITY_HEADERS.items()]
        self._names = {k for k, _ in self._headers}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def wrapped(message):
            if message["type"] == "http.response.start":
                hdrs = [(k, v) for k, v in message.get("headers", []) if k.lower() not in self._names
                        and k.lower() != b"server"]
                message = dict(message, headers=hdrs + self._headers)
            await send(message)

        return await self.app(scope, receive, wrapped)


def create_app(ctx: ServerContext, on_response_sent: Optional[Callable[[], None]] = None):
    """Build the ASGI app. ``on_response_sent`` runs after any response that ended the request."""
    from starlette.requests import Request
    from starlette.responses import FileResponse, PlainTextResponse

    def after_terminal():
        return on_response_sent if (ctx.lc.is_terminal and on_response_sent) else None

    async def read_json(request: Request):
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return None, _error("unsupported_media_type")
        origin = request.headers.get("origin")
        if origin is not None and origin not in ctx.allowed_origins:
            return None, _error("bad_origin")
        try:
            declared = int(request.headers.get("content-length", "0") or 0)
        except ValueError:
            declared = 0
        if declared > MAX_BODY_BYTES:
            return None, _error("payload_too_large")
        chunks, total = [], 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_BODY_BYTES:
                return None, _error("payload_too_large")
            chunks.append(chunk)
        try:
            data = json.loads(b"".join(chunks).decode("utf-8") or "null")
        except (UnicodeDecodeError, ValueError):
            data = None
        if not isinstance(data, dict):
            return None, _error("invalid_payload")
        return data, None

    def serve_static(rel: str):
        if not ctx.lc.page_allowed():
            ctx.report_end()
            return PlainTextResponse(MESSAGES["gone"], status_code=410, background=_bg(after_terminal()))
        rel = rel or "index.html"
        parts = rel.split("/")
        if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            return _error("not_found")
        target = (ctx.static_dir / rel).resolve()
        try:
            target.relative_to(ctx.static_dir)
        except ValueError:
            return _error("not_found")
        if not target.is_file():
            return _error("not_found")
        media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if media.startswith("text/") or media in ("application/javascript",):
            media += "; charset=utf-8"
        return FileResponse(target, media_type=media)

    async def api_open():
        if ctx.spec.kind == "macos_login_password":
            ctx.tick()
        if ctx.spec.kind == "macos_login_password" and not ctx.lc.is_terminal and not ctx.native_ready():
            ctx.abort("failed", "native_denied")
            return _error("gone", after_terminal())
        sid = os.urandom(32)
        try:
            opened = ctx.lc.open(sid)
        except LifecycleError as exc:
            ctx.report_end()
            if exc.code == "expired":  # the page says how long the link could be opened (docs/protocol.md 5)
                status, body = _error_body(exc.code)
                return _json_response(status, dict(body, open_deadline_s=int(ctx.lc.open_ttl)), after_terminal())
            return _error(exc.code, after_terminal())
        del opened
        if ctx.spec.kind == "macos_login_password":
            ctx.lc.submit_ttl = min(ctx.lc.submit_ttl, ctx.spec.native_remaining_s(clock=ctx._clock))
        opened_at = ctx.wall()
        ctx.audit.write("opened")
        s = ctx.spec
        target = {"profile": s.target_profile, "profiles": list(ctx.profiles),
                  "profile_editable": s.profile_editable, "env_var": s.env_var, "origin": s.origin,
                  "site": s.site, "stores": ctx.open_stores(), "overwrite": s.overwrite}
        if s.kind == "macos_login_password":
            target["native"] = dict(ctx._native_metadata)
        if "keychain" in KIND_STORES[s.kind]:
            target["keychain"] = ctx.open_keychain()
        if s.kind in KEYCHAIN_FILE_KINDS:
            target["keychain_file"] = ctx.open_keychain_file()
        if s.kind == "login":
            target["existing_identifiers"] = list(ctx.existing_identifiers)
        if s.aside is not None:  # docs/protocol.md 5: the only place a vault account's e-mail is shown
            target["aside"] = {"choices": [dict(c) for c in s.aside["choices"]], "selected": s.aside["selected"]}
            if s.kind == "login":  # 3.1: the page may say "같은 아이디의 항목이 있으면 덮어씁니다"
                target["aside"]["overwrite"] = ctx.aside_overwrite_shown()
        return _json_response(200, {
            "v": PROTOCOL_VERSION, "request_id": ctx.request_id, "kind": s.kind,
            "purpose": s.purpose, "label": s.label,
            "requester": {"type": s.requester["type"], "profile": s.requester["profile"]},
            "target": target,
            "server_public_key": ctx.key.public_b64, "sid": b64u_encode(sid),
            "submit_deadline_s": int(ctx.lc.submit_ttl), "opened_at": _iso(opened_at)})

    def saving_refusal():
        """A.2: a second submit while saving is answered at once, never queued behind ``submit_lock``."""
        ctx.audit.write("failed", detail={"error_code": "saving_in_progress", "attempt": ctx.lc.failures,
                                          "final": False})
        return _error("saving_in_progress")

    async def api_submit(body: dict):
        if ctx.lc.state == "saving":
            return saving_refusal()
        async with ctx.submit_lock:
            if ctx.lc.state == "saving":
                return saving_refusal()
            fut, answer = await _checked_submit(body)
        if fut is not None:
            answer = await asyncio.wrap_future(fut)
        status, payload = answer
        return _json_response(status, payload, after_terminal())

    async def _checked_submit(body: dict):
        """Every check of a submit, then ``saving`` and the storage thread. Returns ``(future, None)`` once the
        save runs, else ``(None, (status, body))``."""
        ctx.audit.write("submitted", detail={"attempt": ctx.lc.failures + 1})
        if ctx.spec.kind == "macos_login_password":
            ctx.tick()
        chosen: Optional[str] = None
        try:
            try:
                sid = b64u_decode(body.get("sid"), length=32)
            except CryptoFormatError:
                sid = b""
            ctx.lc.check_submit(sid)
            if body.get("v") != PROTOCOL_VERSION:
                raise PayloadError("v")
            cpub = b64u_decode(body.get("client_public_key"), length=65)
            iv = b64u_decode(body.get("iv"), length=12)
            ct = b64u_decode(body.get("ciphertext"))
            if len(ct) < 17:
                raise PayloadError("ciphertext")
            ctx.lc.mark_seen(cpub, iv)
            plain = ctx.key.decrypt(cpub, sid, iv, ct, ctx.request_id.encode("utf-8"))
            try:
                payload = ctx.validate_plain(plain)
            finally:
                plain = b""
            chosen = payload["target_profile"]
            s = ctx.spec
            if s.kind == "macos_login_password":
                if not ctx.native_ready():
                    payload.clear()
                    ctx.abort("failed", "native_denied")
                    return None, _error_body("gone")
                return None, ctx.submit_native(payload)
            if s.kind == "otp_code":
                ctx.lc.succeed("delivered")
                storage = {"profile": chosen, "origin": None, "env_var": None, "item_id": None,
                           "type": "browser_page"}
                ctx.report_terminal(meta={"storage": {"type": "browser_page", "site": s.site}},
                                    code=payload["code"], profile=chosen)
                payload = None
                return None, (200, {"ok": True, "result": {"status": "delivered", "storage": storage,
                                                           "label": s.label}})
            if s.kind == "bitwarden_unlock":  # the password goes to the parent once, as a code does (4.1)
                ctx.lc.succeed("delivered")
                storage = {"profile": chosen, "origin": None, "env_var": None, "item_id": None, "type": "bitwarden"}
                ctx.report_terminal(meta={"storage": {"type": "bitwarden"}}, code=payload["password"],
                                    profile=chosen)
                payload = None
                return None, (200, {"ok": True, "result": {"status": "delivered", "storage": storage,
                                                           "label": s.label}})
            if s.kind == "aside_unlock":  # the password goes to the parent once; the vault id is not a value
                ctx.lc.succeed("delivered")
                storage = {"profile": chosen, "origin": None, "env_var": None, "item_id": None, "type": "aside"}
                ctx.report_terminal(meta={"storage": {"type": "aside"}, "aside_vault": payload["aside_vault"]},
                                    code=payload["password"], profile=chosen)
                payload = None
                return None, (200, {"ok": True, "result": {"status": "delivered", "storage": storage,
                                                           "label": s.label}})
            masked_checked = False
            if s.kind == "api_key":  # plan 5.2: before saving, in this process, stdout kept for ready/done
                refuse = ctx.masked_check()
                if refuse is not None:
                    masked_checked = True
                    try:
                        with contextlib.redirect_stdout(sys.stderr):
                            refuse(s.env_var, payload["value"])
                    except ValueError:
                        payload = None
                        answer = ctx.fail("masked_value", chosen)
                        ctx.lc.note_failed_save()  # RC-2: a value was sent and not saved (opened only)
                        return None, answer
                    except Exception:  # health: allow BLE001 - the storage process checks again
                        masked_checked = False
            try:
                home = resolve_profile_home(chosen, s.hermes_root)
            except ProfileError:
                payload = None
                answer = ctx.fail("storage_failed", chosen, body_extra={"result_unknown": False, "stores": []})
                ctx.lc.note_failed_save()  # RC-2: a value was sent and not saved (opened only)
                return None, answer
            request = ctx.save_request(payload, masked_checked)
            stores = list(payload["stores"])
            payload = None
            ctx.lc.begin_saving()
            ctx.audit.write("saving", detail={"stores": stores}, profile=chosen)
            fut = ctx.start_save(home, request, stores, chosen)
            request = None
            return fut, None
        except LifecycleError as exc:
            failure = exc.code if exc.code in ("bad_sid", "replayed") else None
            if failure is None:
                ctx.report_end()
                return None, _error_body(exc.code)
            return None, ctx.fail(failure, chosen)
        except (CryptoFormatError, PayloadError):
            return None, ctx.fail("invalid_payload", chosen)
        except DecryptError:
            return None, ctx.fail("decrypt_failed", chosen)

    async def api_cancel(body: dict):
        try:
            sid = b64u_decode(body.get("sid"), length=32)
        except CryptoFormatError:
            sid = b""
        try:
            ctx.lc.cancel(sid)
        except LifecycleError as exc:
            return _error(exc.code)
        ctx.report_terminal()
        return _json_response(200, {"ok": True, "result": {"status": "cancelled"}}, after_terminal())

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        request = Request(scope, receive)
        response = await dispatch(request)
        await response(scope, receive, send)

    async def dispatch(request: Request):
        try:
            path = request.scope.get("path", "")
            if not path.startswith(ctx.prefix):
                return _error("not_found")
            rel = path[len(ctx.prefix):]
            if rel == "api/native-preview" and ctx.spec.kind == "macos_login_password":
                if request.method not in ("GET", "HEAD"):
                    return _error("method_not_allowed")
                ctx.tick()
                if ctx.lc.state != "opened":
                    return _error("gone", after_terminal())
                if not ctx.native_ready():
                    ctx.abort("failed", "native_denied")
                    return _error("gone", after_terminal())
                from starlette.responses import Response
                if request.method == "GET":
                    ctx._native_preview_seen = True
                return Response(ctx._native_png if request.method == "GET" else b"", media_type="image/png")
            if rel.startswith("api/") or rel == "api":
                if request.method != "POST":
                    return _error("method_not_allowed")
                name = rel[len("api/"):]
                if name not in ("open", "submit", "cancel"):
                    return _error("not_found")
                body, err = await read_json(request)
                if err is not None:
                    return err
                if name == "open":
                    return await api_open()
                if name == "submit":
                    return await api_submit(body)
                return await api_cancel(body)
            if request.method not in ("GET", "HEAD"):
                return _error("method_not_allowed")
            return serve_static(unquote(rel))
        except Exception:  # never leak details (or values) through tracebacks
            return _error("internal_error")

    return SecurityHeaders(app)


def _bg(fn):
    from starlette.background import BackgroundTask

    return BackgroundTask(fn) if fn else None


# --- process entry point -------------------------------------------------------------------------

_EMIT_LOCK = threading.Lock()


def _emit(obj: dict) -> None:
    """One result line for the parent. A parent that is gone (closed pipe) must not end the calling thread:
    the supervise loop then sees the missing parent and ends the request. The storage thread and the submit path
    (``attempt_failed``) and the main thread write lines, so one lock keeps each line whole."""
    try:
        with _EMIT_LOCK:
            sys.stdout.write(json.dumps(obj) + "\n")
            sys.stdout.flush()
    except (OSError, ValueError):
        pass


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def main(*, native_factory=None) -> int:
    import uvicorn

    from .serve import FunnelNotAllowed, ServeError, ServeManager, https_port_of

    class _Server(uvicorn.Server):
        """uvicorn re-raises SIGTERM after shutdown (0.41.0 ``capture_signals``), so the process would die with
        -15 and no ``done`` line (A.2 "종료 신호 처리"). This server leaves the signals to :func:`main`."""

        @contextlib.contextmanager
        def capture_signals(self):
            yield

    sigterm = threading.Event()
    # The handler only raises a flag; the supervisor thread acts on it (no locks taken inside a signal handler).
    signal.signal(signal.SIGTERM, lambda signum, frame: sigterm.set())

    line = sys.stdin.readline()
    cfg = json.loads(line)
    line = ""
    token, request_id = cfg["token"], cfg["request_id"]
    spec = RequestSpec.from_server_config(cfg, request_id=request_id)
    cfg.pop("native_request", None)  # inherited nonsecret descriptor is retained only by the private spec
    parent_pid = int(cfg["parent_pid"])
    active_file = Path(cfg["active_file"]) if cfg.get("active_file") else None
    serve = ServeManager(bin=cfg.get("tailscale_bin"))
    https_port = https_port_of(cfg.get("https_port"))

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    port = sock.getsockname()[1]

    outcome: dict = {}
    stop = threading.Event()

    def on_terminal(status, meta, code):
        outcome.update(status=status, meta=meta, code=code)

    ctx = ServerContext(spec, token=token, request_id=request_id, static_dir=cfg["static_dir"],
                        public_host=cfg["public_host"], port=port, on_terminal=on_terminal,
                        python=cfg.get("python") or sys.executable, ttls=cfg.get("ttls"),
                        keychain_lock_after_s=cfg.get("keychain_lock_after_s"), https_port=https_port,
                        keychain_dir=cfg.get("keychain_dir"), on_attempt=_emit,
                        native_factory=native_factory, bitwarden_session=cfg.pop("bitwarden_session", None))

    config = uvicorn.Config(create_app(ctx, on_response_sent=stop.set), log_level="warning", access_log=False,
                            server_header=False, date_header=False, lifespan="off", ws="none",
                            timeout_graceful_shutdown=1, timeout_keep_alive=2)
    server = _Server(config)

    serve_added = False
    funnel = cfg.get("funnel") is True
    try:
        if funnel:
            serve.add(token, port, funnel=True, https_port=https_port)
        else:
            serve.add(token, port, https_port=https_port)
        serve_added = True
    except FunnelNotAllowed as exc:  # never falls back to Serve: the link would not open where it was promised
        ctx.abort("failed", "funnel_not_allowed")
        sys.stderr.write(f"browser-credentials: {exc}\n")
    except ServeError as exc:
        ctx.abort("failed", "serve_add_failed")
        sys.stderr.write(f"browser-credentials: {exc}\n")
    else:
        ctx.audit.write("created", detail={"port": port})
        ctx.run_create_preflight()  # before ready; the open window starts when it returns (A.6)

    stdin_closed = threading.Event()

    def watch_stdin():
        try:
            while sys.stdin.read(4096):
                pass
        except Exception:
            pass
        stdin_closed.set()

    def supervise():
        while not server.started and not server.should_exit and not sigterm.is_set():
            time.sleep(0.02)
        if server.started and not ctx.lc.is_terminal and not sigterm.is_set():
            _emit({"event": "ready", "url": link_url(ctx.public_host, https_port, token), "request_id": request_id,
                   "port": port})
        while not server.should_exit:
            if stop.is_set():
                time.sleep(0.05)  # let the final response flush
                break
            # While saving, the three below only record the deferred reason (abort returns False).
            if sigterm.is_set() and ctx.abort("cancelled", "terminated"):
                break
            if ctx.tick():
                break
            if stdin_closed.is_set() or not _pid_alive(parent_pid) or os.getppid() != parent_pid:
                if ctx.abort("cancelled", "parent_gone"):
                    break
            if ctx.lc.is_terminal:
                break
            time.sleep(0.1)
        server.should_exit = True

    threading.Thread(target=watch_stdin, daemon=True).start()
    sup = threading.Thread(target=supervise, daemon=True)
    sup.start()
    if serve_added:
        try:
            server.run(sockets=[sock])
        except BaseException:
            pass
    server.should_exit = True
    if ctx.save_thread is not None:
        ctx.save_thread.join()  # the storage thread applies the result before done (A.2)
    if not ctx.lc.is_terminal:
        ctx.abort("cancelled", "terminated")
    removed = serve.remove(token, https_port) if serve_added else False
    ctx.audit.write("cleanup", detail={"serve_removed": removed, "by": "server"})
    if active_file is not None:
        try:
            active_file.unlink()
        except FileNotFoundError:
            pass
    done = {"event": "done", "status": outcome.get("status", ctx.lc.state), "meta": outcome.get("meta", {})}
    if outcome.get("code") is not None and done["status"] == "delivered":
        done["code"] = outcome["code"]
    _emit(done)
    outcome.clear()
    try:
        sock.close()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
