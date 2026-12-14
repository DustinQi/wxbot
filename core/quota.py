from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from bridge.layout import normalize_sender
from core.learning_state import group_key

QUOTA_NOTICE = "今天累了，我想静静，明天再找我吧"


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    primary: bool
    used: int
    limit: int
    send_notice: bool


class QuotaStore:
    def __init__(
        self,
        path: str,
        daily_limit: int,
        primary_users: Sequence[str],
        clock: Callable[[], datetime] = datetime.now,
        logger=None,
    ) -> None:
        self._path = Path(path)
        self._limit = max(1, daily_limit)
        self._primary = {
            normalize_sender(user)
            for user in primary_users
            if normalize_sender(user)
        }
        self._clock = clock
        self._logger = logger
        self._data = self._load()

    def _today(self) -> str:
        return self._clock().date().isoformat()

    def _empty(self) -> dict[str, Any]:
        return {"date": self._today(), "counts": {}, "notified": {}}

    def _load(self) -> dict[str, Any]:
        if not self._path.exists():
            return self._empty()
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("quota state is not an object")
            if not isinstance(data.get("date"), str):
                raise ValueError("quota state has no date")
            raw_counts = data.get("counts")
            if not isinstance(raw_counts, dict):
                raw_counts = {}
            counts: dict[str, int] = {}
            for key, value in raw_counts.items():
                try:
                    counts[str(key)] = int(value)
                except (TypeError, ValueError):
                    continue
            raw_notified = data.get("notified")
            if not isinstance(raw_notified, dict):
                raw_notified = {}
            notified = {
                str(key): bool(value)
                for key, value in raw_notified.items()
            }
            if len(counts) != len(raw_counts) or len(
                notified
            ) != len(raw_notified):
                if self._logger is not None:
                    self._logger.warning(
                        "dropping invalid quota entries"
                    )
            data["counts"] = counts
            data["notified"] = notified
            return data
        except Exception as exc:  # noqa: BLE001 - recover any corrupt state
            backup = self._path.with_name(
                f"{self._path.name}.corrupt-{int(self._clock().timestamp())}"
            )
            try:
                os.replace(self._path, backup)
            except OSError:
                pass
            if self._logger is not None:
                self._logger.warning(
                    "quota state corrupt (%s); resetting", exc
                )
            return self._empty()

    def _write(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(f"{self._path.name}.tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self._path)

    def _rollover(self) -> bool:
        today = self._today()
        if self._data.get("date") != today:
            self._data = {"date": today, "counts": {}, "notified": {}}
            return True
        return False

    def check_and_consume(self, group: str, sender: str) -> QuotaDecision:
        rolled = self._rollover()
        sender_key = normalize_sender(sender)
        if sender_key in self._primary:
            if rolled:
                self._write()
            return QuotaDecision(
                allowed=True,
                primary=True,
                used=0,
                limit=self._limit,
                send_notice=False,
            )

        key = f"{group_key(group)}\x1f{sender_key}"
        used = int(self._data["counts"].get(key, 0)) + 1
        self._data["counts"][key] = used

        if used <= self._limit:
            decision = QuotaDecision(
                allowed=True,
                primary=False,
                used=used,
                limit=self._limit,
                send_notice=False,
            )
        else:
            send_notice = not bool(self._data["notified"].get(key, False))
            if send_notice:
                self._data["notified"][key] = True
            decision = QuotaDecision(
                allowed=False,
                primary=False,
                used=used,
                limit=self._limit,
                send_notice=send_notice,
            )

        self._write()
        return decision
