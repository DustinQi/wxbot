from __future__ import annotations

from collections import deque
from collections.abc import Sequence

from bridge.layout import normalize_text
from bridge.models import ParsedMessage

MessageKey = tuple[str, str]


def key_of(message: ParsedMessage) -> MessageKey:
    return (normalize_text(message.text), message.direction)


class MessageTracker:
    def __init__(self, seen_limit: int = 50) -> None:
        if seen_limit <= 0:
            raise ValueError("seen_limit must be positive")
        self._seen: deque[MessageKey] = deque(maxlen=seen_limit)
        self._previous: list[ParsedMessage] = []
        self._initialized = False

    def baseline(self, messages: Sequence[ParsedMessage]) -> None:
        self._previous = list(messages)
        self._seen.clear()
        for message in self._previous:
            self._seen.append(key_of(message))
        self._initialized = True

    def is_seen(self, message: ParsedMessage) -> bool:
        if not self._initialized:
            return False
        return key_of(message) in self._seen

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

        previous_keys = [key_of(message) for message in self._previous]
        current_keys = [key_of(message) for message in current]
        overlap = self._overlap(previous_keys, current_keys)

        if overlap:
            new = current[overlap:]
        else:
            new = [
                message
                for message in current
                if key_of(message) not in self._seen
            ]

        new = [message for message in new if message.direction != "out"]

        self._previous = current
        for message in current:
            self._seen.append(key_of(message))
        return new
