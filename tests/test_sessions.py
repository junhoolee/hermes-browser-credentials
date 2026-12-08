"""Remaining login sessions (docs/protocol.md 11.15): the site rule, the Aside cookie counts, the cookie files.

Everything runs on fakes: Chromium-shaped ``Cookies`` sqlite files in a temp Aside folder, fake cookie files in a
temp folder. Sites are ``example.invalid`` and ``127.0.0.1`` only.
"""

from __future__ import annotations

import pytest

from browser_credentials import sessions


# --- 1. the site rule ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, host", [
    ("example.invalid", "example.invalid"),
    ("EXAMPLE.invalid.", "example.invalid"),
    ("https://example.invalid/login?x=1", "example.invalid"),
    ("http://127.0.0.1:8443/", "127.0.0.1"),
    ("127.0.0.1:8443", "127.0.0.1"),
    ("app.example.invalid:443", "app.example.invalid"),
])
def test_parse_site_gives_the_host_without_port(raw, host):
    assert sessions.parse_site(raw) == host


@pytest.mark.parametrize("raw", ["", "  ", "example", "ftp://example.invalid", "https://user:pw@example.invalid",
                                 "exa mple.invalid", "example.invalid/../x", None, 3])
def test_parse_site_refuses_what_is_not_a_host(raw):
    with pytest.raises(sessions.SiteError):
        sessions.parse_site(raw)


@pytest.mark.parametrize("host_key, site, hit", [
    ("example.invalid", "example.invalid", True),            # same host
    (".example.invalid", "example.invalid", True),           # domain cookie of the site itself
    ("app.example.invalid", "example.invalid", True),        # a subdomain of the site
    (".app.example.invalid", "example.invalid", True),
    (".example.invalid", "app.example.invalid", True),       # a parent's domain cookie is sent to the site
    ("example.invalid", "app.example.invalid", False),       # a parent's host-only cookie is not
    ("other.example.invalid", "app.example.invalid", False),  # a sibling
    ("badexample.invalid", "example.invalid", False),        # not a subdomain, only the same ending
    (".invalid", "example.invalid", False),                  # one label: never matched as a parent
    ("127.0.0.1", "127.0.0.1", True),
    ("127.0.0.10", "127.0.0.1", False),
    ("EXAMPLE.INVALID", "example.invalid", True),
])
def test_cookie_matches_site(host_key, site, hit):
    assert sessions.cookie_matches(host_key, site) is hit


# --- 2. Aside browser cookies: counts and the latest expiry ------------------------------------------------

NOW = 1_800_000_000.0  # 2027-01-15 08:00:00 UTC


def chrome_us(unix_s: float) -> int:
    return int((unix_s + 11644473600) * 1_000_000)


CANARY_VALUE = "hermes-secure-input-test-cookie-value-canary"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """Two Aside browser profiles (app accounts u0 and u1) with a mix of cookies."""
    from helpers.fake_aside import make_fake_aside
    f = make_fake_aside(tmp_path / "aside")
    f.add_profile(0, profile_id="example-profile-0", profile_path="Default", label="example-main", vault="example-v0")
    f.add_profile(1, profile_id="example-profile-1", profile_path="Profile 1", label="example-work", vault=None)
    later, sooner = chrome_us(NOW + 86400 * 30), chrome_us(NOW + 3600)
    for host, exp in ((".example.invalid", later), ("app.example.invalid", sooner), ("example.invalid", 0),
                      ("example.invalid", chrome_us(NOW - 60)),  # already expired: not a session any more
                      ("other.invalid", later), ("127.0.0.1", sooner)):
        f.add_cookie("Default", host, expires_utc=exp, value=CANARY_VALUE)
    f.add_cookie("Profile 1", "example.invalid", expires_utc=sooner, value=CANARY_VALUE)
    for k, v in f.env().items():
        monkeypatch.setenv(k, v)
    return f


def test_aside_counts_per_site_and_profile_with_the_latest_expiry(fake):
    got = sessions.aside_cookies(["example.invalid", "127.0.0.1", "nothing.invalid"], now=NOW)
    assert got["status"] == "ok"
    by_site = {s["site"]: s["profiles"] for s in got["sites"]}
    assert list(by_site) == ["example.invalid", "127.0.0.1", "nothing.invalid"]
    main, work = by_site["example.invalid"]
    assert main["profile"] == "example-main" and main["status"] == "ok"
    assert main["count"] == 3 and main["no_expiry"] == 1  # the expired row and other.invalid are not counted
    assert main["latest_expiry"] == sessions.expiry_text(chrome_us(NOW + 86400 * 30))
    assert work == {"profile": "example-work", "status": "ok", "count": 1, "no_expiry": 0,
                    "latest_expiry": sessions.expiry_text(chrome_us(NOW + 3600))}
    assert [p["count"] for p in by_site["127.0.0.1"]] == [1, 0]
    assert [p["count"] for p in by_site["nothing.invalid"]] == [0, 0]
    assert by_site["nothing.invalid"][0]["latest_expiry"] is None
    assert CANARY_VALUE not in repr(got)


def test_a_cookie_file_that_cannot_be_read_is_unavailable_and_the_others_still_count(fake):
    fake.cookie_db("Profile 1").write_bytes(b"not a sqlite file")
    got = sessions.aside_cookies(["example.invalid"], now=NOW)
    main, work = got["sites"][0]["profiles"]
    assert main["count"] == 3
    assert work == {"profile": "example-work", "status": "unavailable", "count": None, "no_expiry": None,
                    "latest_expiry": None}
    fake.cookie_db("Profile 1").unlink()
    assert sessions.aside_cookies(["example.invalid"], now=NOW)["sites"][0]["profiles"][1]["status"] == "unavailable"


def test_without_aside_the_block_says_not_set_up(tmp_path, monkeypatch):
    monkeypatch.setenv("BROWSER_CREDENTIALS_ASIDE_HOME", str(tmp_path / "none"))
    assert sessions.aside_cookies(["example.invalid"], now=NOW) == {"status": "not_set_up",
                                                                    "reason": "aside_not_found", "sites": []}


# --- 3. cookie files named in the setting session_files -----------------------------------------------------

def test_session_files_setting_keeps_good_entries_and_logs_bad_ones_by_number_and_field(tmp_path, caplog):
    good = tmp_path / "example-session.json"
    raw = [
        {"id": "example-a", "path": str(good), "site": "https://example.invalid/", "jobs": ["example-job"]},
        {"id": "Bad Id", "path": str(good), "site": "example.invalid", "jobs": []},
        {"id": "example-b", "path": "relative/file.json", "site": "example.invalid"},
        {"id": "example-c", "path": str(good), "site": "not a site"},
        {"id": "example-d", "path": str(good), "site": "example.invalid", "jobs": "example-job"},
        "not an entry",
        {"id": "example-a", "path": str(good), "site": "example.invalid"},  # the same id twice: the later is left out
    ]
    with caplog.at_level("WARNING"):
        files = sessions.parse_session_files(raw)
    assert [f.id for f in files] == ["example-a"]
    assert files[0].site == "example.invalid" and files[0].jobs == ("example-job",) and files[0].path == good
    warned = caplog.text
    for idx, fld in ((1, "id"), (2, "path"), (3, "site"), (4, "jobs"), (5, "entry"), (6, "id")):
        assert f"session_files item {idx} left out (field {fld})" in warned
    assert str(good) not in warned and "example-job" not in warned
    assert sessions.parse_session_files(None) == [] and sessions.parse_session_files("x") == []


def test_session_files_show_name_and_saved_time_without_reading_them(tmp_path, monkeypatch):
    import os
    f = tmp_path / "example-session.json"
    f.write_text("hermes-secure-input-test-cookie-file-canary")
    os.utime(f, (NOW, NOW))
    files = sessions.parse_session_files([
        {"id": "example-a", "path": str(f), "site": "example.invalid", "jobs": ["example-job"]},
        {"id": "example-b", "path": str(tmp_path / "missing.json"), "site": "127.0.0.1"}])
    opened = []
    real_open = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: opened.append(str(p)) or real_open(p, *a, **k))
    rows = sessions.file_rows(files)
    assert str(f) not in opened
    assert rows == [
        {"id": "example-a", "name": "example-session.json", "site": "example.invalid", "jobs": ["example-job"],
         "status": "ok", "saved_at": sessions.local_text(NOW)},
        {"id": "example-b", "name": "missing.json", "site": "127.0.0.1", "jobs": [], "status": "missing",
         "saved_at": None}]
    assert sessions.file_rows(files, site="127.0.0.1") == rows[1:]


def test_sessions_code_never_names_a_cookie_value_column():
    """docs/protocol.md 11.15: the cookie file is read for host_key and expires_utc only."""
    import re
    from pathlib import Path
    src = (Path(sessions.__file__)).read_text()
    assert re.findall(r"encrypted_value|\bvalue\b", src, flags=re.IGNORECASE) == []
    assert re.findall(r"select\s+\*", src, flags=re.IGNORECASE) == []
