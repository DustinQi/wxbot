from __future__ import annotations

import pytest

from core.learning_state import LearningState, group_key


class RecordingLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def warning(self, *args, **kwargs) -> None:
        self.calls.append(("warning", args))


def test_group_key_is_stable_and_safe():
    assert group_key("今年一起发大财💸") == group_key("今年一起发大财💸")
    assert "/" not in group_key("a/b")
    assert group_key("a") != group_key("b")


def test_state_persists_and_clears(tmp_path):
    path = str(tmp_path / "state.json")
    first = LearningState(path)
    first.update_group("bot-test", warmup_started_at="t0")
    second = LearningState(path)
    assert second.get_group("bot-test")["warmup_started_at"] == "t0"
    second.clear_group("bot-test")
    assert LearningState(path).get_group("bot-test") == {}


def test_clear_one_group_keeps_another(tmp_path):
    state = LearningState(str(tmp_path / "state.json"))
    state.update_group("g1", a=1)
    state.update_group("g2", b=2)
    state.clear_group("g1")
    assert state.get_group("g1") == {}
    assert state.get_group("g2")["b"] == 2


def test_update_group_merges_fields(tmp_path):
    state = LearningState(str(tmp_path / "state.json"))
    state.update_group("g", a=1)
    state.update_group("g", b=2)
    assert state.get_group("g")["a"] == 1
    assert state.get_group("g")["b"] == 2
    assert state.get_group("g")["group"] == "g"


def test_clear_all(tmp_path):
    state = LearningState(str(tmp_path / "state.json"))
    state.update_group("g1", a=1)
    state.update_group("g2", b=2)
    state.clear_all()
    assert state.get_group("g1") == {}
    assert state.get_group("g2") == {}


def test_all_groups(tmp_path):
    state = LearningState(str(tmp_path / "state.json"))
    state.update_group("g1", a=1)
    state.update_group("g2", b=2)
    assert set(state.all_groups()) == {"g1", "g2"}


def test_corrupt_state_is_backed_up(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{bad", encoding="utf-8")
    logger = RecordingLogger()
    state = LearningState(str(path), logger=logger)
    assert state.get_group("g") == {}
    assert list(tmp_path.glob("state.json.corrupt-*"))
    assert logger.calls


def test_invalid_group_entry_is_dropped(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(
        '{"version": 1, "groups": {"bad": []}}', encoding="utf-8"
    )
    logger = RecordingLogger()
    state = LearningState(str(path), logger=logger)
    assert state.all_groups() == {}
    assert logger.calls
