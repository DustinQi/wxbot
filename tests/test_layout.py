from bridge.layout import (
    canonical_member_alias,
    canonical_sender,
    find_sidebar_chat_row,
    group_allowed,
    has_mention_content,
    is_mentionable_sender,
    mentions_bot,
    normalize_group_name,
    normalize_sender,
    parse_group_title,
    parse_messages,
    pick_sender_label,
    preview_is_stale,
    sender_is_bot,
    sender_matches,
    sidebar_preview,
    split_quote_label,
    strip_bot_mentions,
)
from bridge.models import OcrRow, ParsedMessage, ParsedQuote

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


def test_sidebar_preview_strips_mention_marker():
    rows = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow(
            "［有人@我］DustinQ：@小齐哥 新消息",
            235,
            178,
            325,
            31,
        ),
    ]
    assert sidebar_preview(rows, "bot-test", 1760, 1280, 0.32) == (
        "@小齐哥 新消息"
    )


def test_sidebar_preview_mention_marker_without_sender_colon():
    rows = [
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow(
            "［有人@我］本群最穷自行….",
            235,
            178,
            292,
            30,
        ),
    ]
    assert sidebar_preview(rows, "bot-test", 1760, 1280, 0.32) == (
        "本群最穷自行"
    )


def test_sender_matches_tolerates_ocr_typos():
    assert sender_matches("DustinQ", "DustinO")
    assert sender_matches("DustinQ", "DustinQ：")
    assert sender_matches("艾拉拉拉拉拉念", "艾拉拉拉拉拉令")
    assert not sender_matches("DustinQ", "completely")
    assert not sender_matches("L", "I")


def test_canonical_sender_maps_ocr_typo_to_known_name():
    known = ["DustinQ", "我看你们熄", "小齐哥"]
    assert canonical_sender("DustinO", known) == "DustinQ"
    assert canonical_sender("Dustino", known) == "DustinQ"


def test_canonical_sender_prefers_known_spelling_on_exact_match():
    known = ["一颗苹果、", "我看你们熄"]
    assert canonical_sender("一颗苹果、", known) == "一颗苹果、"
    assert canonical_sender("一颗苹果：", known) == "一颗苹果、"
    assert canonical_sender("我看你们熄。", known) == "我看你们熄"


def test_canonical_member_alias_uses_first_name_and_tolerates_punctuation():
    groups = (("DustinQ", "我看你们熄"),)
    assert canonical_member_alias("我看你们熄", groups) == "DustinQ"
    assert canonical_member_alias("我看你们熄。", groups) == "DustinQ"
    assert canonical_member_alias("DustinQ", groups) == "DustinQ"
    assert canonical_member_alias("陌生人", groups) == "陌生人"


def test_pick_sender_label_recovers_single_char_name_above_bubble():
    rows = [
        OcrRow("L", 742.4, 105.0, 11.9, 14.0),
        OcrRow(
            "你自己莫名其妙回答了3遍还要怪我？@小齐哥 并发量不",
            758.6,
            155.0,
            713.1,
            38.1,
        ),
    ]
    assert (
        pick_sender_label(
            rows,
            bubble_x=758.6,
            bubble_y=155.0,
            bubble_h=38.1,
        )
        == "L"
    )


def test_pick_sender_label_prefers_closest_label_above_bubble():
    rows = [
        OcrRow("Alice", 742.0, 90.0, 50.0, 18.0),
        OcrRow("Bob", 742.0, 115.0, 40.0, 18.0),
    ]
    assert (
        pick_sender_label(
            rows,
            bubble_x=758.0,
            bubble_y=155.0,
            bubble_h=38.0,
        )
        == "Bob"
    )


def test_pick_sender_label_rejects_noise_and_bubble_aligned_text():
    rows = [
        OcrRow("23:29", 742.0, 105.0, 50.0, 14.0),
        OcrRow("DustinQ：@小齐哥", 742.0, 110.0, 120.0, 20.0),
        OcrRow("上一段正文", 758.0, 120.0, 100.0, 20.0),
        OcrRow("名" * 21, 742.0, 125.0, 200.0, 18.0),
    ]
    assert (
        pick_sender_label(
            rows,
            bubble_x=758.0,
            bubble_y=155.0,
            bubble_h=38.0,
        )
        is None
    )


def test_is_mentionable_sender_rejects_placeholder():
    assert is_mentionable_sender("L")
    assert not is_mentionable_sender("群成员")
    assert not is_mentionable_sender(" 群成员 ")
    assert not is_mentionable_sender("")


def test_sender_is_bot_matches_nickname_alias_and_rejects_others():
    assert sender_is_bot("小齐哥", "小齐哥")
    assert sender_is_bot("小齐哥。", "小齐哥")
    assert sender_is_bot("小齐", "小齐哥", ["小齐"])
    assert not sender_is_bot("小齐", "小齐哥")
    assert not sender_is_bot("小齐哥的小号", "小齐哥")
    assert not sender_is_bot("DustinQ", "小齐哥")
    assert not sender_is_bot("", "小齐哥")


def test_canonical_sender_ignores_duplicate_typo_in_known_list():
    known = ["DustinQ", "一颗苹果、", "DustinO"]
    assert canonical_sender("DustinO", known) == "DustinQ"


def test_canonical_sender_leaves_unknown_or_short_names():
    known = ["DustinQ", "L"]
    assert canonical_sender("Yun", known) == "Yun"
    assert canonical_sender("I", known) == "I"
    assert canonical_sender("", known) == ""


def test_preview_is_stale_matches_truncated_sidebar_preview():
    messages = [
        ParsedMessage(
            "bot-test",
            "邪恶鲨鱼棍",
            "您好，您家嘉悦云上的物业费还有2个月没有付，您看您\n"
            "什么时间方便付一付。谢谢您！龙",
            "in",
            0,
            758,
        )
    ]
    assert not preview_is_stale("您好，您家嘉…公", messages)
    assert preview_is_stale("完全不相干的预览", messages)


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
    assert [m.text for m in msgs] == [
        "@小齐哥 问个问题",
        "小齐哥：就这个群 别的没有",
    ]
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


def test_muted_sender_row_still_recognized_and_quote_attaches():
    title = OcrRow("bot-test （2）", 629.6, 41.4, 163, 31)
    sender = OcrRow("DustinQ", 739.6, 132.4, 91, 23)
    message = OcrRow("@小齐哥 这咖啡好喝吗", 762.4, 193.0, 284.5, 34.2)
    quote_label = OcrRow("DustinQ：", 762.4, 268.6, 102.5, 23.2)
    msgs = parse_messages(
        [title, sender, message, quote_label],
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row in (sender, quote_label),
    )
    assert len(msgs) == 1
    assert msgs[0].sender == "DustinQ"
    assert msgs[0].text == "@小齐哥 这咖啡好喝吗"
    assert msgs[0].quote is not None
    assert msgs[0].quote.sender == "DustinQ"
    assert msgs[0].quote.has_image_hint is True
    assert msgs[0].quote.label_row == quote_label


def test_consecutive_messages_with_gray_senders_and_image_quotes():
    rows = [
        OcrRow("bot-test （2）", 629.6, 41.4, 163, 31),
        OcrRow("DustinQ", 739.6, 132.4, 91, 23),
        OcrRow("@小齐哥 这咖啡好喝吗", 762.4, 193.0, 284.5, 34.2),
        OcrRow("DustinQ：", 762.4, 268.6, 102.5, 23.2),
        OcrRow("DustinQ", 739.6, 330.0, 91, 23),
        OcrRow("@小齐哥 这是啥车", 762.4, 390.0, 284.5, 34.2),
        OcrRow("DustinQ：", 762.4, 466.0, 102.5, 23.2),
    ]
    muted = {rows[1], rows[3], rows[4], rows[6]}
    msgs = parse_messages(
        rows,
        1760,
        1280,
        "bot-test",
        0.32,
        is_muted=lambda row: row in muted,
    )
    assert [(m.sender, m.text) for m in msgs] == [
        ("DustinQ", "@小齐哥 这咖啡好喝吗"),
        ("DustinQ", "@小齐哥 这是啥车"),
    ]
    assert [m.quote.has_image_hint for m in msgs] == [True, True]
    assert [m.quote.label_row for m in msgs] == [rows[3], rows[6]]


def test_known_sender_label_binds_to_tall_image_without_nearby_text():
    # Real OCR layout from the 2026-12-28 08:33 long car-photo message.
    rows = [
        OcrRow("估计是的", 758.6, 121.0, 117.6, 34.3),
        OcrRow("1.5的小黄车", 735.7, 219.1, 136.8, 31.4),
        OcrRow("哈哈哈哈", 762.3, 279.9, 114.0, 34.8),
        OcrRow("一颗苹果、", 739.6, 458.0, 117.7, 27.0),
        OcrRow("vivo X300 Pro|m", 751.0, 935.0, 136.6, 19.3),
        OcrRow(
            "147mm $/2.67 1/00s 1S0m8",
            921.7,
            931.6,
            129.0,
            22.7,
        ),
    ]
    msgs = parse_messages(
        rows,
        1760,
        1280,
        "今年一起发大财",
        0.32,
        known_sender_names=("一颗苹果、", "1.5的小黄车"),
    )
    assert any(
        m.sender == "一颗苹果、" and "147mm" in m.text for m in msgs
    )
    assert ("群成员", "一颗苹果、") not in [
        (m.sender, m.text) for m in msgs
    ]
    assert any(
        m.sender == "1.5的小黄车" and m.text == "哈哈哈哈"
        for m in msgs
    )


def test_quote_splits_from_message_when_gap_is_below_old_threshold():
    # Real OCR geometry from the 2026-12-28 09:10 L quote. The quote line
    # is taller than the message line, so the old 1.8x-height gap test
    # (64.8px vs 68.8px) joined them into one non-muted message block.
    message = OcrRow(
        "你什么时候想起临刑前的雨？", 758.6, 250.0, 356.6, 34.4
    )
    q1 = OcrRow(
        "小齐哥：小齐哥向胡总道早安～“我去旅行，是因为我",
        758.6,
        314.8,
        565.2,
        38.2,
    )
    q2 = OcrRow(
        "决定了要去，并不是因为对风景的兴趣。”—加西…",
        758.6,
        348.9,
        569.0,
        42.1,
    )
    msgs = parse_messages(
        [message, q1, q2],
        1760,
        1280,
        "今年一起发大财",
        0.32,
        is_muted=lambda row: row in (q1, q2),
    )
    assert len(msgs) == 1
    assert msgs[0].text == "你什么时候想起临刑前的雨？"
    assert msgs[0].quote is not None
    assert msgs[0].quote.sender == "小齐哥"
    assert msgs[0].quote.text == (
        "小齐哥向胡总道早安～“我去旅行，是因为我\n"
        "决定了要去，并不是因为对风景的兴趣。”—加西…"
    )
