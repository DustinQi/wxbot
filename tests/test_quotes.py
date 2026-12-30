import pytest

from bridge.models import OcrRow, ParsedMessage
from bridge.quotes import (
    ImageQuoteResult,
    QuoteResolver,
    QuoteResolverDeps,
    extract_original_text,
    find_quote_label_row,
    find_return_button,
    merge_ocr_text,
)
from bridge.window import WindowInfo


class FakeImage:
    def __init__(self, rows, muted_rows=(), size=(1760, 1280), pixels=None):
        self.rows = list(rows)
        self.muted_rows = set(muted_rows)
        self.size = size
        self.pixels = pixels


class Recorder:
    def __init__(self):
        self.right_clicks = []
        self.clicks = []
        self.escapes = 0
        self.sleeps = []
        self.scrolls = []
        self.restores = 0
        self.activates = 0


def make_deps(
    window_images,
    screen_images=(),
    clipboard="",
    is_muted=None,
    image_pixels=None,
    find_viewer_window=None,
    encode_image_data_url=None,
    crop_image=None,
    capture_window=None,
    list_window_ids=None,
):
    window = WindowInfo(1, 100.0, 200.0, 880.0, 640.0)
    win_iter = iter(window_images)
    screen_iter = iter(screen_images)
    rec = Recorder()
    deps = QuoteResolverDeps(
        get_window=lambda: window,
        capture_window=capture_window or (lambda w: next(win_iter)),
        capture_screen=lambda: (next(screen_iter), 1440.0, 900.0),
        ocr=lambda image: image.rows,
        image_size=lambda image: image.size,
        image_pixels=image_pixels or (lambda image: image),
        click=lambda x, y: rec.clicks.append((x, y)),
        right_click=lambda x, y: rec.right_clicks.append((x, y)),
        press_escape=lambda: setattr(rec, "escapes", rec.escapes + 1),
        activate=lambda: setattr(rec, "activates", rec.activates + 1),
        sleep=lambda seconds: rec.sleeps.append(seconds),
        restore_bottom=lambda: setattr(rec, "restores", rec.restores + 1),
        scroll_chat=lambda lines: rec.scrolls.append(lines),
        read_clipboard=lambda: clipboard,
        find_viewer_window=find_viewer_window
        or (lambda window, exclude_ids: None),
        list_window_ids=list_window_ids or (lambda: set()),
        encode_image_data_url=encode_image_data_url
        or (lambda image, **kwargs: ""),
        crop_image=crop_image or (lambda image, x, y, w, h: image),
        is_muted=is_muted or (lambda pixels, row: row in pixels.muted_rows),
        bot_nickname="小齐哥",
    )
    return QuoteResolver(deps), rec


def test_resolve_text_untruncated_returns_snippet_without_ui_actions():
    resolver, rec = make_deps([])
    assert resolver.resolve_text("小齐哥", "短引用", False) == "短引用"
    assert rec.right_clicks == []
    assert rec.clicks == []
    assert rec.restores == 0


def test_find_quote_label_row_matches_muted_sender_row():
    title = OcrRow("bot-test （2）", 629, 41, 163, 30)
    quote = OcrRow("小齐哥：《加班志》工位灯火到三更", 762, 901, 565, 34)
    rows = [title, quote]
    muted = lambda row: row == quote
    assert (
        find_quote_label_row(
            rows, "小齐哥", "《加班志》工位灯火", 1760, 1280, 0.32, muted
        )
        == quote
    )
    assert (
        find_quote_label_row(
            rows, "小齐哥", "不匹配的片段", 1760, 1280, 0.32, muted
        )
        is None
    )
    label = OcrRow("DustinQ：", 762, 689, 103, 27)
    rows2 = [title, label]
    assert (
        find_quote_label_row(
            rows2, "DustinQ", "", 1760, 1280, 0.32, lambda row: row == label,
            exact_label=True,
        )
        == label
    )
    assert (
        find_quote_label_row(
            rows2, "DustinQ", "", 1760, 1280, 0.32, lambda row: row == label
        )
        is None
    )


def test_find_quote_label_row_prefers_label_near_parsed_quote():
    top = OcrRow("DustinQ：", 762, 340, 103, 27)
    bottom = OcrRow("DustinQ：", 762, 878, 103, 27)
    rows = [top, bottom]
    muted = lambda row: row in (top, bottom)
    assert (
        find_quote_label_row(
            rows, "DustinQ", "", 1760, 1280, 0.32, muted,
            exact_label=True,
        )
        == bottom
    )
    assert (
        find_quote_label_row(
            rows, "DustinQ", "", 1760, 1280, 0.32, muted,
            exact_label=True, prefer_y=top.y,
        )
        == top
    )


def test_find_return_button_keeps_standalone_row():
    standalone = OcrRow("＜回到引用位置", 1498, 928, 182, 30)
    assert (
        find_return_button([standalone], "回到引用位置")
        is standalone
    )


def test_find_return_button_handles_ocr_merged_with_chat_text():
    merged = OcrRow(
        "后半场转到夸胡总，江总起的头，7姐和丝丝非要回到引用位置",
        861.0,
        924.0,
        819.3,
        42.0,
    )
    button = find_return_button([merged], "回到引用位置")
    assert button is not None
    assert button.x > 1400
    assert button.x + button.w <= merged.x + merged.w
    assert button.x + button.w > 1500


def test_merge_ocr_text_overlaps_lines():
    assert merge_ocr_text("A\nB\nC", "B\nC\nD") == "A\nB\nC\nD"
    assert merge_ocr_text("A\nB", "A\nB") == "A\nB"
    assert merge_ocr_text("A\nB", "X\nY") == "A\nB"


def test_extract_original_text_stitches_adjacent_blocks():
    blocks = [
        ParsedMessage("bot-test", "", "《加班志》", "out", 0, 143, 1213, 121, 30, bottom=173),
        ParsedMessage(
            "bot-test", "", "工位灯火到三更，\n谁把青春换虚名。", "out", 1, 221, 1217, 216, 40,
            bottom=298,
        ),
        ParsedMessage("bot-test", "", "KPI 高得像山，", "out", 2, 380, 1217, 180, 38, bottom=418),
    ]
    text = extract_original_text(
        blocks,
        "小齐哥",
        "《加班志》工位灯火到三更，谁把青春换虚\n名。群里点赞抢头名，只因领导.",
        "小齐哥",
        (),
    )
    assert text == (
        "《加班志》\n工位灯火到三更，\n谁把青春换虚名。\nKPI 高得像山，"
    )


def test_resolve_text_uses_jump_clipboard_copy_and_restores():
    quote_row = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 762, 901, 565, 34
    )
    initial = FakeImage(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), quote_row],
        muted_rows={quote_row},
    )
    jumped = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("《加班志》", 1213, 143, 121, 30),
            OcrRow("工位灯火到三更，", 1217, 221, 212, 40),
            OcrRow("谁把青春换虚名。", 1217, 260, 216, 38),
        ]
    )
    restored = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("＜回到引用位置", 1498, 928, 182, 30),
        ]
    )
    locate_menu = FakeImage(
        [OcrRow("定位到原文位置", 1000, 1200, 200, 40)], size=(2880, 1800)
    )
    copy_menu = FakeImage([OcrRow("复制", 1400, 500, 70, 30)], size=(2880, 1800))
    full_text = "《加班志》\n工位灯火到三更，\n谁把青春换虚名。\n要卷？先卷本事。别卷工时。"
    resolver, rec = make_deps(
        [initial, jumped, restored],
        [locate_menu, copy_menu],
        clipboard=full_text,
    )
    snippet = "《加班志》工位灯火到三更，谁把青春换虚\n名。群里点赞抢头名，方案改了七遍整，只因领导."
    result = resolver.resolve_text("小齐哥", snippet, True)
    assert result == full_text
    assert len(rec.right_clicks) == 2
    assert rec.right_clicks[0] == pytest.approx((622.25, 659.0))
    assert rec.right_clicks[1] == pytest.approx((736.75, 279.0))
    assert len(rec.clicks) == 3
    assert rec.clicks[0] == pytest.approx((550.0, 610.0))
    assert rec.clicks[1] == pytest.approx((717.5, 257.5))
    assert rec.clicks[2] == pytest.approx((894.5, 671.5))
    assert rec.restores == 1
    assert rec.escapes == 0
    assert rec.scrolls == []


def test_resolve_text_falls_back_to_ocr_stitching():
    quote_row = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 762, 901, 565, 34
    )
    initial = FakeImage(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), quote_row],
        muted_rows={quote_row},
    )
    jumped = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("《加班志》", 1213, 143, 121, 30),
            OcrRow("工位灯火到三更，", 1217, 221, 212, 40),
            OcrRow("谁把青春换虚名。", 1217, 260, 216, 38),
            OcrRow("KPI 高得像山，", 1217, 380, 180, 38),
        ]
    )
    restored = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("＜回到引用位置", 1498, 928, 182, 30),
        ]
    )
    locate_menu = FakeImage(
        [OcrRow("定位到原文位置", 1000, 1200, 200, 40)], size=(2880, 1800)
    )
    no_copy_menu = FakeImage(
        [OcrRow("没有复制项", 1400, 500, 100, 30)], size=(2880, 1800)
    )
    resolver, rec = make_deps(
        [initial, jumped, jumped, restored],
        [locate_menu, no_copy_menu],
        clipboard="",
    )
    snippet = "《加班志》工位灯火到三更，谁把青春换虚\n名。群里点赞抢头名，方案改了七遍整，只因领导."
    result = resolver.resolve_text("小齐哥", snippet, True)
    assert result == (
        "《加班志》\n工位灯火到三更，\n谁把青春换虚名。\nKPI 高得像山，"
    )
    assert rec.scrolls == [3]
    assert rec.restores == 1
    assert rec.escapes == 1


def test_resolve_text_menu_missing_escapes_and_uses_snippet():
    quote_row = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 762, 901, 565, 34
    )
    initial = FakeImage(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), quote_row],
        muted_rows={quote_row},
    )
    empty_menu = FakeImage(
        [OcrRow("菜单里没有定位项", 1000, 1200, 200, 40)], size=(2880, 1800)
    )
    resolver, rec = make_deps([initial], [empty_menu], clipboard="")
    snippet = "《加班志》工位灯火到三更，谁把青春换虚"
    assert resolver.resolve_text("小齐哥", snippet, True) == snippet
    assert len(rec.right_clicks) == 1
    assert rec.clicks == []
    assert rec.escapes == 1
    assert rec.restores == 0


def test_resolve_text_errors_do_not_raise():
    def failing_capture(window):
        raise RuntimeError("capture failed")

    resolver, rec = make_deps(
        [], [], clipboard="", capture_window=failing_capture
    )
    assert resolver.resolve_text("小齐哥", "长片段", True) == "长片段"


from bridge.capture import BBox, PixelBuffer
from bridge.quotes import (
    VIEWER_RENDER_POLL_ATTEMPTS,
    VIEWER_RENDER_POLL_INTERVAL_S,
    locate_thumbnail,
)


def _pixel_buffer(width, height, fill=(250, 250, 250)):
    return PixelBuffer(width, height, bytes((*fill, 255)) * (width * height))


def _paint(buffer, box, color):
    data = bytearray(buffer.rgba)
    for y in range(int(box.y), int(box.y + box.h)):
        for x in range(int(box.x), int(box.x + box.w)):
            i = (y * buffer.width + x) * 4
            data[i : i + 3] = bytes(color)
    return PixelBuffer(buffer.width, buffer.height, bytes(data))


def _translucent_sticker_buffer(width=400, height=400):
    data = bytearray(width * height * 4)
    for y in range(50, 350):
        for x in range(50, 350):
            i = (y * width + x) * 4
            data[i : i + 4] = bytes((120, 120, 120, 254))
    return PixelBuffer(width, height, bytes(data))


def test_locate_thumbnail_finds_region_right_of_label():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    rows = [OcrRow("bot-test （2）", 300, 20, 100, 20), label]
    pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    assert locate_thumbnail(pixels, label, 880, 640, rows, 0.32) == BBox(
        450, 335, 30, 45
    )
    assert (
        locate_thumbnail(_pixel_buffer(880, 640), label, 880, 640, rows, 0.32)
        is None
    )


def test_resolve_image_clicks_thumbnail_captures_viewer_and_closes():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    viewer_pixels = _paint(
        _pixel_buffer(400, 300, fill=(255, 255, 255)),
        BBox(100, 100, 80, 120),
        (200, 30, 30),
    )
    viewer_image = FakeImage([], size=(400, 300), pixels=viewer_pixels)
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    crops = []
    resolver, rec = make_deps(
        [main_image, viewer_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        encode_image_data_url=lambda image, **kwargs: "data:image/jpeg;base64,VIEWER",
        crop_image=lambda image, x, y, w, h: crops.append((x, y, w, h)) or image,
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    )
    assert result == ImageQuoteResult(True, "data:image/jpeg;base64,VIEWER")
    assert rec.clicks == [pytest.approx((565.0, 557.5))]
    assert rec.escapes == 1
    assert crops == [pytest.approx((100, 100, 80, 120))]


def test_resolve_image_without_thumbnail_returns_not_image():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    pixels = _pixel_buffer(880, 640)
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=pixels,
    )
    resolver, rec = make_deps(
        [main_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    ) == ImageQuoteResult(False, None)
    assert rec.clicks == []
    assert rec.escapes == 0


def test_resolve_image_closes_and_degrades_when_viewer_missing():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    resolver, rec = make_deps(
        [main_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: None,
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    ) == ImageQuoteResult(True, None)
    assert len(rec.clicks) == 1
    assert rec.escapes == 1


def test_resolve_image_polls_for_delayed_viewer_window():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    viewer_image = FakeImage(
        [],
        size=(400, 300),
        pixels=_paint(
            _pixel_buffer(400, 300, fill=(255, 255, 255)),
            BBox(100, 100, 80, 120),
            (200, 30, 30),
        ),
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    calls = []

    def find_viewer(window, exclude_ids):
        calls.append(set(exclude_ids))
        return None if len(calls) < 3 else viewer_window

    resolver, rec = make_deps(
        [main_image, viewer_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=find_viewer,
        encode_image_data_url=lambda image, **kwargs: "data:image/jpeg;base64,DELAYED",
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    )
    assert result == ImageQuoteResult(
        True, "data:image/jpeg;base64,DELAYED"
    )
    assert len(calls) == 3
    assert rec.escapes == 1


def test_resolve_image_waits_for_viewer_content_to_render():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    blank_viewer = FakeImage(
        [],
        size=(400, 300),
        pixels=_pixel_buffer(400, 300, fill=(255, 255, 255)),
    )
    rendered_viewer = FakeImage(
        [],
        size=(400, 300),
        pixels=_paint(
            _pixel_buffer(400, 300, fill=(255, 255, 255)),
            BBox(100, 100, 80, 120),
            (200, 30, 30),
        ),
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    encoded = []
    resolver, rec = make_deps(
        [main_image, blank_viewer, rendered_viewer],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        encode_image_data_url=lambda image, **kwargs: encoded.append(
            image
        )
        or "data:image/jpeg;base64,VIEWER",
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    )
    assert result == ImageQuoteResult(
        True, "data:image/jpeg;base64,VIEWER"
    )
    assert encoded == [rendered_viewer]
    assert VIEWER_RENDER_POLL_INTERVAL_S in rec.sleeps
    assert rec.escapes == 1


def test_resolve_image_accepts_translucent_sticker_preview():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    preview_image = FakeImage(
        [],
        size=(400, 400),
        pixels=_translucent_sticker_buffer(),
    )
    preview_window = WindowInfo(2, 300, 100, 200, 200)
    resolver, rec = make_deps(
        [main_image, preview_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: preview_window,
        encode_image_data_url=lambda image, **kwargs: (
            "data:image/jpeg;base64,STICKER"
        ),
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    )
    assert result == ImageQuoteResult(
        True, "data:image/jpeg;base64,STICKER"
    )
    assert rec.escapes == 1


def test_resolve_image_degrades_when_viewer_stays_blank():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    blank_viewer = FakeImage(
        [],
        size=(400, 300),
        pixels=_pixel_buffer(400, 300, fill=(255, 255, 255)),
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    viewer_captures = 0

    def capture_by_window(window):
        nonlocal viewer_captures
        if window.window_id == 1:
            return main_image
        viewer_captures += 1
        return blank_viewer

    encode_calls = []
    resolver, rec = make_deps(
        [],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        capture_window=capture_by_window,
        encode_image_data_url=lambda image, **kwargs: encode_calls.append(
            image
        )
        or "data",
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    )
    assert result == ImageQuoteResult(True, None)
    assert encode_calls == []
    assert viewer_captures == VIEWER_RENDER_POLL_ATTEMPTS
    assert rec.sleeps.count(VIEWER_RENDER_POLL_INTERVAL_S) >= (
        VIEWER_RENDER_POLL_ATTEMPTS - 1
    )
    assert rec.escapes == 1


def test_resolve_image_closes_on_viewer_capture_failure():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    viewer_captures = 0

    def capture_by_window(window):
        nonlocal viewer_captures
        if window.window_id == 1:
            return main_image
        viewer_captures += 1
        raise RuntimeError("viewer capture failed")

    resolver, rec = make_deps(
        [],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        capture_window=capture_by_window,
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    ) == ImageQuoteResult(True, None)
    assert viewer_captures == VIEWER_RENDER_POLL_ATTEMPTS
    assert rec.escapes == 1


def test_resolve_image_retries_transient_viewer_capture_failure():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    rendered_viewer = FakeImage(
        [],
        size=(400, 300),
        pixels=_paint(
            _pixel_buffer(400, 300, fill=(255, 255, 255)),
            BBox(100, 100, 80, 120),
            (200, 30, 30),
        ),
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    viewer_captures = 0

    def capture_by_window(window):
        nonlocal viewer_captures
        if window.window_id == 1:
            return main_image
        viewer_captures += 1
        if viewer_captures == 1:
            raise RuntimeError("could not create image from window")
        return rendered_viewer

    resolver, rec = make_deps(
        [],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        capture_window=capture_by_window,
        encode_image_data_url=lambda image, **kwargs: (
            "data:image/jpeg;base64,RETRIED"
        ),
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    ) == ImageQuoteResult(True, "data:image/jpeg;base64,RETRIED")
    assert viewer_captures == 2
    assert rec.escapes == 1


def test_resolve_image_falls_back_to_screen_crop_when_viewer_capture_fails():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    screen_image = FakeImage(
        [], size=(2880, 1800), pixels=_pixel_buffer(2880, 1800)
    )
    crops = []

    def capture_by_window(window):
        if window.window_id == 1:
            return main_image
        raise RuntimeError("could not create image from window")

    def crop(image, x, y, w, h):
        crops.append((x, y, w, h))
        return FakeImage(
            [],
            size=(int(w), int(h)),
            pixels=_paint(
                _pixel_buffer(int(w), int(h), fill=(255, 255, 255)),
                BBox(200, 300, 200, 200),
                (200, 30, 30),
            ),
        )

    resolver, rec = make_deps(
        [],
        [screen_image],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        capture_window=capture_by_window,
        crop_image=crop,
        encode_image_data_url=lambda image, **kwargs: (
            "data:image/jpeg;base64,SCREEN"
        ),
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    ) == ImageQuoteResult(True, "data:image/jpeg;base64,SCREEN")
    assert crops == [
        (600.0, 200.0, 1600.0, 1200.0),
        (200.0, 300.0, 200.0, 200.0),
    ]
    assert rec.escapes == 1


def test_resolve_image_recaptures_fresh_frame_before_locating():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    stale_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=_pixel_buffer(880, 640),
    )
    fresh_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    fresh_main = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=fresh_pixels,
    )
    viewer_image = FakeImage(
        [],
        size=(400, 300),
        pixels=_paint(
            _pixel_buffer(400, 300, fill=(255, 255, 255)),
            BBox(100, 100, 80, 120),
            (200, 30, 30),
        ),
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    resolver, rec = make_deps(
        [fresh_main, viewer_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        encode_image_data_url=lambda image, **kwargs: "data:image/jpeg;base64,FRESH",
    )
    result = resolver.resolve_image(
        "DustinQ", stale_image, stale_image.rows, label_row=label
    )
    assert result == ImageQuoteResult(True, "data:image/jpeg;base64,FRESH")


def test_resolve_image_rejects_preexisting_viewer_window():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    viewer_calls = []
    resolver, rec = make_deps(
        [main_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_calls.append(
            (window, set(exclude_ids))
        ) or viewer_window,
        list_window_ids=lambda: {2},
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    ) == ImageQuoteResult(True, None)
    assert viewer_calls[0][1] == {2}
    assert rec.escapes == 1


def test_resolve_image_presses_escape_again_when_viewer_persists():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    main_pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    main_image = FakeImage(
        [OcrRow("bot-test （2）", 300, 20, 100, 20), label],
        size=(880, 640),
        pixels=main_pixels,
    )
    viewer_image = FakeImage(
        [],
        size=(400, 300),
        pixels=_paint(
            _pixel_buffer(400, 300, fill=(255, 255, 255)),
            BBox(100, 100, 80, 120),
            (200, 30, 30),
        ),
    )
    viewer_window = WindowInfo(2, 300, 100, 800, 600)
    ids = iter([set(), {2}])
    resolver, rec = make_deps(
        [main_image, viewer_image],
        [],
        image_pixels=lambda image: image.pixels,
        is_muted=lambda pixels, row: row == label,
        find_viewer_window=lambda window, exclude_ids: viewer_window,
        list_window_ids=lambda: next(ids),
        encode_image_data_url=lambda image, **kwargs: "data:image/jpeg;base64,VIEWER",
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows
    )
    assert result.is_image
    assert rec.escapes == 2


def test_locate_thumbnail_finds_region_below_label():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    rows = [OcrRow("bot-test （2）", 300, 20, 100, 20), label]
    pixels = _paint(
        _pixel_buffer(880, 640), BBox(390, 370, 30, 45), (20, 120, 200)
    )
    assert locate_thumbnail(pixels, label, 880, 640, rows, 0.32) == BBox(
        390, 370, 30, 45
    )


def test_locate_thumbnail_ignores_bubble_background_in_region():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    rows = [OcrRow("bot-test （2）", 300, 20, 100, 20), label]
    pixels = _paint(
        _pixel_buffer(880, 640), BBox(442, 330, 150, 80), (157, 242, 159)
    )
    pixels = _paint(pixels, BBox(620, 345, 30, 45), (20, 120, 200))
    assert locate_thumbnail(pixels, label, 880, 640, rows, 0.32) == BBox(
        620, 345, 30, 45
    )


def test_locate_thumbnail_ignores_far_right_edge_artifacts():
    label = OcrRow("DustinQ：", 380, 340, 60, 20)
    rows = [OcrRow("bot-test （2）", 300, 20, 100, 20), label]
    pixels = _paint(
        _pixel_buffer(880, 640), BBox(450, 335, 30, 45), (20, 120, 200)
    )
    pixels = _paint(pixels, BBox(870, 330, 10, 80), (220, 220, 220))
    assert locate_thumbnail(pixels, label, 880, 640, rows, 0.32) == BBox(
        450, 335, 30, 45
    )


def test_find_quote_label_row_matches_short_first_line_prefix():
    quote = OcrRow("小齐哥：床前明月光", 762, 901, 200, 30)
    rows = [OcrRow("bot-test （2）", 629, 41, 163, 30), quote]
    snippet = "床前明月光\n疑是地上霜。举头望明月，低头思故乡。"
    assert (
        find_quote_label_row(
            rows, "小齐哥", snippet, 1760, 1280, 0.32,
            lambda row: row == quote,
        )
        == quote
    )


def test_resolve_text_scroll_extension_merges_when_start_scrolled_off():
    quote_row = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 762, 901, 565, 34
    )
    initial = FakeImage(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), quote_row],
        muted_rows={quote_row},
    )
    jumped = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("《加班志》", 1213, 143, 121, 30),
            OcrRow("工位灯火到三更，", 1217, 221, 212, 40),
            OcrRow("谁把青春换虚名。", 1217, 260, 216, 38),
        ]
    )
    scrolled = FakeImage(
        [
            OcrRow("谁把青春换虚名。", 1217, 140, 216, 38),
            OcrRow("KPI 高得像山，", 1217, 190, 180, 38),
        ]
    )
    restored = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("＜回到引用位置", 1498, 928, 182, 30),
        ]
    )
    locate_menu = FakeImage(
        [OcrRow("定位到原文位置", 1000, 1200, 200, 40)], size=(2880, 1800)
    )
    no_copy_menu = FakeImage(
        [OcrRow("没有复制项", 1400, 500, 100, 30)], size=(2880, 1800)
    )
    resolver, rec = make_deps(
        [initial, jumped, scrolled, scrolled, restored],
        [locate_menu, no_copy_menu],
        clipboard="",
    )
    snippet = (
        "《加班志》工位灯火到三更，谁把青春换虚\n"
        "名。群里点赞抢头名，方案改了七遍整，只因领导."
    )
    result = resolver.resolve_text("小齐哥", snippet, True)
    assert result == (
        "《加班志》\n工位灯火到三更，\n谁把青春换虚名。\nKPI 高得像山，"
    )
    assert rec.scrolls == [3, 3]
    assert rec.restores == 1


def test_resolve_text_copy_menu_exception_escapes_and_restores():
    quote_row = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 762, 901, 565, 34
    )
    initial = FakeImage(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), quote_row],
        muted_rows={quote_row},
    )
    jumped = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("《加班志》", 1213, 143, 121, 30),
            OcrRow("工位灯火到三更，", 1217, 221, 212, 40),
        ]
    )
    restored = FakeImage(
        [
            OcrRow("bot-test （2）", 629, 41, 163, 30),
            OcrRow("＜回到引用位置", 1498, 928, 182, 30),
        ]
    )
    locate_menu = FakeImage(
        [OcrRow("定位到原文位置", 1000, 1200, 200, 40)], size=(2880, 1800)
    )
    resolver, rec = make_deps(
        [initial, jumped, restored], [locate_menu], clipboard=""
    )
    snippet = "《加班志》工位灯火到三更，谁把青春换虚\n名。"
    assert resolver.resolve_text("小齐哥", snippet, True) == snippet
    assert rec.escapes == 1
    assert rec.restores == 1
    assert len(rec.right_clicks) == 2
