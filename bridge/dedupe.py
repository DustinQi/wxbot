from __future__ import annotations

from collections import deque
from collections.abc import Sequence

from bridge.layout import (
    mentions_bot,
    normalize_text,
    sender_is_bot,
)
from bridge.models import ParsedMessage

MessageKey = tuple[str, str, str]


def key_of(
    message: ParsedMessage,
    mention_names: Sequence[str] = (),
) -> MessageKey:
    """Return a frame-to-frame identity for a parsed message.

    A quote that targets the bot is part of the key when the text itself
    does not mention the bot. OCR may expose a quote a frame or more after
    the message text, and that later discovery must re-deliver the message
    so the quote can trigger a reply. Quotes of other members stay out of
    the key so their late OCR does not duplicate ordinary messages. When
    the text already mentions the bot, a quote must not cause a second
    reply.
    """
    text_mentions_bot = bool(mention_names) and mentions_bot(
        message.text, mention_names[0], mention_names[1:]
    )
    quote_key = ""
    if (
        message.quote is not None
        and mention_names
        and not text_mentions_bot
        and sender_is_bot(
            message.quote.sender,
            mention_names[0],
            mention_names[1:],
        )
    ):
        quote_key = "quote"
    return (normalize_text(message.text), message.direction, quote_key)


class MessageTracker:
    def __init__(
        self,
        seen_limit: int = 50,
        mention_names: Sequence[str] = (),
    ) -> None:
        if seen_limit <= 0:
            raise ValueError("seen_limit must be positive")
        self._mention_names = tuple(
            name for name in mention_names if name.strip()
        )
        self._seen: deque[MessageKey] = deque(maxlen=seen_limit)
        self._previous: list[ParsedMessage] = []
        self._initialized = False

    @property
    def initialized(self) -> bool:
        return self._initialized

    def baseline(self, messages: Sequence[ParsedMessage]) -> None:
        self._previous = list(messages)
        self._seen.clear()
        for message in self._previous:
            self._seen.append(key_of(message, self._mention_names))
        self._initialized = True

    def is_seen(self, message: ParsedMessage) -> bool:
        if not self._initialized:
            return False
        return key_of(message, self._mention_names) in self._seen

    def remember_seen(self, message: ParsedMessage) -> None:
        """Record a message variant without changing the frame snapshot."""
        self._seen.append(key_of(message, self._mention_names))

    @staticmethod
    def _overlap(
        previous_keys: Sequence[MessageKey],
        current_keys: Sequence[MessageKey],
    ) -> int:
        max_k = min(len(previous_keys), len(current_keys))
        for k in range(max_k, 0, -1):
            if previous_keys[-k:] == current_keys[:k]:
                return k
        return 0

    def observe(
        self, messages: Sequence[ParsedMessage]
    ) -> list[ParsedMessage]:
        current = list(messages)
        if not self._initialized:
            self.baseline(current)
            return []

        previous_keys = [
            key_of(message, self._mention_names)
            for message in self._previous
        ]
        current_keys = [
            key_of(message, self._mention_names) for message in current
        ]
        overlap = self._overlap(previous_keys, current_keys)

        if overlap:
            new = current[overlap:]
        else:
            new = [
                message
                for message in current
                if key_of(message, self._mention_names) not in self._seen
            ]

        new = [message for message in new if message.direction != "out"]

        self._previous = current
        for message in current:
            self._seen.append(key_of(message, self._mention_names))
        return new
