#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from app import build_monitor, build_sender
from config import load_config
from logging_setup import setup_logging


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--send", metavar="TEXT")
    args = parser.parse_args()

    load_dotenv()
    try:
        config = load_config(os.environ)
    except Exception as exc:
        print("配置错误:", exc)
        return 1
    logger = setup_logging(config.log_dir, config.log_level)

    if args.send:
        ok = build_sender(config, logger).send_text(args.send)
        print("已发送" if ok else "发送失败")
        return 0 if ok else 1

    monitor, _ = build_monitor(config, logger)
    monitor.tick()
    print(
        "完成一次轮询（首次运行只建立基线，不发送；"
        "若机器人正在运行，请勿同时执行本工具）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
