"""Healthchecks Pinging API. A 200 response alone does not confirm a ping."""
import re

import requests

from stepik_solver.monitoring.configuration import validate_url
from stepik_solver.monitoring.ports import PingError


class Healthchecks:
    def __init__(self, proxy_url=None, session=None):
        if proxy_url and not re.fullmatch(r"(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}", proxy_url):
            raise PingError("monitor_proxy_invalid")
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.proxy = {"https": proxy_url} if proxy_url else {}

    def ping(self, url, *, failure=False):
        validate_url(url)
        try:
            response = self.session.post(url + ("/fail" if failure else ""), data=b"",
                timeout=(5, 10), proxies=self.proxy, allow_redirects=False)
        except requests.RequestException:
            # Requests exceptions contain the entire secret ping URL.
            raise PingError("monitor_transport_failed") from None
        try:
            if response.status_code != 200 or response.content.strip() != b"OK":
                # Healthchecks can return HTTP 200 for unknown/rate-limited checks.
                raise PingError("monitor_ping_not_acknowledged")
        finally:
            response.close()
