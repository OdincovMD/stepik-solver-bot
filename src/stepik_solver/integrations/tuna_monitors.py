"""Anonymous Tuna Heartbeat endpoint, without access to tunnel/API credentials."""
import re

import requests

from stepik_solver.monitoring.configuration import validate_url
from stepik_solver.monitoring.ports import PingError


class TunaMonitors:
    def __init__(self, proxy_url=None, session=None):
        if proxy_url and not re.fullmatch(r"(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}", proxy_url):
            raise PingError("monitor_proxy_invalid")
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.proxy = {"https": proxy_url} if proxy_url else {}

    def ping(self, url, *, failure=False):
        validate_url(url, "tuna")
        if failure:
            raise PingError("tuna_heartbeat_failure_is_missing_signal")
        try:
            response = self.session.get(url, params={"state": "ping"}, proxies=self.proxy,
                timeout=(5, 10), allow_redirects=False)
        except requests.RequestException:
            raise PingError("monitor_transport_failed") from None
        try:
            # Do not accept an error page or an arbitrary JSON envelope as a ping ACK.
            body = response.content.strip()
            if response.status_code not in {200, 201, 204} or body not in {b"", b"OK", b"ok"}:
                raise PingError("tuna_ping_not_acknowledged")
        finally:
            response.close()
