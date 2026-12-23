from core.chat import ChatService
from core.deepseek import DeepSeekError
from core.memory import GroupMemory
from transport.base import QuotedMessage


class FakeDeepSeek:
    def __init__(self, reply):
        self.reply_text = reply
        self.last_messages = None
        self.calls = 0

    def reply(self, messages):
        self.calls += 1
        self.last_messages = messages
        return self.reply_text


class FailingDeepSeek:
    def __init__(self):
        self.last_messages = None

    def reply(self, messages):
        self.last_messages = messages
        raise DeepSeekError("boom")


def test_success_passes_system_and_prefixed_history():
    fake = FakeDeepSeek("你好呀")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(fake, mem, "你是家庭助手", error_notice_in_group=True)
    result = svc.handle_group_message("g1", "Alice", "你好")
    assert result.reply == "你好呀"
    assert result.error is None
    assert fake.last_messages[0] == {"role": "system", "content": "你是家庭助手"}
    assert fake.last_messages[1]["content"] == "[Alice] 你好"


def test_second_turn_includes_assistant_history():
    fake = FakeDeepSeek("你好呀")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(fake, mem, "sys", error_notice_in_group=True)
    svc.handle_group_message("g1", "Alice", "你好")
    svc.handle_group_message("g1", "Bob", "继续")
    assert [m["role"] for m in fake.last_messages] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    assert fake.last_messages[-1]["content"] == "[Bob] 继续"


def test_error_returns_notice_when_enabled():
    svc = ChatService(
        FailingDeepSeek(), GroupMemory(2, 30), "sys", error_notice_in_group=True
    )
    result = svc.handle_group_message("g1", "Alice", "hi")
    assert result.reply == "小齐哥暂时走神了，稍后再聊"
    assert result.error is not None


def test_fallback_system_prompt_uses_new_persona():
    from core.chat import FALLBACK_SYSTEM

    assert "小齐哥" in FALLBACK_SYSTEM
    assert "真实群成员" in FALLBACK_SYSTEM or "诗人" in FALLBACK_SYSTEM
    assert "机器人" in FALLBACK_SYSTEM
    assert "AI 助手" not in FALLBACK_SYSTEM
    assert "外貌、家人、隐私" in FALLBACK_SYSTEM
    assert "不编造" in FALLBACK_SYSTEM
    assert "不泄露" in FALLBACK_SYSTEM


def test_error_notice_disabled_returns_none():
    svc = ChatService(
        FailingDeepSeek(), GroupMemory(2, 30), "sys", error_notice_in_group=False
    )
    result = svc.handle_group_message("g1", "Alice", "hi")
    assert result.reply is None
    assert result.error is not None


def test_groups_have_separate_history():
    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(fake, mem, "sys", error_notice_in_group=True)
    svc.handle_group_message("g1", "Alice", "one")
    svc.handle_group_message("g2", "Bob", "two")
    assert [m["content"] for m in fake.last_messages] == ["sys", "[Bob] two"]


class FakeBuilder:
    def build(self, group, sender):
        return f"prompt:{group}:{sender}"


class FailingBuilder:
    def build(self, group, sender):
        raise RuntimeError("builder down")


class RecordingLogger:
    def __init__(self):
        self.calls = []

    def exception(self, *args, **kwargs):
        self.calls.append(("exception", args))


def test_chat_uses_prompt_builder():
    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(fake, mem, prompt_builder=FakeBuilder())
    svc.handle_group_message("g1", "Alice", "你好")
    assert fake.last_messages[0] == {
        "role": "system",
        "content": "prompt:g1:Alice",
    }


def test_chat_falls_back_when_prompt_builder_fails():
    from core.chat import FALLBACK_SYSTEM

    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    logger = RecordingLogger()
    svc = ChatService(
        fake,
        mem,
        prompt_builder=FailingBuilder(),
        logger=logger,
    )
    result = svc.handle_group_message("g1", "Alice", "你好")
    assert result.reply == "ok"
    assert fake.last_messages[0]["content"] == FALLBACK_SYSTEM
    assert logger.calls


def test_chat_quoted_text_included_in_memory_and_request():
    fake = FakeDeepSeek("好诗")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    result = svc.handle_group_message(
        "g1",
        "Alice",
        "什么意思",
        quote=QuotedMessage(sender="小齐哥", text="原文内容", kind="text"),
    )
    assert result.reply == "好诗"
    expected = "[Alice] [引用 小齐哥 的消息：原文内容]\n什么意思"
    assert fake.last_messages[1]["content"] == expected
    assert mem.get_messages("g1")[0]["content"] == expected


def test_chat_quoted_image_attaches_multimodal_only_current_turn():
    fake = FakeDeepSeek("是道奇挑战者")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    quote = QuotedMessage(
        sender="DustinQ",
        image_data_url="data:image/jpeg;base64,AAA",
        kind="image",
    )
    svc.handle_group_message("g1", "Alice", "这是什么车", quote=quote)
    assert fake.last_messages[1]["content"] == [
        {
            "type": "text",
            "text": "[Alice] [引用 DustinQ 的图片]\n这是什么车",
        },
        {
            "type": "image_url",
            "image_url": {"url": "data:image/jpeg;base64,AAA"},
        },
    ]
    assert mem.get_messages("g1")[0]["content"] == (
        "[Alice] [引用 DustinQ 的图片]\n这是什么车"
    )
    svc.handle_group_message("g1", "Alice", "继续")
    assert fake.last_messages[1]["content"] == (
        "[Alice] [引用 DustinQ 的图片]\n这是什么车"
    )
    assert fake.last_messages[-1]["content"] == "[Alice] 继续"


def test_chat_quote_markers_for_failed_image_and_unknown():
    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    svc.handle_group_message(
        "g1", "Alice", "看看",
        quote=QuotedMessage(sender="Bob", kind="image", image_data_url=None),
    )
    assert fake.last_messages[1]["content"] == (
        "[Alice] [引用 Bob 的图片（读取失败）]\n看看"
    )
    svc.handle_group_message(
        "g1", "Alice", "看看",
        quote=QuotedMessage(sender="Bob", kind="unknown"),
    )
    assert fake.last_messages[-1]["content"] == (
        "[Alice] [引用 Bob 的消息]\n看看"
    )


def test_chat_empty_question_with_quote():
    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    svc.handle_group_message(
        "g1", "Alice", "",
        quote=QuotedMessage(sender="小齐哥", text="原文", kind="text"),
    )
    assert fake.last_messages[1]["content"] == (
        "[Alice] [引用 小齐哥 的消息：原文]"
    )


def test_chat_multimodal_failure_returns_notice_without_retry():
    fake = FailingDeepSeek()
    svc = ChatService(fake, GroupMemory(2, 30), "sys", error_notice_in_group=True)
    quote = QuotedMessage(
        sender="DustinQ",
        image_data_url="data:image/jpeg;base64,AAA",
        kind="image",
    )
    result = svc.handle_group_message("g1", "Alice", "看图", quote=quote)
    assert result.reply == "小齐哥暂时走神了，稍后再聊"
    assert result.error is not None
