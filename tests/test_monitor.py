from bridge.dedupe import MessageTracker
from bridge.models import OcrRow
from bridge.monitor import Monitor, MonitorDeps
from config import load_config
from core.chat import ChatResult

TITLE = OcrRow("bot-test （2）", 697, 92, 163, 33)
BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "dq抱特",
    "ALLOWED_GROUPS": "bot-test",
}


class FakeImage:
    def __init__(self, rows):
        self.rows = rows


class FakeCapture:
    def __init__(self, frames):
        self.frames = list(frames)
        self.last = self.frames[-1] if self.frames else None

    def __call__(self):
        if self.frames:
            self.last = self.frames.pop(0)
        return self.last

    def add(self, frame):
        self.frames.append(frame)


class FakeChat:
    def __init__(self, reply="你好呀", error=None):
        self.reply = reply
        self.error = error
        self.calls = []
        self.on_call = None

    def handle_group_message(self, group, sender, text):
        self.calls.append((group, sender, text))
        if self.on_call:
            self.on_call(self)
        return ChatResult(reply=self.reply, error=self.error)


class FakeSender:
    def __init__(self):
        self.sent = []

    def send_text(self, text):
        self.sent.append(text)
        return True


def message_rows(text, y, sender="DustinQ", direction="in"):
    if direction == "out":
        return [OcrRow(text, 1420, y, 180, 34)]
    return [
        OcrRow(sender, 807, y - 60, 91, 25),
        OcrRow(text, 832, y, 240, 33),
    ]


def frame(*groups, title=TITLE):
    rows = [title]
    for group in groups:
        rows.extend(group)
    return FakeImage(rows)


class RecordingLogger:
    def __init__(self):
        self.calls = []

    def debug(self, *args, **kwargs):
        self.calls.append(("debug", args))

    def info(self, *args, **kwargs):
        self.calls.append(("info", args))

    def warning(self, *args, **kwargs):
        self.calls.append(("warning", args))

    def error(self, *args, **kwargs):
        self.calls.append(("error", args))

    def exception(self, *args, **kwargs):
        self.calls.append(("exception", args))


def make_monitor(frames, reply="你好呀", error=None, logger=None):
    capture = FakeCapture(frames)
    chat = FakeChat(reply=reply, error=error)
    sender = FakeSender()
    if logger is None:
        logger = RecordingLogger()
    deps = MonitorDeps(
        capture=capture,
        ocr=lambda image: image.rows,
        image_size=lambda image: (1896, 1416),
        tracker=MessageTracker(),
        chat=chat,
        sender=sender,
        config=load_config(BASE),
        logger=logger,
        sleep=lambda seconds: None,
    )
    return Monitor(deps), capture, chat, sender


def test_startup_baseline_does_not_reply():
    mon, _, chat, sender = make_monitor(
        [frame(message_rows("@dq抱特 测试", 300))]
    )
    mon.tick()
    assert sender.sent == []
    assert chat.calls == []


def test_at_message_gets_reply():
    mon, _, chat, sender = make_monitor(
        [
            frame(message_rows("hello", 300)),
            frame(
                message_rows("hello", 300),
                message_rows("@dq抱特 测试", 500),
            ),
        ]
    )
    mon.tick()
    mon.tick()
    assert sender.sent == ["你好呀"]
    assert chat.calls == [("bot-test", "DustinQ", "@dq抱特 测试")]


def test_non_at_message_is_ignored():
    mon, _, chat, sender = make_monitor(
        [
            frame(message_rows("hello", 300)),
            frame(
                message_rows("hello", 300),
                message_rows("普通消息", 500),
            ),
        ]
    )
    mon.tick()
    mon.tick()
    assert sender.sent == []
    assert chat.calls == []


def test_own_outgoing_message_is_ignored():
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@dq抱特 测试", 500, direction="out")),
        ]
    )
    mon.tick()
    mon.tick()
    assert sender.sent == []
    assert chat.calls == []


def test_empty_ocr_skips_without_sending():
    mon, _, chat, sender = make_monitor([FakeImage([])])
    mon.tick()
    assert sender.sent == []
    assert chat.calls == []


def test_whitelist_mismatch_skips():
    bad_title = OcrRow("bot-test2 （2）", 697, 92, 163, 33)
    mon, _, chat, sender = make_monitor(
        [frame(message_rows("@dq抱特 测试", 300), title=bad_title)]
    )
    mon.tick()
    assert sender.sent == []
    assert chat.calls == []


def test_message_arriving_during_generation_is_answered():
    first = frame(message_rows("hello", 300))
    second = frame(
        message_rows("hello", 300),
        message_rows("@dq抱特 第一条", 500),
    )
    third = frame(
        message_rows("hello", 300),
        message_rows("@dq抱特 第一条", 500),
        message_rows("@dq抱特 第二条", 700),
    )
    mon, capture, chat, sender = make_monitor([first, second])

    def on_call(chat_service):
        if len(chat_service.calls) == 1:
            capture.add(third)

    chat.on_call = on_call
    mon.tick()
    mon.tick()

    assert [call[2] for call in chat.calls] == [
        "@dq抱特 第一条",
        "@dq抱特 第二条",
    ]
    assert sender.sent == ["你好呀", "你好呀"]


def test_error_result_does_not_send():
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@dq抱特 测试", 500))],
        reply=None,
        error="boom",
    )
    mon.tick()
    mon.tick()
    assert sender.sent == []
    assert len(chat.calls) == 1


def test_non_at_messages_are_logged():
    logger = RecordingLogger()
    mon, _, _, _ = make_monitor(
        [
            frame(message_rows("hello", 300)),
            frame(
                message_rows("hello", 300),
                message_rows("普通消息", 500),
            ),
        ],
        logger=logger,
    )
    mon.tick()
    mon.tick()
    assert any("普通消息" in str(call) for call in logger.calls)


def test_reply_latency_and_send_are_logged():
    logger = RecordingLogger()
    mon, _, _, _ = make_monitor(
        [frame(), frame(message_rows("@dq抱特 测试", 500))],
        logger=logger,
    )
    mon.tick()
    mon.tick()
    text = str(logger.calls)
    assert "elapsed=" in text
    assert "send chunk" in text
