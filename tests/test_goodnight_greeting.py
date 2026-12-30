from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path

from core.goodnight_greeting import GoodnightGreetingGate
from core.morning_greeting import (
    AUTHOR_NAME,
    load_greeting_book,
)
from transport.base import Message

ROOT = Path(__file__).resolve().parents[1]


class RecordingLogger:
    def info(self, *args, **kwargs) -> None:
        pass

    def warning(self, *args, **kwargs) -> None:
        pass

    def exception(self, *args, **kwargs) -> None:
        pass


class FakeProfiles:
    def preferred_name(self, group: str, sender: str) -> str:
        return {
            "1.5的小黄车": "7姐",
            "我是小学生": "H姐",
        }.get(sender, sender)


def make_gate(tmp_path, *, seed=7):
    book = load_greeting_book(
        ROOT / "prompts" / "morning_greeting.json"
    )
    assert book is not None
    return GoodnightGreetingGate(
        book=book,
        profile_store=FakeProfiles(),
        state_path=tmp_path / "goodnight_state.json",
        logger=RecordingLogger(),
        rng=random.Random(seed),
    )


def greeting_message(
    sender: str = "1.5的小黄车",
    text: str = "晚安",
    *,
    is_at_me: bool = False,
) -> Message:
    return Message(
        group="今年一起发大财",
        sender=sender,
        text=text,
        is_at_me=is_at_me,
        msg_ref="ref-1",
    )


def test_goodnight_window_boundaries(tmp_path):
    gate = make_gate(tmp_path / "before")
    assert (
        gate.consider(
            greeting_message(),
            now=datetime(2026, 4, 22, 23, 29, 59),
        )
        is None
    )
    gate = make_gate(tmp_path / "start")
    assert (
        gate.consider(
            greeting_message(),
            now=datetime(2026, 4, 22, 23, 30, 0),
        )
        is not None
    )
    gate = make_gate(tmp_path / "last")
    assert (
        gate.consider(
            greeting_message(),
            now=datetime(2026, 4, 22, 23, 59, 59),
        )
        is not None
    )
    gate = make_gate(tmp_path / "after")
    assert (
        gate.consider(
            greeting_message(),
            now=datetime(2026, 4, 23, 0, 0, 0),
        )
        is None
    )


def test_goodnight_format_ignores_holiday(tmp_path):
    gate = make_gate(tmp_path, seed=7)
    greeting = gate.consider(
        greeting_message(),
        now=datetime(2026, 4, 22, 23, 31),
    )
    assert greeting is not None
    lines = greeting.text.splitlines()
    assert lines[0] == "小齐哥向7姐道晚安～"
    assert lines[1].startswith("“")
    assert lines[1].endswith(f"”——{AUTHOR_NAME}")
    assert lines[2] == "7姐早点睡吧，别熬夜了～"
    assert len(lines) == 3
    assert "地球日" not in greeting.text
    assert greeting.recipient == "7姐"
    assert greeting.quote


def test_at_bot_message_does_not_consume_first_speaker_slot(tmp_path):
    gate = make_gate(tmp_path)
    assert (
        gate.consider(
            greeting_message(is_at_me=True),
            now=datetime(2026, 4, 22, 23, 30),
        )
        is None
    )
    greeting = gate.consider(
        greeting_message("我是小学生"),
        now=datetime(2026, 4, 22, 23, 32),
    )
    assert greeting is not None
    assert greeting.recipient == "H姐"


def test_goodnight_only_once_per_group_per_day_across_restarts(
    tmp_path,
):
    gate = make_gate(tmp_path)
    first = gate.consider(
        greeting_message(),
        now=datetime(2026, 4, 22, 23, 30),
    )
    assert first is not None
    assert (
        gate.consider(
            greeting_message("我是小学生"),
            now=datetime(2026, 4, 22, 23, 35),
        )
        is None
    )
    restarted = make_gate(tmp_path)
    assert (
        restarted.consider(
            greeting_message("我是小学生"),
            now=datetime(2026, 4, 22, 23, 40),
        )
        is None
    )
    next_day = restarted.consider(
        greeting_message("我是小学生"),
        now=datetime(2026, 4, 23, 23, 31),
    )
    assert next_day is not None
    assert (tmp_path / "goodnight_state.json").exists()


def test_unknown_placeholder_sender_is_skipped(tmp_path):
    gate = make_gate(tmp_path)
    assert (
        gate.consider(
            greeting_message("群成员"),
            now=datetime(2026, 4, 22, 23, 30),
        )
        is None
    )
    greeting = gate.consider(
        greeting_message("我是小学生"),
        now=datetime(2026, 4, 22, 23, 31),
    )
    assert greeting is not None
    assert greeting.recipient == "H姐"
