"""The tool descriptions say what the bundled skills say (three places the skills and the descriptions disagreed)."""

from __future__ import annotations

from browser_credentials.plugin import INVENTORY_DESCRIPTION, LOGIN_DESCRIPTION, REQUEST_DESCRIPTION


def test_inventory_description_does_not_send_the_agent_to_browser_vault_list():
    """skills/saved-credentials: sign in with browser_credentials_login, not core ``browser_vault action=list``."""
    assert "browser_vault action=list" not in INVENTORY_DESCRIPTION
    assert "browser_credentials_login" in INVENTORY_DESCRIPTION


def test_request_description_names_bitwarden_as_a_login_store():
    """skills/credential-save: login -> hermes_vault (default), aside_vault, bitwarden."""
    stores = REQUEST_DESCRIPTION.split("Stores:", 1)[1].split("secret ->", 1)[0]
    assert "bitwarden" in stores


def test_login_description_says_only_saved_login_fill_is_blocked():
    """skills/human-check: payment cards and addresses are still filled with ``browser_vault fill``."""
    assert "which is blocked" not in LOGIN_DESCRIPTION
    assert "browser_vault fill" in LOGIN_DESCRIPTION and "payment card" in LOGIN_DESCRIPTION
