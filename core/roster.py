from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from bridge.layout import normalize_sender
from bridge.models import OcrRow
from bridge.window import WindowInfo
from core.learning_state import group_key

_EXCLUDED_SUBSTRINGS = (
    "搜索群成员",
    "查看更多",
    "收起",
    "添加",
    "群聊名称",
    "群公告",
    "备注",
    "待定活动",
)
_EXCLUDED_EXACT = {"十", "L"}
_CARD_LABELS = (
    "微信号",
    "地区",
    "朋友圈",
    "视频号",
    "添加到通讯录",
    "发消息",
)
_NAME_PREFIX_RE = re.compile(r"^(?:群昵称|昵称)[:：]\s*")
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
_DOTS_RE = re.compile(r"^[•·.…\s]+$")


def member_cells(
    rows: Sequence[OcrRow], width: int, height: int
) -> list[OcrRow]:
    filtered: list[OcrRow] = []
    for row in rows:
        text = row.text.strip()
        if not text:
            continue
        if row.x < 0.735 * width:
            continue
        if not (0.25 * height <= row.y <= 0.78 * height):
            continue
        if any(part in text for part in _EXCLUDED_SUBSTRINGS):
            continue
        if text in _EXCLUDED_EXACT or _DOTS_RE.fullmatch(text):
            continue
        filtered.append(row)

    clusters: list[list[OcrRow]] = []
    for row in sorted(filtered, key=lambda item: (item.y, item.x)):
        if clusters and abs(row.y - clusters[-1][0].y) <= 20:
            clusters[-1].append(row)
        else:
            clusters.append([row])

    cells: list[OcrRow] = []
    for cluster in clusters:
        for row in sorted(cluster, key=lambda item: item.x):
            cells.append(row)
    return cells


def clean_card_name(text: str) -> str:
    cleaned = _NAME_PREFIX_RE.sub("", text.strip())
    cleaned = re.sub(r"[&＆·•。,.，、:：\s]+$", "", cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) < 2:
        return ""
    if _TIME_RE.fullmatch(cleaned):
        return ""
    if any(part in cleaned for part in _EXCLUDED_SUBSTRINGS):
        return ""
    if any(part in cleaned for part in _CARD_LABELS):
        return ""
    return cleaned


def extract_card_name(
    rows: Sequence[OcrRow],
    window: WindowInfo,
    screen_width: float,
    screen_height: float,
    full_width: int,
    full_height: int,
) -> str:
    if screen_width <= 0 or screen_height <= 0:
        return ""
    scale_x = full_width / screen_width
    scale_y = full_height / screen_height
    left = (window.x + 0.5 * window.width) * scale_x
    right = (window.x + window.width) * scale_x
    top = 0.2 * full_height
    bottom = 0.95 * full_height

    regions = [
        row
        for row in rows
        if left <= row.x <= right
        and top <= row.y <= bottom
        and "地区" in row.text
    ]
    if not regions:
        return ""
    region = max(regions, key=lambda row: row.x)

    candidates = [
        row
        for row in rows
        if abs(row.x - region.x) <= 60
        and region.y - 300 <= row.y < region.y - 5
        and left <= row.x <= right
    ]
    for row in sorted(candidates, key=lambda item: item.y, reverse=True):
        name = clean_card_name(row.text)
        if name:
            return name
    return ""


def save_roster(
    roster_dir: str,
    group: str,
    members: Sequence[str],
    now: datetime | None = None,
) -> Path:
    unique: list[str] = []
    seen: set[str] = set()
    for member in members:
        name = str(member).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        unique.append(name)

    directory = Path(roster_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{group_key(group)}.json"
    tmp = path.with_name(f"{path.name}.tmp")
    payload = {
        "group": group,
        "scanned_at": (now or datetime.now()).isoformat(),
        "members": unique,
    }
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp, path)
    return path


def load_roster(roster_dir: str, group: str) -> list[str]:
    path = Path(roster_dir) / f"{group_key(group)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    members = data.get("members") if isinstance(data, dict) else None
    if not isinstance(members, list):
        return []
    return [str(member) for member in members if str(member).strip()]


def render_roster(
    scanned: Sequence[str],
    profiles: dict,
    max_members: int = 30,
) -> str:
    lines: list[str] = []
    seen: set[str] = set()
    profile_by_key = {
        normalize_sender(name): member
        for name, member in profiles.items()
        if isinstance(member, dict)
    }

    def append(name: str, member: dict | None) -> None:
        key = normalize_sender(name)
        if not key or key in seen or len(lines) >= max_members:
            return
        seen.add(key)
        summary = (
            str(member.get("summary", "")).strip()
            if isinstance(member, dict)
            else ""
        )
        lines.append(f"{name}：{summary}" if summary else name)

    for name in scanned:
        append(str(name), profile_by_key.get(normalize_sender(name)))
    for name, member in profiles.items():
        append(str(name), member)
    return "\n".join(lines)
