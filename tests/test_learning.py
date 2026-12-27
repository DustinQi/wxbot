from __future__ import annotations

import json
from datetime import datetime, timedelta

from config import load_config
from core.collector import ChatCollector
from core.learning import (
    EXTRACTION_SYSTEM,
    LearningScheduler,
    ProfileLearner,
    chunk_records,
    latest_daily_window,
    seconds_until_next_daily_boundary,
)
from core.learning_state import LearningState
from core.profiles import ProfileStore

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}
NOW = datetime(2026, 12, 13, 21, 0)
WINDOW = (
    datetime(2026, 12, 7, 0, 0),
    datetime(2026, 12, 14, 0, 0),
)
VALID = json.dumps(
    {
        "members": {
            "张三": {
                "summary": "喜欢钓鱼",
                "facts": [
                    {
                        "text": "喜欢钓鱼",
                        "evidence": "周末去钓鱼",
                        "confidence": 0.9,
                    }
                ],
            }
        }
    },
    ensure_ascii=False,
)


class RecordingLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def debug(self, *args, **kwargs) -> None:
        self.calls.append(("debug", args))

    def info(self, *args, **kwargs) -> None:
        self.calls.append(("info", args))

    def warning(self, *args, **kwargs) -> None:
        self.calls.append(("warning", args))

    def exception(self, *args, **kwargs) -> None:
        self.calls.append(("exception", args))


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def reply(self, messages):
        self.calls.append(messages)
        return self.replies.pop(0)


def make_learner(tmp_path, replies, env=None):
    state = LearningState(
        str(tmp_path / "state.json"), clock=lambda: NOW
    )
    collector = ChatCollector(
        True,
        str(tmp_path / "chat"),
        (),
        1000,
        180,
        state,
        RecordingLogger(),
        clock=lambda: NOW,
    )
    store = ProfileStore(
        str(tmp_path / "profiles"),
        50,
        2000,
        clock=lambda: NOW,
        logger=RecordingLogger(),
    )
    client = FakeClient(replies)
    config = load_config({**BASE, **(env or {})})
    learner = ProfileLearner(
        client,
        collector,
        state,
        store,
        config,
        RecordingLogger(),
        clock=lambda: NOW,
    )
    return learner, collector, state, store, client


def test_extraction_prompt_has_no_sensitive_topic_filter():
    assert "不记录敏感信息" not in EXTRACTION_SYSTEM
    assert "健康、财务、政治" not in EXTRACTION_SYSTEM


def test_latest_daily_window_anchor():
    assert latest_daily_window(datetime(2026, 12, 27, 0, 0)) == (
        datetime(2026, 12, 26), datetime(2026, 12, 27)
    )
    assert latest_daily_window(datetime(2026, 12, 26, 23, 59)) == (
        datetime(2026, 12, 25), datetime(2026, 12, 26)
    )
    assert latest_daily_window(datetime(2026, 12, 27, 17, 30)) == (
        datetime(2026, 12, 26), datetime(2026, 12, 27)
    )
    assert latest_daily_window(
        datetime(2026, 12, 27, 17, 30), 9
    ) == (
        datetime(2026, 12, 26, 9, 0), datetime(2026, 12, 27, 9, 0)
    )
    assert latest_daily_window(
        datetime(2026, 12, 27, 8, 30), 9
    ) == (
        datetime(2026, 12, 25, 9, 0), datetime(2026, 12, 26, 9, 0)
    )


def test_seconds_until_next_daily_boundary():
    assert (
        seconds_until_next_daily_boundary(
            datetime(2026, 12, 27, 23, 59, 30)
        )
        == 30.0
    )
    assert (
        seconds_until_next_daily_boundary(
            datetime(2026, 12, 27, 0, 0)
        )
        == 86400.0
    )
    assert (
        seconds_until_next_daily_boundary(
            datetime(2026, 12, 27, 8, 30), 9
        )
        == 1800.0
    )


def test_scheduler_loop_wakes_at_midnight(monkeypatch):
    now = [datetime(2026, 12, 27, 23, 59, 30)]

    class StopEvent:
        def __init__(self) -> None:
            self.waits: list[float] = []

        def wait(self, delay: float) -> bool:
            self.waits.append(delay)
            now[0] += timedelta(seconds=delay)
            return len(self.waits) >= 2

    event = StopEvent()
    scheduler = LearningScheduler(
        FakeLearner(),
        FakeLearner(),
        lambda: "g",
        300,
        RecordingLogger(),
        stop_event=event,
        clock=lambda: now[0],
    )
    runs = []
    monkeypatch.setattr(scheduler, "run_once", lambda: runs.append(now[0]))
    scheduler._loop()
    assert event.waits == [30.0, 300.0]
    assert runs == [datetime(2026, 12, 28, 0, 0)]


def test_chunk_records_respects_message_and_char_limits():
    records = [{"text": "aa"}, {"text": "bb"}, {"text": "cc"}]
    assert [
        [r["text"] for r in chunk]
        for chunk in chunk_records(records, 2, 100)
    ] == [["aa", "bb"], ["cc"]]
    assert [
        [r["text"] for r in chunk]
        for chunk in chunk_records(records, 10, 4)
    ] == [["aa", "bb"], ["cc"]]
    assert [
        [r["text"] for r in chunk]
        for chunk in chunk_records(records, 10, 3)
    ] == [["aa"], ["bb"], ["cc"]]


def test_profile_learner_merges_and_advances(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path, [VALID]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW) is True
    facts = store.load("g")["members"]["张三"]["facts"]
    assert facts[0]["text"] == "喜欢钓鱼"
    assert (
        state.get_group("g")["last_profile_window_start"]
        == WINDOW[0].isoformat()
    )
    assert len(client.calls) == 1
    assert "不猜测" in client.calls[0][0]["content"]
    assert "遇到的问题" in client.calls[0][0]["content"]
    assert "周末去钓鱼" in client.calls[0][1]["content"]


def test_profile_learner_skips_without_new_messages(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path, [VALID]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW) is True
    assert learner.run_once("g", *WINDOW) is False
    assert len(client.calls) == 1


def test_profile_learner_does_not_advance_on_invalid_json(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path, ["not json", "still not json"]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW) is False
    assert len(client.calls) == 2
    assert "last_profile_window_start" not in state.get_group("g")


def test_profile_learner_retries_and_accepts_valid_json(tmp_path):
    learner, collector, _, store, client = make_learner(
        tmp_path, ["not json", VALID]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW) is True
    assert len(client.calls) == 2
    assert store.load("g")["members"]["张三"]["summary"] == "喜欢钓鱼"


def test_profile_learner_accepts_fenced_json(tmp_path):
    learner, collector, _, store, _ = make_learner(
        tmp_path, [f"```json\n{VALID}\n```"]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW) is True
    assert store.load("g")["members"]["张三"]["summary"] == "喜欢钓鱼"


def test_profile_learner_uses_only_window_records_and_chunks(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path,
        [VALID, VALID],
        env={"PROFILE_BATCH_MESSAGES": "2"},
    )
    collector.append(
        "g", "张三", "old-message", ts=datetime(2026, 12, 1, 12, 0)
    )
    collector.append(
        "g", "张三", "m1", ts=datetime(2026, 12, 8, 12, 0)
    )
    collector.append(
        "g", "张三", "m2", ts=datetime(2026, 12, 9, 12, 0)
    )
    collector.append(
        "g", "张三", "end-message", ts=datetime(2026, 12, 14, 0, 0)
    )
    collector.append(
        "g", "张三", "m3", ts=datetime(2026, 12, 10, 12, 0)
    )
    assert learner.run_once("g", *WINDOW) is True
    assert len(client.calls) == 2
    first_prompt = client.calls[0][1]["content"]
    assert "m1" in first_prompt and "m2" in first_prompt
    assert "old-message" not in first_prompt
    assert "end-message" not in first_prompt
    assert "m3" in client.calls[1][1]["content"]
    assert (
        state.get_group("g")["last_profile_window_start"]
        == WINDOW[0].isoformat()
    )


def test_profile_learner_empty_window_marks_done_without_llm(tmp_path):
    learner, _, state, _, client = make_learner(tmp_path, [VALID])
    assert learner.run_once("g", *WINDOW) is False
    assert client.calls == []
    assert (
        state.get_group("g")["last_profile_window_start"]
        == WINDOW[0].isoformat()
    )


def test_profile_learner_chunk_failure_keeps_window_pending(tmp_path):
    learner, collector, state, _, client = make_learner(
        tmp_path,
        ["bad", "bad", VALID, VALID],
        env={"PROFILE_BATCH_MESSAGES": "1"},
    )
    collector.append(
        "g", "张三", "m1", ts=datetime(2026, 12, 8, 12, 0)
    )
    collector.append(
        "g", "张三", "m2", ts=datetime(2026, 12, 9, 12, 0)
    )
    assert learner.run_once("g", *WINDOW) is False
    assert "last_profile_window_start" not in state.get_group("g")
    assert len(client.calls) == 2
    assert learner.run_once("g", *WINDOW) is True
    assert len(client.calls) == 4
    assert (
        state.get_group("g")["last_profile_window_start"]
        == WINDOW[0].isoformat()
    )


def test_profile_warmup_completes_after_configured_days(tmp_path):
    learner, collector, state, _, _ = make_learner(
        tmp_path, [VALID], env={"LEARNING_WARMUP_DAYS": "3"}
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_started_at="2026-12-09T21:00:00")
    assert learner.run_once("g", *WINDOW) is True
    assert state.get_group("g")["warmup_complete"] is True


def test_profile_warmup_completes_before_window_done_short_circuit(tmp_path):
    learner, _, state, _, client = make_learner(
        tmp_path, [VALID], env={"LEARNING_WARMUP_DAYS": "3"}
    )
    state.update_group(
        "g",
        warmup_started_at="2026-12-09T21:00:00",
        last_profile_window_start=WINDOW[0].isoformat(),
    )
    assert learner.run_once("g", *WINDOW) is False
    assert state.get_group("g")["warmup_complete"] is True
    assert client.calls == []


def test_profile_empty_window_completes_warmup(tmp_path):
    learner, _, state, _, client = make_learner(
        tmp_path, [VALID], env={"LEARNING_WARMUP_DAYS": "3"}
    )
    state.update_group("g", warmup_started_at="2026-12-09T21:00:00")
    assert learner.run_once("g", *WINDOW) is False
    assert state.get_group("g")["warmup_complete"] is True
    assert client.calls == []


class FakeLearner:
    def __init__(self, fail=False, done=True):
        self.fail = fail
        self.done = done
        self.calls = []

    def run_once(self, group, window_start, window_end):
        self.calls.append((group, window_start, window_end))
        if self.fail:
            raise RuntimeError("boom")
        return True

    def window_done(self, group, window_start):
        return self.done


def test_scheduler_runs_once_and_swallows_errors():
    profile = FakeLearner(fail=True)
    style = FakeLearner()
    scheduler = LearningScheduler(
        profile,
        style,
        lambda: "g",
        300,
        RecordingLogger(),
        clock=lambda: datetime(2026, 12, 23, 17, 30),
    )
    scheduler.run_once()
    expected = ("g", datetime(2026, 12, 22), datetime(2026, 12, 23))
    assert profile.calls == [expected]
    assert style.calls == [expected]


def test_scheduler_skips_without_group():
    profile = FakeLearner()
    style = FakeLearner()
    scheduler = LearningScheduler(
        profile, style, lambda: None, 300, RecordingLogger()
    )
    scheduler.run_once()
    assert profile.calls == []
    assert style.calls == []


def test_scheduler_protects_pending_window_and_cleans_after_done(tmp_path):
    clock = lambda: datetime(2026, 12, 28, 12, 0)  # noqa: E731
    state = LearningState(str(tmp_path / "state.json"))
    collector = ChatCollector(
        True,
        str(tmp_path / "chat"),
        (),
        1000,
        1,
        state,
        RecordingLogger(),
        clock=clock,
    )
    for day in (26, 27, 28):
        collector.append(
            "g", "张三", f"m{day}", ts=datetime(2026, 12, day, 10, 0)
        )
    # 画像已完成、群聊参考未完成：仍要保护前一天的日志
    profile, style = FakeLearner(done=True), FakeLearner(done=False)
    scheduler = LearningScheduler(
        profile,
        style,
        lambda: "g",
        300,
        RecordingLogger(),
        collector=collector,
        clock=clock,
    )
    scheduler.run_once()
    assert profile.calls[0][1:] == (
        datetime(2026, 12, 27),
        datetime(2026, 12, 28),
    )
    names = sorted(
        p.name for p in (tmp_path / "chat").rglob("*.jsonl")
    )
    assert names == ["2026-12-27.jsonl", "2026-12-28.jsonl"]
    style.done = True
    scheduler.run_once()
    names = sorted(
        p.name for p in (tmp_path / "chat").rglob("*.jsonl")
    )
    assert names == ["2026-12-28.jsonl"]


def test_scheduler_protects_new_window_when_boundary_passes_during_run(
    tmp_path,
):
    now = [datetime(2026, 12, 27, 23, 59, 58)]
    clock = lambda: now[0]  # noqa: E731
    state = LearningState(str(tmp_path / "state.json"))
    collector = ChatCollector(
        True,
        str(tmp_path / "chat"),
        (),
        1000,
        1,
        state,
        RecordingLogger(),
        clock=clock,
    )
    for day in (26, 27):
        collector.append(
            "g", "张三", f"m{day}", ts=datetime(2026, 12, day, 10, 0)
        )

    class AdvancingLearner(FakeLearner):
        def run_once(self, group, window_start, window_end):
            result = super().run_once(group, window_start, window_end)
            now[0] = datetime(2026, 12, 28, 0, 0, 5)
            return result

    profile = AdvancingLearner(done=True)
    style = FakeLearner(done=True)
    scheduler = LearningScheduler(
        profile,
        style,
        lambda: "g",
        300,
        RecordingLogger(),
        collector=collector,
        clock=clock,
    )
    scheduler.run_once()
    assert profile.calls[0][1:] == (
        datetime(2026, 12, 26),
        datetime(2026, 12, 27),
    )
    names = sorted(
        p.name for p in (tmp_path / "chat").rglob("*.jsonl")
    )
    assert names == ["2026-12-27.jsonl"]


def test_scheduler_stop_is_idempotent():
    scheduler = LearningScheduler(
        FakeLearner(), FakeLearner(), lambda: "g", 300, RecordingLogger()
    )
    scheduler.stop()
    scheduler.stop()
