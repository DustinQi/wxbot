from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    deepseek_api_key: str
    deepseek_model: str
    deepseek_base_url: str
    bot_nickname: str
    bot_nickname_aliases: tuple[str, ...]
    allowed_groups: tuple[str, ...]
    allowed_group_aliases: tuple[str, ...]
    max_history_rounds: int
    expire_minutes: int
    poll_interval_seconds: float
    chat_pane_x_ratio: float
    max_pending_messages: int
    learning_enabled: bool
    learning_store_chat_log: bool
    chat_log_dir: str
    learning_retention_days: int
    learning_max_messages: int
    learning_excluded_members: tuple[str, ...]
    learning_warmup_days: int
    profile_refresh_hours: float
    profile_batch_messages: int
    profile_batch_chars: int
    profile_max_facts: int
    profile_max_chars: int
    profile_runs_per_day: int
    profile_dir: str
    roster_dir: str
    persona_path: str
    prompt_max_chars: int
    style_enabled: bool
    style_corpus_dir: str
    style_dir: str
    style_refresh_days: int
    style_min_new_messages: int
    style_corpus_max_chars: int
    style_imitate_users: tuple[str, ...]
    learning_check_seconds: float
    learning_daily_hour: int
    primary_users: tuple[str, ...]
    member_aliases: tuple[tuple[str, ...], ...]
    member_daily_limit: int
    quota_notice_enabled: bool
    quota_file: str
    quote_mode: str
    quote_fallback_mention: bool
    web_search_enabled: bool
    web_search_max_results: int
    web_search_timeout_seconds: float
    web_search_max_rounds: int
    web_search_provider: str
    web_search_fallback_enabled: bool
    anysearch_api_key: str
    anysearch_base_url: str
    image_search_enabled: bool
    image_search_max_results: int
    image_search_timeout_seconds: float
    image_rules_enabled: bool
    image_soft_daily_limit: int
    image_soft_cooldown_seconds: float
    image_soft_rule_cooldown_seconds: float
    image_soft_local_probability: float
    image_rules_file: str
    image_rule_state_file: str
    local_meme_enabled: bool
    local_meme_library_dir: str
    morning_greeting_enabled: bool
    morning_greeting_file: str
    morning_greeting_state_file: str
    goodnight_greeting_enabled: bool
    goodnight_greeting_state_file: str
    chat_history_enabled: bool
    chat_history_max_hours: int
    chat_history_max_chars: int
    refresh_chat_on_stale: bool
    refresh_fallback_chat: str
    auto_focus_chat: str
    max_reply_chars: int
    emoji_enabled: bool
    emoji_max_per_reply: int
    voice_enabled: bool
    voice_tts_voice: str
    voice_max_chars: int
    voice_max_seconds: float
    voice_tts_timeout_seconds: float
    voice_gain_db: float
    voice_input_device: str
    voice_output_device: str
    send_settle_seconds: float
    debug_save_captures: bool
    capture_dir: str
    capture_keep: int
    capture_max_age_hours: int
    restore_frontmost_app: bool
    restore_clipboard: bool
    error_notice_in_group: bool
    log_level: str
    log_dir: str
    log_message_text: bool


def _required(env: Mapping[str, str], key: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        raise ConfigError(f"缺少必填配置: {key}")
    return value


def _str(env: Mapping[str, str], key: str, default: str) -> str:
    value = env.get(key)
    if value is None or not value.strip():
        return default
    return value.strip()


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or not raw.strip():
        value = default
    else:
        try:
            value = int(raw.strip())
        except ValueError as exc:
            raise ConfigError(f"{key} 必须是整数") from exc
    if value <= 0:
        raise ConfigError(f"{key} 必须为正数")
    return value


def _bounded_int(
    env: Mapping[str, str],
    key: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    raw = env.get(key)
    if raw is None or not raw.strip():
        value = default
    else:
        try:
            value = int(raw.strip())
        except ValueError as exc:
            raise ConfigError(f"{key} 必须是整数") from exc
    if value < minimum or value > maximum:
        raise ConfigError(
            f"{key} 必须在 {minimum}..{maximum} 之间"
        )
    return value


def _float(
    env: Mapping[str, str],
    key: str,
    default: float,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = env.get(key)
    if raw is None or not raw.strip():
        value = default
    else:
        try:
            value = float(raw.strip())
        except ValueError as exc:
            raise ConfigError(f"{key} 必须是数字") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{key} 必须 >= {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{key} 必须 <= {maximum}")
    return value


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in {"true", "1", "yes", "on"}:
        return True
    if value in {"false", "0", "no", "off"}:
        return False
    raise ConfigError(f"{key} 必须是布尔值")


def _list(
    env: Mapping[str, str], key: str, default: str = ""
) -> tuple[str, ...]:
    raw = env.get(key, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _alias_groups(
    env: Mapping[str, str], key: str
) -> tuple[tuple[str, ...], ...]:
    raw = env.get(key, "")
    groups: list[tuple[str, ...]] = []
    seen: set[str] = set()
    for part in raw.replace("；", ";").split(";"):
        names = tuple(
            name.strip()
            for name in part.replace("，", ",").split(",")
            if name.strip()
        )
        names = tuple(dict.fromkeys(names))
        if not names:
            continue
        if len(names) < 2:
            raise ConfigError(
                f"{key} 每组至少需要两个名字，用逗号分隔"
            )
        duplicate = seen.intersection(names)
        if duplicate:
            raise ConfigError(
                f"{key} 同一个名字不能出现在多组: "
                + "、".join(sorted(duplicate))
            )
        seen.update(names)
        groups.append(names)
    return tuple(groups)


def load_config(env: Mapping[str, str]) -> Config:
    deepseek_api_key = _required(env, "DEEPSEEK_API_KEY")
    bot_nickname = _required(env, "BOT_NICKNAME")
    allowed_groups = _list(env, "ALLOWED_GROUPS")
    if not allowed_groups:
        raise ConfigError("ALLOWED_GROUPS 至少需要一个群名")
    primary_users = _list(env, "PRIMARY_USERS")
    if not primary_users:
        raise ConfigError("PRIMARY_USERS 至少需要一个昵称")
    quote_mode = _str(env, "QUOTE_MODE", "native").lower()
    if quote_mode not in {"native", "text", "off"}:
        raise ConfigError("QUOTE_MODE 必须是 native/text/off")
    web_search_provider = _str(
        env, "WEB_SEARCH_PROVIDER", "deepseek"
    ).lower()
    if web_search_provider not in {"deepseek", "anysearch", "bing"}:
        raise ConfigError(
            "WEB_SEARCH_PROVIDER 必须是 deepseek/anysearch/bing"
        )

    return Config(
        deepseek_api_key=deepseek_api_key,
        deepseek_model=_str(env, "DEEPSEEK_MODEL", "deepseek-chat"),
        deepseek_base_url=_str(env, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        bot_nickname=bot_nickname,
        bot_nickname_aliases=_list(env, "BOT_NICKNAME_ALIASES"),
        allowed_groups=allowed_groups,
        allowed_group_aliases=_list(env, "ALLOWED_GROUP_ALIASES"),
        max_history_rounds=_int(env, "MAX_HISTORY_ROUNDS", 12),
        expire_minutes=_int(env, "EXPIRE_MINUTES", 30),
        poll_interval_seconds=_float(env, "POLL_INTERVAL_SECONDS", 1.2, minimum=0.1),
        chat_pane_x_ratio=_float(
            env, "CHAT_PANE_X_RATIO", 0.32, minimum=0.05, maximum=0.95
        ),
        max_pending_messages=_int(env, "MAX_PENDING_MESSAGES", 10),
        learning_enabled=_bool(env, "LEARNING_ENABLED", True),
        learning_store_chat_log=_bool(
            env, "LEARNING_STORE_CHAT_LOG", True
        ),
        chat_log_dir=_str(env, "CHAT_LOG_DIR", "runtime/chat_log"),
        learning_retention_days=_int(env, "LEARNING_RETENTION_DAYS", 15),
        learning_max_messages=_int(env, "LEARNING_MAX_MESSAGES", 200000),
        learning_excluded_members=_list(env, "LEARNING_EXCLUDED_MEMBERS"),
        learning_warmup_days=_int(env, "LEARNING_WARMUP_DAYS", 3),
        profile_refresh_hours=_float(
            env, "PROFILE_REFRESH_HOURS", 24.0, minimum=0.0
        ),
        profile_batch_messages=_int(
            env, "PROFILE_BATCH_MESSAGES", 200
        ),
        profile_batch_chars=_int(env, "PROFILE_BATCH_CHARS", 40000),
        profile_max_facts=_int(env, "PROFILE_MAX_FACTS", 50),
        profile_max_chars=_int(env, "PROFILE_MAX_CHARS", 2000),
        profile_runs_per_day=_int(env, "PROFILE_RUNS_PER_DAY", 3),
        profile_dir=_str(env, "PROFILE_DIR", "runtime/profiles"),
        roster_dir=_str(env, "ROSTER_DIR", "runtime/rosters"),
        persona_path=_str(
            env, "PERSONA_PATH", "prompts/persona.md"
        ),
        prompt_max_chars=_int(env, "PROMPT_MAX_CHARS", 7500),
        style_enabled=_bool(env, "STYLE_ENABLED", True),
        style_corpus_dir=_str(env, "STYLE_CORPUS_DIR", "corpus"),
        style_dir=_str(env, "STYLE_DIR", "runtime/style"),
        style_refresh_days=_int(env, "STYLE_REFRESH_DAYS", 7),
        style_min_new_messages=_int(
            env, "STYLE_MIN_NEW_MESSAGES", 50
        ),
        style_corpus_max_chars=_int(
            env, "STYLE_CORPUS_MAX_CHARS", 100000
        ),
        style_imitate_users=(
            _list(env, "STYLE_IMITATE_USERS", "DustinQ")
            or ("DustinQ",)
        ),
        learning_check_seconds=_float(
            env, "LEARNING_CHECK_SECONDS", 300.0, minimum=1.0
        ),
        learning_daily_hour=_bounded_int(
            env, "LEARNING_DAILY_HOUR", 0, minimum=0, maximum=23
        ),
        primary_users=primary_users,
        member_aliases=_alias_groups(env, "MEMBER_ALIASES"),
        member_daily_limit=_int(env, "MEMBER_DAILY_LIMIT", 50),
        quota_notice_enabled=_bool(env, "QUOTA_NOTICE_ENABLED", True),
        quota_file=_str(env, "QUOTA_FILE", "runtime/quota.json"),
        quote_mode=quote_mode,
        quote_fallback_mention=_bool(
            env, "QUOTE_FALLBACK_MENTION", True
        ),
        web_search_enabled=_bool(env, "WEB_SEARCH_ENABLED", True),
        web_search_max_results=_int(
            env, "WEB_SEARCH_MAX_RESULTS", 5
        ),
        web_search_timeout_seconds=_float(
            env, "WEB_SEARCH_TIMEOUT_SECONDS", 8.0, minimum=1.0
        ),
        web_search_max_rounds=_int(env, "WEB_SEARCH_MAX_ROUNDS", 3),
        web_search_provider=web_search_provider,
        web_search_fallback_enabled=_bool(
            env, "WEB_SEARCH_FALLBACK_ENABLED", True
        ),
        anysearch_api_key=_str(env, "ANYSEARCH_API_KEY", ""),
        anysearch_base_url=_str(
            env, "ANYSEARCH_BASE_URL", "https://api.anysearch.com"
        ),
        image_search_enabled=_bool(
            env, "IMAGE_SEARCH_ENABLED", False
        ),
        image_search_max_results=_bounded_int(
            env,
            "IMAGE_SEARCH_MAX_RESULTS",
            6,
            minimum=1,
            maximum=10,
        ),
        image_search_timeout_seconds=_float(
            env, "IMAGE_SEARCH_TIMEOUT_SECONDS", 20.0, minimum=1.0
        ),
        image_rules_enabled=_bool(
            env, "IMAGE_RULES_ENABLED", False
        ),
        image_soft_daily_limit=_int(
            env, "IMAGE_SOFT_DAILY_LIMIT", 30
        ),
        image_soft_cooldown_seconds=_float(
            env,
            "IMAGE_SOFT_COOLDOWN_SECONDS",
            300.0,
            minimum=0.0,
        ),
        image_soft_rule_cooldown_seconds=_float(
            env,
            "IMAGE_SOFT_RULE_COOLDOWN_SECONDS",
            600.0,
            minimum=0.0,
        ),
        image_soft_local_probability=_float(
            env,
            "IMAGE_SOFT_LOCAL_PROBABILITY",
            0.2,
            minimum=0.0,
            maximum=1.0,
        ),
        image_rules_file=_str(
            env, "IMAGE_RULES_FILE", "prompts/image_rules.json"
        ),
        image_rule_state_file=_str(
            env,
            "IMAGE_RULE_STATE_FILE",
            "runtime/image_rules_state.json",
        ),
        local_meme_enabled=_bool(
            env, "LOCAL_MEME_ENABLED", False
        ),
        local_meme_library_dir=_str(
            env, "LOCAL_MEME_LIBRARY_DIR", "runtime/meme_library"
        ),
        morning_greeting_enabled=_bool(
            env, "MORNING_GREETING_ENABLED", False
        ),
        morning_greeting_file=_str(
            env,
            "MORNING_GREETING_FILE",
            "prompts/morning_greeting.json",
        ),
        morning_greeting_state_file=_str(
            env,
            "MORNING_GREETING_STATE_FILE",
            "runtime/morning_greeting_state.json",
        ),
        goodnight_greeting_enabled=_bool(
            env, "GOODNIGHT_GREETING_ENABLED", False
        ),
        goodnight_greeting_state_file=_str(
            env,
            "GOODNIGHT_GREETING_STATE_FILE",
            "runtime/goodnight_greeting_state.json",
        ),
        chat_history_enabled=_bool(
            env, "CHAT_HISTORY_ENABLED", True
        ),
        chat_history_max_hours=_bounded_int(
            env, "CHAT_HISTORY_MAX_HOURS", 360, minimum=1, maximum=360
        ),
        chat_history_max_chars=_bounded_int(
            env, "CHAT_HISTORY_MAX_CHARS", 8000, minimum=200, maximum=8000
        ),
        refresh_chat_on_stale=_bool(
            env, "REFRESH_CHAT_ON_STALE", True
        ),
        refresh_fallback_chat=_str(
            env, "REFRESH_FALLBACK_CHAT", "DustinQ"
        ),
        auto_focus_chat=_str(env, "AUTO_FOCUS_CHAT", ""),
        max_reply_chars=_int(env, "MAX_REPLY_CHARS", 800),
        emoji_enabled=_bool(env, "EMOJI_ENABLED", True),
        emoji_max_per_reply=_bounded_int(
            env, "EMOJI_MAX_PER_REPLY", 3, minimum=0, maximum=10
        ),
        voice_enabled=_bool(env, "VOICE_ENABLED", False),
        voice_tts_voice=_str(env, "VOICE_TTS_VOICE", "tide"),
        voice_max_chars=_int(env, "VOICE_MAX_CHARS", 180),
        voice_max_seconds=_float(
            env, "VOICE_MAX_SECONDS", 55.0, minimum=1.0, maximum=60.0
        ),
        voice_tts_timeout_seconds=_float(
            env,
            "VOICE_TTS_TIMEOUT_SECONDS",
            30.0,
            minimum=1.0,
            maximum=120.0,
        ),
        voice_gain_db=_float(
            env, "VOICE_GAIN_DB", 30.0, minimum=0.0, maximum=60.0
        ),
        voice_input_device=_str(
            env, "VOICE_INPUT_DEVICE", "BlackHole 2ch"
        ),
        voice_output_device=_str(
            env, "VOICE_OUTPUT_DEVICE", "Apple Virtual Sound Device"
        ),
        send_settle_seconds=_float(env, "SEND_SETTLE_SECONDS", 0.8, minimum=0.0),
        debug_save_captures=_bool(env, "DEBUG_SAVE_CAPTURES", False),
        capture_dir=_str(env, "CAPTURE_DIR", "runtime/captures"),
        capture_keep=_int(env, "CAPTURE_KEEP", 20),
        capture_max_age_hours=_int(env, "CAPTURE_MAX_AGE_HOURS", 24),
        restore_frontmost_app=_bool(env, "RESTORE_FRONTMOST_APP", False),
        restore_clipboard=_bool(env, "RESTORE_CLIPBOARD", False),
        error_notice_in_group=_bool(env, "ERROR_NOTICE_IN_GROUP", True),
        log_level=_str(env, "LOG_LEVEL", "INFO"),
        log_dir=_str(env, "LOG_DIR", "logs"),
        log_message_text=_bool(env, "LOG_MESSAGE_TEXT", True),
    )
