from __future__ import annotations

import os
import subprocess
import tempfile
import time
from typing import Any


class CaptureError(RuntimeError):
    pass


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
