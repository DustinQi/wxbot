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
