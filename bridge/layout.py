from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import replace
from difflib import SequenceMatcher

from bridge.models import Direction, OcrRow, ParsedMessage, ParsedQuote

_WHITESPACE_RE = re.compile(r"[\s​-‍﻿]+")
_MEMBER_COUNT_RE = re.compile(r"[（(]\s*\d+\s*[)）]\s*$")
_TIMESTAMP_RE = re.compile(r"^\d{1,2}:\d{2}[.。·,，、]*$")
_SIDEBAR_TIME_RE = re.compile(
    r"[.。·:：\s]*"
    r"(?:"
    r"昨天(?:\s*\d{1,2}[:：]\d{2})?|"
    r"前天(?:\s*\d{1,2}[:：]\d{2})?|"
    r"星期[一二三四五六日天]|周[一二三四五六日天]|"
    r"(?:上午|下午|凌晨|早上|晚上|中午)?\s*\d{1,2}[:：]\d{2}|"
    r"\d{1,2}月\d{1,2}日|"
    r"\d{1,4}[/-]\d{1,2}(?:[/-]\d{1,2})?"
    r")\s*$"
)
_SIDEBAR_MENTION_RE = re.compile(
    r"^\s*[\[［]\s*有人@我\s*[\]］]\s*"
)
_SYSTEM_MARKERS = (
    "修改群名",
    "加入了群聊",
    "移出群聊",
    "撤回了一条消息",
    "以上是打招呼的内容",
    "回到引用位置",
    "跳转到最新消息",
)

TITLE_HEIGHT_RATIO = 0.10
INPUT_AREA_RATIO = 0.76
OUTGOING_MIN_X_RATIO = 0.20
QUOTE_TRUNCATION_CHARS = 30
PLACEHOLDER_SENDER = "群成员"
SENDER_LABEL_MAX_LENGTH = 20
SENDER_LABEL_MAX_GAP = 80.0
SENDER_LABEL_MIN_BOTTOM_GAP = 4.0
SENDER_LABEL_MIN_OFFSET = -65.0
SENDER_LABEL_MAX_OFFSET = -10.0
SENDER_LABEL_MAX_HEIGHT = 40.0
_QUOTE_LABEL_RE = re.compile(r"^\s*([^:：\n]{1,20})\s*[:：]\s*(.*)$", re.S)
_ELLIPSIS_ENDINGS = ("…", "...", "⋯", "..")


def normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return _WHITESPACE_RE.sub("", normalized)


def normalize_sender(text: str) -> str:
    normalized = normalize_text(text)
    while normalized and unicodedata.category(normalized[-1])[0] in {
        "P",
        "S",
    }:
        normalized = normalized[:-1]
    return normalized


def is_mentionable_sender(sender: str) -> bool:
    name = sender.strip()
    return bool(name) and name != PLACEHOLDER_SENDER


def sender_matches(expected: str, observed: str) -> bool:
    left = normalize_sender(expected)
    right = normalize_sender(observed)
    if not left or not right:
        return False
    if left == right or left in right or right in left:
        return True
    if min(len(left), len(right)) < 3:
        return False
    return SequenceMatcher(None, left, right).ratio() >= 0.8


def sender_is_bot(
    sender: str, nickname: str, aliases: Sequence[str] = ()
) -> bool:
    observed = normalize_sender(sender)
    if not observed:
        return False
    for target in (nickname, *aliases):
        expected = normalize_sender(target)
        if not expected:
            continue
        if observed == expected:
            return True
        if min(len(observed), len(expected)) >= 3 and (
            SequenceMatcher(None, observed, expected).ratio() >= 0.8
        ):
            return True
    return False


def _similar_sender(left: str, right: str) -> bool:
    if min(len(left), len(right)) < 3:
        return False
    return SequenceMatcher(None, left, right).ratio() >= 0.8


def canonical_sender(name: str, known: Sequence[str]) -> str:
    raw = str(name).strip()
    target = normalize_sender(raw)
    if not target:
        return raw
    canonical: list[tuple[str, str]] = []
    for item in known:
        candidate = str(item).strip()
        key = normalize_sender(candidate)
        if not key:
            continue
        if any(key == existing for _, existing in canonical):
            continue
        if any(
            _similar_sender(key, existing)
            for _, existing in canonical
        ):
            continue
        canonical.append((candidate, key))
    for candidate, key in canonical:
        if key == target:
            return candidate
    best: tuple[float, str] | None = None
    for candidate, key in canonical:
        if not _similar_sender(target, key):
            continue
        ratio = SequenceMatcher(None, target, key).ratio()
        if best is None or ratio > best[0]:
            best = (ratio, candidate)
    if best is None:
        return raw
    return best[1]


def canonical_member_alias(
    name: str, alias_groups: Sequence[Sequence[str]]
) -> str:
    """Map any configured alias to the group's canonical member name."""
    target = normalize_sender(name)
    if not target:
        return name
    for group in alias_groups:
        names = tuple(
            str(alias).strip()
            for alias in group
            if str(alias).strip()
        )
        if any(normalize_sender(alias) == target for alias in names):
            return names[0]
    return name


def mentions_bot(
    text: str, nickname: str, aliases: Sequence[str] = ()
) -> bool:
    normalized = normalize_text(text)
    for target in (nickname, *aliases):
        target_normalized = normalize_text(target).lstrip("@")
        if target_normalized and f"@{target_normalized}" in normalized:
            return True
    return False


_MENTION_GAP = r"[\s​-‍﻿]*"


def _mention_pattern(target: str) -> re.Pattern[str] | None:
    normalized = normalize_text(target).lstrip("@")
    if not normalized:
        return None
    return re.compile(
        "@" + _MENTION_GAP + _MENTION_GAP.join(map(re.escape, normalized)),
        re.IGNORECASE,
    )


def strip_bot_mentions(
    text: str, nickname: str, aliases: Sequence[str] = ()
) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    for target in (nickname, *aliases):
        pattern = _mention_pattern(target)
        if pattern is not None:
            normalized = pattern.sub("", normalized)
    return normalized.strip()


def has_mention_content(
    text: str, nickname: str, aliases: Sequence[str] = ()
) -> bool:
    return bool(normalize_text(strip_bot_mentions(text, nickname, aliases)))


def split_quote_label(text: str) -> tuple[str, str] | None:
    match = _QUOTE_LABEL_RE.match(text)
    if match is None:
        return None
    sender = match.group(1).strip()
    if not sender:
        return None
    return sender, match.group(2).strip()


def _quote_is_truncated(text: str) -> bool:
    compact = normalize_text(text)
    if not compact:
        return False
    if compact.endswith(_ELLIPSIS_ENDINGS):
        return True
    if compact.endswith(".") and len(compact) >= 10:
        return True
    return len(compact) >= QUOTE_TRUNCATION_CHARS


def normalize_group_name(title: str) -> str:
    normalized = unicodedata.normalize("NFKC", title).strip()
    normalized = _MEMBER_COUNT_RE.sub("", normalized)
    normalized = _WHITESPACE_RE.sub("", normalized)
    while normalized and unicodedata.category(normalized[-1])[0] in {"P", "S"}:
        normalized = normalized[:-1]
    return normalized


def _strip_sidebar_time(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).strip()
    return _SIDEBAR_TIME_RE.sub("", normalized).strip()


def sidebar_chat_matches(row_text: str, title: str) -> bool:
    target = normalize_group_name(title)
    if not target:
        return False
    return normalize_group_name(_strip_sidebar_time(row_text)) == target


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


def sidebar_preview(
    rows: Sequence[OcrRow],
    title: str,
    image_width: float,
    image_height: float,
    chat_pane_x_ratio: float,
) -> str:
    chat_left = image_width * chat_pane_x_ratio
    sidebar = [
        row for row in rows if row.x < chat_left and row.text.strip()
    ]
    title_row = next(
        (
            row
            for row in sorted(sidebar, key=lambda item: item.y)
            if sidebar_chat_matches(row.text, title)
        ),
        None,
    )
    if title_row is None:
        return ""
    candidates = [
        row
        for row in sidebar
        if title_row.y + 15 <= row.y <= title_row.y + 80
        and row.x >= title_row.x - 20
    ]
    if not candidates:
        return ""
    preview_row = min(candidates, key=lambda item: item.y)
    text = _SIDEBAR_MENTION_RE.sub("", preview_row.text.strip())
    for separator in ("：", ":"):
        if separator in text:
            name, _, rest = text.partition(separator)
            if len(name) <= 20 and rest.strip():
                text = rest.strip()
                break
    return text.rstrip("…⋯.。 ").strip()


def find_sidebar_chat_row(
    rows: Sequence[OcrRow],
    title: str,
    image_width: float,
    chat_pane_x_ratio: float,
) -> OcrRow | None:
    chat_left = image_width * chat_pane_x_ratio
    normalized_title = normalize_group_name(title)
    if not normalized_title:
        return None
    candidates = [
        row
        for row in rows
        if row.x < chat_left
        and row.text.strip()
        and sidebar_chat_matches(row.text, normalized_title)
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda row: (row.y, row.x))


def preview_is_stale(
    preview: str, messages: Sequence[ParsedMessage]
) -> bool:
    content = normalize_text(preview)
    if (
        len(content) < 2
        or content.startswith("[")
        or content.startswith("［")
    ):
        return False
    probes = [content]
    parts = [
        part
        for part in re.split(r"…|⋯|\.{2,}", content)
        if part
    ]
    if len(parts) > 1 and len(parts[0]) >= 2:
        probes.append(parts[0])
    visible = [
        normalize_text(message.text)
        for message in messages
        if message.text.strip()
    ]
    for message in messages:
        if (
            message.quote is not None
            and message.quote.text.strip()
        ):
            visible.append(normalize_text(message.quote.text))
    if not visible:
        return True
    return not any(
        probe in text or text in probe
        for probe in probes
        for text in visible
    )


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


def pick_sender_label(
    rows: Sequence[OcrRow],
    *,
    bubble_x: float,
    bubble_y: float,
    bubble_h: float,
) -> str | None:
    candidates: list[OcrRow] = []
    max_height = max(SENDER_LABEL_MAX_HEIGHT, bubble_h * 1.2)
    for row in rows:
        text = row.text.strip()
        if not text or len(text) > SENDER_LABEL_MAX_LENGTH:
            continue
        if "\n" in text or text.startswith(("@", "＠")):
            continue
        if ":" in text or "：" in text:
            continue
        if _is_noise(row):
            continue
        offset = row.x - bubble_x
        if offset < SENDER_LABEL_MIN_OFFSET or offset > SENDER_LABEL_MAX_OFFSET:
            continue
        if row.y < bubble_y - SENDER_LABEL_MAX_GAP:
            continue
        if row.y + row.h > bubble_y - SENDER_LABEL_MIN_BOTTOM_GAP:
            continue
        if row.h > max_height:
            continue
        candidates.append(row)
    if not candidates:
        return None
    return max(candidates, key=lambda row: row.y).text.strip()


def _quote_from_block(
    block: Sequence[tuple[OcrRow, str | None]],
    is_muted: Callable[[OcrRow], bool] | None,
) -> ParsedQuote | None:
    if is_muted is None:
        return None
    rows = tuple(row for row, _ in block)
    if not rows or not all(is_muted(row) for row in rows):
        return None
    split = split_quote_label(rows[0].text)
    if split is None:
        return None
    sender, first_content = split
    lines: list[str] = []
    if first_content:
        lines.append(first_content)
    for row in rows[1:]:
        text = row.text.strip()
        if text:
            lines.append(text)
    quote_text = "\n".join(lines)
    return ParsedQuote(
        sender=sender,
        text=quote_text,
        truncated=(
            _quote_is_truncated(quote_text) if quote_text else False
        ),
        has_image_hint=not quote_text.strip(),
        label_row=rows[0],
        rows=rows,
    )


def parse_messages(
    rows: Sequence[OcrRow],
    image_width: float,
    image_height: float,
    group: str,
    chat_pane_x_ratio: float,
    title_height_ratio: float = TITLE_HEIGHT_RATIO,
    input_y_ratio: float = INPUT_AREA_RATIO,
    is_muted: Callable[[OcrRow], bool] | None = None,
    known_sender_names: Sequence[str] = (),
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
    known_sender_keys = {
        normalize_sender(name)
        for name in known_sender_names
        if normalize_sender(name)
    }

    def is_sender_candidate(index: int) -> bool:
        if index + 1 >= len(filtered):
            return False
        row, nxt = filtered[index], filtered[index + 1]
        if len(row.text.strip()) > 20:
            return False
        top_gap = nxt.y - row.y
        x_offset = nxt.x - row.x
        if 0 < top_gap <= SENDER_LABEL_MAX_GAP and (
            15 <= x_offset <= 60
        ):
            return True
        # A long image may have no OCR text until a watermark near its
        # bottom. In that case the sender label is far above the next text
        # row, but a known member name still identifies it safely.
        return (
            normalize_sender(row.text) in known_sender_keys
            and top_gap > SENDER_LABEL_MAX_GAP
            and row.x < chat_left + 0.55 * chat_width
        )

    entries: list[tuple[OcrRow, str | None]] = []
    pending_sender: str | None = None
    index = 0
    while index < len(filtered):
        if pending_sender is None and is_sender_candidate(index):
            pending_sender = filtered[index].text.strip()
            index += 1
            continue
        entries.append((filtered[index], pending_sender))
        pending_sender = None
        index += 1

    if not entries:
        return []

    muted_by_row = (
        {id(row): bool(is_muted(row)) for row, _ in entries}
        if is_muted is not None
        else None
    )
    blocks: list[list[tuple[OcrRow, str | None]]] = []
    current = [entries[0]]
    for entry in entries[1:]:
        previous_row = current[-1][0]
        row, sender = entry
        gap = row.y - previous_row.y
        same_x = abs(row.x - previous_row.x) <= 40
        # Muted rows are quote cards. The usual start-to-start gap test can
        # miss the boundary when the quote line is taller than the message
        # line (seen live: a 64px gap against a 69px threshold), so split
        # whenever the muted state changes as well.
        if (
            sender is not None
            or gap > 1.8 * max(previous_row.h, row.h)
            or not same_x
            or (
                muted_by_row is not None
                and muted_by_row[id(previous_row)]
                != muted_by_row[id(row)]
            )
        ):
            blocks.append(current)
            current = [entry]
        else:
            current.append(entry)
    blocks.append(current)

    messages: list[ParsedMessage] = []
    for block in blocks:
        quote = _quote_from_block(block, is_muted)
        if quote is not None:
            if messages:
                messages[-1] = replace(messages[-1], quote=quote)
            continue
        first_row, sender = block[0]
        direction = _block_direction(block, chat_left, chat_width)
        text = "\n".join(row.text.strip() for row, _ in block)
        if direction == "out":
            sender = ""
        elif not sender:
            sender = PLACEHOLDER_SENDER
        last_row = block[-1][0]
        messages.append(
            ParsedMessage(
                group=group,
                sender=sender,
                text=text,
                direction=direction,
                order=len(messages),
                y=first_row.y,
                x=first_row.x,
                w=first_row.w,
                h=first_row.h,
                bottom=last_row.y + last_row.h,
            )
        )
    return messages
