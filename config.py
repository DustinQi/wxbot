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
    max_reply_chars: int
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


def _list(env: Mapping[str, str], key: str) -> tuple[str, ...]:
    raw = env.get(key, "")
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def load_config(env: Mapping[str, str]) -> Config:
    deepseek_api_key = _required(env, "DEEPSEEK_API_KEY")
    bot_nickname = _required(env, "BOT_NICKNAME")
    allowed_groups = _list(env, "ALLOWED_GROUPS")
    if not allowed_groups:
        raise ConfigError("ALLOWED_GROUPS 至少需要一个群名")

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
            env, "CHAT_PANE_X_RATIO", 0.34, minimum=0.05, maximum=0.95
        ),
        max_pending_messages=_int(env, "MAX_PENDING_MESSAGES", 10),
        max_reply_chars=_int(env, "MAX_REPLY_CHARS", 800),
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
