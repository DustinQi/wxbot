from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from bridge.models import Direction, OcrRow, ParsedMessage

_WHITESPACE_RE = re.compile(r"[\s​-‍﻿]+")
_MEMBER_COUNT_RE = re.compile(r"[（(]\s*\d+\s*[)）]\s*$")
_TIMESTAMP_RE = re.compile(r"^\d{1,2}:\d{2}$")
_SYSTEM_MARKERS = (
    "修改群名",
    "加入了群聊",
    "移出群聊",
    "撤回了一条消息",
    "以上是打招呼的内容",
)

TITLE_HEIGHT_RATIO = 0.10
INPUT_AREA_RATIO = 0.76
OUTGOING_MIN_X_RATIO = 0.20


def normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return _WHITESPACE_RE.sub("", normalized)


def mentions_bot(
    text: str, nickname: str, aliases: Sequence[str] = ()
) -> bool:
    normalized = normalize_text(text)
    for target in (nickname, *aliases):
        target_normalized = normalize_text(target).lstrip("@")
        if target_normalized and f"@{target_normalized}" in normalized:
            return True
    return False


def normalize_group_name(title: str) -> str:
    normalized = unicodedata.normalize("NFKC", title).strip()
    normalized = _MEMBER_COUNT_RE.sub("", normalized)
    return _WHITESPACE_RE.sub("", normalized)


def group_allowed(
    title: str, allowed: Sequence[str], aliases: Sequence[str] = ()
) -> bool:
    normalized = normalize_group_name(title)
    if not normalized:
        return False
    candidates = {
        normalize_group_name(name) for name in (*allowed, *aliases)
    }
    candidates.discard("")
    return normalized in candidates


def parse_group_title(
    rows: Sequence[OcrRow],
    image_width: float,
    image_height: float,
    chat_pane_x_ratio: float,
    title_height_ratio: float = 0.10,
) -> str:
    chat_left = image_width * chat_pane_x_ratio
    title_bottom = image_height * title_height_ratio
    candidates = [
        row
        for row in rows
        if row.x >= chat_left and row.y < title_bottom and row.text.strip()
    ]
    if not candidates:
        return ""
    title = min(candidates, key=lambda row: (row.x, row.y)).text
    return normalize_group_name(title)


def _block_direction(
    block: Sequence[tuple[OcrRow, str | None]],
    chat_left: float,
    chat_width: float,
) -> Direction:
    _first_row, sender = block[0]
    if sender is not None:
        return "in"
    min_x = min(row.x for row, _ in block)
    if min_x >= chat_left + OUTGOING_MIN_X_RATIO * chat_width:
        return "out"
    return "in"


def _is_noise(row: OcrRow) -> bool:
    text = row.text.strip()
    if not text:
        return True
    if _TIMESTAMP_RE.fullmatch(text):
        return True
    return any(marker in text for marker in _SYSTEM_MARKERS)


def parse_messages(
    rows: Sequence[OcrRow],
    image_width: float,
    image_height: float,
    group: str,
    chat_pane_x_ratio: float,
    title_height_ratio: float = TITLE_HEIGHT_RATIO,
    input_y_ratio: float = INPUT_AREA_RATIO,
) -> list[ParsedMessage]:
    chat_left = image_width * chat_pane_x_ratio
    chat_width = image_width - chat_left
    top = image_height * title_height_ratio
    bottom = image_height * input_y_ratio

    filtered = [
        row
        for row in rows
        if row.x >= chat_left
        and row.y + row.h > top
        and row.y + row.h <= bottom
        and not _is_noise(row)
    ]
    filtered.sort(key=lambda row: (row.y, row.x))
    if not filtered:
        return []

    def is_sender_candidate(index: int) -> bool:
        if index + 1 >= len(filtered):
            return False
        row, nxt = filtered[index], filtered[index + 1]
        if len(row.text.strip()) > 20:
            return False
        top_gap = nxt.y - row.y
        if not (0 < top_gap <= 80):
            return False
        x_offset = nxt.x - row.x
        return 15 <= x_offset <= 60

    entries: list[tuple[OcrRow, str | None]] = []
    pending_sender: str | None = None
    index = 0
    while index < len(filtered):
        if is_sender_candidate(index):
            pending_sender = filtered[index].text.strip()
            index += 1
            continue
        entries.append((filtered[index], pending_sender))
        pending_sender = None
        index += 1

    if not entries:
        return []

    blocks: list[list[tuple[OcrRow, str | None]]] = []
    current = [entries[0]]
    for entry in entries[1:]:
        previous_row = current[-1][0]
        row, sender = entry
        gap = row.y - previous_row.y
        same_x = abs(row.x - previous_row.x) <= 40
        if (
            sender is not None
            or gap > 1.8 * max(previous_row.h, row.h)
            or not same_x
        ):
            blocks.append(current)
            current = [entry]
        else:
            current.append(entry)
    blocks.append(current)

    messages: list[ParsedMessage] = []
    for order, block in enumerate(blocks):
        first_row, sender = block[0]
        direction = _block_direction(block, chat_left, chat_width)
        text = "\n".join(row.text.strip() for row, _ in block)
        if direction == "out":
            sender = ""
        elif not sender:
            sender = "群成员"
        messages.append(
            ParsedMessage(
                group=group,
                sender=sender,
                text=text,
                direction=direction,
                order=order,
                y=first_row.y,
            )
        )
    return messages
