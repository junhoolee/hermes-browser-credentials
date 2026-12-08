"""Generated JS runs on reconstructed real React/linkedom DOM, not marker mocks.

linkedom, react and react-dom come from ``ui/node_modules`` (``npm ci`` in ``ui``)
or from ``NODE_PATH``; without them these tests are skipped. Layout is explicitly
shimmed; this is NOT a browser/native
OS authentication test. No real CLI, accounts, vaults or passwords are used.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser_credentials import aside

AUTH = aside.POPUP_URL + '#/popup/authentication'
SCREEN = Path(__file__).parent / 'helpers' / 'native_auth_screen.mjs'
NODE = shutil.which('node')
UI_MODULES = Path(__file__).resolve().parents[1] / 'ui' / 'node_modules'
NODE_PATHS = [p for p in os.environ.get('NODE_PATH', '').split(os.pathsep) if p] + [str(UI_MODULES)]
NODE_DEPS = all(any((Path(p) / name).is_dir() for p in NODE_PATHS)
                for name in ('linkedom', 'react', 'react-dom'))


class NativeAuthStatementTests(unittest.TestCase):
    def run_screen(self, fixture, *, op='state', statement_line=None):
        self.assertIsNotNone(NODE, 'node is required for generated JS regression')
        if not NODE_DEPS:
            self.skipTest('linkedom/react/react-dom not installed: run npm ci in ui')
        with tempfile.TemporaryDirectory(prefix='native-auth-test-') as folder:
            statement = Path(folder) / 'statement.js'
            statement.write_text(statement_line or aside.build_statement(
                op, value='synthetic-master-canary' if op == 'unlock' else None,
                args={'label': 'Fixture', 'origin': 'https://example.invalid', 'host': 'example.invalid',
                      'identifier': 'fixture', 'password': 'synthetic-master-canary'} if op == 'save' else None))
            data = Path(folder) / 'fixture.json'
            data.write_text(json.dumps({'href': AUTH, **fixture}))
            assert NODE is not None
            proc = subprocess.run([NODE, str(SCREEN), str(statement), str(data)],
                                  capture_output=True, text=True, timeout=10,
                                  env={**os.environ, 'NODE_PATH': os.pathsep.join(NODE_PATHS)})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, '', 'fixture must finish without React/layout errors')
            result = json.loads(proc.stdout)
            marks = aside._marks('\n'.join(result['marks']))
            self.assertNotIn('ERR', marks, result['marks'])
            self.assertNotIn('synthetic-master-canary', proc.stdout + proc.stderr)
            return marks, result

    def test_native_mode_conflicting_with_password_form_never_types(self):
        marks, result = self.run_screen({'password': True}, op='unlock')
        self.assertEqual(marks['STATE'], ['unknown'])
        self.assertEqual(result['events'], [])

    def test_check_state_keeps_generated_native_state(self):
        def execute(account, line):
            self.assertEqual(account, 'u0')
            marks, _ = self.run_screen({}, statement_line=line)
            return {'marks': marks, 'rc': 0, 'timed_out': False}
        vault = aside.Vault('synthetic', ('Fixture',), 'fixture@example.invalid', cli_account='u0')
        with tempfile.TemporaryDirectory(prefix='native-operation-test-') as folder, \
                patch.object(aside, 'run_statement', side_effect=execute), \
                patch.object(aside, 'clean_cache', return_value={'cache_cleaned': True, 'removed': 0}):
            result = aside.check_state(vault, lock_path=Path(folder) / 'screen.lock')
        self.assertEqual(result['state'], 'native_auth_required')
        self.assertTrue(result['cache_cleaned'])
        self.assertIn('native_auth_required', aside.LOCK_STATES)

    def test_disabled_spinning_native_mode_remains_native_required(self):
        marks, result = self.run_screen({'disabled': True, 'spinner': True})
        self.assertEqual(marks['STATE'], ['native_auth_required'])
        self.assertEqual(result['events'], [])

    def test_enabled_native_mode_is_distinct_from_password_locked(self):
        marks, result = self.run_screen({})
        self.assertTrue(result['realReactFiberAttached'])
        self.assertEqual(marks['STATE'], ['native_auth_required'])
        self.assertEqual(result['events'], [])
        self.assertEqual(result['opens'], result['closes'])

    def test_native_mode_does_not_accept_a_dom_master_password(self):
        marks, result = self.run_screen({}, op='unlock')
        self.assertEqual(marks['STATE'], ['native_auth_required'])
        self.assertEqual(result['events'], [])

    def test_save_stops_before_native_mode_ui_actions(self):
        marks, result = self.run_screen({'disabled': True, 'spinner': True}, op='save')
        self.assertEqual(marks['STATE'], ['native_auth_required'])
        self.assertEqual(marks['STOP'], ['not_unlocked'])
        self.assertNotIn('CLICKED', marks)
        self.assertEqual(result['events'], [])

    def test_mode_probe_does_not_read_label_or_value(self):
        marks, _ = self.run_screen({'readTraps': True})
        self.assertEqual(marks['STATE'], ['native_auth_required'])

    def test_current_react_tree_overrides_stale_native_alternate(self):
        marks, result = self.run_screen({'timeline': [
            {'at': 0, 'href': AUTH, 'kind': 'keyless'},
            {'at': 2000, 'href': AUTH, 'kind': 'needsKey'},
        ]}, op='unlock')
        self.assertEqual(marks['STATE'], ['unknown'])
        self.assertEqual(result['events'], [])
        self.assertEqual(result['evaluations'], 21)

    def test_current_react_tree_accepts_mode_after_migration(self):
        marks, result = self.run_screen({'timeline': [
            {'at': 0, 'href': AUTH, 'kind': 'migrating'},
            {'at': 2200, 'href': AUTH, 'kind': 'keyless'},
        ]})
        self.assertEqual(marks['STATE'], ['native_auth_required'])
        self.assertGreaterEqual(result['elapsed'], 2600)

    def test_master_password_recheck_preserves_switch_to_native_mode(self):
        marks, result = self.run_screen({'mode': False, 'password': True,
                                        'afterAutocomplete': {'href': AUTH}}, op='unlock')
        self.assertEqual(marks['STATE'], ['native_auth_required'])
        self.assertEqual(result['events'], [])

    def test_native_state_requires_complete_successful_transport(self):
        good = {'STATE': ['native_auth_required'], 'DONE': ['ok']}
        cases = [
            {'marks': good, 'rc': 1, 'timed_out': False},
            {'marks': good, 'rc': 0, 'timed_out': True},
            {'marks': {**good, 'ERR': ['err']}, 'rc': 0, 'timed_out': False},
            {'marks': {'STATE': ['native_auth_required']}, 'rc': 0, 'timed_out': False},
            {'marks': {**good, 'DONE': ['ok', 'ok']}, 'rc': 0, 'timed_out': False},
            {'marks': {**good, 'STATE': ['native_auth_required', 'unlocked']}, 'rc': 0, 'timed_out': False},
        ]
        vault = aside.Vault('synthetic', ('Fixture',), 'fixture@example.invalid', cli_account='u0')
        for i, response in enumerate(cases):
            with self.subTest(transport_case=i), patch.object(aside, 'run_statement', return_value=response), \
                    patch.object(aside, 'clean_cache', return_value={'cache_cleaned': True, 'removed': 0}) as clean:
                self.assertEqual(aside._operation(vault, 'state')['state'], 'unknown')
                clean.assert_called_once()

    def test_native_mode_never_reads_saved_master_password(self):
        response = {'marks': {'STATE': ['native_auth_required'], 'DONE': ['ok']},
                    'rc': 0, 'timed_out': False}
        vault = aside.Vault('synthetic', ('Fixture',), 'fixture@example.invalid', cli_account='u0')
        with tempfile.TemporaryDirectory(prefix='native-keychain-test-') as folder, \
                patch.object(aside, 'run_statement', return_value=response) as run, \
                patch.object(aside, 'clean_cache', return_value={'cache_cleaned': True, 'removed': 0}):
            keychain = Mock(side_effect=AssertionError('must not read vault master password'))
            state = aside.ensure_unlocked(vault, lock_path=Path(folder) / 'screen.lock',
                                          keychain_value=keychain)
            keychain.assert_not_called()
            self.assertEqual(run.call_count, 1)
        self.assertEqual(state, 'native_auth_required')

    # Post-repair controls, distinct from the sequential P1 RED evidence.
    def test_ordinary_react_password_form_is_not_disabled_by_native_evidence_scan(self):
        for mutation in ({}, {'missingSlot': True}, {'removeFiber': True}, {'extraFiber': True}):
            with self.subTest(mutation=mutation):
                marks, output = self.run_screen({'mode': False, 'password': True, **mutation})
                self.assertEqual(marks['STATE'], ['locked'])
                self.assertEqual(output['events'], [])
                marks, output = self.run_screen({'mode': False, 'password': True, **mutation,
                    'afterSubmit': {'mode': False, 'search': True,
                                    'href': aside.POPUP_URL + '#/popup/vault'}}, op='unlock')
                self.assertEqual(marks['STATE'], ['unlocked'])
                self.assertEqual(output['events'], ['fill', 'submit'])

    def test_ordinary_react_vault_search_is_not_disabled_by_native_evidence_scan(self):
        for mutation in ({}, {'missingSlot': True}, {'removeFiber': True}, {'extraFiber': True}):
            for op in ('state', 'unlock'):
                with self.subTest(mutation=mutation, op=op):
                    marks, output = self.run_screen({'mode': False, 'search': True, **mutation,
                        'href': aside.POPUP_URL + '#/popup/vault'}, op=op)
                    self.assertEqual(marks['STATE'], ['unlocked'])
                    self.assertEqual(output['events'], [])

    def test_current_non_native_mode_does_not_reuse_stale_native_evidence(self):
        marks, output = self.run_screen({'timeline': [
            {'at': 0, 'href': AUTH, 'kind': 'keyless'},
            {'at': 2000, 'href': AUTH, 'kind': 'needsKey', 'password': True},
        ]})
        self.assertEqual(marks['STATE'], ['locked'])
        self.assertEqual(output['events'], [])


# Repair P1: current native evidence must survive malformed control bindings.
# Both state and unlock execute the real generated statement and selectors.
# First six variants were sequential RED; subsequent variants extend regression.
MALFORMED_NATIVE = {
    'missing_slot': {'missingSlot': True},
    'missing_button_fiber': {'removeFiber': True},
    'ambiguous_button_fiber': {'extraFiber': True},
    'no_button': {'buttons': 0},
    'duplicate_buttons': {'buttons': 2},
    'wrapped_button': {'wrapButton': True},
    'root_only_evidence': {'removeHostFibers': True},
    'hidden_button': {'hiddenButton': True},
    'hidden_mode': {'hiddenMode': True},
    'disabled_without_spinner': {'disabled': True},
    'spinner_without_disabled': {'spinner': True},
    'detached_container': {'detach': True},
    'extra_generic_button': {'extraGeneric': True},
}


def malformed_conflict_test(malformed, conflict):
    def test(self):
        for op in ('state', 'unlock'):
            with self.subTest(op=op):
                marks, result = self.run_screen({**malformed, **conflict}, op=op)
                self.assertEqual(marks['STATE'], ['unknown'])
                self.assertEqual(result['events'], [])
                self.assertEqual(result['opens'], result['closes'])
    return test


for name, malformed in MALFORMED_NATIVE.items():
    for conflict_name, conflict in {
        'password': {'password': True},
        'search': {'search': True, 'href': aside.POPUP_URL + '#/popup/vault'},
    }.items():
        setattr(NativeAuthStatementTests, 'test_malformed_native_' + name + '_' + conflict_name,
                malformed_conflict_test(malformed, conflict))


# Additional post-implementation safety matrix, NOT earlier RED evidence.
DENY_CASES = {
    'wrong_origin': {'href': 'https://example.invalid/popup.html#/popup/authentication'},
    'wrong_extension': {'href': AUTH.replace('clcdgiameigmljcbkkcbjiljinmfkncl', 'a'*32)},
    'wrong_path': {'href': AUTH.replace('/popup.html', '/popup.html.evil')},
    'query': {'href': AUTH.replace('/popup.html', '/popup.html?unexpected=1')},
    'route_suffix': {'href': AUTH + '/other'},
    'setup': {'href': aside.POPUP_URL + '#/popup/setup-required'},
    'no_route': {'href': aside.POPUP_URL},
    'vault_conflict': {'href': aside.POPUP_URL + '#/popup/vault', 'search': True},
    'loading_document': {'readyState': 'loading'},
    'empty_root': {'empty': True},
    'no_mode_metadata': {'mode': False},
    'generic_pending': {'mode': False, 'disabled': True, 'spinner': True},
    'migrating_mode': {'kind': 'migrating'},
    'needs_key_mode': {'kind': 'needsKey'},
    'legacy_password_mode': {'kind': 'legacyPassword'},
    'not_locked': {'locked': False},
    'standalone_browser': {'standalone': True},
    'hidden_button': {'hiddenButton': True},
    'hidden_mode': {'hiddenMode': True},
    'inert': {'inert': True},
    'aria_hidden': {'ariaHidden': True},
    'display_none': {'buttonStyle': {'display': 'none'}},
    'visibility_hidden': {'buttonStyle': {'visibility': 'hidden'}},
    'transparent': {'buttonStyle': {'opacity': '0'}},
    'disabled_without_spinner': {'disabled': True},
    'spinner_without_disabled': {'spinner': True},
    'missing_slot': {'missingSlot': True},
    'missing_react_evidence': {'removeFiber': True},
    'ambiguous_react_evidence': {'extraFiber': True},
    'two_buttons': {'buttons': 2},
    'other_button': {'extraGeneric': True},
    'conflicting_text_input': {'extraInput': 'text'},
    'conflicting_search': {'search': True},
    'alert': {'blocker': 'alert'},
    'dialog': {'blocker': 'dialog'},
    'progressbar': {'blocker': 'progressbar'},
    'busy': {'busy': True},
}


def deny_test(fixture):
    def test(self):
        marks, result = self.run_screen(fixture, op='unlock')
        self.assertEqual(marks['STATE'], ['unknown'])
        self.assertEqual(result['events'], [])
        self.assertLessEqual(result['evaluations'], 21)
        self.assertEqual(result['opens'], result['closes'])
    return test


for name, fixture in DENY_CASES.items():
    setattr(NativeAuthStatementTests, 'test_deny_' + name, deny_test(fixture))
for name, label in {'korean': 'Mac 비밀번호 인증으로 잠금 해제', 'english': 'Unlock with your Mac password',
                    'unrelated': 'Retry', 'empty': ''}.items():
    def label_test(self, label=label):
        marks, _ = self.run_screen({'label': label})
        self.assertEqual(marks['STATE'], ['native_auth_required'])
    setattr(NativeAuthStatementTests, 'test_label_independent_' + name, label_test)


if __name__ == '__main__':
    unittest.main()
