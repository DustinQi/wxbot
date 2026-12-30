from pathlib import Path

from core.chat import ChatResult
from core.image_search import ImageCandidate, ImageRequest, PreparedImage
from core.image_rules import ImageRuleCandidate
from core.meme_library import MemeEntry
from core.runtime import (
    BotRuntime,
    EMPTY_MENTION_PROMPT,
    IMAGE_SEARCH_FAILED_NOTICE,
)
from core.voice import VoiceAudio, VoiceStyle
from config import load_config
from transport.base import Message, QuotedMessage

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}


class FakeTransport:
    def __init__(
        self,
        batches,
        send_quote_ok=True,
        send_voice_ok=True,
        send_image_ok=True,
    ):
        self._batches = list(batches)
        self._active_group = None
        self.sent_text = []
        self.sent_quotes = []
        self.sent_voice = []
        self.sent_images = []
        self.send_quote_ok = send_quote_ok
        self.send_voice_ok = send_voice_ok
        self.send_image_ok = send_image_ok
        self.poll_calls = []

    @property
    def active_group(self):
        return self._active_group

    def poll(self, *, allow_refresh=True):
        self.poll_calls.append(allow_refresh)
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

    def send_voice(self, group, audio_path):
        self.sent_voice.append(
            (group, Path(audio_path).read_bytes())
        )
        return self.send_voice_ok

    def send_image(self, group, image_path):
        self.sent_images.append(
            (group, Path(image_path).read_bytes())
        )
        return self.send_image_ok


class FakeChat:
    def __init__(self, reply="你好呀", voice_text=None):
        self.reply = reply
        self.voice_text = voice_text
        self.calls = []
        self.quotes = []

    def handle_group_message(self, group, sender, text, quote=None):
        self.calls.append((group, sender, text))
        self.quotes.append(quote)
        return ChatResult(
            reply=self.reply, voice_text=self.voice_text
        )


class FakeImageSearch:
    def __init__(self, prepared=None):
        self.prepared = prepared
        self.calls = []

    def prepare(self, request):
        self.calls.append(request)
        return self.prepared


class FakeLocalMemes:
    def __init__(self, hit=None):
        self.hit = hit
        self.calls = []
        self.tag_calls = []

    def pick(self, query, tag=""):
        self.calls.append(query)
        self.tag_calls.append(tag)
        return self.hit


class FakeImageRuleGate:
    def __init__(self, candidate=None, local_candidate=None):
        self.candidate = candidate
        self.local_candidate = local_candidate
        self.calls = []
        self.local_calls = []
        self.sent = []

    def consider(self, group, text):
        self.calls.append((group, text))
        return self.candidate

    def consider_local(self, text):
        self.local_calls.append(text)
        return self.local_candidate

    def mark_sent(self, group, rule_id):
        self.sent.append((group, rule_id))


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
    voice_text=None,
    send_voice_ok=True,
    image_search=None,
    local_memes=None,
    image_rules=None,
    image_intent=None,
    send_image_ok=True,
    morning_greeting=None,
    goodnight_greeting=None,
):
    transport = FakeTransport(
        batches,
        send_quote_ok=send_quote_ok,
        send_voice_ok=send_voice_ok,
        send_image_ok=send_image_ok,
    )
    chat = FakeChat(reply=reply, voice_text=voice_text)
    runtime = BotRuntime(
        transport=transport,
        chat=chat,
        collector=collector,
        quota=None,
        config=load_config({**BASE, **(env or {})}),
        logger=RecordingLogger(),
        image_search=image_search,
        local_memes=local_memes,
        image_rules=image_rules,
        image_intent=image_intent,
        morning_greeting=morning_greeting,
        goodnight_greeting=goodnight_greeting,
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


def test_runtime_pre_send_poll_does_not_trigger_ui_refresh():
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 测试",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime([[message]])

    runtime.tick()

    assert transport.poll_calls[:3] == [True, False, True]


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


def test_runtime_sends_morning_greeting_by_quoting_first_message():
    class FakeGate:
        def __init__(self):
            self.considered = []
            self.results = []

        def consider(self, message):
            self.considered.append(message)
            return type(
                "Greeting",
                (),
                {
                    "group": message.group,
                    "sender": message.sender,
                    "recipient": "7姐",
                    "holiday": "",
                    "text": "小齐哥向7姐道早安～\n“一句名言。”——加西亚·马尔克斯",
                },
            )()

        def record_result(self, greeting, sent):
            self.results.append((greeting, sent))

    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="早",
        is_at_me=False,
        msg_ref="ref-1",
    )
    gate = FakeGate()
    runtime, transport, chat = make_runtime(
        [[message]], morning_greeting=gate
    )

    runtime.tick()

    assert gate.considered == [message]
    assert transport.sent_quotes == [
        (
            "bot-test",
            "ref-1",
            "小齐哥向7姐道早安～\n“一句名言。”——加西亚·马尔克斯",
        )
    ]
    assert transport.sent_text == []
    assert chat.calls == []
    assert gate.results[0][1] is True


def test_runtime_records_morning_greeting_send_failure():
    class FailingGate:
        def __init__(self):
            self.results = []

        def consider(self, message):
            return type(
                "Greeting",
                (),
                {
                    "group": message.group,
                    "sender": message.sender,
                    "recipient": "7姐",
                    "holiday": "",
                    "text": "早安",
                },
            )()

        def record_result(self, greeting, sent):
            self.results.append(sent)

    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="早",
        is_at_me=False,
        msg_ref="ref-1",
    )
    gate = FailingGate()
    runtime, transport, chat = make_runtime(
        [[message]],
        morning_greeting=gate,
        send_quote_ok=False,
    )

    runtime.tick()

    assert transport.sent_quotes == [("bot-test", "ref-1", "早安")]
    assert gate.results == [False]
    assert chat.calls == []


def test_runtime_sends_goodnight_greeting_by_quoting_first_message():
    class FakeGate:
        def __init__(self):
            self.considered = []
            self.results = []

        def consider(self, message):
            self.considered.append(message)
            return type(
                "Greeting",
                (),
                {
                    "group": message.group,
                    "sender": message.sender,
                    "recipient": "7姐",
                    "text": "小齐哥向7姐道晚安～\n“一句名言。”——加西亚·马尔克斯\n7姐早点睡吧，别熬夜了～",
                },
            )()

        def record_result(self, greeting, sent):
            self.results.append((greeting, sent))

    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="晚安",
        is_at_me=False,
        msg_ref="ref-1",
    )
    gate = FakeGate()
    runtime, transport, chat = make_runtime(
        [[message]], goodnight_greeting=gate
    )

    runtime.tick()

    assert gate.considered == [message]
    assert transport.sent_quotes == [
        (
            "bot-test",
            "ref-1",
            "小齐哥向7姐道晚安～\n“一句名言。”——加西亚·马尔克斯\n7姐早点睡吧，别熬夜了～",
        )
    ]
    assert transport.sent_text == []
    assert chat.calls == []
    assert gate.results[0][1] is True


def test_runtime_records_goodnight_greeting_send_failure():
    class FailingGate:
        def __init__(self):
            self.results = []

        def consider(self, message):
            return type(
                "Greeting",
                (),
                {
                    "group": message.group,
                    "sender": message.sender,
                    "recipient": "7姐",
                    "text": "晚安",
                },
            )()

        def record_result(self, greeting, sent):
            self.results.append(sent)

    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="晚安",
        is_at_me=False,
        msg_ref="ref-1",
    )
    gate = FailingGate()
    runtime, transport, chat = make_runtime(
        [[message]],
        goodnight_greeting=gate,
        send_quote_ok=False,
    )

    runtime.tick()

    assert transport.sent_quotes == [("bot-test", "ref-1", "晚安")]
    assert gate.results == [False]
    assert chat.calls == []


def test_runtime_sends_voice_instead_of_text(tmp_path, monkeypatch):
    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"fake-wav")
    seen = {}

    def fake_synthesize(text, **kwargs):
        seen["text"] = text
        return VoiceAudio(path=audio_path, seconds=1.25, text=text)

    monkeypatch.setattr(
        "core.runtime.synthesize_voice", fake_synthesize
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 发条语音",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, _ = make_runtime(
        [[message]], reply="晚安", voice_text="晚安"
    )
    runtime.tick()
    assert seen["text"] == "晚安"
    assert transport.sent_voice == [("bot-test", b"fake-wav")]
    assert transport.sent_text == []
    assert transport.sent_quotes == []
    assert not audio_path.exists()


def test_runtime_voice_synthesis_failure_falls_back_to_text(monkeypatch):
    def fail_synthesize(*args, **kwargs):
        raise RuntimeError("tts failed")

    monkeypatch.setattr(
        "core.runtime.synthesize_voice", fail_synthesize
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 发条语音",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, _ = make_runtime(
        [[message]], reply="晚安", voice_text="晚安"
    )
    runtime.tick()
    assert transport.sent_voice == []
    assert transport.sent_quotes == [("bot-test", "ref-1", "晚安")]


def test_runtime_passes_parsed_voice_style(tmp_path, monkeypatch):
    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"fake-wav")
    seen = {}

    def fake_synthesize(text, **kwargs):
        seen.update(kwargs)
        return VoiceAudio(path=audio_path, seconds=1.25, text=text)

    monkeypatch.setattr("core.runtime.synthesize_voice", fake_synthesize)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 学小孩说话",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, _ = make_runtime(
        [[message]], reply="晚安", voice_text="晚安"
    )
    runtime.tick()
    assert seen["voice_style"] == VoiceStyle(
        voice_id="stella",
        pitch_semitones=2.5,
        speed=1.1,
    )
    assert transport.sent_voice == [("bot-test", b"fake-wav")]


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


def test_runtime_sends_searched_image_for_explicit_request(tmp_path):
    directory = tmp_path / "image"
    directory.mkdir()
    path = directory / "cat.jpg"
    path.write_bytes(b"fake-cat")
    prepared = PreparedImage(
        path=path,
        candidate=ImageCandidate(
            title="猫猫头",
            image_url="https://img.example/cat.jpg",
            provider="anysearch",
        ),
        temp_dir=directory,
    )
    image_search = FakeImageSearch(prepared)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 来张猫猫头的表情",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]], image_search=image_search
    )

    runtime.tick()

    assert image_search.calls == [
        ImageRequest(
            query="猫猫头",
            sticker=True,
            original="来张猫猫头的表情",
        )
    ]
    assert transport.sent_images == [("bot-test", b"fake-cat")]
    assert transport.sent_quotes == []
    assert transport.sent_text == []
    assert chat.calls == []
    assert not path.exists()
    assert not directory.exists()


def test_runtime_falls_back_to_text_when_image_search_empty(tmp_path):
    image_search = FakeImageSearch(None)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 来张猫猫头的表情",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]], image_search=image_search
    )

    runtime.tick()

    assert transport.sent_images == []
    assert chat.calls == []
    assert transport.sent_quotes == [
        ("bot-test", "ref-1", IMAGE_SEARCH_FAILED_NOTICE)
    ]


def test_runtime_image_send_failure_falls_back_to_text(tmp_path):
    directory = tmp_path / "image"
    directory.mkdir()
    path = directory / "cat.png"
    path.write_bytes(b"fake-image")
    prepared = PreparedImage(
        path=path,
        candidate=ImageCandidate(
            title="猫猫头",
            image_url="https://img.example/cat.png",
            provider="ddgs",
        ),
        temp_dir=directory,
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 来张猫猫头",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=FakeImageSearch(prepared),
        send_image_ok=False,
    )

    runtime.tick()

    assert transport.sent_images == [("bot-test", b"fake-image")]
    assert chat.calls == []
    assert transport.sent_quotes == [
        ("bot-test", "ref-1", IMAGE_SEARCH_FAILED_NOTICE)
    ]
    assert not directory.exists()


def local_meme(tmp_path, text="无语死鱼脸"):
    path = tmp_path / "local-meme.jpg"
    path.write_bytes(b"local-meme-bytes")
    return MemeEntry(
        path=path,
        pack_id="dafeiyu-001",
        pack_name="大肥鱼",
        tag="sigh",
        caption=text,
        keywords="无语 叹气",
        file_name=path.name,
    )


def test_runtime_local_meme_hit_skips_online_search(tmp_path):
    hit = local_meme(tmp_path)
    local = FakeLocalMemes(hit)
    online = FakeImageSearch(None)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 来张无语表情",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=online,
        local_memes=local,
    )

    runtime.tick()

    assert local.calls == ["无语"]
    assert online.calls == []
    assert transport.sent_images == [
        ("bot-test", b"local-meme-bytes")
    ]
    assert chat.calls == []


def test_runtime_uses_image_intent_when_strict_parser_misses(tmp_path):
    hit = local_meme(tmp_path, text="色色")
    local = FakeLocalMemes(hit)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 重新发个表情，要色色的",
        is_at_me=True,
        msg_ref="ref-1",
    )
    calls = []

    def intent(text):
        calls.append(text)
        return ImageRequest(
            query="色色", sticker=True, original=text
        )

    runtime, transport, chat = make_runtime(
        [[message]],
        local_memes=local,
        image_intent=intent,
    )

    runtime.tick()

    assert calls == ["重新发个表情,要色色的"]
    assert local.calls == ["色色"]
    assert transport.sent_images == [
        ("bot-test", b"local-meme-bytes")
    ]
    assert chat.calls == []


def test_runtime_image_intent_also_text_replies_text_after_image(tmp_path):
    hit = local_meme(tmp_path, text="撒娇")
    local = FakeLocalMemes(hit)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 写一篇100字以上检讨，再配一个撒娇表情",
        is_at_me=True,
        msg_ref="ref-1",
    )

    def intent(text):
        return ImageRequest(
            query="撒娇", sticker=True, original=text, also_text=True
        )

    runtime, transport, chat = make_runtime(
        [[message]],
        local_memes=local,
        image_intent=intent,
    )

    runtime.tick()

    assert transport.sent_images == [
        ("bot-test", b"local-meme-bytes")
    ]
    assert len(chat.calls) == 1
    assert "100字" in chat.calls[0][2]
    assert transport.sent_quotes == [
        ("bot-test", "ref-1", "你好呀")
    ]


def test_runtime_local_meme_hit_works_without_online_search(tmp_path):
    hit = local_meme(tmp_path)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 来张无语表情",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]], local_memes=FakeLocalMemes(hit)
    )

    runtime.tick()

    assert transport.sent_images == [
        ("bot-test", b"local-meme-bytes")
    ]
    assert chat.calls == []


def test_runtime_local_meme_miss_falls_back_to_online_search(tmp_path):
    local = FakeLocalMemes(None)
    prepared_path = tmp_path / "online-cat.jpg"
    prepared_path.write_bytes(b"online-cat-bytes")
    prepared = PreparedImage(
        path=prepared_path,
        candidate=ImageCandidate(
            title="猫猫头",
            image_url="https://img.example/cat.jpg",
            provider="anysearch",
        ),
        temp_dir=tmp_path,
    )
    online = FakeImageSearch(prepared)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 来张猫猫头的表情",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=online,
        local_memes=local,
    )

    runtime.tick()

    assert local.calls == ["猫猫头"]
    assert [call.query for call in online.calls] == ["猫猫头"]
    assert transport.sent_images == [
        ("bot-test", b"online-cat-bytes")
    ]
    assert chat.calls == []


def test_runtime_soft_rule_uses_local_meme_first(tmp_path):
    hit = local_meme(tmp_path, "笑死，笑到打滚")
    local = FakeLocalMemes(hit)
    online = FakeImageSearch(None)
    gate = FakeImageRuleGate(
        candidate=None,
        local_candidate=ImageRuleCandidate(
            rule_id="laugh",
            query="笑死 表情包",
            probability=0.2,
        )
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 笑死我了",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=online,
        local_memes=local,
        image_rules=gate,
    )

    runtime.tick()

    assert gate.local_calls == ["笑死我了"]
    assert local.calls == ["笑死 表情包"]
    assert online.calls == []
    assert gate.calls == []
    assert gate.sent == []
    assert transport.sent_images == [
        ("bot-test", b"local-meme-bytes")
    ]
    assert chat.calls == []


def test_runtime_soft_rule_local_miss_falls_back_to_online_gate(tmp_path):
    local = FakeLocalMemes(None)
    directory = tmp_path / "soft-local-miss"
    directory.mkdir()
    path = directory / "laugh.jpg"
    path.write_bytes(b"fake-laugh")
    prepared = PreparedImage(
        path=path,
        candidate=ImageCandidate(
            title="笑死表情包",
            image_url="https://img.example/laugh.jpg",
            provider="anysearch",
        ),
        temp_dir=directory,
    )
    gate = FakeImageRuleGate(
        candidate=ImageRuleCandidate(
            rule_id="laugh",
            query="笑死 表情包",
            probability=0.1,
        ),
        local_candidate=ImageRuleCandidate(
            rule_id="laugh",
            query="笑死 表情包",
            probability=0.2,
        ),
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 笑死我了",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=FakeImageSearch(prepared),
        local_memes=local,
        image_rules=gate,
    )

    runtime.tick()

    assert gate.local_calls == ["笑死我了"]
    assert local.calls == ["笑死 表情包"]
    assert gate.calls == [("bot-test", "笑死我了")]
    assert gate.sent == [("bot-test", "laugh")]
    assert transport.sent_images == [("bot-test", b"fake-laugh")]
    assert chat.calls == []


def test_runtime_soft_rule_mood_candidate_uses_tag_pick(tmp_path):
    hit = local_meme(tmp_path, "开心得转圈")
    local = FakeLocalMemes(hit)
    gate = FakeImageRuleGate(
        local_candidate=ImageRuleCandidate(
            rule_id="mood_happy",
            query="",
            probability=0.2,
            tag="happy",
        )
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 今天真开心",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        local_memes=local,
        image_rules=gate,
    )

    runtime.tick()

    assert gate.local_calls == ["今天真开心"]
    assert local.calls == [""]
    assert local.tag_calls == ["happy"]
    assert gate.calls == []
    assert gate.sent == []
    assert transport.sent_images == [
        ("bot-test", b"local-meme-bytes")
    ]
    assert chat.calls == []


def test_runtime_soft_rule_sends_image_and_marks_gate(tmp_path):
    directory = tmp_path / "soft-image"
    directory.mkdir()
    path = directory / "laugh.jpg"
    path.write_bytes(b"fake-laugh")
    prepared = PreparedImage(
        path=path,
        candidate=ImageCandidate(
            title="笑死表情包",
            image_url="https://img.example/laugh.jpg",
            provider="anysearch",
        ),
        temp_dir=directory,
    )
    gate = FakeImageRuleGate(
        ImageRuleCandidate(
            rule_id="laugh",
            query="笑死 表情包",
            probability=0.1,
        )
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 笑死我了",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=FakeImageSearch(prepared),
        image_rules=gate,
    )

    runtime.tick()

    assert gate.calls == [("bot-test", "笑死我了")]
    assert gate.sent == [("bot-test", "laugh")]
    assert transport.sent_images == [("bot-test", b"fake-laugh")]
    assert chat.calls == []
    assert not directory.exists()


def test_runtime_soft_rule_skip_goes_to_text(tmp_path):
    gate = FakeImageRuleGate(None)
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 笑死我了",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=FakeImageSearch(None),
        image_rules=gate,
    )

    runtime.tick()

    assert gate.calls == [("bot-test", "笑死我了")]
    assert gate.sent == []
    assert chat.calls == [("bot-test", "DustinQ", "笑死我了")]
    assert transport.sent_images == []


def test_runtime_soft_rule_search_failure_falls_through_to_text(tmp_path):
    directory = tmp_path / "soft-fail"
    directory.mkdir()
    path = directory / "laugh.jpg"
    path.write_bytes(b"fake-laugh")
    prepared = PreparedImage(
        path=path,
        candidate=ImageCandidate(
            title="笑死表情包",
            image_url="https://img.example/laugh.jpg",
            provider="anysearch",
        ),
        temp_dir=directory,
    )
    gate = FakeImageRuleGate(
        ImageRuleCandidate(
            rule_id="laugh",
            query="笑死 表情包",
            probability=0.1,
        )
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 笑死我了",
        is_at_me=True,
        msg_ref="ref-1",
    )
    runtime, transport, chat = make_runtime(
        [[message]],
        image_search=FakeImageSearch(prepared),
        image_rules=gate,
        send_image_ok=False,
    )

    runtime.tick()

    assert gate.sent == []
    assert transport.sent_images == [("bot-test", b"fake-laugh")]
    assert chat.calls == [("bot-test", "DustinQ", "笑死我了")]
