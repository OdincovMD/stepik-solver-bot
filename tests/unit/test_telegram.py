"""Telegram wire/privacy and pairing contracts with synthetic transports."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from stepik_solver.cli import telegram as configure_telegram
from stepik_solver.cli.telegram import paired_chat
from stepik_solver.integrations.telegram import DeliveryError, Telegram
from stepik_solver.notifications.configuration import load_settings


class Response:
    def __init__(self, data, status=200): self.data, self.status_code, self.closed = data, status, False
    def json(self): return self.data
    def close(self): self.closed = True


class Session:
    def __init__(self, responses): self.responses = iter(responses); self.calls = []
    def post(self, url, **kwargs):
        self.calls.append((url, kwargs)); response = next(self.responses)
        if isinstance(response, Exception): raise response
        return response


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'telegram.key'
        self.token = str(123456) + ':' + 'OFFLINE_' * 6
        self.path.write_text(self.token); self.path.chmod(0o600)

    def test_fixed_https_endpoint_proxy_and_confirmed_send_without_credentials_in_payload(self):
        session = Session([Response({'ok': True, 'result': {'message_id': 99, 'chat': {'id': 42}}})])
        client = Telegram(self.path, 'http://127.0.0.1:8080', session)
        self.assertEqual(client.send(42, 'summary'), 99)
        url, data = session.calls[0]
        self.assertTrue(url.startswith('https://api.telegram.org/bot'))
        self.assertFalse(session.trust_env)
        self.assertFalse(data['allow_redirects'])
        self.assertEqual(data['proxies'], {'https': 'http://127.0.0.1:8080'})
        self.assertNotIn(self.token, json.dumps(data))
        self.assertNotIn('parse_mode', data['json'])

    def test_explicit_socks_route_preserves_remote_dns_and_no_environment_proxy(self):
        session = Session([Response({'ok': True, 'result': {'id': 123456}})])
        api = Telegram(self.path, 'socks5h://127.0.0.1:11808', session)
        api.call('getMe')
        self.assertEqual(session.calls[0][1]['proxies'], {'https': 'socks5h://127.0.0.1:11808'})
        self.assertFalse(session.trust_env)

    def test_token_url_never_appears_in_errors_and_bad_permissions_block_network(self):
        leak = 'https://api.telegram.org/bot' + self.token + '/sendMessage'
        session = Session([requests.ConnectionError(leak), Response({'ok': False, 'description': leak}, 403)])
        client = Telegram(self.path, session=session)
        for _ in range(2):
            with self.assertRaises(DeliveryError) as error: client.send(42, 'summary')
            self.assertNotIn(self.token, str(error.exception)); self.assertNotIn('https://', str(error.exception))
        self.path.chmod(0o644)
        with self.assertRaisesRegex(DeliveryError, 'private'): client.call('getMe')
        self.assertEqual(len(session.calls), 2)
        with self.assertRaisesRegex(DeliveryError, 'proxy'):
            Telegram(self.path, 'http://elsewhere.invalid:8080')

    def test_unconfirmed_or_malformed_send_is_not_acknowledged(self):
        for data in [{'ok': True, 'result': {'message_id': 99, 'chat': {'id': 77}}}, {'ok': False}, []]:
            with self.subTest(data=data):
                client = Telegram(self.path, session=Session([Response(data)]))
                with self.assertRaises(DeliveryError): client.send(42, 'summary')

    def test_pairing_uses_unique_nonce_and_only_private_owner_chat(self):
        good = {'message': {'text': '/start unique-code', 'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42}}}
        self.assertEqual(paired_chat([{'message': None}, good], 'unique-code'), 42)
        with self.assertRaisesRegex(ValueError, 'pairing'): paired_chat([good], 'different-code')
        bad = {'message': {**good['message'], 'chat': {'id': -42, 'type': 'group'}}}
        with self.assertRaisesRegex(ValueError, 'pairing'): paired_chat([bad], 'unique-code')

    def test_hidden_setup_persists_only_after_pairing_and_never_sends_messages(self):
        settings_path = self.root / 'config/telegram.json'; methods = []; token = self.token
        class Api:
            def __init__(self, path, proxy): self.path, self.proxy = path, proxy
            def call(self, method, data=None):
                methods.append(method)
                if method == 'getMe': return {'id': 123456, 'is_bot': True, 'username': 'SyntheticBot'}
                if method == 'getWebhookInfo': return {'url': ''}
                return [{'message': {'text': '/start pair-code', 'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42}}}]
        env = self.root / 'stepik_solver.integrations.stepik.env'; env.write_text('LLM_PROXY_URL=http://127.0.0.1:8080\n'); env.chmod(0o600)
        with patch('sys.argv', ['stepik_solver.cli.telegram.py', '--settings', str(settings_path), '--env-file', str(env), '--use-llm-proxy']), \
                patch('sys.stdin.isatty', return_value=True), patch('stepik_solver.cli.telegram.getpass.getpass', return_value=token), \
                patch('stepik_solver.cli.telegram.secrets.token_urlsafe', return_value='pair-code'), patch('builtins.input', return_value=''), \
                patch('stepik_solver.cli.telegram.Telegram', Api), patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(configure_telegram.main(), 0)
        settings = load_settings(settings_path)
        self.assertEqual(settings['chat_id'], 42)
        self.assertEqual(settings['proxy_url'], 'http://127.0.0.1:8080')
        self.assertEqual(settings_path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(token, settings_path.read_text())
        self.assertNotIn(token, output.getvalue())
        self.assertEqual(Path(settings['token_file']).stat().st_mode & 0o777, 0o600)
        self.assertNotIn('sendMessage', methods)

    def test_rate_limit_preserves_only_safe_delay_and_setup_requires_terminal(self):
        response = Response({'ok': False, 'parameters': {'retry_after': 900}, 'description': self.token}, 429)
        client = Telegram(self.path, session=Session([response]))
        with self.assertRaises(DeliveryError) as error: client.send(42, 'summary')
        self.assertEqual(error.exception.retry_after, 900)
        self.assertNotIn(self.token, str(error.exception))
        with patch('sys.argv', ['stepik_solver.cli.telegram.py', '--settings', str(self.root / 'absent.json')]), \
                patch('sys.stdin.isatty', return_value=False), patch('stepik_solver.cli.telegram.getpass.getpass') as prompt, \
                patch('sys.stdout', new_callable=io.StringIO):
            self.assertEqual(configure_telegram.main(), 1)
        prompt.assert_not_called()


if __name__ == '__main__': unittest.main()
