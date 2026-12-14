#!/usr/bin/env python3
"""Scan the current WeChat group's member list into a local roster.

WARNING: this drives the WeChat UI (opens group info, clicks member avatars).
Stop the running bot before scanning; the scan can take 30-60 seconds and
will miss messages while the chat view is covered.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from AppKit import NSRunningApplication, NSScreen
from Quartz import (
    CGEventCreateKeyboardEvent,
    CGEventCreateMouseEvent,
    CGEventPost,
    kCGHIDEventTap,
    kCGEventLeftMouseDown,
    kCGEventLeftMouseUp,
    kCGMouseButtonLeft,
)

from bridge.capture import capture_region_image, capture_window_image, image_size
from bridge.ocr import recognize
from bridge.window import find_wechat_window
from config import load_config
from core.roster import (
    extract_card_name,
    member_cells,
    save_roster,
)

BUNDLE = "com.tencent.xinWeChat"


def activate() -> None:
    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE)
    if apps:
        apps[0].activateWithOptions_(1)


def click(x: float, y: float) -> None:
    down = CGEventCreateMouseEvent(
        None, kCGEventLeftMouseDown, (x, y), kCGMouseButtonLeft
    )
    up = CGEventCreateMouseEvent(
        None, kCGEventLeftMouseUp, (x, y), kCGMouseButtonLeft
    )
    CGEventPost(kCGHIDEventTap, down)
    time.sleep(0.05)
    CGEventPost(kCGHIDEventTap, up)


def press_escape(times: int = 1) -> None:
    for _ in range(times):
        for flag in (True, False):
            event = CGEventCreateKeyboardEvent(None, 53, flag)
            CGEventPost(kCGHIDEventTap, event)
            time.sleep(0.03)
        time.sleep(0.2)


def capture_rows(window):
    image = capture_window_image(window.window_id)
    rows = recognize(image)
    width, height = image_size(image)
    return rows, width, height


def actions_button(rows, width, height):
    candidates = [
        row
        for row in rows
        if row.x > 0.85 * width
        and row.y < 0.12 * height
        and ("•" in row.text or "…" in row.text or "..." in row.text)
    ]
    return max(candidates, key=lambda row: row.w) if candidates else None


def click_row(window, row, width, height) -> None:
    x = window.x + (row.x + row.w / 2) * window.width / width
    y = window.y + (row.y + row.h / 2) * window.height / height
    click(x, y)


def ensure_panel_open(window):
    for _ in range(3):
        rows, width, height = capture_rows(window)
        if any("搜索群成员" in row.text for row in rows) or any(
            "查看更多" in row.text for row in rows
        ):
            return rows, width, height
        button = actions_button(rows, width, height)
        if button is not None:
            click_row(window, button, width, height)
        else:
            click(
                window.x + 0.958 * window.width,
                window.y + 0.044 * window.height,
            )
        time.sleep(2.0)
    return capture_rows(window)


def close_panel(window) -> None:
    press_escape(3)
    time.sleep(0.5)
    rows, width, height = capture_rows(window)
    if any("搜索群成员" in row.text for row in rows):
        button = actions_button(rows, width, height)
        if button is not None:
            click_row(window, button, width, height)
        else:
            click(
                window.x + 0.958 * window.width,
                window.y + 0.044 * window.height,
            )
        time.sleep(1.0)
        rows, width, height = capture_rows(window)
    if any("搜索群成员" in row.text for row in rows):
        click(
            window.x + 0.35 * window.width,
            window.y + 0.5 * window.height,
        )
        time.sleep(0.5)


def scan(group: str, roster_dir: str, max_members: int, debug: bool) -> int:
    config = load_config(os.environ)
    window = find_wechat_window()
    if window is None:
        print("未找到微信窗口")
        return 1

    activate()
    time.sleep(0.5)
    rows, width, height = ensure_panel_open(window)
    if not any("查看更多" in row.text for row in rows):
        print("群信息面板没有打开，请确认微信窗口停在目标群")
        close_panel(window)
        return 1

    more = next(row for row in rows if "查看更多" in row.text)
    click_row(window, more, width, height)
    time.sleep(1.0)

    rows, width, height = capture_rows(window)
    cells = member_cells(rows, width, height)
    print(f"发现 {len(cells)} 个成员格子，开始逐个读取资料卡")
    if debug:
        for cell in cells:
            print("cell:", cell.text, cell.x, cell.y)

    frame = NSScreen.mainScreen().frame()
    screen_w = float(frame.size.width)
    screen_h = float(frame.size.height)
    names: list[str] = []
    for index, cell in enumerate(cells[:max_members], start=1):
        avatar_x = window.x + (cell.x + cell.w / 2) * window.width / width
        avatar_y = window.y + (cell.y - 45) * window.height / height
        click(avatar_x, avatar_y)
        time.sleep(0.9)

        full_image = capture_region_image(0, 0, screen_w, screen_h)
        full_rows = recognize(full_image)
        full_width, full_height = image_size(full_image)
        name = extract_card_name(
            full_rows,
            window,
            screen_w,
            screen_h,
            full_width,
            full_height,
        )
        if name and name != config.bot_nickname and name not in names:
            names.append(name)
            print(f"[{index}/{len(cells)}] {cell.text} -> {name}")
        elif debug:
            print(f"[{index}/{len(cells)}] {cell.text} -> (skip) {name!r}")
        press_escape(2)
        time.sleep(0.3)

    close_panel(window)
    path = save_roster(roster_dir, group, names)
    print(f"roster: {path} ({len(names)} members)")
    for name in names:
        print(" -", name)
    return 0 if names else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan the current WeChat group member list."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    scan_parser = sub.add_parser("scan")
    scan_parser.add_argument("--group", required=True)
    scan_parser.add_argument(
        "--roster-dir", default="runtime/rosters"
    )
    scan_parser.add_argument("--max-members", type=int, default=30)
    scan_parser.add_argument("--debug", action="store_true")
    args = parser.parse_args(argv)

    load_dotenv(".env")
    if args.command == "scan":
        return scan(
            args.group,
            args.roster_dir,
            args.max_members,
            args.debug,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
