"""Local meme library exported from the DeepSeek Harness dsh-meme plugin.

The plugin owns the gallery UI, marketplace installs and metadata editing.
wxbot only reads the exported JSON snapshot and image files, so a broken or
upgraded plugin cannot break a running bot.  A miss here falls through to
the existing online image search instead of failing the reply.
"""

from __future__ import annotations

import json
import logging
import random
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_TOKEN_RE = re.compile(r"[0-9a-z]+|[\u4e00-\u9fff]+")
_GENERIC_QUERY_WORDS = frozenset(
    {"表情包", "表情", "梗图", "图片", "照片", "图"}
)

# dsh-meme stores short English tags.  Including its Chinese mood words
# makes "开心"/"别生气"/"困了" reach the same records as its own sampler.
_MOOD_WORDS = {
    "happy": (
        "开心 高兴 兴奋 喜欢 卖萌 可爱 比心 哈哈 欢迎 得意 好耶 "
        "满意 欢呼 点赞 撒花 贴贴 抱抱 谢谢 感谢"
    ),
    "angry": (
        "生气 愤怒 暴躁 笨蛋 傻瓜 嫌弃 逮 气死 滚 锤 打你 哼 "
        "炸毛 破防"
    ),
    "sad": (
        "难过 哭 委屈 叹气 无语 求饶 怂 晕 伤心 崩溃 裂开 绝望 "
        "眼泪 呜呜"
    ),
    "shy": "害羞 腼腆 脸红 花痴 社恐 捂脸 不好意思 躲 撒娇",
    "confused": (
        "困惑 疑惑 惊讶 问号 懵 惊吓 震惊 啥 离谱 呆 吃瓜 围观 傻眼"
    ),
    "daily": (
        "困 睡觉 早上好 早安 晚安 打招呼 你好 上班 下班 摸鱼 "
        "摆烂 躺平 加班 打工 工作 熬夜 吃饭 干饭 喝水 饿 日常"
    ),
}
_TAG_ZH = {
    "happy": "开心",
    "angry": "生气",
    "sad": "难过",
    "shy": "害羞",
    "confused": "困惑",
    "daily": "日常",
    "surprised": "惊讶",
    "sleep": "睡觉",
    "meow": "喵喵",
    "morning": "早上好",
    "work": "上班",
    "like": "喜欢",
    "see": "看看",
    "reply": "回复",
    "sigh": "叹气",
    "baka": "笨蛋",
    "fool": "傻瓜",
    "givemoney": "给钱",
    "color": "彩色",
    "cpu": "CPU",
}


def _normalize(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def _query_tokens(query: str) -> list[str]:
    normalized = _normalize(query)
    tokens: list[str] = []
    for token in _TOKEN_RE.findall(normalized):
        if token in _GENERIC_QUERY_WORDS or token in tokens:
            continue
        tokens.append(token)
    return tokens


@dataclass(frozen=True)
class MemeEntry:
    path: Path
    pack_id: str
    pack_name: str
    tag: str
    caption: str
    keywords: str
    file_name: str


class LocalMemeLibrary:
    """Read-only search over the exported dsh-meme gallery snapshot."""

    def __init__(
        self,
        directory: str | Path,
        *,
        logger: logging.Logger | None = None,
        rng: Any | None = None,
    ) -> None:
        self._directory = Path(directory)
        self._logger = logger
        self._rng = rng or random.Random()
        self._entries: list[MemeEntry] = []
        self._index: list[
            tuple[MemeEntry, str, str, str, str, str]
        ] = []
        self._load()

    @property
    def count(self) -> int:
        return len(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def _log_warning(self, message: str, *args: Any) -> None:
        if self._logger is not None:
            self._logger.warning(message, *args)

    def _log_info(self, message: str, *args: Any) -> None:
        if self._logger is not None:
            self._logger.info(message, *args)

    def _load(self) -> None:
        index_path = self._directory / "library.json"
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._log_warning(
                "local meme library not found: %s", index_path
            )
            return
        except Exception as exc:  # noqa: BLE001 - fall back to online
            self._log_warning(
                "local meme library unreadable: %s (%s)",
                index_path,
                exc,
            )
            return

        if not isinstance(data, dict) or not isinstance(
            data.get("memes"), list
        ):
            self._log_warning(
                "local meme library has invalid format: %s", index_path
            )
            return

        base = self._directory.resolve()
        for raw in data["memes"]:
            if not isinstance(raw, dict):
                continue
            relative = str(raw.get("path") or "").strip()
            if not relative or Path(relative).is_absolute():
                continue
            try:
                path = (self._directory / relative).resolve()
                path.relative_to(base)
            except (OSError, ValueError):
                continue
            if not path.is_file():
                continue
            pack_id = str(raw.get("pack_id") or "").strip()
            tag = str(raw.get("tag") or "").strip()
            entry = MemeEntry(
                path=path,
                pack_id=pack_id,
                pack_name=str(raw.get("pack_name") or pack_id),
                tag=tag,
                caption=str(raw.get("caption") or ""),
                keywords=str(raw.get("keywords") or ""),
                file_name=str(raw.get("file_name") or path.name),
            )
            tag_text = " ".join(
                [
                    tag,
                    _TAG_ZH.get(tag, ""),
                    _MOOD_WORDS.get(tag, ""),
                ]
            )
            self._entries.append(entry)
            self._index.append(
                (
                    entry,
                    _normalize(entry.caption),
                    _normalize(entry.keywords),
                    _normalize(tag_text),
                    _normalize(entry.pack_name),
                    _normalize(entry.file_name),
                )
            )
        self._log_info(
            "local meme library loaded count=%d path=%s",
            len(self._entries),
            self._directory,
        )

    @staticmethod
    def _score(
        fields: tuple[str, str, str, str, str],
        tokens: list[str],
    ) -> int:
        caption, keywords, tags, pack_name, file_name = fields
        score = 0
        for token in tokens:
            if token in caption:
                score += 5
            if token in keywords:
                score += 4
            if token in tags:
                score += 3
            if token in pack_name:
                score += 2
            if token in file_name:
                score += 1
        return score

    def _tag_matches(self, entry: MemeEntry, tag: str) -> bool:
        wanted = _normalize(tag)
        if not wanted:
            return True
        tag_text = " ".join(
            [
                entry.tag,
                _TAG_ZH.get(entry.tag, ""),
                _MOOD_WORDS.get(entry.tag, ""),
            ]
        )
        return wanted in _normalize(tag_text)

    def search(
        self,
        query: str,
        *,
        tag: str = "",
        limit: int = 8,
    ) -> list[MemeEntry]:
        tokens = _query_tokens(query)
        if not tokens:
            return []
        scored: list[tuple[int, str, str, MemeEntry]] = []
        for entry, caption, keywords, tags, pack, file_name in self._index:
            if tag and not self._tag_matches(entry, tag):
                continue
            score = self._score(
                (caption, keywords, tags, pack, file_name), tokens
            )
            if score > 0:
                scored.append(
                    (score, entry.pack_id, str(entry.path), entry)
                )
        scored.sort(key=lambda row: (-row[0], row[1], row[2]))
        return [row[3] for row in scored[: max(1, limit)]]

    def _by_tag(self, tag: str, limit: int) -> list[MemeEntry]:
        if not _normalize(tag):
            return []
        return [
            entry for entry in self._entries if self._tag_matches(entry, tag)
        ][: max(1, limit)]

    def pick(
        self,
        query: str = "",
        *,
        tag: str = "",
        limit: int = 8,
    ) -> MemeEntry | None:
        """Pick a hit, with a small random pool for chat variety."""
        query = str(query or "").strip()
        if query:
            hits = self.search(query, tag=tag, limit=limit)
        elif tag:
            # Tag-only picks are used for mood matching; sample the whole
            # tag rather than always the first few entries.
            hits = self._by_tag(tag, max(1, len(self._entries)))
            if not hits:
                return None
            return self._rng.choice(hits)
        else:
            return None
        if not hits:
            if query and tag:
                hits = self._by_tag(tag, limit)
            else:
                return None
        if not hits:
            return None
        pool = hits[: min(3, len(hits))]
        return self._rng.choice(pool)
