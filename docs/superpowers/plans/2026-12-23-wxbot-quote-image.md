# wxbot 引用消息读取与图片引用识图 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 当群消息同时引用某条消息并 @小齐哥 时，读取被引用文字（长文取全文），被引用的是图片则通过微信原图窗口截图交给 `deepseek-flash` 识图，再结合提问作答。

**Architecture:** 保持「窗口截图 → Vision OCR → 布局解析 → 去重 → 回复」主链路。`bridge/layout.py` 根据灰色行样式把气泡下方的引用块挂到上方消息；`bridge/quotes.py` 的 `QuoteResolver` 在 `VisualTransport.poll()` 内按需做界面操作（右键「定位到原文位置」、右键「复制」/OCR 回退、点击缩略图打开「图片和视频」窗口），解析期间不把界面帧交给去重器，结束恢复原位。`QuotedMessage` 经 `Message` 传入 `ChatService`，当前轮用 OpenAI 兼容的多模态 content 数组附带图片 data URL。

**Tech Stack:** Python 3.11、pytest、PyObjC（Quartz/AppKit/Vision）、openai SDK、Tart macOS VM（WeChat 4.x 固定浅色主题）。

**Spec:** `docs/superpowers/specs/2026-12-23-wxbot-quote-image-design.md`

## Global Constraints

- 不新增第三方依赖；只用标准库 + 现有 `pyobjc-framework-*`、`openai`、`python-dotenv`。
- 测试命令 `./venv/bin/pytest -q`；最终必须全绿，现有 239 passed, 2 skipped 不能回归。
- 用户未要求 commit 时不要执行 `git commit` / `git push`；计划中的提交检查点只在用户明确授权后执行。
- 不修改人设、风格/画像学习、额度、web 工具、自动聚焦、心跳逻辑；不新增必填配置项。
- 只有 incoming 且 `is_at_me` 的消息才触发引用界面操作（右键、点击、截图、跳转、打开图片窗口）；非 @ 引用消息只被动解析引用块，不操作界面、不回复。
- 不读微信数据库/本地缓存，不引入新模型或新 API Key；图片只发给现有 `deepseek-flash`。
- 任何跳转/菜单/窗口操作失败或异常都要降级为可见片段或无图标记，不能让 `poll()` 抛异常；操作后必须 Esc 关闭弹窗/窗口并恢复聊天原位。
- 日志不输出 data URL、被引用全文、API Key；`runtime/`、`logs/` 保持 gitignore。
- 所有与微信坐标相关的换算使用 `bridge.window.image_to_screen` 或 `屏幕尺寸/截图尺寸` 比例，不硬编码窗口位置；像素阈值来自实测（正文亮度 23–39、引用文字约 160、聊天背景 250）。

## Review Focus

- 引用块未被识别为灰色（`is_muted` 为 None 或阈值失效）时：不能吞掉 @ 消息或崩溃，应退化为旧解析行为（引用块行成为独立消息）；由 Task 1 的 `test_quote_rows_without_muted_predicate_keep_old_parsing` 锁定。
- 非 @ 引用消息：不能触发任何右键/点击/截图/查看器，也不能让引用块进入 collector 成为 `群成员：DustinQ：` 噪声；由 Task 6 的 `test_non_at_quote_message_does_not_call_resolver` 和 Task 1 的引用块不入消息用例锁定。
- 只有引用 + @、没有额外提问（空问题），以及侧边栏预览与当前画面不一致（stale）时：必须响应且不能把刚到的 @ 消息标成已见丢弃；由 Task 6 的 `test_quote_only_mention_is_answered`、`test_stale_refresh_skipped_when_frame_has_at_mention_with_quote` 锁定。
- 跳转原文/图片窗口失败、菜单缺失、截图异常：必须 Esc 关闭并按「回到引用位置」/「跳转到最新消息」/滚回底部恢复，返回可见片段或 `kind="image"` 无图标记，且不抛异常；由 Task 3 的菜单缺失/异常用例和 Task 4 的 viewer 缺失/捕获失败用例锁定。
- 长原文跨多个段落块或被浮动按钮遮挡：剪贴板复制要拿到精确全文，OCR 回退要能跨相邻消息块拼接并合并滚动帧；由 Task 3 的 clipboard 用例、`test_extract_original_text_stitches_adjacent_blocks`、`test_merge_ocr_text_overlaps_lines` 锁定。

---

### Task 1: 引用块数据模型与布局解析

**Files:**
- Modify: `bridge/models.py`
- Modify: `bridge/layout.py`
- Test: `tests/test_layout.py`

**Interfaces:**
- Consumes: 现有 `OcrRow`、`normalize_text`、`parse_messages(...)`、`preview_is_stale(...)`。
- Produces:
  - `bridge.models.ParsedQuote(sender: str, text: str, truncated: bool, has_image_hint: bool, label_row: OcrRow, rows: tuple[OcrRow, ...])`（frozen dataclass）。
  - `ParsedMessage` 增加字段 `bottom: float = 0.0`、`quote: ParsedQuote | None = None`（追加在现有字段之后，保持旧位置参数兼容）。
  - `bridge.layout.QUOTE_TRUNCATION_CHARS = 30`、`split_quote_label(text: str) -> tuple[str, str] | None`。
  - `parse_messages(..., is_muted: Callable[[OcrRow], bool] | None = None)`：`is_muted` 为 None 时行为与现在完全一致；传入时把灰色引用块挂到上方消息，不产生独立消息。
  - `preview_is_stale` 的可见文本集合包含 `message.quote.text`。

- [ ] **Step 1: 在 `tests/test_layout.py` 写失败测试**

顶部 import 增加 `split_quote_label`、`ParsedQuote`。追加：

```python
def test_split_quote_label_handles_fullwidth_and_ascii_colon():
    assert split_quote_label("小齐哥：就这个群 别的没有") == (
        "小齐哥",
        "就这个群 别的没有",
    )
    assert split_quote_label("DustinQ：") == ("DustinQ", "")
    assert split_quote_label("DustinQ: @小齐哥 你好") == (
        "DustinQ",
        "@小齐哥 你好",
    )
    assert split_quote_label("没有冒号的一行") is None
    assert split_quote_label(
        "这是一个超过二十个字符的很长很长的发送者名称：内容"
    ) is None


def test_short_text_quote_attaches_to_preceding_message():
    title = OcrRow("bot-test （2）", 629, 41, 163, 30)
    sender = OcrRow("DustinQ", 739, 556, 91, 23)
    question = OcrRow("@小齐哥 问个问题", 762, 613, 341, 35)
    quote = OcrRow("小齐哥：就这个群 别的没有", 762, 689, 300, 27)
    msgs = parse_messages(
        [title, sender, question, quote],
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row == quote,
    )
    assert len(msgs) == 1
    message = msgs[0]
    assert message.text == "@小齐哥 问个问题"
    assert message.direction == "in"
    assert message.quote is not None
    assert (message.quote.sender, message.quote.text) == (
        "小齐哥",
        "就这个群 别的没有",
    )
    assert message.quote.truncated is False
    assert message.quote.has_image_hint is False
    assert message.quote.label_row == quote
    assert message.quote.rows == (quote,)


def test_quote_rows_without_muted_predicate_keep_old_parsing():
    rows = [
        OcrRow("bot-test （2）", 629, 41, 163, 30),
        OcrRow("@小齐哥 问个问题", 762, 613, 341, 35),
        OcrRow("小齐哥：就这个群 别的没有", 762, 689, 300, 27),
    ]
    msgs = parse_messages(rows, 1760, 1280, "bot-test", 0.32)
    assert [m.text for m in msgs] == ["@小齐哥 问个问题", "小齐哥：就这个群 别的没有"]
    assert all(m.quote is None for m in msgs)


def test_multiline_truncated_quote_joins_rows_and_flags_truncated():
    q1 = OcrRow(
        "小齐哥：《加班志》工位灯火到三更，谁把青春换虚",
        758.6,
        901,
        565,
        34,
    )
    q2 = OcrRow(
        "名。群里点赞抢头名，方案改了七遍整，只因领导.",
        762.4,
        935,
        573,
        31,
    )
    rows = [
        OcrRow("bot-test （2）", 629, 41, 163, 30),
        OcrRow("@小齐哥 这是什么车知道吗", 762, 613, 341, 35),
        q1,
        q2,
    ]
    msgs = parse_messages(
        rows,
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row in (q1, q2),
    )
    assert len(msgs) == 1
    quote = msgs[0].quote
    assert quote is not None
    assert quote.text == (
        "《加班志》工位灯火到三更，谁把青春换虚\n"
        "名。群里点赞抢头名，方案改了七遍整，只因领导."
    )
    assert quote.truncated is True
    assert quote.has_image_hint is False
    assert quote.label_row == q1
    assert quote.rows == (q1, q2)


def test_image_quote_label_only_sets_has_image_hint():
    label = OcrRow("DustinQ：", 762, 689, 103, 27)
    rows = [
        OcrRow("bot-test （2）", 629, 41, 163, 30),
        OcrRow("@小齐哥 这是什么车知道吗", 762, 613, 341, 35),
        label,
    ]
    msgs = parse_messages(
        rows,
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row == label,
    )
    assert len(msgs) == 1
    quote = msgs[0].quote
    assert quote is not None
    assert (quote.sender, quote.text) == ("DustinQ", "")
    assert quote.has_image_hint is True
    assert quote.truncated is False


def test_outgoing_quote_block_attaches_to_outgoing_message():
    out = OcrRow(
        "你这就一句话，车呢？图呢？我是诗人，又不是神仙，隔",
        880,
        821,
        701,
        42,
    )
    qrow = OcrRow(
        "DustinQ：@小齐哥 这是什么车知道吗", 1183, 935, 398, 27
    )
    msgs = parse_messages(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), out, qrow],
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row == qrow,
    )
    assert len(msgs) == 1
    assert msgs[0].direction == "out"
    assert msgs[0].text.startswith("你这就一句话")
    assert msgs[0].quote is not None
    assert msgs[0].quote.sender == "DustinQ"
    assert msgs[0].quote.text == "@小齐哥 这是什么车知道吗"


def test_quote_block_at_top_without_message_is_dropped():
    label = OcrRow("DustinQ：", 762, 200, 103, 27)
    msgs = parse_messages(
        [OcrRow("bot-test （2）", 629, 41, 163, 30), label],
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row == label,
    )
    assert msgs == []


def test_quote_overlay_labels_are_ignored_as_noise():
    rows = [
        OcrRow("bot-test （2）", 629, 41, 163, 30),
        OcrRow("回到引用位置", 1498, 928, 182, 30),
        OcrRow("跳转到最新消息", 1515, 927, 164, 26),
        OcrRow("你好", 762, 400, 60, 30),
    ]
    msgs = parse_messages(rows, 1760, 1280, "bot-test", 0.32)
    assert [m.text for m in msgs] == ["你好"]


def test_parse_messages_records_message_bottom():
    msgs = parse_messages(ROWS, 1896, 1416, "bot-test", 0.34)
    assert msgs[0].bottom == 248  # "1" 行 y=226, h=22


def test_preview_is_stale_matches_quote_text():
    quote = ParsedQuote(
        sender="小齐哥",
        text="《加班志》工位灯火到三更",
        truncated=True,
        has_image_hint=False,
        label_row=OcrRow("小齐哥：《加班志》", 0, 0, 10, 10),
        rows=(),
    )
    message = ParsedMessage(
        "bot-test",
        "DustinQ",
        "aaa",
        "in",
        0,
        500,
        quote=quote,
    )
    assert not preview_is_stale("《加班志》工位灯火到三更", [message])
    assert preview_is_stale("新来的消息", [message])
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest -q tests/test_layout.py`
Expected: FAIL（`split_quote_label`/`ParsedQuote` 不存在，`parse_messages` 不接受 `is_muted`，引用块未挂载）。

- [ ] **Step 3: 实现**

`bridge/models.py`：

- 新增 frozen dataclass `ParsedQuote`（字段见 Interfaces）。
- `ParsedMessage` 末尾增加 `bottom: float = 0.0`、`quote: ParsedQuote | None = None`。

`bridge/layout.py`：

- 增加 `from collections.abc import Callable, Sequence` 和 `from dataclasses import replace`；`_SYSTEM_MARKERS` 追加 `"回到引用位置"`、`"跳转到最新消息"`。
- 常量 `QUOTE_TRUNCATION_CHARS = 30`。
- `split_quote_label(text)`：按第一个 `:` 或 `：` 切分；发送者去掉首尾空白后长度须 1–20 且非空，内容可为空；不满足返回 `None`。返回 `(sender, content.strip())`。

```python
_QUOTE_LABEL_RE = re.compile(r"^\s*([^:：\n]{1,20})\s*[:：]\s*(.*)$", re.S)
```

- 折叠判定 `_quote_is_truncated(text)`：`compact = normalize_text(text)`（NFKC 会保留 `…`/`⋯`、去掉空白）；若 `compact` 以 `…`/`...`/`⋯`/`..` 结尾，或以 `.` 结尾且长度 ≥ 10，或 `len(compact) >= QUOTE_TRUNCATION_CHARS`，返回 True。
- `parse_messages(..., is_muted=None)`：
  - `is_sender_candidate(index)` 中，若 `is_muted is not None and is_muted(filtered[index])`，返回 False（灰色引用行不能当发送者标签）。
  - 现有块构建逻辑不变，但保留每块的 `OcrRow` 列表；构建消息时记录 `bottom = last_row.y + last_row.h`。
  - 新建 `_quote_from_block(block, is_muted) -> ParsedQuote | None`：`is_muted` 非空且块内所有行都 `is_muted(row)`，且 `split_quote_label(block[0].text)` 返回非空时，取 `sender, first_content`，后续行文本逐行拼接（`first_content` 非空时在最前），`text = "\n".join(lines)`；返回 `ParsedQuote(sender=sender, text=text, truncated=_quote_is_truncated(text) if text else False, has_image_hint=not text.strip(), label_row=block[0].row, rows=tuple(rows))`。
  - 遍历块：若某块是引用块，则 `messages` 为空时丢弃；否则用 `replace(messages[-1], quote=quote)` 挂到上一条消息（上一条已有 quote 时跳过/覆盖均可，取覆盖前一条即可）；**不**生成独立 `ParsedMessage`。否则按原有逻辑构建消息并追加。
- `preview_is_stale`：构造 `visible` 时除 `normalize_text(message.text)` 外，若 `message.quote` 且 `quote.text.strip()`，追加 `normalize_text(quote.text)`。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest -q tests/test_layout.py`
Expected: PASS。
Run: `./venv/bin/pytest -q`
Expected: PASS（现有测试无回归；此处不提交）。

---

### Task 2: 像素/图像工具与图片查看器窗口选择

**Files:**
- Modify: `bridge/capture.py`
- Modify: `bridge/window.py`
- Test: `tests/test_capture.py`
- Test: `tests/test_window.py`

**Interfaces:**
- Consumes: 现有 `image_size`、`save_debug_capture`、`WindowInfo`、`select_main_window`。
- Produces（`bridge.capture`）：
  - `BBox(x: float, y: float, w: float, h: float)`（frozen dataclass，`center` 属性返回 `(x + w / 2, y + h / 2)`）。
  - `PixelBuffer(width: int, height: int, rgba: bytes)`（frozen dataclass，`pixel(x: int, y: int) -> tuple[int, int, int]`）。
  - `image_pixels(image: Any) -> PixelBuffer`：把 CGImage 绘入 RGBA 位图上下文并复制字节；像素布局与 OCR 坐标一致（行 0 为顶部）。
  - `row_text_luminance(buffer: PixelBuffer, row: OcrRow) -> float | None`：在 row bbox（裁剪到图内）取亮度 `< 240` 的像素，按亮度排序取最暗 10%（至少 1 个）的平均值；无像素返回 None。
  - `is_muted_row(buffer: PixelBuffer, row: OcrRow, threshold: float = MUTED_ROW_LUMINANCE_THRESHOLD) -> bool`：亮度非空且 `> threshold`；`MUTED_ROW_LUMINANCE_THRESHOLD = 100.0`。
  - `find_non_background_bbox(buffer, region: BBox, *, background=(250, 250, 250), tolerance=25, min_width=20, min_height=20, exclude: Sequence[BBox] = ()) -> BBox | None`：区域内排除 `exclude` 后，与背景 RGB 差值绝对值之和 `> tolerance` 的像素包围盒；宽高小于最小值返回 None。
  - `crop_image(image, x, y, w, h) -> Any`（`CGImageCreateWithImageInRect`，左上角原点，实测 crop(0,0) 取左上）。
  - `resize_image(image, max_edge: int) -> Any`（长边超过 `max_edge` 时等比缩小，不放大）。
  - `encode_image_data_url(image, max_edge: int = 1280, quality: float = 0.85) -> str`（`resize_image` 后用 `CGImageDestinationCreateWithData` 以 `public.jpeg` 编码，返回 `data:image/jpeg;base64,...`）。
- Produces（`bridge.window`）：
  - `select_viewer_window(windows, pid: int, main_window_id: int = 0) -> WindowInfo | None`：匹配 owner pid、layer 0、`kCGWindowNumber != main_window_id`、宽高均 ≥ 200、`kCGWindowName` 含「图片」或「视频」；多个时取面积最大。
  - `find_viewer_window(main_window_id: int, bundle_id: str = WECHAT_BUNDLE_ID) -> WindowInfo | None`：按微信 PID 调用 `CGWindowListCopyWindowInfo(kCGWindowListOptionAll, kCGNullWindowID)` 后交给 `select_viewer_window`。

- [ ] **Step 1: 写失败测试**

`tests/test_capture.py` 追加（保留现有测试）：

```python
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
```

`tests/test_window.py` 追加（import 增加 `select_viewer_window`）：

```python
def _win(num, pid, layer, x, y, w, h, title=""):
    return {
        "kCGWindowNumber": num,
        "kCGWindowOwnerPID": pid,
        "kCGWindowLayer": layer,
        "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h},
        "kCGWindowName": title,
    }


def test_select_viewer_window_picks_wechat_image_viewer_other_than_main():
    windows = [
        _win(1, 1, 0, 280, 130, 880, 640),
        _win(2, 1, 0, 307, 45, 825, 757, "图片和视频"),
        _win(3, 1, 0, 0, 0, 300, 300, "通知"),
        _win(4, 2, 0, 0, 0, 900, 900, "图片和视频"),
        _win(5, 1, 0, 0, 0, 900, 900, "图片和视频"),  # largest for same pid
    ]
    assert select_viewer_window(windows, pid=1, main_window_id=1) == WindowInfo(
        5, 0, 0, 900, 900
    )


def test_select_viewer_window_returns_none_without_image_window():
    windows = [
        _win(1, 1, 0, 0, 0, 880, 640),
        _win(3, 1, 0, 0, 0, 300, 300, "通知"),
        _win(4, 1, 0, 0, 0, 600, 600, "图片和视频"),
    ]
    assert select_viewer_window(windows, 1, main_window_id=4) is None
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest -q tests/test_capture.py tests/test_window.py`
Expected: FAIL（新函数/类不存在）。

- [ ] **Step 3: 实现**

`bridge/capture.py`：

- 增加 `from dataclasses import dataclass`、`from collections.abc import Sequence`、`from bridge.models import OcrRow`（无循环依赖）。
- `image_pixels` 使用 `CGBitmapContextCreate(None, w, h, 8, w * 4, CGColorSpaceCreateDeviceRGB(), kCGImageAlphaPremultipliedLast)` + `CGContextDrawImage(ctx, CGRectMake(0, 0, w, h), image)`，再 `bytes(CGBitmapContextGetData(ctx).as_buffer(4 * w * h))`（本机实测该布局行 0 是顶部，与 OCR 坐标一致）。
- `crop_image` 用 `CGImageCreateWithImageInRect(image, CGRectMake(x, y, w, h))`；结果 None 时抛 `CaptureError`。
- `resize_image`：`scale = max_edge / max(w, h)`；`scale >= 1` 返回原图；否则新建目标尺寸 bitmap context，`CGContextDrawImage` 后 `CGBitmapContextCreateImage`。
- `encode_image_data_url`：`NSMutableData.data()` + `CGImageDestinationCreateWithData(buf, "public.jpeg", 1, None)` + `CGImageDestinationAddImage(dest, resized, {kCGImageDestinationLossyCompressionQuality: quality})` + `CGImageDestinationFinalize(dest)`；返回 `f"data:image/jpeg;base64,{base64.b64encode(bytes(buf)).decode('ascii')}"`。
- `find_non_background_bbox` 用 int 裁剪区域与 exclude，逐像素扫描；返回 `BBox(float(min_x), float(min_y), float(max_x - min_x + 1), float(max_y - min_y + 1))`。
- `row_text_luminance` 亮度公式 `0.299*r + 0.587*g + 0.114*b`；过滤 `lum < 240`（背景 250 被排除）。

`bridge/window.py`：

- 新增 `select_viewer_window` 与 `find_viewer_window`；标题从 `window.get("kCGWindowName") or ""` 读取，含 `"图片"` 或 `"视频"` 才合格；WindowInfo 的 `window_id` 取 `kCGWindowNumber`。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest -q tests/test_capture.py tests/test_window.py`
Expected: PASS。
Run: `./venv/bin/pytest -q`
Expected: PASS。

---

### Task 3: 引用解析器——文字引用（跳转原文 + 剪贴板复制 + OCR 回退 + 恢复原位）

**Files:**
- Create: `bridge/quotes.py`
- Test: `tests/test_quotes.py`

**Interfaces:**
- Consumes: Task 1 的 `parse_messages(..., is_muted=...)`、`parse_group_title`、`normalize_text`、`normalize_sender`、`TITLE_HEIGHT_RATIO`、`INPUT_AREA_RATIO`；Task 2 的 `BBox`、`PixelBuffer`、`is_muted_row`；`bridge.window.image_to_screen`。
- Produces（`bridge/quotes.py`）：
  - `ImageQuoteResult(is_image: bool, data_url: str | None = None)`（frozen dataclass）。
  - `QuoteResolverDeps` dataclass 字段：
    ```python
    get_window: Callable[[], WindowInfo | None]
    capture_window: Callable[[WindowInfo], Any]
    capture_screen: Callable[[], tuple[Any, float, float]]
    ocr: Callable[[Any], list[OcrRow]]
    image_size: Callable[[Any], tuple[int, int]]
    image_pixels: Callable[[Any], Any]
    click: Callable[[float, float], None]
    right_click: Callable[[float, float], None]
    press_escape: Callable[[], None]
    activate: Callable[[], None]
    sleep: Callable[[float], None]
    restore_bottom: Callable[[], None]
    is_muted: Callable[[Any, OcrRow], bool]
    # 以下有默认值，Task 4 / Task 6 接线使用
    scroll_chat: Callable[[int], None] = lambda lines: None
    read_clipboard: Callable[[], str] = lambda: ""
    find_viewer_window: Callable[[WindowInfo], WindowInfo | None] = lambda window: None
    encode_image_data_url: Callable[..., str] = lambda image, **kwargs: ""
    crop_image: Callable[[Any, float, float, float, float], Any] = lambda image, x, y, w, h: image
    chat_pane_x_ratio: float = 0.32
    bot_nickname: str = ""
    bot_nickname_aliases: tuple[str, ...] = ()
    logger: logging.Logger | None = None
    ```
  - `class QuoteResolver: def __init__(self, deps: QuoteResolverDeps) -> None`；`def resolve_text(self, sender: str, snippet: str, truncated: bool) -> str`。
  - `find_quote_label_row(rows: Sequence[OcrRow], sender: str, snippet: str, image_width: int, image_height: int, chat_pane_x_ratio: float, is_muted: Callable[[OcrRow], bool], exact_label: bool = False) -> OcrRow | None`。
  - `extract_original_text(messages: Sequence[ParsedMessage], sender: str, snippet: str, bot_nickname: str = "", bot_nickname_aliases: Sequence[str] = ()) -> str | None`。
  - `merge_ocr_text(existing: str, new: str) -> str`。
  - 模块常量：`JUMP_MENU_WAIT_S = 0.7`、`JUMP_WAIT_S = 0.8`、`JUMP_RETURN_WAIT_S = 0.3`、`JUMP_SCROLL_STEP_LINES = 3`、`JUMP_MAX_EXTRA_CAPTURES = 2`。

- [ ] **Step 1: 在 `tests/test_quotes.py` 写失败测试**

```python
import pytest

from bridge.models import OcrRow, ParsedMessage
from bridge.quotes import (
    ImageQuoteResult,
    QuoteResolver,
    QuoteResolverDeps,
    extract_original_text,
    find_quote_label_row,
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
        find_viewer_window=find_viewer_window or (lambda window: None),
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest -q tests/test_quotes.py`
Expected: FAIL（`bridge.quotes` 不存在）。

- [ ] **Step 3: 实现 `bridge/quotes.py`**

核心算法（不写死的细节由测试约束）：

- `normalize_text` 经 NFKC 会把全角 `：` 变成 `:`；发送者匹配用 `normalize_text(sender) + ":"` 作为前缀。
- `_snippet_prefix(snippet)`：`normalize_text(snippet).rstrip("…⋯.").rstrip(".")` 后取前 8 个字符；空返回 `""`。
- `find_quote_label_row(...)`：在聊天区（`x >= image_width * chat_pane_x_ratio`、`y` 在 `TITLE_HEIGHT_RATIO` 与 `INPUT_AREA_RATIO` 之间）里找 `is_muted(row)` 为真、`normalize_text(row.text)` 以 `target_sender + ":"` 开头的行；`exact_label=True` 时要求整行等于该标签（图片引用 `DustinQ：`）；否则要求 `_snippet_prefix(snippet)` 非空且包含在规范化文本里。多个候选取 `y` 最大（最下方最新）的行。
- `find_locate_menu_item(rows)`：规范化文本含 `"定位到原文位置"` 或同时含 `"定位"` 与 `"原文"` 的首行。
- `find_return_button(rows, text)`：规范化文本包含给定文案（`"回到引用位置"` / `"跳转到最新消息"`）。
- `find_copy_menu_item(rows, click_x, click_y, screen_w, screen_h, image_w, image_h)`：规范化文本等于 `"复制"` 或以 `"复制"` 结尾且长度 ≤ 4 的行；按 `屏幕坐标 = 图像坐标 * (screen_w / image_w, screen_h / image_h)` 换算后，过滤与点击点横纵距离均不超过 400 像素的候选，取最近者。
- `find_original_start_row(rows, sender, snippet, width, height, ratio, is_muted, bot_nickname, aliases)`：在聊天区非 muted 行里，找规范化文本与 `normalize_text(snippet)` 共享前缀（行文本是 snippet 前缀，或共享前缀长度 ≥ 2 且为候选中最长）的行；按引用发送者是否为机器人昵称/别名判断期望方向（`out`：行中心 `x > chat_left + 0.55 * chat_width`；`in`：否则）优先同侧；取最佳候选。
- `extract_original_text(messages, sender, snippet, bot_nickname, aliases)`：
  - `prefix = _snippet_prefix(snippet)`，无 prefix 返回 None；期望方向同 `find_original_start_row`（发送者为机器人昵称/别名 → `"out"`，否则找 `"in"` 且 sender 匹配的块，sender 为 `群成员`/空时放宽到任意 in）。
  - 找起始块：`normalize_text(msg.text)` 是 `normalize_text(snippet)` 的前缀，或 `normalize_text(msg.text).startswith(prefix)`，或 `prefix in normalize_text(msg.text)`；取第一个这样的块（保持消息顺序）。
  - 从起始块开始拼接后续块：方向相同（非机器人时 sender 规范化后相同或任一方为未知）、且 `next.y - prev.bottom <= 2.5 * max(prev.h, next.h, 1)`；直到下一个块不满足；拼接文本用 `"\n"` 连接。
  - 无起始块返回 None。
- `merge_ocr_text(existing, new)`：按行拆分去空行，做规范化；找最大 `k` 使 `existing_norm[-k:] == new_norm[:k]`；若找到返回 `"\n".join(existing_lines + new_lines[k:])`；否则两边都无重叠时比较规范化总长度，`new` 更长返回 `new`，否则返回 `existing`。
- `resolve_text` 流程：
  1. `if not truncated: return snippet`；`if not _snippet_prefix(snippet): return snippet`。
  2. `window = deps.get_window()`；None 返回 snippet；`deps.activate()`；取当前窗口截图/OCR/像素，`find_quote_label_row` 找引用块标签行；找不到返回 snippet。
  3. 右键标签行中心（`image_to_screen`）→ `sleep(JUMP_MENU_WAIT_S)` → `capture_screen()`/OCR/`image_size` → `find_locate_menu_item`；找不到返回 snippet（finally 里按 Esc）。
  4. 点击菜单项屏幕中心 → `sleep(JUMP_WAIT_S)` → `jumped = True`。
  5. 剪贴板路径：取主窗口截图/OCR/像素，`find_original_start_row` 找原消息首行；找不到跳过；否则右键其中心 → `sleep(JUMP_MENU_WAIT_S)` → `capture_screen()`/OCR/`image_size` → `find_copy_menu_item` → 找到则点击 → `sleep(0.3)` → `text = deps.read_clipboard()`；若 `text.strip()` 的规范化文本以 `_snippet_prefix(snippet)` 开头，返回 `text.strip()`。**找不到「复制」菜单项时必须先 `deps.press_escape()` + `sleep(0.2)` 关闭右键菜单，再进入 OCR 回退**（`test_resolve_text_falls_back_to_ocr_stitching` 断言 `escapes == 1`）。
  6. OCR 回退：对跳转后截图 `parse_messages(...)`（`is_muted` 由 `deps.is_muted(pixels, row)` 提供；group 用 `parse_group_title` 结果，空串也可）→ `extract_original_text`；得到 `text` 后最多做 `JUMP_MAX_EXTRA_CAPTURES` 次：`deps.scroll_chat(JUMP_SCROLL_STEP_LINES)` → `sleep(JUMP_RETURN_WAIT_S)` → 重新截图/解析/提取 → `merged = merge_ocr_text(text, extra)`；若规范化长度不变则 break，否则 `text = merged`。返回 text（None 返回 snippet）。
  7. `finally`：若菜单已右键打开但未点击菜单项，`press_escape()` + sleep(0.2)；若 `jumped` 为真，调用 `_restore_position(window)`：
     - **截取当前窗口并 OCR 一次**，在同一份 OCR 行里依次查找文案「回到引用位置」「跳转到最新消息」，存在则点击其中心并 sleep(JUMP_RETURN_WAIT_S)（不要为找第二个按钮再截图，测试按固定截图顺序提供图片）；
     - 然后总会调用 `deps.restore_bottom()` 并 `sleep(JUMP_RETURN_WAIT_S)`；都包在 try/except 中，仅记日志。
  8. 整个流程外层 try/except Exception：`logger.exception` 或 warning 后返回 snippet；日志输出 `quote text resolved via jump chars=…` / `quote text jump failed; using snippet`（不打印全文）。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest -q tests/test_quotes.py`
Expected: PASS。
Run: `./venv/bin/pytest -q`
Expected: PASS。

---

### Task 4: 引用解析器——图片引用（缩略图 → 图片和视频窗口 → data URL）

**Files:**
- Modify: `bridge/quotes.py`
- Test: `tests/test_quotes.py`

**Interfaces:**
- Consumes: Task 2 的 `BBox`、`PixelBuffer`、`find_non_background_bbox`；Task 3 的 `QuoteResolver`、`QuoteResolverDeps`、`ImageQuoteResult`、`find_quote_label_row`。
- Produces:
  - `locate_thumbnail(pixels: Any, label_row: OcrRow, image_width: int, image_height: int, rows: Sequence[OcrRow], chat_pane_x_ratio: float) -> BBox | None`。
  - `QuoteResolver.resolve_image(self, sender: str, image: Any, rows: Sequence[OcrRow], label_row: OcrRow | None = None) -> ImageQuoteResult`。
  - 模块常量：`VIEWER_WAIT_S = 1.2`、`ESCAPE_WAIT_S = 0.5`、`IMAGE_MAX_EDGE = 1280`、`IMAGE_JPEG_QUALITY = 0.85`、`THUMBNAIL_MIN_SIZE = 20`。

- [ ] **Step 1: 在 `tests/test_quotes.py` 追加失败测试**

```python
from bridge.capture import BBox, PixelBuffer
from bridge.quotes import locate_thumbnail


def _pixel_buffer(width, height, fill=(250, 250, 250)):
    return PixelBuffer(width, height, bytes((*fill, 255)) * (width * height))


def _paint(buffer, box, color):
    data = bytearray(buffer.rgba)
    for y in range(int(box.y), int(box.y + box.h)):
        for x in range(int(box.x), int(box.x + box.w)):
            i = (y * buffer.width + x) * 4
            data[i : i + 3] = bytes(color)
    return PixelBuffer(buffer.width, buffer.height, bytes(data))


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
        [viewer_image],
        [],
        image_pixels=lambda image: image.pixels,
        find_viewer_window=lambda window: viewer_window,
        encode_image_data_url=lambda image, **kwargs: "data:image/jpeg;base64,VIEWER",
        crop_image=lambda image, x, y, w, h: crops.append((x, y, w, h)) or image,
    )
    result = resolver.resolve_image(
        "DustinQ", main_image, main_image.rows, label_row=label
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
    resolver, rec = make_deps([], [], image_pixels=lambda image: image.pixels)
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows, label_row=label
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
        [], [], image_pixels=lambda image: image.pixels,
        find_viewer_window=lambda window: None,
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows, label_row=label
    ) == ImageQuoteResult(True, None)
    assert len(rec.clicks) == 1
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

    def failing_capture(window):
        raise RuntimeError("viewer capture failed")

    resolver, rec = make_deps(
        [], [], image_pixels=lambda image: image.pixels,
        find_viewer_window=lambda window: viewer_window,
        capture_window=failing_capture,
    )
    assert resolver.resolve_image(
        "DustinQ", main_image, main_image.rows, label_row=label
    ) == ImageQuoteResult(True, None)
    assert rec.escapes == 1
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest -q tests/test_quotes.py`
Expected: FAIL（`locate_thumbnail`/`resolve_image` 不存在）。

- [ ] **Step 3: 实现**

- `locate_thumbnail(pixels, label_row, image_width, image_height, rows, chat_pane_x_ratio)`：
  - `chat_left = image_width * chat_pane_x_ratio`；搜索区域 `BBox(label_row.x + label_row.w + 2, label_row.y - 0.5 * label_row.h, max(0, image_width - (label_row.x + label_row.w + 2)), 4.0 * label_row.h)`（用 float 裁剪到图内）。
  - `exclude = [BBox(r.x, r.y, r.w, r.h) for r in rows]`（排除全部 OCR 文字行，防止把引用文字/标签文字当缩略图）。
  - 调用 `find_non_background_bbox(pixels, region, background=(250, 250, 250), tolerance=25, min_width=THUMBNAIL_MIN_SIZE, min_height=THUMBNAIL_MIN_SIZE, exclude=exclude)`；结果宽高比不在 0.2–5 之间则返回 None。
- `resolve_image`：
  1. 外层 `is_image = False`、`clicked = False`，`try ... except Exception` 记日志返回 `ImageQuoteResult(is_image, None)`，`finally` 中若 `clicked` 则 `press_escape()` + `deps.sleep(ESCAPE_WAIT_S)`（包 try/except 防止二次异常）。
  2. `image_width, image_height = deps.image_size(image)`；`pixels = deps.image_pixels(image)`；若 `label_row is None`，用 `find_quote_label_row(rows, sender, "", width, height, ratio, lambda row: deps.is_muted(pixels, row), exact_label=True)` 查找；找不到返回 `ImageQuoteResult(False, None)`。
  3. `thumb = locate_thumbnail(...)`；None 返回 `ImageQuoteResult(False, None)`；否则 `is_image = True`。
  4. `window = deps.get_window()`；None 返回 `ImageQuoteResult(True, None)`；`deps.activate()`；`deps.sleep(0.2)`；点击 `image_to_screen(window, thumb.x + thumb.w / 2, thumb.y + thumb.h / 2, image_width, image_height)`，`clicked = True`；`deps.sleep(VIEWER_WAIT_S)`。
  5. `viewer = deps.find_viewer_window(window)`；None 直接 `return ImageQuoteResult(True, None)`（finally 会按 Esc）。
  6. `viewer_image = deps.capture_window(viewer)`；None 返回 `ImageQuoteResult(True, None)`。
  7. `v_pixels = deps.image_pixels(viewer_image)`；`vw, vh = deps.image_size(viewer_image)`；`region = BBox(0, vh * 0.12, vw, vh * 0.88)`；`content = find_non_background_bbox(v_pixels, region, background=(255, 255, 255), tolerance=18, min_width=40, min_height=40)`；`cropped = deps.crop_image(viewer_image, content.x, content.y, content.w, content.h)` if content else `viewer_image`。
  8. `data_url = deps.encode_image_data_url(cropped, max_edge=IMAGE_MAX_EDGE, quality=IMAGE_JPEG_QUALITY)`；返回 `ImageQuoteResult(True, data_url or None)`。**不要**在异常时把 `is_image` 变回 False（缩略图已找到即视为图片引用，只是读取失败）。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest -q tests/test_quotes.py`
Expected: PASS。
Run: `./venv/bin/pytest -q`
Expected: PASS。

---

### Task 5: 多模态对话接入（`QuotedMessage` 与 `ChatService`）

**Files:**
- Modify: `transport/base.py`
- Modify: `core/chat.py`
- Test: `tests/test_chat.py`
- Test: `tests/test_deepseek.py`

**Interfaces:**
- Consumes: 现有 `ChatService`、`GroupMemory`、`DeepSeekError`、`DeepSeekClient.reply(messages)`。
- Produces:
  - `transport.base.QuotedMessage(sender: str, text: str = "", image_data_url: str | None = None, kind: Literal["text", "image", "unknown"] = "text")`（frozen dataclass）。
  - `core.chat.format_user_text(text: str, quote: QuotedMessage | None) -> str`：
    - `quote is None` → `text`；
    - `kind == "text"` 且 `quote.text` → `[引用 {sender} 的消息：{quote.text}]`（`text` 非空时加 `\n{text}`）；
    - `kind == "image"` 且 `image_data_url` → `[引用 {sender} 的图片]`（`text` 非空加 `\n{text}`）；
    - `kind == "image"` 且无图 → `[引用 {sender} 的图片（读取失败）]`（加 `\n{text}`）；
    - 其他 → `[引用 {sender} 的消息]`（加 `\n{text}`）。
  - `ChatService.handle_group_message(self, group: str, sender: str, text: str, quote: QuotedMessage | None = None) -> ChatResult`。

- [ ] **Step 1: 写失败测试**

`tests/test_chat.py` 追加（顶部 `from transport.base import QuotedMessage`）：

```python
def test_chat_quoted_text_included_in_memory_and_request():
    fake = FakeDeepSeek("好诗")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    result = svc.handle_group_message(
        "g1",
        "Alice",
        "什么意思",
        quote=QuotedMessage(sender="小齐哥", text="原文内容", kind="text"),
    )
    assert result.reply == "好诗"
    expected = "[Alice] [引用 小齐哥 的消息：原文内容]\n什么意思"
    assert fake.last_messages[1]["content"] == expected
    assert mem.get_messages("g1")[0]["content"] == expected


def test_chat_quoted_image_attaches_multimodal_only_current_turn():
    fake = FakeDeepSeek("是道奇挑战者")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    quote = QuotedMessage(
        sender="DustinQ",
        image_data_url="data:image/jpeg;base64,AAA",
        kind="image",
    )
    svc.handle_group_message("g1", "Alice", "这是什么车", quote=quote)
    assert fake.last_messages[1]["content"] == [
        {
            "type": "text",
            "text": "[Alice] [引用 DustinQ 的图片]\n这是什么车",
        },
        {
            "type": "image_url",
            "image_url": {"url": "data:image/jpeg;base64,AAA"},
        },
    ]
    assert mem.get_messages("g1")[0]["content"] == (
        "[Alice] [引用 DustinQ 的图片]\n这是什么车"
    )
    svc.handle_group_message("g1", "Alice", "继续")
    assert fake.last_messages[1]["content"] == (
        "[Alice] [引用 DustinQ 的图片]\n这是什么车"
    )
    assert fake.last_messages[-1]["content"] == "[Alice] 继续"


def test_chat_quote_markers_for_failed_image_and_unknown():
    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    svc.handle_group_message(
        "g1", "Alice", "看看",
        quote=QuotedMessage(sender="Bob", kind="image", image_data_url=None),
    )
    assert fake.last_messages[1]["content"] == (
        "[Alice] [引用 Bob 的图片（读取失败）]\n看看"
    )
    svc.handle_group_message(
        "g1", "Alice", "看看",
        quote=QuotedMessage(sender="Bob", kind="unknown"),
    )
    assert fake.last_messages[-1]["content"] == (
        "[Alice] [引用 Bob 的消息]\n看看"
    )


def test_chat_empty_question_with_quote():
    fake = FakeDeepSeek("ok")
    mem = GroupMemory(2, 30)
    svc = ChatService(fake, mem, "sys")
    svc.handle_group_message(
        "g1", "Alice", "",
        quote=QuotedMessage(sender="小齐哥", text="原文", kind="text"),
    )
    assert fake.last_messages[1]["content"] == (
        "[Alice] [引用 小齐哥 的消息：原文]"
    )


def test_chat_multimodal_failure_returns_notice_without_retry():
    fake = FailingDeepSeek()
    svc = ChatService(fake, GroupMemory(2, 30), "sys", error_notice_in_group=True)
    quote = QuotedMessage(
        sender="DustinQ",
        image_data_url="data:image/jpeg;base64,AAA",
        kind="image",
    )
    result = svc.handle_group_message("g1", "Alice", "看图", quote=quote)
    assert result.reply == "小齐哥暂时走神了，稍后再聊"
    assert result.error is not None
```

`tests/test_deepseek.py` 追加：

```python
def test_multimodal_content_list_is_passed_through():
    factory = FakeFactory([FakeResponse("好的")])
    client = DeepSeekClient(
        "sk-x",
        "deepseek-chat",
        "https://api.deepseek.com",
        client_factory=factory,
        sleep=SleepRecorder(),
    )
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "看图"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,AAA"},
                },
            ],
        }
    ]
    assert client.reply(messages) == "好的"
    assert factory.client.chat.completions.calls[0]["messages"] == messages
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest -q tests/test_chat.py tests/test_deepseek.py`
Expected: FAIL（`QuotedMessage` 不存在，`handle_group_message` 不接受 `quote`）。

- [ ] **Step 3: 实现**

- `transport/base.py`：增加 `Literal` 导入和 frozen dataclass `QuotedMessage`（字段见 Interfaces）；`Message` 增加 `quote: QuotedMessage | None = None`（本任务先加在同一 dataclass 也可，Task 6 使用）。
- `core/chat.py`：
  - 增加 `format_user_text`。
  - `handle_group_message` 增加 `quote=None`：`display_text = format_user_text(text, quote)`；`self._memory.append_user(group, sender, display_text)`；构建 system 和 `messages = [{"role": "system", "content": system}] + self._memory.get_messages(group)`；若 `quote is not None and quote.image_data_url`，把 `messages[-1]` 替换为多模态 user content（文本为 `messages[-1]["content"]`，即带 `[sender] ` 前缀的 display_text；第二段 `image_url`）。注意 `get_messages` 返回副本，替换列表中的 dict 不影响 memory。
  - 其余调用/异常处理不变。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest -q tests/test_chat.py tests/test_deepseek.py`
Expected: PASS。
Run: `./venv/bin/pytest -q`
Expected: PASS。

---

### Task 6: Transport / Runtime / Monitor / app 接线与引用流程

**Files:**
- Modify: `transport/base.py`（`Message.quote` 若 Task 5 未加）
- Modify: `transport/visual.py`
- Modify: `core/runtime.py`
- Modify: `bridge/monitor.py`
- Modify: `app.py`
- Test: `tests/test_monitor.py`
- Test: `tests/test_runtime.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: Task 1 的 `parse_messages(is_muted=...)` / `ParsedQuote` / `preview_is_stale`；Task 3/4 的 `QuoteResolver.resolve_text`、`resolve_image`、`ImageQuoteResult`；Task 5 的 `QuotedMessage`、`ChatService.handle_group_message(..., quote=...)`；Task 2 的 `image_pixels`、`is_muted_row`、`find_viewer_window`。
- Produces:
  - `VisualTransport.__init__(..., quote_resolver: Any | None = None, quote_row_checker: Callable[[Any], Callable[[OcrRow], bool]] | None = None)`；属性 `self._quote_resolver`、`self._quote_row_checker`。
  - `VisualTransport.poll()`：对 `message.direction == "in"` 且 `is_at_me` 且 `message.quote is not None` 的观察消息，用解析器构造 `Message.quote`；非 @ 引用消息不调用解析器；`is_muted = self._quote_row_checker(image)` 传给 `parse_messages`；当前帧存在 @ 机器人的 incoming 消息时跳过 stale 的 baseline/延迟刷新分支。
  - `MonitorDeps` 增加 `quote_resolver: Any = None`、`quote_row_checker: Callable[[Any], Callable[[OcrRow], bool]] | None = None` 并传给 `VisualTransport`。
  - `core/runtime.py`：`_ingest` 允许剥离 @ 后为空但 `message.quote is not None`；`tick` 对带 quote 的消息调用 `self._chat.handle_group_message(group, sender, cleaned, quote=message.quote)`（无 quote 时保持三参数调用）；日志补充引用字段但不打印全文/data URL。
  - `app.py`：新增 `read_clipboard_text() -> str`、`scroll_chat_lines(lines: int, window=None) -> None`（正数向下滚，delta `-lines`；`scroll_chat_to_bottom` 两次调用它各 50 行）、`build_quote_row_checker(image) -> Callable[[OcrRow], bool]`；`build_monitor` 构造 `QuoteResolver(QuoteResolverDeps(...))` 并传入 `MonitorDeps`；聊天用 `DeepSeekClient` 的 `timeout_s` 改为 `45.0`。

- [ ] **Step 1: 写失败测试**

`tests/test_runtime.py`：把 `FakeChat` 改为：

```python
class FakeChat:
    def __init__(self, reply="你好呀"):
        self.reply = reply
        self.calls = []
        self.quotes = []

    def handle_group_message(self, group, sender, text, quote=None):
        self.calls.append((group, sender, text))
        self.quotes.append(quote)
        return ChatResult(reply=self.reply)
```

追加（顶部 import 增加 `QuotedMessage`）：

```python
def test_runtime_forwards_quote_to_chat():
    quote = QuotedMessage(sender="小齐哥", text="原文", kind="text")
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥 问个问题",
        is_at_me=True,
        msg_ref="ref-1",
        quote=quote,
    )
    runtime, transport, chat = make_runtime([[message]])
    runtime.tick()
    assert chat.calls == [("bot-test", "DustinQ", "问个问题")]
    assert chat.quotes == [quote]


def test_runtime_quote_only_mention_is_not_ignored():
    quote = QuotedMessage(
        sender="DustinQ",
        image_data_url="data:image/jpeg;base64,AAA",
        kind="image",
    )
    message = Message(
        group="bot-test",
        sender="DustinQ",
        text="@小齐哥",
        is_at_me=True,
        msg_ref="ref-1",
        quote=quote,
    )
    runtime, transport, chat = make_runtime([[message]])
    runtime.tick()
    assert chat.calls == [("bot-test", "DustinQ", "")]
    assert chat.quotes == [quote]
    assert transport.sent_quotes == [("bot-test", "ref-1", "你好呀")]
```

`tests/test_monitor.py`：更新 `FakeChat` 同样支持 `quote=None` 并记录 `self.quotes`；`make_monitor` 增加参数 `quote_resolver=None, quote_row_checker=None` 并传给 `MonitorDeps`。追加辅助与用例：

```python
from bridge.quotes import ImageQuoteResult
from transport.base import QuotedMessage


class FakeResolver:
    def __init__(self, text=None, image_result=None, fail=False):
        self.text = text
        self.image_result = image_result
        self.fail = fail
        self.text_calls = []
        self.image_calls = []

    def resolve_text(self, sender, snippet, truncated):
        self.text_calls.append((sender, snippet, truncated))
        if self.fail:
            raise RuntimeError("resolver down")
        return self.text if self.text is not None else snippet

    def resolve_image(self, sender, image, rows, label_row=None):
        self.image_calls.append((sender, label_row))
        if self.fail:
            raise RuntimeError("resolver down")
        return self.image_result or ImageQuoteResult(False, None)


def muted_checker(*rows):
    targets = set(rows)
    return lambda image: (lambda row: row in targets)


def test_quote_text_attaches_to_at_message_without_ui_for_short_quote():
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    collector = FakeCollector()
    resolver = FakeResolver()
    mon, _, chat, sender = make_monitor(
        [
            frame(),
            frame(message_rows("@小齐哥 问个问题", 500), [quote_row]),
        ],
        collector=collector,
        quote_resolver=resolver,
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "问个问题")]
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="就这个群 别的没有", kind="text")
    ]
    assert resolver.text_calls == []
    assert resolver.image_calls == []
    assert collector.appends == [("bot-test", "DustinQ", "@小齐哥 问个问题")]
    assert sender.sent == ["你好呀"]


def test_truncated_quote_uses_resolver_text():
    q1 = OcrRow("小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 758, 560, 565, 34)
    q2 = OcrRow("名。群里点赞抢头名，方案改了七遍整，只因领导.", 762, 595, 573, 31)
    resolver = FakeResolver(text="完整原文")
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 问个问题", 500), [q1, q2])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    snippet = "《加班志》工位灯火到三更，谁把青春换虚\n名。群里点赞抢头名，方案改了七遍整，只因领导."
    assert resolver.text_calls == [("小齐哥", snippet, True)]
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text="完整原文", kind="text")
    ]


def test_image_quote_uses_resolver_image_result():
    label = OcrRow("DustinQ：", 762, 570, 103, 27)
    resolver = FakeResolver(
        image_result=ImageQuoteResult(True, "data:image/jpeg;base64,AAA")
    )
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 这是什么车", 500), [label])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(label),
    )
    mon.tick()
    mon.tick()
    assert resolver.image_calls[0][0] == "DustinQ"
    assert chat.quotes == [
        QuotedMessage(
            sender="DustinQ",
            image_data_url="data:image/jpeg;base64,AAA",
            kind="image",
        )
    ]


def test_image_quote_failure_maps_to_failed_image_or_unknown():
    label = OcrRow("DustinQ：", 762, 570, 103, 27)
    for result, expected_kind in (
        (ImageQuoteResult(True, None), "image"),
        (ImageQuoteResult(False, None), "unknown"),
    ):
        resolver = FakeResolver(image_result=result)
        mon, _, chat, _ = make_monitor(
            [frame(), frame(message_rows("@小齐哥 这是什么车", 500), [label])],
            quote_resolver=resolver,
            quote_row_checker=muted_checker(label),
        )
        mon.tick()
        mon.tick()
        assert chat.quotes == [
            QuotedMessage(sender="DustinQ", kind=expected_kind)
        ]


def test_non_at_quote_message_does_not_call_resolver():
    q1 = OcrRow("小齐哥：《加班志》工位灯火到三更，谁把青春换虚", 758, 560, 565, 34)
    q2 = OcrRow("名。群里点赞抢头名，方案改了七遍整，只因领导.", 762, 595, 573, 31)
    resolver = FakeResolver(text="完整原文")
    collector = FakeCollector()
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("普通消息", 500), [q1, q2])],
        collector=collector,
        quote_resolver=resolver,
        quote_row_checker=muted_checker(q1, q2),
    )
    mon.tick()
    mon.tick()
    assert resolver.text_calls == []
    assert resolver.image_calls == []
    assert chat.calls == []
    assert sender.sent == []
    assert collector.appends == [("bot-test", "DustinQ", "普通消息")]


def test_quote_only_mention_is_answered():
    label = OcrRow("DustinQ：", 762, 570, 103, 27)
    resolver = FakeResolver(
        image_result=ImageQuoteResult(True, "data:image/jpeg;base64,AAA")
    )
    mon, _, chat, sender = make_monitor(
        [frame(), frame(message_rows("@小齐哥", 500), [label])],
        quote_resolver=resolver,
        quote_row_checker=muted_checker(label),
    )
    mon.tick()
    mon.tick()
    assert chat.calls == [("bot-test", "DustinQ", "")]
    assert chat.quotes[0].kind == "image"
    assert sender.sent == ["你好呀"]


def test_stale_refresh_skipped_when_frame_has_at_mention_with_quote():
    refreshes = []
    quote_row = OcrRow("小齐哥：就这个群 别的没有", 762, 570, 240, 27)
    sidebar_ok = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：hello", 235, 178, 300, 31),
    ]
    sidebar_stale = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：别的", 235, 178, 300, 31),
    ]
    first = FakeImage([TITLE, *sidebar_ok, *message_rows("hello", 300)])
    second = FakeImage(
        [
            TITLE,
            *sidebar_stale,
            *message_rows("hello", 300),
            *message_rows("@小齐哥 问个问题", 500),
            quote_row,
        ]
    )
    mon, _, chat, _ = make_monitor(
        [first, second],
        refresh_chat=lambda: refreshes.append(1),
        quote_resolver=FakeResolver(),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert refreshes == []
    assert chat.calls == [("bot-test", "DustinQ", "问个问题")]
    assert chat.quotes[0].text == "就这个群 别的没有"


def test_resolver_exception_falls_back_to_snippet():
    quote_text = "《加班志》工位灯火到三更，谁把青春换虚…"
    quote_row = OcrRow("小齐哥：" + quote_text, 762, 570, 400, 34)
    mon, _, chat, _ = make_monitor(
        [frame(), frame(message_rows("@小齐哥 问个问题", 500), [quote_row])],
        quote_resolver=FakeResolver(fail=True),
        quote_row_checker=muted_checker(quote_row),
    )
    mon.tick()
    mon.tick()
    assert chat.quotes == [
        QuotedMessage(sender="小齐哥", text=quote_text, kind="text")
    ]
```

`tests/test_app.py` 追加（import 在函数内进行，沿用现有风格）：

```python
def test_build_monitor_wires_quote_resolver_and_row_checker(tmp_path, monkeypatch):
    import app as app_module

    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert isinstance(monitor._transport._quote_resolver, app_module.QuoteResolver)
    assert monitor._transport._quote_row_checker is app_module.build_quote_row_checker
```

- [ ] **Step 2: 运行测试确认失败**

Run: `./venv/bin/pytest -q tests/test_runtime.py tests/test_monitor.py tests/test_app.py`
Expected: FAIL（`MonitorDeps` 无新字段、`VisualTransport` 不解析引用、`Message.quote` 未处理、app 未接线）。

- [ ] **Step 3: 实现**

- `transport/visual.py`：
  - 构造函数增加 `quote_resolver=None, quote_row_checker=None` 并保存。
  - `poll()`：`is_muted = self._quote_row_checker(image) if self._quote_row_checker is not None else None`；调用 `parse_messages(..., is_muted=is_muted)`。
  - stale 分支条件改为：`if self._refresh_chat is not None and not _has_actionable_mention(messages, config):`，其中 `_has_actionable_mention` 判断存在 `direction == "in"` 且 `mentions_bot(m.text, config.bot_nickname, config.bot_nickname_aliases)` 的消息。其余 stale 逻辑保持。
  - observe 循环：`is_at_me = mentions_bot(...)`；`quote = self._resolve_quote(message.quote, image, rows) if (is_at_me and message.quote is not None) else None`；构造 `Message(..., quote=quote)`。
  - `_resolve_quote(self, parsed_quote, image, rows)`（try/except 捕获所有异常返回降级结果）：
    - `sender = parsed_quote.sender`
    - 若 `parsed_quote.has_image_hint`：`resolver = self._quote_resolver`；若 None → `QuotedMessage(sender=sender, kind="unknown")`；否则 `result = resolver.resolve_image(sender, image, rows, label_row=parsed_quote.label_row)`；`result.is_image` 为真 → `QuotedMessage(sender=sender, image_data_url=result.data_url, kind="image")`；否则若 `parsed_quote.text` 为空 → `QuotedMessage(sender=sender, kind="unknown")`，否则落到文本分支。
    - 若 `parsed_quote.text`：`text = parsed_quote.text`；若 `parsed_quote.truncated` 且 resolver 存在：try `text = resolver.resolve_text(sender, text, True)` except → 保留原 `text`；返回 `QuotedMessage(sender=sender, text=text, kind="text")`。
    - 否则 `QuotedMessage(sender=sender, kind="unknown")`。
    - 记录 info 日志 `quote resolved kind=%s sender=%s chars=%d image=%s`（不打印正文/data URL）。
- `core/runtime.py`：
  - `_ingest`：`if not normalize_text(cleaned) and message.quote is None: continue`；日志中对带 quote 的消息额外 `self._logger.info("message quote kind=%s sender=%s chars=%d image=%s", ...)`。
  - `tick`：有 `message.quote` 时 `self._chat.handle_group_message(message.group, message.sender, pending.text, quote=message.quote)`；否则保持三参数调用（不破坏现有 fakes）。`chat` 日志补充 `quote=%s`（kind 或 none）。
  - collector 仍只 append `message.text`。
- `bridge/monitor.py`：`MonitorDeps` 增加两个字段（默认 None）；构造 `VisualTransport` 传入。
- `app.py`：
  - `read_clipboard_text()`：`NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString)`，None 转 `""`。
  - `scroll_chat_lines(lines: int, window=None)`：复用现有 `scroll_chat_to_bottom` 里的鼠标定位/滚动/恢复光标逻辑，但只发一次 delta `-int(lines)` 的滚动事件；`scroll_chat_to_bottom(window=None)` 改为调用 `scroll_chat_lines(50, window)` 两次（每次之间 `time.sleep(0.08)`）。
  - `build_quote_row_checker(image)`：`pixels = image_pixels(image); return lambda row: is_muted_row(pixels, row)`。
  - 在 `build_monitor` 构造 `QuoteResolver(QuoteResolverDeps(...))`：
    - `get_window=find_wechat_window`
    - `capture_window=lambda window: capture_window_image(window.window_id)`
    - `capture_screen=capture_full_screen`
    - `ocr=recognize`、`image_size=image_size`
    - `image_pixels=image_pixels`
    - `click=click_at`、`right_click=right_click_at`、`press_escape=press_escape`、`activate=activate_wechat`
    - `sleep=time.sleep`、`restore_bottom=scroll_chat_to_bottom`、`scroll_chat=scroll_chat_lines`
    - `read_clipboard=read_clipboard_text`
    - `find_viewer_window=lambda window: find_viewer_window(window.window_id)`（`bridge.window.find_viewer_window`）
    - `encode_image_data_url=encode_image_data_url`、`crop_image=crop_image`
    - `is_muted=is_muted_row`
    - `chat_pane_x_ratio=config.chat_pane_x_ratio`
    - `bot_nickname=config.bot_nickname`、`bot_nickname_aliases=config.bot_nickname_aliases`
    - `logger=logger`
  - `MonitorDeps(..., quote_resolver=quote_resolver, quote_row_checker=build_quote_row_checker)`。
  - 聊天用 `DeepSeekClient` 的 `timeout_s` 改为 `45.0`（学习客户端保持 20.0）。

- [ ] **Step 4: 运行测试确认通过**

Run: `./venv/bin/pytest -q tests/test_runtime.py tests/test_monitor.py tests/test_app.py`
Expected: PASS。
Run: `./venv/bin/pytest -q`
Expected: PASS（全部测试；若计数变化，以 0 failed 为准）。

---

### Task 7: 部署 guest、实机验证与进度文档

**Files:**
- Modify: `docs/wxbot-progress.md`
- 运行环境（不入库）：guest `/Volumes/work/repo/wxbot` 与 `runtime/`

**Interfaces:**
- Consumes: Task 1–6 全部改动；guest SSH `admin@192.168.64.2`（key `~/.ssh/wxbot_vm_ed25519`）；guest LaunchAgent `com.wxbot`；`deploy/heartbeat.py`。
- Produces: guest 上运行的 bot 启用引用读取和图片引用识图；进度文档记录验证结果。

- [ ] **Step 1: 宿主全量测试**

Run: `./venv/bin/pytest -q`
Expected: PASS（0 failed；记录 passed/skipped 数量）。

- [ ] **Step 2: 同步改动到 guest 并确认测试**

用 `scp -i /Users/dustinqi/.ssh/wxbot_vm_ed25519`（目标 `admin@192.168.64.2:/Volumes/work/repo/wxbot/...`）同步：
`bridge/models.py`、`bridge/layout.py`、`bridge/capture.py`、`bridge/window.py`、`bridge/quotes.py`、`transport/base.py`、`transport/visual.py`、`core/chat.py`、`core/runtime.py`、`bridge/monitor.py`、`app.py`、`tests/test_layout.py`、`tests/test_capture.py`、`tests/test_window.py`、`tests/test_quotes.py`、`tests/test_chat.py`、`tests/test_deepseek.py`、`tests/test_runtime.py`、`tests/test_monitor.py`、`tests/test_app.py`。
在 guest 运行 `./venv/bin/pytest -q`，Expected: PASS。

- [ ] **Step 3: 重启 guest bot**

在 guest：

```bash
launchctl bootout gui/501/com.wxbot
launchctl bootstrap gui/501 /Users/admin/Library/LaunchAgents/com.wxbot.plist
```

等待 `logs/bot.log` 出现 `wxbot starting`；运行 `./venv/bin/python tools/guest_health.py` 或宿主 `./venv/bin/python deploy/heartbeat.py`，Expected `ok=true`、`group=bot-test`。确认 WeChat 主窗口停在 `bot-test` 底部。

- [ ] **Step 4: 实机验证（bot-test，由用户或脚本在群里发消息）**

1. **短文字引用 + @**：引用一条短消息并 `@小齐哥 问个问题`。Expected：`logs/bot.log` 出现 `quote resolved kind=text`（无 jump 日志），回复内容能引用被引用文字；无重复回复。
2. **长文字引用（《加班志》）+ @**：引用长消息并 `@小齐哥 ...`。Expected：日志出现 `quote text resolved via jump`（或 `quote resolved kind=text chars=…` 且长度接近原文），回复基于完整原文；聊天最终回到原位置（截图/OCR 不含「回到引用位置」「跳转到最新消息」残留，预热画面不回退）；没有重复回复历史 @，没有 `chat pane stale` 循环。
3. **图片引用 + @**：引用车图并 `@小齐哥 这是什么车`。Expected：日志出现 `quote image captured bytes=…`、`quote resolved kind=image ... image=True`；回复能描述/辨认图片内容；「图片和视频」窗口被 Esc 关闭，聊天画面未被滚动；`runtime/quota` 等正常。
4. **仅引用无 @**：发一条引用消息但不 @。Expected：bot 不回复、日志无 quote resolution/点击；collector 只出现提问文字，没有 `DustinQ：` 之类的引用块噪声。
5. **失败降级**（可选）：引用一条已不可定位/撤回的消息 + @。Expected：日志 warning，回复仍正常发出，聊天恢复原位。

- [ ] **Step 5: 更新 `docs/wxbot-progress.md` 并汇报**

在进度文档顶部新增：引用读取与图片引用识图上线的改动清单、测试数量、部署时间/PID、四条实机验证结果与任何已知限制（如超长原文剪贴板不可用时的 OCR 回退精度、图片窗口位置依赖固定主题）。检查 `logs/bot.log` 无异常堆栈，`deploy/heartbeat.py` 保持 ok。请用户继续在 `bot-test` 观察后按原计划切家庭群。
