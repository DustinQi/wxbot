import os

import pytest

from bridge.ocr import recognize, row_from_bbox


def test_row_from_bbox_converts_bottom_left_to_top_left():
    row = row_from_bbox("hello", 0.1, 0.2, 0.3, 0.4, 100, 200)
    assert row.text == "hello"
    assert (row.x, row.y, row.w, row.h) == (10.0, 80.0, 30.0, 80.0)
    assert row.confidence == 1.0


def test_row_from_bbox_keeps_confidence():
    row = row_from_bbox("hi", 0, 0, 1, 1, 10, 10, confidence=0.5)
    assert row.confidence == 0.5


@pytest.mark.integration
def test_recognize_integration():
    path = os.environ.get("WXBOT_OCR_IMAGE")
    if not path:
        pytest.skip("set WXBOT_OCR_IMAGE to a PNG path")
    from Foundation import NSURL
    from Quartz import (
        CGImageSourceCreateImageAtIndex,
        CGImageSourceCreateWithURL,
    )

    url = NSURL.fileURLWithPath_(path)
    source = CGImageSourceCreateWithURL(url, None)
    image = CGImageSourceCreateImageAtIndex(source, 0, None)
    rows = recognize(image)
    assert rows
