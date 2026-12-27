from __future__ import annotations

from datetime import datetime

from config import load_config
from core.collector import ChatCollector
from core.learning_state import LearningState, group_key
from core.style import (
    StyleLearner,
    distill_style,
    parse_corpus,
    parse_group_corpus,
    select_imitate_messages,
)

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "我看你们熄",
}
NOW = datetime(2026, 12, 13, 21, 0)
WINDOW = (
    datetime(2026, 12, 7, 0, 0),
    datetime(2026, 12, 14, 0, 0),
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


def test_parse_group_corpus_extracts_all_speakers():
    text = "我看你们熄: 好的\n[x] hi\n[群友甲] 走起\n随便一行"
    assert parse_group_corpus(text) == [
        "我看你们熄：好的",
        "x：hi",
        "群友甲：走起",
    ]


def test_distill_style_prompt_is_group_language_reference():
    client = FakeClient("参考")
    distill_style(client, ["群友甲：今天吃啥"], 100)
    system = client.calls[0][0]["content"]
    user = client.calls[0][1]["content"]
    assert "不要模仿" in system
    assert "人设" in system
    assert "群聊样本" in user
    assert "群内语言参考" in user
    assert "群聊近况" in system
    assert "装修" in system
    assert "不猜测" in system
    assert "不写健康" not in system
    assert "健康/财务" not in system


def test_distill_style_prompt_removes_sensitive_topic_filter():
    client = FakeClient("参考")
    distill_style(client, ["群友甲：今天吃啥"], 100)
    system = client.calls[0][0]["content"]
    assert "健康、财务、政治" not in system
    assert "宗教、性取向" not in system
    assert "真实姓名、住址、联系方式" not in system


def test_distill_style_prompt_allows_large_scale_but_not_targeted_insults():
    client = FakeClient("参考")
    distill_style(client, ["群友甲：今天吃啥"], 100)
    system = client.calls[0][0]["content"]
    assert "亲密朋友" in system
    assert "尺度" in system
    assert "针对性" in system
    assert "不要提炼针对外貌" not in system


def test_distill_style_prompt_keeps_persona_identity():
    client = FakeClient("参考")
    distill_style(client, ["群友甲：小齐哥是机器人吗"], 100)
    system = client.calls[0][0]["content"]
    assert "不要把「小齐哥」描述为机器人" in system
    assert "AI 或助手" in system
    assert "聊天机器人" not in system


def test_distill_style_includes_imitate_style_section_and_samples():
    client = FakeClient("参考")
    distill_style(
        client,
        ["群友甲：今天吃啥", "DustinQ：别搞", "DustinQ：歇鸡"],
        100,
    )
    system = client.calls[0][0]["content"]
    user = client.calls[0][1]["content"]
    assert "## DustinQ 语言风格" in system
    assert "口头禅" in system
    assert "语气" in system
    assert "模仿对象发言样本" in user
    assert "DustinQ：别搞" in user
    assert "DustinQ：歇鸡" in user


def test_distill_style_cleans_ocr_hash_noise_before_sending_samples():
    client = FakeClient("参考")
    distill_style(
        client,
        [
            "DustinQ：#，逆子",
            "DustinQ：别搞",
            "群友甲：#上海 #出租车",
        ],
        100,
    )
    system = client.calls[0][0]["content"]
    user = client.calls[0][1]["content"]
    assert "OCR" in system
    assert "误读成「#」" in system
    assert "不要把 #、＃、井号" in system
    assert "DustinQ：艹，逆子" in user
    assert "DustinQ：别搞" in user
    assert "群友甲：上海 出租车" in user
    assert "#" not in user
    assert "＃" not in user


def test_select_imitate_messages_filters_by_user():
    msgs = [
        "群友甲：hi",
        "DustinQ：别搞",
        "我看你们熄：收到",
        "DustinQ：多行\n第二行",
    ]
    assert select_imitate_messages(msgs, ["DustinQ"]) == [
        "DustinQ：别搞",
        "DustinQ：多行\n第二行",
    ]


def test_distill_style_no_imitate_samples_marks_insufficient():
    client = FakeClient("参考")
    distill_style(client, ["群友甲：今天吃啥"], 100)
    assert "样本不足" in client.calls[0][1]["content"]


def test_style_learner_passes_imitate_samples(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "群友甲", "今天吃啥", ts=datetime(2026, 12, 13, 20, 0)
    )
    collector.append(
        "g", "DustinQ", "别搞", ts=datetime(2026, 12, 13, 20, 1)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW, force=True) is True
    system = client.calls[0][0]["content"]
    user = client.calls[0][1]["content"]
    assert "## DustinQ 语言风格" in system
    assert "DustinQ：别搞" in user


def test_style_learner_does_not_teach_ocr_hash_as_punctuation(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "DustinQ", "#，逆子", ts=datetime(2026, 12, 13, 20, 0)
    )
    collector.append(
        "g", "DustinQ", "别搞", ts=datetime(2026, 12, 13, 20, 1)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW, force=True) is True
    user = client.calls[0][1]["content"]
    assert "DustinQ：艹，逆子" in user
    assert "DustinQ：#，逆子" not in user
    assert "#" not in user
    assert "＃" not in user


def test_style_learner_respects_configured_imitate_user(tmp_path):
    learner, collector, state, client, _ = make_learner(
        tmp_path, env={"STYLE_IMITATE_USERS": "群友甲"}
    )
    collector.append(
        "g", "群友甲", "走起", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW, force=True) is True
    system = client.calls[0][0]["content"]
    user = client.calls[0][1]["content"]
    assert "## 群友甲 语言风格" in system
    assert "模仿对象发言样本（群友甲）" in user
    assert "群友甲：走起" in user


def test_style_learner_includes_all_group_members(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "群友甲", "今天吃啥", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW, force=True) is True
    user = client.calls[0][1]["content"]
    assert "群友甲：今天吃啥" in user


def test_style_learner_skips_when_no_messages(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    assert learner.run_once("g", *WINDOW, force=True) is False
    assert client.calls == []
    assert (
        state.get_group("g")["last_style_window_start"]
        == WINDOW[0].isoformat()
    )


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
    assert learner.run_once("g", *WINDOW, force=True) is True
    path = (
        tmp_path
        / "style"
        / group_key("g")
        / "profile.md"
    )
    assert path.exists()
    assert "风格指南" in path.read_text(encoding="utf-8")

    assert learner.run_once("g", *WINDOW, force=True) is True
    history = list(
        (tmp_path / "style" / group_key("g") / "history").glob("*.md")
    )
    assert len(history) == 1


def test_style_learner_requires_warmup_without_force(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW) is False
    assert client.calls == []
    assert "last_style_window_start" not in state.get_group("g")
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW) is True
    assert len(client.calls) == 1


def test_style_learner_skips_when_not_due(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group(
        "g",
        warmup_complete=True,
        last_style_window_start=WINDOW[0].isoformat(),
    )
    assert learner.run_once("g", *WINDOW) is False
    assert client.calls == []


def test_style_learner_uses_only_window_records(tmp_path):
    learner, collector, state, client, _ = make_learner(tmp_path)
    collector.append(
        "g", "群友甲", "old-message", ts=datetime(2026, 12, 1, 12, 0)
    )
    collector.append(
        "g", "群友甲", "window-message", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_complete=True)
    assert learner.run_once("g", *WINDOW) is True
    user = client.calls[0][1]["content"]
    assert "window-message" in user
    assert "old-message" not in user


def test_style_empty_reply_keeps_old_profile_and_retries(tmp_path):
    learner, collector, state, client, _ = make_learner(
        tmp_path, client=FakeClient("   ")
    )
    collector.append(
        "g", "群友甲", "hi", ts=datetime(2026, 12, 13, 20, 0)
    )
    state.update_group("g", warmup_complete=True)
    path = tmp_path / "style" / group_key("g") / "profile.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("old-reference", encoding="utf-8")
    assert learner.run_once("g", *WINDOW) is False
    assert path.read_text(encoding="utf-8") == "old-reference"
    assert "last_style_window_start" not in state.get_group("g")
    assert learner.window_done("g", WINDOW[0]) is False


def test_style_learner_disabled_window_done_returns_true(tmp_path):
    learner, _, _, _, _ = make_learner(
        tmp_path, env={"STYLE_ENABLED": "false"}
    )
    assert learner.window_done("g", WINDOW[0]) is True


def test_style_learner_disabled(tmp_path):
    learner, collector, _, client, _ = make_learner(
        tmp_path, env={"STYLE_ENABLED": "false"}
    )
    collector.append(
        "g", "我看你们熄", "今天真不错啊", ts=datetime(2026, 12, 13, 20, 0)
    )
    assert learner.run_once("g", *WINDOW, force=True) is False
    assert client.calls == []
