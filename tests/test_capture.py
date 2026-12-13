import os
import time

import pytest

from bridge.capture import cleanup_captures


def test_cleanup_keeps_newest_and_removes_old(tmp_path):
    for name, age_h in (("old.png", 30), ("a.png", 2), ("b.png", 1), ("c.png", 0)):
        path = tmp_path / name
        path.write_bytes(b"x")
        os.utime(
            path,
            (time.time() - age_h * 3600, time.time() - age_h * 3600),
        )
    removed = cleanup_captures(str(tmp_path), keep=2, max_age_hours=24)
    assert removed == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b.png", "c.png"]


def test_cleanup_missing_directory_returns_zero(tmp_path):
    assert cleanup_captures(str(tmp_path / "missing"), keep=2, max_age_hours=24) == 0


@pytest.mark.integration
def test_capture_window_integration(tmp_path):
    if os.environ.get("WXBOT_INTEGRATION") != "1":
        pytest.skip("set WXBOT_INTEGRATION=1")
    from bridge.capture import (
        capture_window_image,
        image_size,
        save_debug_capture,
    )
    from bridge.window import find_wechat_window

    window = find_wechat_window()
    if window is None:
        pytest.skip("WeChat window not found")
    image = capture_window_image(window.window_id)
    width, height = image_size(image)
    assert width > 0 and height > 0
    path = save_debug_capture(image, str(tmp_path))
    assert os.path.getsize(path) > 0
