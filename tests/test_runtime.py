from core.chat import ChatResult
from core.runtime import BotRuntime, EMPTY_MENTION_PROMPT
from config import load_config
from transport.base import Message, QuotedMessage

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}


class FakeTransport:
    def __init__(self, batches, send_quote_ok=True):
        self._batches = list(batches)
        self._active_group = None
        self.sent_text = []
        self.sent_quotes = []
        self.send_quote_ok = send_quote_ok

    @property
    def active_group(self):
        return self._active_group

    def poll(self):
        if not self._batches:
            return []
        batch = self._batches.pop(0)
        if batch is None:
            return None
        for message in batch:
            self._active_group = message.group
        return list(batch)

    def send_text(self, group, text):
        self.sent_text.append((group, text))
        return True

    def send_quote(self, group, msg_ref, text):
        self.sent_quotes.append((group, msg_ref, text))
        return self.send_quote_ok


class FakeChat:
    def __init__(self, reply="你好呀"):
        self.reply = reply
        self.calls = []
        self.quotes = []

    def handle_group_message(self, group, sender, text, quote=None):
        self.calls.append((group, sender, text))
        self.quotes.append(quote)
        return ChatResult(reply=self.reply)


class FakeCollector:
    def __init__(self):
        self.appends = []

    def append(self, group, sender, text, ts=None):
        self.appends.append((group, sender, text))


class RecordingLogger:
    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def exception(self, *args, **kwargs):
        pass


def make_runtime(
    batches,
    reply="你好呀",
    env=None,
    collector=None,
    send_quote_ok=True,
):
    transport = FakeTransport(batches, send_quote_ok=send_quote_ok)
    chat = FakeChat(reply=reply)
    runtime = BotRuntime(
        transport=transport,
        chat=chat,
        collector=collector,
        quota=None,
        config=load_config({**BASE, **(env or {})}),
        logger=RecordingLogger(),
    )
    return runtime, transport, chat


def test_runtime_replies_to_at_message_with_quote():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime([[message]])

    runtime.tick()

    assert chat.calls == [("bot-test", "DustinQ", "测试")]
    assert transport.sent_quotes == [
        ("bot-test", "ref-1", "你好呀")
    ]
    assert transport.sent_text == []


def test_runtime_collects_non_at_message_without_reply():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="普通消息",
        is_at_me=False,
        msg_ref="ref-1",
    )
    collector = FakeCollector()
    runtime, transport, chat = make_runtime(
        [[message]], collector=collector
    )

    runtime.tick()

    assert chat.calls == []
    assert transport.sent_text == []
    assert transport.sent_quotes == []
    assert collector.appends == [("bot-test", "DustinQ", "普通消息")]


def test_runtime_text_quote_mode_prefixes_mention():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]], env={"QUOTE_MODE": "text"}
    )

    runtime.tick()

    assert transport.sent_quotes == []
    assert transport.sent_text == [
        ("bot-test", "@DustinQ 你好呀")
    ]


def test_runtime_quote_mode_off_sends_plain_text():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]], env={"QUOTE_MODE": "off"}
    )

    runtime.tick()

    assert transport.sent_quotes == []
    assert transport.sent_text == [("bot-test", "你好呀")]


def test_runtime_quotes_only_first_chunk():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]], reply="长" * 900
    )

    runtime.tick()

    assert len(transport.sent_quotes) == 1
    assert transport.sent_quotes[0][1] == "ref-1"
    assert len(transport.sent_text) == 1


def test_runtime_forwards_quote_to_chat():
    quote = QuotedMessage(sender="小齐哥", text="原文", kind="text")
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 问个问题",
        is_at_me=True,
        msg_ref="ref-1",
        quote=quote,
    )
    runtime, transport, chat = make_runtime([[message]])
    runtime.tick()
    assert chat.calls == [("bot-test", "DustinQ", "问个问题")]
    assert chat.quotes == [quote]


def test_runtime_quote_only_mention_is_not_ignored():
    quote = QuotedMessage(
        sender="DustinQ",
        image_data_url="data:image/jpeg;base64,AAA",
        kind="image",
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥",
        is_at_me=True,
        msg_ref="ref-1",
        quote=quote,
    )
    runtime, transport, chat = make_runtime([[message]])
    runtime.tick()
    assert chat.calls == [("bot-test", "DustinQ", "")]
    assert chat.quotes == [quote]
    assert transport.sent_quotes == [("bot-test", "ref-1", "你好呀")]


def test_runtime_empty_mention_asks_for_intent():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime([[message]])
    runtime.tick()
    assert chat.calls == [
        ("bot-test", "DustinQ", EMPTY_MENTION_PROMPT)
    ]
    assert transport.sent_quotes == [
        ("bot-test", "ref-1", "你好呀")
    ]


def test_runtime_native_fallback_mentions_real_sender():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref=None,
    )
    runtime, transport, _ = make_runtime([[message]])
    runtime.tick()
    assert transport.sent_text == [("bot-test", "@DustinQ 你好呀")]


def test_runtime_native_fallback_skips_placeholder_sender():
    message = Message(
        group="bot-test",
        sender="群成员",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref=None,
    )
    runtime, transport, _ = make_runtime([[message]])
    runtime.tick()
    assert transport.sent_text == [("bot-test", "你好呀")]


def test_runtime_text_quote_mode_skips_placeholder_sender():
    message = Message(
        group="bot-test",
        sender="群成员",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, _ = make_runtime(
        [[message]], env={"QUOTE_MODE": "text"}
    )
    runtime.tick()
    assert transport.sent_text == [("bot-test", "你好呀")]
