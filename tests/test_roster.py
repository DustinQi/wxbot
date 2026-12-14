from __future__ import annotations

from datetime import datetime

from bridge.models import OcrRow
from bridge.window import WindowInfo
from core.roster import (
    clean_card_name,
    extract_card_name,
    load_roster,
    member_cells,
    render_roster,
    save_roster,
)

PANEL_ROWS = [
    OcrRow("Q 搜索群成员", 1297.0, 224.8, 158.6, 25.5),
    OcrRow("我是…", 1414.7, 396.0, 71.6, 28.1),
    OcrRow("我要…", 1624.4, 396.0, 74.2, 28.1),
    OcrRow("一颗..", 1307.2, 396.0, 71.6, 28.1),
    OcrRow("1.5的..", 1511.9, 396.0, 84.4, 28.1),
    OcrRow("欧气⋯", 1309.8, 521.0, 69.1, 28.3),
    OcrRow("Dusti...", 1514.3, 523.3, 82.1, 23.9),
    OcrRow("邪恶⋯..", 1414.7, 523.8, 69.1, 25.5),
    OcrRow("邵大健", 1409.5, 643.8, 76.7, 30.7),
    OcrRow("本群⋯", 1307.2, 646.0, 71.6, 28.5),
    OcrRow("目标9...", 1619.3, 648.9, 87.0, 25.5),
    OcrRow("巴子", 1529.8, 648.9, 48.6, 25.5),
    OcrRow("陈大力", 1517.0, 771.6, 74.2, 28.4),
    OcrRow("一生...", 1304.7, 774.0, 76.7, 26.0),
    OcrRow("嘉悦..", 1414.7, 774.0, 71.6, 26.0),
    OcrRow("艾拉⋯.", 1627.0, 774.0, 71.6, 28.2),
    OcrRow("十", 1430.0, 830.3, 35.8, 43.4),
    OcrRow("添加", 1422.3, 896.8, 53.7, 28.2),
    OcrRow("小齐哥", 1304.7, 899.0, 74.2, 26.0),
    OcrRow("收起入", 1458.0, 944.8, 82.2, 26.6),
    OcrRow("群聊名称", 1289.0, 1036.2, 102.9, 30.2),
    OcrRow("今年一起发大财？-", 1291.9, 1088.0, 197.0, 28.5),
    OcrRow("群公告", 1289.2, 1154.8, 74.2, 30.7),
    OcrRow("待定活动：", 1289.2, 1208.2, 115.3, 28.7),
    OcrRow("1. 德园海鲜馆聚餐爽吃", 1289.3, 1241.7, 245.6, 30.7),
]


def test_member_cells_returns_grid_names_in_row_order():
    cells = member_cells(PANEL_ROWS, 1760, 1280)
    texts = [cell.text for cell in cells]
    assert "一颗.." in texts
    assert "我是…" in texts
    assert "邵大健" in texts
    assert "小齐哥" in texts
    assert "搜索群成员" not in texts
    assert "查看更多" not in texts
    assert "添加" not in texts
    assert "收起入" not in texts
    assert "十" not in texts
    assert "群聊名称" not in texts
    assert "待定活动：" not in texts
    assert texts[:4] == ["一颗..", "我是…", "1.5的..", "我要…"]


def test_clean_card_name_strips_trailing_symbols():
    assert clean_card_name("邵大健＆") == "邵大健"
    assert clean_card_name(" 巴子· ") == "巴子"
    assert clean_card_name("12:03") == ""
    assert clean_card_name("群昵称：一颗苹果") == "一颗苹果"
    assert clean_card_name("微信号：qmy2452707031") == ""
    assert clean_card_name("工") == ""


CARD_ROWS = [
    OcrRow("22:00", 2152.4, 918.0, 79.5, 25.2),
    OcrRow("我是…", 2430.8, 729.7, 69.6, 30.3),
    OcrRow("我要…", 2644.5, 729.7, 69.6, 30.3),
    OcrRow("一颗..", 2331.4, 734.7, 64.6, 25.3),
    OcrRow("1.5的...", 2530.2, 734.7, 84.5, 25.3),
    OcrRow("群昵称：正义的伙伴", 2714.1, 958.0, 139.2, 35.0),
    OcrRow("微信号：qmy2452707031", 2714.1, 990.0, 183.9, 29.8),
    OcrRow("地区：上海 黄浦", 2714.1, 1012.7, 183.9, 29.8),
    OcrRow("朋友圈", 2565.0, 1126.9, 84.5, 30.1),
    OcrRow("视频号", 2560.0, 1255.9, 89.5, 40.1),
    OcrRow("邵大健", 2714.1, 1255.9, 89.5, 30.1),
    OcrRow("添加到通讯录", 2709.2, 1464.0, 174.0, 30.2),
    OcrRow("Plan, Build", 2873.2, 268.0, 497.1, 35.0),
]


def test_extract_card_name_finds_top_card_row():
    window = WindowInfo(127, 508, 169, 880, 640)
    assert (
        extract_card_name(
            CARD_ROWS,
            window,
            screen_width=1710,
            screen_height=1107,
            full_width=3420,
            full_height=2214,
        )
        == "正义的伙伴"
    )


def test_extract_card_name_skips_single_char_and_tries_next():
    window = WindowInfo(127, 508, 169, 880, 640)
    rows = [
        OcrRow("工", 2714.1, 850.0, 20.0, 30.0),
        OcrRow("本群最帅", 2714.1, 900.0, 139.2, 35.0),
        OcrRow("地区：上海 黄浦", 2714.1, 1012.7, 183.9, 29.8),
    ]
    assert (
        extract_card_name(
            rows,
            window,
            screen_width=1710,
            screen_height=1107,
            full_width=3420,
            full_height=2214,
        )
        == "本群最帅"
    )


def test_extract_card_name_returns_empty_without_region():
    window = WindowInfo(127, 508, 169, 880, 640)
    rows = [
        OcrRow("添加到通讯录", 2709.2, 1464.0, 174.0, 30.2),
        OcrRow("Plan, Build", 2873.2, 268.0, 497.1, 35.0),
    ]
    assert (
        extract_card_name(
            rows,
            window,
            screen_width=1710,
            screen_height=1107,
            full_width=3420,
            full_height=2214,
        )
        == ""
    )


def test_save_and_load_roster(tmp_path):
    now = datetime(2026, 12, 13, 22, 10)
    path = save_roster(
        str(tmp_path),
        "今年一起发大财",
        ["邵大健", "巴子", "邵大健", " "],
        now=now,
    )
    assert path.exists()
    assert load_roster(str(tmp_path), "今年一起发大财") == [
        "邵大健",
        "巴子",
    ]
    assert load_roster(str(tmp_path), "另一个群") == []


def test_render_roster_merges_scanned_and_profiled_members():
    text = render_roster(
        ["邵大健", "一颗苹果"],
        {
            "一颗苹果、": {"summary": "喜欢喝茶", "facts": []},
            "李四": {"summary": "爱看球", "facts": []},
        },
    )
    assert "邵大健" in text
    assert "一颗苹果：喜欢喝茶" in text
    assert "李四：爱看球" in text
