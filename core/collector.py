from __future__ import annotations

import json
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from bridge.layout import normalize_sender
from core.learning_state import LearningState, group_key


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
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    if self._logger is not None:
                        self._logger.warning(
                            "skipping malformed chat log line in %s", path
                        )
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

    def cleanup(self) -> int:
        if not self._store or not self._dir.is_dir():
            return 0

        removed = 0
        today = self._clock().date()
        for directory in sorted(self._dir.iterdir()):
            if not directory.is_dir():
                continue
            files = sorted(directory.glob("*.jsonl"))

            for path in list(files):
                try:
                    file_date = datetime.strptime(
                        path.stem, "%Y-%m-%d"
                    ).date()
                except ValueError:
                    continue
                if (today - file_date).days > self._retention_days:
                    path.unlink(missing_ok=True)
                    files.remove(path)
                    removed += 1

            counts = {path: self._count_lines(path) for path in files}
            total = sum(counts.values())
            while total > self._max_messages and len(files) > 1:
                path = files.pop(0)
                total -= counts[path]
                path.unlink(missing_ok=True)
                removed += 1

            if total > self._max_messages and self._logger is not None:
                self._logger.warning(
                    "single day chat log exceeds max_messages; leaving %s",
                    files[0] if files else directory,
                )
        return removed
