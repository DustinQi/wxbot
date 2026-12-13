from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from bridge.layout import INPUT_AREA_RATIO, normalize_text
from bridge.models import OcrRow
from bridge.window import WindowInfo, image_to_screen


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


def find_send_button(rows: Sequence[OcrRow]) -> OcrRow | None:
    for row in rows:
        if normalize_text(row.text) == "发送":
            return row
    return None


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
    return image_to_screen(
        window,
        row.x + row.w / 2,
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
    threshold = chat_left + 0.55 * chat_width
    for row in rows:
        if row.x + row.w / 2 <= threshold:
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
    threshold = chat_left + 0.55 * chat_width
    input_top = image_height * INPUT_AREA_RATIO
    for row in rows:
        if row.y < input_top:
            continue
        if row.x + row.w / 2 > threshold:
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


class Sender:
    def __init__(self, deps: ActionDeps) -> None:
        self._deps = deps

    def send_text(self, text: str) -> bool:
        if not text.strip():
            return False

        deps = self._deps
        window = deps.get_window()
        if window is None:
            return False

        deps.activate()
        deps.ensure_unminimized(window)
        deps.sleep(0.3)

        input_x, input_y = input_click_point(window)
        deps.click(input_x, input_y)
        deps.sleep(0.1)
        deps.clear_input()
        deps.sleep(0.05)
        deps.paste(text)
        deps.sleep(0.2)

        image = deps.capture_region(window)
        rows = deps.ocr(image)
        button = find_send_button(rows)
        if button is None:
            return False

        width, height = deps.image_size(image)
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
        if _input_has_text(
            rows, text, width, height, deps.chat_pane_x_ratio
        ):
            deps.clear_input()
        return False
