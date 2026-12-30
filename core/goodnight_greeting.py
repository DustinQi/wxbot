from __future__ import annotations

import json
import logging
import os
import random
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Any, Callable

from bridge.layout import is_mentionable_sender
from core.morning_greeting import AUTHOR_NAME, GreetingBook
from transport.base import Message

GOODNIGHT_START = time(23, 30)
GOODNIGHT_END = time(0, 0)


@dataclass(frozen=True)
class GoodnightGreeting:
    group: str
    day: str
    sender: str
    recipient: str
    quote: str
    text: str


class GoodnightGreetingGate:
    """Send at most one goodnight greeting per group per local day.

    The gate only observes live messages passed to ``consider``. It never
    reads chat logs to backfill a greeting after startup.
    """

    def __init__(
        self,
        *,
        book: GreetingBook,
        profile_store: Any,
        state_path: str | Path,
        logger: logging.Logger,
        clock: Callable[[], datetime] = datetime.now,
        rng: Any | None = None,
    ) -> None:
        self._book = book
        self._profiles = profile_store
        self._state_path = Path(state_path)
        self._logger = logger
        self._clock = clock
        self._rng = rng or random.Random()
        self._state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        try:
            data = json.loads(
                self._state_path.read_text(encoding="utf-8")
            )
            groups = data.get("groups") if isinstance(data, dict) else None
            if isinstance(groups, dict):
                return {
                    "version": 1,
                    "groups": {
                        str(group): entry
                        for group, entry in groups.items()
                        if isinstance(entry, dict)
                    },
                }
        except FileNotFoundError:
            pass
        except Exception as exc:  # noqa: BLE001 - recover corrupt state
            self._logger.warning(
                "goodnight greeting state unreadable; resetting: %s", exc
            )
        return {"version": 1, "groups": {}}

    def _write_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_name(
            f"{self._state_path.name}.tmp"
        )
        tmp.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self._state_path)

    def _group_entry(self, group: str) -> dict[str, Any]:
        groups = self._state.setdefault("groups", {})
        entry = groups.get(group)
        if not isinstance(entry, dict):
            entry = {}
            groups[group] = entry
        return entry

    @staticmethod
    def _in_window(when: datetime) -> bool:
        local_time = when.time()
        if GOODNIGHT_START <= GOODNIGHT_END:
            return GOODNIGHT_START <= local_time < GOODNIGHT_END
        return local_time >= GOODNIGHT_START or local_time < GOODNIGHT_END

    def consider(
        self,
        message: Message,
        *,
        now: datetime | None = None,
    ) -> GoodnightGreeting | None:
        when = now or self._clock()
        if not self._in_window(when):
            return None
        if message.is_at_me:
            return None
        sender = message.sender.strip()
        if not is_mentionable_sender(sender):
            self._logger.info(
                "goodnight greeting skip group=%s reason=unknown_sender",
                message.group,
            )
            return None

        today = when.date().isoformat()
        entry = self._group_entry(message.group)
        if entry.get("last_date") == today:
            return None

        recipient = " ".join(
            str(
                self._profiles.preferred_name(
                    message.group, sender
                )
            ).split()
        )
        if not is_mentionable_sender(recipient):
            return None
        quote = self._rng.choice(self._book.quotes)
        text = "\n".join(
            [
                f"小齐哥向{recipient}道晚安～",
                f"“{quote}”——{AUTHOR_NAME}",
                f"{recipient}早点睡吧，别熬夜了～",
            ]
        )

        entry["last_date"] = today
        entry["last_sender"] = sender
        entry["last_recipient"] = recipient
        entry["last_planned_at"] = when.isoformat()
        entry["last_quote"] = quote
        entry["last_result"] = "claimed"
        try:
            self._write_state()
        except Exception:  # noqa: BLE001 - in-memory claim still stops repeats
            self._logger.exception(
                "goodnight greeting state write failed"
            )
        return GoodnightGreeting(
            group=message.group,
            day=today,
            sender=sender,
            recipient=recipient,
            quote=quote,
            text=text,
        )

    def record_result(
        self, greeting: GoodnightGreeting, sent: bool
    ) -> None:
        entry = self._group_entry(greeting.group)
        entry["last_result"] = "sent" if sent else "failed"
        entry["last_result_at"] = self._clock().isoformat()
        try:
            self._write_state()
        except Exception:  # noqa: BLE001 - result logging must not crash bot
            self._logger.exception(
                "goodnight greeting state write failed"
            )
