from __future__ import annotations

import json
import logging
import os
import random
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Callable

from bridge.layout import is_mentionable_sender
from transport.base import Message

MORNING_START = time(8, 30)
MORNING_END = time(9, 0)
AUTHOR_NAME = "加西亚·马尔克斯"
_DATE_RE = re.compile(r"^(?:\d{4}-)?\d{2}-\d{2}$")


@dataclass(frozen=True)
class GreetingHoliday:
    date: str
    name: str
    line: str


@dataclass(frozen=True)
class GreetingBook:
    holidays: tuple[GreetingHoliday, ...]
    quotes: tuple[str, ...]

    def holiday_for(self, day: date) -> GreetingHoliday | None:
        month_day = f"{day:%m-%d}"
        full_date = day.isoformat()
        for holiday in self.holidays:
            if holiday.date in (month_day, full_date):
                return holiday
        return None


@dataclass(frozen=True)
class MorningGreeting:
    group: str
    day: str
    sender: str
    recipient: str
    holiday: str
    quote: str
    text: str


def load_greeting_book(
    path: str | Path, logger: logging.Logger | None = None
) -> GreetingBook | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("greeting book is not an object")
        raw_holidays = data.get("holidays")
        raw_quotes = data.get("quotes")
        if not isinstance(raw_holidays, list) or not isinstance(
            raw_quotes, list
        ):
            raise ValueError("holidays/quotes must be arrays")
        holidays: list[GreetingHoliday] = []
        for item in raw_holidays:
            if not isinstance(item, dict):
                raise ValueError("holiday item is not an object")
            date_text = str(item.get("date") or "").strip()
            name = str(item.get("name") or "").strip()
            line = str(item.get("line") or "").strip()
            if (
                not _DATE_RE.fullmatch(date_text)
                or not name
                or "{name}" not in line
            ):
                raise ValueError(f"invalid holiday entry: {item!r}")
            try:
                line.format(name="群友")
            except (KeyError, ValueError) as exc:
                raise ValueError(
                    f"invalid holiday placeholder: {item!r}"
                ) from exc
            holidays.append(
                GreetingHoliday(
                    date=date_text, name=name, line=line
                )
            )
        quotes = tuple(
            text
            for item in raw_quotes
            if isinstance(item, str) and (text := item.strip())
        )
        if not quotes:
            raise ValueError("no quotes in greeting book")
        return GreetingBook(
            holidays=tuple(holidays), quotes=quotes
        )
    except Exception as exc:  # noqa: BLE001 - bad content must not crash bot
        if logger is not None:
            logger.warning(
                "morning greeting content unavailable (%s); disabling", exc
            )
        return None


class MorningGreetingGate:
    """Send at most one morning greeting per group per local day.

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
                "morning greeting state unreadable; resetting: %s", exc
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
        return MORNING_START <= when.time() < MORNING_END

    def consider(
        self,
        message: Message,
        *,
        now: datetime | None = None,
    ) -> MorningGreeting | None:
        when = now or self._clock()
        if not self._in_window(when):
            return None
        if message.is_at_me:
            return None
        sender = message.sender.strip()
        if not is_mentionable_sender(sender):
            self._logger.info(
                "morning greeting skip group=%s reason=unknown_sender",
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
        holiday = self._book.holiday_for(when.date())
        lines = [f"小齐哥向{recipient}道早安～"]
        if holiday is not None:
            lines.append(holiday.line.format(name=recipient))
        lines.append(f"“{quote}”——{AUTHOR_NAME}")
        text = "\n".join(lines)

        entry["last_date"] = today
        entry["last_sender"] = sender
        entry["last_recipient"] = recipient
        entry["last_planned_at"] = when.isoformat()
        entry["last_holiday"] = holiday.name if holiday else ""
        entry["last_quote"] = quote
        entry["last_result"] = "claimed"
        try:
            self._write_state()
        except Exception:  # noqa: BLE001 - in-memory claim still stops repeats
            self._logger.exception(
                "morning greeting state write failed"
            )
        return MorningGreeting(
            group=message.group,
            day=today,
            sender=sender,
            recipient=recipient,
            holiday=holiday.name if holiday else "",
            quote=quote,
            text=text,
        )

    def record_result(
        self, greeting: MorningGreeting, sent: bool
    ) -> None:
        entry = self._group_entry(greeting.group)
        entry["last_result"] = "sent" if sent else "failed"
        entry["last_result_at"] = self._clock().isoformat()
        try:
            self._write_state()
        except Exception:  # noqa: BLE001 - result logging must not crash bot
            self._logger.exception(
                "morning greeting state write failed"
            )
