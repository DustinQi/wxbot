from __future__ import annotations

import json
from datetime import date, datetime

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


def test_read_range_filters_half_open_and_applies_limits(tmp_path):
    collector = make_collector(tmp_path)
    collector.append(
        "bot-test", "DustinQ", "before", ts=datetime(2026, 12, 12, 23, 0)
    )
    collector.append(
        "bot-test", "DustinQ", "one", ts=datetime(2026, 12, 13, 12, 0)
    )
    collector.append(
        "bot-test", "DustinQ", "two", ts=datetime(2026, 12, 14, 12, 0)
    )
    collector.append(
        "bot-test", "DustinQ", "three", ts=datetime(2026, 12, 15, 12, 0)
    )
    start, end = datetime(2026, 12, 13, 12, 0), datetime(2026, 12, 15, 12, 0)
    assert [
        r["text"] for r in collector.read_range("bot-test", start, end)
    ] == ["one", "two"]
    assert [
        r["text"]
        for r in collector.read_range("bot-test", start, end, limit=1)
    ] == ["two"]
    assert [
        r["text"]
        for r in collector.read_range(
            "bot-test", start, end, limit=10, max_chars=3
        )
    ] == ["two"]


def test_read_range_skips_bad_timestamps(tmp_path):
    collector = make_collector(tmp_path)
    collector.append(
        "bot-test", "DustinQ", "good", ts=datetime(2026, 12, 13, 12, 0)
    )
    log = next((tmp_path / "chat").rglob("*.jsonl"))
    with log.open("a", encoding="utf-8") as handle:
        handle.write(
            '{"ts": "not-a-date", "sender": "x", "text": "bad"}\n'
        )
        handle.write('{"sender": "x", "text": "missing"}\n')
    records = collector.read_range(
        "bot-test",
        datetime(2026, 12, 13, 0, 0),
        datetime(2026, 12, 14, 0, 0),
    )
    assert [r["text"] for r in records] == ["good"]


def test_cleanup_keeps_seven_days_and_protects_pending_window(tmp_path):
    clock = lambda: datetime(2026, 12, 29, 12, 0)  # noqa: E731
    collector = make_collector(tmp_path, retention_days=7, clock=clock)
    for day in range(20, 30):
        collector.append(
            "bot-test",
            "DustinQ",
            f"day-{day}",
            ts=datetime(2026, 12, day, 12, 0),
        )
    removed = collector.cleanup(
        protect_from={"bot-test": date(2026, 12, 21)}
    )
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert removed == 1
    assert [f.stem for f in files] == [
        f"2026-12-{d}" for d in range(21, 30)
    ]
    assert collector.cleanup() == 2
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert [f.stem for f in files] == [
        f"2026-12-{d}" for d in range(23, 30)
    ]


def test_read_range_handles_aware_timestamps_and_non_object_lines(tmp_path):
    collector = make_collector(tmp_path)
    collector.append(
        "bot-test", "DustinQ", "plain", ts=datetime(2026, 12, 13, 12, 0)
    )
    log = next((tmp_path / "chat").rglob("*.jsonl"))
    with log.open("a", encoding="utf-8") as handle:
        handle.write(
            '{"ts": "2026-12-13T04:00:00Z", "sender": "x", "text": "utc"}\n'
        )
        handle.write(
            '{"ts": "2026-12-13T20:00:00+08:00", "sender": "x", '
            '"text": "plus8"}\n'
        )
        handle.write("null\n")
        handle.write("[]\n")
    records = collector.read_range(
        "bot-test",
        datetime(2026, 12, 12, 0, 0),
        datetime(2026, 12, 15, 0, 0),
    )
    texts = [r["text"] for r in records]
    assert "plain" in texts
    assert "utc" in texts
    assert "plus8" in texts
    # read_since 也不再因非对象行抛异常
    assert len(collector.read_since("bot-test", None, limit=10)) == 3


def test_cleanup_cap_never_deletes_protected_files(tmp_path):
    clock = lambda: datetime(2026, 12, 29, 12, 0)  # noqa: E731
    state = LearningState(str(tmp_path / "state.json"))
    logger = RecordingLogger()
    collector = ChatCollector(
        True,
        str(tmp_path / "chat"),
        (),
        1,
        180,
        state,
        logger,
        clock=clock,
    )
    for day, text in ((20, "old"), (28, "in-window"), (29, "today")):
        collector.append(
            "bot-test",
            "DustinQ",
            text,
            ts=datetime(2026, 12, day, 12, 0),
        )
    removed = collector.cleanup(
        protect_from={"bot-test": date(2026, 12, 28)}
    )
    files = sorted((tmp_path / "chat").rglob("*.jsonl"))
    assert removed == 1
    assert [f.stem for f in files] == ["2026-12-28", "2026-12-29"]
    # 全部受保护且超限（2 条 > max 1）：不删、不循环、记 warning
    assert any(
        level == "warning" and "max_messages" in str(args[0])
        for level, args in logger.calls
    )
    assert (
        collector.cleanup(protect_from={"bot-test": date(2026, 12, 28)})
        == 0
    )
    assert len(list((tmp_path / "chat").rglob("*.jsonl"))) == 2
