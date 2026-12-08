"""Seams 4-6: who may run which command, ``logout`` and the log, the command help.

* 4: ``logout`` (with or without ``--confirm``) has the same ``owners`` limit as ``scope`` and ``approval``;
  ``log`` and ``list`` have none.
* 5: ``session_logout`` lines carry the same requester as the other events, and ``log <site>`` shows
  ``login_use``, ``scope_change`` and ``session_logout`` together, newest first.
* 6: ``USAGE``, ``args_hint`` and the unknown-subcommand answer name ``log``, ``scope``, ``approval`` and ``logout``.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from browser_credentials import audit, command, usage
from browser_credentials import plugin as plugin_mod
from browser_credentials.plugin import BrowserCredentials
from test_plugin import FakeCtx

OWNER = SimpleNamespace(user_id="UOWNER")
OTHER = SimpleNamespace(user_id="UOTHER")
QUIET = {"aside_cookie_logout": False}  # logout without Aside: nothing outside the temp HERMES_HOME is touched


def make(hermes_root, settings):
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' browser_vault with the tool registry
    s = dict(QUIET, **settings)
    return BrowserCredentials(FakeCtx("default"), hermes_root=lambda: str(hermes_root), settings=lambda k, d: s.get(k, d))


def lines(hermes_root, event):
    path = hermes_root / "logs" / "secure-input.jsonl"
    if not path.exists():
        return []
    return [x for x in (json.loads(t) for t in path.read_text().splitlines() if t.strip()) if x["event"] == event]


# -- 4 ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["logout login.example.invalid", "logout login.example.invalid --confirm"])
def test_logout_is_for_owners_only(hermes_root, raw):
    svc = make(hermes_root, {"owners": ["slack:UOWNER"]})
    text = svc.command(raw, source=OTHER, platform="slack")
    assert "owners" in text and "아무것도 지우지 않았습니다" in text
    assert lines(hermes_root, "session_logout") == []
    svc.command(raw, source=OWNER, platform="slack")
    assert len(lines(hermes_root, "session_logout")) == 1


def test_logout_with_a_wrong_owners_setting_removes_nothing(hermes_root):
    svc = make(hermes_root, {"owners": "slack:UOWNER"})
    text = svc.command("logout login.example.invalid --confirm", source=OWNER, platform="slack")
    assert "owners" in text and "설정 오류" in text
    assert lines(hermes_root, "session_logout") == []


def test_logout_without_owners_is_for_anyone_and_log_and_list_never_ask(hermes_root):
    svc = make(hermes_root, {})
    svc.command("logout login.example.invalid", source=OTHER, platform="slack")
    assert len(lines(hermes_root, "session_logout")) == 1
    limited = make(hermes_root, {"owners": ["slack:UOWNER"]})
    for raw in ("log", "log login.example.invalid", "list"):
        assert "owners" not in limited.command(raw, source=OTHER, platform="slack")


def test_the_protocol_has_the_command_table():
    from pathlib import Path
    doc = (Path(__file__).resolve().parent.parent / "docs" / "protocol.md").read_text(encoding="utf-8")
    assert "| 명령 | `owners` 제한 |" in doc
    table = doc.split("| 명령 | `owners` 제한 |")[1].split("\n\n")[0]
    for name in ("log", "list", "scope", "approval", "logout"):
        assert f"| `{name}" in table


# -- 5 ------------------------------------------------------------------------------------------------------------
def test_session_logout_requester_has_the_shape_of_the_other_events(hermes_root):
    svc = make(hermes_root, {})
    svc.command("logout login.example.invalid", source=OWNER, platform="slack")
    [line] = lines(hermes_root, "session_logout")
    assert line["requester"] == svc.requester("user", platform="slack", user_id="UOWNER")
    svc.ctx.current_cron_execution = lambda: SimpleNamespace(job_id="job-1", job_name="example-job")
    svc.command("logout login.example.invalid", source=OWNER, platform="slack")
    assert lines(hermes_root, "session_logout")[1]["requester"]["cron"] == {"id": "job-1", "name": "example-job"}


def test_log_of_a_site_shows_uses_scope_changes_and_logouts(hermes_root):
    svc = make(hermes_root, {})
    item = {"handle": "h1", "backend": "local", "origin": "https://login.example.invalid", "kind": "login",
            "identifier": "example-user@example.invalid"}
    usage.record(svc, item=item, outcome="ok", via="login_tool", requester=svc.requester("agent"))
    audit.write_unbound(svc.hermes_root(), "default", "scope_change", request_id=None,
                        requester=svc.requester("user", platform="slack", user_id="UOWNER"), purpose=None,
                        kind="login", label=None, storage={"type": "vault", "origin": item["origin"]},
                        detail={"identifier_masked": "ex***@example.invalid", "store": "hermes_vault",
                                "change": "approval_on", "place": None, "allow": None, "approval_required": True})
    svc.command("logout login.example.invalid", source=OWNER, platform="slack")
    svc.command("logout other.example.invalid", source=OWNER, platform="slack")
    text = svc.command("log login.example.invalid", source=OWNER, platform="slack")
    assert "성공" in text and "로그인 도구" in text  # login_use
    assert "승인 필요를 켬" in text  # scope_change
    assert "세션 지움" in text  # session_logout
    assert "other.example.invalid" not in text
    assert text.index("세션 지움") < text.index("승인 필요를 켬") < text.index("로그인 도구")  # newest first
    every = svc.command("log", source=OWNER, platform="slack")
    assert "`other.example.invalid`" in every and every.count("세션 지움") == 2


# -- 6 ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["log", "scope", "approval", "logout"])
def test_every_new_subcommand_is_in_the_help_the_hint_and_the_unknown_answer(name):
    assert f"/browser-credentials {name}" in command.USAGE
    assert f"| {name} " in plugin_mod.COMMAND_ARGS_HINT or plugin_mod.COMMAND_ARGS_HINT.startswith(name)
    with pytest.raises(command.CommandError) as err:
        command.parse_command("example-unknown")
    assert f" {name}," in str(err.value)
