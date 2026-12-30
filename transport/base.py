from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class QuotedMessage:
    sender: str
    text: str = ""
    image_data_url: str | None = None
    kind: Literal["text", "image", "unknown"] = "text"


@dataclass(frozen=True)
class Message:
    group: str
    sender: str
    text: str
    is_at_me: bool = False
    msg_ref: Any = None
    quote: QuotedMessage | None = None


@runtime_checkable
class Transport(Protocol):
    @property
    def active_group(self) -> str | None:
        ...

    def poll(
        self, *, allow_refresh: bool = True
    ) -> list[Message] | None:
        ...

    def send_text(self, group: str, text: str) -> bool:
        ...

    def send_quote(
        self, group: str, msg_ref: Any, text: str
    ) -> bool:
        ...

    def send_voice(self, group: str, audio_path: str) -> bool:
        ...

    def send_image(self, group: str, image_path: str) -> bool:
        ...
