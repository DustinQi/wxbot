import pytest

from bridge.window import WindowInfo, image_to_screen, select_main_window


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
