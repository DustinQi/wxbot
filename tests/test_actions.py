import pytest

from bridge.actions import (
    QuoteTarget,
    Sender,
    find_quote_menu_item,
    find_send_button,
    find_send_button_by_region_ocr,
    input_click_point,
    locate_quote_target,
    quote_card_confirmed,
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
        self.paste_image_calls = []
        self.drag_file = None
        self.drag_calls = []
        self.sleeps = []
        self.clear_calls = 0
        self.activations = 0
        self.unminimized = 0
        self.right_clicks = []
        self.escapes = 0
        self.events = []
        self.quote_mode = "native"
        self.quote_fallback_mention = True
        self.logger = None
        self.capture_screen = None
        self.save_failure_evidence = None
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
        self.events.append("click")

    def right_click(self, x, y):
        self.right_clicks.append((x, y))
        self.events.append("right_click")

    def press_escape(self):
        self.escapes += 1
        self.events.append("escape")

    def paste(self, text):
        self.paste_calls.append(text)

    def paste_image(self, path):
        self.paste_image_calls.append(path)

    def clear_input(self):
        self.clear_calls += 1
        self.events.append("clear")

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


def test_find_send_button_prefers_bottom_input_area():
    rows = [
        OcrRow("发送", 700, 400, 50, 30),
        OcrRow("发送", 1639, 1195, 51, 28),
    ]
    assert (
        find_send_button(rows, input_top=1280 * 0.76, min_x=0).y
        == 1195
    )


def test_find_send_button_matches_icon_prefix():
    rows = [OcrRow("③ 发送", 1543.8, 1192.9, 144.1, 38.1)]
    assert find_send_button(rows) is rows[0]


QUOTE_MENU_ROWS = [
    OcrRow("DustinQ", 739.2, 191.1, 92.3, 23.9),
    OcrRow("@小齐哥 回到测试群了吗？", 764.3, 242.3, 346.5, 48.2),
    OcrRow("复制", 1007.9, 291.0, 58.8, 33.5),
    OcrRow("引用", 1007.9, 840.6, 58.8, 33.4),
    OcrRow("发送", 1639.8, 1195.7, 51.2, 30.7),
]


def test_find_quote_menu_item():
    assert find_quote_menu_item(QUOTE_MENU_ROWS).text == "引用"


def test_find_quote_menu_item_matches_icon_prefix():
    rows = [
        OcrRow("复制", 1471, 707.6, 74.5, 43.4),
        OcrRow("④ 引用", 1433.8, 1260.0, 105.5, 31.0),
    ]
    assert find_quote_menu_item(rows) is rows[1]


def test_locate_quote_target_matches_incoming_row():
    out_duplicate = OcrRow(
        "@小齐哥 回到测试群了吗？", 1400, 242.3, 346.5, 48.2
    )
    target = QuoteTarget(
        "DustinQ", "@小齐哥 回到测试群了吗？", 250
    )
    row = locate_quote_target(
        [out_duplicate, *QUOTE_MENU_ROWS], 1760, 1280, 0.34, target
    )
    assert row is not None
    assert row.x == 764.3


def test_locate_quote_target_returns_none_when_scrolled_away():
    target = QuoteTarget(
        "DustinQ", "@小齐哥 回到测试群了吗？", 1200
    )
    assert (
        locate_quote_target(
            QUOTE_MENU_ROWS, 1760, 1280, 0.34, target
        )
        is None
    )


def test_locate_quote_target_chooses_nearest_duplicate():
    sender_one = OcrRow("DustinQ", 739, 190, 92, 24)
    first = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    sender_two = OcrRow("DustinQ", 739, 448, 92, 24)
    second = OcrRow("@小齐哥 测试", 764, 500, 240, 40)
    target = QuoteTarget("DustinQ", "@小齐哥 测试", 480)
    assert (
        locate_quote_target(
            [sender_one, first, sender_two, second],
            1760,
            1280,
            0.34,
            target,
        ).y
        == 500
    )


def test_locate_quote_target_rejects_duplicate_from_other_sender():
    dq_sender = OcrRow("DustinQ", 739, 190, 92, 24)
    dq = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    alice_sender = OcrRow("Alice", 744, 448, 92, 24)
    alice = OcrRow("@小齐哥 测试", 764, 500, 240, 40)
    target = QuoteTarget("DustinQ", "@小齐哥 测试", 480)
    row = locate_quote_target(
        [dq_sender, dq, alice_sender, alice],
        1760,
        1280,
        0.34,
        target,
    )
    assert row is not None
    assert row.y == 242


def test_locate_quote_target_matches_multiline_first_line():
    sender = OcrRow("DustinQ", 739, 250, 92, 24)
    row = OcrRow("第一行", 764, 300, 240, 40)
    target = QuoteTarget("DustinQ", "第一行\n第二行", 305)
    assert (
        locate_quote_target(
            [sender, row], 1760, 1280, 0.34, target
        )
        is row
    )


def test_locate_quote_target_loosens_sender_bounds_for_tall_images():
    sender = OcrRow("一颗苹果、", 739.6, 458.0, 117.7, 27.0)
    plate = OcrRow("定F：MA766", 842.1, 704.0, 102.4, 31.0)
    target = QuoteTarget("一颗苹果、", "定F：MA766", 704)
    assert (
        locate_quote_target(
            [sender, plate], 1760, 1280, 0.32, target
        )
        is plate
    )


def test_quote_card_confirms_image_quote_by_sender_label():
    plate = OcrRow("定F：MA766", 842.1, 704.0, 102.4, 31.0)
    rows = [
        plate,
        OcrRow("长按触控板 语音输入", 800, 1100, 300, 25),
        OcrRow("一颗苹果、：", 800, 1000, 150, 30),
        OcrRow("*、e", 800, 1050, 50, 30),
        SEND,
    ]
    assert quote_card_confirmed(
        rows,
        1280,
        QuoteTarget("一颗苹果、", plate.text, plate.y),
    )


def test_send_button_click_point_uses_center():
    w = WindowInfo(127, 828, 39, 880, 640)
    p = send_button_click_point(
        w, OcrRow("发送", 1665, 1210, 51, 28), 1760, 1280
    )
    assert p == pytest.approx(
        (828 + (1665 + 25.5) / 2, 39 + (1210 + 14) / 2)
    )


def test_send_button_click_point_biases_right_for_icon_prefix():
    w = WindowInfo(127, 828, 39, 880, 640)
    row = OcrRow("③ 发送", 1543.8, 1192.9, 144.1, 38.1)
    p = send_button_click_point(w, row, 1760, 1280)
    assert p == pytest.approx(
        (828 + (1543.8 + 0.7 * 144.1) / 2, 39 + (1192.9 + 19.05) / 2)
    )


def test_input_click_point_uses_relative_position():
    assert input_click_point(WINDOW) == pytest.approx(
        (828 + 0.65 * 880, 39 + 0.84 * 640)
    )


LONG_TEXT = "长消息测试回复内容"
LONG_OUT = OcrRow(LONG_TEXT, 861, 219, 600, 38)
EXPANDED_DRAFT = OcrRow(LONG_TEXT, 641, 901, 1069, 42)


def test_verify_sent_accepts_wide_outgoing_row_and_detects_expanded_draft():
    assert verify_sent(
        [LONG_OUT, PLACEHOLDER], LONG_TEXT, 1760, 1280, 0.32
    )
    assert not verify_sent(
        [LONG_OUT, EXPANDED_DRAFT], LONG_TEXT, 1760, 1280, 0.32
    )
    assert not verify_sent(
        [EXPANDED_DRAFT], LONG_TEXT, 1760, 1280, 0.32
    )


def test_verify_sent_true_for_outgoing_bubble_and_cleared_input():
    assert verify_sent(
        [OUT, PLACEHOLDER], "spike 测试回复", 1760, 1280, 0.34
    )


def test_verify_sent_false_when_input_still_contains_text():
    assert not verify_sent(
        [OUT, INPUT], "spike 测试回复", 1760, 1280, 0.34
    )


def test_verify_sent_ignores_sidebar_preview_matching_reply_prefix():
    reply = "Dustin，你这图我这边看是张白纸"
    bubble = OcrRow(reply, 876, 783, 705, 38)
    sidebar = OcrRow("Dustin，你这图我这边看…", 235, 178, 288, 30)
    assert verify_sent(
        [sidebar, bubble, PLACEHOLDER], reply, 1760, 1280, 0.32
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


def test_sender_retries_send_button_lookup_when_ocr_misses():
    deps = FakeDeps([[PLACEHOLDER], [SEND], [OUT, PLACEHOLDER]])
    assert Sender(deps).send_text("spike 测试回复") is True
    assert len(deps.clicks) == 2
    assert deps.paste_calls == ["spike 测试回复"]


def test_sender_uses_region_ocr_fallback_when_full_ocr_misses_button():
    deps = FakeDeps([[PLACEHOLDER], [OUT, PLACEHOLDER]])
    calls = []

    def region_ocr(image, input_top, min_x):
        calls.append((input_top, min_x))
        return SEND

    deps.ocr_send_button_region = region_ocr
    assert Sender(deps).send_text("spike 测试回复") is True
    assert len(calls) == 1
    assert calls[0] == pytest.approx(
        (1280 * 0.76, 1760 * 0.34 + 0.55 * (1760 - 1760 * 0.34))
    )
    assert len(deps.clicks) == 2


def test_find_send_button_by_region_ocr_translates_local_coords(
    monkeypatch,
):
    from bridge import capture as capture_module
    from bridge import ocr as ocr_module

    seen = {}

    def fake_image_size(image):
        return (1760, 1280)

    def fake_crop(image, x, y, w, h):
        seen["crop"] = (x, y, w, h)
        return "cropped"

    def fake_recognize(image):
        assert image == "cropped"
        return [OcrRow("发送", 419, 228, 64, 26)]

    monkeypatch.setattr(capture_module, "image_size", fake_image_size)
    monkeypatch.setattr(capture_module, "crop_image", fake_crop)
    monkeypatch.setattr(ocr_module, "recognize", fake_recognize)

    min_x = 1760 * 0.32 + 0.55 * (1760 - 1760 * 0.32)
    input_top = 1280 * 0.76
    button = find_send_button_by_region_ocr("full", input_top, min_x)
    assert button is not None
    assert seen["crop"] == pytest.approx(
        (min_x, input_top, 1760 - min_x, 1280 - input_top)
    )
    assert (button.x, button.y) == pytest.approx(
        (419 + min_x, 228 + input_top)
    )


def test_sender_clears_draft_when_send_button_missing():
    deps = FakeDeps([[PLACEHOLDER]] * 6)
    assert Sender(deps).send_text("spike 测试回复") is False
    # One full attempt, one safe retry after the button was not found.
    assert deps.paste_calls == ["spike 测试回复", "spike 测试回复"]
    assert deps.clear_calls == 4


def test_sender_retries_once_when_send_button_missing_and_records_evidence():
    evidence = []
    deps = FakeDeps(
        [[PLACEHOLDER]] * 3 + [[SEND], [OUT, PLACEHOLDER]]
    )
    deps.save_failure_evidence = (
        lambda image, rows, reason, text: evidence.append(
            (reason, text, list(rows))
        )
        or "/tmp/send-failure.png"
    )
    assert Sender(deps).send_text("spike 测试回复") is True
    assert deps.paste_calls == ["spike 测试回复", "spike 测试回复"]
    assert deps.clear_calls == 3
    assert len(evidence) == 1
    assert evidence[0][0] == "send_button_not_found"
    assert evidence[0][1] == "spike 测试回复"
    assert evidence[0][2] == [PLACEHOLDER]


def test_sender_does_not_retry_after_clicking_send_button():
    deps = FakeDeps([[SEND], [INPUT], [INPUT]])
    assert Sender(deps).send_text("spike 测试回复") is False
    assert deps.paste_calls == ["spike 测试回复"]
    assert deps.clear_calls == 2


def test_sender_clears_quote_card_and_retries_once():
    sender = OcrRow("DustinQ", 739, 190, 92, 24)
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    menu = [target, OcrRow("引用", 1007, 840, 58, 33)]
    quote_input = [
        OcrRow("DustinQ：@小齐哥 测试", 600, 1100, 300, 30),
        OcrRow("回复", 640, 1019, 100, 30),
    ]
    send = [OcrRow("发送", 1639, 1195, 51, 28)]
    out = [OcrRow("回复", 1414, 819, 171, 33), PLACEHOLDER]
    deps = FakeDeps(
        [
            [sender, target],
            menu,
            quote_input,
            [PLACEHOLDER],
            [PLACEHOLDER],
            [PLACEHOLDER],
            quote_input,
            [PLACEHOLDER],
            [sender, target],
            menu,
            quote_input,
            send,
            out,
        ]
    )
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.paste_calls == ["回复", "回复"]
    assert len(deps.right_clicks) == 2
    # First attempt: input quote clear + failure clear. Retry: quote
    # setup clears the input once more before re-inserting the quote.
    assert deps.clear_calls == 3


def test_sender_retries_once_when_text_still_in_input():
    deps = FakeDeps([[SEND], [INPUT], [OUT, PLACEHOLDER]])
    assert Sender(deps).send_text("spike 测试回复") is True
    assert len(deps.clicks) == 3
    assert deps.clear_calls == 1


def test_sender_treats_cleared_input_on_second_attempt_as_sent():
    deps = FakeDeps([[SEND], [INPUT], [PLACEHOLDER]])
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


def test_sender_native_quote_happy_path():
    sender = OcrRow("DustinQ", 739, 190, 92, 24)
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    menu = [target, OcrRow("引用", 1007, 840, 58, 33)]
    quote_input = [
        OcrRow("DustinQ：@小齐哥 测试", 600, 1100, 300, 30),
        OcrRow("回复", 640, 1019, 100, 30),
    ]
    send = [OcrRow("发送", 1639, 1195, 51, 28)]
    out = [OcrRow("回复", 1414, 819, 171, 33), PLACEHOLDER]
    deps = FakeDeps([[sender, target], menu, quote_input, send, out])
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert len(deps.right_clicks) == 1
    assert deps.escapes == 0
    assert deps.clear_calls == 1
    assert deps.paste_calls == ["回复"]
    assert len(deps.clicks) == 3
    assert deps.events.index("clear") < deps.events.index("right_click")


def test_sender_quote_confirmation_tolerates_ocr_sender_typo():
    sender = OcrRow("DustinO", 739, 190, 92, 24)
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    menu = [target, OcrRow("引用", 1007, 840, 58, 33)]
    quote_input = [
        OcrRow("DustinO：@小齐哥 测试", 600, 1100, 300, 30),
        OcrRow("回复", 640, 1019, 100, 30),
    ]
    send = [OcrRow("发送", 1639, 1195, 51, 28)]
    out = [OcrRow("回复", 1414, 819, 171, 33), PLACEHOLDER]
    deps = FakeDeps([[sender, target], menu, quote_input, send, out])
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.escapes == 0
    assert deps.paste_calls == ["回复"]


def test_sender_quote_uses_full_screen_capture_for_menu():
    sender = OcrRow("DustinQ", 739, 190, 92, 24)
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    menu = [
        OcrRow("复制", 1007, 291, 58, 33),
        OcrRow("引用", 1007, 1500, 58, 33),
    ]
    quote_input = [
        OcrRow("DustinQ：@小齐哥 测试", 600, 1100, 300, 30),
    ]
    send = [OcrRow("发送", 1639, 1195, 51, 28)]
    out = [OcrRow("回复", 1414, 819, 171, 33), PLACEHOLDER]
    deps = FakeDeps([[sender, target], menu, quote_input, send, out])
    deps.capture_screen = lambda: (object(), 1710.0, 1107.0)
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert len(deps.right_clicks) == 1
    assert deps.escapes == 0
    assert deps.clear_calls == 1
    assert deps.paste_calls == ["回复"]


def test_sender_quote_fallback_when_target_missing():
    deps = FakeDeps([[], [SEND], [OUT, PLACEHOLDER]])
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.right_clicks == []
    assert deps.paste_calls == ["@DustinQ 回复"]
    assert deps.clear_calls == 2
    assert len(deps.clicks) == 3


def test_sender_quote_fallback_when_menu_missing():
    sender = OcrRow("DustinQ", 739, 190, 92, 24)
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    deps = FakeDeps(
        [[sender, target], [sender, target], [SEND], [OUT, PLACEHOLDER]]
    )
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.escapes == 1
    assert deps.paste_calls == ["@DustinQ 回复"]
    assert deps.clear_calls == 2
    assert len(deps.clicks) == 3


def test_sender_quote_fallback_when_quote_block_missing():
    sender = OcrRow("DustinQ", 739, 190, 92, 24)
    target = OcrRow("@小齐哥 测试", 764, 242, 240, 40)
    menu = [target, OcrRow("引用", 1007, 840, 58, 33)]
    deps = FakeDeps(
        [
            [sender, target],
            menu,
            [PLACEHOLDER],
            [SEND],
            [OUT, PLACEHOLDER],
        ]
    )
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.escapes == 1
    assert deps.paste_calls == ["@DustinQ 回复"]
    assert deps.clear_calls == 2
    assert len(deps.clicks) == 4


def test_sender_text_mode_prefixes_without_right_click():
    deps = FakeDeps([[SEND], [OUT, PLACEHOLDER]])
    deps.quote_mode = "text"
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.right_clicks == []
    assert deps.paste_calls == ["@DustinQ 回复"]
    assert deps.clear_calls == 1


def test_sender_off_mode_sends_text_without_quote_or_prefix():
    deps = FakeDeps([[SEND], [OUT, PLACEHOLDER]])
    deps.quote_mode = "off"
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.right_clicks == []
    assert deps.paste_calls == ["回复"]
    assert deps.clear_calls == 1


def test_sender_quote_fallback_without_mention_prefix():
    deps = FakeDeps([[], [SEND], [OUT, PLACEHOLDER]])
    deps.quote_fallback_mention = False
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.paste_calls == ["回复"]
    assert deps.clear_calls == 2
    assert len(deps.clicks) == 3


def test_sender_quote_fallback_skips_placeholder_sender():
    deps = FakeDeps([[], [SEND], [OUT, PLACEHOLDER]])
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("群成员", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.paste_calls == ["回复"]


def test_sender_text_mode_skips_placeholder_sender():
    deps = FakeDeps([[SEND], [OUT, PLACEHOLDER]])
    deps.quote_mode = "text"
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("群成员", "@小齐哥 测试", 250)
        )
        is True
    )
    assert deps.paste_calls == ["回复"]


def test_sender_quote_confirmation_tolerates_wrapped_multiline_target():
    sender = OcrRow("L", 739.0, 190.0, 14.0, 24.0)
    first_line = "你自己莫名其妙回答了3遍还要怪我？@小齐哥 并发量不"
    second_line = "够了？死机了？网线被拔了？欠费了？"
    target = OcrRow(first_line, 764.0, 242.0, 500.0, 40.0)
    menu = [target, OcrRow("引用", 1007.0, 840.0, 58.0, 33.0)]
    quote_input = [
        OcrRow(
            "L：你自己莫名其妙回答了3遍还要怪我？@小齐哥 并",
            600.0,
            1100.0,
            500.0,
            30.0,
        ),
        OcrRow(
            "发量不够了？死机了？网线被拔了？欠费了？",
            600.0,
            1132.0,
            400.0,
            30.0,
        ),
    ]
    send = [OcrRow("发送", 1639.0, 1195.0, 51.0, 28.0)]
    out = [OcrRow("回复", 1414.0, 819.0, 171.0, 33.0), PLACEHOLDER]
    deps = FakeDeps([[sender, target], menu, quote_input, send, out])
    assert (
        Sender(deps).send_text(
            "回复",
            QuoteTarget("L", f"{first_line}\n{second_line}", 250.0),
        )
        is True
    )
    assert deps.escapes == 0
    assert deps.paste_calls == ["回复"]


def test_sender_quote_confirmation_accepts_truncated_card_preview():
    sender = OcrRow("DustinQ", 739.0, 190.0, 92.0, 24.0)
    quote_text = "这是一段很长的引用内容，用来测试输入框引用卡片被省略号截断后的确认逻辑"
    target = OcrRow(quote_text, 764.0, 242.0, 500.0, 40.0)
    menu = [target, OcrRow("引用", 1007.0, 840.0, 58.0, 33.0)]
    quote_input = [
        OcrRow(
            "DustinQ：这是一段很长的引用内容，…",
            600.0,
            1100.0,
            400.0,
            30.0,
        )
    ]
    send = [OcrRow("发送", 1639.0, 1195.0, 51.0, 28.0)]
    out = [OcrRow("回复", 1414.0, 819.0, 171.0, 33.0), PLACEHOLDER]
    deps = FakeDeps([[sender, target], menu, quote_input, send, out])
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", quote_text, 250.0)
        )
        is True
    )
    assert deps.escapes == 0
    assert deps.paste_calls == ["回复"]


def test_sender_quote_fallback_closes_unconfirmed_quote_card():
    sender = OcrRow("DustinQ", 739.0, 190.0, 92.0, 24.0)
    target = OcrRow("@小齐哥 测试", 764.0, 242.0, 240.0, 40.0)
    menu = [target, OcrRow("引用", 1007.0, 840.0, 58.0, 33.0)]
    quote_input = [
        OcrRow("Alice：@小齐哥 测试", 600.0, 1100.0, 300.0, 30.0)
    ]
    send = [OcrRow("发送", 1639.0, 1195.0, 51.0, 28.0)]
    out = [OcrRow("回复", 1414.0, 819.0, 171.0, 33.0), PLACEHOLDER]
    deps = FakeDeps([[sender, target], menu, quote_input, send, out])
    assert (
        Sender(deps).send_text(
            "回复", QuoteTarget("DustinQ", "@小齐哥 测试", 250.0)
        )
        is True
    )
    assert deps.escapes == 1
    assert deps.paste_calls == ["@DustinQ 回复"]
    assert len(deps.clicks) == 5


def test_sender_image_pastes_and_clicks_send(tmp_path):
    path = tmp_path / "cat.jpg"
    path.write_bytes(b"fake-cat-image")
    deps = FakeDeps([[SEND]])
    assert Sender(deps).send_image(str(path)) is True
    assert deps.paste_image_calls == [str(path)]
    assert deps.paste_calls == []
    assert deps.clicks
    # 第一次点输入框，最后一次点发送按钮
    assert len(deps.clicks) >= 2


def test_sender_image_routes_gif_through_finder_drag(tmp_path):
    path = tmp_path / "meme.gif"
    path.write_bytes(b"GIF89a")
    deps = FakeDeps([])
    deps.drag_file = lambda p: deps.drag_calls.append(p) or True

    assert Sender(deps).send_image(str(path)) is True

    assert deps.drag_calls == [str(path)]
    assert deps.paste_image_calls == []


def test_sender_image_falls_back_to_clipboard_when_gif_drag_fails(
    tmp_path,
):
    path = tmp_path / "meme.gif"
    path.write_bytes(b"GIF89a")
    deps = FakeDeps([[SEND]])
    deps.drag_file = lambda p: deps.drag_calls.append(p) or False

    assert Sender(deps).send_image(str(path)) is True

    assert deps.drag_calls == [str(path)]
    assert deps.paste_image_calls == [str(path)]
    assert deps.clicks


def test_sender_image_does_not_drag_static_images(tmp_path):
    path = tmp_path / "meme.png"
    path.write_bytes(b"PNG")
    deps = FakeDeps([[SEND]])
    deps.drag_file = lambda p: deps.drag_calls.append(p) or True

    assert Sender(deps).send_image(str(path)) is True

    assert deps.drag_calls == []
    assert deps.paste_image_calls == [str(path)]


def test_sender_image_clears_draft_when_send_button_missing(tmp_path):
    path = tmp_path / "cat.jpg"
    path.write_bytes(b"fake-cat-image")
    deps = FakeDeps([[OcrRow("没有按钮", 0, 0, 10, 10)]] * 3)
    assert Sender(deps).send_image(str(path)) is False
    assert deps.paste_image_calls == [str(path)]
    assert deps.clear_calls >= 2


def test_sender_image_rejects_missing_file(tmp_path):
    deps = FakeDeps([])
    assert Sender(deps).send_image(str(tmp_path / "missing.jpg")) is False
    assert deps.paste_image_calls == []
