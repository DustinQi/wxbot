from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

from core.image_rules import (
    ImageRule,
    ImageRuleGate,
    load_image_rules,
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
