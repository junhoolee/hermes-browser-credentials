"""Criteria 4-1 and 4-4: ``/browser-credentials scope`` and ``/browser-credentials approval`` (Slack: ``!``). Only these commands
change where a login may be used and whether it needs an approval; only ``owners`` may run the changing ones; every
change writes one ``scope_change`` line. No agent tool can change either (the last tests)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from browser_credentials import audit, scope
from browser_credentials.command import CommandError, parse_command
from browser_credentials.plugin import BrowserCredentials
from test_login_flow_plugin import SITE
from test_plugin import FakeCtx

ME = SimpleNamespace(user_id="UEXAMPLE1")


def add_login(identifier="example-user@example.invalid", origin=SITE):
    import tools.browser_vault_tool  # noqa: F401 - registers Hermes' browser_vault
    from agent.vault_store import get_vault_store
    return get_vault_store().add_item("login", "example", {"identifier_type": "email", "identifier": identifier,
                                                           "password": "FAKE-PW"}, origin=origin)


def item_of(meta):
    return {"backend": "local", "origin": meta.origin, "identifier": meta.identifier}


def make(settings=None):
    settings = dict(settings or {})
    import tools.browser_vault_tool  # noqa: F401
    return BrowserCredentials(FakeCtx("default"), settings=lambda k, d: settings.get(k, d))


def run(svc, text, source=ME):
    return svc.command(text, source=source, platform="slack", session_key="agent:main:slack:thread:CEXAMPLE:1")


def entries(svc):
    return scope.load(svc.hermes_root(), "default")["logins"]


def changes(svc):
    from browser_credentials.usage import log_path
    path = log_path(svc.hermes_root(), "default")
    assert "scope_change" in audit.EVENTS
    try:
        lines = [json.loads(x) for x in path.read_text().splitlines()]
    except FileNotFoundError:
        return []
    return [x for x in lines if x["event"] == "scope_change"]


def use_line(svc, meta, cron_name, cron_id):
    from browser_credentials import usage
    usage.record(svc, item={"handle": meta.id, "backend": "local", "origin": meta.origin,
                            "identifier": meta.identifier}, outcome="ok", via="login_tool",
                 requester={"type": "agent", "profile": "default", "platform": "", "session_key": "",
                            "user_id": "", "cron": {"id": cron_id, "name": cron_name}})


# -- parsing ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, fields", [
    ("scope", {"action": "scope", "scope_op": "show"}),
    ("scope apply", {"action": "scope", "scope_op": "apply"}),
    ("scope login.example.invalid allow user me", {"scope_op": "allow", "site": "login.example.invalid",
                                                   "place_type": "user", "place": "me"}),
    ("scope login.example.invalid allow user slack:UEXAMPLE2 --login 2", {"place": "slack:UEXAMPLE2", "login_no": 2}),
    ("scope https://login.example.invalid deny job example-job", {"scope_op": "deny", "place_type": "job",
                                                                  "place": "example-job"}),
    ("scope login.example.invalid clear", {"scope_op": "clear"}),
    ("approval login.example.invalid on", {"action": "approval", "approval": True}),
    ("approval login.example.invalid off --login 1", {"approval": False, "login_no": 1}),
])
def test_parse(text, fields):
    cmd = parse_command(text)
    for k, v in fields.items():
        assert getattr(cmd, k) == v


@pytest.mark.parametrize("text", ["scope login.example.invalid", "scope login.example.invalid allow robot x",
                                  "scope login.example.invalid allow user", "scope a allow user me extra",
                                  "scope login.example.invalid clear --login 0", "approval login.example.invalid",
                                  "approval login.example.invalid maybe", "scope apply now",
                                  "scope login.example.invalid allow user slack-UEXAMPLE2"])
def test_parse_refuses(text):
    with pytest.raises(CommandError):
        parse_command(text)


def test_usage_and_hint_name_the_new_commands():
    from browser_credentials.command import USAGE
    from browser_credentials.plugin import COMMAND_ARGS_HINT
    for text in (USAGE, COMMAND_ARGS_HINT):
        assert "scope" in text and "approval" in text


# -- show and suggest (4-1) -------------------------------------------------------------------------------------------
def test_show_suggests_the_commanding_user_and_the_jobs_the_log_saw(hermes_root):
    svc = make()
    meta = add_login()
    use_line(svc, meta, "example-job", "job-1")
    text = run(svc, "scope")
    assert "`login.example.invalid`" in text and "`ex***@example.invalid`" in text
    assert "쓸 수 있는 곳 없음(제한 없음)" in text
    assert "Slack 사용자 `UEXAMPLE1`" in text and "예약 작업 `example-job`" in text
    assert "!browser-credentials scope apply" in text
    assert "example-user" not in text
    assert entries(svc) == {}  # showing changes nothing


def test_show_says_blocked_when_the_default_is_closed():
    svc = make({"login_scope_default": "closed"})
    add_login()
    assert "쓸 수 있는 곳 없음(막힘)" in run(svc, "scope")


def test_apply_writes_the_suggestions_once_and_leaves_scoped_logins_alone():
    svc = make()
    a = add_login()
    b = add_login("example-other@example.invalid")
    use_line(svc, a, "example-job", "job-1")
    run(svc, "scope login.example.invalid allow user slack:UEXAMPLE9 --login 2")
    before_b = entries(svc)[scope.login_key(item_of(b))]["allow"]
    text = run(svc, "scope apply")
    got = entries(svc)
    assert got[scope.login_key(item_of(a))]["allow"] == [
        {"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"},
        {"type": "cron", "name": "example-job", "id": "job-1"}]
    assert got[scope.login_key(item_of(b))]["allow"] == before_b
    assert "1개" in text
    raw = scope.path(svc.hermes_root(), "default").read_text()
    assert "example-user" not in raw and "example-other" not in raw and "FAKE-PW" not in raw
    assert [c["detail"]["change"] for c in changes(svc)] == ["allow_user", "apply"]


# -- change (4-4) -----------------------------------------------------------------------------------------------------
def test_allow_me_then_deny_then_clear_each_write_one_line():
    svc = make()
    meta = add_login()
    key = scope.login_key(item_of(meta))
    run(svc, "scope login.example.invalid allow user me")
    assert entries(svc)[key]["allow"] == [{"type": "user", "platform": "slack", "user_id": "UEXAMPLE1"}]
    run(svc, "scope login.example.invalid allow job example-job")
    assert entries(svc)[key]["allow"][1] == {"type": "cron", "name": "example-job"}
    run(svc, "scope login.example.invalid deny user me")
    assert entries(svc)[key]["allow"] == [{"type": "cron", "name": "example-job"}]
    run(svc, "scope login.example.invalid clear")
    assert entries(svc)[key]["allow"] is None
    lines = changes(svc)
    assert [c["detail"]["change"] for c in lines] == ["allow_user", "allow_job", "deny_user", "clear"]
    for c in lines:
        assert c["detail"]["identifier_masked"] == "ex***@example.invalid"
        assert "example-user" not in json.dumps(c) and "FAKE-PW" not in json.dumps(c)
        assert c["requester"]["user_id"] == "UEXAMPLE1"


def test_approval_on_and_off():
    svc = make()
    meta = add_login()
    key = scope.login_key(item_of(meta))
    text = run(svc, "approval login.example.invalid on")
    assert entries(svc)[key]["approval_required"] is True and entries(svc)[key]["allow"] is None
    assert "승인 필요" in text
    run(svc, "approval login.example.invalid off")
    assert entries(svc)[key]["approval_required"] is False
    assert [c["detail"]["change"] for c in changes(svc)] == ["approval_on", "approval_off"]


def test_a_repeated_change_changes_nothing_and_writes_nothing():
    svc = make()
    add_login()
    run(svc, "scope login.example.invalid allow user me")
    text = run(svc, "scope login.example.invalid allow user me")
    assert "이미" in text and len(changes(svc)) == 1


def test_two_logins_on_a_site_need_a_number_and_change_nothing_without_one():
    svc = make()
    add_login()
    add_login("example-other@example.invalid")
    text = run(svc, "scope login.example.invalid allow user me")
    assert "--login" in text and "1." in text and "2." in text
    assert "`ex***@example.invalid`" in text and "example-other" not in text
    assert entries(svc) == {} and changes(svc) == []
    assert "번호" in run(svc, "scope login.example.invalid allow user me --login 3")
    assert entries(svc) == {}


def test_an_unknown_site_changes_nothing():
    svc = make()
    add_login()
    assert "없습니다" in run(svc, "scope other.example.invalid allow user me")
    assert entries(svc) == {}


def test_me_needs_a_user(monkeypatch):
    monkeypatch.delenv("HERMES_SESSION_USER_ID", raising=False)  # a terminal inside a Hermes session has it set
    svc = make()
    add_login()
    assert "me" in run(svc, "scope login.example.invalid allow user me", source=SimpleNamespace(user_id=""))
    assert entries(svc) == {}


# -- who may change ---------------------------------------------------------------------------------------------------
def test_a_user_outside_owners_cannot_change():
    svc = make({"owners": ["slack:UEXAMPLE9"]})
    add_login()
    for text in ("scope login.example.invalid allow user me", "approval login.example.invalid on", "scope apply"):
        assert "owners" in run(svc, text)
    assert entries(svc) == {} and changes(svc) == []


def test_a_user_in_owners_can_change():
    svc = make({"owners": ["slack:UEXAMPLE1"]})
    add_login()
    run(svc, "approval login.example.invalid on")
    assert len(changes(svc)) == 1


@pytest.mark.parametrize("owners", [[], "slack:UEXAMPLE1", ["UEXAMPLE1"]])
def test_a_wrong_owners_setting_lets_nobody_change_and_says_so(owners):
    svc = make({"owners": owners})
    add_login()
    text = run(svc, "approval login.example.invalid on")
    assert "owners" in text and "설정 오류" in text
    assert entries(svc) == {}


def test_a_broken_scope_file_is_reported_and_left_alone():
    svc = make()
    add_login()
    file = scope.path(svc.hermes_root(), "default")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{ broken")
    for text in ("scope", "scope login.example.invalid allow user me"):
        assert "설정 오류" in run(svc, text)
    assert file.read_text() == "{ broken"


# -- overwrite keeps the places ---------------------------------------------------------------------------------------
def test_overwriting_the_same_login_keeps_its_places():
    """The plugin's overwrite saves a new item (a new handle) and removes the older one; the key stays."""
    from agent.vault_store import get_vault_store
    svc = make()
    old = add_login()
    run(svc, "scope login.example.invalid allow user me")
    new = add_login()
    get_vault_store().remove_item(old.id)
    assert new.id != old.id
    text = run(svc, "scope")
    assert "Slack 사용자 `UEXAMPLE1`" in text and "제한 없음" not in text


# -- no agent tool can change a scope (4-4) ---------------------------------------------------------------------------
def test_no_registered_tool_takes_a_scope_or_approval_argument():
    from browser_credentials import plugin as plugin_mod

    class Ctx(FakeCtx):
        def __init__(self):
            super().__init__("default")
            self.tools = {}

        def register_tool(self, name, toolset, schema, handler, **kw):
            self.tools[name] = schema

        def register_command(self, *a, **k):
            pass

        def register_hook(self, *a, **k):
            pass

        def register_slack_action_handler(self, *a, **k):
            pass

        def on_unload(self, *a, **k):
            pass

    ctx = Ctx()
    plugin_mod.register(ctx)
    assert ctx.tools
    words = ("scope", "allow", "deny", "approval", "owner", "place")
    for name, schema in ctx.tools.items():
        props = json.dumps(list((schema.get("parameters") or {}).get("properties", {}).keys())).lower()
        assert not any(w in props for w in words), name
