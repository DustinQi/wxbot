from __future__ import annotations

import base64
import math
import os
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from bridge.models import OcrRow


class CaptureError(RuntimeError):
    pass


BACKGROUND_LUMINANCE_CUTOFF = 240.0
MUTED_ROW_LUMINANCE_THRESHOLD = 100.0


@dataclass(frozen=True)
class BBox:
    x: float
    y: float
    w: float
    h: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)


@dataclass(frozen=True)
class PixelBuffer:
    width: int
    height: int
    rgba: bytes

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        offset = (y * self.width + x) * 4
        return (
            self.rgba[offset],
            self.rgba[offset + 1],
            self.rgba[offset + 2],
        )


def image_pixels(image: Any) -> PixelBuffer:
    from Quartz import (
        CGBitmapContextCreate,
        CGBitmapContextGetData,
        CGColorSpaceCreateDeviceRGB,
        CGContextDrawImage,
        CGImageGetHeight,
        CGImageGetWidth,
        CGRectMake,
        kCGImageAlphaPremultipliedLast,
    )

    width = int(CGImageGetWidth(image))
    height = int(CGImageGetHeight(image))
    if width <= 0 or height <= 0:
        raise CaptureError("invalid image size")
    ctx = CGBitmapContextCreate(
        None,
        width,
        height,
        8,
        width * 4,
        CGColorSpaceCreateDeviceRGB(),
        kCGImageAlphaPremultipliedLast,
    )
    if ctx is None:
        raise CaptureError("failed to create bitmap context")
    CGContextDrawImage(ctx, CGRectMake(0, 0, width, height), image)
    data = CGBitmapContextGetData(ctx)
    if data is None:
        raise CaptureError("failed to read bitmap data")
    buffer = data.as_buffer(4 * width * height)
    return PixelBuffer(width, height, bytes(buffer))


def row_text_luminance(
    buffer: PixelBuffer, row: OcrRow
) -> float | None:
    x0 = max(0, int(math.floor(row.x)))
    y0 = max(0, int(math.floor(row.y)))
    x1 = min(buffer.width, int(math.ceil(row.x + row.w)))
    y1 = min(buffer.height, int(math.ceil(row.y + row.h)))
    if x1 <= x0 or y1 <= y0:
        return None
    lums: list[float] = []
    rgba = buffer.rgba
    width = buffer.width
    for y in range(y0, y1):
        base = y * width * 4
        for x in range(x0, x1):
            offset = base + x * 4
            r, g, b = rgba[offset], rgba[offset + 1], rgba[offset + 2]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if lum < BACKGROUND_LUMINANCE_CUTOFF:
                lums.append(lum)
    if not lums:
        return None
    lums.sort()
    count = max(1, len(lums) // 10)
    return sum(lums[:count]) / count


def is_muted_row(
    buffer: PixelBuffer,
    row: OcrRow,
    threshold: float = MUTED_ROW_LUMINANCE_THRESHOLD,
) -> bool:
    lum = row_text_luminance(buffer, row)
    return lum is not None and lum > threshold


def find_non_background_bbox(
    buffer: PixelBuffer,
    region: BBox,
    *,
    background: tuple[int, int, int] = (250, 250, 250),
    tolerance: int = 25,
    min_width: int = 20,
    min_height: int = 20,
    exclude: Sequence[BBox] = (),
) -> BBox | None:
    x0 = max(0, int(math.floor(region.x)))
    y0 = max(0, int(math.floor(region.y)))
    x1 = min(buffer.width, int(math.ceil(region.x + region.w)))
    y1 = min(buffer.height, int(math.ceil(region.y + region.h)))
    if x1 <= x0 or y1 <= y0:
        return None
    exclusions = [
        (int(box.x), int(box.y), int(box.x + box.w), int(box.y + box.h))
        for box in exclude
    ]
    rgba = buffer.rgba
    width = buffer.width
    min_x = min_y = None
    max_x = max_y = -1
    for y in range(y0, y1):
        base = y * width * 4
        for x in range(x0, x1):
            if any(
                ex0 <= x < ex1 and ey0 <= y < ey1
                for ex0, ey0, ex1, ey1 in exclusions
            ):
                continue
            offset = base + x * 4
            r, g, b = rgba[offset], rgba[offset + 1], rgba[offset + 2]
            diff = (
                abs(r - background[0])
                + abs(g - background[1])
                + abs(b - background[2])
            )
            if diff <= tolerance:
                continue
            if min_x is None or x < min_x:
                min_x = x
            if max_x < x:
                max_x = x
            if min_y is None or y < min_y:
                min_y = y
            if max_y < y:
                max_y = y
    if min_x is None or min_y is None:
        return None
    width_px = max_x - min_x + 1
    height_px = max_y - min_y + 1
    if width_px < min_width or height_px < min_height:
        return None
    return BBox(
        float(min_x), float(min_y), float(width_px), float(height_px)
    )


def crop_image(image: Any, x: float, y: float, w: float, h: float) -> Any:
    from Quartz import CGImageCreateWithImageInRect, CGRectMake

    if w <= 0 or h <= 0:
        raise CaptureError("invalid crop dimensions")
    cropped = CGImageCreateWithImageInRect(image, CGRectMake(x, y, w, h))
    if cropped is None:
        raise CaptureError("failed to crop image")
    return cropped


def upscale_image(image: Any, factor: float = 2.0) -> Any:
    from Quartz import (
        CGBitmapContextCreate,
        CGBitmapContextCreateImage,
        CGColorSpaceCreateDeviceRGB,
        CGContextDrawImage,
        CGRectMake,
        kCGImageAlphaPremultipliedLast,
    )

    if factor <= 0:
        raise ValueError("factor must be positive")
    if factor == 1:
        return image
    width, height = image_size(image)
    new_width = max(1, int(round(width * factor)))
    new_height = max(1, int(round(height * factor)))
    ctx = CGBitmapContextCreate(
        None,
        new_width,
        new_height,
        8,
        new_width * 4,
        CGColorSpaceCreateDeviceRGB(),
        kCGImageAlphaPremultipliedLast,
    )
    if ctx is None:
        raise CaptureError("failed to create upscale context")
    CGContextDrawImage(
        ctx, CGRectMake(0, 0, new_width, new_height), image
    )
    upscaled = CGBitmapContextCreateImage(ctx)
    if upscaled is None:
        raise CaptureError("failed to create upscaled image")
    return upscaled


def resize_image(image: Any, max_edge: int) -> Any:
    from Quartz import (
        CGBitmapContextCreate,
        CGBitmapContextCreateImage,
        CGColorSpaceCreateDeviceRGB,
        CGContextDrawImage,
        CGRectMake,
        kCGImageAlphaPremultipliedLast,
    )

    if max_edge <= 0:
        raise ValueError("max_edge must be positive")
    width, height = image_size(image)
    if max(width, height) <= max_edge:
        return image
    scale = max_edge / max(width, height)
    new_width = max(1, int(round(width * scale)))
    new_height = max(1, int(round(height * scale)))
    ctx = CGBitmapContextCreate(
        None,
        new_width,
        new_height,
        8,
        new_width * 4,
        CGColorSpaceCreateDeviceRGB(),
        kCGImageAlphaPremultipliedLast,
    )
    if ctx is None:
        raise CaptureError("failed to create resize context")
    CGContextDrawImage(
        ctx, CGRectMake(0, 0, new_width, new_height), image
    )
    resized = CGBitmapContextCreateImage(ctx)
    if resized is None:
        raise CaptureError("failed to create resized image")
    return resized


def encode_image_data_url(
    image: Any, max_edge: int = 1280, quality: float = 0.85
) -> str:
    from Foundation import NSMutableData
    from Quartz import (
        CGImageDestinationAddImage,
        CGImageDestinationCreateWithData,
        CGImageDestinationFinalize,
        kCGImageDestinationLossyCompressionQuality,
    )

    resized = resize_image(image, max_edge)
    buffer = NSMutableData.data()
    destination = CGImageDestinationCreateWithData(
        buffer, "public.jpeg", 1, None
    )
    if destination is None:
        raise CaptureError("failed to create image destination")
    CGImageDestinationAddImage(
        destination,
        resized,
        {kCGImageDestinationLossyCompressionQuality: float(quality)},
    )
    if not CGImageDestinationFinalize(destination):
        raise CaptureError("failed to write jpeg")
    encoded = base64.b64encode(bytes(buffer)).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _load_image(path: str) -> Any:
    from Foundation import NSURL
    from Quartz import (
        CGImageSourceCreateImageAtIndex,
        CGImageSourceCreateWithURL,
    )

    url = NSURL.fileURLWithPath_(path)
    source = CGImageSourceCreateWithURL(url, None)
    if source is None:
        return None
    return CGImageSourceCreateImageAtIndex(source, 0, None)


def _run_screencapture(args: list[str], path: str) -> Any:
    try:
        subprocess.run(
            ["screencapture", "-x", *args, path],
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode(errors="replace") if exc.stderr else ""
        raise CaptureError(f"screencapture failed: {stderr}") from exc
    image = _load_image(path)
    if image is None:
        raise CaptureError("failed to load screencapture image")
    return image


def capture_window_image(window_id: int) -> Any:
    from Quartz import (
        CGWindowListCreateImage,
        CGRectNull,
        kCGWindowImageBoundsIgnoreFraming,
        kCGWindowListOptionIncludingWindow,
    )

    image = CGWindowListCreateImage(
        CGRectNull,
        kCGWindowListOptionIncludingWindow,
        window_id,
        kCGWindowImageBoundsIgnoreFraming,
    )
    if image is not None:
        return image

    fd, path = tempfile.mkstemp(prefix="wxbot-window-", suffix=".png")
    os.close(fd)
    try:
        return _run_screencapture(["-l", str(window_id)], path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def capture_region_image(
    x: float, y: float, w: float, h: float
) -> Any:
    from Quartz import (
        CGWindowListCreateImage,
        CGRectMake,
        kCGNullWindowID,
        kCGWindowImageDefault,
        kCGWindowListOptionOnScreenOnly,
    )

    image = CGWindowListCreateImage(
        CGRectMake(x, y, w, h),
        kCGWindowListOptionOnScreenOnly,
        kCGNullWindowID,
        kCGWindowImageDefault,
    )
    if image is not None:
        return image

    fd, path = tempfile.mkstemp(prefix="wxbot-region-", suffix=".png")
    os.close(fd)
    try:
        region = "%d,%d,%d,%d" % (int(x), int(y), int(w), int(h))
        return _run_screencapture(["-R", region], path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def image_size(image: Any) -> tuple[int, int]:
    from Quartz import CGImageGetHeight, CGImageGetWidth

    return int(CGImageGetWidth(image)), int(CGImageGetHeight(image))


def cleanup_captures(
    capture_dir: str,
    keep: int,
    max_age_hours: int,
    now: float | None = None,
) -> int:
    if not os.path.isdir(capture_dir):
        return 0

    keep = max(0, keep)
    current = time.time() if now is None else now
    max_age_seconds = max_age_hours * 3600
    removed = 0
    recent: list[tuple[float, str]] = []

    for name in os.listdir(capture_dir):
        if not name.lower().endswith(".png"):
            continue
        path = os.path.join(capture_dir, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if current - mtime > max_age_seconds:
            try:
                os.remove(path)
                removed += 1
            except OSError:
                pass
        else:
            recent.append((mtime, path))

    recent.sort(key=lambda item: item[0], reverse=True)
    for _, path in recent[keep:]:
        try:
            os.remove(path)
            removed += 1
        except OSError:
            pass

    return removed


def save_debug_capture(image: Any, capture_dir: str) -> str:
    from Foundation import NSURL
    from Quartz import (
        CGImageDestinationAddImage,
        CGImageDestinationCreateWithURL,
        CGImageDestinationFinalize,
    )

    os.makedirs(capture_dir, exist_ok=True)
    path = os.path.join(
        capture_dir,
        "capture-%d-%d.png" % (int(time.time() * 1000), os.getpid()),
    )
    url = NSURL.fileURLWithPath_(path)
    destination = CGImageDestinationCreateWithURL(url, "public.png", 1, None)
    if destination is None:
        raise CaptureError("failed to create image destination")
    CGImageDestinationAddImage(destination, image, None)
    if not CGImageDestinationFinalize(destination):
        raise CaptureError("failed to write capture image")
    return path
