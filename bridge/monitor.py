"""Compatibility facade wiring the visual transport into BotRuntime.

New code should construct a Transport implementation directly and pass it to
``core.runtime.BotRuntime``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from bridge.actions import Sender
from bridge.dedupe import MessageTracker
from bridge.models import OcrRow
from config import Config
from core.chat import ChatService
from core.collector import ChatCollector
from core.quota import QuotaStore
from core.runtime import BotRuntime
from transport.visual import VisualTransport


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
    collector: ChatCollector | None = None
    quota: QuotaStore | None = None
    refresh_chat: Callable[[], None] | None = None
    switch_chat_refresh: Callable[[], None] | None = None
    focus_chat: Callable[[], bool] | None = None
    quote_resolver: Any = None
    quote_row_checker: (
        Callable[[Any], Callable[[OcrRow], bool]] | None
    ) = None
    sender_resolver: Callable[[str, str], str] | None = None
    known_sender_names: Callable[[str], Sequence[str]] | None = None
    crop_image: (
        Callable[[Any, float, float, float, float], Any] | None
    ) = None
    scale_image: Callable[[Any, float], Any] | None = None
    image_search: Any = None
    local_memes: Any = None
    image_rules: Any = None
    image_intent: Any = None
    morning_greeting: Any = None
    goodnight_greeting: Any = None


class Monitor:
    def __init__(self, deps: MonitorDeps) -> None:
        self._deps = deps
        self._transport = VisualTransport(
            capture=deps.capture,
            ocr=deps.ocr,
            image_size=deps.image_size,
            tracker=deps.tracker,
            sender=deps.sender,
            config=deps.config,
            logger=deps.logger,
            refresh_chat=deps.refresh_chat,
            switch_chat_refresh=deps.switch_chat_refresh,
            focus_chat=deps.focus_chat,
            quote_resolver=deps.quote_resolver,
            quote_row_checker=deps.quote_row_checker,
            sender_resolver=deps.sender_resolver,
            known_sender_names=deps.known_sender_names,
            crop_image=deps.crop_image,
            scale_image=deps.scale_image,
        )
        self._runtime = BotRuntime(
            transport=self._transport,
            chat=deps.chat,
            config=deps.config,
            logger=deps.logger,
            collector=deps.collector,
            quota=deps.quota,
            image_search=deps.image_search,
            local_memes=deps.local_memes,
            image_rules=deps.image_rules,
            image_intent=deps.image_intent,
            morning_greeting=deps.morning_greeting,
            goodnight_greeting=deps.goodnight_greeting,
        )

    @property
    def current_group(self) -> str | None:
        return self._transport.active_group

    def tick(self) -> None:
        self._runtime.tick()

    def run_forever(self) -> None:
        self._runtime.run_forever(self._deps.sleep)
