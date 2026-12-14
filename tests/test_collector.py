from __future__ import annotations

import json
from datetime import datetime

from core.collector import ChatCollector
from core.learning_state import LearningState


class RecordingLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def debug(self, *args, **kwargs) -> None:
        self.calls.append(("debug", args))

    def info(self, *args, **kwargs) -> None:
        self.calls.append(("info", args))

    def warning(self, *args, **kwargs) -> None:
        self.calls.append(("warning", args))


def make_collector(
    tmp_path,
    store: bool = True,
    excluded=(),
    max_messages: int = 100,
    retention_days: int = 180,
    clock=None,
):
    state = LearningState(str(tmp_path / "state.json"))
    return ChatCollector(
        store_chat_log=store,
        chat_log_dir=str(tmp_path / "chat"),
        excluded_members=excluded,
        max_messages=max_messages,
        retention_days=retention_days,
        state=state,
        logger=RecordingLogger(),
        clock=clock or (lambda: datetime(2026, 12, 13, 21, 0)),
    )


def test_append_writes_daily_jsonl(tmp_path):
    collector = make_collector(tmp_path)
    collector.append(
        "bot-test", "DustinQ", "hello", ts=datetime(2026, 12, 13, 21, 0)
    )
    files = list((tmp_path / "chat").rglob("*.jsonl"))
    assert len(files) == 1
    record = json.loads(files[0].read_text(encoding="utf-8").splitlines()[0])
    assert record["text"] == "hello"
    assert record["group"] == "bot-test"
    state = LearningState(str(tmp_path / "state.json"))
    assert state.get_group("bot-test")["warmup_started_at"]


def test_excluded_member_is_not_stored(tmp_path):
    collector = make_collector(tmp_path, excluded=("Lurker",))
    collector.append("bot-test", "Lurker", "secret")
    collector.append("bot-test", "DustinQ", "hello")
    files = list((tmp_path / "chat").rglob("*.jsonl"))
    assert len(files) == 1
    lines = files[0].read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["sender"] == "DustinQ"


def test_memory_only_mode(tmp_path):
    collector = make_collector(tmp_path, store=False)
    collector.append("bot-test", "DustinQ", "hello")
    collector.append("bot-test", "DustinQ", "world")
    assert not list((tmp_path / "chat").rglob("*.jsonl"))
    assert [r["text"] for r in collector.recent("bot-test", 10)] == [
        "hello",
        "world",
    ]


def test_cleanup_removes_old_files(tmp_path):
    clock = lambda: datetime(2026, 12, 13, 12, 0)  # noqa: E731
    collector = make_collector(
        tmp_path, retention_days=1, clock=clock
    )
    collector.append(
        "bot-test", "DustinQ", "old", ts=datetime(2026, 12, 10, 12, 0)
    )
    collector.append(
        "bot-test", "DustinQ", "new", ts=datetime(2026, 12, 13, 12, 0)
    )
    removed = collector.cleanup()
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert removed == 1
    assert [f.name for f in files] == ["2026-12-13.jsonl"]


def test_cleanup_caps_messages(tmp_path):
    clock = lambda: datetime(2026, 12, 13, 12, 0)  # noqa: E731
    collector = make_collector(
        tmp_path, max_messages=1, retention_days=180, clock=clock
    )
    collector.append(
        "bot-test", "DustinQ", "one", ts=datetime(2026, 12, 12, 12, 0)
    )
    collector.append(
        "bot-test", "DustinQ", "two", ts=datetime(2026, 12, 13, 12, 0)
    )
    removed = collector.cleanup()
    files = list((tmp_path / "chat").rglob("*.jsonl"))
    assert removed == 1
    assert len(files) == 1
    assert files[0].name == "2026-12-13.jsonl"


def test_read_since_filters_and_limits(tmp_path):
    collector = make_collector(tmp_path)
    collector.append(
        "bot-test", "DustinQ", "one", ts=datetime(2026, 12, 13, 21, 0)
    )
    collector.append(
        "bot-test", "DustinQ", "two", ts=datetime(2026, 12, 13, 21, 1)
    )
    collector.append(
        "bot-test", "DustinQ", "three", ts=datetime(2026, 12, 13, 21, 2)
    )
    records = collector.read_since(
        "bot-test", "2026-12-13T21:00:30", limit=10
    )
    assert [r["text"] for r in records] == ["two", "three"]
    assert [r["text"] for r in collector.read_since(
        "bot-test", None, limit=1
    )] == ["three"]
    assert [r["text"] for r in collector.read_since(
        "bot-test", None, limit=10, max_chars=2
    )] == ["three"]
