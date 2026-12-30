from types import SimpleNamespace

from bridge.dedupe import MessageTracker
from bridge.models import OcrRow
from bridge.monitor import Monitor, MonitorDeps
from config import load_config
from core.chat import ChatResult
from core.quota import QUOTA_NOTICE, QuotaDecision, QuotaStore
from core.runtime import EMPTY_MENTION_PROMPT
from bridge.quotes import ImageQuoteResult
from transport.base import QuotedMessage

TITLE = OcrRow("bot-test （2）", 697, 92, 163, 33)
BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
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
        self.quotes = []
        self.on_call = None

    def handle_group_message(self, group, sender, text, quote=None):
        self.calls.append((group, sender, text))
        self.quotes.append(quote)
        if self.on_call:
            self.on_call(self)
        return ChatResult(reply=self.reply, error=self.error)


class FakeSender:
    def __init__(self):
        self.sent = []
        self.quotes = []

    def send_text(self, text, quote=None):
        self.sent.append(text)
        self.quotes.append(quote)
        return True


class FakeCollector:
    def __init__(self):
        self.appends = []

    def append(self, group, sender, text, ts=None):
        self.appends.append((group, sender, text))


class FailingCollector:
    def append(self, group, sender, text, ts=None):
        raise RuntimeError("collector down")


class FakeQuota:
    def __init__(self, decisions):
        self._decisions = iter(decisions)
        self.calls = []

    def check_and_consume(self, group, sender):
        self.calls.append((group, sender))
        return next(self._decisions)


def message_rows(text, y, sender="DustinQ", direction="in"):
    if direction == "out":
        return [OcrRow(text, 1420, y, 180, 34)]
    rows = []
    if sender is not None:
        rows.append(OcrRow(sender, 807, y - 60, 91, 25))
    rows.append(OcrRow(text, 832, y, 240, 33))
    return rows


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


def make_monitor(
    frames,
    reply="你好呀",
    error=None,
    logger=None,
    collector=None,
    env=None,
    quota=None,
    refresh_chat=None,
    switch_chat_refresh=None,
    focus_chat=None,
    quote_resolver=None,
    quote_row_checker=None,
    sender_resolver=None,
    crop_image=None,
    scale_image=None,
):
    capture = FakeCapture(frames)
    chat = FakeChat(reply=reply, error=error)
    sender = FakeSender()
    if logger is None:
        logger = RecordingLogger()
    config = load_config({**BASE, **(env or {})})
    deps = MonitorDeps(
        capture=capture,
        ocr=lambda image: image.rows,
        image_size=lambda image: (1896, 1416),
        tracker=MessageTracker(
            mention_names=(
                config.bot_nickname,
                *config.bot_nickname_aliases,
            )
        ),
        chat=chat,
        sender=sender,
        config=config,
        logger=logger,
        sleep=lambda seconds: None,
        collector=collector,
        quota=quota,
        refresh_chat=refresh_chat,
        switch_chat_refresh=switch_chat_refresh,
        focus_chat=focus_chat,
        quote_resolver=quote_resolver,
        quote_row_checker=quote_row_checker,
        sender_resolver=sender_resolver,
        crop_image=crop_image,
        scale_image=scale_image,
    )
    return Monitor(deps), capture, chat, sender


def test_startup_baseline_does_not_reply():
    mon, _, chat, sender = make_monitor(
        [frame(message_rows("@小齐哥 测试", 300))]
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
                message_rows("@小齐哥 测试", 500),
            ),
        ]
    )
    mon.tick()
    mon.tick()
    assert sender.sent == ["你好呀"]
    assert chat.calls == [("bot-test", "DustinQ", "测试")]


def test_ocr_typo_sender_is_canonicalized_for_chat_and_quote():
    def resolve(group, sender):
        return {"DustinO": "DustinQ"}.get(sender, sender)

    collector = FakeCollector()
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 测试", 500, sender="DustinO")),
        ],
        collector=collector,
        sender_resolver=resolve,
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "测试")]
    assert collector.appends == [("bot-test", "DustinQ", "@小齐哥 测试")]
    assert sender.quotes[0].sender == "DustinQ"


def test_missing_sender_label_is_recovered_from_crop():
    def crop(image, x, y, w, h):
        return FakeImage(
            [OcrRow("L", 807.0 - x, 440.0 - y, 14.0, 18.0)]
        )

    collector = FakeCollector()
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 测试", 500, sender=None)),
        ],
        collector=collector,
        crop_image=crop,
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "L", "测试")]
    assert collector.appends == [("bot-test", "L", "@小齐哥 测试")]
    assert sender.quotes[0].sender == "L"


def test_sender_recovery_failure_keeps_placeholder():
    def crop(image, x, y, w, h):
        raise RuntimeError("crop failed")

    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 测试", 500, sender=None)),
        ],
        crop_image=crop,
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "群成员", "测试")]
    assert sender.quotes[0].sender == "群成员"


def test_sender_recovery_maps_upscaled_crop_coordinates():
    def crop(image, x, y, w, h):
        return FakeImage(
            [OcrRow("L", 807.0 - x, 440.0 - y, 14.0, 18.0)]
        )

    def scale(image, factor):
        return FakeImage(
            [
                OcrRow(
                    row.text,
                    row.x * factor,
                    row.y * factor,
                    row.w * factor,
                    row.h * factor,
                )
                for row in image.rows
            ]
        )

    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 测试", 500, sender=None)),
        ],
        crop_image=crop,
        scale_image=scale,
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "L", "测试")]
    assert sender.quotes[0].sender == "L"


def test_empty_mention_asks_for_intent():
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥", 500))]
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [
        ("bot-test", "DustinQ", EMPTY_MENTION_PROMPT)
    ]
    assert sender.sent == ["你好呀"]


def test_empty_mention_consumes_quota():
    quota = FakeQuota([QuotaDecision(True, False, 1, 50, False)])
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥", 500))],
        quota=quota,
    )
    mon.tick()
    mon.tick()
    assert quota.calls == [("bot-test", "DustinQ")]
    assert chat.calls == [
        ("bot-test", "DustinQ", EMPTY_MENTION_PROMPT)
    ]


def test_fullwidth_mention_gets_reply():
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("＠小齐哥 测试", 500))]
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "测试")]


def test_mention_is_stripped_before_chat():
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))]
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "测试")]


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
            frame(message_rows("@小齐哥 测试", 500, direction="out")),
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
        [frame(message_rows("@小齐哥 测试", 300), title=bad_title)]
    )
    mon.tick()
    assert sender.sent == []
    assert chat.calls == []


def test_message_arriving_during_generation_is_answered():
    first = frame(message_rows("hello", 300))
    second = frame(
        message_rows("hello", 300),
        message_rows("@小齐哥 第一条", 500),
    )
    third = frame(
        message_rows("hello", 300),
        message_rows("@小齐哥 第一条", 500),
        message_rows("@小齐哥 第二条", 700),
    )
    mon, capture, chat, sender = make_monitor([first, second])

    def on_call(chat_service):
        if len(chat_service.calls) == 1:
            capture.add(third)

    chat.on_call = on_call
    mon.tick()
    mon.tick()

    assert [call[2] for call in chat.calls] == [
        "第一条",
        "第二条",
    ]
    assert sender.sent == ["你好呀", "你好呀"]


def test_error_result_does_not_send():
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))],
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
        [frame(), frame(message_rows("@小齐哥 测试", 500))],
        logger=logger,
    )
    mon.tick()
    mon.tick()
    text = str(logger.calls)
    assert "elapsed=" in text
    assert "send chunk" in text


def test_collector_receives_non_at_and_at_messages():
    collector = FakeCollector()
    mon, _, _, _ = make_monitor(
        [
            frame(),
            frame(
                message_rows("hello", 300),
                message_rows("@小齐哥 测试", 500),
            ),
        ],
        collector=collector,
    )
    mon.tick()
    mon.tick()
    assert collector.appends == [
        ("bot-test", "DustinQ", "hello"),
        ("bot-test", "DustinQ", "@小齐哥 测试"),
    ]


def test_monitor_without_collector_still_ticks():
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))]
    )
    mon.tick()
    mon.tick()
    assert len(chat.calls) == 1


def test_group_switch_resets_baseline():
    other_title = OcrRow("family （2）", 697, 92, 163, 33)
    mon, _, chat, sender = make_monitor(
        [
            frame(title=TITLE),
            frame(
                message_rows("@小齐哥 旧消息", 500),
                title=other_title,
            ),
            frame(
                message_rows("@小齐哥 旧消息", 500),
                message_rows("@小齐哥 新消息", 700),
                title=other_title,
            ),
        ],
        env={"ALLOWED_GROUPS": "bot-test,family"},
    )
    mon.tick()
    mon.tick()
    mon.tick()
    assert chat.calls == [("family", "DustinQ", "新消息")]
    assert sender.sent == ["你好呀"]


def test_monitor_refreshes_stale_chat_and_processes_after_refresh():
    refreshes = []
    sidebar = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：@小齐哥 新消息", 235, 178, 300, 31),
    ]
    old_frame = FakeImage(
        [TITLE, *sidebar, *message_rows("hello", 300)]
    )
    refreshed_frame = FakeImage(
        [
            TITLE,
            *sidebar,
            *message_rows("hello", 300),
            *message_rows("@小齐哥 新消息", 500),
        ]
    )
    mon, _, chat, sender = make_monitor(
        [old_frame, refreshed_frame],
        refresh_chat=lambda: refreshes.append(1),
    )
    mon.tick()
    assert refreshes == [1]
    assert chat.calls == []
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "新消息")]
    assert sender.sent == ["你好呀"]


def test_monitor_switches_chats_when_scroll_refresh_does_not_fix_stale():
    refreshes = []
    switches = []
    sidebar = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：@小齐哥 新消息", 235, 178, 300, 31),
    ]
    stale_frame = FakeImage(
        [TITLE, *sidebar, *message_rows("hello", 300)]
    )
    refreshed_frame = FakeImage(
        [
            TITLE,
            *sidebar,
            *message_rows("hello", 300),
            *message_rows("@小齐哥 新消息", 500),
        ]
    )
    mon, _, chat, sender = make_monitor(
        [stale_frame, stale_frame, refreshed_frame],
        refresh_chat=lambda: refreshes.append(1),
        switch_chat_refresh=lambda: switches.append(1),
    )
    mon.tick()
    assert refreshes == [1]
    assert switches == []
    assert chat.calls == []
    mon.tick()
    assert switches == [1]
    assert chat.calls == []
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "新消息")]
    assert sender.sent == ["你好呀"]


def test_monitor_stops_blocking_when_stale_refresh_keeps_failing():
    refreshes = []
    switches = []
    sidebar = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：有别的事", 235, 178, 300, 31),
    ]
    first = FakeImage([TITLE, *sidebar, *message_rows("hello", 300)])
    second = FakeImage([TITLE, *sidebar, *message_rows("hello", 300)])
    third = FakeImage(
        [
            TITLE,
            *sidebar,
            *message_rows("hello", 300),
            *message_rows("@小齐哥 测试", 500),
        ]
    )
    mon, _, chat, sender = make_monitor(
        [first, second, third],
        refresh_chat=lambda: refreshes.append(1),
        switch_chat_refresh=lambda: switches.append(1),
    )
    mon.tick()
    mon.tick()
    assert refreshes == [1]
    assert switches == [1]
    assert chat.calls == []
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "测试")]
    assert sender.sent == ["你好呀"]


def test_stale_refresh_not_blocked_by_seen_at_mention():
    refreshes = []
    sidebar_ok = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：@小齐哥 旧问题", 235, 178, 300, 31),
    ]
    sidebar_stale = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：外面有新消息", 235, 178, 300, 31),
    ]
    sidebar_new = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：@小齐哥 新问题", 235, 178, 300, 31),
    ]
    first = FakeImage(
        [TITLE, *sidebar_ok, *message_rows("@小齐哥 旧问题", 500)]
    )
    second = FakeImage(
        [TITLE, *sidebar_stale, *message_rows("@小齐哥 旧问题", 500)]
    )
    third = FakeImage(
        [
            TITLE,
            *sidebar_new,
            *message_rows("@小齐哥 旧问题", 500),
            *message_rows("@小齐哥 新问题", 700),
        ]
    )
    mon, _, chat, _ = make_monitor(
        [first, second, third],
        refresh_chat=lambda: refreshes.append(1),
    )
    mon.tick()
    assert refreshes == []
    mon.tick()
    assert refreshes == [1]
    assert chat.calls == []
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "新问题")]


def test_collector_failure_does_not_block_reply():
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))],
        collector=FailingCollector(),
    )
    mon.tick()
    mon.tick()
    assert len(chat.calls) == 1
    assert sender.sent == ["你好呀"]


def test_long_reply_quotes_only_first_chunk():
    mon, _, _, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))],
        reply="长" * 900,
    )
    mon.tick()
    mon.tick()
    assert len(sender.sent) == 2
    assert sender.quotes[0] is not None
    assert sender.quotes[0].sender == "DustinQ"
    assert sender.quotes[0].text == "@小齐哥 测试"
    assert sender.quotes[1] is None


def test_quote_mode_off_disables_quote():
    mon, _, _, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥 测试", 500))],
        env={"QUOTE_MODE": "off"},
    )
    mon.tick()
    mon.tick()
    assert sender.quotes == [None]


def test_quota_blocks_extra_messages_and_sends_notice_once():
    quota = FakeQuota(
        [
            QuotaDecision(True, False, 1, 1, False),
            QuotaDecision(False, False, 2, 1, True),
            QuotaDecision(False, False, 3, 1, False),
        ]
    )
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(
                message_rows("@小齐哥 一", 300),
                message_rows("@小齐哥 二", 500),
                message_rows("@小齐哥 三", 700),
            ),
        ],
        quota=quota,
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "一")]
    assert sender.sent == [QUOTA_NOTICE, "你好呀"]
    assert sender.quotes[0] is not None
    assert sender.quotes[0].text == "@小齐哥 二"
    assert [call[1] for call in quota.calls] == ["DustinQ"] * 3


def test_primary_user_not_limited(tmp_path):
    quota = QuotaStore(
        str(tmp_path / "quota.json"), 1, ["DustinQ"]
    )
    mon, _, chat, _ = make_monitor(
        [
            frame(),
            frame(
                message_rows("@小齐哥 一", 300),
                message_rows("@小齐哥 二", 500),
                message_rows("@小齐哥 三", 700),
            ),
        ],
        quota=quota,
    )
    mon.tick()
    mon.tick()
    assert len(chat.calls) == 3


def test_quota_notice_disabled_sends_nothing():
    quota = FakeQuota([QuotaDecision(False, False, 2, 1, True)])
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥 一", 300))],
        quota=quota,
        env={"QUOTA_NOTICE_ENABLED": "false"},
    )
    mon.tick()
    mon.tick()
    assert chat.calls == []
    assert sender.sent == []


def test_monitor_focuses_configured_chat_when_no_group_active():
    focuses = []
    empty_frame = FakeImage([OcrRow("bot-test", 235, 137, 110, 27)])
    mon, _, chat, sender = make_monitor(
        [empty_frame, frame()],
        focus_chat=lambda: focuses.append(1) or True,
    )
    mon.tick()
    assert focuses == [1]
    assert chat.calls == []
    mon.tick()
    assert focuses == [1]
    assert chat.calls == []
    assert sender.sent == []


def test_monitor_retries_focus_with_cooldown(monkeypatch):
    import transport.visual as visual_module

    now = {"value": 100.0}
    monkeypatch.setattr(
        visual_module,
        "time",
        SimpleNamespace(monotonic=lambda: now["value"]),
    )
    focuses = []
    empty_frame = FakeImage([OcrRow("bot-test", 235, 137, 110, 27)])
    mon, _, _, _ = make_monitor(
        [empty_frame, empty_frame, empty_frame],
        focus_chat=lambda: focuses.append(now["value"]) or False,
    )
    mon.tick()
    mon.tick()
    assert focuses == [100.0]
    now["value"] += 6.0
    mon.tick()
    assert focuses == [100.0, 106.0]


def test_monitor_does_not_focus_after_whitelisted_group_seen():
    focuses = []
    other_title = OcrRow("文件传输助手", 697, 92, 163, 33)
    mon, _, _, _ = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 测试", 300), title=other_title),
        ],
        focus_chat=lambda: focuses.append(1) or True,
    )
    mon.tick()
    mon.tick()
    assert focuses == []


def test_monitor_focuses_when_other_chat_open_before_whitelist_seen():
    focuses = []
    other_title = OcrRow("文件传输助手", 697, 92, 163, 33)
    mon, _, chat, sender = make_monitor(
        [
            frame(title=other_title),
            frame(),
            frame(message_rows("@小齐哥 测试", 500)),
        ],
        focus_chat=lambda: focuses.append(1) or True,
    )
    mon.tick()
    assert focuses == [1]
    assert chat.calls == []
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "测试")]
    assert sender.sent == ["你好呀"]




class FakeResolver:
    def __init__(self, text=None, image_result=None, fail=False):
        self.text = text
        self.image_result = image_result
        self.fail = fail
        self.text_calls = []
        self.image_calls = []

    def resolve_text(self, sender, snippet, truncated):
        self.text_calls.append((sender, snippet, truncated))
        if self.fail:
            raise RuntimeError("resolver down")
        return self.text if self.text is not None else snippet

    def resolve_image(self, sender, image, rows, label_row=None):
        self.image_calls.append((sender, label_row))
        if self.fail:
            raise RuntimeError("resolver down")
        return self.image_result or ImageQuoteResult(False, None)


def muted_checker(*rows):
    targets = set(rows)
    return lambda image: (lambda row: row in targets)


def test_quote_text_attaches_to_at_message_without_ui_for_short_quote():
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    collector = FakeCollector()
    resolver = FakeResolver()
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 问个问题", 500), [quote_row]),
        ],
        collector=collector,
        quote_resolver=resolver,
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "问个问题")]
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="就这个群 别的没有", kind="text")
    ]
    assert resolver.text_calls == []
    assert resolver.image_calls == []
    assert collector.appends == [("bot-test", "DustinQ", "@小齐哥 问个问题")]
    assert sender.sent == ["你好呀"]


def test_truncated_quote_uses_resolver_text():
    q1 = OcrRow("小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 758, 560, 565, 34)
    q2 = OcrRow("名。群里点赞抢头名，方案改了七遍整，只因领导.", 762, 595, 573, 31)
    resolver = FakeResolver(text="完整原文")
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 问个问题", 500), [q1, q2])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    snippet = "《加班志》工位灯火到三更，谁把青春换虚\n名。群里点赞抢头名，方案改了七遍整，只因领导."
    assert resolver.text_calls == [("小齐哥", snippet, True)]
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="完整原文", kind="text")
    ]


def test_image_quote_uses_resolver_image_result():
    label = OcrRow("DustinQ：", 762, 570, 103, 27)
    resolver = FakeResolver(
        image_result=ImageQuoteResult(True, "data:image/jpeg;base64,AAA")
    )
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 这是什么车", 500), [label])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(label),
    )
    mon.tick()
    mon.tick()
    assert resolver.image_calls[0][0] == "DustinQ"
    assert chat.quotes == [
        QuotedMessage(
            sender="DustinQ",
            image_data_url="data:image/jpeg;base64,AAA",
            kind="image",
        )
    ]


def test_image_quote_failure_maps_to_failed_image_or_unknown():
    label = OcrRow("DustinQ：", 762, 570, 103, 27)
    for result, expected_kind in (
        (ImageQuoteResult(True, None), "image"),
        (ImageQuoteResult(False, None), "unknown"),
    ):
        resolver = FakeResolver(image_result=result)
        mon, _, chat, _ = make_monitor(
            [frame(), frame(message_rows("@小齐哥 这是什么车", 500), [label])],
            quote_resolver=resolver,
            quote_row_checker=muted_checker(label),
        )
        mon.tick()
        mon.tick()
        assert chat.quotes == [
            QuotedMessage(sender="DustinQ", kind=expected_kind)
        ]


def test_non_at_quote_message_does_not_call_resolver():
    q1 = OcrRow(
        "邪恶鲨鱼棍：《加班志》工位灯火到三更，谁把青春换虚",
        758,
        560,
        565,
        34,
    )
    q2 = OcrRow(
        "名。群里点赞抢头名，方案改了七遍整，只因领导.",
        762,
        595,
        573,
        31,
    )
    resolver = FakeResolver(text="完整原文")
    collector = FakeCollector()
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("普通消息", 500), [q1, q2])],
        collector=collector,
        quote_resolver=resolver,
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    assert resolver.text_calls == []
    assert resolver.image_calls == []
    assert chat.calls == []
    assert sender.sent == []
    assert collector.appends == [("bot-test", "DustinQ", "普通消息")]


def test_non_at_quote_of_bot_triggers_reply():
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    resolver = FakeResolver()
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("你确定吗", 500), [quote_row]),
        ],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "你确定吗")]
    assert chat.quotes == [
        QuotedMessage(
            sender="小齐哥", text="就这个群 别的没有", kind="text"
        )
    ]
    assert resolver.text_calls == []
    assert sender.sent == ["你好呀"]


def test_non_at_quote_of_bot_alias_triggers_reply():
    quote_row = OcrRow("小齐：就这个群 别的没有", 762, 570, 240, 27)
    mon, _, chat, _ = make_monitor(
        [
            frame(),
            frame(message_rows("你确定吗", 500), [quote_row]),
        ],
        env={"BOT_NICKNAME_ALIASES": "小齐"},
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "你确定吗")]


def test_non_at_truncated_quote_of_bot_uses_resolver_text():
    q1 = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚",
        758,
        560,
        565,
        34,
    )
    q2 = OcrRow(
        "名。群里点赞抢头名，方案改了七遍整，只因领导.",
        762,
        595,
        573,
        31,
    )
    resolver = FakeResolver(text="完整原文")
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("继续", 500), [q1, q2])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    assert len(resolver.text_calls) == 1
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="完整原文", kind="text")
    ]


def test_stale_refresh_skipped_when_frame_has_quote_of_bot():
    events = []
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    sidebar_ok = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：hello", 235, 178, 300, 31),
    ]
    sidebar_stale = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：群外话题", 235, 178, 300, 31),
    ]
    first = FakeImage([TITLE, *sidebar_ok, *message_rows("hello", 300)])
    second = FakeImage(
        [
            TITLE,
            *sidebar_stale,
            *message_rows("hello", 300),
            *message_rows("你确定吗", 500),
            quote_row,
        ]
    )
    mon, _, chat, _ = make_monitor(
        [first, second],
        refresh_chat=lambda: events.append("refresh"),
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(quote_row),
    )
    chat.on_call = lambda _chat: events.append("chat")
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "你确定吗")]
    assert events[0] == "chat"


def test_quote_only_mention_is_answered():
    label = OcrRow("DustinQ：", 762, 570, 103, 27)
    resolver = FakeResolver(
        image_result=ImageQuoteResult(True, "data:image/jpeg;base64,AAA")
    )
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥", 500), [label])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(label),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "")]
    assert chat.quotes[0].kind == "image"
    assert sender.sent == ["你好呀"]


def test_stale_refresh_skipped_when_frame_has_at_mention_with_quote():
    refreshes = []
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    sidebar_ok = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：hello", 235, 178, 300, 31),
    ]
    sidebar_stale = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：别的", 235, 178, 300, 31),
    ]
    first = FakeImage([TITLE, *sidebar_ok, *message_rows("hello", 300)])
    second = FakeImage(
        [
            TITLE,
            *sidebar_stale,
            *message_rows("hello", 300),
            *message_rows("@小齐哥 问个问题", 500),
            quote_row,
        ]
    )
    mon, _, chat, _ = make_monitor(
        [first, second],
        refresh_chat=lambda: refreshes.append(1),
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert refreshes == []
    assert chat.calls == [("bot-test", "DustinQ", "问个问题")]
    assert chat.quotes[0].text == "就这个群 别的没有"


def test_resolver_exception_falls_back_to_snippet():
    quote_text = "《加班志》工位灯火到三更，谁把青春换虚…"
    quote_row = OcrRow("小齐哥：" + quote_text, 762, 570, 400, 34)
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 问个问题", 500), [quote_row])],
        quote_resolver=FakeResolver(fail=True),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text=quote_text, kind="text")
    ]


def test_quote_appearing_after_message_text_triggers_one_reply():
    question = "你什么时候想起临刑前的雨？"
    q1 = OcrRow(
        "小齐哥：小齐哥向胡总道早安～“我去旅行，是因为我",
        832,
        314,
        565,
        38,
    )
    q2 = OcrRow(
        "决定了要去，并不是因为对风景的兴趣。”—加西…",
        832,
        348,
        569,
        42,
    )
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows(question, 250, sender="L")),
            frame(
                message_rows(question, 250, sender="L"),
                [q1, q2],
            ),
        ],
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == []

    mon.tick()
    assert chat.calls == [
        ("bot-test", "L", "你什么时候想起临刑前的雨?")
    ]
    assert chat.quotes[0].kind == "text"
    assert chat.quotes[0].sender == "小齐哥"
    assert chat.quotes[0].text == (
        "小齐哥向胡总道早安～“我去旅行，是因为我\n"
        "决定了要去，并不是因为对风景的兴趣。”—加西…"
    )
    assert sender.sent == ["你好呀"]


def test_chat_pane_crop_recovers_quote_missed_by_full_ocr():
    question = "你什么时候想起临刑前的雨？"
    q1 = OcrRow(
        "小齐哥：小齐哥向胡总道早安～“我去旅行，是因为我",
        832,
        314,
        565,
        38,
    )
    q2 = OcrRow(
        "决定了要去，并不是因为对风景的兴趣。”—加西…",
        832,
        348,
        569,
        42,
    )
    wanted = [
        OcrRow(question, 832, 250, 240, 33),
        q1,
        q2,
    ]
    crop_calls = []

    def crop(image, x, y, w, h):
        crop_calls.append((x, y, w, h))
        return FakeImage(
            [
                OcrRow(
                    row.text,
                    row.x - x,
                    row.y - y,
                    row.w,
                    row.h,
                )
                for row in wanted
            ]
        )

    def quote_checker(image):
        return lambda row: row.text in {q1.text, q2.text}

    mon, capture, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows(question, 250, sender="L")),
        ],
        quote_resolver=FakeResolver(),
        quote_row_checker=quote_checker,
        crop_image=crop,
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [
        ("bot-test", "L", "你什么时候想起临刑前的雨?")
    ]
    assert chat.quotes[0].sender == "小齐哥"
    assert chat.quotes[0].kind == "text"
    assert sender.sent == ["你好呀"]
    assert len(crop_calls) == 1

    # A later full OCR pass still misses the faint quote; the recovered
    # message must neither reply twice nor re-run the crop every poll.
    mon.tick()
    assert chat.calls == [
        ("bot-test", "L", "你什么时候想起临刑前的雨?")
    ]
    assert len(crop_calls) == 1
