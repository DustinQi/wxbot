from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class Message:
    group: str
    sender: str
    text: str
    is_at_me: bool = False
    msg_ref: Any = None


@runtime_checkable
class Transport(Protocol):
    @property
    def active_group(self) -> str | None:
        ...

    def poll(self) -> list[Message] | None:
        ...

    def send_text(self, group: str, text: str) -> bool:
        ...

    def send_quote(
        self, group: str, msg_ref: Any, text: str
    ) -> bool:
        ...
