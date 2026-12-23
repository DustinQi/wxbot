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


import base64

from bridge.capture import (
    BBox,
    PixelBuffer,
    crop_image,
    encode_image_data_url,
    find_non_background_bbox,
    image_pixels,
    image_size,
    is_muted_row,
    resize_image,
    row_text_luminance,
)
from bridge.models import OcrRow


def _buffer(width, height, fill=(250, 250, 250)):
    return PixelBuffer(width, height, bytes((*fill, 255)) * (width * height))


def _paint(buffer, box, color):
    data = bytearray(buffer.rgba)
    for y in range(int(box.y), int(box.y + box.h)):
        for x in range(int(box.x), int(box.x + box.w)):
            i = (y * buffer.width + x) * 4
            data[i : i + 3] = bytes(color)
    return PixelBuffer(buffer.width, buffer.height, bytes(data))


def _cgimage(width, height, pixel_fn):
    from Foundation import NSMutableData
    from Quartz import (
        CGBitmapContextCreate,
        CGBitmapContextCreateImage,
        CGColorSpaceCreateDeviceRGB,
        kCGImageAlphaPremultipliedLast,
    )

    rgba = bytearray()
    for y in range(height):
        for x in range(width):
            rgba += bytes((*pixel_fn(x, y), 255))
    data = NSMutableData.dataWithBytes_length_(bytes(rgba), len(rgba))
    ctx = CGBitmapContextCreate(
        data,
        width,
        height,
        8,
        width * 4,
        CGColorSpaceCreateDeviceRGB(),
        kCGImageAlphaPremultipliedLast,
    )
    return CGBitmapContextCreateImage(ctx)


def test_find_non_background_bbox_finds_rect_and_honors_exclude():
    image = _paint(_buffer(200, 120), BBox(40, 30, 30, 20), (200, 0, 0))
    assert find_non_background_bbox(image, BBox(0, 0, 200, 120)) == BBox(
        40, 30, 30, 20
    )
    assert (
        find_non_background_bbox(
            image,
            BBox(0, 0, 200, 120),
            exclude=[BBox(0, 0, 200, 120)],
        )
        is None
    )
    assert (
        find_non_background_bbox(
            image, BBox(0, 0, 200, 120), min_width=40
        )
        is None
    )


def test_row_text_luminance_distinguishes_body_and_quote():
    body_buf = _paint(_buffer(200, 100), BBox(10, 15, 80, 5), (30, 30, 30))
    body_row = OcrRow("正文", 10, 10, 100, 20)
    assert row_text_luminance(body_buf, body_row) == pytest.approx(30, abs=5)
    assert is_muted_row(body_buf, body_row) is False

    quote_buf = _paint(_buffer(200, 100), BBox(10, 15, 80, 5), (160, 160, 160))
    quote_row = OcrRow("引用", 10, 10, 100, 20)
    assert row_text_luminance(quote_buf, quote_row) == pytest.approx(
        160, abs=5
    )
    assert is_muted_row(quote_buf, quote_row) is True


def test_image_pixels_and_crop_image_use_top_left_coordinates():
    image = _cgimage(
        100, 100, lambda x, y: (255, 0, 0) if x < 50 and y < 50 else (0, 0, 255)
    )
    buf = image_pixels(image)
    assert (buf.width, buf.height) == (100, 100)
    assert buf.pixel(10, 10) == (255, 0, 0)
    assert buf.pixel(90, 90) == (0, 0, 255)
    cropped = crop_image(image, 0, 0, 50, 50)
    assert image_size(cropped) == (50, 50)
    assert image_pixels(cropped).pixel(10, 10) == (255, 0, 0)


def test_resize_image_caps_long_edge_and_encodes_jpeg_data_url():
    image = _cgimage(200, 100, lambda x, y: (200, 10, 10))
    assert image_size(resize_image(image, 64)) == (64, 32)
    assert image_size(resize_image(image, 500)) == (200, 100)
    data_url = encode_image_data_url(image, max_edge=64, quality=0.8)
    assert data_url.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(data_url.split(",", 1)[1])
    assert raw[:2] == b"\xff\xd8"
