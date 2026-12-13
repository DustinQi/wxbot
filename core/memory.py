from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable


class GroupMemory:
    def __init__(
        self,
        max_rounds: int,
        expire_minutes: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_rounds <= 0:
            raise ValueError("max_rounds must be positive")
        if expire_minutes <= 0:
            raise ValueError("expire_minutes must be positive")
        self._maxlen = 2 * max_rounds
        self._expire_seconds = expire_minutes * 60
        self._clock = clock
        self._history: dict[str, deque[dict[str, str]]] = defaultdict(
            lambda: deque(maxlen=self._maxlen)
        )
        self._last_active: dict[str, float] = {}

    def clear_if_expired(self, group: str) -> bool:
        last = self._last_active.get(group)
        if last is None:
            return False
        if self._clock() - last > self._expire_seconds:
            self._history.pop(group, None)
            self._last_active.pop(group, None)
            return True
        return False

    def append_user(self, group: str, sender: str, text: str) -> None:
        self.clear_if_expired(group)
        self._history[group].append(
            {"role": "user", "content": f"[{sender}] {text}"}
        )
        self._last_active[group] = self._clock()

    def append_assistant(self, group: str, text: str) -> None:
        self.clear_if_expired(group)
        self._history[group].append({"role": "assistant", "content": text})
        self._last_active[group] = self._clock()

    def get_messages(self, group: str) -> list[dict[str, str]]:
        self.clear_if_expired(group)
        return [dict(message) for message in self._history.get(group, ())]
