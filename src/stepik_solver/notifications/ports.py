"""Delivery contract shared by the use case and infrastructure adapters."""
from typing import Protocol


class DeliveryError(ValueError):
    def __init__(self, code, *, retry_after=0):
        super().__init__(code)
        self.retry_after = retry_after


class MessageSender(Protocol):
    def send(self, chat_id: int, text: str) -> int: ...
