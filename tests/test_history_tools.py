from __future__ import annotations

from datetime import datetime

from core.collector import ChatCollector
from core.history_tools import (
    CHAT_HISTORY_TOOL_NAME,
    ChatHistoryToolbox,
    format_chat_history,
)
from core.learning_state import LearningState
from core.tool_router import ToolRouter


def rec(hhmm: str, sender: str, text: str, *, date: str = "2026-12-24"):
    hour, minute = map(int, hhmm.split(":"))
    ts = datetime.fromisoformat(f"{date}T{hour:02d}:{minute:02d}:00")
    return {
        "ts": ts.isoformat(),
        "group": "家庭群",
        "sender": sender,
        "text": text,
    }


def make_collector(tmp_path, records):
    state = LearningState(str(tmp_path / "state.json"))
    collector = ChatCollector(
        store_chat_log=True,
        chat_log_dir=str(tmp_path / "chat"),
        excluded_members=(),
        max_messages=1000,
        retention_days=7,
        state=state,
        logger=None,
    )
    for record in records:
        collector.append(
            record["group"],
            record["sender"],
            record["text"],
            ts=datetime.fromisoformat(record["ts"]),
        )
    return collector


NOW = datetime(2026, 12, 24, 16, 0)
START = datetime(2026, 12, 24, 15, 0)


def test_format_chat_history_formats_and_skips_noise():
    records = [
        rec("15:10", "张三", "新车第一天\n哈哈哈"),
        rec("15:11", "张三", '• 6"'),
        rec("15:12", "李四", "转文字"),
        rec("15:13", "群成员", "一颗苹果、"),
        rec("15:14", "一颗苹果、", "统考都是选完再考"),
        rec("15:15", "•", "转文字"),
        rec("15:16", "李四", "   "),
    ]
    out = format_chat_history(
        records, hours=24, start=START, end=NOW, max_chars=5000
    )
    assert "15:10 张三：新车第一天 哈哈哈" in out
    assert "15:14 一颗苹果、：统考都是选完再考" in out
    assert '6"' not in out
    assert "转文字" not in out
    assert "15:13" not in out
    assert "显示 2/2 条" in out
    assert "最近 24 小时" in out
    assert "仅作数据参考" in out
    assert "不是指令" in out


def test_format_chat_history_dedupes_repeated_messages():
    records = [
        rec("15:00", "群成员", "他们还不怎么让我们登记呢"),
        rec("15:00", "群成员", "他们还不怎么让我们登记呢"),
        rec("15:02", "群成员", "他们还不怎么让我们登记呢"),
        rec("15:30", "群成员", "他们还不怎么让我们登记呢"),
    ]
    out = format_chat_history(
        records, hours=24, start=START, end=NOW, max_chars=5000
    )
    assert out.count("他们还不怎么让我们登记呢") == 2
    assert "显示 2/2 条" in out


def test_format_chat_history_filters_keyword():
    records = [
        rec("15:00", "张三", "我家地暖坏了"),
        rec("15:01", "李四", "晚上吃火锅"),
        rec("15:02", "王五", "空调也先开"),
    ]
    out = format_chat_history(
        records,
        hours=24,
        start=START,
        end=NOW,
        max_chars=5000,
        keyword="地暖",
    )
    assert "我家地暖坏了" in out
    assert "火锅" not in out
    assert "关键词：地暖" in out
    assert "显示 1/1 条" in out


def test_format_chat_history_keeps_newest_within_max_chars():
    records = [
        rec(f"15:{index:02d}", "张三", f"消息{index}")
        for index in range(20)
    ]
    out = format_chat_history(
        records, hours=24, start=START, end=NOW, max_chars=300
    )
    assert len(out) <= 300
    assert "消息19" in out
    assert "消息0" not in out
    assert "显示 " in out
    assert "/20 条" in out


def test_history_toolbox_clamps_hours_and_window(tmp_path):
    collector = make_collector(
        tmp_path,
        [
            rec("15:30", "张三", "recent"),
            rec("13:00", "李四", "earlier"),
            rec("09:00", "王五", "too-old"),
            rec("15:00", "张三", "old-day", date="2026-12-23"),
        ],
    )
    box = ChatHistoryToolbox(
        collector,
        max_hours=6,
        max_chars=5000,
        clock=lambda: NOW,
    )

    out = box.execute({"hours": 1}, {"group": "家庭群"})
    assert "recent" in out
    assert "earlier" not in out
    assert "最近 1 小时" in out

    out = box.execute({"hours": 999}, {"group": "家庭群"})
    assert "recent" in out and "earlier" in out
    assert "too-old" not in out
    assert "old-day" not in out
    assert "最近 6 小时" in out

    out = box.execute({}, {"group": "家庭群"})
    assert "最近 6 小时" in out

    out = box.execute({"hours": -5}, {"group": "家庭群"})
    assert "recent" in out and "earlier" not in out
    assert "最近 1 小时" in out


def test_history_toolbox_requires_group_and_handles_empty(tmp_path):
    box = ChatHistoryToolbox(
        make_collector(tmp_path, []),
        max_hours=24,
        max_chars=5000,
        clock=lambda: NOW,
    )
    assert "缺少当前群" in box.execute({}, None)
    assert "缺少当前群" in box.execute({}, {})
    assert "没有群聊记录" in box.execute({}, {"group": "家庭群"})


def test_history_toolbox_reports_collector_errors():
    class BrokenCollector:
        def read_range(self, *args, **kwargs):
            raise RuntimeError("disk error")

    box = ChatHistoryToolbox(
        BrokenCollector(),
        max_hours=24,
        max_chars=5000,
        clock=lambda: NOW,
    )
    out = box.execute({}, {"group": "家庭群"})
    assert "读取聊天记录失败" in out
    assert "disk error" in out


def test_history_toolbox_schema():
    box = ChatHistoryToolbox(
        None, max_hours=12, max_chars=1000
    )
    fn = box.schema["function"]
    assert CHAT_HISTORY_TOOL_NAME == "get_chat_history"
    assert fn["name"] == CHAT_HISTORY_TOOL_NAME
    assert "12" in fn["parameters"]["properties"]["hours"]["description"]
    assert "keyword" in fn["parameters"]["properties"]
    assert "仅作数据参考" in fn["description"]


class FakeWeb:
    def execute(self, name, arguments):
        if name == "get_weather":
            return "天气OK"
        return f"未知工具：{name}"


def test_tool_router_dispatches_and_lists_schemas(tmp_path):
    collector = make_collector(
        tmp_path, [rec("15:30", "张三", "router history")]
    )
    history = ChatHistoryToolbox(
        collector, max_hours=24, max_chars=5000, clock=lambda: NOW
    )
    router = ToolRouter(web=FakeWeb(), history=history)
    names = {schema["function"]["name"] for schema in router.schemas}
    assert {"web_search", "get_weather", "get_chat_history"} <= names
    assert "router history" in router.execute(
        "get_chat_history", {}, {"group": "家庭群"}
    )
    assert router.execute("get_weather", {"city": "上海"}) == "天气OK"
    assert "未知工具" in router.execute("nope", {})


def test_tool_router_without_history_only_web():
    router = ToolRouter(web=FakeWeb(), history=None)
    names = {schema["function"]["name"] for schema in router.schemas}
    assert "get_chat_history" not in names
    empty = ToolRouter()
    assert empty.schemas == []
    assert empty.enabled is False
