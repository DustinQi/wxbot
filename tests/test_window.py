import pytest

from bridge.window import (
    WindowInfo,
    image_to_screen,
    select_main_window,
    select_onscreen_window_ids,
    select_viewer_window,
    set_minimized,
)


def test_selects_largest_layer_zero_window():
    windows = [
        {
            "kCGWindowNumber": 2,
            "kCGWindowOwnerPID": 1,
            "kCGWindowLayer": 0,
            "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 100, "Height": 100},
        },
        {
            "kCGWindowNumber": 1,
            "kCGWindowOwnerPID": 1,
            "kCGWindowLayer": 0,
            "kCGWindowBounds": {"X": 10, "Y": 20, "Width": 880, "Height": 640},
        },
        {
            "kCGWindowNumber": 3,
            "kCGWindowOwnerPID": 1,
            "kCGWindowLayer": 25,
            "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 999, "Height": 999},
        },
    ]
    assert select_main_window(windows, pid=1) == WindowInfo(1, 10, 20, 880, 640)


def test_select_main_window_ignores_other_pid_layer_and_zero_size():
    windows = [
        {
            "kCGWindowNumber": 1,
            "kCGWindowOwnerPID": 2,
            "kCGWindowLayer": 0,
            "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 9999, "Height": 9999},
        },
        {
            "kCGWindowNumber": 2,
            "kCGWindowOwnerPID": 1,
            "kCGWindowLayer": 25,
            "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 9999, "Height": 9999},
        },
        {
            "kCGWindowNumber": 3,
            "kCGWindowOwnerPID": 1,
            "kCGWindowLayer": 0,
            "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 0, "Height": 100},
        },
    ]
    assert select_main_window(windows, pid=1) is None


def test_image_to_screen_retina_mapping():
    w = WindowInfo(127, 828, 39, 880, 640)
    assert image_to_screen(w, 1665, 1210, 1760, 1280) == pytest.approx(
        (1660.5, 644.0)
    )


def test_image_to_screen_scales_general():
    w = WindowInfo(1, 100, 50, 200, 100)
    assert image_to_screen(w, 200, 100, 400, 200) == pytest.approx((200, 100))


def _win(num, pid, layer, x, y, w, h, title=""):
    return {
        "kCGWindowNumber": num,
        "kCGWindowOwnerPID": pid,
        "kCGWindowLayer": layer,
        "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h},
        "kCGWindowName": title,
        "kCGWindowIsOnscreen": True,
    }


def test_select_viewer_window_picks_wechat_image_viewer_other_than_main():
    windows = [
        _win(1, 1, 0, 280, 130, 880, 640),
        _win(2, 1, 0, 307, 45, 825, 757, "图片和视频"),
        _win(3, 1, 0, 0, 0, 300, 300, "通知"),
        _win(4, 2, 0, 0, 0, 900, 900, "图片和视频"),
        _win(5, 1, 0, 0, 0, 900, 900, "图片和视频"),
    ]
    assert select_viewer_window(windows, pid=1, main_window_id=1) == WindowInfo(
        5, 0, 0, 900, 900
    )


def test_select_viewer_window_accepts_untitled_sticker_preview():
    windows = [
        _win(1, 1, 0, 280, 130, 880, 640, "微信"),
        _win(2, 1, 3, 770, 217, 200, 200, ""),
    ]
    assert select_viewer_window(windows, 1, main_window_id=1) == WindowInfo(
        2, 770, 217, 200, 200
    )


def test_select_viewer_window_returns_none_without_image_window():
    windows = [
        _win(1, 1, 0, 0, 0, 880, 640),
        _win(3, 1, 0, 0, 0, 300, 300, "通知"),
        _win(4, 1, 0, 0, 0, 600, 600, "图片和视频"),
    ]
    assert select_viewer_window(windows, 1, main_window_id=4) is None


def test_select_viewer_window_rejects_existing_and_offscreen_windows():
    onscreen = _win(2, 1, 0, 307, 45, 825, 757, "图片和视频")
    offscreen = _win(3, 1, 0, 0, 0, 900, 900, "图片和视频")
    offscreen["kCGWindowIsOnscreen"] = False
    windows = [_win(1, 1, 0, 0, 0, 880, 640), onscreen, offscreen]
    assert select_viewer_window(windows, 1, main_window_id=1) == WindowInfo(
        2, 307, 45, 825, 757
    )
    assert (
        select_viewer_window(
            windows, 1, main_window_id=1, exclude_ids={2}
        )
        is None
    )


def test_select_viewer_window_skips_missing_onscreen_flag():
    hidden = _win(3, 1, 0, 0, 0, 900, 900, "图片和视频")
    hidden.pop("kCGWindowIsOnscreen", None)
    windows = [_win(1, 1, 0, 0, 0, 880, 640), hidden]
    assert select_viewer_window(windows, 1, main_window_id=1) is None


def test_select_onscreen_window_ids_filters_visible_wechat_windows():
    visible = _win(1, 1, 0, 0, 0, 880, 640)
    hidden = _win(2, 1, 0, 0, 0, 880, 640)
    hidden["kCGWindowIsOnscreen"] = False
    missing = _win(3, 1, 0, 0, 0, 880, 640)
    missing.pop("kCGWindowIsOnscreen", None)
    other = _win(4, 2, 0, 0, 0, 880, 640)
    assert select_onscreen_window_ids([visible, hidden, missing, other], 1) == {1}


def test_set_minimized_falls_back_to_ax_windows_when_main_window_missing(
    monkeypatch,
):
    import ApplicationServices
    import AppKit

    ax_app = object()
    ax_window = object()
    calls = []
    activated = []

    class DummyApp:
        def processIdentifier(self):
            return 7

        def activateWithOptions_(self, options):
            activated.append(options)

    class DummyRunningApplication:
        @staticmethod
        def runningApplicationsWithBundleIdentifier_(_bundle_id):
            return [DummyApp()]

    monkeypatch.setattr(
        AppKit, "NSRunningApplication", DummyRunningApplication
    )
    monkeypatch.setattr(
        ApplicationServices,
        "AXUIElementCreateApplication",
        lambda pid: ax_app,
    )

    def copy_attribute(element, name, _options):
        if name == "AXMainWindow":
            return -25212, None
        if name == "AXWindows":
            return 0, [ax_window]
        raise AssertionError(name)

    monkeypatch.setattr(
        ApplicationServices, "AXUIElementCopyAttributeValue", copy_attribute
    )
    monkeypatch.setattr(
        ApplicationServices,
        "AXUIElementSetAttributeValue",
        lambda element, name, value: calls.append((element, name, value)),
    )

    set_minimized(WindowInfo(45, 280, 130, 880, 640), False)

    assert calls == [(ax_window, "AXMinimized", False)]
    assert activated == [1]
