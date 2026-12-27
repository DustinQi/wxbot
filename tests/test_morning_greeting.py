from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path

from core.morning_greeting import (
    AUTHOR_NAME,
    MorningGreetingGate,
    load_greeting_book,
)
from core.profiles import ProfileStore
from transport.base import Message

ROOT = Path(__file__).resolve().parents[1]


class RecordingLogger:
    def __init__(self) -> None:
        self.warnings: list[tuple] = []

    def info(self, *args, **kwargs) -> None:
        pass

    def warning(self, *args, **kwargs) -> None:
        self.warnings.append(args)

    def exception(self, *args, **kwargs) -> None:
        pass


class FakeProfiles:
    def preferred_name(self, group: str, sender: str) -> str:
        return {
            "1.5的小黄车": "7姐",
            "我是小学生": "H姐",
        }.get(sender, sender)


def make_gate(tmp_path, *, clock=None, seed=7):
    book = load_greeting_book(
        ROOT / "prompts" / "morning_greeting.json"
    )
    assert book is not None
    return MorningGreetingGate(
        book=book,
        profile_store=FakeProfiles(),
        state_path=tmp_path / "morning_state.json",
        logger=RecordingLogger(),
        clock=clock or (lambda: datetime(2026, 4, 22, 8, 31)),
        rng=random.Random(seed),
    )


def greeting_message(
    sender: str = "1.5的小黄车",
    text: str = "早",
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


def test_greeting_window_boundaries(tmp_path):
    early = make_gate(tmp_path / "early")
    assert (
        early.consider(
            greeting_message(), now=datetime(2026, 4, 22, 8, 29, 59)
        )
        is None
    )
    late = make_gate(tmp_path / "late")
    assert (
        late.consider(
            greeting_message(), now=datetime(2026, 4, 22, 9, 0, 0)
        )
        is None
    )
    inside = make_gate(tmp_path / "inside")
    assert (
        inside.consider(
            greeting_message(), now=datetime(2026, 4, 22, 8, 30, 0)
        )
        is not None
    )


def test_greeting_format_with_holiday_and_quote(tmp_path):
    gate = make_gate(tmp_path, seed=7)
    greeting = gate.consider(
        greeting_message("1.5的小黄车"), now=datetime(2026, 4, 22, 8, 31)
    )
    assert greeting is not None
    lines = greeting.text.splitlines()
    assert lines[0] == "小齐哥向7姐道早安～"
    assert lines[1] == "今天是世界地球日，请7姐爱护地球"
    assert lines[2].startswith("“")
    assert lines[2].endswith(f"”——{AUTHOR_NAME}")
    assert greeting.recipient == "7姐"
    assert greeting.holiday == "世界地球日"


def test_greeting_omits_holiday_line_on_ordinary_day(tmp_path):
    gate = make_gate(tmp_path)
    greeting = gate.consider(
        greeting_message("我是小学生"), now=datetime(2026, 4, 21, 8, 45)
    )
    assert greeting is not None
    assert greeting.text.splitlines()[0] == "小齐哥向H姐道早安～"
    assert len(greeting.text.splitlines()) == 2
    assert greeting.holiday == ""


def test_at_bot_message_does_not_consume_the_first_speaker_slot(tmp_path):
    gate = make_gate(tmp_path)
    at_message = greeting_message(is_at_me=True)
    assert (
        gate.consider(at_message, now=datetime(2026, 4, 22, 8, 30))
        is None
    )
    greeting = gate.consider(
        greeting_message("我是小学生"),
        now=datetime(2026, 4, 22, 8, 32),
    )
    assert greeting is not None
    assert greeting.recipient == "H姐"


def test_greeting_only_once_per_group_per_day_across_restarts(tmp_path):
    state_path = tmp_path / "morning_state.json"
    gate = make_gate(tmp_path)
    first = gate.consider(
        greeting_message("1.5的小黄车"),
        now=datetime(2026, 4, 22, 8, 30),
    )
    assert first is not None
    assert (
        gate.consider(
            greeting_message("我是小学生"),
            now=datetime(2026, 4, 22, 8, 35),
        )
        is None
    )
    restarted = make_gate(tmp_path)
    assert (
        restarted.consider(
            greeting_message("我是小学生"),
            now=datetime(2026, 4, 22, 8, 40),
        )
        is None
    )
    next_day = restarted.consider(
        greeting_message("我是小学生"),
        now=datetime(2026, 4, 23, 8, 31),
    )
    assert next_day is not None
    assert state_path.exists()


def test_unknown_placeholder_sender_is_skipped(tmp_path):
    gate = make_gate(tmp_path)
    assert (
        gate.consider(
            greeting_message("群成员"),
            now=datetime(2026, 4, 22, 8, 30),
        )
        is None
    )
    greeting = gate.consider(
        greeting_message("我是小学生"),
        now=datetime(2026, 4, 22, 8, 31),
    )
    assert greeting is not None
    assert greeting.recipient == "H姐"


def test_preferred_name_comes_from_profile_alias(tmp_path):
    store = ProfileStore(str(tmp_path / "profiles"), 50, 2000)
    store.merge(
        "g",
        {
            "members": {
                "1.5的小黄车": {
                    "summary": "7姐/阿7，前空姐",
                    "facts": [
                        {"text": "别名/称呼：766（DustinQ 说 766 就是 7 姐）。"},
                        {"text": "别名/称呼：7姐、阿7。"},
                    ],
                },
                "陈大力": {"summary": "江总老婆，善谈开朗", "facts": []},
            }
        },
    )
    assert store.preferred_name("g", "1.5的小黄车") == "7姐"
    assert store.preferred_name("g", "陈大力") == "陈大力"
    assert store.preferred_name("g", "陌生人") == "陌生人"


def test_greeting_book_validation_and_first_holiday_wins(tmp_path):
    path = tmp_path / "book.json"
    path.write_text(
        (
            '{"holidays": ['
            '{"date": "04-22", "name": "主要节日", "line": "今天是主要节日，{name}好"},'
            '{"date": "04-22", "name": "次要节日", "line": "今天是次要节日，{name}好"}'
            '], "quotes": ["一句名言。"]}'
        ),
        encoding="utf-8",
    )
    book = load_greeting_book(path)
    assert book is not None
    holiday = book.holiday_for(datetime(2026, 4, 22).date())
    assert holiday is not None and holiday.name == "主要节日"
    assert book.holiday_for(datetime(2026, 4, 23).date()) is None

    path.write_text('{"holidays": [], "quotes": []}', encoding="utf-8")
    assert load_greeting_book(path, RecordingLogger()) is None


def test_actual_greeting_book_has_example_holiday():
    book = load_greeting_book(
        ROOT / "prompts" / "morning_greeting.json"
    )
    assert book is not None
    holiday = book.holiday_for(datetime(2026, 4, 22).date())
    assert holiday is not None
    assert holiday.line.format(name="7姐") == (
        "今天是世界地球日，请7姐爱护地球"
    )
    assert len(book.quotes) == 50
    assert len(set(book.quotes)) == 50
    assert all(quote.strip() for quote in book.quotes)
