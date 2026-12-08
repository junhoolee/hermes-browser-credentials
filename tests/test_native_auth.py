"""Native-auth boundary tests; no real browser, keychain, UI or secret request.

Can also run via unittest (no disk fixtures):
    python -m unittest discover -s tests -p test_native_auth.py -v
The injected state is the recognition worker's native_auth_required contract,
not evidence that a real OS dialog was classified or operated.
"""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from browser_credentials import aside, store_policy, vault_unlock


class NativeAuthTests(unittest.TestCase):
    def test_native_pending_returns_explicit_unsupported_without_vault_link(self):
        vault = aside.Vault(id="1234abcd", profiles=("test-profile",), account="test@example.invalid")
        svc = SimpleNamespace(hermes_root=lambda: "/never-written", setting=Mock(),
                              allow_list=Mock(), aside_unlock_prompt=Mock())
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=[vault]), \
                patch.object(aside, "check_state", return_value={
                    "state": "native_auth_required", "cache_cleaned": True, "removed": 0}), \
                patch.object(aside, "try_unlock") as inject, \
                patch.object(vault_unlock, "_read_listed_item") as read:
            result = json.loads(vault_unlock.unlock_aside(svc, purpose="Test native boundary"))
        self.assertEqual((result["status"], result["reason"]),
                         ("unavailable", "native_input_unsupported"))
        self.assertFalse(result["success"])
        self.assertEqual(result["vaults"][0]["state"], "native_auth_required")
        self.assertEqual(result["browser_credentials"], {"request_id": None})
        self.assertIsNone(result["via"])
        svc.setting.assert_not_called()
        svc.allow_list.assert_not_called()
        svc.aside_unlock_prompt.assert_not_called()
        read.assert_not_called()
        inject.assert_not_called()
        self.assertIn("macOS 로그인 비밀번호", result["note"])
        self.assertIn("금고 비밀번호가 아닙니다", result["note"])


    def test_native_transition_aborts_before_reading_another_vault_password(self):
        vaults = [aside.Vault(id=x, profiles=("test-profile",), account="test@example.invalid")
                  for x in ("1234abcd", "5678abcd")]
        items = {v.id: {"service": "test-service", "account": "test-account"} for v in vaults}
        svc = SimpleNamespace(hermes_root=lambda: "/never-written", aside_unlock_prompt=Mock())
        clean = {"cache_cleaned": True, "removed": 0}
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=vaults), \
                patch.object(aside, "check_state", return_value=dict(clean, state="locked")), \
                patch.object(vault_unlock, "aside_keychain_items", return_value=items), \
                patch.object(vault_unlock, "_read_listed_item", return_value="PUBLIC-TEST-VAULT-PASSWORD") as read, \
                patch.object(aside, "try_unlock", return_value=dict(clean, state="native_auth_required")) as inject:
            result = json.loads(vault_unlock.unlock_aside(svc, purpose="Test native transition"))
        self.assertEqual((result["status"], result["reason"]),
                         ("unavailable", "native_input_unsupported"))
        self.assertEqual(read.call_count, 1)
        self.assertEqual(inject.call_count, 1)
        svc.aside_unlock_prompt.assert_not_called()
        self.assertEqual([v["state"] for v in result["vaults"]], ["native_auth_required", "locked"])
        self.assertEqual(result["browser_credentials"], {"request_id": None})


    def test_native_after_vault_submission_is_not_mislabeled_password_rejection(self):
        vault = aside.Vault(id="1234abcd", profiles=(), account="test@example.invalid")
        def submitted(*args, report, **kwargs):
            report.update(request_id="fixture-request", status="delivered")
            return "PUBLIC-TEST-VAULT-PASSWORD", vault.id
        svc = SimpleNamespace(hermes_root=lambda: "/never-written", aside_unlock_prompt=submitted)
        clean = {"cache_cleaned": True, "removed": 0}
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=[vault]), \
                patch.object(aside, "check_state", return_value=dict(clean, state="locked")), \
                patch.object(vault_unlock, "aside_keychain_items", return_value={}), \
                patch.object(aside, "try_unlock", return_value=dict(clean, state="native_auth_required")):
            result = json.loads(vault_unlock.unlock_aside(svc, purpose="Test native after vault submission"))
        self.assertEqual((result["status"], result["reason"]),
                         ("unavailable", "native_input_unsupported"))
        self.assertEqual(result["browser_credentials"], {"request_id": "fixture-request"})
        self.assertIn("OS 비밀번호 입력 요청", result["note"])
        self.assertNotIn("PUBLIC-TEST-VAULT-PASSWORD", json.dumps(result))


    def test_agent_guidance_never_relabels_native_auth_as_a_vault_password(self):
        from browser_credentials.vault_tools import UNLOCK_SCHEMA
        from pathlib import Path
        desc = UNLOCK_SCHEMA["description"]
        self.assertIn("The Aside native-authentication mode is not supported", desc)
        self.assertIn("unavailable/native_input_unsupported", desc)
        self.assertNotIn("password", UNLOCK_SCHEMA["parameters"]["properties"])
        skill = (Path(__file__).resolve().parents[1] / "skills/vault-open-lock/SKILL.md").read_text()
        self.assertIn("native_auth_required", skill)
        self.assertIn("native_input_unsupported", skill)
        self.assertIn("macOS login password", skill)


    # Post-implementation denial/control matrix, not additional sequential RED evidence.
    def test_mixed_native_states_never_create_any_password_request(self):
        for states in (("native_auth_required", "locked"), ("locked", "native_auth_required"),
                       ("native_auth_required", "unlocked"), ("unknown", "native_auth_required"),
                       ("native_auth_required", "native_auth_required")):
            with self.subTest(states=states):
                vaults = [aside.Vault(id=x, profiles=(), account="") for x in ("1234abcd", "5678abcd")]
                svc = SimpleNamespace(hermes_root=lambda: "/never-written", setting=Mock(),
                                      allow_list=Mock(), aside_unlock_prompt=Mock())
                observations = [{"state": s, "cache_cleaned": True, "removed": 0} for s in states]
                with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                        patch.object(aside, "app_running", return_value=True), \
                        patch.object(aside, "list_vaults", return_value=vaults), \
                        patch.object(aside, "check_state", side_effect=observations), \
                        patch.object(aside, "try_unlock") as inject:
                    result = json.loads(vault_unlock.unlock_aside(svc, purpose="Test mixed native mode"))
                # Every selected vault is resolved first: an unreadable one ends the call as unknown.
                self.assertEqual(result["reason"], "aside_state_unknown" if "unknown" in states
                                 else "native_input_unsupported")
                svc.setting.assert_not_called()
                svc.allow_list.assert_not_called()
                svc.aside_unlock_prompt.assert_not_called()
                inject.assert_not_called()

    def test_native_boundary_has_no_consumer_even_with_forged_identity_or_permission(self):
        import inspect
        from browser_credentials import native_auth
        self.assertEqual(list(inspect.signature(native_auth.denial).parameters), [])
        # No capability is minted from untrusted app names, AX handles or permissions.
        # These calls must not silently enable a password consumer.
        for evidence in ({"app": "Aside Daemon"}, {"uid": 501}, {"session": "current"},
                         {"dialog_count": 1}, {"dialog_count": 2}, {"trusted": True},
                         {"trusted": False}, {"target": "stale"}, {"enabled": True}):
            with self.subTest(evidence=evidence):
                with self.assertRaises(TypeError):
                    native_auth.denial(**evidence)
        self.assertEqual(native_auth.denial()["reason"], "native_input_unsupported")

    def test_no_native_password_request_kind_can_be_constructed(self):
        from browser_credentials import config
        from browser_credentials.spec import RequestSpec, SpecError
        from browser_credentials.plugin import REQUEST_SCHEMA
        # macos_login_password is a request kind only for the private Python entry (docs/native-delivery.md):
        # the agent's request tool cannot name it, and a spec without the private captured capability is refused.
        self.assertNotIn("macos_login_password", REQUEST_SCHEMA["parameters"]["properties"]["kind"]["enum"])
        with self.assertRaises(SpecError) as exc:
            RequestSpec(kind="macos_login_password", purpose="Test", label="Test", requester={},
                        target_profile="default", profile_editable=False, hermes_root="/never-written")
        self.assertIn(exc.exception.field, ("native_request", "requester"))
        for kind in ("native_auth", "native_auth_required", "aside_native_unlock"):
            with self.subTest(kind=kind):
                self.assertNotIn(kind, config.KINDS)
                self.assertNotIn(kind, REQUEST_SCHEMA["parameters"]["properties"]["kind"]["enum"])
                with self.assertRaises(SpecError) as exc:
                    RequestSpec(kind=kind, purpose="Test", label="Test", requester={}, target_profile="default",
                                profile_editable=False, hermes_root="/never-written")
                self.assertEqual(exc.exception.field, "kind")

    def test_native_denial_has_no_shared_mutable_state(self):
        from browser_credentials import native_auth
        first = native_auth.denial()
        first.update(status="unlocked", password="PUBLIC-TEST-SENTINEL")
        second = native_auth.denial()
        self.assertEqual(set(second), {"status", "reason", "note"})
        self.assertEqual(second["status"], "unavailable")
        self.assertNotIn("PUBLIC-TEST-SENTINEL", repr(second))

    def test_ordinary_unlocked_vault_control(self):
        vault = aside.Vault(id="1234abcd", profiles=(), account="")
        svc = SimpleNamespace(hermes_root=lambda: "/never-written", aside_unlock_prompt=Mock())
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=[vault]), \
                patch.object(aside, "check_state", return_value={
                    "state": "unlocked", "cache_cleaned": True, "removed": 0}):
            result = json.loads(vault_unlock.unlock_aside(svc, purpose="Control"))
        self.assertEqual(result["status"], "already_unlocked")
        self.assertTrue(result["success"])
        svc.aside_unlock_prompt.assert_not_called()

    def test_ordinary_vault_keychain_control(self):
        vault = aside.Vault(id="1234abcd", profiles=(), account="")
        svc = SimpleNamespace(hermes_root=lambda: "/never-written", aside_unlock_prompt=Mock())
        clean = {"cache_cleaned": True, "removed": 0}
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=[vault]), \
                patch.object(aside, "check_state", return_value=dict(clean, state="locked")), \
                patch.object(vault_unlock, "aside_keychain_items", return_value={vault.id: {}}), \
                patch.object(vault_unlock, "_read_listed_item", return_value="PUBLIC-TEST-VAULT-PASSWORD"), \
                patch.object(aside, "try_unlock", return_value=dict(clean, state="unlocked")):
            result = json.loads(vault_unlock.unlock_aside(svc, purpose="Control"))
        self.assertEqual((result["status"], result["via"]), ("unlocked", "keychain"))
        svc.aside_unlock_prompt.assert_not_called()

    def test_ordinary_vault_link_control(self):
        vault = aside.Vault(id="1234abcd", profiles=(), account="")
        def submitted(*args, report, **kwargs):
            report.update(request_id="fixture-request", status="delivered")
            return "PUBLIC-TEST-VAULT-PASSWORD", vault.id
        svc = SimpleNamespace(hermes_root=lambda: "/never-written", aside_unlock_prompt=submitted)
        clean = {"cache_cleaned": True, "removed": 0}
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=[vault]), \
                patch.object(aside, "check_state", return_value=dict(clean, state="locked")), \
                patch.object(vault_unlock, "aside_keychain_items", return_value={}), \
                patch.object(aside, "try_unlock", return_value=dict(clean, state="unlocked")):
            result = json.loads(vault_unlock.unlock_aside(svc, purpose="Control"))
        self.assertEqual((result["status"], result["via"]), ("unlocked", "link"))

    def test_ordinary_cancelled_expired_requests_never_inject(self):
        for status in ("cancelled", "expired"):
            with self.subTest(status=status):
                vault = aside.Vault(id="1234abcd", profiles=(), account="")
                def declined(*args, report, **kwargs):
                    report.update(request_id="fixture-request", status=status)
                    return "", None
                svc = SimpleNamespace(hermes_root=lambda: "/never-written", aside_unlock_prompt=declined)
                with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                        patch.object(aside, "app_running", return_value=True), \
                        patch.object(aside, "list_vaults", return_value=[vault]), \
                        patch.object(aside, "check_state", return_value={
                            "state": "locked", "cache_cleaned": True, "removed": 0}), \
                        patch.object(vault_unlock, "aside_keychain_items", return_value={}), \
                        patch.object(aside, "try_unlock") as inject:
                    result = json.loads(vault_unlock.unlock_aside(svc, purpose="Control"))
                self.assertEqual((result["status"], result["reason"]), ("declined", status))
                inject.assert_not_called()

    def test_bitwarden_result_control(self):
        for raw, expected in (({"success": True}, "unlocked"),
                              ({"success": True, "already_unlocked": True}, "already_unlocked"),
                              ({"success": False, "error_type": "unlock_failed"}, "unlock_failed")):
            with self.subTest(raw=raw):
                result = json.loads(vault_unlock._core_result(raw, {}))
                self.assertEqual(result["status"], expected)

    def test_native_tool_audit_has_no_input_values_or_identity(self):
        from browser_credentials import audit
        vault = aside.Vault(id="1234abcd", profiles=(), account="sensitive@example.invalid")
        svc = SimpleNamespace(policy=lambda: store_policy.read_policy(None),
                              hermes_root=lambda: "/never-written", session_profile=lambda: "default",
                              requester=lambda _: {"type": "agent"}, unlock_purpose=lambda p: p)
        with patch.object(aside, "aside_bin", return_value="/not-executed"), \
                patch.object(aside, "app_running", return_value=True), \
                patch.object(aside, "list_vaults", return_value=[vault]), \
                patch.object(aside, "check_state", return_value={
                    "state": "native_auth_required", "cache_cleaned": True, "removed": 0}), \
                patch.object(audit, "write_unbound", return_value=True) as write:
            result = json.loads(vault_unlock.tool_vault_unlock(svc, {"target": "aside"}))
        self.assertEqual(result["reason"], "native_input_unsupported")
        self.assertEqual(write.call_count, 1)
        detail = write.call_args.kwargs["detail"]
        self.assertEqual(detail["reason"], "native_input_unsupported")
        self.assertNotIn("sensitive@example.invalid", repr(write.call_args))


if __name__ == "__main__":
    unittest.main()
