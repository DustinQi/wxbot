from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

WECHAT_BUNDLE_ID = "com.tencent.xinWeChat"


@dataclass(frozen=True)
class WindowInfo:
    window_id: int
    x: float
    y: float
    width: float
    height: float


def select_main_window(
    windows: Sequence[Mapping[str, Any]], pid: int
) -> WindowInfo | None:
    best: WindowInfo | None = None
    best_area = 0.0

    for window in windows:
        if window.get("kCGWindowOwnerPID") != pid:
            continue
        if window.get("kCGWindowLayer") != 0:
            continue
        bounds = window.get("kCGWindowBounds") or {}
        width = float(bounds.get("Width", 0))
        height = float(bounds.get("Height", 0))
        if width <= 0 or height <= 0:
            continue
        area = width * height
        if area > best_area:
            best_area = area
            best = WindowInfo(
                window_id=int(window.get("kCGWindowNumber", 0)),
                x=float(bounds.get("X", 0)),
                y=float(bounds.get("Y", 0)),
                width=width,
                height=height,
            )
    return best


def find_wechat_window(bundle_id: str = WECHAT_BUNDLE_ID) -> WindowInfo | None:
    from AppKit import NSRunningApplication
    from Quartz import (
        CGWindowListCopyWindowInfo,
        kCGNullWindowID,
        kCGWindowListOptionAll,
    )

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle_id)
    if not apps:
        return None
    pid = apps[0].processIdentifier()
    windows = CGWindowListCopyWindowInfo(kCGWindowListOptionAll, kCGNullWindowID)
    return select_main_window(windows or [], pid)


def image_to_screen(
    window: WindowInfo,
    img_x: float,
    img_y: float,
    image_width: int,
    image_height: int,
) -> tuple[float, float]:
    if image_width <= 0 or image_height <= 0:
        raise ValueError("image dimensions must be positive")
    return (
        window.x + img_x * window.width / image_width,
        window.y + img_y * window.height / image_height,
    )


def set_minimized(window: WindowInfo, minimized: bool) -> None:
    from AppKit import NSRunningApplication
    from ApplicationServices import (
        AXUIElementCopyAttributeValue,
        AXUIElementCreateApplication,
        AXUIElementSetAttributeValue,
    )

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        WECHAT_BUNDLE_ID
    )
    if not apps:
        return
    app = apps[0]
    ax_app = AXUIElementCreateApplication(app.processIdentifier())
    err, ax_window = AXUIElementCopyAttributeValue(ax_app, "AXMainWindow", None)
    if err != 0 or ax_window is None:
        return
    AXUIElementSetAttributeValue(ax_window, "AXMinimized", minimized)
    if not minimized:
        app.activateWithOptions_(1)
