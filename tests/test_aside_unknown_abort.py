"""Offline generated-JS -> parser -> handler safety contract.

Only discovery, keychain values, link requests and cache cleanup are mocked.
The checked-in React/linkedom fixture executes the actual generated JS. This
is not a live browser, keychain, native dialog or authentication acceptance.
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


LOCKED = {'mode': False, 'password': True}
UNLOCKED = {'mode': False, 'search': True, 'href': aside.POPUP_URL + '#/popup/vault'}
MALFORMED = ({'missingSlot': True}, {'password': True})


class UnknownAbortGeneratedTests(unittest.TestCase):
    run_screen = native_fixture.NativeAuthStatementTests.run_screen

    def run_handler(self, initial, transitions=None, *, keychain_ids=None, submit_link=False,
                    selected=None):
        vaults = [aside.Vault(id=vid, profiles=('Synthetic',), account='fixture@example.invalid',
                             cli_account='u' + str(i))
                  for i, vid in enumerate(('1234abcd', '5678abcd', '9abc1234')[:len(initial)])]
        ids = set(range(len(vaults))) if keychain_ids is None else set(keychain_ids)
        items = {v.id: {'service': 'synthetic', 'account': 'synthetic'}
                 for i, v in enumerate(vaults) if i in ids}
        traces = []
        requests = Mock(return_value='synthetic-link-request')

        def prompted(choices, *, report, **kwargs):
            request_id = requests()
            report.update(status='delivered' if submit_link else 'cancelled', request_id=request_id)
            return ('synthetic-master-canary', choices[0]['id']) if submit_link else ('', None)

        def execute(account, line):
            header = json.loads(line.split('/*hsi:', 1)[1].split('*/', 1)[0])
            index = int(account[1:])
            fixture = initial[index] if header['op'] == 'state' else (transitions or {}).get(index, LOCKED)
            marks, output = self.run_screen(fixture, statement_line=line)
            traces.append({'account': account, 'op': header['op'], 'state': marks['STATE'],
                           'events': output['events'], 'opens': output['opens'], 'closes': output['closes']})
            return {'marks': marks, 'rc': 0, 'timed_out': False}

        with tempfile.TemporaryDirectory(prefix='repair2-unknown-handler-') as folder:
            prompt = Mock(side_effect=prompted)
            svc = SimpleNamespace(policy=lambda: store_policy.read_policy(None), hermes_root=lambda: folder, aside_unlock_prompt=prompt,
                                  session_profile=lambda: 'default', unlock_purpose=lambda p: p,
                                  requester=lambda _: {'type': 'agent'})
            with patch.object(aside, 'aside_bin', return_value='/not-executed'), \
                    patch.object(aside, 'app_running', return_value=True), \
                    patch.object(aside, 'list_vaults', return_value=vaults), \
                    patch.object(aside, 'run_statement', side_effect=execute), \
                    patch.object(aside, 'clean_cache', return_value={'cache_cleaned': True, 'removed': 0}) as clean, \
                    patch.object(vault_unlock, 'aside_keychain_items', return_value=items) as item_lookup, \
                    patch.object(native_auth, 'denial', wraps=native_auth.denial) as native_denial, \
                    patch.object(vault_unlock, '_read_listed_item',
                                 return_value='synthetic-master-canary') as read:
                args = {'target': 'aside', 'purpose': 'Synthetic unknown-state stop'}
                if selected is not None:
                    args['aside_vault'] = vaults[selected].id
                result = json.loads(vault_unlock.tool_vault_unlock(svc, args))
            audit_path = Path(folder) / 'logs' / 'secure-input.jsonl'
            records = [json.loads(line) for line in audit_path.read_text().splitlines()]
        events = [event for trace in traces for event in trace['events']]
        observation = {'traces': traces, 'counts': {
            'keychain_reads': read.call_count, 'prompts': prompt.call_count, 'requests': requests.call_count,
            'fills': events.count('fill'), 'submits': events.count('submit'),
            'item_lookups': item_lookup.call_count, 'native_denials': native_denial.call_count,
            'cache_cleanups': clean.call_count},
            'result': result, 'audit': records}
        print('REPAIR2_TRACE:' + json.dumps(observation))
        self.assertNotIn('synthetic-master-canary', json.dumps(result) + json.dumps(records))
        self.assertNotIn('fixture@example.invalid', json.dumps(result) + json.dumps(records))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['request_id'], result['browser_credentials']['request_id'])
        self.assertEqual(records[0]['detail']['via'], result['via'])
        self.assertTrue(all(t['opens'] == t['closes'] for t in traces))
        return observation

    def assert_unknown_stop(self, observation, *, reads, fills=0, submits=0, prompts=0,
                            requests=0, via=None):
        counts = observation['counts']
        self.assertEqual({k: counts[k] for k in ('keychain_reads', 'prompts', 'requests', 'fills', 'submits')},
                         {'keychain_reads': reads, 'prompts': prompts, 'requests': requests,
                          'fills': fills, 'submits': submits})
        result = observation['result']
        self.assertEqual((result['status'], result['reason']), ('failed', 'aside_state_unknown'))
        self.assertFalse(result['success'])
        self.assertEqual(result['via'], via)
        self.assertEqual(result['browser_credentials']['request_id'],
                         'synthetic-link-request' if requests else None)
        self.assertEqual(observation['audit'][0]['detail']['reason'], 'aside_state_unknown')
        self.assertEqual(counts['native_denials'], 0, 'unknown must not dispatch a native credential consumer')

    def test_initial_unknown_vault_blocks_all_selected_secrets(self):
        for mutation in MALFORMED:
            unknown = {'href': native_fixture.AUTH, **mutation}
            for initial in ([unknown, LOCKED], [LOCKED, unknown]):
                with self.subTest(mutation=mutation, unknown_first=initial[0] is unknown):
                    observation = self.run_handler(initial)
                    self.assert_unknown_stop(observation, reads=0)
                    self.assertEqual([t['op'] for t in observation['traces']], ['state', 'state'])
                    self.assertEqual(observation['counts']['item_lookups'], 0)
                    self.assertEqual(observation['counts']['cache_cleanups'], 2)

    def test_malformed_native_after_autocomplete_stops_before_next_vault(self):
        for mutation in MALFORMED:
            with self.subTest(mutation=mutation):
                observation = self.run_handler([LOCKED, LOCKED], {
                    0: {**LOCKED, 'afterAutocomplete': {'href': native_fixture.AUTH, **mutation}}})
                self.assert_unknown_stop(observation, reads=1)
                self.assertEqual([t['op'] for t in observation['traces']], ['state', 'state', 'unlock'])
                self.assertEqual(observation['traces'][-1]['state'], ['unknown'])
                self.assertEqual([v['state'] for v in observation['result']['vaults']], ['unknown', 'locked'])
                self.assertEqual(observation['counts']['cache_cleanups'], 3)


    # The following cross-products are post-implementation regression evidence,
    # not additional sequential RED -> GREEN cycles.
    def test_initial_unknown_wins_over_unlocked_or_native_in_either_order(self):
        for mutation in MALFORMED:
            unknown = {'href': native_fixture.AUTH, **mutation}
            for other in (UNLOCKED, {'href': native_fixture.AUTH}, unknown):
                for initial in ([unknown, other], [other, unknown]):
                    with self.subTest(mutation=mutation, initial=initial):
                        observation = self.run_handler(initial)
                        self.assert_unknown_stop(observation, reads=0)
                        self.assertEqual(observation['counts']['item_lookups'], 0)
                        self.assertEqual([t['op'] for t in observation['traces']], ['state', 'state'])

    def test_unknown_at_each_unlock_checkpoint_stops_remaining_vaults(self):
        for mutation in MALFORMED:
            unknown = {'href': native_fixture.AUTH, **mutation}
            for phase in ('first_probe', 'afterAutocomplete', 'afterSubmit'):
                for prior_success in (False, True):
                    with self.subTest(mutation=mutation, phase=phase, prior_success=prior_success):
                        index = int(prior_success)
                        transition = unknown if phase == 'first_probe' else {**LOCKED, phase: unknown}
                        transitions = {index: transition}
                        if prior_success:
                            transitions[0] = {**LOCKED, 'afterSubmit': UNLOCKED}
                        observation = self.run_handler([LOCKED] * (2 + index), transitions)
                        performed = index + int(phase == 'afterSubmit')
                        self.assert_unknown_stop(observation, reads=1 + index, fills=performed,
                                                 submits=performed, via='keychain' if prior_success else None)
                        unlocks = [t for t in observation['traces'] if t['op'] == 'unlock']
                        self.assertEqual(len(unlocks), 1 + index)
                        self.assertEqual(unlocks[-1]['account'], 'u' + str(index))
                        self.assertEqual(unlocks[-1]['state'], ['unknown'])
                        self.assertEqual(unlocks[-1]['events'], ['fill', 'submit'] if phase == 'afterSubmit' else [])
                        self.assertEqual(observation['result']['vaults'][-1]['state'], 'locked')

    def test_post_link_unknown_keeps_existing_request_and_link_provenance(self):
        for mutation in MALFORMED:
            unknown = {'href': native_fixture.AUTH, **mutation}
            for phase in ('first_probe', 'afterAutocomplete', 'afterSubmit'):
                for prior_success in (False, True):
                    with self.subTest(mutation=mutation, phase=phase, prior_success=prior_success):
                        index = int(prior_success)
                        transition = unknown if phase == 'first_probe' else {**LOCKED, phase: unknown}
                        transitions = {index: transition}
                        if prior_success:
                            transitions[0] = {**LOCKED, 'afterSubmit': UNLOCKED}
                        observation = self.run_handler([LOCKED] * (1 + index), transitions,
                            keychain_ids=[0] if prior_success else [], submit_link=True)
                        performed = index + int(phase == 'afterSubmit')
                        self.assert_unknown_stop(observation, reads=index, fills=performed, submits=performed,
                                                 prompts=1, requests=1, via='link')
                        self.assertEqual(observation['result']['vaults'][-1]['state'], 'unknown')

    def test_selected_vault_is_not_blocked_by_unselected_unknown(self):
        observation = self.run_handler([{'href': native_fixture.AUTH, 'missingSlot': True}, LOCKED],
            {1: {**LOCKED, 'afterSubmit': UNLOCKED}}, selected=1)
        self.assertEqual((observation['result']['status'], observation['result']['via']), ('unlocked', 'keychain'))
        self.assertEqual([t['account'] for t in observation['traces']], ['u1', 'u1'])
        self.assertEqual(observation['counts'], {'keychain_reads': 1, 'prompts': 0, 'requests': 0,
            'fills': 1, 'submits': 1, 'item_lookups': 1, 'native_denials': 0, 'cache_cleanups': 2})

    def test_already_unlocked_selected_vaults_need_no_secret(self):
        observation = self.run_handler([UNLOCKED, UNLOCKED])
        self.assertEqual(observation['result']['status'], 'already_unlocked')
        self.assertEqual(observation['counts'], {'keychain_reads': 0, 'prompts': 0, 'requests': 0,
            'fills': 0, 'submits': 0, 'item_lookups': 0, 'native_denials': 0, 'cache_cleanups': 2})

    def test_valid_native_state_keeps_original_denial_without_vault_secret(self):
        for initial in ([{}], [{}, LOCKED], [UNLOCKED, {}], [{}, {}]):
            with self.subTest(initial=initial):
                observation = self.run_handler(initial)
                self.assertEqual(observation['result']['reason'], 'native_input_unsupported')
                self.assertEqual(observation['counts'], {'keychain_reads': 0, 'prompts': 0, 'requests': 0,
                    'fills': 0, 'submits': 0, 'item_lookups': 0, 'native_denials': 1,
                    'cache_cleanups': len(initial)})
                self.assertIn('native_auth_required', [v['state'] for v in observation['result']['vaults']])

    def test_valid_ordinary_multi_vault_keychain_unlock_is_preserved(self):
        observation = self.run_handler([LOCKED, LOCKED],
            {i: {**LOCKED, 'afterSubmit': UNLOCKED} for i in (0, 1)})
        self.assertEqual((observation['result']['status'], observation['result']['via']), ('unlocked', 'keychain'))
        self.assertEqual(observation['counts'], {'keychain_reads': 2, 'prompts': 0, 'requests': 0,
            'fills': 2, 'submits': 2, 'item_lookups': 1, 'native_denials': 0, 'cache_cleanups': 4})

    def test_valid_ordinary_link_unlock_is_preserved(self):
        observation = self.run_handler([LOCKED], {0: {**LOCKED, 'afterSubmit': UNLOCKED}},
                                       keychain_ids=[], submit_link=True)
        self.assertEqual((observation['result']['status'], observation['result']['via']), ('unlocked', 'link'))
        self.assertEqual(observation['counts'], {'keychain_reads': 0, 'prompts': 1, 'requests': 1,
            'fills': 1, 'submits': 1, 'item_lookups': 1, 'native_denials': 0, 'cache_cleanups': 2})

    def test_rejected_ordinary_keychain_can_still_request_one_link(self):
        observation = self.run_handler([LOCKED])
        self.assertEqual((observation['result']['status'], observation['result']['reason']), ('declined', 'cancelled'))
        self.assertEqual(observation['counts'], {'keychain_reads': 1, 'prompts': 1, 'requests': 1,
            'fills': 1, 'submits': 1, 'item_lookups': 1, 'native_denials': 0, 'cache_cleanups': 2})


if __name__ == '__main__':
    unittest.main()
