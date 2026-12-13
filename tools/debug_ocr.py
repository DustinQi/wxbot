#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from bridge.capture import capture_window_image, image_size
from bridge.layout import parse_group_title, parse_messages
from bridge.ocr import recognize
from bridge.window import find_wechat_window
from config import load_config


def main() -> int:
    load_dotenv()
    try:
        config = load_config(os.environ)
    except Exception as exc:
        print("配置错误:", exc)
        return 1

    window = find_wechat_window()
    if window is None:
        print("未找到微信窗口")
        return 1

    image = capture_window_image(window.window_id)
    rows = recognize(image)
    width, height = image_size(image)
    print("窗口:", window)
    print("图像:", width, height)
    for row in rows:
        print(
            "%7.1f %7.1f %7.1f %6.1f  %s"
            % (row.x, row.y, row.w, row.h, row.text)
        )

    title = parse_group_title(
        rows, width, height, config.chat_pane_x_ratio
    )
    print("群名:", title)
    for message in parse_messages(
        rows, width, height, title, config.chat_pane_x_ratio
    ):
        print(
            "MSG",
            message.order,
            message.direction,
            message.sender,
            repr(message.text),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
