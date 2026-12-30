from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

from core.image_rules import (
    ImageRule,
    ImageRuleGate,
    MoodTrigger,
    load_image_rules,
    load_mood_triggers,
)


class FixedRng:
    def __init__(self, value=0.0):
        self.value = value

    def random(self):
        return self.value


def make_gate(
    tmp_path,
    *,
    rules=None,
    daily_limit=30,
    cooldown_seconds=300,
    rule_cooldown_seconds=600,
    local_probability=0.2,
    mood_triggers=None,
    rng=None,
):
    if rules is None:
        rules = [
            ImageRule("laugh", ("笑死",), "笑死 表情包", 1.0),
            ImageRule("speechless", ("无语",), "无语 表情包", 1.0),
            ImageRule("defend", ("反驳",), "无语 回怼 表情包", 1.0),
        ]
    return ImageRuleGate(
        rules=rules,
        daily_limit=daily_limit,
        cooldown_seconds=cooldown_seconds,
        rule_cooldown_seconds=rule_cooldown_seconds,
        local_probability=local_probability,
        mood_triggers=mood_triggers,
        state_path=tmp_path / "rule_state.json",
        logger=logging.getLogger("test"),
        rng=rng or FixedRng(),
    )


def test_load_image_rules_reads_shipped_file():
    path = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "image_rules.json"
    )
    rules = load_image_rules(path)
    by_id = {rule.rule_id: rule for rule in rules}
    assert set(by_id) == {
        "defend",
        "showbiz",
        "laugh",
        "speechless",
    }
    assert "反驳" in by_id["defend"].keywords
    assert 0 < by_id["defend"].probability <= 1


def test_gate_cooldown_is_group_wide_but_per_rule_too(tmp_path):
    gate = make_gate(tmp_path)
    start = datetime(2026, 12, 27, 12, 0)
    assert gate.consider(
        "g", "笑死", now=start
    ).rule_id == "laugh"
    gate.mark_sent("g", "laugh", now=start)

    assert gate.consider(
        "g", "笑死", now=start + timedelta(seconds=299)
    ) is None
    assert gate.consider(
        "g", "无语", now=start + timedelta(seconds=299)
    ) is None
    # 群冷却已过，但 laugh 规则本身的 10 分钟冷却还没过；
    # 另一条没冷却过的规则可以过闸门。
    assert gate.consider(
        "g", "笑死", now=start + timedelta(seconds=300)
    ) is None
    assert gate.consider(
        "g", "无语", now=start + timedelta(seconds=300)
    ).rule_id == "speechless"
    assert gate.consider(
        "g", "笑死", now=start + timedelta(seconds=599)
    ) is None
    assert gate.consider(
        "g", "笑死", now=start + timedelta(seconds=600)
    ).rule_id == "laugh"
    assert gate.consider(
        "g2", "笑死", now=start + timedelta(seconds=1)
    ).rule_id == "laugh"


def test_gate_daily_limit_is_per_group_and_resets_next_day(tmp_path):
    gate = make_gate(
        tmp_path,
        daily_limit=1,
        cooldown_seconds=0,
        rule_cooldown_seconds=0,
    )
    start = datetime(2026, 12, 27, 23, 50)
    assert gate.consider("g", "笑死", now=start) is not None
    gate.mark_sent("g", "laugh", now=start)
    assert gate.consider(
        "g", "笑死", now=start + timedelta(minutes=5)
    ) is None
    assert gate.consider(
        "g2", "笑死", now=start
    ) is not None
    next_day = datetime(2026, 12, 28, 0, 5)
    assert gate.consider("g", "笑死", now=next_day) is not None


def test_gate_uses_rule_probability_and_negation_guard(tmp_path):
    rules = [
        ImageRule("laugh", ("笑死",), "笑死 表情包", 0.35),
        ImageRule("defend", ("反驳",), "无语 回怼 表情包", 1.0),
    ]
    gate = make_gate(
        tmp_path, rules=rules, rng=FixedRng(0.9)
    )
    now = datetime(2026, 12, 27, 12, 0)
    assert gate.consider("g", "笑死", now=now) is None
    assert gate.consider(
        "g", "别急着反驳", now=now
    ) is None
    gate = make_gate(
        tmp_path / "low", rules=rules, rng=FixedRng(0.1)
    )
    assert gate.consider("g", "笑死", now=now).rule_id == "laugh"
    assert gate.consider(
        "g", "你倒反驳他啊", now=now
    ).rule_id == "defend"


def test_gate_local_probability_is_twenty_percent(tmp_path):
    gate = make_gate(
        tmp_path,
        local_probability=0.2,
        rng=FixedRng(0.2),
    )
    assert gate.consider_local("笑死") is None

    gate = make_gate(
        tmp_path / "low",
        local_probability=0.2,
        rng=FixedRng(0.19),
    )
    assert gate.consider_local("笑死").rule_id == "laugh"


def test_mood_triggers_load_from_shipped_rules():
    path = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "image_rules.json"
    )
    triggers = load_mood_triggers(path)
    assert [trigger.tag for trigger in triggers] == [
        "happy",
        "sad",
        "angry",
        "confused",
        "shy",
        "daily",
    ]
    assert "开心" in triggers[0].keywords


def test_shipped_mood_triggers_handle_negated_happy(tmp_path):
    path = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "image_rules.json"
    )
    gate = make_gate(
        tmp_path,
        local_probability=1.0,
        mood_triggers=load_mood_triggers(path),
    )
    candidate = gate.consider_local("我不开心")
    assert candidate is not None
    assert candidate.tag == "sad"


def test_gate_local_mood_trigger_uses_tag_without_online_rule(tmp_path):
    gate = make_gate(
        tmp_path,
        local_probability=1.0,
        mood_triggers=[
            MoodTrigger("happy", ("开心", "哈哈")),
            MoodTrigger("sad", ("难过",)),
        ],
    )
    candidate = gate.consider_local("今天真开心")
    assert candidate is not None
    assert candidate.rule_id == "mood_happy"
    assert candidate.tag == "happy"
    assert candidate.query == ""
    assert gate.consider("g", "今天真开心") is None
    assert gate.consider_local("不开心") is None


def test_gate_keyword_rule_takes_priority_over_mood_trigger(tmp_path):
    gate = make_gate(
        tmp_path,
        mood_triggers=[MoodTrigger("happy", ("开心",))],
    )
    candidate = gate.consider_local("笑死，太开心")
    assert candidate is not None
    assert candidate.rule_id == "laugh"
    assert candidate.tag == ""


def test_gate_local_roll_ignores_online_cooldowns_and_quota(tmp_path):
    gate = make_gate(
        tmp_path,
        daily_limit=1,
        cooldown_seconds=300,
        rule_cooldown_seconds=600,
        local_probability=1.0,
    )
    sent_at = datetime(2026, 12, 27, 12, 0)
    gate.mark_sent("g", "laugh", now=sent_at)
    assert gate.consider(
        "g", "笑死", now=sent_at + timedelta(seconds=30)
    ) is None

    for _ in range(40):
        assert gate.consider_local("笑死").rule_id == "laugh"


def test_gate_state_persists_across_instances(tmp_path):
    gate = make_gate(tmp_path)
    now = datetime(2026, 12, 27, 12, 0)
    gate.mark_sent("g", "laugh", now=now)
    fresh_gate = make_gate(tmp_path)
    assert fresh_gate.consider(
        "g", "笑死", now=now + timedelta(seconds=30)
    ) is None
    assert fresh_gate.consider(
        "g", "笑死", now=now + timedelta(seconds=31)
    ) is None
    # 同时检查 rule_last_sent 也落盘了：5 分钟后群冷却已过，
    # 但同一规则的 10 分钟冷却仍在。
    assert fresh_gate.consider(
        "g", "笑死", now=now + timedelta(seconds=301)
    ) is None


def test_gate_ignores_rule_outside_cooldown(tmp_path):
    gate = make_gate(tmp_path)
    now = datetime(2026, 12, 27, 12, 0)
    assert gate.consider("g", "普通聊天", now=now) is None
