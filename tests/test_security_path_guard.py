"""No test reads a real keychain value through ``vault_unlock`` by accident (docs/protocol.md 8.4).

``vault_unlock._read_item`` and ``vault_unlock._read_listed_item`` run ``security find-generic-password ... -w``
(the call that prints a value) with ``vault_unlock.SECURITY_PATH``; ``stores.aside_vault.keychain_value`` (the Aside
password a save or the create-time check opens a locked vault with) goes through ``_read_listed_item``. conftest
points that path at a file that is not there, so a test that reaches it without its own fake fails loudly instead of
reading the real login keychain. A test that needs a ``security`` sets its own fake (tests/helpers/fake_keychain.py).
"""

from __future__ import annotations

import pytest

from browser_credentials import vault_unlock
from browser_credentials.stores import aside_vault


def test_vault_unlock_security_path_is_not_the_real_tool_in_a_test():
    assert vault_unlock.SECURITY_PATH != "/usr/bin/security"
    assert vault_unlock.SECURITY_PATH.endswith("no-security")


def test_reading_an_allow_list_item_without_a_fake_fails_instead_of_reading_the_real_keychain():
    with pytest.raises(FileNotFoundError):
        vault_unlock._read_listed_item({"service": "hermes-secure-input-test-guard", "account": "example"})
    with pytest.raises(FileNotFoundError):
        aside_vault.keychain_value({"service": "hermes-secure-input-test-guard", "account": "example"})
