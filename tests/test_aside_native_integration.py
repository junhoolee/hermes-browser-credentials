"""Offline generated JS -> marks/parser -> real unlock handler regressions.

Only process/account discovery, synthetic keychain/link input and cache cleanup
are replaced. check_state/try_unlock/_operation/locking/the handler are real.
React/linkedom layout shims are not a live browser/native authentication test.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from browser_credentials import aside, store_policy, vault_unlock
import test_aside_native_auth as native_fixture


class GeneratedNativeConsumerTests(unittest.TestCase):
    run_screen = native_fixture.NativeAuthStatementTests.run_screen

    def test_pre_fill_native_transition_stops_multi_vault_secret_collection(self):
        vaults = [aside.Vault(id=vid, profiles=('Synthetic',), account='fixture@example.invalid',
                              cli_account='u' + str(i))
                  for i, vid in enumerate(('1234abcd', '5678abcd'))]
        items = {v.id: {'service': 'synthetic', 'account': 'synthetic'} for v in vaults}
        traces = []

        def execute(account, line):
            header = json.loads(line.split('/*hsi:', 1)[1].split('*/', 1)[0])
            fixture: dict = {'mode': False, 'password': True}
            if account == 'u0' and header['op'] == 'unlock':
                fixture['afterAutocomplete'] = {'href': native_fixture.AUTH}
            marks, result = self.run_screen(fixture, statement_line=line)
            traces.append({'account': account, 'op': header['op'],
                           'state': marks['STATE'], 'events': result['events']})
            return {'marks': marks, 'rc': 0, 'timed_out': False}

        def declined(*args, report, **kwargs):
            report.update(status='cancelled', request_id='synthetic-unwanted-request')
            return '', None

        with tempfile.TemporaryDirectory(prefix='native-consumer-') as folder:
            prompt = Mock(side_effect=declined)
            svc = SimpleNamespace(policy=lambda: store_policy.read_policy(None), hermes_root=lambda: folder, aside_unlock_prompt=prompt)
            with patch.object(aside, 'aside_bin', return_value='/not-executed'), \
                    patch.object(aside, 'app_running', return_value=True), \
                    patch.object(aside, 'list_vaults', return_value=vaults), \
                    patch.object(aside, 'run_statement', side_effect=execute), \
                    patch.object(aside, 'clean_cache', return_value={
                        'cache_cleaned': True, 'removed': 0}) as clean, \
                    patch.object(vault_unlock, 'aside_keychain_items', return_value=items), \
                    patch.object(vault_unlock, '_read_listed_item',
                                 return_value='synthetic-master-canary') as read:
                result = json.loads(vault_unlock.unlock_aside(svc, purpose='Synthetic transition'))
        print('REPAIR_TRACE:' + json.dumps({'case': 'pre_fill_multi_vault', 'traces': traces,
                                           'reads': read.call_count, 'prompts': prompt.call_count,
                                           'result': result}))
        self.assertEqual(read.call_count, 1, 'native producer must abort before second vault read')
        prompt.assert_not_called()
        self.assertEqual([t['op'] for t in traces], ['state', 'state', 'unlock'])
        self.assertEqual(traces[-1]['state'], ['native_auth_required'])
        self.assertTrue(all(t['events'] == [] for t in traces))
        self.assertEqual(clean.call_count, 3)
        self.assertEqual((result['status'], result['reason']),
                         ('unavailable', 'native_input_unsupported'))
        self.assertEqual([v['state'] for v in result['vaults']], ['native_auth_required', 'locked'])
        self.assertEqual(result['browser_credentials'], {'request_id': None})
        self.assertNotIn('synthetic-master-canary', json.dumps(result))

    def test_post_link_native_transition_keeps_link_provenance_in_result_and_audit(self):
        from browser_credentials import audit
        for prior_keychain in (False, True):
            with self.subTest(prior_keychain=prior_keychain):
                vaults = [aside.Vault(id=vid, profiles=('Synthetic',), account='fixture@example.invalid',
                                      cli_account='u' + str(i))
                          for i, vid in enumerate(('1234abcd', '5678abcd') if prior_keychain else ('1234abcd',))]
                chosen = vaults[-1]
                traces = []

                def execute(account, line):
                    header = json.loads(line.split('/*hsi:', 1)[1].split('*/', 1)[0])
                    fixture: dict = {'mode': False, 'password': True}
                    if header['op'] == 'unlock':
                        fixture['afterSubmit'] = ({'href': native_fixture.AUTH} if account == chosen.cli_account
                                                  else {'mode': False, 'search': True,
                                                        'href': aside.POPUP_URL + '#/popup/vault'})
                    marks, output = self.run_screen(fixture, statement_line=line)
                    traces.append({'account': account, 'op': header['op'], 'state': marks['STATE'],
                                   'events': output['events'], 'opens': output['opens'], 'closes': output['closes']})
                    return {'marks': marks, 'rc': 0, 'timed_out': False}

                def submitted(choices, *, report, **kwargs):
                    self.assertEqual([v['id'] for v in choices], [chosen.id])
                    report.update(status='delivered', request_id='synthetic-link-request')
                    return 'synthetic-master-canary', chosen.id

                items = {vaults[0].id: {'service': 'synthetic', 'account': 'synthetic'}} if prior_keychain else {}
                with tempfile.TemporaryDirectory(prefix='native-link-consumer-') as folder:
                    prompt = Mock(side_effect=submitted)
                    svc = SimpleNamespace(policy=lambda: store_policy.read_policy(None), hermes_root=lambda: folder, aside_unlock_prompt=prompt,
                                          session_profile=lambda: 'default', unlock_purpose=lambda p: p,
                                          requester=lambda _: {'type': 'agent'})
                    with patch.object(aside, 'aside_bin', return_value='/not-executed'), \
                            patch.object(aside, 'app_running', return_value=True), \
                            patch.object(aside, 'list_vaults', return_value=vaults), \
                            patch.object(aside, 'run_statement', side_effect=execute), \
                            patch.object(aside, 'clean_cache', return_value={
                                'cache_cleaned': True, 'removed': 0}), \
                            patch.object(vault_unlock, 'aside_keychain_items', return_value=items), \
                            patch.object(vault_unlock, '_read_listed_item',
                                         return_value='synthetic-master-canary') as read, \
                            patch.object(audit, 'write_unbound', wraps=audit.write_unbound) as write:
                        result = json.loads(vault_unlock.tool_vault_unlock(
                            svc, {'target': 'aside', 'purpose': 'Synthetic post-link native transition'}))
                    audit_path = Path(folder) / 'logs' / 'secure-input.jsonl'
                    records = [json.loads(line) for line in audit_path.read_text().splitlines()]
                    self.assertEqual(audit_path.stat().st_mode & 0o777, 0o600)
                print('REPAIR_TRACE:' + json.dumps({'case': 'post_link_native', 'prior_keychain': prior_keychain,
                                                   'traces': traces, 'reads': read.call_count,
                                                   'prompts': prompt.call_count, 'result': result,
                                                   'audit_detail': write.call_args.kwargs['detail']}))
                self.assertEqual(traces[-1]['state'], ['native_auth_required'])
                self.assertEqual(traces[-1]['events'], ['fill', 'submit'])
                self.assertEqual(traces[-1]['opens'], 2, 'must recheck a fresh page after submit')
                self.assertEqual(traces[-1]['closes'], 2)
                self.assertEqual(result['via'], 'link')
                self.assertEqual(result['browser_credentials'], {'request_id': 'synthetic-link-request'})
                self.assertEqual((result['status'], result['reason']),
                                 ('unavailable', 'native_input_unsupported'))
                self.assertFalse(result['success'])
                self.assertEqual(read.call_count, int(prior_keychain))
                self.assertEqual(prompt.call_count, 1, 'no new OS-password collection')
                self.assertEqual(write.call_count, 1)
                self.assertEqual(write.call_args.kwargs['request_id'], 'synthetic-link-request')
                self.assertEqual(write.call_args.kwargs['detail'], {
                    'target': 'aside', 'vault': chosen.id, 'via': 'link',
                    'result': 'unavailable', 'reason': 'native_input_unsupported'})
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]['event'], 'vault_unlock')
                self.assertEqual(records[0]['request_id'], 'synthetic-link-request')
                self.assertEqual(records[0]['detail'], write.call_args.kwargs['detail'])
                self.assertNotIn('synthetic-master-canary', json.dumps(records))
                self.assertNotIn('fixture@example.invalid', json.dumps(records))
                self.assertNotIn('synthetic-master-canary', json.dumps(result) + repr(write.call_args))
                self.assertNotIn('fixture@example.invalid', json.dumps(result) + repr(write.call_args))


if __name__ == '__main__':
    unittest.main()
