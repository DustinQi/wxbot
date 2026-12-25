import pytest

from core.deepseek import DeepSeekClient, DeepSeekError


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeUsage:
    prompt_tokens = 3
    completion_tokens = 4
    total_tokens = 7


class FakeResponse:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]
        self.usage = FakeUsage()


class FakeCompletions:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeChat:
    def __init__(self, completions):
        self.completions = completions


class FakeClient:
    def __init__(self, outcomes):
        self.completions = FakeCompletions(outcomes)
        self.chat = FakeChat(self.completions)


class FakeFactory:
    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.client = None
        self.kwargs = None

    def __call__(self, **kwargs):
        self.kwargs = kwargs
        self.client = FakeClient(self.outcomes)
        return self.client


class SleepRecorder:
    def __init__(self):
        self.calls = []

    def __call__(self, seconds):
        self.calls.append(seconds)


class RecordingLogger:
    def __init__(self):
        self.calls = []

    def info(self, *args, **kwargs):
        self.calls.append(("info", args))

    def warning(self, *args, **kwargs):
        self.calls.append(("warning", args))


MESSAGES = [{"role": "user", "content": "hi"}]


def test_success_first_attempt():
    factory = FakeFactory([FakeResponse(" hi ")])
    sleep = SleepRecorder()
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=sleep,
    )
    assert client.reply(MESSAGES) == "hi"
    assert sleep.calls == []
    assert factory.kwargs == {
        "api_key": "sk-x",
        "base_url": "https://api.deepseek.com",
        "timeout": 20.0,
    }
    call = factory.client.chat.completions.calls[0]
    assert call["model"] == "deepseek-chat"
    assert call["messages"] == MESSAGES
    assert call["temperature"] == 0.7


def test_retries_then_returns_content():
    factory = FakeFactory([RuntimeError("boom"), FakeResponse("好的")])
    sleep = SleepRecorder()
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=sleep,
    )
    assert client.reply(MESSAGES) == "好的"
    assert sleep.calls == [1.0]


def test_all_attempts_fail_raises_without_key():
    factory = FakeFactory([RuntimeError("a"), RuntimeError("b"), RuntimeError("c")])
    sleep = SleepRecorder()
    client = DeepSeekClient(
        "sk-secret",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=sleep,
    )
    with pytest.raises(DeepSeekError) as excinfo:
        client.reply(MESSAGES)
    assert sleep.calls == [1.0, 2.0]
    assert "sk-secret" not in str(excinfo.value)


def test_empty_content_is_retried():
    factory = FakeFactory([FakeResponse("   "), FakeResponse("ok")])
    sleep = SleepRecorder()
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=sleep,
    )
    assert client.reply(MESSAGES) == "ok"
    assert sleep.calls == [1.0]


def test_logs_model_and_usage():
    factory = FakeFactory([FakeResponse("ok")])
    logger = RecordingLogger()
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
        logger=logger,
    )
    assert client.reply(MESSAGES) == "ok"
    text = str(logger.calls)
    assert "deepseek-chat" in text
    assert "usage" in text.lower()


class FakeToolFunction:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class FakeToolCall:
    def __init__(self, call_id, name, arguments):
        self.id = call_id
        self.function = FakeToolFunction(name, arguments)


class FakeToolMessage:
    def __init__(self, content, tool_calls):
        self.content = content
        self.tool_calls = tool_calls


class FakeToolChoice:
    def __init__(self, message):
        self.message = message


class FakeToolResponse:
    def __init__(self, message):
        self.choices = [FakeToolChoice(message)]
        self.usage = FakeUsage()


def test_tool_call_loop_returns_final_content():
    call = FakeToolCall("call_1", "web_search", '{"query": "上海天气"}')
    first = FakeToolResponse(FakeToolMessage(None, [call]))
    second = FakeResponse("上海今天 4.5°C，阴。")
    factory = FakeFactory([first, second])
    executed = []

    def executor(name, arguments, context):
        executed.append((name, arguments))
        return "1. 上海天气预报\nhttps://example.com/weather\n上海今天阴"

    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
        tool_executor=executor,
    )
    assert client.reply(MESSAGES) == "上海今天 4.5°C，阴。"
    assert executed == [("web_search", {"query": "上海天气"})]
    calls = factory.client.chat.completions.calls
    assert calls[0]["tools"] is not None
    assert calls[0]["tool_choice"] == "auto"
    assert calls[1]["messages"][-1]["role"] == "tool"
    assert "上海天气预报" in calls[1]["messages"][-1]["content"]


def test_tool_failure_is_reported_back_to_model():
    call = FakeToolCall("call_1", "get_weather", '{"city": "上海"}')
    first = FakeToolResponse(FakeToolMessage(None, [call]))
    second = FakeResponse("天气查询暂时失败。")
    factory = FakeFactory([first, second])

    def executor(name, arguments, context):
        raise RuntimeError("boom")

    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
        tool_executor=executor,
    )
    assert client.reply(MESSAGES) == "天气查询暂时失败。"
    tool_message = factory.client.chat.completions.calls[1]["messages"][-1]
    assert "工具执行失败" in tool_message["content"]


def test_tool_call_loop_passes_context_to_executor():
    call = FakeToolCall("call_1", "get_chat_history", '{"hours": 1}')
    first = FakeToolResponse(FakeToolMessage(None, [call]))
    second = FakeResponse("今天群里在聊装修。")
    factory = FakeFactory([first, second])
    executed = []

    def executor(name, arguments, context):
        executed.append((name, arguments, context))
        return "10:00 张三：在聊装修"

    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
        tool_executor=executor,
    )
    assert (
        client.reply(
            MESSAGES, tool_context={"group": "家庭群", "sender": "张三"}
        )
        == "今天群里在聊装修。"
    )
    assert executed == [
        (
            "get_chat_history",
            {"hours": 1},
            {"group": "家庭群", "sender": "张三"},
        )
    ]


def test_multimodal_content_list_is_passed_through():
    factory = FakeFactory([FakeResponse("好的")])
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
    )
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "看图"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,AAA"},
                },
            ],
        }
    ]
    assert client.reply(messages) == "好的"
    assert factory.client.chat.completions.calls[0]["messages"] == messages


def _tool_schemas():
    return [
        {"type": "function", "function": {"name": "web_search"}},
        {"type": "function", "function": {"name": "get_weather"}},
    ]


def test_allowed_tools_filters_schemas_and_blocks_unlisted_tool():
    call = FakeToolCall("call_1", "web_search", '{"query": "随便问问"}')
    first = FakeToolResponse(FakeToolMessage(None, [call]))
    second = FakeResponse("这题不用搜。")
    factory = FakeFactory([first, second])
    executed = []

    def executor(name, arguments, context):
        executed.append(name)
        return "should not run"

    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
        tool_executor=executor,
        tool_schemas=_tool_schemas(),
    )
    assert (
        client.reply(
            MESSAGES, allowed_tools={"get_weather", "get_chat_history"}
        )
        == "这题不用搜。"
    )
    assert executed == []
    first_call = factory.client.chat.completions.calls[0]
    assert [
        schema["function"]["name"] for schema in first_call["tools"]
    ] == ["get_weather"]
    tool_message = factory.client.chat.completions.calls[1]["messages"][-1]
    assert "工具未启用" in tool_message["content"]


def test_allowed_tools_with_no_matching_schemas_skips_tool_offer():
    factory = FakeFactory([FakeResponse("直接回答")])
    executed = []
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
        tool_executor=lambda name, arguments, context: executed.append(
            name
        )
        or "x",
        tool_schemas=[
            {"type": "function", "function": {"name": "web_search"}}
        ],
    )
    assert (
        client.reply(MESSAGES, allowed_tools={"get_weather"})
        == "直接回答"
    )
    assert "tools" not in factory.client.chat.completions.calls[0]
    assert executed == []
