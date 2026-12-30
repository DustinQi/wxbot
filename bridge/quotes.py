from __future__ import annotations

import logging
import math
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from bridge.capture import (
    BBox,
    PixelBuffer,
    find_non_background_bbox,
)
from bridge.layout import (
    INPUT_AREA_RATIO,
    TITLE_HEIGHT_RATIO,
    normalize_sender,
    normalize_text,
    parse_group_title,
    parse_messages,
)
from bridge.models import OcrRow, ParsedMessage
from bridge.window import WindowInfo, image_to_screen

JUMP_MENU_WAIT_S = 0.7
JUMP_WAIT_S = 0.8
JUMP_RETURN_WAIT_S = 0.3
JUMP_SCROLL_STEP_LINES = 3
JUMP_MAX_EXTRA_CAPTURES = 2
RETURN_BUTTON_MAX_WIDTH = 200.0
COPY_MENU_WAIT_S = 0.7
COPY_CLICK_WAIT_S = 0.3
VIEWER_POLL_INTERVAL_S = 0.25
VIEWER_POLL_ATTEMPTS = 10
VIEWER_RENDER_POLL_INTERVAL_S = 0.25
VIEWER_RENDER_POLL_ATTEMPTS = 16
VIEWER_MIN_OPAQUE_RATIO = 0.5
VIEWER_CONTENT_TOP_RATIO = 0.12
VIEWER_CONTENT_BACKGROUND = (255, 255, 255)
VIEWER_CONTENT_TOLERANCE = 18
VIEWER_CONTENT_MIN_SIZE = 40
ESCAPE_WAIT_S = 0.5
THUMBNAIL_MIN_SIZE = 20
IMAGE_MAX_EDGE = 1280
IMAGE_JPEG_QUALITY = 0.85


@dataclass(frozen=True)
class ImageQuoteResult:
    is_image: bool
    data_url: str | None = None


@dataclass
class QuoteResolverDeps:
    get_window: Callable[[], WindowInfo | None]
    capture_window: Callable[[WindowInfo], Any]
    capture_screen: Callable[[], tuple[Any, float, float]]
    ocr: Callable[[Any], list[OcrRow]]
    image_size: Callable[[Any], tuple[int, int]]
    image_pixels: Callable[[Any], Any]
    click: Callable[[float, float], None]
    right_click: Callable[[float, float], None]
    press_escape: Callable[[], None]
    activate: Callable[[], None]
    sleep: Callable[[float], None]
    restore_bottom: Callable[[], None]
    is_muted: Callable[[Any, OcrRow], bool]
    scroll_chat: Callable[[int], None] = lambda lines: None
    read_clipboard: Callable[[], str] = lambda: ""
    list_window_ids: Callable[[], set[int]] = lambda: set()
    find_viewer_window: Callable[
        [WindowInfo, set[int]], WindowInfo | None
    ] = lambda window, exclude_ids: None
    encode_image_data_url: Callable[..., str] = (
        lambda image, **kwargs: ""
    )
    crop_image: Callable[[Any, float, float, float, float], Any] = (
        lambda image, x, y, w, h: image
    )
    chat_pane_x_ratio: float = 0.32
    bot_nickname: str = ""
    bot_nickname_aliases: tuple[str, ...] = ()
    logger: logging.Logger | None = None


def _snippet_prefix(snippet: str) -> str:
    for line in snippet.splitlines():
        text = normalize_text(line).rstrip("…⋯.").rstrip(".")
        if text:
            return text[:8]
    return ""


def find_quote_label_row(
    rows: Sequence[OcrRow],
    sender: str,
    snippet: str,
    image_width: int,
    image_height: int,
    chat_pane_x_ratio: float,
    is_muted: Callable[[OcrRow], bool],
    exact_label: bool = False,
    prefer_y: float | None = None,
) -> OcrRow | None:
    target = normalize_text(sender)
    if not target:
        return None
    prefix = _snippet_prefix(snippet)
    if not exact_label and not prefix:
        return None
    chat_left = image_width * chat_pane_x_ratio
    top = image_height * TITLE_HEIGHT_RATIO
    bottom = image_height * INPUT_AREA_RATIO
    label_prefix = target + ":"
    candidates: list[OcrRow] = []
    for row in rows:
        if row.x < chat_left or row.y < top or row.y >= bottom:
            continue
        if not row.text.strip() or not is_muted(row):
            continue
        normalized = normalize_text(row.text)
        if not normalized.startswith(label_prefix):
            continue
        if exact_label:
            if normalized != label_prefix:
                continue
        elif prefix not in normalized:
            continue
        candidates.append(row)
    if not candidates:
        return None
    if prefer_y is not None:
        return min(
            candidates,
            key=lambda row: (abs(row.y - prefer_y), -row.y),
        )
    return max(candidates, key=lambda row: row.y)


def find_locate_menu_item(rows: Sequence[OcrRow]) -> OcrRow | None:
    for row in rows:
        text = normalize_text(row.text)
        if "定位到原文位置" in text or (
            "定位" in text and "原文" in text
        ):
            return row
    return None


def find_return_button(
    rows: Sequence[OcrRow], label: str
) -> OcrRow | None:
    target = normalize_text(label)
    for row in rows:
        normalized = normalize_text(row.text)
        if target not in normalized:
            continue
        if len(normalized) <= len(target) + 1:
            return row
        width = min(row.w, RETURN_BUTTON_MAX_WIDTH)
        return OcrRow(
            row.text,
            row.x + row.w - width,
            row.y,
            width,
            row.h,
            row.confidence,
        )
    return None


def find_copy_menu_item(
    rows: Sequence[OcrRow],
    click_x: float,
    click_y: float,
    screen_w: float,
    screen_h: float,
    image_w: int,
    image_h: int,
) -> OcrRow | None:
    if image_w <= 0 or image_h <= 0:
        return None
    best: OcrRow | None = None
    best_dist: float | None = None
    for row in rows:
        normalized = normalize_text(row.text)
        if not (
            normalized == "复制"
            or (normalized.endswith("复制") and len(normalized) <= 4)
        ):
            continue
        row_x = (row.x + row.w / 2) * screen_w / image_w
        row_y = (row.y + row.h / 2) * screen_h / image_h
        dx = abs(row_x - click_x)
        dy = abs(row_y - click_y)
        if dx > 400 or dy > 400:
            continue
        distance = dx + dy
        if best is None or best_dist is None or distance < best_dist:
            best = row
            best_dist = distance
    return best


def _expected_direction(
    sender: str, bot_nickname: str, bot_nickname_aliases: Sequence[str]
) -> str | None:
    target = normalize_sender(sender)
    bot_names = {
        normalize_sender(name)
        for name in (bot_nickname, *bot_nickname_aliases)
        if name
    }
    if target and target in bot_names:
        return "out"
    if target and target != "群成员":
        return "in"
    return None


def _sender_ok(
    message: ParsedMessage,
    expected_direction: str | None,
    target_sender: str,
) -> bool:
    if expected_direction != "in" or not target_sender or target_sender == "群成员":
        return True
    sender = normalize_sender(message.sender)
    if not sender or sender == "群成员":
        return True
    return sender == target_sender


def find_original_start_row(
    rows: Sequence[OcrRow],
    sender: str,
    snippet: str,
    image_width: int,
    image_height: int,
    chat_pane_x_ratio: float,
    is_muted: Callable[[OcrRow], bool],
    bot_nickname: str = "",
    bot_nickname_aliases: Sequence[str] = (),
) -> OcrRow | None:
    snippet_norm = normalize_text(snippet).rstrip("…⋯.")
    if not snippet_norm:
        return None
    expected = _expected_direction(
        sender, bot_nickname, bot_nickname_aliases
    )
    chat_left = image_width * chat_pane_x_ratio
    chat_width = image_width - chat_left
    threshold = chat_left + 0.55 * chat_width
    top = image_height * TITLE_HEIGHT_RATIO
    bottom = image_height * INPUT_AREA_RATIO
    best: OcrRow | None = None
    best_key: tuple[int, int, int] | None = None
    for row in rows:
        if row.x < chat_left or row.y < top or row.y >= bottom:
            continue
        if not row.text.strip() or is_muted(row):
            continue
        normalized = normalize_text(row.text)
        if len(normalized) < 2 and normalized != snippet_norm:
            continue
        common = 0
        for left, right in zip(normalized, snippet_norm):
            if left != right:
                break
            common += 1
        prefix_match = snippet_norm.startswith(normalized) and len(normalized) >= 2
        if not prefix_match and common < 4:
            continue
        is_out = (
            row.x + row.w / 2 > threshold
        )
        side_penalty = 0
        if expected == "out" and not is_out:
            side_penalty = 1
        elif expected == "in" and is_out:
            side_penalty = 1
        key = (side_penalty, -common, int(row.y))
        if best_key is None or key < best_key:
            best_key = key
            best = row
    return best


def extract_original_text(
    messages: Sequence[ParsedMessage],
    sender: str,
    snippet: str,
    bot_nickname: str = "",
    bot_nickname_aliases: Sequence[str] = (),
) -> str | None:
    prefix = _snippet_prefix(snippet)
    if not prefix:
        return None
    snippet_norm = normalize_text(snippet).rstrip("…⋯.")
    expected = _expected_direction(
        sender, bot_nickname, bot_nickname_aliases
    )
    target_sender = normalize_sender(sender)

    def direction_ok(message: ParsedMessage) -> bool:
        if expected is None:
            return True
        return message.direction == expected

    start_index: int | None = None
    for index, message in enumerate(messages):
        if not direction_ok(message) or not _sender_ok(
            message, expected, target_sender
        ):
            continue
        normalized = normalize_text(message.text)
        if not normalized:
            continue
        if (
            snippet_norm.startswith(normalized)
            or normalized.startswith(prefix)
            or prefix in normalized
        ):
            start_index = index
            break
    if start_index is None:
        return None

    parts = [messages[start_index]]
    previous = messages[start_index]
    for message in messages[start_index + 1 :]:
        if not direction_ok(message) or not _sender_ok(
            message, expected, target_sender
        ):
            break
        gap = message.y - previous.bottom
        if gap > 2.5 * max(previous.h, message.h, 1.0):
            break
        parts.append(message)
        previous = message
    return "\n".join(message.text for message in parts)


def extract_visible_text(
    messages: Sequence[ParsedMessage],
    sender: str,
    snippet: str,
    bot_nickname: str = "",
    bot_nickname_aliases: Sequence[str] = (),
) -> str | None:
    if not snippet.strip():
        return None
    expected = _expected_direction(
        sender, bot_nickname, bot_nickname_aliases
    )
    target_sender = normalize_sender(sender)
    parts: list[str] = []
    for message in messages:
        if expected is not None and message.direction != expected:
            continue
        if not _sender_ok(message, expected, target_sender):
            continue
        if message.text.strip():
            parts.append(message.text)
    if not parts:
        return None
    return "\n".join(parts)


def merge_ocr_text(existing: str, new: str) -> str:
    existing_lines = [line for line in existing.splitlines() if line.strip()]
    new_lines = [line for line in new.splitlines() if line.strip()]
    if not existing_lines:
        return "\n".join(new_lines)
    if not new_lines:
        return "\n".join(existing_lines)
    existing_norm = [normalize_text(line) for line in existing_lines]
    new_norm = [normalize_text(line) for line in new_lines]
    max_k = min(len(existing_lines), len(new_lines))
    for k in range(max_k, 0, -1):
        if existing_norm[-k:] == new_norm[:k]:
            return "\n".join(existing_lines + new_lines[k:])
    if len("".join(new_norm)) > len("".join(existing_norm)):
        return "\n".join(new_lines)
    return "\n".join(existing_lines)


def _find_thumbnail_component(
    pixels: Any,
    region: BBox,
    exclude: Sequence[BBox],
    *,
    background: tuple[int, int, int] = (250, 250, 250),
    tolerance: int = 25,
    min_width: int = THUMBNAIL_MIN_SIZE,
    min_height: int = THUMBNAIL_MIN_SIZE,
) -> BBox | None:
    x0 = max(0, int(math.floor(region.x)))
    y0 = max(0, int(math.floor(region.y)))
    x1 = min(pixels.width, int(math.ceil(region.x + region.w)))
    y1 = min(pixels.height, int(math.ceil(region.y + region.h)))
    rw = x1 - x0
    rh = y1 - y0
    if rw <= 0 or rh <= 0:
        return None
    blocked = bytearray(rw * rh)
    for box in exclude:
        ex0 = max(x0, int(math.floor(box.x)))
        ey0 = max(y0, int(math.floor(box.y)))
        ex1 = min(x1, int(math.ceil(box.x + box.w)))
        ey1 = min(y1, int(math.ceil(box.y + box.h)))
        if ex1 <= ex0 or ey1 <= ey0:
            continue
        for yy in range(ey0 - y0, ey1 - y0):
            start = yy * rw + (ex0 - x0)
            end = yy * rw + (ex1 - x0)
            blocked[start:end] = b"\x01" * (end - start)
    rgba = pixels.rgba
    stride = pixels.width * 4
    fg = bytearray(rw * rh)
    for yy in range(rh):
        base = (y0 + yy) * stride + x0 * 4
        row = yy * rw
        for xx in range(rw):
            idx = row + xx
            if blocked[idx]:
                continue
            off = base + xx * 4
            if (
                abs(rgba[off] - background[0])
                + abs(rgba[off + 1] - background[1])
                + abs(rgba[off + 2] - background[2])
                > tolerance
            ):
                fg[idx] = 1
    visited = bytearray(rw * rh)
    best: tuple[int, BBox] | None = None
    for start in range(rw * rh):
        if not fg[start] or visited[start]:
            continue
        stack = [start]
        visited[start] = 1
        min_x = max_x = start % rw
        min_y = max_y = start // rw
        count = 0
        while stack:
            idx = stack.pop()
            count += 1
            xx = idx % rw
            yy = idx // rw
            if xx < min_x:
                min_x = xx
            if xx > max_x:
                max_x = xx
            if yy < min_y:
                min_y = yy
            if yy > max_y:
                max_y = yy
            for neighbor in (
                idx - 1 if xx > 0 else -1,
                idx + 1 if xx + 1 < rw else -1,
                idx - rw if yy > 0 else -1,
                idx + rw if yy + 1 < rh else -1,
            ):
                if (
                    neighbor >= 0
                    and fg[neighbor]
                    and not visited[neighbor]
                ):
                    visited[neighbor] = 1
                    stack.append(neighbor)
        box_w = max_x - min_x + 1
        box_h = max_y - min_y + 1
        if box_w < min_width or box_h < min_height:
            continue
        ratio = box_w / max(box_h, 1.0)
        if ratio < 0.2 or ratio > 5.0:
            continue
        if (
            min_x <= 0
            or min_y <= 0
            or max_x >= rw - 1
            or max_y >= rh - 1
        ):
            continue
        box = BBox(
            float(x0 + min_x),
            float(y0 + min_y),
            float(box_w),
            float(box_h),
        )
        if best is None or count > best[0]:
            best = (count, box)
    return best[1] if best is not None else None


def locate_thumbnail(
    pixels: Any,
    label_row: OcrRow,
    image_width: int,
    image_height: int,
    rows: Sequence[OcrRow],
    chat_pane_x_ratio: float,
) -> BBox | None:
    chat_left = image_width * chat_pane_x_ratio
    max_quote_width = max(0.0, 0.5 * (image_width - chat_left))
    regions = [
        BBox(
            label_row.x + label_row.w + 2,
            label_row.y - 0.5 * label_row.h,
            max(
                0.0,
                min(
                    image_width - (label_row.x + label_row.w + 2),
                    max_quote_width,
                ),
            ),
            4.0 * label_row.h,
        ),
        BBox(
            label_row.x,
            label_row.y + label_row.h - 2,
            max(0.0, min(image_width - label_row.x, max_quote_width)),
            4.0 * label_row.h,
        ),
    ]
    exclude = [BBox(row.x, row.y, row.w, row.h) for row in rows]
    for region in regions:
        if region.w <= 0 or region.h <= 0:
            continue
        box = _find_thumbnail_component(
            pixels, region, exclude
        )
        if box is not None:
            return box
    return None


class QuoteResolver:
    def __init__(self, deps: QuoteResolverDeps) -> None:
        self._deps = deps

    def _warn(self, message: str) -> None:
        if self._deps.logger is not None:
            self._deps.logger.warning(message)

    def _info(self, message: str) -> None:
        if self._deps.logger is not None:
            self._deps.logger.info(message)

    def resolve_text(
        self, sender: str, snippet: str, truncated: bool
    ) -> str:
        if not truncated:
            return snippet
        prefix = _snippet_prefix(snippet)
        if not prefix:
            return snippet
        deps = self._deps
        window: WindowInfo | None = None
        menu_open = False
        jumped = False
        try:
            window = deps.get_window()
            if window is None:
                return snippet
            deps.activate()
            image = deps.capture_window(window)
            if image is None:
                return snippet
            rows = deps.ocr(image)
            width, height = deps.image_size(image)
            pixels = deps.image_pixels(image)
            label = find_quote_label_row(
                rows,
                sender,
                snippet,
                width,
                height,
                deps.chat_pane_x_ratio,
                lambda row: deps.is_muted(pixels, row),
            )
            if label is None:
                self._warn("quote label row not found; using snippet")
                return snippet
            sx, sy = image_to_screen(
                window,
                label.x + label.w / 2,
                label.y + label.h / 2,
                width,
                height,
            )
            deps.right_click(sx, sy)
            menu_open = True
            deps.sleep(JUMP_MENU_WAIT_S)
            screen_image, screen_w, screen_h = deps.capture_screen()
            menu_rows = deps.ocr(screen_image)
            menu_width, menu_height = deps.image_size(screen_image)
            locate_item = find_locate_menu_item(menu_rows)
            if locate_item is None:
                self._warn(
                    "locate menu item not found; using snippet"
                )
                return snippet
            deps.click(
                (locate_item.x + locate_item.w / 2)
                * screen_w
                / menu_width,
                (locate_item.y + locate_item.h / 2)
                * screen_h
                / menu_height,
            )
            menu_open = False
            jumped = True
            deps.sleep(JUMP_WAIT_S)

            jumped_image = deps.capture_window(window)
            if jumped_image is None:
                return snippet
            jumped_rows = deps.ocr(jumped_image)
            jw, jh = deps.image_size(jumped_image)
            j_pixels = deps.image_pixels(jumped_image)
            copied = self._try_copy_in_frame(
                window,
                sender,
                snippet,
                jumped_rows,
                jw,
                jh,
                j_pixels,
            )
            if copied is not None:
                self._info(
                    f"quote text resolved via jump chars={len(copied)}"
                )
                return copied

            jumped_messages = self._parse_frame(
                jumped_rows, jw, jh, j_pixels
            )
            text = extract_original_text(
                jumped_messages,
                sender,
                snippet,
                deps.bot_nickname,
                deps.bot_nickname_aliases,
            )
            if text is not None:
                for _ in range(JUMP_MAX_EXTRA_CAPTURES):
                    deps.scroll_chat(JUMP_SCROLL_STEP_LINES)
                    deps.sleep(JUMP_RETURN_WAIT_S)
                    extra_image = deps.capture_window(window)
                    if extra_image is None:
                        break
                    extra_rows = deps.ocr(extra_image)
                    ew, eh = deps.image_size(extra_image)
                    e_pixels = deps.image_pixels(extra_image)
                    extra_messages = self._parse_frame(
                        extra_rows, ew, eh, e_pixels
                    )
                    extra = extract_original_text(
                        extra_messages,
                        sender,
                        snippet,
                        deps.bot_nickname,
                        deps.bot_nickname_aliases,
                    )
                    if extra is None:
                        extra = extract_visible_text(
                            extra_messages,
                            sender,
                            snippet,
                            deps.bot_nickname,
                            deps.bot_nickname_aliases,
                        )
                    if extra is None:
                        break
                    merged = merge_ocr_text(text, extra)
                    if len(normalize_text(merged)) <= len(
                        normalize_text(text)
                    ):
                        break
                    text = merged
            if text is None:
                self._warn(
                    "original message not found after jump; using snippet"
                )
                return snippet
            self._info(
                f"quote text resolved via jump chars={len(text)}"
            )
            return text
        except Exception:
            if deps.logger is not None:
                deps.logger.exception(
                    "quote text resolution failed; using snippet"
                )
            return snippet
        finally:
            if menu_open:
                try:
                    deps.press_escape()
                    deps.sleep(0.2)
                except Exception:
                    pass
            if jumped:
                self._restore_position(window)

    def _try_copy_in_frame(
        self,
        window: WindowInfo,
        sender: str,
        snippet: str,
        rows: list[OcrRow],
        width: int,
        height: int,
        pixels: Any,
    ) -> str | None:
        deps = self._deps
        start_row = find_original_start_row(
            rows,
            sender,
            snippet,
            width,
            height,
            deps.chat_pane_x_ratio,
            lambda row: deps.is_muted(pixels, row),
            deps.bot_nickname,
            deps.bot_nickname_aliases,
        )
        if start_row is None:
            return None
        sx, sy = image_to_screen(
            window,
            start_row.x + start_row.w / 2,
            start_row.y + start_row.h / 2,
            width,
            height,
        )
        copy_menu_open = False
        try:
            deps.right_click(sx, sy)
            copy_menu_open = True
            deps.sleep(COPY_MENU_WAIT_S)
            screen_image, screen_w, screen_h = deps.capture_screen()
            menu_rows = deps.ocr(screen_image)
            menu_width, menu_height = deps.image_size(screen_image)
            copy_item = find_copy_menu_item(
                menu_rows,
                sx,
                sy,
                screen_w,
                screen_h,
                menu_width,
                menu_height,
            )
            if copy_item is None:
                return None
            deps.click(
                (copy_item.x + copy_item.w / 2) * screen_w / menu_width,
                (copy_item.y + copy_item.h / 2) * screen_h / menu_height,
            )
            copy_menu_open = False
            deps.sleep(COPY_CLICK_WAIT_S)
            text = (deps.read_clipboard() or "").strip()
            if not text:
                return None
            prefix = _snippet_prefix(snippet)
            if prefix and normalize_text(text).startswith(prefix):
                return text
            return None
        finally:
            if copy_menu_open:
                try:
                    deps.press_escape()
                    deps.sleep(0.2)
                except Exception:
                    pass

    def _parse_frame(
        self,
        rows: list[OcrRow],
        width: int,
        height: int,
        pixels: Any,
    ) -> list[ParsedMessage]:
        deps = self._deps
        title = parse_group_title(
            rows, width, height, deps.chat_pane_x_ratio
        )
        return parse_messages(
            rows,
            width,
            height,
            title,
            deps.chat_pane_x_ratio,
            is_muted=lambda row: deps.is_muted(pixels, row),
        )

    def _restore_position(self, window: WindowInfo | None) -> None:
        deps = self._deps
        try:
            target = window or deps.get_window()
            if target is not None:
                image = deps.capture_window(target)
                if image is not None:
                    rows = deps.ocr(image)
                    width, height = deps.image_size(image)
                    for label in ("回到引用位置", "跳转到最新消息"):
                        button = find_return_button(rows, label)
                        if button is None:
                            continue
                        sx, sy = image_to_screen(
                            target,
                            button.x + button.w / 2,
                            button.y + button.h / 2,
                            width,
                            height,
                        )
                        deps.click(sx, sy)
                        deps.sleep(JUMP_RETURN_WAIT_S)
        except Exception:
            if deps.logger is not None:
                deps.logger.exception(
                    "failed to click return-to-quote button"
                )
        try:
            deps.restore_bottom()
            deps.sleep(JUMP_RETURN_WAIT_S)
        except Exception:
            if deps.logger is not None:
                deps.logger.exception("failed to restore chat bottom")

    def _viewer_content(self, image: Any) -> BBox | None:
        deps = self._deps
        pixels = deps.image_pixels(image)
        width, height = deps.image_size(image)
        alpha = pixels.rgba[3::4]
        if not alpha:
            return None
        # 图片查看器是纯白不透明窗口；自定义表情预览窗口是透明
        # 圆角浮层，主体 alpha 为 254，透明边缘为 0。
        opaque = sum(1 for value in alpha if value >= 128)
        if opaque < len(alpha) * VIEWER_MIN_OPAQUE_RATIO:
            return None
        region = BBox(
            0.0,
            height * VIEWER_CONTENT_TOP_RATIO,
            width,
            height * (1.0 - VIEWER_CONTENT_TOP_RATIO),
        )
        return find_non_background_bbox(
            pixels,
            region,
            background=VIEWER_CONTENT_BACKGROUND,
            tolerance=VIEWER_CONTENT_TOLERANCE,
            min_width=VIEWER_CONTENT_MIN_SIZE,
            min_height=VIEWER_CONTENT_MIN_SIZE,
        )

    def _capture_viewer_from_screen(
        self, viewer: WindowInfo
    ) -> Any | None:
        """Crop a freshly opened viewer out of a full-screen capture.

        ``screencapture -l <window-id>`` can fail for a window that is
        already visible on screen (transiently no backing store).  The
        on-screen pixels are still available through a screen capture.
        """
        deps = self._deps
        try:
            screen_image, screen_w, screen_h = deps.capture_screen()
            if screen_w <= 0 or screen_h <= 0:
                return None
            image_w, image_h = deps.image_size(screen_image)
            if image_w <= 0 or image_h <= 0:
                return None
            scale_x = image_w / screen_w
            scale_y = image_h / screen_h
            x = max(0.0, viewer.x * scale_x)
            y = max(0.0, viewer.y * scale_y)
            w = min(image_w - x, viewer.width * scale_x)
            h = min(image_h - y, viewer.height * scale_y)
            if w <= 0 or h <= 0:
                return None
            return deps.crop_image(screen_image, x, y, w, h)
        except Exception:
            return None

    def _wait_for_rendered_viewer(
        self, viewer: WindowInfo
    ) -> tuple[Any, BBox | None]:
        deps = self._deps
        capture_failures = 0
        last_error: Exception | None = None
        for attempt in range(VIEWER_RENDER_POLL_ATTEMPTS):
            try:
                image = deps.capture_window(viewer)
            except Exception as exc:  # noqa: BLE001
                # WeChat's viewer window can appear in CGWindowList before
                # WindowServer can hand out its backing store; screencapture
                # then fails with "could not create image from window".
                # Retry until the window becomes capturable.
                capture_failures += 1
                last_error = exc
                image = None
            if image is not None:
                content = self._viewer_content(image)
                if content is not None:
                    return image, content
            if attempt + 1 < VIEWER_RENDER_POLL_ATTEMPTS:
                deps.sleep(VIEWER_RENDER_POLL_INTERVAL_S)
        if capture_failures:
            self._warn(
                f"image viewer capture failed "
                f"{capture_failures}/{VIEWER_RENDER_POLL_ATTEMPTS} "
                f"times: {last_error}"
            )
            fallback = self._capture_viewer_from_screen(viewer)
            if fallback is not None:
                content = self._viewer_content(fallback)
                if content is not None:
                    return fallback, content
        else:
            self._warn(
                "image viewer content not rendered; treating as failed"
            )
        return None, None

    def resolve_image(
        self,
        sender: str,
        image: Any,
        rows: Sequence[OcrRow],
        label_row: OcrRow | None = None,
    ) -> ImageQuoteResult:
        deps = self._deps
        is_image = False
        clicked = False
        viewer_id: int | None = None
        existing_ids: set[int] = set()
        try:
            window = deps.get_window()
            if window is None:
                return ImageQuoteResult(False, None)
            fresh = deps.capture_window(window)
            if fresh is None:
                return ImageQuoteResult(False, None)
            width, height = deps.image_size(fresh)
            pixels = deps.image_pixels(fresh)
            fresh_rows = deps.ocr(fresh)
            label = find_quote_label_row(
                fresh_rows,
                sender,
                "",
                width,
                height,
                deps.chat_pane_x_ratio,
                lambda row: deps.is_muted(pixels, row),
                exact_label=True,
                prefer_y=(
                    label_row.y if label_row is not None else None
                ),
            )
            if label is None:
                return ImageQuoteResult(False, None)
            thumb = locate_thumbnail(
                pixels,
                label,
                width,
                height,
                fresh_rows,
                deps.chat_pane_x_ratio,
            )
            if thumb is None:
                return ImageQuoteResult(False, None)
            is_image = True
            existing_ids = set(deps.list_window_ids() or ())
            deps.activate()
            deps.sleep(0.2)
            sx, sy = image_to_screen(
                window,
                thumb.x + thumb.w / 2,
                thumb.y + thumb.h / 2,
                width,
                height,
            )
            deps.click(sx, sy)
            clicked = True
            viewer: WindowInfo | None = None
            for _ in range(VIEWER_POLL_ATTEMPTS):
                deps.sleep(VIEWER_POLL_INTERVAL_S)
                candidate = deps.find_viewer_window(
                    window, set(existing_ids)
                )
                if (
                    candidate is not None
                    and candidate.window_id not in existing_ids
                ):
                    viewer = candidate
                    break
            if viewer is None:
                self._warn(
                    "image viewer window not newly opened "
                    f"thumb=({thumb.x:.0f},{thumb.y:.0f},"
                    f"{thumb.w:.0f},{thumb.h:.0f})"
                )
                return ImageQuoteResult(True, None)
            viewer_id = viewer.window_id
            viewer_image, content = self._wait_for_rendered_viewer(
                viewer
            )
            if viewer_image is None or content is None:
                return ImageQuoteResult(True, None)
            cropped = deps.crop_image(
                viewer_image,
                content.x,
                content.y,
                content.w,
                content.h,
            )
            data_url = deps.encode_image_data_url(
                cropped,
                max_edge=IMAGE_MAX_EDGE,
                quality=IMAGE_JPEG_QUALITY,
            )
            self._info(
                f"quote image captured chars={len(data_url or '')}"
            )
            return ImageQuoteResult(True, data_url or None)
        except Exception:
            if deps.logger is not None:
                deps.logger.exception(
                    "quote image resolution failed"
                )
            return ImageQuoteResult(is_image, None)
        finally:
            if clicked:
                try:
                    deps.press_escape()
                    deps.sleep(ESCAPE_WAIT_S)
                    if viewer_id is not None:
                        remaining = set(
                            deps.list_window_ids() or ()
                        )
                        if viewer_id in remaining:
                            deps.press_escape()
                            deps.sleep(ESCAPE_WAIT_S)
                except Exception:
                    pass
