"""The external monitor only receives liveness or confirmed-success pulses."""
from typing import Protocol


class PingError(ValueError):
    pass


class PingSender(Protocol):
    def ping(self, url: str) -> None: ...
