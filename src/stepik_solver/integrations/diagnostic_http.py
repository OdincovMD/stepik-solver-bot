"""Short per-request timeouts for diagnostic HTTP, without global environment proxies."""
import requests


class DiagnosticSession(requests.Session):
    def __init__(self):
        super().__init__()
        self.trust_env = False

    def request(self, method, url, **kwargs):
        kwargs["timeout"] = (5, 10)
        return super().request(method, url, **kwargs)
