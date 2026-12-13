from bridge.layout import (
    group_allowed,
    mentions_bot,
    parse_group_title,
    parse_messages,
)
from bridge.models import OcrRow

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
