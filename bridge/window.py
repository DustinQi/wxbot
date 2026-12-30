from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

WECHAT_BUNDLE_ID = "com.tencent.xinWeChat"
VIEWER_MIN_WINDOW_SIZE = 200.0
VIEWER_TITLE_TOKENS = ("图片", "视频")
STICKER_PREVIEW_LAYER = 3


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


def select_viewer_window(
    windows: Sequence[Mapping[str, Any]],
    pid: int,
    main_window_id: int = 0,
    exclude_ids: Sequence[int] = (),
) -> WindowInfo | None:
    best: WindowInfo | None = None
    best_area = 0.0
    excluded = set(exclude_ids)

    for window in windows:
        if window.get("kCGWindowOwnerPID") != pid:
            continue
        layer = window.get("kCGWindowLayer")
        if layer not in (0, STICKER_PREVIEW_LAYER):
            continue
        if not window.get("kCGWindowIsOnscreen"):
            continue
        number = int(window.get("kCGWindowNumber", 0))
        if main_window_id and number == main_window_id:
            continue
        if number in excluded:
            continue
        title = str(window.get("kCGWindowName") or "")
        is_sticker_preview = layer == STICKER_PREVIEW_LAYER and not title
        if not is_sticker_preview and not any(
            token in title for token in VIEWER_TITLE_TOKENS
        ):
            continue
        bounds = window.get("kCGWindowBounds") or {}
        width = float(bounds.get("Width", 0))
        height = float(bounds.get("Height", 0))
        if (
            width < VIEWER_MIN_WINDOW_SIZE
            or height < VIEWER_MIN_WINDOW_SIZE
        ):
            continue
        area = width * height
        if area > best_area:
            best_area = area
            best = WindowInfo(
                window_id=number,
                x=float(bounds.get("X", 0)),
                y=float(bounds.get("Y", 0)),
                width=width,
                height=height,
            )
    return best


def select_onscreen_window_ids(
    windows: Sequence[Mapping[str, Any]], pid: int
) -> set[int]:
    return {
        int(window.get("kCGWindowNumber", 0))
        for window in windows
        if window.get("kCGWindowOwnerPID") == pid
        and window.get("kCGWindowIsOnscreen") is True
    }


def list_wechat_window_ids(
    bundle_id: str = WECHAT_BUNDLE_ID,
) -> set[int]:
    from AppKit import NSRunningApplication
    from Quartz import (
        CGWindowListCopyWindowInfo,
        kCGNullWindowID,
        kCGWindowListOptionAll,
    )

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        bundle_id
    )
    if not apps:
        return set()
    pid = apps[0].processIdentifier()
    windows = CGWindowListCopyWindowInfo(
        kCGWindowListOptionAll, kCGNullWindowID
    ) or []
    return select_onscreen_window_ids(windows, pid)


def find_viewer_window(
    main_window_id: int,
    bundle_id: str = WECHAT_BUNDLE_ID,
    exclude_ids: Sequence[int] = (),
) -> WindowInfo | None:
    from AppKit import NSRunningApplication
    from Quartz import (
        CGWindowListCopyWindowInfo,
        kCGNullWindowID,
        kCGWindowListOptionAll,
    )

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        bundle_id
    )
    if not apps:
        return None
    pid = apps[0].processIdentifier()
    windows = CGWindowListCopyWindowInfo(
        kCGWindowListOptionAll, kCGNullWindowID
    )
    return select_viewer_window(
        windows or [],
        pid,
        main_window_id=main_window_id,
        exclude_ids=exclude_ids,
    )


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
    err, ax_window = AXUIElementCopyAttributeValue(
        ax_app, "AXMainWindow", None
    )
    windows = [ax_window] if err == 0 and ax_window is not None else []
    if not windows:
        # AXMainWindow is absent while the only window is minimized, so
        # a minimized WeChat window can otherwise never be restored.
        err, ax_windows = AXUIElementCopyAttributeValue(
            ax_app, "AXWindows", None
        )
        if err == 0 and ax_windows is not None:
            windows = list(ax_windows)
    if not windows:
        return
    for ax_window in windows:
        AXUIElementSetAttributeValue(
            ax_window, "AXMinimized", minimized
        )
    if not minimized:
        app.activateWithOptions_(1)
