"""Real discovery -> generated JS/parser -> handler, entirely offline.

Only CLI host discovery/transport, cache cleanup, credential reads and link
creation are synthetic boundaries. No browser, real credentials or native UI.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from browser_credentials import aside, native_auth, store_policy, vault_unlock
import test_aside_native_auth as native_fixture


COLLIDING = ('synthetic-vault-5967', 'synthetic-vault-14163')
COLLISION_ID = '2729ced5'
CANARY = 'synthetic-master-canary'
LOCKED = {'mode': False, 'password': True}
UNLOCKED = {'mode': False, 'search': True, 'href': aside.POPUP_URL + '#/popup/vault'}
UNKNOWN = {'href': native_fixture.AUTH, 'missingSlot': True}
NATIVE = {'href': native_fixture.AUTH}


class PublicIdCollisionTests(unittest.TestCase):
    run_screen = native_fixture.NativeAuthStatementTests.run_screen

    def run_handler(self, initial, *, names=COLLIDING, selected=None,
                    use_keychain=True, probe_first=False):
        """Use the real list_vaults producer, not preconstructed Vault objects."""
        self.assertEqual(len(initial), len(names))
        traces, discovered, probes = [], [], []
        requests = Mock(return_value='synthetic-repair3-request')

        def prompted(choices, *, report, **kwargs):
            request_id = requests()
            report.update(status='delivered', request_id=request_id)
            return CANARY, choices[0]['id']

        def host_profiles(bin_path, number):
            self.assertEqual(bin_path, '/not-executed')
            self.assertIn(number, range(len(names)))
            return {'labels': ['Synthetic ' + str(number)], 'connected': True}

        def execute(account, line):
            header = json.loads(line.split('/*hsi:', 1)[1].split('*/', 1)[0])
            index = int(account[1:])
            fixture = initial[index] if header['op'] == 'state' else {**LOCKED, 'afterSubmit': UNLOCKED}
            marks, output = self.run_screen(fixture, statement_line=line)
            traces.append({'account': account, 'op': header['op'], 'state': marks['STATE'],
                           'events': output['events'], 'opens': output['opens'], 'closes': output['closes']})
            return {'marks': marks, 'rc': 0, 'timed_out': False}

        original_list = aside.list_vaults

        def discover(bin_path):
            vaults = original_list(bin_path)
            discovered.append([{'id': v.id, 'cli_account': v.cli_account} for v in vaults])
            first_indices = [i for i, name in enumerate(names) if name not in names[:i]]
            self.assertEqual([v.cli_account for v in vaults], ['u' + str(i) for i in first_indices])
            self.assertEqual([v.id for v in vaults], [aside.vault_id(names[i]) for i in first_indices])
            return vaults

        with tempfile.TemporaryDirectory(prefix='repair3-collision-') as folder:
            root = Path(folder)
            (root / 'hermes').mkdir()  # Audit root exists even when preflight opens no lock file.
            home = root / 'synthetic-aside'
            (home / 'password-manager').mkdir(parents=True)
            (home / 'accounts.json').write_text(json.dumps({
                'accounts': [{'id': i} for i in range(len(names))],
                'profileAccountBindings': {str(i): {'accountId': i, 'profileIndex': i,
                    'profilePath': 'Profile ' + str(i)} for i in range(len(names))}}))
            (home / 'password-manager' / 'accounts.json').write_text(json.dumps({
                'accounts': [{'id': name, 'email': 'fixture' + str(i) + '@example.invalid'}
                             for i, name in enumerate(names)],
                'connections': [{'profileId': i, 'pwmAccountId': name} for i, name in enumerate(names)]}))
            prompt = Mock(side_effect=prompted)
            item = {'id': 'synthetic-item', 'service': 'synthetic-service', 'account': 'synthetic-account'}
            setting = Mock(return_value={aside.vault_id(name): item['id'] for name in names}
                           if use_keychain else None)
            allow_list = Mock(return_value=[item])
            dispatch = Mock(side_effect=AssertionError('native or credential dispatch is forbidden'))
            svc = SimpleNamespace(policy=lambda: store_policy.read_policy(None), hermes_root=lambda: str(root / 'hermes'), aside_unlock_prompt=prompt,
                                  session_profile=lambda: 'default', unlock_purpose=lambda p: p,
                                  requester=lambda _: {'type': 'agent'}, setting=setting, allow_list=allow_list,
                                  ctx=SimpleNamespace(dispatch_tool=dispatch))
            with patch.object(aside, 'aside_home', return_value=home), \
                    patch.object(aside, 'aside_bin', return_value='/not-executed'), \
                    patch.object(aside, 'app_running', return_value=True), \
                    patch.object(aside, 'host_profiles', side_effect=host_profiles), \
                    patch.object(aside, 'list_vaults', side_effect=discover), \
                    patch.object(aside, 'run_statement', side_effect=execute), \
                    patch.object(aside, 'clean_cache', return_value={'cache_cleaned': True, 'removed': 0}), \
                    patch.object(vault_unlock, 'aside_keychain_items', wraps=vault_unlock.aside_keychain_items) as lookup, \
                    patch.object(vault_unlock, '_read_listed_item', return_value=CANARY) as read, \
                    patch.object(native_auth, 'denial', wraps=native_auth.denial) as native, \
                    patch.object(aside, 'check_state', wraps=aside.check_state) as check, \
                    patch.object(aside, 'try_unlock', wraps=aside.try_unlock) as unlock:
                if probe_first:
                    for vault in aside.list_vaults('/not-executed'):
                        probes.append(aside.check_state(vault, lock_path=root / 'probe.lock')['state'])
                    self.assertTrue(all(t['events'] == [] for t in traces))
                    traces.clear()
                    check.reset_mock()
                args = {'target': 'aside', 'purpose': 'Synthetic public ID collision check'}
                if selected is not None:
                    args['aside_vault'] = selected
                result = json.loads(vault_unlock.tool_vault_unlock(svc, args))
            audit_path = root / 'hermes' / 'logs' / 'secure-input.jsonl'
            records = [json.loads(line) for line in audit_path.read_text().splitlines()]
            self.assertEqual(audit_path.stat().st_mode & 0o777, 0o600)
        events = [event for trace in traces for event in trace['events']]
        observation = {'discovered': discovered, 'probes': probes, 'traces': traces, 'result': result,
                       'audit': records, 'counts': {'checks': check.call_count, 'lookups': lookup.call_count,
                       'settings': setting.call_count, 'allow_list': allow_list.call_count,
                       'reads': read.call_count, 'unlocks': unlock.call_count, 'prompts': prompt.call_count,
                       'requests': requests.call_count, 'fills': events.count('fill'),
                       'submits': events.count('submit'), 'native': native.call_count,
                       'dispatch': dispatch.call_count}}
        print('REPAIR3_TRACE:' + json.dumps(observation))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['event'], 'vault_unlock')
        self.assertEqual(records[0]['request_id'], result['browser_credentials']['request_id'])
        self.assertEqual(records[0]['detail']['via'], result['via'])
        self.assertEqual(records[0]['detail']['reason'], result['reason'])
        self.assertEqual(records[0]['detail']['result'], result['status'])
        self.assertTrue(all(t['opens'] == t['closes'] for t in traces))
        public = json.dumps(result) + json.dumps(records)
        for forbidden in (CANARY, *names, *('fixture' + str(i) + '@example.invalid' for i in range(len(names))),
                          'synthetic-service', 'synthetic-account', 'synthetic-item'):
            self.assertNotIn(forbidden, public)
        return observation

    def assert_ambiguous_stop(self, observation, expected_ids=(COLLISION_ID, COLLISION_ID)):
        result = observation['result']
        self.assertEqual((result['status'], result['reason']), ('failed', 'ambiguous_vault'))
        self.assertFalse(result['success'])
        self.assertIsNone(result['via'])
        self.assertEqual(result['browser_credentials'], {'request_id': None})
        self.assertEqual([v['state'] for v in result['vaults']], ['unknown'] * len(expected_ids))
        self.assertEqual([v['id'] for v in result['vaults']], list(expected_ids))
        self.assertEqual(observation['audit'][0]['detail'], {
            'target': 'aside', 'vault': None, 'via': None, 'result': 'failed', 'reason': 'ambiguous_vault'})
        self.assertEqual(observation['counts'], dict.fromkeys(observation['counts'], 0))
        self.assertEqual(observation['traces'], [])

    def test_all_selected_collision_rejects_before_any_consumer(self):
        self.assertEqual([aside.vault_id(name) for name in COLLIDING], [COLLISION_ID, COLLISION_ID])
        observation = self.run_handler([UNKNOWN, LOCKED])
        self.assert_ambiguous_stop(observation)

    # These matrices/controls extend regression coverage AFTER the one sequential
    # RED -> GREEN slice above; they are not additional claimed TDD cycles.
    def test_duplicate_states_and_explicit_selection_fail_closed(self):
        states = {'unknown': UNKNOWN, 'locked': LOCKED, 'native_auth_required': NATIVE, 'unlocked': UNLOCKED}
        pairs = [('unknown', 'locked'), ('unknown', 'native_auth_required'), ('locked', 'unlocked'),
                 ('locked', 'locked'), ('unlocked', 'unlocked'), ('unknown', 'unlocked')]
        pairs = list(dict.fromkeys(pair for a, b in pairs for pair in ((a, b), (b, a))))
        for pair in pairs:
            for selected in (None, COLLISION_ID):
                with self.subTest(states=pair, selected=selected):
                    observation = self.run_handler([states[s] for s in pair], selected=selected,
                                                   probe_first=True)
                    self.assertEqual(observation['probes'], list(pair))
                    self.assert_ambiguous_stop(observation)

    def test_duplicate_selection_rejects_before_link_creation_without_keychain(self):
        for selected in (None, COLLISION_ID):
            with self.subTest(selected=selected):
                self.assert_ambiguous_stop(self.run_handler([LOCKED, LOCKED], selected=selected,
                                                           use_keychain=False))

    def test_all_selected_rejects_before_a_preceding_unique_vault_consumer(self):
        unique = 'synthetic-other-noncolliding-control'
        names = (unique, *COLLIDING)
        observation = self.run_handler([LOCKED, UNKNOWN, LOCKED], names=names)
        self.assert_ambiguous_stop(observation, [aside.vault_id(name) for name in names])

    def test_explicit_unique_selection_ignores_unselected_collision(self):
        unique = 'synthetic-other-noncolliding-control'
        observation = self.run_handler([UNKNOWN, NATIVE, LOCKED], names=(*COLLIDING, unique),
                                       selected=aside.vault_id(unique))
        result = observation['result']
        self.assertEqual((result['status'], result['via']), ('unlocked', 'keychain'))
        self.assertEqual([v['id'] for v in result['vaults']], [aside.vault_id(unique)])
        self.assertEqual([t['account'] for t in observation['traces']], ['u2', 'u2'])
        self.assertEqual(observation['counts'], {'checks': 1, 'lookups': 1, 'settings': 1, 'allow_list': 1,
            'reads': 1, 'unlocks': 1, 'prompts': 0, 'requests': 0, 'fills': 1, 'submits': 1,
            'native': 0, 'dispatch': 0})
        self.assertEqual(observation['audit'][0]['detail']['vault'], aside.vault_id(unique))

    def test_unique_ids_preserve_whole_operation_unknown_guard(self):
        names = (COLLIDING[0], 'synthetic-other-noncolliding-control')
        self.assertNotEqual(*[aside.vault_id(name) for name in names])
        for other in (LOCKED, NATIVE, UNLOCKED):
            for initial in ([UNKNOWN, other], [other, UNKNOWN]):
                with self.subTest(initial=initial):
                    observation = self.run_handler(initial, names=names)
                    result = observation['result']
                    self.assertEqual((result['status'], result['reason']), ('failed', 'aside_state_unknown'))
                    self.assertFalse(result['success'])
                    self.assertIsNone(result['via'])
                    self.assertEqual(result['browser_credentials'], {'request_id': None})
                    self.assertEqual(observation['counts'], {
                        **dict.fromkeys(observation['counts'], 0), 'checks': 2})
                    self.assertIn('unknown', [v['state'] for v in result['vaults']])

    def test_unique_keychain_controls_preserve_each_actual_account(self):
        names = (COLLIDING[0], 'synthetic-other-noncolliding-control')
        for initial, reads in (([LOCKED, LOCKED], 2), ([LOCKED, UNLOCKED], 1)):
            with self.subTest(initial=initial):
                observation = self.run_handler(initial, names=names)
                result = observation['result']
                self.assertTrue(result['success'])
                self.assertEqual((result['status'], result['via']), ('unlocked', 'keychain'))
                self.assertEqual([v['state'] for v in result['vaults']], ['unlocked', 'unlocked'])
                self.assertEqual(len({v['id'] for v in result['vaults']}), 2)
                self.assertTrue(all(len(v['id']) == 8 and all(c in '0123456789abcdef' for c in v['id'])
                                    for v in result['vaults']))
                self.assertEqual(result['browser_credentials'], {'request_id': None})
                self.assertEqual(observation['counts'], {'checks': 2, 'lookups': 1, 'settings': 1, 'allow_list': 1,
                    'reads': reads, 'unlocks': reads, 'prompts': 0, 'requests': 0, 'fills': reads,
                    'submits': reads, 'native': 0, 'dispatch': 0})

    def test_unique_link_control_preserves_request_id_via_and_audit(self):
        observation = self.run_handler([LOCKED], names=(COLLIDING[0],), use_keychain=False)
        result = observation['result']
        self.assertTrue(result['success'])
        self.assertEqual((result['status'], result['via']), ('unlocked', 'link'))
        self.assertEqual(result['browser_credentials'], {'request_id': 'synthetic-repair3-request'})
        self.assertEqual(observation['audit'][0]['detail']['vault'], COLLISION_ID)
        self.assertEqual(observation['counts'], {'checks': 1, 'lookups': 1, 'settings': 1, 'allow_list': 0,
            'reads': 0, 'unlocks': 1, 'prompts': 1, 'requests': 1, 'fills': 1, 'submits': 1,
            'native': 0, 'dispatch': 0})

    def test_unique_unlocked_and_native_controls_preserve_existing_results(self):
        for initial, status, reason, native in ((UNLOCKED, 'already_unlocked', None, 0),
                                               (NATIVE, 'unavailable', 'native_input_unsupported', 1)):
            with self.subTest(initial=initial):
                observation = self.run_handler([initial], names=(COLLIDING[0],))
                result = observation['result']
                self.assertEqual((result['status'], result['reason']), (status, reason))
                self.assertEqual(result['success'], status == 'already_unlocked')
                self.assertIsNone(result['via'])
                self.assertEqual(result['browser_credentials'], {'request_id': None})
                self.assertEqual(observation['counts'], {
                    **dict.fromkeys(observation['counts'], 0), 'checks': 1, 'native': native})

    def test_one_real_account_connected_to_two_profiles_is_not_a_collision(self):
        observation = self.run_handler([LOCKED, LOCKED], names=(COLLIDING[0], COLLIDING[0]))
        self.assertEqual(observation['discovered'], [[{'id': COLLISION_ID, 'cli_account': 'u0'}]])
        self.assertEqual(observation['result']['status'], 'unlocked')
        self.assertEqual(observation['result']['vaults'], [{
            'id': COLLISION_ID, 'profiles': ['Synthetic 0', 'Synthetic 1'], 'state': 'unlocked'}])
        self.assertEqual(observation['counts']['reads'], 1)
        self.assertEqual(observation['counts']['unlocks'], 1)


if __name__ == '__main__':
    unittest.main()
