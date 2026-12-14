import logging

import pytest

from app import (
    AlreadyRunningError,
    acquire_single_instance_lock,
    build_monitor,
    load_persona,
)
from config import load_config

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}


def test_single_instance_lock(tmp_path):
    path = str(tmp_path / "bot.lock")
    first = acquire_single_instance_lock(path)
    with pytest.raises(AlreadyRunningError):
        acquire_single_instance_lock(path)
    first.close()
    second = acquire_single_instance_lock(path)
    second.close()


def test_build_monitor_returns_monitor_and_scheduler(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, scheduler = build_monitor(
        config, logging.getLogger("test")
    )
    assert monitor is not None
    assert scheduler is None


def test_load_persona_drops_placeholders(tmp_path):
    path = tmp_path / "persona.md"
    path.write_text(
        "你是小齐哥\n- 身份：<待补充>\n- 边界：不冒充大号\n",
        encoding="utf-8",
    )
    config = load_config(
        {
            **BASE,
            "PERSONA_PATH": str(path),
            "LEARNING_ENABLED": "false",
        }
    )
    persona = load_persona(config)
    assert "你是小齐哥" in persona
    assert "不冒充大号" in persona
    assert "待补充" not in persona
