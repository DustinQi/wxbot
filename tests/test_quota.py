from __future__ import annotations

from datetime import datetime

from core.quota import QUOTA_NOTICE, QuotaStore


class RecordingLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def warning(self, *args, **kwargs) -> None:
        self.calls.append(("warning", args))


NOW = datetime(2026, 12, 13, 21, 0)


def test_primary_user_is_unlimited(tmp_path):
    store = QuotaStore(
        str(tmp_path / "quota.json"), 1, ["我看你们熄"], clock=lambda: NOW
    )
    for _ in range(5):
        decision = store.check_and_consume("g", "我看你们熄")
        assert decision.allowed
        assert decision.primary
        assert decision.used == 0


def test_primary_user_with_trailing_punctuation_is_unlimited(tmp_path):
    store = QuotaStore(
        str(tmp_path / "quota.json"), 1, ["我看你们熄"], clock=lambda: NOW
    )
    decision = store.check_and_consume("g", "我看你们熄。")
    assert decision.allowed
    assert decision.primary


def test_limit_and_single_notice(tmp_path):
    store = QuotaStore(
        str(tmp_path / "quota.json"), 1, [], clock=lambda: NOW
    )
    assert store.check_and_consume("g", "张三").allowed
    second = store.check_and_consume("g", "张三")
    assert not second.allowed
    assert second.send_notice
    third = store.check_and_consume("g", "张三")
    assert not third.allowed
    assert not third.send_notice


def test_quota_is_per_group_and_sender(tmp_path):
    store = QuotaStore(
        str(tmp_path / "quota.json"), 1, [], clock=lambda: NOW
    )
    assert store.check_and_consume("g1", "A").allowed
    assert store.check_and_consume("g2", "A").allowed
    assert store.check_and_consume("g1", "B").allowed
    assert not store.check_and_consume("g1", "A").allowed


def test_sender_is_normalized(tmp_path):
    store = QuotaStore(
        str(tmp_path / "quota.json"), 1, [], clock=lambda: NOW
    )
    assert store.check_and_consume("g", " 张三 ").allowed
    assert not store.check_and_consume("g", "张三").allowed


def test_resets_next_day_and_persists(tmp_path):
    now = [datetime(2026, 12, 13, 23, 59)]
    path = str(tmp_path / "quota.json")
    store = QuotaStore(path, 1, [], clock=lambda: now[0])
    assert store.check_and_consume("g", "张三").allowed
    assert not store.check_and_consume("g", "张三").allowed

    now[0] = datetime(2026, 12, 14, 0, 1)
    restarted = QuotaStore(path, 1, [], clock=lambda: now[0])
    assert restarted.check_and_consume("g", "张三").allowed
    assert not restarted.check_and_consume("g", "张三").allowed


def test_corrupt_file_recovers(tmp_path):
    path = tmp_path / "quota.json"
    path.write_text("{bad", encoding="utf-8")
    logger = RecordingLogger()
    store = QuotaStore(
        str(path), 1, [], logger=logger
    )
    assert store.check_and_consume("g", "张三").allowed
    assert list(tmp_path.glob("quota.json.corrupt-*"))
    assert logger.calls


def test_wrong_typed_counts_are_ignored(tmp_path):
    import json

    path = tmp_path / "quota.json"
    path.write_text(
        json.dumps(
            {
                "date": NOW.date().isoformat(),
                "counts": {"bad": {}},
                "notified": {},
            }
        ),
        encoding="utf-8",
    )
    logger = RecordingLogger()
    store = QuotaStore(
        str(path), 1, [], clock=lambda: NOW, logger=logger
    )
    assert store.check_and_consume("g", "张三").allowed
    assert logger.calls


def test_notice_text_is_fixed():
    assert QUOTA_NOTICE == "今天累了，我想静静，明天再找我吧"
