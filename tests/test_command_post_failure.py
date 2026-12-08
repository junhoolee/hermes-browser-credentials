"""The commands ``bitwarden-unlock`` and ``aside-unlock`` check what ``ctx.post_message`` returned (docs/protocol.md
11.6): a refused post leaves one warning with the command name and the error word only, never the text.

Fakes only (``helpers.fake_aside``); no real Aside.
"""

from __future__ import annotations

import logging
import time

from test_plugin import env  # noqa: F401  (fixture reuse)
from test_vault_unlock_aside import world  # noqa: F401  (fixture reuse)


def _post_warnings(caplog, n_posts_svc, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if n_posts_svc() and any("could not be posted" in r.getMessage() for r in caplog.records):
            break
        time.sleep(0.05)
    time.sleep(0.2)
    return [r for r in caplog.records if "could not be posted" in r.getMessage()]


def test_refused_result_post_is_one_warning_without_the_text(world, caplog):
    from browser_credentials import vault_unlock
    caplog.set_level(logging.INFO)
    world.one_vault(locked=False)
    svc = world.svc(slack=False, post_ok=False)
    svc.command("aside-unlock", platform="slack", session_key="s1")
    got = _post_warnings(caplog, lambda: svc.ctx.posts)
    assert len(got) == 1
    msg = got[0].getMessage()
    assert got[0].levelno == logging.WARNING
    assert "aside-unlock" in msg and "no_conversation" in msg
    assert vault_unlock.ASIDE_ALREADY_UNLOCKED_NOTE not in caplog.text
    assert len(svc.ctx.posts) == 1  # not sent again


def test_accepted_result_post_leaves_no_warning(world, caplog):
    caplog.set_level(logging.INFO)
    world.one_vault(locked=False)
    svc = world.svc(slack=False)
    svc.command("aside-unlock", platform="slack", session_key="s1")
    end = time.monotonic() + 30
    while not svc.ctx.posts and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.3)
    assert svc.ctx.posts and not [r for r in caplog.records if "could not be posted" in r.getMessage()]
