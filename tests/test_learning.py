from __future__ import annotations

import json
from datetime import datetime

from config import load_config
from core.collector import ChatCollector
from core.learning import LearningScheduler, ProfileLearner
from core.learning_state import LearningState
from core.profiles import ProfileStore

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}
NOW = datetime(2026, 12, 13, 21, 0)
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


def test_profile_learner_merges_and_advances(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path, [VALID]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is True
    facts = store.load("g")["members"]["张三"]["facts"]
    assert facts[0]["text"] == "喜欢钓鱼"
    assert (
        state.get_group("g")["last_profile_ts"]
        == "2026-12-13T20:00:00"
    )
    assert len(client.calls) == 1
    assert "不猜测" in client.calls[0][0]["content"]
    assert "周末去钓鱼" in client.calls[0][1]["content"]


def test_profile_learner_skips_without_new_messages(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path, [VALID]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is True
    assert learner.run_once("g") is False
    assert len(client.calls) == 1


def test_profile_learner_does_not_advance_on_invalid_json(tmp_path):
    learner, collector, state, store, client = make_learner(
        tmp_path, ["not json", "still not json"]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is False
    assert len(client.calls) == 2
    assert "last_profile_ts" not in state.get_group("g")


def test_profile_learner_retries_and_accepts_valid_json(tmp_path):
    learner, collector, _, store, client = make_learner(
        tmp_path, ["not json", VALID]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is True
    assert len(client.calls) == 2
    assert store.load("g")["members"]["张三"]["summary"] == "喜欢钓鱼"


def test_profile_learner_accepts_fenced_json(tmp_path):
    learner, collector, _, store, _ = make_learner(
        tmp_path, [f"```json\n{VALID}\n```"]
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is True
    assert store.load("g")["members"]["张三"]["summary"] == "喜欢钓鱼"


def test_profile_daily_run_limit(tmp_path):
    learner, collector, _, _, client = make_learner(
        tmp_path,
        [VALID, VALID],
        env={
            "PROFILE_RUNS_PER_DAY": "1",
            "PROFILE_BATCH_MESSAGES": "1",
        },
    )
    collector.append(
        "g", "张三", "一", ts=datetime(2026, 12, 13, 19, 0)
    )
    assert learner.run_once("g") is True
    collector.append(
        "g", "张三", "二", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is False
    assert len(client.calls) == 1


def test_profile_warmup_completes_after_configured_days(tmp_path):
    learner, collector, state, _, _ = make_learner(
        tmp_path, [VALID], env={"LEARNING_WARMUP_DAYS": "3"}
    )
    collector.append(
        "g", "张三", "周末去钓鱼", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_started_at="2026-12-09T21:00:00")
    assert learner.run_once("g") is True
    assert state.get_group("g")["warmup_complete"] is True


class FakeLearner:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def run_once(self, group):
        self.calls.append(group)
        if self.fail:
            raise RuntimeError("boom")
        return True


def test_scheduler_runs_once_and_swallows_errors():
    profile = FakeLearner(fail=True)
    style = FakeLearner()
    scheduler = LearningScheduler(
        profile, style, lambda: "g", 300, RecordingLogger()
    )
    scheduler.run_once()
    assert profile.calls == ["g"]
    assert style.calls == ["g"]


def test_scheduler_skips_without_group():
    profile = FakeLearner()
    style = FakeLearner()
    scheduler = LearningScheduler(
        profile, style, lambda: None, 300, RecordingLogger()
    )
    scheduler.run_once()
    assert profile.calls == []
    assert style.calls == []


def test_scheduler_stop_is_idempotent():
    scheduler = LearningScheduler(
        FakeLearner(), FakeLearner(), lambda: "g", 300, RecordingLogger()
    )
    scheduler.stop()
    scheduler.stop()
