from __future__ import annotations

from datetime import datetime

from config import load_config
from core.collector import ChatCollector
from core.learning_state import LearningState, group_key
from core.style import StyleLearner, distill_style, parse_corpus

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "我看你们熄",
}
NOW = datetime(2026, 12, 13, 21, 0)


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
    def __init__(self, reply="这是风格指南"):
        self.reply_text = reply
        self.calls = []

    def reply(self, messages):
        self.calls.append(messages)
        return self.reply_text


def make_learner(tmp_path, client=None, env=None):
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
    client = client or FakeClient()
    config = load_config(
        {
            **BASE,
            "STYLE_DIR": str(tmp_path / "style"),
            "STYLE_CORPUS_DIR": str(tmp_path / "corpus"),
            "STYLE_MIN_NEW_MESSAGES": "1",
            **(env or {}),
        }
    )
    learner = StyleLearner(
        client,
        collector,
        state,
        config,
        RecordingLogger(),
        clock=lambda: NOW,
    )
    return learner, collector, state, client, config


def test_parse_corpus_formats():
    text = "我看你们熄: 好的\n[x] hi\n[我看你们熄] 走起\n随便一行"
    assert parse_corpus(text, ["我看你们熄"]) == ["好的", "走起"]
    assert parse_corpus("a\nb", [], assume_primary=True) == ["a", "b"]
    assert parse_corpus(
        "我看你们熄：全角\nDustinQ: 不是\n", ["我看你们熄"]
    ) == ["全角"]


def test_distill_style_returns_client_reply():
    client = FakeClient("风格\n- 短句")
    assert distill_style(client, ["你好", "走起"], 100) == "风格\n- 短句"
    assert client.calls


def test_style_learner_writes_profile_and_history(tmp_path):
    learner, collector, state, client, config = make_learner(tmp_path)
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", force=True) is True
    path = (
        tmp_path
        / "style"
        / group_key("g")
        / "profile.md"
    )
    assert path.exists()
    assert "风格指南" in path.read_text(encoding="utf-8")

    assert learner.run_once("g", force=True) is True
    history = list(
        (tmp_path / "style" / group_key("g") / "history").glob("*.md")
    )
    assert len(history) == 1


def test_style_learner_requires_warmup_without_force(tmp_path):
    learner, collector, _, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g") is False
    assert client.calls == []


def test_style_first_refresh_after_warmup_ignores_min_messages(tmp_path):
    learner, collector, state, client, _ = make_learner(
        tmp_path, env={"STYLE_MIN_NEW_MESSAGES": "50"}
    )
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g") is True
    assert client.calls


def test_style_learner_skips_when_not_due(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group(
        "g", warmup_complete=True, last_style_ts=NOW.isoformat()
    )
    assert learner.run_once("g") is False
    assert client.calls == []


def test_style_learner_disabled(tmp_path):
    learner, collector, _, client, _ = make_learner(
        tmp_path, env={"STYLE_ENABLED": "false"}
    )
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", force=True) is False
    assert client.calls == []
