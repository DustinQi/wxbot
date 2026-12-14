from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from bridge.layout import normalize_sender
from core.learning_state import group_key

STYLE_SYSTEM = """你是说话风格分析助手。根据提供的大号发言，总结其说话风格，供家庭群 AI 助手模仿。
要求：
- 输出不超过 1500 字的风格指南，包含：语气、句长、标点/表情习惯、口头禅、称呼习惯、幽默方式、安慰方式。
- 给出 6 组简短的「家人问 → 大号会怎么答」示例。
- 不要包含隐私事实、姓名、联系方式。
- 只输出风格指南正文。
"""

_LINE_RE = re.compile(
    r"^\s*(?:\[(?P<bracket>[^\]]+)\]|(?P<name>[^:：]+)[:：])\s*(?P<text>.*)$"
)


def parse_corpus(
    text: str,
    primary_users: Sequence[str],
    assume_primary: bool = False,
) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if assume_primary:
        return lines

    targets = {
        normalize_sender(user)
        for user in primary_users
        if normalize_sender(user)
    }
    messages: list[str] = []
    for line in lines:
        match = _LINE_RE.match(line)
        if match is None:
            continue
        name = match.group("bracket") or match.group("name") or ""
        if normalize_sender(name) not in targets:
            continue
        content = match.group("text").strip()
        if content:
            messages.append(content)
    return messages


def distill_style(
    client, messages: Sequence[str], max_chars: int
) -> str:
    text = "\n".join(
        str(message) for message in messages if str(message).strip()
    )
    if max_chars and len(text) > max_chars:
        text = text[-max_chars:]
    if not text.strip():
        return ""
    payload = [
        {"role": "system", "content": STYLE_SYSTEM},
        {
            "role": "user",
            "content": f"大号发言样本：\n{text}\n\n请输出风格指南。",
        },
    ]
    return str(client.reply(payload)).strip()


def write_style_profile(
    style_dir: str,
    group: str,
    profile: str,
    now: datetime | None = None,
) -> Path:
    directory = Path(style_dir) / group_key(group)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "profile.md"

    if path.exists():
        history = directory / "history"
        history.mkdir(exist_ok=True)
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S-%f")
        backup = history / f"{stamp}.md"
        try:
            os.replace(path, backup)
        except OSError:
            pass
        for old in sorted(history.glob("*.md"))[:-5]:
            old.unlink(missing_ok=True)

    tmp = path.with_name("profile.md.tmp")
    tmp.write_text(profile, encoding="utf-8")
    os.replace(tmp, path)
    return path


class StyleLearner:
    def __init__(
        self,
        client,
        collector,
        state,
        config,
        logger,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._client = client
        self._collector = collector
        self._state = state
        self._logger = logger
        self._clock = clock
        self._enabled = config.style_enabled
        self._corpus_dir = Path(config.style_corpus_dir)
        self._style_dir = config.style_dir
        self._refresh_days = config.style_refresh_days
        self._min_messages = config.style_min_new_messages
        self._max_chars = config.style_corpus_max_chars
        self._primary_users = config.primary_users
        self._primary = {
            normalize_sender(user)
            for user in config.primary_users
            if normalize_sender(user)
        }

    def _is_primary(self, sender: str) -> bool:
        return normalize_sender(sender) in self._primary

    def _read_corpus(self, group: str, last_ts: str | None) -> list[str]:
        messages: list[str] = []

        if self._corpus_dir.is_dir():
            for path in sorted(self._corpus_dir.rglob("*")):
                if path.suffix.lower() not in {".txt", ".md"}:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                messages.extend(
                    parse_corpus(text, self._primary_users)
                )

        observed = self._collector.read_since(
            group, None, limit=5000, max_chars=self._max_chars
        )
        for record in observed:
            if self._is_primary(str(record.get("sender", ""))):
                text = str(record.get("text", "")).strip()
                if text:
                    messages.append(text)
        return messages

    def run_once(self, group: str, force: bool = False) -> bool:
        if not self._enabled:
            return False

        entry = self._state.get_group(group)
        last_ts = entry.get("last_style_ts")

        if not force:
            if not entry.get("warmup_complete"):
                return False
            if last_ts:
                try:
                    elapsed_days = (
                        self._clock() - datetime.fromisoformat(last_ts)
                    ).total_seconds() / 86400
                except ValueError:
                    elapsed_days = self._refresh_days
                if elapsed_days < self._refresh_days:
                    return False
            new_records = self._collector.read_since(
                group, last_ts, limit=5000, max_chars=self._max_chars
            )
            new_primary = [
                record
                for record in new_records
                if self._is_primary(str(record.get("sender", "")))
            ]
            if last_ts and len(new_primary) < self._min_messages:
                return False

        messages = self._read_corpus(group, last_ts)
        if not messages:
            return False

        profile = distill_style(
            self._client, messages, self._max_chars
        )
        if not profile:
            return False

        now = self._clock()
        path = write_style_profile(
            self._style_dir, group, profile, now
        )
        self._state.update_group(
            group, last_style_ts=now.isoformat()
        )
        self._logger.info(
            "style refreshed: group=%s chars=%d messages=%d path=%s",
            group,
            len(profile),
            len(messages),
            path,
        )
        return True
