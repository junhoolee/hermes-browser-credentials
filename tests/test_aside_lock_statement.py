"""Execute generated Aside JS with an offline mock DOM in Node, never a browser.

Korean-screen regression: verified extension/authentication route + one visible
password form, but none of the English words the old detector relied on.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from browser_credentials import aside

NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='node is not installed')
SCREEN = Path(__file__).parent / 'helpers' / 'lock_screen.mjs'
AUTH = aside.POPUP_URL + '#/popup/authentication'
VAULT = aside.POPUP_URL + '#/popup/vault'


def run_screen(tmp_path, fixture, *, op='state'):
    statement = tmp_path / 'statement.js'
    statement.write_text(aside.build_statement(op, value='offline-only-canary' if op == 'unlock' else None))
    data = tmp_path / 'screen.json'
    data.write_text(json.dumps(fixture))
    proc = subprocess.run([NODE, str(SCREEN), str(statement), str(data)],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    marks = aside._marks('\n'.join(result['marks']))
    assert 'ERR' not in marks, result['marks']
    return marks, result


def test_korean_password_screen_is_locked(tmp_path):
    marks, result = run_screen(tmp_path, {'href': AUTH})
    assert marks['STATE'] == ['locked']
    assert 'fill' not in result['events']
    assert result['closes'] == 1


@pytest.mark.parametrize('tree', ['- heading "금고에 항목이 없습니다"', '- textbox "Search items"'])
def test_empty_guarded_vault_is_unlocked_without_search_text(tmp_path, tree):
    marks, result = run_screen(tmp_path, {
        'href': VAULT, 'passwords': 0, 'searchControls': 1, 'tree': tree,
    })
    assert marks['STATE'] == ['unlocked']
    assert VAULT in result['navigated']  # exercise the protected route, not just the popup default


@pytest.mark.parametrize('case', [
    {'href': 'https://example.invalid/popup.html#/popup/authentication'},
    {'href': AUTH.replace('clcdgiameigmljcbkkcbjiljinmfkncl', 'a' * 32)},
    {'href': AUTH.replace('/popup.html', '/popup.html.evil')},
    {'href': AUTH.replace('/popup.html', '/popup.html?x=1')},
    {'href': AUTH + '/other'},
    {'href': aside.POPUP_URL + '#/popup/setup-required'},
    {'href': aside.POPUP_URL + '#/popup/vault/item'},
    {'href': aside.POPUP_URL},
    {'href': AUTH, 'passwords': 0},
    {'href': AUTH, 'passwords': 2},
    {'href': AUTH, 'hiddenPassword': True},
    {'href': AUTH, 'hiddenForm': True},
    {'href': AUTH, 'noForm': True},
    {'href': AUTH, 'disabled': True},
    {'href': AUTH, 'readOnly': True},
    {'href': AUTH, 'inert': True},
    {'href': AUTH, 'autocomplete': 'new-password'},
    {'href': AUTH, 'blocker': True},
    {'href': AUTH, 'readyState': 'loading'},
    {'href': VAULT, 'passwords': 1},
    {'href': VAULT, 'hiddenPassword': True},
    {'href': VAULT, 'passwords': 0, 'empty': True},
    {'href': VAULT, 'passwords': 0, 'blocker': True},
])
def test_unsafe_or_conflicting_screen_never_types(tmp_path, case):
    # English-looking text must not override an invalid route/form.
    marks, result = run_screen(tmp_path, dict(case, tree='Unlock password Search items'), op='unlock')
    assert marks['STATE'] == ['unknown']
    assert 'fill' not in result['events']
    assert 'submit' not in result['events']


@pytest.mark.parametrize('tree', ['Unlock password', 'Enter account password', '계정 비밀번호', ''])
def test_password_authentication_is_language_independent(tmp_path, tree):
    marks, _ = run_screen(tmp_path, {'href': AUTH, 'tree': tree})
    assert marks['STATE'] == ['locked']


def test_loading_auth_form_is_polled_until_it_settles(tmp_path):
    marks, result = run_screen(tmp_path, {'timeline': [
        {'at': 0, 'href': AUTH, 'passwords': 0, 'readyState': 'loading'},
        {'at': 2200, 'href': AUTH},
    ]})
    assert marks['STATE'] == ['locked']
    assert result['evaluations'] >= 3
    assert 2600 <= result['elapsed'] <= 5800


def test_delayed_guard_without_rendered_vault_is_not_unlocked(tmp_path):
    # A nonempty React root can outlast three observations at 1800/2000/2200 ms.
    marks, result = run_screen(tmp_path, {'timeline': [
        {'at': 0, 'href': VAULT, 'passwords': 0, 'searchControls': 0},
        {'at': 2400, 'href': AUTH},
    ]})
    assert marks['STATE'] == ['locked']
    assert result['elapsed'] >= 2800


def test_vault_loading_shell_never_completes_is_unknown_without_typing(tmp_path):
    marks, result = run_screen(tmp_path, {
        'href': VAULT, 'passwords': 0, 'searchControls': 0,
    }, op='unlock')
    assert marks['STATE'] == ['unknown']
    assert 'fill' not in result['events']
    assert 'submit' not in result['events']
    assert result['evaluations'] <= 21
    assert result['elapsed'] <= 5800


@pytest.mark.parametrize('control', [
    {'searchControls': 0},
    {'searchControls': 2},
    {'hiddenSearch': True},
    {'hiddenSearchGroup': True},
    {'disabledSearch': True},
    {'readOnlySearch': True},
    {'searchType': 'email'},
    {'missingSearchLabel': True},
])
def test_missing_or_unusable_vault_search_is_unknown_without_typing(tmp_path, control):
    fixture = {'href': VAULT, 'passwords': 0, 'searchControls': 1,
               'tree': 'Unlock password Search items', **control}
    marks, result = run_screen(tmp_path, fixture, op='unlock')
    assert marks['STATE'] == ['unknown']
    assert 'fill' not in result['events']
    assert 'submit' not in result['events']
    assert result['evaluations'] <= 21
    assert result['elapsed'] <= 5800


def test_persistent_loading_has_bounded_unknown_result(tmp_path):
    marks, result = run_screen(tmp_path, {'href': AUTH, 'passwords': 0, 'readyState': 'loading'})
    assert marks['STATE'] == ['unknown']
    assert 3 <= result['evaluations'] <= 21
    assert result['elapsed'] <= 5800


def test_route_that_never_settles_is_unknown(tmp_path):
    marks, result = run_screen(tmp_path, {'timeline': [
        {'at': at, 'href': AUTH if at % 400 == 0 else VAULT,
         'passwords': 1 if at % 400 == 0 else 0}
        for at in range(0, 6200, 200)
    ]})
    assert marks['STATE'] == ['unknown']
    assert result['elapsed'] <= 5800


def test_dom_evaluation_error_is_unknown_without_typing(tmp_path):
    marks, result = run_screen(tmp_path, {'href': AUTH, 'evaluateError': True}, op='unlock')
    assert marks['STATE'] == ['unknown']
    assert 'fill' not in result['events']


@pytest.mark.parametrize('after, expected', [
    ({'href': AUTH}, 'locked'),
    ({'href': VAULT, 'passwords': 0, 'searchControls': 1}, 'unlocked'),
    ({'href': AUTH, 'passwords': 0}, 'unknown'),
    ({'href': AUTH, 'blocker': True}, 'unknown'),
    ({'href': aside.POPUP_URL + '#/popup/setup-required'}, 'unknown'),
    ({'href': 'https://example.invalid/popup.html#/popup/vault', 'passwords': 0}, 'unknown'),
    ({'href': AUTH, 'evaluateError': True}, 'unknown'),
    ({'timeline': [
        {'at': 0, 'href': AUTH, 'readyState': 'loading', 'passwords': 0},
        {'at': 10100, 'href': VAULT, 'passwords': 0, 'searchControls': 1},
    ]}, 'unlocked'),
])
def test_offline_submit_is_verified_on_a_fresh_guarded_page(tmp_path, after, expected):
    marks, result = run_screen(tmp_path, {'before': {'href': AUTH}, 'after': after}, op='unlock')
    assert marks['STATE'] == [expected]
    assert result['events'].count('fill') == 1
    assert result['events'].count('submit') == 1
    assert result['events'].index('autocomplete_off') < result['events'].index('fill')
    assert result['opens'] == result['closes'] == 2
    assert result['navigated'].count(VAULT) == 2


def test_changed_document_before_fill_stops_without_typing(tmp_path):
    marks, result = run_screen(tmp_path, {
        'before': {'href': AUTH},
        'afterAutocomplete': {'href': 'https://example.invalid/popup.html#/popup/authentication'},
    }, op='unlock')
    assert marks['STATE'] == ['unknown']
    assert 'fill' not in result['events']
    assert 'submit' not in result['events']
