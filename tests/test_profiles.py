from __future__ import annotations

from datetime import datetime

from core.learning_state import group_key
from core.profiles import ProfileStore, parse_profile_seed


class RecordingLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def warning(self, *args, **kwargs) -> None:
        self.calls.append(("warning", args))


def test_merge_new_and_duplicate_facts(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "喜欢钓鱼",
                    "facts": [
                        {
                            "text": "喜欢钓鱼",
                            "evidence": "周末去钓鱼",
                            "confidence": 0.9,
                        }
                    ],
                }
            }
        },
    )
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "",
                    "facts": [
                        {
                            "text": "喜欢钓鱼",
                            "evidence": "又去钓鱼",
                            "confidence": 0.8,
                        },
                        {
                            "text": "住在杭州",
                            "evidence": "我在杭州",
                            "confidence": 0.7,
                        },
                    ],
                }
            }
        },
    )
    data = store.load("g")
    assert data["members"]["张三"]["summary"] == "喜欢钓鱼"
    assert len(data["members"]["张三"]["facts"]) == 2


def test_member_identity_ignores_trailing_punctuation(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {"members": {"一颗苹果、": {"summary": "A", "facts": []}}},
    )
    store.merge(
        "g",
        {"members": {"一颗苹果": {"summary": "B", "facts": []}}},
    )
    data = store.load("g")
    assert len(data["members"]) == 1
    assert list(data["members"].values())[0]["summary"] == "B"


def test_merge_updates_last_seen(tmp_path):
    clock = [datetime(2026, 12, 13, 21, 0)]
    store = ProfileStore(
        str(tmp_path), 50, 2000, clock=lambda: clock[0]
    )
    extracted = {
        "members": {
            "张三": {
                "summary": "",
                "facts": [
                    {"text": "喜欢钓鱼", "evidence": "", "confidence": 0.9}
                ],
            }
        }
    }
    store.merge("g", extracted)
    clock[0] = datetime(2026, 12, 13, 22, 0)
    store.merge("g", extracted)
    facts = store.load("g")["members"]["张三"]["facts"]
    assert len(facts) == 1
    assert facts[0]["last_seen"] == "2026-12-13T22:00:00"


def test_render_context_and_roster(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "喜欢钓鱼",
                    "facts": [
                        {"text": "喜欢钓鱼", "evidence": "", "confidence": 0.9},
                        {"text": "住在杭州", "evidence": "", "confidence": 0.7},
                    ],
                },
                "李四": {
                    "summary": "爱看球",
                    "facts": [],
                },
            }
        },
    )
    context = store.render_context("g", "张三")
    assert "喜欢钓鱼" in context
    assert "住在杭州" in context
    assert store.render_context("g", "王五") == ""
    roster = store.roster("g")
    assert "张三" in roster
    assert "李四" in roster


def test_reset(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {"members": {"张三": {"summary": "x", "facts": []}}},
    )
    assert store.load("g")["members"]
    store.reset("g")
    assert store.load("g")["members"] == {}
    assert not (tmp_path / f"{group_key('g')}.json").exists()


def test_reset_one_group_does_not_touch_another(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g1",
        {"members": {"张三": {"summary": "x", "facts": []}}},
    )
    store.merge(
        "g2",
        {"members": {"李四": {"summary": "y", "facts": []}}},
    )
    store.reset("g1")
    assert store.load("g1")["members"] == {}
    assert "李四" in store.load("g2")["members"]


def test_fact_and_char_caps(tmp_path):
    store = ProfileStore(str(tmp_path), max_facts=2, max_chars=12)
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "",
                    "facts": [
                        {"text": "一二三四五", "confidence": 0.9},
                        {"text": "六七八九十", "confidence": 0.8},
                        {"text": "甲乙丙丁戊", "confidence": 0.1},
                    ],
                }
            }
        },
    )
    facts = store.load("g")["members"]["张三"]["facts"]
    assert len(facts) <= 2
    assert sum(len(fact["text"]) for fact in facts) <= 12


def test_corrupt_profile_is_backed_up(tmp_path):
    path = tmp_path / f"{group_key('g')}.json"
    path.write_text("{bad", encoding="utf-8")
    logger = RecordingLogger()
    store = ProfileStore(str(tmp_path), 50, 2000, logger=logger)
    assert store.load("g")["members"] == {}
    assert list(tmp_path.glob("*.corrupt-*"))
    assert logger.calls


def test_wrong_typed_profile_member_is_ignored(tmp_path):
    path = tmp_path / f"{group_key('g')}.json"
    path.write_text(
        '{"group": "g", "members": {"张三": [], "李四": {"summary": 1}}}',
        encoding="utf-8",
    )
    logger = RecordingLogger()
    store = ProfileStore(str(tmp_path), 50, 2000, logger=logger)
    assert store.render_context("g", "张三") == ""
    assert "张三" not in store.roster("g")
    assert "李四" in store.roster("g")
    assert logger.calls


def test_manual_summary_and_facts_are_protected(tmp_path):
    store = ProfileStore(str(tmp_path), max_facts=2, max_chars=2000)
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "手动摘要",
                    "summary_manual": True,
                    "facts": [
                        {
                            "text": "手动事实",
                            "evidence": "用户口述",
                            "confidence": 1.0,
                            "source": "manual",
                            "mention": True,
                        },
                        {
                            "text": "隐藏事实",
                            "evidence": "用户口述",
                            "confidence": 1.0,
                            "source": "manual",
                            "mention": False,
                        },
                    ],
                }
            }
        },
    )
    store.merge(
        "g",
        {
            "members": {
                "张三": {
                    "summary": "自动摘要",
                    "facts": [
                        {
                            "text": "聊天事实",
                            "evidence": "聊天",
                            "confidence": 0.9,
                        }
                    ],
                }
            }
        },
    )
    member = store.load("g")["members"]["张三"]
    assert member["summary"] == "手动摘要"
    texts = {fact["text"]: fact for fact in member["facts"]}
    assert "手动事实" in texts
    assert "隐藏事实" in texts
    assert "聊天事实" not in texts
    assert texts["手动事实"]["source"] == "manual"
    context = store.render_context("g", "张三")
    assert "手动事实" in context
    assert "隐藏事实" not in context


def test_parse_profile_seed():
    text = """# 成员

## 张三（小张 / 张总）

- 群名册摘要：张三，程序员
- 别名/称呼：小张、张总。
- 身份/关系：群成员；有一个儿子。
- 财富：很有钱（仅背景，不主动提）。
- 经历：第一行
  第二行。
- 习惯：喜欢发大尺度照片（仅背景，待确认）。
- 待学习：其余自动补充。

## 李四

- 群名册摘要：李四，老师
- 身份/关系：群成员。
"""
    entries = parse_profile_seed(text)
    assert [entry["name"] for entry in entries] == ["张三", "李四"]
    first = entries[0]
    assert first["summary"] == "张三，程序员"
    assert first["summary_manual"] is True
    facts = {fact["text"]: fact for fact in first["facts"]}
    assert "身份/关系：群成员；有一个儿子。" in facts
    assert "经历：第一行第二行。" in facts
    assert "财富：很有钱（仅背景，不主动提）。" in facts
    assert facts["财富：很有钱（仅背景，不主动提）。"]["mention"] is False
    assert not any("待确认" in text for text in facts)
    assert not any("待学习" in text for text in facts)
    assert all(fact["source"] == "manual" for fact in first["facts"])
    assert all(fact["confidence"] == 1.0 for fact in first["facts"])
    assert entries[1]["name"] == "李四"
    assert entries[1]["summary"] == "李四，老师"


def test_preferred_name_uses_first_alias_present_in_summary(tmp_path):
    store = ProfileStore(str(tmp_path), 50, 2000)
    store.merge(
        "g",
        {
            "members": {
                "1.5的小黄车": {
                    "summary": "7姐/阿7，前空姐",
                    "facts": [
                        {
                            "text": "别名/称呼：766（DustinQ 说 766 就是 7 姐）。"
                        },
                        {"text": "别名/称呼：7姐、阿7。"},
                    ],
                },
                "DustinQ": {
                    "summary": "程序员，爱文学",
                    "facts": [
                        {"text": "别名/称呼：柯基（DustinQ 的绰号）。"}
                    ],
                },
                "陈大力": {
                    "summary": "江总老婆，善谈开朗",
                    "facts": [],
                },
            }
        },
    )
    assert store.preferred_name("g", "1.5的小黄车") == "7姐"
    assert store.preferred_name("g", "DustinQ") == "DustinQ"
    assert store.preferred_name("g", "陈大力") == "陈大力"
    assert store.preferred_name("g", "陌生人") == "陌生人"
