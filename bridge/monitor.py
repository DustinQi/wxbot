from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bridge.actions import Sender
from bridge.dedupe import MessageTracker
from bridge.layout import (
    group_allowed,
    mentions_bot,
    parse_group_title,
    parse_messages,
)
from bridge.models import OcrRow, ParsedMessage
from config import Config
from core.chat import ChatService
from core.split import split_reply


@dataclass
class MonitorDeps:
    capture: Callable[[], Any]
    ocr: Callable[[Any], list[OcrRow]]
    image_size: Callable[[Any], tuple[int, int]]
    tracker: MessageTracker
    chat: ChatService
    sender: Sender
    config: Config
    logger: logging.Logger
    sleep: Callable[[float], None]


class Monitor:
    def __init__(self, deps: MonitorDeps) -> None:
        self._deps = deps
        self._pending: deque[ParsedMessage] = deque()

    def _capture_new(self) -> bool:
        deps = self._deps
        image = deps.capture()
        if image is None:
            deps.logger.warning("capture returned no image")
            return True

        rows = deps.ocr(image)
        if not rows:
            deps.logger.warning("OCR returned no rows")
            return True

        width, height = deps.image_size(image)
        if width <= 0 or height <= 0:
            deps.logger.warning("invalid image size")
            return True

        title = parse_group_title(
            rows, width, height, deps.config.chat_pane_x_ratio
        )
        if not group_allowed(
            title,
            deps.config.allowed_groups,
            deps.config.allowed_group_aliases,
        ):
            deps.logger.debug("ignoring non-whitelisted group: %r", title)
            return False

        messages = parse_messages(
            rows, width, height, title, deps.config.chat_pane_x_ratio
        )
        for message in deps.tracker.observe(messages):
            if message.direction != "in":
                continue
            if deps.config.log_message_text:
                deps.logger.info(
                    "new message from %s: %s",
                    message.sender,
                    message.text[:200],
                )
            else:
                deps.logger.info(
                    "new message from %s: %d chars",
                    message.sender,
                    len(message.text),
                )
            if not mentions_bot(
                message.text,
                deps.config.bot_nickname,
                deps.config.bot_nickname_aliases,
            ):
                continue
            if len(self._pending) >= deps.config.max_pending_messages:
                deps.logger.warning("pending queue full; dropping message")
                continue
            self._pending.append(message)
        return True

    def tick(self) -> None:
        deps = self._deps
        if not self._capture_new():
            return

        while self._pending:
            message = self._pending.popleft()
            started = time.monotonic()
            result = deps.chat.handle_group_message(
                message.group, message.sender, message.text
            )
            elapsed = time.monotonic() - started
            deps.logger.info(
                "chat group=%s sender=%s elapsed=%.2fs reply_chars=%d error=%s",
                message.group,
                message.sender,
                elapsed,
                len(result.reply) if result.reply else 0,
                result.error,
            )
            if result.error:
                deps.logger.error("chat error: %s", result.error)
            if not result.reply:
                continue

            chunks = split_reply(
                result.reply, deps.config.max_reply_chars
            )
            deps.logger.info("reply chunks=%d", len(chunks))
            for index, chunk in enumerate(chunks, start=1):
                if not self._capture_new():
                    deps.logger.warning(
                        "group no longer whitelisted; aborting send"
                    )
                    return
                ok = deps.sender.send_text(chunk)
                deps.logger.info(
                    "send chunk=%d/%d ok=%s",
                    index,
                    len(chunks),
                    ok,
                )
                if not ok:
                    deps.logger.error("failed to send reply chunk")
                    break
                self._capture_new()

    def run_forever(self) -> None:
        deps = self._deps
        delays = (1.0, 2.0, 5.0, 10.0, 30.0)
        failure_index = 0

        while True:
            try:
                self.tick()
                failure_index = 0
            except Exception:
                deps.logger.exception("monitor tick failed")
                deps.sleep(delays[min(failure_index, len(delays) - 1)])
                failure_index += 1
                continue
            deps.sleep(deps.config.poll_interval_seconds)
