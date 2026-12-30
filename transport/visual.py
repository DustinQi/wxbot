from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from bridge.actions import QuoteTarget
from bridge.dedupe import MessageTracker
from bridge.layout import (
    INPUT_AREA_RATIO,
    PLACEHOLDER_SENDER,
    group_allowed,
    mentions_bot,
    normalize_text,
    parse_group_title,
    parse_messages,
    pick_sender_label,
    preview_is_stale,
    sender_is_bot,
    sidebar_preview,
)
from bridge.models import OcrRow, ParsedMessage, ParsedQuote
from config import Config
from transport.base import Message, QuotedMessage


SENDER_RECOVERY_SCALE = 2.0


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
        sender_resolver: Callable[[str, str], str] | None = None,
        known_sender_names: Callable[[str], Sequence[str]] | None = None,
        crop_image: Callable[[Any, float, float, float, float], Any]
        | None = None,
        scale_image: Callable[[Any, float], Any] | None = None,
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
        self._sender_resolver = sender_resolver
        self._known_sender_names = known_sender_names
        self._crop_image = crop_image
        self._scale_image = scale_image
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

    def _canonical_sender(self, group: str, sender: str) -> str:
        if self._sender_resolver is None or not sender.strip():
            return sender
        try:
            resolved = self._sender_resolver(group, sender)
        except Exception:
            self._logger.exception(
                "sender resolver failed; using raw name"
            )
            return sender
        return resolved or sender

    def _quote_targets_bot(
        self, group: str, quote: ParsedQuote | None
    ) -> bool:
        if quote is None:
            return False
        sender = self._canonical_sender(group, quote.sender)
        return sender_is_bot(
            sender,
            self._config.bot_nickname,
            self._config.bot_nickname_aliases,
        )

    def _recover_sender(
        self,
        image: Any,
        message: Any,
        width: int,
        height: int,
    ) -> str | None:
        if self._crop_image is None:
            return None
        chat_left = width * self._config.chat_pane_x_ratio
        x0 = max(chat_left, message.x - 80)
        x1 = min(float(width), message.x + 300)
        y0 = max(0.0, message.y - 90)
        y1 = min(float(height), message.y - 2)
        if x1 <= x0 or y1 <= y0:
            return None
        scale = (
            SENDER_RECOVERY_SCALE
            if self._scale_image is not None
            else 1.0
        )
        try:
            cropped = self._crop_image(
                image, x0, y0, x1 - x0, y1 - y0
            )
            if scale != 1.0:
                cropped = self._scale_image(cropped, scale)
            rows = self._ocr(cropped)
        except Exception as exc:
            self._logger.warning("sender recovery failed: %s", exc)
            return None
        translated = [
            replace(
                row,
                x=row.x / scale + x0,
                y=row.y / scale + y0,
                w=row.w / scale,
                h=row.h / scale,
            )
            for row in rows
        ]
        return pick_sender_label(
            translated,
            bubble_x=message.x,
            bubble_y=message.y,
            bubble_h=message.h,
        )

    def _recover_quotes(
        self,
        image: Any,
        messages: list[ParsedMessage],
        *,
        group: str,
        width: int,
        height: int,
        is_muted: Callable[[OcrRow], bool] | None,
        known_sender_names: Sequence[str],
    ) -> list[ParsedMessage]:
        """Re-OCR the chat pane beneath new messages when a full-screen
        OCR pass drops the light-grey quote card.

        Vision sometimes returns the dark message bubble but none of the
        quote lines below it. Cropping just the chat pane (and reusing the
        parsed rows here) makes those lines visible to OCR without paying
        for a second full-window pass on every poll.
        """
        if (
            not messages
            or self._crop_image is None
            or is_muted is None
            or not self._tracker.initialized
        ):
            return messages

        config = self._config
        candidates = [
            index
            for index, message in enumerate(messages)
            if message.direction == "in"
            and message.quote is None
            and not self._tracker.is_seen(message)
            and not mentions_bot(
                message.text,
                config.bot_nickname,
                config.bot_nickname_aliases,
            )
        ]
        if not candidates:
            return messages

        chat_left = width * config.chat_pane_x_ratio
        input_top = height * INPUT_AREA_RATIO
        for index in reversed(candidates[-3:]):
            message = messages[index]
            next_top = (
                messages[index + 1].y
                if index + 1 < len(messages)
                else input_top
            )
            y0 = max(0.0, message.y - 2.0)
            y1 = min(input_top, next_top - 1.0)
            if y1 - y0 < 8:
                continue
            try:
                cropped = self._crop_image(
                    image,
                    chat_left,
                    y0,
                    width - chat_left,
                    y1 - y0,
                )
                crop_rows = self._ocr(cropped)
            except Exception:
                self._logger.exception("quote crop OCR failed")
                continue
            if not crop_rows:
                continue

            translated = [
                replace(
                    row,
                    x=row.x + chat_left,
                    y=row.y + y0,
                )
                for row in crop_rows
            ]
            try:
                recovered = parse_messages(
                    translated,
                    width,
                    height,
                    group,
                    config.chat_pane_x_ratio,
                    is_muted=is_muted,
                    known_sender_names=known_sender_names,
                )
            except Exception:
                self._logger.exception("quote crop parse failed")
                continue

            expected = normalize_text(message.text)
            for candidate in recovered:
                if candidate.quote is None:
                    continue
                observed = normalize_text(candidate.text)
                if expected not in observed and observed not in expected:
                    continue
                targets_bot = self._quote_targets_bot(
                    group, candidate.quote
                )
                if targets_bot:
                    # The next full OCR pass may still miss the quote and
                    # return the plain message. Remember that variant too,
                    # otherwise the crop would run again every poll.
                    self._tracker.remember_seen(message)
                messages[index] = replace(
                    message, quote=candidate.quote
                )
                self._logger.info(
                    "recovered quote sender=%s for message at y=%.0f "
                    "bot=%s",
                    candidate.quote.sender,
                    message.y,
                    targets_bot,
                )
                return messages
        return messages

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

    def poll(
        self, *, allow_refresh: bool = True
    ) -> list[Message] | None:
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

        known_sender_names: Sequence[str] = ()
        if self._known_sender_names is not None:
            try:
                known_sender_names = self._known_sender_names(title)
            except Exception:
                self._logger.exception(
                    "known sender names provider failed"
                )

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
            known_sender_names=known_sender_names,
        )
        if self._tracker.initialized:
            messages = self._recover_quotes(
                image,
                messages,
                group=title,
                width=width,
                height=height,
                is_muted=is_muted,
                known_sender_names=known_sender_names,
            )
        has_actionable_mention = any(
            message.direction == "in"
            and not self._tracker.is_seen(message)
            and (
                mentions_bot(
                    message.text,
                    config.bot_nickname,
                    config.bot_nickname_aliases,
                )
                or self._quote_targets_bot(title, message.quote)
            )
            for message in messages
        )
        if (
            allow_refresh
            and self._refresh_chat is not None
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
            if message.sender == PLACEHOLDER_SENDER:
                recovered = self._recover_sender(
                    image, message, width, height
                )
                if recovered:
                    self._logger.info(
                        "recovered sender=%s for message at y=%.0f",
                        recovered,
                        message.y,
                    )
                    message = replace(message, sender=recovered)
            sender = self._canonical_sender(title, message.sender)
            is_at_me = mentions_bot(
                message.text,
                config.bot_nickname,
                config.bot_nickname_aliases,
            ) or self._quote_targets_bot(title, message.quote)
            quote = None
            if is_at_me and message.quote is not None:
                quote = self._resolve_quote(
                    message.quote, image, rows
                )
                if quote is not None:
                    quote = replace(
                        quote,
                        sender=self._canonical_sender(
                            title, quote.sender
                        ),
                    )
            result.append(
                Message(
                    group=message.group,
                    sender=sender,
                    text=message.text,
                    is_at_me=is_at_me,
                    msg_ref=QuoteTarget(
                        sender, message.text, message.y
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

    def send_voice(self, group: str, audio_path: str) -> bool:
        send_voice = getattr(self._sender, "send_voice", None)
        if send_voice is None:
            return False
        return bool(send_voice(audio_path))

    def send_image(self, group: str, image_path: str) -> bool:
        send_image = getattr(self._sender, "send_image", None)
        if send_image is None:
            return False
        return bool(send_image(image_path))
