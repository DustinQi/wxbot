#!/usr/bin/env python3
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from config import load_config
from core.deepseek import DeepSeekClient
from core.style import (
    distill_style,
    parse_group_corpus,
    write_style_profile,
)


def corpus_paths(raw_paths: list[str]) -> list[Path]:
    paths: list[Path] = []
    for raw in raw_paths:
        path = Path(raw)
        if path.is_dir():
            paths.extend(
                candidate
                for candidate in sorted(path.rglob("*"))
                if candidate.suffix.lower() in {".txt", ".md"}
            )
        elif path.suffix.lower() in {".txt", ".md"}:
            paths.append(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Distill a group's shared language habits and recent "
            "background into a prompt "
            "reference."
        )
    )
    parser.add_argument("--group", help="group name for the profile")
    parser.add_argument(
        "--corpus",
        action="append",
        help="corpus file or directory (repeatable); default STYLE_CORPUS_DIR",
    )
    parser.add_argument(
        "--assume-primary",
        action="store_true",
        help="把每行语料都当作群聊样本",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print the profile only"
    )
    args = parser.parse_args(argv)

    load_dotenv(".env")
    config = load_config(os.environ)
    group = args.group or config.allowed_groups[0]

    if args.corpus:
        paths = corpus_paths(args.corpus)
    else:
        paths = corpus_paths([config.style_corpus_dir])

    messages: list[str] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"skip {path}: {exc}")
            continue
        if args.assume_primary:
            messages.extend(
                line.strip()
                for line in text.splitlines()
                if line.strip()
            )
        else:
            messages.extend(parse_group_corpus(text))

    if not messages:
        print(
            "没有可用的群聊语料：需要 `昵称: 内容` / `[昵称] 内容`，"
            "或使用 --assume-primary"
        )
        return 1

    client = DeepSeekClient(
        api_key=config.deepseek_api_key,
        model=config.deepseek_model,
        base_url=config.deepseek_base_url,
        logger=logging.getLogger("style"),
    )
    profile = distill_style(
        client,
        messages,
        config.style_corpus_max_chars,
        imitate_users=config.style_imitate_users,
    )
    if not profile:
        print("蒸馏结果为空")
        return 1

    if args.dry_run:
        print(profile)
        return 0

    path = write_style_profile(config.style_dir, group, profile)
    print(f"written: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
