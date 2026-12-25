from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from bridge.layout import (
    is_mentionable_sender,
    normalize_text,
    strip_bot_mentions,
)
from config import Config
from core.chat import ChatService
from core.collector import ChatCollector
from core.quota import QUOTA_NOTICE, QuotaStore
from core.split import split_reply
from transport.base import Message, Transport

EMPTY_MENTION_PROMPT = (
    "（只@了你，没说想干嘛；主动问一下我想干嘛，"
    "简短一句，用你平时的语言风格）"
)


@dataclass(frozen=True)
class PendingMessage:
    message: Message
    text: str


class BotRuntime:
    def __init__(
        self,
        *,
        transport: Transport,
        chat: ChatService,
        config: Config,
        logger: logging.Logger,
        collector: ChatCollector | None = None,
        quota: QuotaStore | None = None,
    ) -> None:
        self._transport = transport
        self._chat = chat
        self._config = config
        self._logger = logger
        self._collector = collector
        self._quota = quota
        self._pending: deque[PendingMessage] = deque()

    @property
    def current_group(self) -> str | None:
        return self._transport.active_group

    def _send_with_quote(self, message: Message, text: str) -> bool:
        config = self._config
        if config.quote_mode == "native":
            if message.msg_ref is not None:
                return self._transport.send_quote(
                    message.group, message.msg_ref, text
                )
            sender = message.sender.strip()
            if config.quote_fallback_mention and is_mentionable_sender(
                sender
            ):
                text = f"@{sender} {text}"
        elif config.quote_mode == "text":
            sender = message.sender.strip()
            if is_mentionable_sender(sender):
                text = f"@{sender} {text}"
        return self._transport.send_text(message.group, text)

    def _ingest(self, messages: list[Message]) -> None:
        config = self._config
        for message in messages:
            if self._collector is not None:
                try:
                    self._collector.append(
                        message.group, message.sender, message.text
                    )
                except Exception:
                    self._logger.exception(
                        "chat collector failed; continuing without collecting"
                    )
            if config.log_message_text:
                self._logger.info(
                    "new message from %s: %s",
                    message.sender,
                    message.text[:200],
                )
            else:
                self._logger.info(
                    "new message from %s: %d chars",
                    message.sender,
                    len(message.text),
                )
            if message.quote is not None:
                self._logger.info(
                    "message quote kind=%s sender=%s chars=%d image=%s",
                    message.quote.kind,
                    message.quote.sender,
                    len(message.quote.text),
                    bool(message.quote.image_data_url),
                )
            if not message.is_at_me:
                continue
            cleaned = strip_bot_mentions(
                message.text,
                config.bot_nickname,
                config.bot_nickname_aliases,
            )
            if not normalize_text(cleaned) and message.quote is None:
                self._logger.info(
                    "empty mention from %s; asking intent",
                    message.sender,
                )
                cleaned = EMPTY_MENTION_PROMPT
            if self._quota is not None:
                decision = self._quota.check_and_consume(
                    message.group, message.sender
                )
                if not decision.allowed:
                    if (
                        decision.send_notice
                        and config.quota_notice_enabled
                    ):
                        try:
                            sent = self._send_with_quote(
                                message, QUOTA_NOTICE
                            )
                            self._logger.info(
                                "quota notice group=%s sender=%s ok=%s",
                                message.group,
                                message.sender,
                                sent,
                            )
                        except Exception:
                            self._logger.exception(
                                "failed to send quota notice"
                            )
                    else:
                        self._logger.info(
                            "quota exceeded group=%s sender=%s used=%d/%d",
                            message.group,
                            message.sender,
                            decision.used,
                            decision.limit,
                        )
                    continue
            if len(self._pending) >= config.max_pending_messages:
                self._logger.warning("pending queue full; dropping message")
                continue
            self._pending.append(PendingMessage(message, cleaned))

    def tick(self) -> None:
        config = self._config
        batch = self._transport.poll()
        if batch is None:
            return
        self._ingest(batch)

        while self._pending:
            pending = self._pending.popleft()
            message = pending.message
            started = time.monotonic()
            if message.quote is not None:
                result = self._chat.handle_group_message(
                    message.group,
                    message.sender,
                    pending.text,
                    quote=message.quote,
                )
            else:
                result = self._chat.handle_group_message(
                    message.group, message.sender, pending.text
                )
            elapsed = time.monotonic() - started
            quote_kind = (
                message.quote.kind
                if message.quote is not None
                else "none"
            )
            self._logger.info(
                "chat group=%s sender=%s elapsed=%.2fs reply_chars=%d "
                "error=%s quote=%s",
                message.group,
                message.sender,
                elapsed,
                len(result.reply) if result.reply else 0,
                result.error,
                quote_kind,
            )
            if result.error:
                self._logger.error("chat error: %s", result.error)
            if not result.reply:
                continue

            chunks = split_reply(result.reply, config.max_reply_chars)
            self._logger.info("reply chunks=%d", len(chunks))
            for index, chunk in enumerate(chunks, start=1):
                batch = self._transport.poll()
                if batch is None:
                    self._logger.warning(
                        "group no longer whitelisted; aborting send"
                    )
                    return
                self._ingest(batch)
                if index == 1:
                    ok = self._send_with_quote(message, chunk)
                else:
                    ok = self._transport.send_text(
                        message.group, chunk
                    )
                self._logger.info(
                    "send chunk=%d/%d ok=%s",
                    index,
                    len(chunks),
                    ok,
                )
                if not ok:
                    self._logger.error("failed to send reply chunk")
                    break
                batch = self._transport.poll()
                if batch is not None:
                    self._ingest(batch)

    def run_forever(self, sleep: Callable[[float], None]) -> None:
        delays = (1.0, 2.0, 5.0, 10.0, 30.0)
        failure_index = 0

        while True:
            try:
                self.tick()
                failure_index = 0
            except Exception:
                self._logger.exception("monitor tick failed")
                sleep(delays[min(failure_index, len(delays) - 1)])
                failure_index += 1
                continue
            sleep(self._config.poll_interval_seconds)
