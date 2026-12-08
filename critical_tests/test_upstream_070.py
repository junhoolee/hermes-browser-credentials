"""Bounded 0.7 store-policy/attempt regression through the existing ASGI app.

Synthetic saved-login storage only. No real vault, login, profile snapshots or OS.
"""
from contextlib import closing
import json

import pytest
from starlette.testclient import TestClient
from native_adapter_tests.test_native_delivery import REQUESTER
from integration_tests.test_joined_contract import encrypt
from browser_credentials import store_policy
from browser_credentials.server import ServerContext, create_app
from browser_credentials.spec import RequestSpec, build_store_rows


@pytest.mark.parametrize('word,terminal',[('busy',False),('vault_locked',True)])
def test_saved_login_attempt_contract_is_preserved(tmp_path,word,terminal):
    vault='1234abcd'
    (tmp_path/'profiles/owner1').mkdir(parents=True)
    store_calls=[]
    spec=RequestSpec(kind='login',purpose='PUBLIC compatibility',label='PUBLIC saved login',requester=REQUESTER,
        target_profile='owner1',profile_editable=False,hermes_root=str(tmp_path),origin='https://public.invalid',
        enabled_stores=['aside_vault'],stores=build_store_rows('login',None,aside=True,enabled=['aside_vault']),
        aside=dict(choices=[dict(id=vault,profiles=['PUBLIC'],account='owner@example.invalid',sync=False,count=0)],selected=vault))
    events=[];attempts=[]
    def store(home,request):
        store_calls.append(request['phase'])
        pre={'aside_vault':dict(available=True,reason=None,exists=False)}
        if request['phase']=='preflight':return dict(preflight=pre)
        return dict(preflight=pre,stores={'aside_vault':dict(saved=False,replaced=False,error=word,vault=vault,profiles=['PUBLIC'])},
                    done=dict(ok=False),timed_out=False)
    ctx=ServerContext(spec,token='public-compatibility',request_id='PUBLIC',static_dir=tmp_path,
        public_host='public.invalid',port=45678,profiles=['owner1'],store=store,masked_check=lambda:None,
        on_attempt=attempts.append,on_terminal=lambda *args:events.append(args))
    ctx.run_create_preflight()
    try:
        with closing(TestClient(create_app(ctx))) as http:
            opened=http.post(ctx.prefix+'api/open',json={}).json()
            plain=dict(kind='login',target_profile='owner1',identifier_type='username',identifier='PUBLIC',
                password='PUBLIC-NONSECRET-COMPAT',otp_secret='',stores=['aside_vault'],aside_vault=vault)
            response=http.post(ctx.prefix+'api/submit',json=encrypt(opened,plain))
            assert response.status_code==422, response.text
            assert store_calls == ['preflight','save']
            assert response.json()['error_code']==('store_failed' if terminal else 'storage_failed')
            assert ctx.lc.is_terminal is terminal
            assert len(events)==(1 if terminal else 0)
            assert len(attempts)==(0 if terminal else 1)
            if not terminal:
                assert attempts[0]['event']=='attempt_failed' and attempts[0]['retryable'] is True
            else:
                assert events[0][1]['attempts'][0]['error_code']=='store_failed'
            assert 'PUBLIC-NONSECRET-COMPAT' not in response.text+repr(events)+repr(attempts)
    finally:
        ctx.abort('cancelled','fixture_cleanup')


@pytest.mark.parametrize('raw,state,allowed',[(None,'unset',True),(['aside_vault'],'ok',True),(['hermes_vault'],'ok',False),([],'error',False),('bad','error',False)])
def test_070_policy_still_distinguishes_unset_denied_and_malformed(raw,state,allowed):
    policy=store_policy.read_policy(raw)
    assert policy.state==state and store_policy.allows(policy,'aside_vault') is allowed
