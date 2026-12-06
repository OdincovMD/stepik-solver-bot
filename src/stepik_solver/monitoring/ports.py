"""The external monitor only receives empty liveness/success/failure pulses."""
from typing import Protocol


class PingError(ValueError):
    pass


class PingSender(Protocol):
    def ping(self, url: str, *, failure: bool = False) -> None: ...
