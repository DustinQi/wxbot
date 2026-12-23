from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from bridge.layout import normalize_sender
from core.learning_state import group_key

STYLE_SYSTEM = """你是群聊资料整理助手。根据提供的近 7 天群聊样本，提炼两部分参考，供「小齐哥」理解群友和群内近况。
要求：
- 第一部分「群内语言参考」：只提炼群内称呼方式、昵称/绰号、高频梗和黑话、口头禅、互动方式，以及少量群友表达示例。不要模仿或总结任何个人的说话语气、句式或标点习惯；这些参考不会改变「小齐哥」本人的人设与文风。
- 第二部分「群聊近况」：提炼这 7 天里群友提到的重要背景信息，例如谁最近在忙什么、在聊什么事（如装修）、遇到了什么问题或困难、有什么计划或变化。每条用群内称呼开头，一句话说清，例如「张三：最近在聊装修，……」。
- 只写聊天记录里明确说过的内容，不猜测、不编造；没有值得记录的近况就不写。
- 不写健康、财务、政治、宗教、性取向、真实姓名、住址、联系方式等隐私或敏感内容，不写不适合群聊的内容。
- 不要把「小齐哥」描述为机器人、AI 或助手；样本里关于身份、机器人、AI 的讨论直接忽略。
- 输出格式：
## 群内语言参考
（语言习惯）
## 群聊近况
（成员近况列表，每条一行；没有则写「无」）
- 全文不超过 1200 字，只输出参考正文。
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


def parse_group_corpus(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    messages: list[str] = []
    for line in lines:
        match = _LINE_RE.match(line)
        if match is None:
            continue
        name = (match.group("bracket") or match.group("name") or "").strip()
        content = match.group("text").strip()
        if not content:
            continue
        messages.append(f"{name}：{content}" if name else content)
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
            "content": (
                f"群聊样本（近 7 天）：\n{text}\n\n"
                "请按格式输出群聊参考（群内语言参考 + 群聊近况）。"
            ),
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
        self._max_chars = config.style_corpus_max_chars

    def _read_corpus(
        self,
        group: str,
        window_start: datetime,
        window_end: datetime,
    ) -> list[str]:
        messages: list[str] = []

        if self._corpus_dir.is_dir():
            for path in sorted(self._corpus_dir.rglob("*")):
                if path.suffix.lower() not in {".txt", ".md"}:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                messages.extend(parse_group_corpus(text))

        observed = self._collector.read_range(
            group,
            window_start,
            window_end,
            limit=5000,
            max_chars=self._max_chars,
        )
        for record in observed:
            sender = str(record.get("sender", "")).strip()
            text = str(record.get("text", "")).strip()
            if not text:
                continue
            messages.append(f"{sender}：{text}" if sender else text)
        return messages

    def window_done(
        self, group: str, window_start: datetime
    ) -> bool:
        if not self._enabled:
            return True
        entry = self._state.get_group(group)
        return (
            entry.get("last_style_window_start")
            == window_start.isoformat()
        )

    def run_once(
        self,
        group: str,
        window_start: datetime,
        window_end: datetime,
        force: bool = False,
    ) -> bool:
        if not self._enabled:
            return False

        entry = self._state.get_group(group)
        if not force:
            if self.window_done(group, window_start):
                return False
            if not entry.get("warmup_complete"):
                return False

        messages = self._read_corpus(
            group, window_start, window_end
        )
        if not messages:
            self._state.update_group(
                group,
                last_style_window_start=window_start.isoformat(),
            )
            self._logger.info(
                "style learning skipped: no messages group=%s", group
            )
            return False

        profile = distill_style(
            self._client, messages, self._max_chars
        )
        if not profile.strip():
            return False

        now = self._clock()
        path = write_style_profile(
            self._style_dir, group, profile, now
        )
        self._state.update_group(
            group,
            last_style_window_start=window_start.isoformat(),
        )
        self._logger.info(
            "style refreshed: group=%s chars=%d messages=%d path=%s",
            group,
            len(profile),
            len(messages),
            path,
        )
        return True
