#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from bridge.layout import normalize_text
from config import load_config
from core.collector import ChatCollector
from core.learning_state import LearningState, group_key
from core.profiles import ProfileStore, parse_profile_seed

_LINE_RE = re.compile(
    r"^\s*(?:\[(?P<bracket>[^\]]+)\]|(?P<name>[^:：]+)[:：])\s*(?P<text>.*)$"
)


def _runtime(config):
    state = LearningState("runtime/learning_state.json")
    store = ProfileStore(
        config.profile_dir,
        config.profile_max_facts,
        config.profile_max_chars,
    )
    return state, store


def cmd_list(args, config) -> int:
    _, store = _runtime(config)
    data = store.load(args.group)
    members = data.get("members", {})
    if not members:
        print("(无画像)")
        return 0
    for name, member in members.items():
        facts = len(member.get("facts", []))
        summary = member.get("summary", "")
        print(f"{name}\t{facts} facts\t{summary}")
    return 0


def cmd_show(args, config) -> int:
    _, store = _runtime(config)
    members = store.load(args.group).get("members", {})
    target = normalize_text(args.member)
    name = next(
        (
            candidate
            for candidate in members
            if normalize_text(candidate) == target
        ),
        None,
    )
    if name is None:
        print(f"未找到成员: {args.member}")
        return 1
    member = members[name]
    print(f"# {name}")
    print(member.get("summary", "") or "(无 summary)")
    for fact in member.get("facts", []):
        print(
            f"- {fact.get('text', '')} "
            f"(confidence={fact.get('confidence', '?')}, "
            f"last_seen={fact.get('last_seen', '?')})"
        )
        if fact.get("evidence"):
            print(f"  证据: {fact['evidence']}")
    return 0


def _remove_path(path: Path) -> int:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
        return 1
    if path.exists():
        path.unlink(missing_ok=True)
        return 1
    return 0


def cmd_reset(args, config) -> int:
    state, _ = _runtime(config)
    if args.all:
        groups = sorted(state.all_groups())
        for path in Path(config.profile_dir).glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            group = data.get("group")
            if isinstance(group, str) and group and group not in groups:
                groups.append(group)
    else:
        groups = [args.group]

    removed = 0
    for group in groups:
        key = group_key(group)
        removed += _remove_path(
            Path(config.profile_dir) / f"{key}.json"
        )
        removed += _remove_path(Path(config.chat_log_dir) / key)
        removed += _remove_path(Path(config.style_dir) / key)
        state.clear_group(group)

    if args.all:
        state.clear_all()
        for base in (
            Path(config.chat_log_dir),
            Path(config.style_dir),
        ):
            if base.is_dir():
                for child in base.iterdir():
                    removed += _remove_path(child)
        for path in Path(config.profile_dir).glob("*.json"):
            removed += _remove_path(path)

    if args.include_corpus:
        removed += _remove_path(Path(config.style_corpus_dir))

    scope = "all groups" if args.all else f"group {args.group}"
    print(f"removed {removed} learning artifacts for {scope}")
    return 0


def cmd_import(args, config) -> int:
    if args.format != "text":
        print("v1 只支持 --format=text")
        return 1
    if not config.learning_store_chat_log:
        print("导入需要 LEARNING_STORE_CHAT_LOG=true")
        return 1

    state = LearningState("runtime/learning_state.json")
    collector = ChatCollector(
        store_chat_log=True,
        chat_log_dir=config.chat_log_dir,
        excluded_members=config.learning_excluded_members,
        max_messages=config.learning_max_messages,
        retention_days=config.learning_retention_days,
        state=state,
        logger=logging.getLogger("profiles"),
    )
    try:
        text = Path(args.path).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"读取失败: {exc}")
        return 1

    count = 0
    for line in text.splitlines():
        match = _LINE_RE.match(line)
        if match is None:
            continue
        name = (match.group("bracket") or match.group("name") or "").strip()
        content = (match.group("text") or "").strip()
        if name and content:
            collector.append(args.group, name, content)
            count += 1

    print(f"imported {count} messages into group {args.group}")
    return 0 if count else 1


def cmd_seed(args, config) -> int:
    try:
        text = Path(args.file).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"读取失败: {exc}")
        return 1
    entries = parse_profile_seed(text)
    if not entries:
        print("没有解析到成员段落（需要 ## 昵称 + - 字段）")
        return 1

    _, store = _runtime(config)
    extracted = {
        "members": {
            entry["name"]: {
                "summary": entry["summary"],
                "summary_manual": True,
                "facts": entry["facts"],
            }
            for entry in entries
        }
    }
    store.merge(args.group, extracted)
    facts = sum(len(entry["facts"]) for entry in entries)
    print(
        f"seeded {len(entries)} members, {facts} facts into {args.group}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect and reset wxbot learning data."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="list members and fact counts")
    p_list.add_argument("--group", required=True)
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="show one member profile")
    p_show.add_argument("--group", required=True)
    p_show.add_argument("--member", required=True)
    p_show.set_defaults(func=cmd_show)

    p_reset = sub.add_parser(
        "reset", help="delete learning data for a group or all groups"
    )
    scope = p_reset.add_mutually_exclusive_group(required=True)
    scope.add_argument("--group")
    scope.add_argument("--all", action="store_true")
    p_reset.add_argument("--include-corpus", action="store_true")
    p_reset.set_defaults(func=cmd_reset)

    p_import = sub.add_parser(
        "import", help="import line-based chat text into the chat log"
    )
    p_import.add_argument("--group", required=True)
    p_import.add_argument("--format", default="text", choices=["text"])
    p_import.add_argument("path")
    p_import.set_defaults(func=cmd_import)

    p_seed = sub.add_parser(
        "seed", help="import manual member introductions markdown"
    )
    p_seed.add_argument("--group", required=True)
    p_seed.add_argument(
        "--file", default="runtime/profile_seed.md"
    )
    p_seed.set_defaults(func=cmd_seed)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    load_dotenv(".env")
    config = load_config(os.environ)
    return args.func(args, config)


if __name__ == "__main__":
    sys.exit(main())
