"""The suggestion of 4-1 lists only jobs that really used a login (a refused attempt is no use), and two logins whose
masked ids look alike are not mixed up (lines are matched by handle first)."""

from __future__ import annotations

from browser_credentials import inventory, scope, usage
from test_scope_command import add_login, entries, item_of, make, run


def line(svc, meta, cron_name, cron_id, outcome="ok", reason=None, handle=True):
    usage.record(svc, item={"handle": meta.id if handle else None, "backend": "local", "origin": meta.origin,
                            "identifier": meta.identifier}, outcome=outcome, via="login_tool", reason=reason,
                 requester={"type": "agent", "profile": "default", "platform": "", "session_key": "",
                            "user_id": "", "cron": {"id": cron_id, "name": cron_name}})


def test_a_refused_job_is_not_suggested_and_not_applied():
    svc = make()
    meta = add_login()
    line(svc, meta, "example-intruder-job", "job-9", outcome="refused", reason="scope")
    line(svc, meta, "example-job", "job-1")
    text = run(svc, "scope")
    assert "example-intruder-job" not in text and "`example-job`" in text
    run(svc, "scope apply")
    allow = entries(svc)[scope.login_key(item_of(meta))]["allow"]
    assert {"type": "cron", "name": "example-intruder-job", "id": "job-9"} not in allow


def test_two_logins_with_the_same_masked_id_get_their_own_jobs():
    svc = make()
    a = add_login("example-user@example.invalid")
    b = add_login("example-other@example.invalid")  # masks to the same ex***@example.invalid
    line(svc, a, "example-job-a", "job-a")
    line(svc, b, "example-job-b", "job-b")
    run(svc, "scope apply")
    got = entries(svc)
    jobs_a = [p.get("name") for p in got[scope.login_key(item_of(a))]["allow"] if p["type"] == "cron"]
    jobs_b = [p.get("name") for p in got[scope.login_key(item_of(b))]["allow"] if p["type"] == "cron"]
    assert jobs_a == ["example-job-a"] and jobs_b == ["example-job-b"]


def test_a_line_without_a_handle_is_not_given_to_either_of_two_look_alikes():
    svc = make()
    a = add_login("example-user@example.invalid")
    add_login("example-other@example.invalid")
    line(svc, a, "example-job", "job-1", handle=False)
    assert "example-job" not in run(svc, "scope")


def test_a_line_without_a_handle_is_used_when_the_masked_id_is_unique():
    svc = make()
    a = add_login("example-user@example.invalid")
    line(svc, a, "example-job", "job-1", handle=False)
    assert "`example-job`" in run(svc, "scope")


def test_show_numbers_the_logins_of_a_site_with_more_than_one():
    svc = make()
    add_login("example-user@example.invalid")
    add_login("example-other@example.invalid")
    add_login("example-admin", origin="https://admin.example.invalid")
    text = run(svc, "scope")
    assert "- `login.example.invalid` --login 1 아이디" in text and "- `login.example.invalid` --login 2 아이디" in text
    assert "- `admin.example.invalid` 아이디" in text


def test_the_list_does_not_guess_between_look_alikes():
    svc = make()
    a = add_login("example-user@example.invalid")
    b = add_login("example-other@example.invalid")
    run(svc, "approval login.example.invalid on --login 1")
    raw = {"success": True, "profile": "default", "filters": {"stores": None, "site": None},
           "stores": [{"store": "hermes_vault", "status": "ok", "reason": None, "count": 2,
                       "items": [{"site": a.origin, "identifier": a.identifier},
                                 {"site": b.origin, "identifier": b.identifier}]}],
           "other_profiles": [], "totals": {"counted": 2, "uncounted_stores": []}, "note": ""}
    out = scope.annotate_inventory(svc, inventory.public(raw))
    texts = [i["usable"] for i in out["stores"][0]["items"]]
    assert texts[0] == texts[1]
    assert "승인 필요" not in texts[0] and "scope" in texts[0]
