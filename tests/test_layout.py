from bridge.layout import (
    find_sidebar_chat_row,
    group_allowed,
    has_mention_content,
    mentions_bot,
    normalize_group_name,
    normalize_sender,
    parse_group_title,
    parse_messages,
    preview_is_stale,
    sidebar_preview,
    strip_bot_mentions,
)
from bridge.models import OcrRow, ParsedMessage

ROWS = [
    OcrRow("bot-test （2）", 697, 92, 163, 33),
    OcrRow("DustinQ", 807, 165, 91, 26),
    OcrRow("1", 832, 226, 14, 22),
    OcrRow("14:58", 1207, 328, 74, 28),
    OcrRow("你修改群名为“bot-test”", 1111, 399, 265, 31),
    OcrRow("DustinQ", 807, 472, 94, 25),
    OcrRow("@dq抱特测试一下", 832, 529, 240, 33),
    OcrRow("DustinQ", 807, 713, 94, 23),
    OcrRow("hello", 830, 774, 66, 25),
    OcrRow("DustinQ", 808, 871, 91, 25),
    OcrRow("能收到吗", 832, 926, 113, 33),
    OcrRow("spike 测试回复", 1420, 960, 180, 34),
    OcrRow("发送", 1676, 1251, 83, 28),
]


def test_fixture_reconstructs_messages():
    msgs = parse_messages(ROWS, 1896, 1416, "bot-test", 0.34)
    assert [(m.sender, m.text, m.direction) for m in msgs] == [
        ("DustinQ", "1", "in"),
        ("DustinQ", "@dq抱特测试一下", "in"),
        ("DustinQ", "hello", "in"),
        ("DustinQ", "能收到吗", "in"),
        ("", "spike 测试回复", "out"),
    ]


def test_mentions_bot_normalizes_whitespace():
    assert mentions_bot("@dq抱特测试一下", "dq抱特")
    assert mentions_bot("＠dq抱特 测试", "dq抱特")
    assert not mentions_bot("dq抱特测试", "dq抱特")


def test_mentions_bot_supports_aliases():
    assert mentions_bot("@机器人 你好", "dq抱特", ["机器人"])


def test_group_allowed_is_exact():
    assert group_allowed("bot-test (2)", ["bot-test"])
    assert not group_allowed("bot-test2", ["bot-test"])
    assert group_allowed("家庭群（2）", ["家庭群"])
    assert not group_allowed("家庭群2", ["家庭群"])


def test_parse_group_title_strips_member_count():
    assert parse_group_title(ROWS, 1896, 1416, 0.34) == "bot-test"


def test_parse_group_title_prefers_left_title_over_right_icons():
    rows = [
        OcrRow("目、6…", 1504, 38, 209, 34),
        OcrRow("bot-test （2）", 631, 42, 161, 30),
    ]
    assert parse_group_title(rows, 1760, 1280, 0.34) == "bot-test"


def test_sender_row_overlapping_title_boundary_is_kept():
    rows = [
        OcrRow("bot-test （2）", 631, 42, 161, 30),
        OcrRow("DustinQ", 739, 108, 92, 27),
        OcrRow("@dq抱特测试一下", 764, 166, 240, 36),
    ]
    msgs = parse_messages(rows, 1760, 1280, "bot-test", 0.34)
    assert len(msgs) == 1
    assert msgs[0].sender == "DustinQ"
    assert msgs[0].text == "@dq抱特测试一下"


def test_multiline_outgoing_bubble_is_classified_out():
    rows = [
        OcrRow("bot-test （2）", 697, 92, 163, 33),
        OcrRow("@dq抱特 你看这样行吗", 1100, 500, 600, 30),
        OcrRow("行吗", 1100, 535, 120, 30),
    ]
    msgs = parse_messages(rows, 1760, 1280, "bot-test", 0.34)
    assert len(msgs) == 1
    assert msgs[0].direction == "out"
    assert msgs[0].text == "@dq抱特 你看这样行吗\n行吗"


def test_wide_incoming_bubble_stays_in():
    rows = [
        OcrRow("bot-test （2）", 697, 92, 163, 33),
        OcrRow("DustinQ", 739, 440, 92, 27),
        OcrRow("@dq抱特 这个很长的问题", 762, 500, 900, 30),
        OcrRow("继续一行", 762, 535, 120, 30),
    ]
    msgs = parse_messages(rows, 1760, 1280, "bot-test", 0.34)
    assert len(msgs) == 1
    assert msgs[0].direction == "in"
    assert msgs[0].sender == "DustinQ"


def test_message_near_input_is_kept():
    rows = [
        OcrRow("bot-test （2）", 631, 42, 161, 30),
        OcrRow("DustinQ", 739, 880, 92, 27),
        OcrRow("@dq抱特 底部消息", 762, 940, 400, 30),
    ]
    msgs = parse_messages(rows, 1760, 1280, "bot-test", 0.34)
    assert len(msgs) == 1
    assert msgs[0].text == "@dq抱特 底部消息"


def test_timestamp_with_trailing_punctuation_is_noise():
    rows = [
        OcrRow("bot-test （2）", 697, 92, 163, 33),
        OcrRow("DustinQ", 807, 365, 91, 25),
        OcrRow("@小齐哥 测试", 832, 420, 240, 33),
        OcrRow("22:19.", 1140, 500, 70, 28),
        OcrRow("DustinQ", 807, 560, 91, 25),
        OcrRow("@小齐哥 另一条", 832, 615, 240, 33),
    ]
    msgs = parse_messages(rows, 1896, 1416, "bot-test", 0.34)
    assert [m.text for m in msgs] == ["@小齐哥 测试", "@小齐哥 另一条"]


def test_multiline_message_is_merged():
    rows = [
        OcrRow("bot-test", 697, 92, 100, 30),
        OcrRow("Alice", 807, 165, 50, 20),
        OcrRow("第一行", 832, 220, 45, 24),
        OcrRow("第二行", 832, 250, 45, 24),
    ]
    msgs = parse_messages(rows, 1896, 1416, "bot-test", 0.34)
    assert len(msgs) == 1
    assert msgs[0].sender == "Alice"
    assert msgs[0].text == "第一行\n第二行"


def test_parsed_message_has_anchor_bbox():
    msgs = parse_messages(ROWS, 1896, 1416, "bot-test", 0.34)
    assert msgs[1].x == 832
    assert msgs[1].w == 240
    assert msgs[1].h == 33


def test_group_allowed_tolerates_ocr_emoji_noise():
    assert group_allowed("今年一起发大财》%", ["今年一起发大财💸"])
    assert group_allowed("今年一起发大财💸", ["今年一起发大财"])
    assert not group_allowed("家庭群2", ["家庭群"])


def test_normalize_group_name_strips_trailing_symbols_only():
    assert normalize_group_name("bot-test （2）") == "bot-test"
    assert normalize_group_name("今年一起发大财》%") == "今年一起发大财"


def test_strip_bot_mentions_variants():
    assert strip_bot_mentions("@小齐哥 你好", "小齐哥") == "你好"
    assert strip_bot_mentions("＠小齐哥", "小齐哥") == ""
    assert strip_bot_mentions("@小齐哥　", "小齐哥") == ""
    assert strip_bot_mentions("@小齐哥 @别人 你好", "小齐哥") == "@别人 你好"
    assert strip_bot_mentions("@小齐 你好", "小齐哥", ["小齐"]) == "你好"


def test_has_mention_content():
    assert not has_mention_content("@小齐哥   ", "小齐哥")
    assert has_mention_content("@小齐哥 测试", "小齐哥")


def test_normalize_sender_strips_trailing_punctuation():
    assert normalize_sender("我看你们熄。") == normalize_sender("我看你们熄")
    assert normalize_sender("一颗苹果、") == "一颗苹果"
    assert normalize_sender(" 张三 ") == "张三"


def test_sidebar_preview_extracts_latest_preview():
    rows = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("22:51", 521, 138, 59, 21),
        OcrRow("DustinQ：@小齐哥 合肥明天⋯", 235, 178, 325, 31),
    ]
    assert sidebar_preview(rows, "bot-test", 1760, 1280, 0.32) == (
        "@小齐哥 合肥明天"
    )


def test_preview_is_stale_compares_recent_messages():
    old = ParsedMessage(
        "bot-test", "DustinQ", "@DustinQ 我查不到", "out", 0, 300
    )
    new = ParsedMessage(
        "bot-test",
        "DustinQ",
        "@小齐哥 合肥明天的天气如何",
        "in",
        1,
        500,
    )
    assert preview_is_stale("@小齐哥 合肥明天", [old])
    assert not preview_is_stale("@小齐哥 合肥明天", [old, new])
    assert not preview_is_stale("[图片]", [old])
    assert not preview_is_stale("a", [old])


def test_preview_is_stale_matches_multiline_message_first_paragraph():
    messages = [
        ParsedMessage(
            "bot-test", "", "@DustinQ 合肥明天", "out", 0, 100
        ),
        ParsedMessage(
            "bot-test", "DustinQ", "@小齐哥 比亚迪最近有什么新闻吗", "in",
            1, 400,
        ),
        ParsedMessage(
            "bot-test",
            "",
            "我查了一下，搜到的多是官网、汽车之家这类页面",
            "out",
            2,
            500,
        ),
        ParsedMessage(
            "bot-test", "", "目前能确认的只是一条日期", "out", 3, 620
        ),
        ParsedMessage(
            "bot-test", "", "你想了解哪方面？", "out", 4, 740
        ),
        ParsedMessage(
            "bot-test",
            "",
            "DustinQ：@小齐哥 比亚迪最近有什么新闻吗",
            "out",
            5,
            850,
        ),
    ]
    assert not preview_is_stale("我查了一下，搜到的多是官网", messages)
    assert preview_is_stale("新来的消息", messages)


def test_find_sidebar_chat_row_matches_title_only():
    rows = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ：@小齐哥 比亚迪", 235, 178, 300, 31),
        OcrRow("今年一起发大财 。", 235, 260, 232, 33),
        OcrRow("DustinQ", 235, 526, 107, 28),
    ]
    assert find_sidebar_chat_row(rows, "DustinQ", 1760, 0.32).y == 526
    assert find_sidebar_chat_row(rows, "今年一起发大财", 1760, 0.32).y == 260
    assert find_sidebar_chat_row(rows, "不存在", 1760, 0.32) is None


def test_find_sidebar_chat_row_matches_merged_timestamp_suffix():
    rows = [
        OcrRow("今年一起发大财.昨天14:46", 235, 522, 345, 30),
        OcrRow("bot-test11:01", 235, 658, 180, 27),
    ]
    row = find_sidebar_chat_row(rows, "今年一起发大财💸", 1760, 0.32)
    assert row is not None and row.y == 522
    assert find_sidebar_chat_row(rows, "bot-test", 1760, 0.32).y == 658


def test_find_sidebar_chat_row_rejects_prefix_only_match():
    rows = [OcrRow("bot-test2", 235, 137, 110, 27)]
    assert find_sidebar_chat_row(rows, "bot-test", 1760, 0.32) is None


def test_sidebar_preview_finds_merged_timestamp_title_row():
    rows = [
        OcrRow("今年一起发大财.昨天14:46", 235, 522, 345, 30),
        OcrRow("DustinQ：新消息", 235, 564, 300, 31),
    ]
    assert sidebar_preview(
        rows, "今年一起发大财", 1760, 1280, 0.32
    ) == "新消息"
