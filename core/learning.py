from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from core.collector import ChatCollector
from core.learning_state import LearningState
from core.profiles import ProfileStore

EXTRACTION_SYSTEM = """你是家庭群资料整理助手。根据聊天记录和现有画像，只提取成员明确说过的信息。
规则：
- 只记录身份、关系、称呼、爱好、近况（近期在做的事、计划、遇到的问题）、习惯。
- 不猜测；没有明确说过的不要写。
- 每条事实不超过 30 字；重复的事实不要输出。
- 只输出 JSON，不要解释，格式：
{"members": {"昵称": {"summary": "一句话", "facts": [{"text": "事实", "evidence": "原话", "confidence": 0.9}]}}}
"""


def latest_daily_window(
    now: datetime, hour: int = 0
) -> tuple[datetime, datetime]:
    boundary = now.replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    if boundary > now:
        boundary -= timedelta(days=1)
    return boundary - timedelta(days=1), boundary


def seconds_until_next_daily_boundary(
    now: datetime, hour: int = 0
) -> float:
    boundary = now.replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    if boundary <= now:
        boundary += timedelta(days=1)
    return max(0.0, (boundary - now).total_seconds())


def chunk_records(
    records: Sequence[dict[str, Any]],
    max_messages: int,
    max_chars: int,
) -> list[list[dict[str, Any]]]:
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    size = 0
    for record in records:
        text_len = len(str(record.get("text", "")))
        if current and (
            len(current) >= max_messages or size + text_len > max_chars
        ):
            chunks.append(current)
            current = []
            size = 0
        current.append(record)
        size += text_len
    if current:
        chunks.append(current)
    return chunks


class ProfileLearner:
    def __init__(
        self,
        client,
        collector: ChatCollector,
        state: LearningState,
        store: ProfileStore,
        config,
        logger,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._client = client
        self._collector = collector
        self._state = state
        self._store = store
        self._logger = logger
        self._clock = clock
        self._enabled = config.learning_enabled
        self._batch_messages = config.profile_batch_messages
        self._batch_chars = config.profile_batch_chars
        self._warmup_days = config.learning_warmup_days

    def _existing_context(self, group: str) -> str:
        data = self._store.load(group)
        lines: list[str] = []
        for name, member in data.get("members", {}).items():
            summary = str(member.get("summary", "")).strip()
            facts = [
                str(fact.get("text", "")).strip()
                for fact in member.get("facts", [])
                if fact.get("text")
            ]
            line = f"{name}：{summary}" if summary else name
            if facts:
                line += "（" + "、".join(facts[:10]) + "）"
            lines.append(line)
        return "\n".join(lines) or "（暂无）"

    def _messages(
        self, group: str, records: list[dict[str, Any]]
    ) -> list[dict[str, str]]:
        chat = "\n".join(
            f"[{record.get('sender', '')}] {record.get('text', '')}"
            for record in records
        )
        user = (
            f"现有画像：\n{self._existing_context(group)}\n\n"
            f"聊天记录：\n{chat}\n\n请输出 JSON。"
        )
        return [
            {"role": "system", "content": EXTRACTION_SYSTEM},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def _parse(raw: Any) -> dict[str, Any]:
        text = str(raw).strip()
        if text.startswith("```"):
            text = text.strip("`").strip()
            if text.lower().startswith("json"):
                text = text[4:].lstrip()
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < start:
            raise ValueError("no JSON object in response")
        data = json.loads(text[start : end + 1])
        if not isinstance(data, dict) or not isinstance(
            data.get("members"), dict
        ):
            raise ValueError("extraction has no members object")
        return data

    def _extract(
        self, group: str, records: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        messages = self._messages(group, records)
        for attempt in range(2):
            try:
                raw = self._client.reply(messages)
                return self._parse(raw)
            except Exception as exc:  # noqa: BLE001 - retry any failure
                self._logger.warning(
                    "profile extraction attempt %d failed: %s",
                    attempt + 1,
                    exc,
                )
                if attempt == 0:
                    messages = messages + [
                        {
                            "role": "user",
                            "content": "上次输出不是有效 JSON。请只输出 JSON 对象。",
                        }
                    ]
        return None

    def window_done(
        self, group: str, window_start: datetime
    ) -> bool:
        if not self._enabled:
            return True
        entry = self._state.get_group(group)
        return (
            entry.get("last_profile_window_start")
            == window_start.isoformat()
        )

    def _maybe_complete_warmup(self, group: str) -> None:
        entry = self._state.get_group(group)
        if entry.get("warmup_complete"):
            return
        warmup_started = entry.get("warmup_started_at")
        if not warmup_started:
            return
        try:
            started = datetime.fromisoformat(warmup_started)
        except ValueError:
            return
        if started.tzinfo is not None:
            started = started.astimezone().replace(tzinfo=None)
        if (self._clock() - started).days >= self._warmup_days:
            self._state.update_group(group, warmup_complete=True)
            self._logger.info(
                "learning warmup complete group=%s", group
            )

    def run_once(
        self,
        group: str,
        window_start: datetime,
        window_end: datetime,
    ) -> bool:
        if not self._enabled:
            return False
        self._maybe_complete_warmup(group)
        if self.window_done(group, window_start):
            return False

        records = self._collector.read_range(
            group, window_start, window_end
        )
        if not records:
            self._state.update_group(
                group,
                last_profile_window_start=window_start.isoformat(),
            )
            self._logger.info(
                "profile learning skipped: no records group=%s", group
            )
            return False

        chunks = chunk_records(
            records, self._batch_messages, self._batch_chars
        )
        member_names: set[str] = set()
        for chunk in chunks:
            extracted = self._extract(group, chunk)
            if extracted is None:
                return False
            try:
                self._store.merge(group, extracted)
            except Exception:  # noqa: BLE001 - learning must not crash the bot
                self._logger.exception(
                    "profile merge failed group=%s", group
                )
                return False
            members = extracted.get("members", {})
            if isinstance(members, dict):
                member_names.update(str(name) for name in members)

        self._state.update_group(
            group,
            last_profile_window_start=window_start.isoformat(),
        )

        self._logger.info(
            "profiles updated: group=%s records=%d chunks=%d members=%d",
            group,
            len(records),
            len(chunks),
            len(member_names),
        )
        return True


class LearningScheduler:
    def __init__(
        self,
        profile_learner,
        style_learner,
        group_provider: Callable[[], str | None],
        interval_s: float,
        logger,
        stop_event: threading.Event | None = None,
        collector: ChatCollector | None = None,
        clock: Callable[[], datetime] = datetime.now,
        daily_hour: int = 0,
    ) -> None:
        self._profile_learner = profile_learner
        self._style_learner = style_learner
        self._group_provider = group_provider
        self._interval = max(1.0, float(interval_s))
        self._logger = logger
        self._stop_event = stop_event or threading.Event()
        self._collector = collector
        self._clock = clock
        self._daily_hour = daily_hour
        self._thread: threading.Thread | None = None

    def run_once(self) -> None:
        group = self._group_provider()
        if not group:
            return
        window_start, window_end = latest_daily_window(
            self._clock(), self._daily_hour
        )
        for name, learner in (
            ("profile", self._profile_learner),
            ("style", self._style_learner),
        ):
            try:
                learner.run_once(group, window_start, window_end)
            except Exception:  # noqa: BLE001 - learning must not crash the bot
                self._logger.exception("learning %s failed", name)

        if self._collector is None:
            return
        fresh_start, _ = latest_daily_window(
            self._clock(), self._daily_hour
        )
        pending = not all(
            learner.window_done(group, window_start)
            for learner in (
                self._profile_learner,
                self._style_learner,
            )
        )
        protect: dict[str, date] = {}
        if pending:
            protect[group] = window_start.date()
        if fresh_start != window_start:
            fresh_date = fresh_start.date()
            if group not in protect or fresh_date < protect[group]:
                protect[group] = fresh_date
        try:
            removed = self._collector.cleanup(protect)
            if removed:
                self._logger.info(
                    "chat log cleanup removed %d files", removed
                )
        except Exception:  # noqa: BLE001 - cleanup must not crash the bot
            self._logger.exception("chat log cleanup failed")

    def _loop(self) -> None:
        while True:
            delay = min(
                self._interval,
                seconds_until_next_daily_boundary(
                    self._clock(), self._daily_hour
                ),
            )
            if self._stop_event.wait(delay):
                return
            self.run_once()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="wxbot-learning",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
