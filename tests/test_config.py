import pytest

from config import ConfigError, load_config

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "dq抱特",
    "ALLOWED_GROUPS": "bot-test",
}


def test_load_config_defaults():
    cfg = load_config(BASE)
    assert cfg.deepseek_model == "deepseek-chat"
    assert cfg.allowed_groups == ("bot-test",)
    assert cfg.max_history_rounds == 12
    assert cfg.poll_interval_seconds == 1.2
    assert cfg.max_pending_messages == 10


def test_lists_are_split_and_trimmed():
    cfg = load_config(
        {
            **BASE,
            "BOT_NICKNAME_ALIASES": " a , b ",
            "ALLOWED_GROUP_ALIASES": "家庭群,家人群",
        }
    )
    assert cfg.bot_nickname_aliases == ("a", "b")
    assert cfg.allowed_group_aliases == ("家庭群", "家人群")


def test_missing_required_key_raises():
    with pytest.raises(ConfigError):
        load_config({"BOT_NICKNAME": "x"})


def test_invalid_number_raises():
    with pytest.raises(ConfigError):
        load_config({**BASE, "MAX_HISTORY_ROUNDS": "0"})
