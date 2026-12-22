"""Cloudflare contracts use synthetic data; no real token, network or task answers."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from stepik_solver.application.solving import run
from stepik_solver.integrations.llm.cloudflare import MODEL, CloudflareModel
from stepik_solver.integrations.llm.factory import configured_model
from tests.support.fixtures import NOW, FakeApi
from tests.unit.test_groq import Response, completion


class Transport:
    def __init__(self, replies):
        self.replies, self.calls = iter(replies), []
    def request(self, method, url, **kwargs):
        self.calls.append((method,url,kwargs))
        if not url.startswith('https://api.cloudflare.com/client/v4/accounts/'+'0'*32+'/ai/'):
            raise AssertionError('unsafe_transport')
        return next(self.replies)


def catalog():
    return Response({'success':True,'result':[{'id':'synthetic-model-id','name':MODEL}]})


class CloudflareTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.config=self.root/'cloudflare.json'
        self.config.write_text(json.dumps({'account_id':'0'*32,'api_token':'cfut_'+'SYNTHETIC_'*8}))
        self.config.chmod(0o600)
        self.step={'block':{'name':'choice','text':'Synthetic question'}}
        self.attempt={'dataset':{'options':['A','B'],'is_multiple_choice':False}}
    def model(self, replies, **kw):
        self.transport=Transport(replies)
        return CloudflareModel(config_file=self.config,session=self.transport,**kw)
    def test_preflight_is_get_only_and_identity_contains_no_token(self):
        model=self.model([catalog(),catalog()])
        a,b=model.preflight(),model.preflight()
        self.assertEqual(a['digest'],b['digest'])
        self.assertEqual(a['provider'],'cloudflare')
        self.assertNotIn('SYNTHETIC',json.dumps(a))
        self.assertTrue(all(call[0]=='GET' for call in self.transport.calls))
    def test_generation_preserves_strict_schema_and_private_reasoning(self):
        model=self.model([completion()],proxy_url='socks5h://127.0.0.1:10808')
        self.assertEqual(model.solve(self.step,self.attempt),{'choices':[True,False]})
        _,_,kw=self.transport.calls[0]
        self.assertFalse(kw['allow_redirects']);self.assertFalse(model.session.trust_env)
        self.assertTrue(kw['json']['response_format']['json_schema']['strict'])
        self.assertEqual(kw['json']['max_tokens'],4096)
        self.assertEqual(kw['json']['reasoning_effort'],'medium')
        self.assertNotIn('PRIVATE_REASONING',json.dumps(model.metrics))
    def test_429_or_transport_error_is_redacted_and_never_replayed(self):
        for status in [401,403,429,500]:
            model=self.model([Response({'private':'SYNTHETIC_SECRET'},status)])
            with self.assertRaisesRegex(ValueError,'cloudflare_http_'+str(status)):
                model.solve(self.step,self.attempt)
            self.assertEqual(len(self.transport.calls),1)
        model=self.model([])
        with patch.object(model.session,'request',side_effect=requests.Timeout('SYNTHETIC_SECRET')):
            with self.assertRaisesRegex(ValueError,'^cloudflare_transport_failed$'):
                model.solve(self.step,self.attempt)
    def test_invalid_or_truncated_answers_are_rejected(self):
        for response,code in [(completion({'skip':True,'choices':[]}), 'model_abstained'),
                              (completion({'skip':False,'choices':[True]}),'invalid_choices'),
                              (completion(finish='length'),'cloudflare_output_truncated')]:
            with self.subTest(code=code),self.assertRaisesRegex(ValueError,code):
                self.model([response]).solve(self.step,self.attempt)
    def test_permissions_account_and_endpoint_validation(self):
        self.config.chmod(0o644)
        with self.assertRaisesRegex(ValueError,'must_be_private'):self.model([])
        self.config.chmod(0o600)
        with self.assertRaisesRegex(ValueError,'supported_cloudflare_endpoint'):
            self.model([],base_url='https://evil.example/v1')
        with self.assertRaisesRegex(ValueError,'explicit_loopback'):
            self.model([],proxy_url='http://evil.example:8080')
        with self.assertRaisesRegex(ValueError,'operation_not_allowed'):
            self.model([]).request('GET','/other')
    def test_factory_selects_cloudflare_explicitly(self):
        with patch.dict(os.environ,{'LLM_PROVIDER':'cloudflare','LLM_MODEL':MODEL,
                        'LLM_API_KEY_FILE':str(self.config)},clear=True):
            self.assertIsInstance(configured_model(),CloudflareModel)
    def test_provider_failure_stops_worker_without_any_stepik_submission(self):
        api=FakeApi(['correct']*3);model=self.model([catalog(),Response({},429)])
        with patch('stepik_solver.application.solving.utcnow',return_value=NOW),patch('sys.stdout',new_callable=io.StringIO):
            run(api,model,self.root/'progress.json',dry_run=False,expected_user=42,check_model=True)
        self.assertEqual(api.created,[1]);self.assertEqual(api.sent,[])
        self.assertEqual(json.loads((self.root/'reports/latest.json').read_text())['stop_reason'],'model_access_or_rate_limit')
    def test_unauthorized_preflight_precedes_creating_attempts(self):
        api=FakeApi();model=self.model([Response({},403)])
        with patch('stepik_solver.application.solving.utcnow',return_value=NOW),patch('sys.stdout',new_callable=io.StringIO):
            with self.assertRaisesRegex(ValueError,'cloudflare_http_403'):
                run(api,model,self.root/'progress.json',dry_run=False,expected_user=42,canary=True,check_model=True)
        self.assertEqual(api.created,[]);self.assertEqual(api.sent,[])
