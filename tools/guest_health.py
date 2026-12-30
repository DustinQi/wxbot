#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import socket
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from bridge.capture import capture_window_image, image_size
from bridge.layout import parse_group_title
from bridge.ocr import recognize
from bridge.window import find_wechat_window
from config import load_config
from core.health import health_error
from core.tcc_permissions import system_events_authorized


def network_ok() -> bool:
    try:
        with socket.create_connection(("223.5.5.5", 443), timeout=4):
            return True
    except OSError:
        return False


def bot_running() -> bool:
    try:
        pid = int((ROOT / "runtime" / "wxbot.lock").read_text().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def main() -> int:
    load_dotenv(ROOT / ".env")
    group_title = ""
    row_count = 0
    window_found = False
    detail = ""
    try:
        config = load_config(os.environ)
        window = find_wechat_window()
        window_found = window is not None
        if window is not None:
            image = capture_window_image(window.window_id)
            if image is not None:
                rows = recognize(image)
                row_count = len(rows)
                width, height = image_size(image)
                group_title = parse_group_title(
                    rows, width, height, config.chat_pane_x_ratio
                )
    except Exception as exc:  # noqa: BLE001 - health check must report, not crash
        detail = str(exc)

    err = detail or health_error(
        network_ok=network_ok(),
        bot_running=bot_running(),
        window_found=window_found,
        row_count=row_count,
        group_title=group_title,
        allowed_groups=config.allowed_groups if "config" in locals() else (),
        allowed_aliases=(
            config.allowed_group_aliases if "config" in locals() else ()
        ),
    )
    payload = {
        "ok": err is None,
        "error": err,
        "group": group_title,
        "rows": row_count,
        "system_events_authorized": system_events_authorized(),
        "ts": datetime.now().isoformat(),
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if err is None else 1


if __name__ == "__main__":
    sys.exit(main())
