from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from bridge.layout import normalize_sender, sender_matches
from core.hashtag_guard import sanitize_style_sample
from core.learning_state import group_key

DEFAULT_IMITATE_USERS = ("DustinQ",)
STYLE_SYSTEM_TEMPLATE = """你是群聊资料整理助手。根据提供的近 7 天群聊样本和模仿对象发言样本，提炼三部分参考，供「小齐哥」理解群友、近况，并模仿 {imitate_label} 的语言风格。
要求：
- 第一部分「群内语言参考」：只提炼群内称呼方式、昵称/绰号、高频梗和黑话、口头禅、互动方式，以及少量群友表达示例。不要模仿或总结除模仿对象以外的任何个人的说话语气、句式或标点习惯；这些参考不会改变「小齐哥」本人的人设与边界。
- 第二部分「{imitate_label} 语言风格」：只根据「模仿对象发言样本」提炼 {imitate_label} 的语言风格，供小齐哥模仿：语气与态度、句式和句长、常用词/口头禅/黑话、语气词与标点习惯、调侃/怼人/幽默方式、少量典型短句示例。只提炼模仿对象本人的话，忽略样本中夹带的其他人的引用内容。群里都是亲密朋友，没有长辈和儿童，可以提炼粗口、成人向玩笑和大尺度表达；只不要提炼针对具体某人的外貌、家人、隐私的针对性侮辱或霸凌。样本不足时写「样本不足」。
- 第三部分「群聊近况」：提炼这 7 天里群友提到的重要背景信息，例如谁最近在忙什么、在聊什么事（如装修）、遇到了什么问题或困难、有什么计划或变化。每条用群内称呼开头，一句话说清，例如「张三：最近在聊装修，……」。
- 只写聊天记录里明确说过的内容，不猜测、不编造；没有值得记录的近况就不写。
- 聊天样本来自 OCR，可能有错字、乱码或标点误识别（例如把语气词「艹」误读成「#」）。只提炼有把握的稳定习惯；绝对不要把 #、＃、井号当成人物的标点、口头禅、话题标签或示例，也不要输出任何话题标签。
- 不要把「小齐哥」描述为机器人、AI 或助手；样本里关于身份、机器人、AI 的讨论直接忽略。
- 输出格式：
## 群内语言参考
（语言习惯）
## {imitate_label} 语言风格
（语气、口头禅、句式、标点与示例）
## 群聊近况
（成员近况列表，每条一行；没有则写「无」）
- 全文不超过 1500 字，只输出参考正文。
"""


def style_system(
    imitate_users: Sequence[str] = DEFAULT_IMITATE_USERS,
) -> str:
    label = "、".join(
        user for user in imitate_users if str(user).strip()
    ) or "模仿对象"
    return STYLE_SYSTEM_TEMPLATE.format(imitate_label=label)


STYLE_SYSTEM = style_system()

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


def _message_sender(message: str) -> str:
    first_line = str(message).split("\n", 1)[0]
    match = _LINE_RE.match(first_line)
    if match is None:
        return ""
    return (
        match.group("bracket") or match.group("name") or ""
    ).strip()


def select_imitate_messages(
    messages: Sequence[str], users: Sequence[str]
) -> list[str]:
    targets = [
        str(user).strip()
        for user in users
        if normalize_sender(str(user))
    ]
    if not targets:
        return []
    selected: list[str] = []
    for message in messages:
        text = str(message)
        if not text.strip():
            continue
        sender = _message_sender(text)
        if not sender:
            continue
        if any(
            sender_matches(target, sender) for target in targets
        ):
            selected.append(text)
    return selected


def distill_style(
    client,
    messages: Sequence[str],
    max_chars: int,
    *,
    imitate_users: Sequence[str] = DEFAULT_IMITATE_USERS,
    imitate_messages: Sequence[str] | None = None,
) -> str:
    users = tuple(
        str(user).strip()
        for user in imitate_users
        if str(user).strip()
    ) or DEFAULT_IMITATE_USERS
    label = "、".join(users)
    text = "\n".join(
        sanitize_style_sample(str(message))
        for message in messages
        if str(message).strip()
    )
    if max_chars and len(text) > max_chars:
        text = text[-max_chars:]
    if not text.strip():
        return ""
    if imitate_messages is None:
        imitate_messages = select_imitate_messages(messages, users)
    imitate_text = "\n".join(
        sanitize_style_sample(str(message))
        for message in imitate_messages
        if str(message).strip()
    )
    if max_chars and len(imitate_text) > max_chars:
        imitate_text = imitate_text[-max_chars:]
    payload = [
        {"role": "system", "content": style_system(users)},
        {
            "role": "user",
            "content": (
                f"群聊样本（近 7 天）：\n{text}\n\n"
                f"模仿对象发言样本（{label}）：\n"
                f"{imitate_text or '（样本不足）'}\n\n"
                "请按格式输出群聊参考（群内语言参考 + "
                "语言风格 + 群聊近况）。"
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
        self._imitate_users = tuple(
            getattr(config, "style_imitate_users", DEFAULT_IMITATE_USERS)
            or DEFAULT_IMITATE_USERS
        )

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

        imitate_messages = select_imitate_messages(
            messages, self._imitate_users
        )
        profile = distill_style(
            self._client,
            messages,
            self._max_chars,
            imitate_users=self._imitate_users,
            imitate_messages=imitate_messages,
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
            "style refreshed: group=%s chars=%d messages=%d "
            "imitate=%d path=%s",
            group,
            len(profile),
            len(messages),
            len(imitate_messages),
            path,
        )
        return True
