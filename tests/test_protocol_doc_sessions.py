"""docs/protocol.md 11.15 says what browser_credentials/sessions.py does (the site rule table, settings, logout, the log)."""

from __future__ import annotations

import re
from pathlib import Path

from browser_credentials import audit, sessions

DOC = (Path(__file__).resolve().parent.parent / "docs" / "protocol.md").read_text()


def _section(title: str) -> str:
    start = DOC.index(title)
    nxt = re.search(r"\n#{2,3} ", DOC[start + len(title):])
    return DOC[start:start + len(title) + (nxt.start() if nxt else len(DOC))]


S = _section("### 11.15 남은 세션과 `/browser-credentials logout`")


def test_the_site_rule_table_matches_the_code():
    rows = re.findall(r"^\| `([^`]+)` \| `([^`]+)` \| (예|아니오) \|", S, flags=re.M)
    assert len(rows) >= 8
    for host_key, site, hit in rows:
        assert sessions.cookie_matches(host_key, site) is (hit == "예"), (host_key, site)


def test_settings_commands_and_log_line_are_named():
    for word in ("aside_cookie_logout", "session_files", "`--confirm`", "host_key", "expires_utc",
                 "Storage.getCookies", "Network.deleteCookies", "browser.user_data_dir", "휴지통",
                 "M_DONE:ok", "종료 코드 0"):
        assert word in S, word
    assert "session_logout" in audit.EVENTS
    log = _section("## 12. 로그")
    assert "| `session_logout` |" in log and '{"type": "session"}' in log
    assert "### 14.5 Aside 쿠키 지우기" in DOC
