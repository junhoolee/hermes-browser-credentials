"""A login saved to Bitwarden from the input page, end to end (contract 6-1 card 3, "끝까지 가는 시험 흐름").

(1) The agent asks for a login with ``stores`` ``bitwarden``; (2) the page's submit runs the real server and storage
processes, whose ``bitwarden`` store calls the fake ``bw``; (3) the result row's ``item_id`` is
``bw:browser-credentials-test-1``; (4) Hermes' own ``BitwardenLoginBackend.list_items()`` lists that handle and the
site; (5) ``browser_credentials_login`` takes the handle and the scripted page ends ``submitted``.

The session key is put in Hermes' token store of this process (as the core's unlock does) and given to the fake
``bw`` as its only valid ``BW_SESSION``. No test reaches the real ``bw``.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from browser_credentials.storage import PLUGIN_ROOT
from test_bitwarden_precheck import core_session, login_args  # noqa: F401  (fixture reuse)
from test_login_flow_plugin import SITE, hermes_page, login_svc  # noqa: F401  (fixture reuse)
from test_plugin import browser_side, env, everything_sent, live_handle, run_bg  # noqa: F401  (fixture reuse)
from test_store_bitwarden import OTP, PASSWORD, SESSION, USER, BwWorld

ORIGIN = SITE  # the scripted login page's site


@pytest.fixture
def world(tmp_path, monkeypatch):
    return BwWorld(tmp_path, monkeypatch)


def save_through_the_page(svc, hermes_root, *, otp=OTP) -> tuple:
    """Steps 1-3: a login request with the Bitwarden row on, the page's submit, the tool result."""
    t, box = run_bg(svc.tool_request, login_args(origin=ORIGIN, stores=[{"store": "bitwarden"}]))
    h = live_handle(svc)
    active = [p.read_text() for p in hermes_root.rglob("secure-input/active/*.json")]
    browser_side(svc, "submit", {"kind": "login", "target_profile": "default", "identifier_type": "email",
                                 "identifier": USER, "password": PASSWORD, "otp_secret": otp,
                                 "stores": ["bitwarden"]})
    t.join(60)
    assert not t.is_alive()
    return json.loads(box["r"]), box["r"], active, h


def test_bitwarden_saved_login_is_listed_by_core_backend(env, world, hermes_root, core_session):  # noqa: F811
    core_session()
    svc = env()
    res, _raw, _active, _h = save_through_the_page(svc, hermes_root)
    assert res["success"] is True and res["status"] == "saved", res
    (row,) = [r for r in res["stores"] if r["store"] == "bitwarden"]
    assert row["saved"] is True and row["item_id"] == "bw:browser-credentials-test-1" and row["origin"] == ORIGIN
    assert row["sync"] == "ok"
    # (4) Hermes' own Bitwarden backend, with the same session key in its token store
    from agent.vault_backends.bitwarden import BitwardenLoginBackend
    listed = {(m.id, m.origin, m.identifier) for m in BitwardenLoginBackend().list_items()}
    assert ("bw:browser-credentials-test-1", ORIGIN, USER) in listed
    assert world.leaks_in_args() == 0
    assert [c["argv"][:2] for c in world.fake.calls() if c["argv"][0] in ("create", "edit")] == [["create", "item"]]


def test_login_tool_accepts_bw_handle(env, world, hermes_root, core_session, hermes_page):  # noqa: F811
    core_session()
    res, _raw, _active, _h = save_through_the_page(env(), hermes_root)
    handle = next(r["item_id"] for r in res["stores"] if r["store"] == "bitwarden")
    assert handle == "bw:browser-credentials-test-1"
    page, writes, clock = hermes_page
    svc, ctx = login_svc(page, clock)
    raw = svc.tool_login({"handle": handle}, task_id="task-bw-login")
    out = json.loads(raw)
    # The scripted page then shows its code screen: Hermes' Bitwarden list has no "has an authenticator key"
    # flag, so the flow ends submitted there and leaves the code to the next step.
    assert out == {"success": True, "outcome": "submitted", "final_url": SITE + "/verify"}
    assert page.typed == [("login", USER, None)]
    calls = [(name, args.get("action"), args.get("handle")) for name, args, _kw in ctx.dispatched]
    assert ("browser_vault", "fill", handle) in calls
    assert any(PASSWORD in w for w in writes)  # Hermes wrote the Bitwarden password into the page ...
    assert PASSWORD not in raw and SESSION not in raw  # ... and nothing of it came back
    assert ["get", "password", "browser-credentials-test-1", "--nointeraction"] in [c["argv"] for c in
                                                                                    world.fake.calls()]


def _files_with(root: Path, needles, *, skip=()) -> dict:
    hits: dict = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = Path(dirpath) / name
            if any(str(path).startswith(str(s)) for s in skip):
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            for n in needles:
                count = data.count(n.encode("utf-8"))
                if count:
                    hits[str(path)] = hits.get(str(path), 0) + count
    return hits


def test_bitwarden_session_not_on_disk_or_logs(env, world, hermes_root, core_session, caplog, tmp_path):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    core_session()
    svc = env()
    res, raw, active, h = save_through_the_page(svc, hermes_root)
    assert res["status"] == "saved"
    # the active-request record, the tool result, Slack and chat messages, the log, the server's stderr
    assert active and all(SESSION not in a for a in active)
    sent = everything_sent(svc, [raw])
    for value in (SESSION, PASSWORD, OTP):
        assert value not in sent
        assert value not in caplog.text
        assert value not in h.stderr_text
    # every file the test made (the profile home, the audit log, placements) except the fake bw's own item file
    skip = (world.fake.appdata / "fake-bw-items.json",)
    assert _files_with(tmp_path, (SESSION,), skip=skip) == {}
    assert _files_with(Path(os.environ["HOME"]), (SESSION, PASSWORD, OTP)) == {}
    assert _files_with(hermes_root, (PASSWORD, OTP)) == {}
    assert world.leaks_in_args() == 0
