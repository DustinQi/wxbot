from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import datetime
from typing import Any

from core.collector import ChatCollector
from core.learning_state import LearningState
from core.profiles import ProfileStore

EXTRACTION_SYSTEM = """你是家庭群资料整理助手。根据聊天记录和现有画像，只提取成员明确说过的信息。
规则：
- 只记录身份、关系、称呼、爱好、近况、习惯。
- 不猜测；没有明确说过的不要写。
- 不记录敏感信息：健康、财务、政治、宗教、性取向等，除非成员自己明确说出且对家庭对话必要。
- 每条事实不超过 30 字；重复的事实不要输出。
- 只输出 JSON，不要解释，格式：
{"members": {"昵称": {"summary": "一句话", "facts": [{"text": "事实", "evidence": "原话", "confidence": 0.9}]}}}
"""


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
        self._refresh_hours = config.profile_refresh_hours
        self._batch_messages = config.profile_batch_messages
        self._batch_chars = config.profile_batch_chars
        self._runs_per_day = config.profile_runs_per_day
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

    def run_once(self, group: str) -> bool:
        if not self._enabled:
            return False

        entry = self._state.get_group(group)
        last_ts = entry.get("last_profile_ts")
        records = self._collector.read_since(
            group,
            last_ts,
            self._batch_messages,
            self._batch_chars,
        )
        if not records:
            return False

        if last_ts and len(records) < self._batch_messages:
            try:
                elapsed_hours = (
                    self._clock() - datetime.fromisoformat(last_ts)
                ).total_seconds() / 3600
            except ValueError:
                elapsed_hours = self._refresh_hours
            if elapsed_hours < self._refresh_hours:
                return False

        today = self._clock().date().isoformat()
        runs = (
            int(entry.get("profile_runs_count", 0))
            if entry.get("profile_runs_date") == today
            else 0
        )
        if runs >= self._runs_per_day:
            self._logger.info(
                "profile daily batch limit reached group=%s", group
            )
            return False

        extracted = self._extract(group, records)
        if extracted is None:
            return False

        try:
            self._store.merge(group, extracted)
        except Exception:  # noqa: BLE001 - learning must not crash the bot
            self._logger.exception("profile merge failed group=%s", group)
            return False

        updates: dict[str, Any] = {
            "last_profile_ts": records[-1]["ts"],
            "profile_runs_date": today,
            "profile_runs_count": runs + 1,
        }
        warmup_started = entry.get("warmup_started_at")
        if warmup_started and not entry.get("warmup_complete"):
            try:
                started = datetime.fromisoformat(warmup_started)
                if (self._clock() - started).days >= self._warmup_days:
                    updates["warmup_complete"] = True
                    self._logger.info(
                        "learning warmup complete group=%s", group
                    )
            except ValueError:
                pass
        self._state.update_group(group, **updates)

        self._logger.info(
            "profiles updated: group=%s records=%d members=%d",
            group,
            len(records),
            len(extracted.get("members", {})),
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
    ) -> None:
        self._profile_learner = profile_learner
        self._style_learner = style_learner
        self._group_provider = group_provider
        self._interval = max(1.0, float(interval_s))
        self._logger = logger
        self._stop_event = stop_event or threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> None:
        group = self._group_provider()
        if not group:
            return
        for name, learner in (
            ("profile", self._profile_learner),
            ("style", self._style_learner),
        ):
            try:
                learner.run_once(group)
            except Exception:  # noqa: BLE001 - learning must not crash the bot
                self._logger.exception("learning %s failed", name)

    def _loop(self) -> None:
        while not self._stop_event.wait(self._interval):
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
