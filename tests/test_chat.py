from core.chat import ChatService, contains_url
from core.deepseek import DeepSeekError, NativeWebReply
from core.history_tools import CHAT_HISTORY_TOOL_NAMES
from core.memory import GroupMemory
from core.search_gate import needs_web_search
from transport.base import QuotedMessage

NON_SEARCH_TOOLS = {"get_weather", *CHAT_HISTORY_TOOL_NAMES}


class FakeDeepSeek:
    def __init__(self, reply):
        self.reply_text = reply
        self.last_messages = None
        self.last_tool_context = None
        self.last_allowed_tools = None
        self.calls = 0

    def reply(self, messages, tool_context=None, allowed_tools=None):
        self.calls += 1
        self.last_messages = messages
        self.last_tool_context = tool_context
        self.last_allowed_tools = allowed_tools
        return self.reply_text


class FailingDeepSeek:
    def __init__(self):
        self.last_messages = None
        self.last_tool_context = None

    def reply(self, messages, tool_context=None):
        self.last_messages = messages
        self.last_tool_context = tool_context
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


def test_voice_request_switches_prompt_and_returns_voice_text():
    fake = FakeDeepSeek("晚安，明天见 😴")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake,
        mem,
        "sys",
        voice_enabled=True,
    )
    result = svc.handle_group_message("g1", "Alice", "发条语音说晚安")
    assert result.voice_text == "晚安，明天见"
    assert result.reply == "晚安，明天见"
    assert "本轮语音模式" in fake.last_messages[0]["content"]
    assert mem.get_messages("g1")[-1]["content"] == "晚安，明天见"


def test_voice_request_ignored_when_voice_disabled():
    fake = FakeDeepSeek("晚安")
    svc = ChatService(fake, GroupMemory(2, 30), "sys")
    result = svc.handle_group_message("g1", "Alice", "发条语音说晚安")
    assert result.voice_text is None
    assert "本轮语音模式" not in fake.last_messages[0]["content"]


def test_voice_request_accepts_listen_to_your_voice_phrase():
    fake = FakeDeepSeek("晚上好，今天过得怎么样？")
    svc = ChatService(
        fake, GroupMemory(2, 30), "sys", voice_enabled=True
    )
    result = svc.handle_group_message(
        "g1",
        "Alice",
        "我想听你的声音，说句话给我听听",
    )
    assert result.voice_text == "晚上好，今天过得怎么样？"
    assert "本轮语音模式" in fake.last_messages[0]["content"]


def test_negated_voice_request_does_not_enter_voice_mode():
    fake = FakeDeepSeek("好")
    svc = ChatService(
        fake, GroupMemory(2, 30), "sys", voice_enabled=True
    )
    result = svc.handle_group_message("g1", "Alice", "别发语音，打字")
    assert result.voice_text is None
    assert "本轮语音模式" not in fake.last_messages[0]["content"]


def test_native_search_reply_can_be_voice_requested():
    fake = FakeNativeDeepSeek(
        native_result=NativeWebReply(
            "今天有雨，带伞 😴", server_tool_calls=[]
        )
    )
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote: True,
        native_web_tools_enabled=True,
        voice_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "用语音说一下今天天气"
    )
    assert result.reply == "今天有雨，带伞"
    assert result.voice_text == "今天有雨，带伞"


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
    assert "独立的群成员" in FALLBACK_SYSTEM
    assert "从小一起长大" in FALLBACK_SYSTEM
    assert "潜移默化的影响" in FALLBACK_SYSTEM
    assert "真实身世" in FALLBACK_SYSTEM
    assert "六耳猕猴" not in FALLBACK_SYSTEM
    assert "机器人" in FALLBACK_SYSTEM
    assert "AI 助手" not in FALLBACK_SYSTEM
    assert "亲密朋友" in FALLBACK_SYSTEM
    assert "针对性侮辱" in FALLBACK_SYSTEM
    assert "踢出群" in FALLBACK_SYSTEM
    assert "低声下气" in FALLBACK_SYSTEM
    assert "恳求" in FALLBACK_SYSTEM
    assert "不编造" in FALLBACK_SYSTEM
    assert "不泄露" in FALLBACK_SYSTEM
    assert "多数回复一两句、尽量单段" in FALLBACK_SYSTEM
    assert "偶尔可以只用一句口头禅或一个表情" in FALLBACK_SYSTEM
    assert "不能只发表情" in FALLBACK_SYSTEM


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


def test_chat_passes_group_and_sender_as_tool_context():
    fake = FakeDeepSeek("ok")
    svc = ChatService(fake, GroupMemory(2, 30), "sys")
    svc.handle_group_message("g1", "Alice", "总结一下今天聊天")
    assert fake.last_tool_context == {"group": "g1", "sender": "Alice"}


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


def test_chat_gate_disables_web_search_for_chat():
    fake = FakeDeepSeek("行")
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: False,
    )
    svc.handle_group_message("g1", "Alice", "写首诗")
    assert fake.last_allowed_tools == NON_SEARCH_TOOLS


def test_chat_gate_keeps_all_tools_when_search_needed():
    fake = FakeDeepSeek("搜到了")
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: True,
    )
    svc.handle_group_message("g1", "Alice", "最近有什么新闻")
    assert fake.last_allowed_tools is None


def test_chat_gate_receives_quote_text():
    seen = []

    def gate(text, quote_text):
        seen.append((text, quote_text))
        return False

    fake = FakeDeepSeek("ok")
    svc = ChatService(
        fake, GroupMemory(2, 30), "sys", web_search_gate=gate
    )
    svc.handle_group_message(
        "g1",
        "Alice",
        "什么意思",
        quote=QuotedMessage(sender="Bob", text="引用原文", kind="text"),
    )
    assert seen == [("什么意思", "引用原文")]


class FakeNativeDeepSeek:
    def __init__(
        self,
        *,
        native_result=None,
        native_error=None,
        legacy_reply="旧通道回答",
        legacy_error=None,
    ):
        self.native_result = native_result or NativeWebReply(
            "原生回答", server_tool_calls=[]
        )
        self.native_error = native_error
        self.legacy_reply = legacy_reply
        self.legacy_error = legacy_error
        self.native_calls = []
        self.deep_flags = []
        self.native_messages = []
        self.legacy_calls = []
        self.last_legacy_allowed_tools = None

    def reply_native_web(
        self,
        messages,
        *,
        use_search=False,
        use_read_url=False,
        deep_thinking=False,
    ):
        self.native_calls.append((use_search, use_read_url))
        self.deep_flags.append(deep_thinking)
        self.native_messages.append(messages)
        if self.native_error is not None:
            raise self.native_error
        return self.native_result

    def reply(self, messages, tool_context=None, allowed_tools=None):
        self.legacy_calls.append(messages)
        self.last_legacy_allowed_tools = allowed_tools
        if self.legacy_error is not None:
            raise self.legacy_error
        return self.legacy_reply


class WarningLogger:
    def __init__(self):
        self.warnings = []

    def warning(self, *args, **kwargs):
        self.warnings.append(args)

    def exception(self, *args, **kwargs):
        pass


def _native_result(text="搜到了", calls=None):
    if calls is None:
        calls = [
            {
                "index": 0,
                "calls": [
                    {
                        "type": "deepseek_web_search",
                        "kind": "search",
                        "status": "completed",
                        "sources": [
                            {
                                "type": "url",
                                "url": "https://example.com/news",
                            }
                        ],
                    }
                ],
            }
        ]
    return NativeWebReply(text, server_tool_calls=calls)


def test_native_web_search_uses_native_client_and_preserves_history():
    calls = _native_result().server_tool_calls
    fake = FakeNativeDeepSeek(native_result=_native_result())
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake,
        mem,
        "sys",
        web_search_gate=lambda text, quote_text: True,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "帮我搜一下今天有什么新闻"
    )
    assert result.reply == "搜到了"
    assert result.error is None
    assert fake.native_calls == [(True, False)]
    assert fake.deep_flags == [False]
    assert fake.legacy_calls == []
    assert fake.native_messages[0][-1]["content"] == (
        "[Alice] 帮我搜一下今天有什么新闻"
    )
    history = mem.get_messages("g1")
    assert history[-1] == {
        "role": "assistant",
        "content": "搜到了",
        "server_tool_calls": calls,
    }
    svc.handle_group_message("g1", "Alice", "继续说")
    forwarded = fake.native_messages[-1]
    assert forwarded[-2] == {
        "role": "assistant",
        "content": "搜到了",
        "server_tool_calls": calls,
    }
    assert forwarded[-1]["role"] == "user"


def test_native_read_url_triggers_for_url_even_without_search_signal():
    read_calls = [
        {
            "index": 0,
            "calls": [
                {
                    "type": "deepseek_read_url",
                    "kind": "read_link",
                    "status": "completed",
                    "signature": "encrypted-page",
                }
            ],
        }
    ]
    fake = FakeNativeDeepSeek(
        native_result=_native_result("这是示例页面", read_calls)
    )
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake,
        mem,
        "sys",
        web_search_gate=lambda text, quote_text: False,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "帮我看看 https://example.com/ 讲什么"
    )
    assert result.reply == "这是示例页面"
    assert fake.native_calls == [(False, True)]
    assert fake.deep_flags == [False]
    assert fake.legacy_calls == []
    assert mem.get_messages("g1")[-1]["server_tool_calls"] == read_calls


def test_native_read_url_detects_url_in_quoted_text():
    fake = FakeNativeDeepSeek()
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: False,
        native_web_tools_enabled=True,
    )
    svc.handle_group_message(
        "g1",
        "Alice",
        "这讲得对吗",
        quote=QuotedMessage(
            sender="Bob",
            text="看看 https://example.com/a 这篇",
            kind="text",
        ),
    )
    assert fake.native_calls == [(False, True)]


def test_native_declares_both_tools_for_search_with_url():
    fake = FakeNativeDeepSeek()
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: True,
        native_web_tools_enabled=True,
    )
    svc.handle_group_message(
        "g1", "Alice", "搜一下这个链接的最新消息 https://example.com/news"
    )
    assert fake.native_calls == [(True, True)]


def test_native_mode_uses_legacy_for_chat_without_search_or_url():
    fake = FakeNativeDeepSeek(legacy_reply="行")
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: False,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message("g1", "Alice", "写首诗")
    assert result.reply == "行"
    assert fake.native_calls == []
    assert len(fake.legacy_calls) == 1
    assert fake.last_legacy_allowed_tools == NON_SEARCH_TOOLS


def test_native_disabled_keeps_legacy_search_path():
    fake = FakeNativeDeepSeek(legacy_reply="旧搜索回答")
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: True,
    )
    result = svc.handle_group_message("g1", "Alice", "搜一下新闻")
    assert result.reply == "旧搜索回答"
    assert fake.native_calls == []
    assert fake.last_legacy_allowed_tools is None


def test_native_failure_falls_back_to_legacy_search():
    fake = FakeNativeDeepSeek(
        native_error=DeepSeekError("native web tools failed"),
        legacy_reply="旧通道搜到的结果",
    )
    logger = WarningLogger()
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake,
        mem,
        "sys",
        logger=logger,
        web_search_gate=lambda text, quote_text: True,
        native_web_tools_enabled=True,
        native_web_fallback_enabled=True,
    )
    result = svc.handle_group_message("g1", "Alice", "查一下最新消息")
    assert result.reply == "旧通道搜到的结果"
    assert result.error is None
    assert fake.native_calls == [(True, False)]
    assert len(fake.legacy_calls) == 1
    assert fake.last_legacy_allowed_tools is None
    assert any(
        "falling back to legacy search" in str(args)
        for args in logger.warnings
    )
    assert "server_tool_calls" not in mem.get_messages("g1")[-1]


def test_native_url_failure_fallback_does_not_expose_local_web_search():
    fake = FakeNativeDeepSeek(
        native_error=DeepSeekError("native down"),
        legacy_reply="看不了链接",
    )
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=lambda text, quote_text: False,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "看看 https://example.com/"
    )
    assert result.reply == "看不了链接"
    assert fake.native_calls == [(False, True)]
    assert fake.last_legacy_allowed_tools == NON_SEARCH_TOOLS


def test_native_failure_without_fallback_returns_error_notice():
    fake = FakeNativeDeepSeek(
        native_error=DeepSeekError("native web tools failed")
    )
    logger = WarningLogger()
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        logger=logger,
        web_search_gate=lambda text, quote_text: True,
        native_web_tools_enabled=True,
        native_web_fallback_enabled=False,
    )
    result = svc.handle_group_message("g1", "Alice", "搜索最新进展")
    assert result.reply == "小齐哥暂时走神了，稍后再聊"
    assert result.error == "native web tools failed"
    assert fake.native_calls == [(True, False)]
    assert fake.legacy_calls == []
    assert any(
        "fallback disabled" in str(args)
        for args in logger.warnings
    )


def test_native_explicit_deep_thinking_enables_mode_for_search():
    fake = FakeNativeDeepSeek(
        native_result=_native_result("深度查证后的回答")
    )
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=needs_web_search,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "请深度思考一下嘉定马陆的房价未来会跌吗"
    )
    assert result.reply == "深度查证后的回答"
    assert result.error is None
    assert fake.native_calls == [(True, False)]
    assert fake.deep_flags == [True]
    assert fake.legacy_calls == []


def test_native_ordinary_search_never_enables_thinking():
    fake = FakeNativeDeepSeek(native_result=_native_result("普通搜索结果"))
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=needs_web_search,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "帮我搜一下今天有什么新闻"
    )
    assert result.reply == "普通搜索结果"
    assert fake.native_calls == [(True, False)]
    assert fake.deep_flags == [False]


def test_native_deep_directive_itself_triggers_native_search():
    fake = FakeNativeDeepSeek(
        native_result=_native_result("深入分析后的回答")
    )
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        # Even when a gate would otherwise stay closed, the explicit new rule
        # is additive and selects the native deep-thinking search path.
        web_search_gate=lambda text, quote_text: False,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "请深入分析一下这个行业前景"
    )
    assert result.reply == "深入分析后的回答"
    assert fake.native_calls == [(True, False)]
    assert fake.deep_flags == [True]
    assert fake.legacy_calls == []


def test_native_explicit_no_search_wins_over_deep_directive():
    fake = FakeNativeDeepSeek(legacy_reply="不搜，凭本事回答")
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=needs_web_search,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "不用搜，深度思考一下就好"
    )
    assert result.reply == "不搜，凭本事回答"
    assert fake.native_calls == []
    assert fake.deep_flags == []
    assert len(fake.legacy_calls) == 1
    assert fake.last_legacy_allowed_tools == NON_SEARCH_TOOLS


def test_native_question_about_deep_thinking_does_not_enable_it():
    fake = FakeNativeDeepSeek(legacy_reply="就是一种思考方式")
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        web_search_gate=needs_web_search,
        native_web_tools_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "深度思考是什么"
    )
    assert result.reply == "就是一种思考方式"
    assert fake.native_calls == []
    assert fake.deep_flags == []
    assert len(fake.legacy_calls) == 1


def test_native_deep_failure_keeps_fallback_to_legacy_channel():
    fake = FakeNativeDeepSeek(
        native_error=DeepSeekError("native web tools failed"),
        legacy_reply="AnySearch 兜底结果",
    )
    logger = WarningLogger()
    svc = ChatService(
        fake,
        GroupMemory(2, 30),
        "sys",
        logger=logger,
        web_search_gate=needs_web_search,
        native_web_tools_enabled=True,
        native_web_fallback_enabled=True,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "请深度思考一下今天有什么新闻"
    )
    assert result.reply == "AnySearch 兜底结果"
    assert result.error is None
    assert fake.native_calls == [(True, False)]
    assert fake.deep_flags == [True]
    assert len(fake.legacy_calls) == 1
    assert fake.last_legacy_allowed_tools is None
    assert any(
        "falling back to legacy search" in str(args)
        for args in logger.warnings
    )


def test_chat_normalizes_and_limits_emoji_reply_and_memory():
    fake = FakeDeepSeek("太对了😂👍[微笑][捂脸][狗头][奸笑]")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake,
        mem,
        "sys",
        emoji_enabled=True,
        emoji_max_per_reply=4,
    )
    result = svc.handle_group_message("g1", "Alice", "夸我")
    assert result.reply == "太对了😂👍[微笑][捂脸]"
    assert mem.get_messages("g1")[-1]["content"] == (
        "太对了😂👍[微笑][捂脸]"
    )


def test_chat_removes_emoji_when_disabled():
    fake = FakeDeepSeek("收到👍😂[微笑][ok]")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake, mem, "sys", emoji_enabled=False, emoji_max_per_reply=3
    )
    result = svc.handle_group_message("g1", "Alice", "收到没")
    assert result.reply == "收到"
    assert mem.get_messages("g1")[-1]["content"] == "收到"


def test_native_reply_emoji_is_sanitized_and_metadata_kept():
    native = _native_result("搞定😂👍❤️🎉[微笑] #求你了")
    calls = native.server_tool_calls
    fake = FakeNativeDeepSeek(native_result=native)
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(
        fake,
        mem,
        "sys",
        web_search_gate=needs_web_search,
        native_web_tools_enabled=True,
        emoji_enabled=True,
        emoji_max_per_reply=3,
    )
    result = svc.handle_group_message(
        "g1", "Alice", "帮我搜一下今天有什么新闻"
    )
    assert result.reply == "搞定😂👍❤️"
    stored = mem.get_messages("g1")[-1]
    assert stored["content"] == "搞定😂👍❤️"
    assert stored["server_tool_calls"] == calls


def test_chat_strips_hashtag_artifacts_and_restores_ocr_interjection():
    fake = FakeDeepSeek("少嘴硬 #求你了")
    mem = GroupMemory(2, 30, clock=lambda: 0.0)
    svc = ChatService(fake, mem, "sys")
    first = svc.handle_group_message("g1", "Alice", "哼")
    assert first.reply == "少嘴硬"
    assert mem.get_messages("g1")[-1]["content"] == "少嘴硬"

    fake.reply_text = "#，逆子"
    second = svc.handle_group_message("g1", "Alice", "再说一次")
    assert second.reply == "艹，逆子"
    assert mem.get_messages("g1")[-1]["content"] == "艹，逆子"


def test_contains_url_accepts_http_urls_and_rejects_plain_text():
    assert contains_url("看看 http://example.com/a?b=1 就行")
    assert contains_url("总结：https://example.com/文档。")
    assert not contains_url("example.com 没有协议头不算")
    assert not contains_url("")
