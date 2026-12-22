"""Cloudflare Workers AI adapter; credentials and provider bodies stay private."""
import json
import re
import stat
import time
from pathlib import Path

import requests

from stepik_solver.domain.model_routing import ProviderQuotaError
from stepik_solver.integrations.llm.chat import PROMPT_VERSION, chat_reply, chat_request
from stepik_solver.shared.serialization import digest

MODEL = '@cf/openai/gpt-oss-120b'
DEFAULT_CONFIG = Path.home() / '.config/stepik-daily-bot/cloudflare.json'


class CloudflareModel:
    def __init__(self, model=MODEL, *, config_file=DEFAULT_CONFIG, base_url=None,
                 max_tokens=4096, timeout=180, proxy_url=None, session=None):
        path = Path(config_file)
        if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ValueError('cloudflare_configuration_must_be_private')
        try:
            config = json.loads(path.read_text())
            account, token = config['account_id'], config['api_token']
            if not isinstance(account, str) or not re.fullmatch('[a-fA-F0-9]{32}', account):
                raise ValueError()
            if not isinstance(token, str) or not 20 <= len(token) <= 2048 or any(c.isspace() for c in token):
                raise ValueError()
        except (OSError, ValueError, KeyError, TypeError):
            raise ValueError('cloudflare_configuration_invalid') from None
        self.base = 'https://api.cloudflare.com/client/v4/accounts/' + account + '/ai'
        if model != MODEL or (base_url and base_url.rstrip('/') != self.base + '/v1'):
            raise ValueError('explicit_supported_cloudflare_endpoint_required')
        if not 128 <= max_tokens <= 8192:
            raise ValueError('invalid_cloudflare_output_limit')
        if proxy_url and not re.fullmatch(r'(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}', proxy_url):
            raise ValueError('cloudflare_proxy_must_be_explicit_loopback')
        self.model, self.max_tokens, self.timeout = model, max_tokens, timeout
        self._token = token
        self.proxies = {'https': proxy_url} if proxy_url else {}
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.metrics = {}

    def request(self, method, path, **kwargs):
        if (method, path) not in {('GET', '/models/search'), ('POST', '/v1/chat/completions')}:
            raise ValueError('cloudflare_operation_not_allowed')
        try:
            response = self.session.request(method, self.base + path,
                headers={'Authorization': 'Bearer ' + self._token}, proxies=self.proxies,
                timeout=(10, self.timeout), allow_redirects=False, **kwargs)
        except requests.RequestException:
            raise ValueError('cloudflare_transport_failed') from None
        try:
            # Never replay a generation request on a timeout or 429: it can spend quota twice.
            if response.status_code == 429:
                try:
                    error = response.json()
                    daily = any(isinstance(row, dict) and row.get('code') == 3036
                                for row in error.get('errors', []))
                except (ValueError, AttributeError, TypeError):
                    daily = False
                raise ProviderQuotaError('cloudflare', 'cloudflare_http_429',
                                         retry_after=response.headers.get('retry-after', 60), daily=daily)
            if response.status_code != 200:
                raise ValueError('cloudflare_http_' + str(response.status_code))
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError('cloudflare_invalid_response')
            return data
        except (requests.RequestException, json.JSONDecodeError):
            raise ValueError('cloudflare_invalid_response') from None
        finally:
            response.close()

    def preflight(self):
        data = self.request('GET', '/models/search', params={'search': 'gpt-oss-120b'})
        rows = data.get('result')
        if data.get('success') is not True or not isinstance(rows, list):
            raise ValueError('cloudflare_invalid_catalog')
        entry = next((row for row in rows if isinstance(row, dict) and row.get('name') == self.model), None)
        if entry is None:
            raise ValueError('cloudflare_model_not_available')
        identity = {'provider': 'cloudflare', 'endpoint': self.base + '/v1', 'name': self.model,
                    'catalog_id': entry.get('id'), 'max_tokens': self.max_tokens,
                    'reasoning_effort': 'medium', 'prompt_version': PROMPT_VERSION}
        identity['digest'] = digest(identity)
        identity['weights_identity'] = 'provider_model_metadata_only'
        return identity

    def solve(self, step, attempt, feedback=None):
        self.metrics = {}
        payload = chat_request(self.model, step, attempt, self.max_tokens,
                               feedback=feedback, provider='cloudflare')
        payload['max_tokens'] = payload.pop('max_completion_tokens')
        payload.pop('include_reasoning')
        started = time.monotonic()
        result = self.request('POST', '/v1/chat/completions', json=payload)
        usage = result.get('usage')
        self.metrics = {'provider': 'cloudflare', 'wall_seconds': round(time.monotonic()-started, 3),
                        'usage': {k: v for k, v in (usage.items() if isinstance(usage, dict) else [])
                                  if k in {'prompt_tokens', 'completion_tokens', 'total_tokens'} and type(v) is int}}
        return chat_reply(result, step, attempt, provider='cloudflare')
