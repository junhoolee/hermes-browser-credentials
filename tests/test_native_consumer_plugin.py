"""Private plugin integration; no hosted notifiers, accounts or live config."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from browser_credentials.plugin import BrowserCredentials, REQUEST_SCHEMA
from browser_credentials.native_ax import MacAXBackend
from browser_credentials.native_consumer import NativeDenied
from test_native_consumer_ax import Origin, Probe
from test_native_consumer import envelope, PUBLIC


class NativePluginTests(unittest.TestCase):
    def service(self):
        svc=BrowserCredentials(SimpleNamespace(profile_name="test-profile"))
        svc.requester=Mock(return_value=dict(type="agent",profile="test-profile",platform="test",session_key="task-session",user_id="task-user"))
        return svc

    def test_default_aside_provenance_denies_before_ordinary_start(self):
        svc=self.service();svc._start=Mock()
        with self.assertRaises(NativeDenied):
            svc.native_auth_session("1234abcd",capability="native-login-once")
        svc._start.assert_not_called()

    def test_missing_requester_context_denies_before_origin_binding(self):
        svc=self.service();svc.requester.return_value['session_key']=''
        origin=Mock()
        with self.assertRaises(NativeDenied):
            svc.native_auth_session("1234abcd",capability="native-login-once",origin=origin)
        origin.bind.assert_not_called()

    def test_private_plugin_context_reaches_native_service_without_ordinary_request(self):
        svc=self.service(); probe=Probe()
        svc._start=Mock(side_effect=AssertionError("ordinary request must not be used"))
        s=svc.native_auth_session("1234abcd",capability="native-login-once",origin=Origin(),probe=probe)
        opened=s.open(); result=s.submit(envelope(s,opened))
        self.assertEqual(result["status"],"input_delivered")
        self.assertEqual(result["profile"],"test-profile")
        self.assertEqual(len(s.scope.context_id),64)
        self.assertEqual(probe.writes,[("field-ref",PUBLIC),("field-ref","")])
        svc._start.assert_not_called()
        self.assertNotIn(PUBLIC,json.dumps(result))
        self.assertNotIn("macos_login_password",REQUEST_SCHEMA['parameters']['properties']['kind']['enum'])


if __name__ == '__main__':
    unittest.main()
