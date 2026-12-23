from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from bridge.actions import QuoteTarget
from bridge.dedupe import MessageTracker
from bridge.layout import (
    group_allowed,
    mentions_bot,
    normalize_text,
    parse_group_title,
    parse_messages,
    preview_is_stale,
    sidebar_preview,
)
from bridge.models import OcrRow, ParsedQuote
from config import Config
from transport.base import Message, QuotedMessage


class VisualTransport:
    _STALE_RETRY_SECONDS = 30.0
    _FOCUS_RETRY_SECONDS = 5.0

    def __init__(
        self,
        *,
        capture: Callable[[], Any],
        ocr: Callable[[Any], list[OcrRow]],
        image_size: Callable[[Any], tuple[int, int]],
        tracker: MessageTracker,
        sender: Any,
        config: Config,
        logger: logging.Logger,
        refresh_chat: Callable[[], None] | None = None,
        switch_chat_refresh: Callable[[], None] | None = None,
        focus_chat: Callable[[], bool] | None = None,
        quote_resolver: Any | None = None,
        quote_row_checker: Callable[[Any], Callable[[OcrRow], bool]]
        | None = None,
    ) -> None:
        self._capture = capture
        self._ocr = ocr
        self._image_size = image_size
        self._tracker = tracker
        self._sender = sender
        self._config = config
        self._logger = logger
        self._refresh_chat = refresh_chat
        self._switch_chat_refresh = switch_chat_refresh
        self._focus_chat = focus_chat
        self._quote_resolver = quote_resolver
        self._quote_row_checker = quote_row_checker
        self._current_group: str | None = None
        self._saw_allowed_group = False
        self._last_focus_at: float | None = None
        self._focus_warned = False
        self._stale_preview = ""
        self._stale_attempts = 0
        self._stale_warned = False
        self._last_refresh_at = 0.0

    @property
    def active_group(self) -> str | None:
        return self._current_group

    def _maybe_focus(self) -> None:
        if self._focus_chat is None or self._saw_allowed_group:
            return
        now = time.monotonic()
        if (
            self._last_focus_at is not None
            and now - self._last_focus_at < self._FOCUS_RETRY_SECONDS
        ):
            return
        self._last_focus_at = now
        self._logger.info(
            "no whitelisted group active; attempting auto-focus"
        )
        if self._focus_chat():
            self._focus_warned = False
            self._logger.info("auto-focus click sent")
        elif not self._focus_warned:
            self._focus_warned = True
            self._logger.warning(
                "auto-focus did not find target chat; will retry"
            )

    def _next_stale_action(self, now: float) -> str | None:
        if self._stale_attempts == 0:
            return "scroll"
        if self._stale_attempts == 1:
            if self._switch_chat_refresh is not None:
                return "switch"
            if now - self._last_refresh_at >= self._STALE_RETRY_SECONDS:
                return "scroll"
            return None
        if now - self._last_refresh_at >= self._STALE_RETRY_SECONDS:
            if self._switch_chat_refresh is not None:
                return "switch"
            return "scroll"
        return None

    def poll(self) -> list[Message] | None:
        image = self._capture()
        if image is None:
            self._logger.warning("capture returned no image")
            return []

        rows = self._ocr(image)
        if not rows:
            self._logger.warning("OCR returned no rows")
            return []

        width, height = self._image_size(image)
        if width <= 0 or height <= 0:
            self._logger.warning("invalid image size")
            return []

        config = self._config
        title = parse_group_title(
            rows, width, height, config.chat_pane_x_ratio
        )
        if not group_allowed(
            title, config.allowed_groups, config.allowed_group_aliases
        ):
            self._logger.debug(
                "ignoring non-whitelisted group: %r", title
            )
            self._maybe_focus()
            return None
        self._saw_allowed_group = True

        group_changed = (
            self._current_group is not None
            and self._current_group != title
        )
        is_muted = (
            self._quote_row_checker(image)
            if self._quote_row_checker is not None
            else None
        )
        messages = parse_messages(
            rows,
            width,
            height,
            title,
            config.chat_pane_x_ratio,
            is_muted=is_muted,
        )
        has_actionable_mention = any(
            message.direction == "in"
            and mentions_bot(
                message.text,
                config.bot_nickname,
                config.bot_nickname_aliases,
            )
            for message in messages
        )
        if (
            self._refresh_chat is not None
            and not has_actionable_mention
        ):
            preview = sidebar_preview(
                rows, title, width, height, config.chat_pane_x_ratio
            )
            if preview_is_stale(preview, messages):
                self._current_group = title
                content = normalize_text(preview)
                if content != self._stale_preview:
                    self._stale_preview = content
                    self._stale_attempts = 0
                    self._stale_warned = False
                    self._last_refresh_at = 0.0
                now = time.monotonic()
                action = self._next_stale_action(now)
                if action is not None:
                    self._stale_attempts += 1
                    self._last_refresh_at = now
                    self._tracker.baseline(messages)
                    if action == "scroll":
                        self._logger.info(
                            "chat pane stale (%s); refreshing",
                            preview[:40],
                        )
                        self._refresh_chat()
                    else:
                        self._logger.info(
                            "chat pane still stale (%s); switching chats "
                            "to refresh",
                            preview[:40],
                        )
                        if self._switch_chat_refresh is not None:
                            self._switch_chat_refresh()
                    return []
                if not self._stale_warned:
                    self._stale_warned = True
                    self._logger.warning(
                        "chat pane still stale (%s); continuing with "
                        "current frame",
                        preview[:40],
                    )
            else:
                self._stale_preview = ""
                self._stale_attempts = 0
                self._stale_warned = False
                self._last_refresh_at = 0.0

        self._current_group = title
        if group_changed:
            self._tracker.baseline(messages)
            self._logger.info(
                "group changed to %s; baseline reset", title
            )
            return []

        result: list[Message] = []
        for message in self._tracker.observe(messages):
            if message.direction != "in":
                continue
            is_at_me = mentions_bot(
                message.text,
                config.bot_nickname,
                config.bot_nickname_aliases,
            )
            quote = None
            if is_at_me and message.quote is not None:
                quote = self._resolve_quote(
                    message.quote, image, rows
                )
            result.append(
                Message(
                    group=message.group,
                    sender=message.sender,
                    text=message.text,
                    is_at_me=is_at_me,
                    msg_ref=QuoteTarget(
                        message.sender, message.text, message.y
                    ),
                    quote=quote,
                )
            )
        return result

    def _resolve_quote(
        self,
        parsed_quote: ParsedQuote,
        image: Any,
        rows: list[OcrRow],
    ) -> QuotedMessage:
        sender = parsed_quote.sender
        try:
            if parsed_quote.has_image_hint:
                resolver = self._quote_resolver
                if resolver is None:
                    return QuotedMessage(
                        sender=sender, kind="unknown"
                    )
                result = resolver.resolve_image(
                    sender,
                    image,
                    rows,
                    label_row=parsed_quote.label_row,
                )
                if result is not None and result.is_image:
                    self._logger.info(
                        "quote resolved kind=image sender=%s image=%s",
                        sender,
                        bool(result.data_url),
                    )
                    return QuotedMessage(
                        sender=sender,
                        image_data_url=result.data_url,
                        kind="image",
                    )
                if not parsed_quote.text:
                    self._logger.info(
                        "quote resolved kind=unknown sender=%s",
                        sender,
                    )
                    return QuotedMessage(
                        sender=sender, kind="unknown"
                    )
            if parsed_quote.text:
                text = parsed_quote.text
                if (
                    parsed_quote.truncated
                    and self._quote_resolver is not None
                ):
                    try:
                        text = self._quote_resolver.resolve_text(
                            sender, text, True
                        )
                    except Exception:
                        self._logger.exception(
                            "quote text resolver failed; using snippet"
                        )
                        text = parsed_quote.text
                self._logger.info(
                    "quote resolved kind=text sender=%s chars=%d",
                    sender,
                    len(text),
                )
                return QuotedMessage(
                    sender=sender, text=text, kind="text"
                )
            return QuotedMessage(sender=sender, kind="unknown")
        except Exception:
            self._logger.exception("quote resolution failed")
            if parsed_quote.text:
                return QuotedMessage(
                    sender=sender,
                    text=parsed_quote.text,
                    kind="text",
                )
            return QuotedMessage(sender=sender, kind="unknown")

    def send_text(self, group: str, text: str) -> bool:
        return bool(self._sender.send_text(text))

    def send_quote(
        self, group: str, msg_ref: Any, text: str
    ) -> bool:
        if msg_ref is None:
            return self.send_text(group, text)
        return bool(self._sender.send_text(text, quote=msg_ref))
