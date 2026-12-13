import pytest

from bridge.actions import (
    Sender,
    find_send_button,
    input_click_point,
    send_button_click_point,
    verify_sent,
)
from bridge.models import OcrRow
from bridge.window import WindowInfo

WINDOW = WindowInfo(127, 828, 39, 880, 640)
SEND = OcrRow("发送", 1676, 1251, 83, 28)
OUT = OcrRow("spike 测试回复", 1420, 960, 180, 34)
PLACEHOLDER = OcrRow("长按触控板 语音输入", 800, 1100, 300, 25)
INPUT = OcrRow("spike 测试回复", 800, 1100, 200, 25)
OLD_OUT = OcrRow("好的，我看看", 1420, 600, 180, 34)
INPUT_SAME = OcrRow("好的，我看看", 800, 1100, 200, 25)


class FakeDeps:
    def __init__(self, ocr_sequence, size=(1760, 1280)):
        self._ocr = iter(ocr_sequence)
        self._size = size
        self.clicks = []
        self.paste_calls = []
        self.sleeps = []
        self.clear_calls = 0
        self.activations = 0
        self.unminimized = 0
        self.window = WINDOW
        self.settle_s = 0.8
        self.chat_pane_x_ratio = 0.34

    def get_window(self):
        return self.window

    def capture_region(self, window):
        return object()

    def ocr(self, image):
        return next(self._ocr)

    def image_size(self, image):
        return self._size

    def click(self, x, y):
        self.clicks.append((x, y))

    def paste(self, text):
        self.paste_calls.append(text)

    def clear_input(self):
        self.clear_calls += 1

    def activate(self):
        self.activations += 1

    def ensure_unminimized(self, window):
        self.unminimized += 1

    def sleep(self, seconds):
        self.sleeps.append(seconds)


def test_find_send_button():
    rows = [OcrRow("发送", 1676, 1251, 83, 28)]
    assert find_send_button(rows).text == "发送"


def test_find_send_button_returns_none():
    assert find_send_button([OcrRow("hello", 0, 0, 10, 10)]) is None


def test_find_send_button_ignores_message_text_containing_send():
    rows = [
        OcrRow("流水线发送测试", 642, 1016, 205, 37),
        OcrRow("发送", 1639, 1195, 51, 28),
    ]
    assert find_send_button(rows) == rows[1]


def test_send_button_click_point_uses_center():
    w = WindowInfo(127, 828, 39, 880, 640)
    p = send_button_click_point(
        w, OcrRow("发送", 1665, 1210, 51, 28), 1760, 1280
    )
    assert p == pytest.approx(
        (828 + (1665 + 25.5) / 2, 39 + (1210 + 14) / 2)
    )


def test_input_click_point_uses_relative_position():
    assert input_click_point(WINDOW) == pytest.approx(
        (828 + 0.65 * 880, 39 + 0.84 * 640)
    )


def test_verify_sent_true_for_outgoing_bubble_and_cleared_input():
    assert verify_sent(
        [OUT, PLACEHOLDER], "spike 测试回复", 1760, 1280, 0.34
    )


def test_verify_sent_false_when_input_still_contains_text():
    assert not verify_sent(
        [OUT, INPUT], "spike 测试回复", 1760, 1280, 0.34
    )


def test_verification_requires_outgoing_bubble():
    assert not verify_sent(
        [PLACEHOLDER], "spike 测试回复", 1760, 1280, 0.34
    )


def test_sender_happy_path():
    deps = FakeDeps([[SEND], [OUT, PLACEHOLDER]])
    assert Sender(deps).send_text("spike 测试回复") is True
    assert deps.paste_calls == ["spike 测试回复"]
    assert len(deps.clicks) == 2
    assert deps.activations == 1
    assert deps.unminimized == 1
    assert deps.clear_calls == 1


def test_sender_retries_once_when_text_still_in_input():
    deps = FakeDeps([[SEND], [INPUT], [OUT, PLACEHOLDER]])
    assert Sender(deps).send_text("spike 测试回复") is True
    assert len(deps.clicks) == 3
    assert deps.clear_calls == 1


def test_sender_returns_false_after_retry_failure():
    deps = FakeDeps([[SEND], [INPUT], [INPUT]])
    assert Sender(deps).send_text("spike 测试回复") is False
    assert len(deps.clicks) == 3
    assert deps.clear_calls == 2


def test_stale_identical_outgoing_bubble_does_not_count_as_sent():
    deps = FakeDeps(
        [[SEND], [OLD_OUT, INPUT_SAME], [OLD_OUT, INPUT_SAME]]
    )
    assert Sender(deps).send_text("好的，我看看") is False
    assert len(deps.clicks) == 3
    assert deps.clear_calls == 2


def test_cleared_input_without_bubble_is_treated_as_sent():
    deps = FakeDeps([[SEND], [PLACEHOLDER]])
    assert Sender(deps).send_text("好的，我看看") is True
    assert len(deps.clicks) == 2
    assert deps.clear_calls == 1
