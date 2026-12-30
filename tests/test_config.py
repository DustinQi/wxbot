import pytest

from config import ConfigError, load_config

BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}


def test_load_config_defaults():
    cfg = load_config(BASE)
    assert cfg.deepseek_model == "deepseek-chat"
    assert cfg.allowed_groups == ("bot-test",)
    assert cfg.max_history_rounds == 12
    assert cfg.poll_interval_seconds == 1.2
    assert cfg.max_pending_messages == 10


def test_learning_config_defaults():
    cfg = load_config(BASE)
    assert cfg.learning_enabled is True
    assert cfg.learning_store_chat_log is True
    assert cfg.chat_log_dir == "runtime/chat_log"
    assert cfg.learning_retention_days == 15
    assert cfg.learning_max_messages == 200000
    assert cfg.learning_excluded_members == ()
    assert cfg.learning_daily_hour == 0


def test_learning_daily_hour_validation():
    cfg = load_config(
        {**BASE, "LEARNING_DAILY_HOUR": "23"}
    )
    assert cfg.learning_daily_hour == 23
    for env in (
        {"LEARNING_DAILY_HOUR": "24"},
        {"LEARNING_DAILY_HOUR": "-1"},
        {"LEARNING_DAILY_HOUR": "x"},
    ):
        with pytest.raises(ConfigError):
            load_config({**BASE, **env})


def test_quote_config_defaults():
    cfg = load_config(BASE)
    assert cfg.quote_mode == "native"
    assert cfg.quote_fallback_mention is True


def test_invalid_quote_mode_raises():
    with pytest.raises(ConfigError):
        load_config({**BASE, "QUOTE_MODE": "bogus"})


def test_quota_config_defaults():
    cfg = load_config(BASE)
    assert cfg.primary_users == ("DustinQ",)
    assert cfg.member_aliases == ()
    assert cfg.member_daily_limit == 50
    assert cfg.quota_notice_enabled is True
    assert cfg.quota_file == "runtime/quota.json"


def test_member_aliases_are_parsed_as_ordered_groups():
    cfg = load_config(
        {
            **BASE,
            "MEMBER_ALIASES": "DustinQ,我看你们熄; Dustin, 大号",
        }
    )
    assert cfg.member_aliases == (
        ("DustinQ", "我看你们熄"),
        ("Dustin", "大号"),
    )


def test_member_aliases_reject_singletons_and_cross_group_duplicates():
    for value in ("DustinQ", "DustinQ,我看你们熄;我看你们熄,大号"):
        with pytest.raises(ConfigError):
            load_config({**BASE, "MEMBER_ALIASES": value})


def test_missing_primary_users_raises():
    env = {key: value for key, value in BASE.items() if key != "PRIMARY_USERS"}
    with pytest.raises(ConfigError):
        load_config(env)


def test_profile_config_defaults():
    cfg = load_config(BASE)
    assert cfg.learning_warmup_days == 3
    assert cfg.profile_refresh_hours == 24
    assert cfg.profile_batch_messages == 200
    assert cfg.profile_batch_chars == 40000
    assert cfg.profile_max_facts == 50
    assert cfg.profile_max_chars == 2000
    assert cfg.profile_runs_per_day == 3
    assert cfg.profile_dir == "runtime/profiles"
    assert cfg.roster_dir == "runtime/rosters"


def test_prompt_config_defaults():
    cfg = load_config(BASE)
    assert cfg.persona_path == "prompts/persona.md"
    assert cfg.prompt_max_chars == 7500


def test_morning_greeting_config_defaults():
    cfg = load_config(BASE)
    assert cfg.morning_greeting_enabled is False
    assert cfg.morning_greeting_file == "prompts/morning_greeting.json"
    assert (
        cfg.morning_greeting_state_file
        == "runtime/morning_greeting_state.json"
    )
    enabled = load_config(
        {**BASE, "MORNING_GREETING_ENABLED": "true"}
    )
    assert enabled.morning_greeting_enabled is True


def test_goodnight_greeting_config_defaults():
    cfg = load_config(BASE)
    assert cfg.goodnight_greeting_enabled is False
    assert (
        cfg.goodnight_greeting_state_file
        == "runtime/goodnight_greeting_state.json"
    )
    enabled = load_config(
        {**BASE, "GOODNIGHT_GREETING_ENABLED": "true"}
    )
    assert enabled.goodnight_greeting_enabled is True


def test_voice_config_defaults():
    cfg = load_config(BASE)
    assert cfg.voice_enabled is False
    assert cfg.voice_tts_voice == "tide"
    assert cfg.voice_max_chars == 180
    assert cfg.voice_max_seconds == 55.0
    assert cfg.voice_tts_timeout_seconds == 30.0
    assert cfg.voice_gain_db == 30.0
    assert cfg.voice_input_device == "BlackHole 2ch"
    assert cfg.voice_output_device == "Apple Virtual Sound Device"


def test_voice_max_seconds_rejects_over_wechat_limit():
    with pytest.raises(ConfigError):
        load_config({**BASE, "VOICE_MAX_SECONDS": "61"})


def test_style_config_defaults():
    cfg = load_config(BASE)
    assert cfg.style_enabled is True
    assert cfg.style_corpus_dir == "corpus"
    assert cfg.style_dir == "runtime/style"
    assert cfg.style_refresh_days == 7
    assert cfg.style_min_new_messages == 50
    assert cfg.style_corpus_max_chars == 100000
    assert cfg.style_imitate_users == ("DustinQ",)


def test_style_imitate_users_can_be_configured():
    cfg = load_config(
        {**BASE, "STYLE_IMITATE_USERS": " DustinQ , 我看你们熄 "}
    )
    assert cfg.style_imitate_users == ("DustinQ", "我看你们熄")
    cfg_empty = load_config({**BASE, "STYLE_IMITATE_USERS": ""})
    assert cfg_empty.style_imitate_users == ("DustinQ",)


def test_learning_check_seconds_default():
    cfg = load_config(BASE)
    assert cfg.learning_check_seconds == 300


def test_web_search_config_defaults():
    cfg = load_config(BASE)
    assert cfg.web_search_enabled is True
    assert cfg.web_search_max_results == 5
    assert cfg.web_search_timeout_seconds == 8
    assert cfg.web_search_max_rounds == 3
    assert cfg.web_search_provider == "deepseek"
    assert cfg.web_search_fallback_enabled is True
    assert cfg.anysearch_api_key == ""
    assert cfg.anysearch_base_url == "https://api.anysearch.com"
    assert cfg.image_search_enabled is False
    assert cfg.image_search_max_results == 6
    assert cfg.image_search_timeout_seconds == 20
    assert cfg.chat_history_enabled is True
    assert cfg.chat_history_max_hours == 360
    assert cfg.chat_history_max_chars == 8000
    assert cfg.refresh_chat_on_stale is True
    assert cfg.refresh_fallback_chat == "DustinQ"


def test_image_search_config_can_be_enabled():
    cfg = load_config(
        {
            **BASE,
            "IMAGE_SEARCH_ENABLED": "true",
            "IMAGE_SEARCH_MAX_RESULTS": "10",
            "IMAGE_SEARCH_TIMEOUT_SECONDS": "12",
        }
    )
    assert cfg.image_search_enabled is True
    assert cfg.image_search_max_results == 10
    assert cfg.image_search_timeout_seconds == 12
    with pytest.raises(ConfigError):
        load_config({**BASE, "IMAGE_SEARCH_MAX_RESULTS": "11"})


def test_image_rule_config_defaults():
    cfg = load_config(BASE)
    assert cfg.image_rules_enabled is False
    assert cfg.image_soft_daily_limit == 30
    assert cfg.image_soft_cooldown_seconds == 300
    assert cfg.image_soft_rule_cooldown_seconds == 600
    assert cfg.image_soft_local_probability == 0.2
    assert cfg.image_rules_file == "prompts/image_rules.json"
    assert cfg.image_rule_state_file == "runtime/image_rules_state.json"
    assert cfg.local_meme_enabled is False
    assert cfg.local_meme_library_dir == "runtime/meme_library"

    local = load_config(
        {
            **BASE,
            "LOCAL_MEME_ENABLED": "true",
            "LOCAL_MEME_LIBRARY_DIR": "runtime/custom_memes",
        }
    )
    assert local.local_meme_enabled is True
    assert local.local_meme_library_dir == "runtime/custom_memes"


def test_emoji_config_defaults_and_validation():
    cfg = load_config(BASE)
    assert cfg.emoji_enabled is True
    assert cfg.emoji_max_per_reply == 3
    custom = load_config(
        {
            **BASE,
            "EMOJI_ENABLED": "false",
            "EMOJI_MAX_PER_REPLY": "5",
        }
    )
    assert custom.emoji_enabled is False
    assert custom.emoji_max_per_reply == 5
    assert (
        load_config({**BASE, "EMOJI_MAX_PER_REPLY": "0"})
        .emoji_max_per_reply
        == 0
    )
    for value in ("-1", "11", "x"):
        with pytest.raises(ConfigError):
            load_config({**BASE, "EMOJI_MAX_PER_REPLY": value})
    with pytest.raises(ConfigError):
        load_config({**BASE, "EMOJI_ENABLED": "maybe"})


def test_web_search_provider_config():
    cfg = load_config(
        {
            **BASE,
            "WEB_SEARCH_PROVIDER": " Bing ",
            "ANYSEARCH_API_KEY": " as_sk_test ",
            "ANYSEARCH_BASE_URL": "https://api.example.com/",
        }
    )
    assert cfg.web_search_provider == "bing"
    assert cfg.anysearch_api_key == "as_sk_test"
    assert cfg.anysearch_base_url == "https://api.example.com/"
    for provider in ("deepseek", " AnySearch "):
        cfg = load_config(
            {**BASE, "WEB_SEARCH_PROVIDER": provider}
        )
        assert cfg.web_search_provider == provider.strip().lower()
        assert cfg.web_search_fallback_enabled is True
    disabled = load_config(
        {
            **BASE,
            "WEB_SEARCH_PROVIDER": "deepseek",
            "WEB_SEARCH_FALLBACK_ENABLED": "false",
        }
    )
    assert disabled.web_search_fallback_enabled is False
    with pytest.raises(ConfigError):
        load_config({**BASE, "WEB_SEARCH_PROVIDER": "bogus"})
    with pytest.raises(ConfigError):
        load_config(
            {**BASE, "WEB_SEARCH_FALLBACK_ENABLED": "maybe"}
        )


def test_chat_history_config_validation():
    cfg = load_config(
        {
            **BASE,
            "CHAT_HISTORY_ENABLED": "false",
            "CHAT_HISTORY_MAX_HOURS": "72",
            "CHAT_HISTORY_MAX_CHARS": "3000",
        }
    )
    assert cfg.chat_history_enabled is False
    assert cfg.chat_history_max_hours == 72
    assert cfg.chat_history_max_chars == 3000
    for env in (
        {"CHAT_HISTORY_MAX_HOURS": "0"},
        {"CHAT_HISTORY_MAX_HOURS": "361"},
        {"CHAT_HISTORY_MAX_HOURS": "x"},
        {"CHAT_HISTORY_MAX_CHARS": "100"},
        {"CHAT_HISTORY_MAX_CHARS": "8001"},
        {"CHAT_HISTORY_MAX_CHARS": "x"},
        {"CHAT_HISTORY_ENABLED": "maybe"},
    ):
        with pytest.raises(ConfigError):
            load_config({**BASE, **env})


def test_auto_focus_chat_config():
    assert load_config(BASE).auto_focus_chat == ""
    cfg = load_config({**BASE, "AUTO_FOCUS_CHAT": " bot-test "})
    assert cfg.auto_focus_chat == "bot-test"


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
