from __future__ import annotations

import json
from collections import defaultdict, deque
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from bridge.layout import normalize_sender
from core.learning_state import LearningState, group_key


def _local_naive(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def _parse_ts(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return _local_naive(value)


class ChatCollector:
    def __init__(
        self,
        store_chat_log: bool,
        chat_log_dir: str,
        excluded_members: Sequence[str],
        max_messages: int,
        retention_days: int,
        state: LearningState,
        logger,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._store = store_chat_log
        self._dir = Path(chat_log_dir)
        self._excluded = {
            normalize_sender(name) for name in excluded_members if name
        }
        self._max_messages = max(1, max_messages)
        self._retention_days = retention_days
        self._state = state
        self._logger = logger
        self._clock = clock
        self._memory: dict[str, deque[dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=max(1000, self._max_messages))
        )

    def append(
        self,
        group: str,
        sender: str,
        text: str,
        ts: datetime | None = None,
    ) -> None:
        if not text.strip():
            return
        if normalize_sender(sender) in self._excluded:
            return

        when = ts or self._clock()
        record = {
            "ts": when.isoformat(),
            "group": group,
            "sender": sender,
            "text": text,
        }
        if self._store:
            path = self._dir / group_key(group) / f"{when:%Y-%m-%d}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        else:
            self._memory[group].append(record)

        entry = self._state.get_group(group)
        if "collector_started_at" not in entry:
            self._state.update_group(
                group,
                collector_started_at=record["ts"],
                warmup_started_at=record["ts"],
            )
            if self._logger is not None:
                self._logger.info(
                    "learning warmup started: group=%s at=%s",
                    group,
                    record["ts"],
                )

        if self._logger is not None:
            self._logger.debug(
                "learning collector: group=%s sender=%s chars=%d",
                group,
                sender,
                len(text),
            )

    def _read_records(self, group: str) -> list[dict[str, Any]]:
        if not self._store:
            return list(self._memory.get(group, ()))

        directory = self._dir / group_key(group)
        if not directory.is_dir():
            return []

        records: list[dict[str, Any]] = []
        for path in sorted(directory.glob("*.jsonl")):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError as exc:
                if self._logger is not None:
                    self._logger.warning(
                        "failed to read chat log %s: %s", path, exc
                    )
                continue
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    if self._logger is not None:
                        self._logger.warning(
                            "skipping malformed chat log line in %s", path
                        )
                    continue
                if not isinstance(record, dict):
                    if self._logger is not None:
                        self._logger.warning(
                            "skipping malformed chat log line in %s", path
                        )
                    continue
                records.append(record)
        return records

    @staticmethod
    def _slice(
        records: list[dict[str, Any]],
        limit: int | None,
        max_chars: int | None,
    ) -> list[dict[str, Any]]:
        if limit is not None:
            if limit <= 0:
                return []
            records = records[-limit:]

        if max_chars is not None and max_chars > 0:
            selected: list[dict[str, Any]] = []
            total = 0
            for record in reversed(records):
                text_len = len(str(record.get("text", "")))
                if selected and total + text_len > max_chars:
                    break
                selected.append(record)
                total += text_len
            records = list(reversed(selected))
        return records

    def read_since(
        self,
        group: str,
        since_iso: str | None,
        limit: int,
        max_chars: int | None = None,
    ) -> list[dict[str, Any]]:
        records = self._read_records(group)
        if since_iso:
            records = [
                record
                for record in records
                if str(record.get("ts", "")) > since_iso
            ]
        return self._slice(records, limit, max_chars)

    def read_range(
        self,
        group: str,
        start: datetime,
        end: datetime,
        limit: int | None = None,
        max_chars: int | None = None,
    ) -> list[dict[str, Any]]:
        """返回 start <= ts < end 的记录；坏 ts 跳过；再应用 limit/max_chars。"""
        start_local = _local_naive(start)
        end_local = _local_naive(end)
        records: list[dict[str, Any]] = []
        for record in self._read_records(group):
            ts = _parse_ts(record.get("ts"))
            if ts is None:
                continue
            if start_local <= ts < end_local:
                records.append(record)
        return self._slice(records, limit, max_chars)

    def recent(self, group: str, limit: int) -> list[dict[str, Any]]:
        return self.read_since(group, None, limit)

    @staticmethod
    def _count_lines(path: Path) -> int:
        try:
            return sum(
                1
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
        except OSError:
            return 0

    def cleanup(
        self,
        protect_from: Mapping[str, date] | None = None,
    ) -> int:
        if not self._store or not self._dir.is_dir():
            return 0

        protected = {
            group_key(group): protect_date
            for group, protect_date in (protect_from or {}).items()
        }
        removed = 0
        today = self._clock().date()
        keep_from = today - timedelta(
            days=max(0, self._retention_days - 1)
        )
        for directory in sorted(self._dir.iterdir()):
            if not directory.is_dir():
                continue
            protect_date = protected.get(directory.name)
            min_keep = keep_from
            if protect_date is not None:
                min_keep = min(min_keep, protect_date)
            files = sorted(directory.glob("*.jsonl"))
            dates: dict[Path, date] = {}

            for path in list(files):
                try:
                    file_date = datetime.strptime(
                        path.stem, "%Y-%m-%d"
                    ).date()
                except ValueError:
                    continue
                dates[path] = file_date
                if file_date < min_keep:
                    path.unlink(missing_ok=True)
                    files.remove(path)
                    dates.pop(path, None)
                    removed += 1

            counts = {path: self._count_lines(path) for path in files}
            total = sum(counts.values())
            while total > self._max_messages and len(files) > 1:
                victim = None
                for path in files:
                    file_date = dates.get(path)
                    if (
                        protect_date is not None
                        and file_date is not None
                        and file_date >= protect_date
                    ):
                        continue
                    victim = path
                    break
                if victim is None:
                    break
                files.remove(victim)
                total -= counts[victim]
                victim.unlink(missing_ok=True)
                removed += 1

            if total > self._max_messages and self._logger is not None:
                self._logger.warning(
                    "single day chat log exceeds max_messages; leaving %s",
                    files[0] if files else directory,
                )
        return removed
