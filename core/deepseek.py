from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from typing import Any


class DeepSeekError(RuntimeError):
    pass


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
    ) -> None:
        if max_attempts <= 0:
            raise ValueError("max_attempts must be positive")
        self._model = model
        self._max_attempts = max_attempts
        self._backoff_s = tuple(backoff_s)
        self._sleep = sleep
        self._logger = logger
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

    def reply(self, messages: list[dict[str, str]]) -> str:
        last_error: Exception | None = None

        for attempt in range(self._max_attempts):
            if self._logger is not None:
                self._logger.info(
                    "DeepSeek request model=%s attempt=%d",
                    self._model,
                    attempt + 1,
                )
            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=0.7,
                )
                content = response.choices[0].message.content
                if content is None or not str(content).strip():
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
                return str(content).strip()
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
