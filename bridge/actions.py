from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bridge.layout import (
    INPUT_AREA_RATIO,
    OUTGOING_MIN_X_RATIO,
    PLACEHOLDER_SENDER,
    TITLE_HEIGHT_RATIO,
    is_mentionable_sender,
    normalize_sender,
    normalize_text,
    sender_matches,
    split_quote_label,
)
from bridge.models import OcrRow
from bridge.voice_actions import VoiceMessageSender
from bridge.window import WindowInfo, image_to_screen

SEND_BUTTON_ATTEMPTS = 3
SEND_BUTTON_RETRY_SLEEP_S = 0.2
QUOTE_CONFIRM_PROBE_CHARS = 12
QUOTE_CARD_CLOSE_OFFSET = 40.0


@dataclass
class ActionDeps:
    get_window: Callable[[], WindowInfo | None]
    capture_region: Callable[[WindowInfo], Any]
    ocr: Callable[[Any], list[OcrRow]]
    image_size: Callable[[Any], tuple[int, int]]
    click: Callable[[float, float], None]
    paste: Callable[[str], None]
    clear_input: Callable[[], None]
    activate: Callable[[], None]
    ensure_unminimized: Callable[[WindowInfo], None]
    sleep: Callable[[float], None]
    settle_s: float
    chat_pane_x_ratio: float
    right_click: Callable[[float, float], None] = lambda x, y: None
    press_escape: Callable[[], None] = lambda: None
    quote_mode: str = "native"
    quote_fallback_mention: bool = True
    logger: logging.Logger | None = None
    capture_screen: Callable[[], tuple[Any, float, float]] | None = None
    paste_image: Callable[[str], None] | None = None


@dataclass(frozen=True)
class QuoteTarget:
    sender: str
    text: str
    y: float


def _label_matches(text: str, label: str) -> bool:
    normalized = normalize_text(text)
    if normalized == label:
        return True
    return (
        normalized.endswith(label)
        and len(normalized) <= len(label) + 2
    )


def find_quote_menu_item(rows: Sequence[OcrRow]) -> OcrRow | None:
    fallback: OcrRow | None = None
    for row in rows:
        if normalize_text(row.text) == "引用":
            return row
        if fallback is None and _label_matches(row.text, "引用"):
            fallback = row
    return fallback


def _text_matches(target: str, row_text: str) -> bool:
    if target == row_text:
        return True
    if len(target) >= 4 and target in row_text:
        return True
    if len(row_text) >= 4 and row_text in target:
        return True
    return False


def _sender_matches(
    rows: Sequence[OcrRow], candidate: OcrRow, sender: str
) -> bool:
    target = normalize_sender(sender)
    if not target or target == "群成员":
        return True
    for row in rows:
        if not (0 < candidate.y - row.y <= 90):
            continue
        if abs(row.x - candidate.x) > 60:
            continue
        if sender_matches(sender, row.text):
            return True
    return False


def locate_quote_target(
    rows: Sequence[OcrRow],
    image_width: int,
    image_height: int,
    chat_pane_x_ratio: float,
    target: QuoteTarget,
) -> OcrRow | None:
    chat_left = image_width * chat_pane_x_ratio
    chat_width = image_width - chat_left
    incoming_limit = chat_left + 0.55 * chat_width
    top = image_height * TITLE_HEIGHT_RATIO
    bottom = image_height * INPUT_AREA_RATIO
    first_line = normalize_text(target.text.split("\n")[0])
    if not first_line:
        return None

    best: OcrRow | None = None
    best_distance: float | None = None
    for row in rows:
        row_text = normalize_text(row.text)
        if not row_text:
            continue
        if row.y < top or row.y >= bottom:
            continue
        if row.x + row.w / 2 > incoming_limit:
            continue
        if not _text_matches(first_line, row_text):
            continue
        if not _sender_matches(rows, row, target.sender):
            continue
        distance = abs(row.y - target.y)
        if best is None or best_distance is None or distance < best_distance:
            best = row
            best_distance = distance

    if best is None or best_distance is None:
        return None
    if best_distance > 0.5 * image_height:
        return None
    return best


def find_send_button(
    rows: Sequence[OcrRow],
    input_top: float | None = None,
    min_x: float | None = None,
) -> OcrRow | None:
    fallback: OcrRow | None = None
    for row in rows:
        normalized = normalize_text(row.text)
        exact = normalized == "发送"
        if not exact and not _label_matches(row.text, "发送"):
            continue
        if input_top is not None and row.y < input_top:
            continue
        if min_x is not None and row.x + row.w / 2 < min_x:
            continue
        if exact:
            return row
        if fallback is None:
            fallback = row
    return fallback


def input_click_point(window: WindowInfo) -> tuple[float, float]:
    return (
        window.x + 0.65 * window.width,
        window.y + 0.84 * window.height,
    )


def send_button_click_point(
    window: WindowInfo,
    row: OcrRow,
    image_width: int,
    image_height: int,
) -> tuple[float, float]:
    normalized = normalize_text(row.text)
    offset_ratio = 0.5
    if normalized != "发送" and normalized.endswith("发送"):
        extra = len(normalized) - len("发送")
        offset_ratio = min(0.85, 0.65 + 0.05 * extra)
    return image_to_screen(
        window,
        row.x + row.w * offset_ratio,
        row.y + row.h / 2,
        image_width,
        image_height,
    )


def _text_prefix(text: str) -> str:
    return normalize_text(text)[:10]


def _has_outgoing_text(
    rows: Sequence[OcrRow],
    text: str,
    image_width: int,
    image_height: int,
    chat_pane_x_ratio: float,
) -> bool:
    prefix = _text_prefix(text)
    if not prefix:
        return False
    chat_left = image_width * chat_pane_x_ratio
    chat_width = image_width - chat_left
    threshold = chat_left + OUTGOING_MIN_X_RATIO * chat_width
    for row in rows:
        if row.x < threshold:
            continue
        if prefix in normalize_text(row.text):
            return True
    return False


def _input_has_text(
    rows: Sequence[OcrRow],
    text: str,
    image_width: int,
    image_height: int,
    chat_pane_x_ratio: float,
) -> bool:
    prefix = _text_prefix(text)
    if not prefix:
        return False
    chat_left = image_width * chat_pane_x_ratio
    chat_width = image_width - chat_left
    threshold = chat_left + OUTGOING_MIN_X_RATIO * chat_width
    for row in rows:
        if row.x < chat_left or row.x >= threshold:
            continue
        if prefix in normalize_text(row.text):
            return True
    return False


def verify_sent(
    rows: Sequence[OcrRow],
    text: str,
    image_width: int,
    image_height: int,
    chat_pane_x_ratio: float,
) -> bool:
    return _has_outgoing_text(
        rows, text, image_width, image_height, chat_pane_x_ratio
    ) and not _input_has_text(
        rows, text, image_width, image_height, chat_pane_x_ratio
    )


def _input_area_rows(
    rows: Sequence[OcrRow], image_height: int
) -> list[OcrRow]:
    threshold = image_height * INPUT_AREA_RATIO
    return sorted(
        (row for row in rows if row.y > threshold and row.text.strip()),
        key=lambda row: (row.y, row.x),
    )


def quote_card_confirmed(
    rows: Sequence[OcrRow],
    image_height: int,
    quote: QuoteTarget,
) -> bool:
    input_rows = _input_area_rows(rows, image_height)
    if not input_rows:
        return False
    first_line = normalize_text(quote.text.split("\n")[0])
    if not first_line:
        return False
    joined = "".join(normalize_text(row.text) for row in input_rows)
    probe = first_line[:QUOTE_CONFIRM_PROBE_CHARS]
    if not probe or probe not in joined:
        return False
    sender_key = normalize_sender(quote.sender)
    if not sender_key or sender_key == PLACEHOLDER_SENDER:
        return True
    for row in input_rows:
        split = split_quote_label(row.text)
        if split is None:
            continue
        if sender_matches(quote.sender, split[0]):
            return True
    return False


def find_quote_card_row(
    rows: Sequence[OcrRow], image_height: int
) -> OcrRow | None:
    for row in _input_area_rows(rows, image_height):
        if split_quote_label(row.text) is not None:
            return row
    return None


def quote_card_close_point(
    window: WindowInfo,
    row: OcrRow,
    image_width: int,
    image_height: int,
) -> tuple[float, float]:
    return image_to_screen(
        window,
        row.x + row.w + QUOTE_CARD_CLOSE_OFFSET,
        row.y + row.h / 2,
        image_width,
        image_height,
    )


class Sender:
    def __init__(
        self,
        deps: ActionDeps,
        *,
        voice_input_device: str = "BlackHole 2ch",
        voice_output_device: str = "Apple Virtual Sound Device",
    ) -> None:
        self._deps = deps
        self._voice_sender = VoiceMessageSender(
            deps,
            input_device=voice_input_device,
            output_device=voice_output_device,
        )

    def send_voice(self, audio_path: str) -> bool:
        return self._voice_sender.send(audio_path)

    def _warn(self, message: str) -> None:
        if self._deps.logger is not None:
            self._deps.logger.warning(message)

    def _prepare_quote(self, window, quote: QuoteTarget) -> bool:
        deps = self._deps
        image = deps.capture_region(window)
        rows = deps.ocr(image)
        width, height = deps.image_size(image)
        target_row = locate_quote_target(
            rows, width, height, deps.chat_pane_x_ratio, quote
        )
        if target_row is None:
            self._warn("quote target not found; falling back")
            return False

        target_x, target_y = image_to_screen(
            window,
            target_row.x + target_row.w / 2,
            target_row.y + target_row.h / 2,
            width,
            height,
        )
        deps.right_click(target_x, target_y)
        deps.sleep(0.7)

        screen_capture = getattr(deps, "capture_screen", None)
        screen_data = screen_capture() if screen_capture is not None else None
        if screen_data is not None:
            menu_image, screen_w, screen_h = screen_data
            menu_rows = deps.ocr(menu_image)
            menu_width, menu_height = deps.image_size(menu_image)
            menu_item = find_quote_menu_item(menu_rows)
            if menu_item is None:
                deps.press_escape()
                deps.sleep(0.3)
                self._warn("quote menu item not found; falling back")
                return False
            menu_x = (
                menu_item.x + menu_item.w / 2
            ) * screen_w / menu_width
            menu_y = (
                menu_item.y + menu_item.h / 2
            ) * screen_h / menu_height
        else:
            menu_image = deps.capture_region(window)
            menu_rows = deps.ocr(menu_image)
            menu_width, menu_height = deps.image_size(menu_image)
            menu_item = find_quote_menu_item(menu_rows)
            if menu_item is None:
                deps.press_escape()
                deps.sleep(0.3)
                self._warn("quote menu item not found; falling back")
                return False
            menu_x, menu_y = image_to_screen(
                window,
                menu_item.x + menu_item.w / 2,
                menu_item.y + menu_item.h / 2,
                menu_width,
                menu_height,
            )
        deps.click(menu_x, menu_y)
        deps.sleep(0.5)

        quote_image = deps.capture_region(window)
        quote_rows = deps.ocr(quote_image)
        quote_width, quote_height = deps.image_size(quote_image)
        quoted = quote_card_confirmed(
            quote_rows, quote_height, quote
        )
        if not quoted:
            card_row = find_quote_card_row(quote_rows, quote_height)
            if card_row is not None:
                close_x, close_y = quote_card_close_point(
                    window, card_row, quote_width, quote_height
                )
                deps.click(close_x, close_y)
                deps.sleep(0.3)
            deps.press_escape()
            deps.sleep(0.3)
            self._warn("quote block not confirmed; falling back")
            return False
        return True

    def _send_prepared(self, text: str, quoted: bool, window) -> bool:
        deps = self._deps
        if not quoted:
            input_x, input_y = input_click_point(window)
            deps.click(input_x, input_y)
            deps.sleep(0.1)
            deps.clear_input()
            deps.sleep(0.05)
        deps.paste(text)
        deps.sleep(0.2)

        button = None
        width = height = 0
        for attempt in range(SEND_BUTTON_ATTEMPTS):
            image = deps.capture_region(window)
            rows = deps.ocr(image)
            width, height = deps.image_size(image)
            chat_left = width * deps.chat_pane_x_ratio
            button = find_send_button(
                rows,
                input_top=height * INPUT_AREA_RATIO,
                min_x=chat_left + 0.55 * (width - chat_left),
            )
            if button is not None:
                break
            if attempt + 1 < SEND_BUTTON_ATTEMPTS:
                deps.sleep(SEND_BUTTON_RETRY_SLEEP_S)
        if button is None:
            deps.clear_input()
            self._warn("send button not found; cleared draft")
            return False

        send_x, send_y = send_button_click_point(window, button, width, height)
        deps.click(send_x, send_y)
        deps.sleep(deps.settle_s)

        image = deps.capture_region(window)
        rows = deps.ocr(image)
        width, height = deps.image_size(image)
        if verify_sent(
            rows, text, width, height, deps.chat_pane_x_ratio
        ):
            return True
        if not _input_has_text(
            rows, text, width, height, deps.chat_pane_x_ratio
        ):
            return True

        deps.click(send_x, send_y)
        deps.sleep(deps.settle_s)
        image = deps.capture_region(window)
        rows = deps.ocr(image)
        width, height = deps.image_size(image)
        if verify_sent(
            rows, text, width, height, deps.chat_pane_x_ratio
        ):
            return True
        if not _input_has_text(
            rows, text, width, height, deps.chat_pane_x_ratio
        ):
            return True
        deps.clear_input()
        return False

    def send_text(
        self, text: str, quote: QuoteTarget | None = None
    ) -> bool:
        if not text.strip():
            return False

        deps = self._deps
        window = deps.get_window()
        if window is None:
            return False

        deps.activate()
        deps.ensure_unminimized(window)
        deps.sleep(0.3)

        quoted = False
        if quote is not None and deps.quote_mode == "native":
            input_x, input_y = input_click_point(window)
            deps.click(input_x, input_y)
            deps.sleep(0.1)
            deps.clear_input()
            deps.sleep(0.05)
            quoted = self._prepare_quote(window, quote)
        if quote is not None and not quoted:
            if deps.quote_mode == "text" or (
                deps.quote_mode == "native" and deps.quote_fallback_mention
            ):
                sender = quote.sender.strip()
                if is_mentionable_sender(sender):
                    text = f"@{sender} {text}"

        return self._send_prepared(text, quoted, window)

    def send_image(self, image_path: str) -> bool:
        deps = self._deps
        path = Path(image_path)
        if not path.is_file() or path.stat().st_size <= 0:
            self._warn("image file missing or empty; not sending")
            return False
        paste_image = getattr(deps, "paste_image", None)
        if paste_image is None:
            self._warn("image paste is not wired; cannot send image")
            return False
        window = deps.get_window()
        if window is None:
            return False
        try:
            deps.activate()
            deps.ensure_unminimized(window)
            deps.sleep(0.3)
            input_x, input_y = input_click_point(window)
            deps.click(input_x, input_y)
            deps.sleep(0.1)
            deps.clear_input()
            deps.sleep(0.05)
            paste_image(str(path))
            deps.sleep(0.8)

            button = None
            width = height = 0
            for attempt in range(SEND_BUTTON_ATTEMPTS):
                image = deps.capture_region(window)
                rows = deps.ocr(image)
                width, height = deps.image_size(image)
                chat_left = width * deps.chat_pane_x_ratio
                button = find_send_button(
                    rows,
                    input_top=height * INPUT_AREA_RATIO,
                    min_x=chat_left + 0.55 * (width - chat_left),
                )
                if button is not None:
                    break
                if attempt + 1 < SEND_BUTTON_ATTEMPTS:
                    deps.sleep(SEND_BUTTON_RETRY_SLEEP_S)
            if button is None:
                deps.clear_input()
                self._warn(
                    "send button not found after image paste; cleared draft"
                )
                return False
            send_x, send_y = send_button_click_point(
                window, button, width, height
            )
            deps.click(send_x, send_y)
            deps.sleep(deps.settle_s + 0.3)
            return True
        except Exception as exc:  # noqa: BLE001 - image send result
            self._warn(f"image send failed: {exc}")
            try:
                deps.clear_input()
            except Exception:
                pass
            return False
