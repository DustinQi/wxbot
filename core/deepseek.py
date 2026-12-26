from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from collections.abc import Callable, Collection, Sequence
from typing import Any

from core.web_tools import WEB_TOOL_SCHEMAS


TOOL_RESULT_MAX_CHARS = 8000
NATIVE_SEARCH_TOOL = {"type": "deepseek_web_search"}
NATIVE_READ_URL_TOOL = {"type": "deepseek_read_url"}
NATIVE_WEB_THINKING_DISABLED = {"thinking": {"type": "disabled"}}
NATIVE_WEB_THINKING_ENABLED = {"thinking": {"type": "enabled"}}


class DeepSeekError(RuntimeError):
    pass


@dataclass
class NativeWebReply:
    text: str
    server_tool_calls: list[dict[str, Any]] = field(default_factory=list)


def _plain_data(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return {key: _plain_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_data(item) for item in value]
    return value


def _native_tool_calls(
    server_tool_calls: Any,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    if not isinstance(server_tool_calls, list):
        return calls
    for step in server_tool_calls:
        if not isinstance(step, dict):
            continue
        for call in step.get("calls") or []:
            if isinstance(call, dict):
                calls.append(call)
    return calls


class DeepSeekClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout_s: float = 20.0,
        max_attempts: int = 3,
        backoff_s: Sequence[float] = (1.0, 2.0),
        client_factory: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        logger: logging.Logger | None = None,
        tool_executor: Callable[[str, dict[str, Any], Any], str]
        | None = None,
        tool_schemas: Sequence[dict[str, Any]] | None = None,
        max_tool_rounds: int = 3,
    ) -> None:
        if max_attempts <= 0:
            raise ValueError("max_attempts must be positive")
        self._model = model
        self._max_attempts = max_attempts
        self._backoff_s = tuple(backoff_s)
        self._sleep = sleep
        self._logger = logger
        self._tool_executor = tool_executor
        self._tool_schemas = list(
            tool_schemas
            if tool_schemas is not None
            else (WEB_TOOL_SCHEMAS if tool_executor else ())
        )
        self._max_tool_rounds = max(1, max_tool_rounds)
        if client_factory is None:
            from openai import OpenAI

            def client_factory(**kwargs: Any) -> Any:
                return OpenAI(
                    api_key=kwargs["api_key"],
                    base_url=kwargs["base_url"],
                    timeout=kwargs["timeout"],
                )

        self._client = client_factory(
            api_key=api_key, base_url=base_url, timeout=timeout_s
        )

    def _request(
        self,
        messages: list[dict[str, Any]],
        use_tools: bool,
        tool_schemas: Sequence[dict[str, Any]] | None = None,
        extra_body: dict[str, Any] | None = None,
        auto_tool_choice: bool = True,
    ) -> Any:
        last_error: Exception | None = None

        for attempt in range(self._max_attempts):
            if self._logger is not None:
                self._logger.info(
                    "DeepSeek request model=%s attempt=%d tools=%s",
                    self._model,
                    attempt + 1,
                    bool(use_tools),
                )
            try:
                kwargs: dict[str, Any] = {
                    "model": self._model,
                    "messages": messages,
                    "temperature": 0.7,
                }
                if extra_body:
                    kwargs["extra_body"] = dict(extra_body)
                if use_tools:
                    kwargs["tools"] = (
                        list(tool_schemas)
                        if tool_schemas is not None
                        else self._tool_schemas
                    )
                    if auto_tool_choice:
                        kwargs["tool_choice"] = "auto"
                response = self._client.chat.completions.create(**kwargs)
                message = response.choices[0].message
                tool_calls = getattr(message, "tool_calls", None) or []
                content = getattr(message, "content", None)
                if not tool_calls and (
                    content is None or not str(content).strip()
                ):
                    raise ValueError("empty response")
                if self._logger is not None:
                    usage = getattr(response, "usage", None)
                    if usage is not None:
                        self._logger.info(
                            "DeepSeek usage prompt=%s completion=%s total=%s",
                            getattr(usage, "prompt_tokens", None),
                            getattr(usage, "completion_tokens", None),
                            getattr(usage, "total_tokens", None),
                        )
                        server_usage = _plain_data(
                            getattr(usage, "server_tool_use", None)
                        )
                        if isinstance(server_usage, dict):
                            self._logger.info(
                                "DeepSeek server tool usage %s",
                                " ".join(
                                    f"{key}={value}"
                                    for key, value in sorted(
                                        server_usage.items()
                                    )
                                ),
                            )
                return message
            except Exception as exc:  # noqa: BLE001 - retry any provider error
                if self._logger is not None:
                    self._logger.warning(
                        "DeepSeek attempt %d failed: %s",
                        attempt + 1,
                        exc,
                    )
                last_error = exc
                if attempt + 1 < self._max_attempts:
                    if self._backoff_s:
                        delay = self._backoff_s[
                            min(attempt, len(self._backoff_s) - 1)
                        ]
                    else:
                        delay = 0.0
                    self._sleep(delay)

        raise DeepSeekError(
            f"DeepSeek request failed after {self._max_attempts} attempts"
        ) from last_error

    def _tool_call_parts(self, call: Any) -> tuple[str, str, Any]:
        function = getattr(call, "function", None)
        name = str(getattr(function, "name", "") or "")
        arguments = str(getattr(function, "arguments", "") or "{}")
        return name, arguments, call

    def reply(
        self,
        messages: list[dict[str, Any]],
        tool_context: Any = None,
        allowed_tools: Collection[str] | None = None,
    ) -> str:
        allowed = (
            set(allowed_tools) if allowed_tools is not None else None
        )
        schemas = self._tool_schemas
        if allowed is not None:
            schemas = [
                schema
                for schema in schemas
                if schema.get("function", {}).get("name") in allowed
            ]
        if self._tool_executor is None or not schemas:
            message = self._request(messages, use_tools=False)
            return str(message.content).strip()

        conversation: list[dict[str, Any]] = [
            dict(message) for message in messages
        ]
        for round_index in range(self._max_tool_rounds + 1):
            use_tools = round_index < self._max_tool_rounds
            message = self._request(
                conversation,
                use_tools=use_tools,
                tool_schemas=schemas,
            )
            tool_calls = getattr(message, "tool_calls", None) or []
            if not tool_calls:
                content = getattr(message, "content", None)
                if content is None or not str(content).strip():
                    raise DeepSeekError("DeepSeek returned empty content")
                return str(content).strip()

            assistant_tool_calls: list[dict[str, Any]] = []
            for call in tool_calls:
                name, arguments, _ = self._tool_call_parts(call)
                assistant_tool_calls.append(
                    {
                        "id": str(getattr(call, "id", "") or ""),
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": arguments,
                        },
                    }
                )
            conversation.append(
                {
                    "role": "assistant",
                    "content": getattr(message, "content", None) or "",
                    "tool_calls": assistant_tool_calls,
                }
            )
            for call in tool_calls:
                name, arguments, _ = self._tool_call_parts(call)
                try:
                    parsed = json.loads(arguments or "{}")
                except (TypeError, json.JSONDecodeError):
                    parsed = {}
                if not isinstance(parsed, dict):
                    parsed = {}
                if self._logger is not None:
                    self._logger.info(
                        "DeepSeek tool call name=%s args=%s",
                        name,
                        parsed,
                    )
                if allowed is not None and name not in allowed:
                    result = f"工具未启用：{name}"
                else:
                    try:
                        result = self._tool_executor(
                            name, parsed, tool_context
                        )
                    except Exception as exc:  # noqa: BLE001 - tool failure to model
                        if self._logger is not None:
                            self._logger.warning(
                                "DeepSeek tool %s failed: %s", name, exc
                            )
                        result = f"工具执行失败：{exc}"
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(getattr(call, "id", "") or ""),
                        "content": str(result)[:TOOL_RESULT_MAX_CHARS],
                    }
                )

        raise DeepSeekError("DeepSeek tool loop exceeded max rounds")

    def reply_native_web(
        self,
        messages: list[dict[str, Any]],
        *,
        use_search: bool = False,
        use_read_url: bool = False,
        deep_thinking: bool = False,
    ) -> NativeWebReply:
        """Call DeepSeek server-side web tools without local tool execution.

        Thinking is enabled only when the caller detected an explicit
        deep-thinking instruction and the search tool is declared; then
        ``deepseek_web_search`` runs DeepSeek's multi-step deep search.
        Otherwise thinking is disabled for regular web search. No client
        function tools are sent in the same request.
        """
        tools: list[dict[str, str]] = []
        if use_search:
            tools.append(dict(NATIVE_SEARCH_TOOL))
        if use_read_url:
            tools.append(dict(NATIVE_READ_URL_TOOL))
        if not tools:
            raise ValueError(
                "at least one native DeepSeek web tool is required"
            )
        thinking_enabled = bool(deep_thinking and use_search)
        thinking_payload = (
            NATIVE_WEB_THINKING_ENABLED
            if thinking_enabled
            else NATIVE_WEB_THINKING_DISABLED
        )

        message = self._request(
            messages,
            use_tools=True,
            tool_schemas=tools,
            extra_body=thinking_payload,
            auto_tool_choice=False,
        )
        content = str(getattr(message, "content", "") or "").strip()
        raw_calls = _plain_data(
            getattr(message, "server_tool_calls", None) or []
        )
        server_calls = raw_calls if isinstance(raw_calls, list) else []
        calls = _native_tool_calls(server_calls)
        completed = sum(
            1 for call in calls if call.get("status") == "completed"
        )
        annotations = _plain_data(
            getattr(message, "annotations", None) or []
        )
        annotation_count = (
            len(annotations) if isinstance(annotations, list) else 0
        )
        if self._logger is not None:
            self._logger.info(
                "DeepSeek native web requested=%s thinking=%s calls=%d "
                "completed=%d annotations=%d",
                ",".join(tool["type"] for tool in tools),
                "enabled" if thinking_enabled else "disabled",
                len(calls),
                completed,
                annotation_count,
            )
        if not calls:
            if thinking_enabled:
                # Deep reasoning can finish without searching (for example a
                # conceptual question). Keep that reasoned answer instead of
                # treating it as a web-tool failure and falling back.
                return NativeWebReply(text=content, server_tool_calls=[])
            raise DeepSeekError("DeepSeek native web tools were not used")
        if completed == 0:
            errors = sorted(
                {
                    str(call.get("error") or "unknown")
                    for call in calls
                }
            )
            raise DeepSeekError(
                "DeepSeek native web tools failed: " + ", ".join(errors)
            )
        return NativeWebReply(
            text=content,
            server_tool_calls=[
                call for call in server_calls if isinstance(call, dict)
            ],
        )
