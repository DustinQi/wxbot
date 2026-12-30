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


def test_build_monitor_wires_web_search_gate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {**BASE, "LEARNING_ENABLED": "false"}
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    assert chat._web_search_gate is not None
    disabled = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "WEB_SEARCH_ENABLED": "false",
        }
    )
    disabled_monitor, _ = build_monitor(
        disabled, logging.getLogger("test")
    )
    assert disabled_monitor._deps.chat._web_search_gate is None


def test_build_monitor_wires_image_search_when_enabled(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "IMAGE_SEARCH_ENABLED": "true",
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._deps.image_search is not None
    assert monitor._runtime._image_search is monitor._deps.image_search

    disabled = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
        }
    )
    disabled_monitor, _ = build_monitor(
        disabled, logging.getLogger("test")
    )
    assert disabled_monitor._deps.image_search is None


def test_build_monitor_wires_image_rule_gate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "IMAGE_SEARCH_ENABLED": "true",
            "IMAGE_RULES_ENABLED": "true",
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    gate = monitor._deps.image_rules
    assert gate is not None
    assert monitor._runtime._image_rules is gate
    assert gate._daily_limit == 30
    assert gate._cooldown_seconds == 300
    assert gate._rule_cooldown_seconds == 600


def test_build_monitor_wires_gif_drag_sender(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {**BASE, "LEARNING_ENABLED": "false"}
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    assert callable(monitor._deps.sender._deps.drag_file)


def test_send_failure_evidence_saver_writes_json_sidecar(
    tmp_path, monkeypatch
):
    import json

    import app as app_module
    from bridge.models import OcrRow

    monkeypatch.chdir(tmp_path)
    config = load_config(
        {**BASE, "LEARNING_ENABLED": "false"}
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    saver = monitor._deps.sender._deps.save_failure_evidence
    assert callable(saver)

    def fake_save(image, capture_dir):
        path = tmp_path / "failure.png"
        path.write_bytes(b"png")
        return str(path)

    monkeypatch.setattr(app_module, "save_debug_capture", fake_save)
    monkeypatch.setattr(app_module, "image_size", lambda image: (1760, 1280))
    rows = [OcrRow("发送", 1635.0, 1197.0, 53.0, 30.0)]
    saved = saver(object(), rows, "send_button_not_found", "回复")

    assert saved == str(tmp_path / "failure.png")
    payload = json.loads(
        (tmp_path / "failure.json").read_text(encoding="utf-8")
    )
    assert payload["reason"] == "send_button_not_found"
    assert payload["reply"] == "回复"
    assert payload["ocr_rows"][0]["text"] == "发送"


def test_build_monitor_wires_local_meme_library_when_enabled(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    library = tmp_path / "library"
    (library / "files").mkdir(parents=True)
    image = library / "files" / "meme.jpg"
    image.write_bytes(b"meme")
    (library / "library.json").write_text(
        '{"memes": [{"path": "files/meme.jpg", '
        '"pack_id": "p", "pack_name": "pack", "tag": "happy", '
        '"caption": "test", "keywords": "test"}]}',
        encoding="utf-8",
    )
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "LOCAL_MEME_ENABLED": "true",
            "LOCAL_MEME_LIBRARY_DIR": str(library),
            "IMAGE_RULES_ENABLED": "true",
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._deps.local_memes is monitor._runtime._local_memes
    assert monitor._deps.local_memes.count == 1
    assert monitor._deps.image_search is None
    assert monitor._deps.image_rules is not None

    disabled = load_config(
        {**BASE, "LEARNING_ENABLED": "false"}
    )
    disabled_monitor, _ = build_monitor(
        disabled, logging.getLogger("test")
    )
    assert disabled_monitor._deps.local_memes is None


def test_build_monitor_wires_web_search_provider(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "WEB_SEARCH_PROVIDER": "bing",
            "ANYSEARCH_API_KEY": "as_sk_test",
            "ANYSEARCH_BASE_URL": "https://api.example.com",
        }
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    router = chat._client._tool_executor.__self__
    web = router._web
    assert web._provider == "bing"
    assert web._anysearch_api_key == "as_sk_test"
    assert web._anysearch_base_url == "https://api.example.com"


def test_build_monitor_defaults_to_native_deepseek_with_legacy_fallback(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    assert chat._native_web_tools_enabled is True
    assert chat._native_web_fallback_enabled is True
    assert callable(getattr(chat._client, "reply_native_web", None))
    router = chat._client._tool_executor.__self__
    assert router._web._provider == "anysearch"
    assert chat._prompt_builder._native_web_tools_enabled is True
    prompt = chat._prompt_builder.build("bot-test", "DustinQ")
    assert "deepseek_web_search" in prompt
    assert "deepseek_read_url" in prompt


def test_build_monitor_native_provider_can_disable_fallback(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "WEB_SEARCH_FALLBACK_ENABLED": "false",
        }
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    assert chat._native_web_tools_enabled is True
    assert chat._native_web_fallback_enabled is False
    router = chat._client._tool_executor.__self__
    assert router._web._provider == "anysearch"


def test_build_monitor_legacy_provider_skips_native_tools(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "WEB_SEARCH_PROVIDER": "anysearch",
        }
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    assert chat._native_web_tools_enabled is False
    router = chat._client._tool_executor.__self__
    assert router._web._provider == "anysearch"
    prompt = chat._prompt_builder.build("bot-test", "DustinQ")
    assert "deepseek_read_url" not in prompt
    assert "web_search" in prompt


def test_build_monitor_wires_emoji_settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "EMOJI_MAX_PER_REPLY": "2",
        }
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    assert chat._emoji_enabled is True
    assert chat._emoji_max_per_reply == 2
    assert chat._prompt_builder._emoji_enabled is True
    assert chat._prompt_builder._emoji_max_per_reply == 2
    prompt = chat._prompt_builder.build("bot-test", "DustinQ")
    assert "整条回复合计最多 2 个" in prompt
    assert "[微笑][捂脸][旺柴]" in prompt

    disabled = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "EMOJI_ENABLED": "false",
        }
    )
    disabled_monitor, _ = build_monitor(
        disabled, logging.getLogger("test")
    )
    disabled_chat = disabled_monitor._deps.chat
    assert disabled_chat._emoji_enabled is False
    disabled_prompt = disabled_chat._prompt_builder.build(
        "bot-test", "DustinQ"
    )
    assert "不要使用任何 Unicode emoji 或微信内置黄脸代码" in disabled_prompt


def test_build_monitor_wires_chat_history_tool(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "true",
            "CHAT_HISTORY_MAX_HOURS": "12",
        }
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    schemas = chat._client._tool_schemas
    history = [
        schema
        for schema in schemas
        if schema["function"]["name"] == "get_chat_history"
    ]
    assert len(history) == 1
    hours_desc = history[0]["function"]["parameters"][
        "properties"
    ]["hours"]["description"]
    assert "12" in hours_desc
    names = {
        schema["function"]["name"] for schema in schemas
    }
    assert {
        "get_chat_history",
        "search_chat_history",
        "get_chat_context",
    } <= names
    prompt = chat._prompt_builder.build("bot-test", "DustinQ")
    assert "get_chat_history" in prompt
    assert "search_chat_history" in prompt
    assert "get_chat_context" in prompt


def test_build_monitor_omits_chat_history_when_disabled(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {**BASE, "LEARNING_ENABLED": "true", "CHAT_HISTORY_ENABLED": "false"}
    )
    monitor, _ = build_monitor(
        config, logging.getLogger("test")
    )
    chat = monitor._deps.chat
    names = {
        schema["function"]["name"]
        for schema in chat._client._tool_schemas
    }
    assert "get_chat_history" not in names
    assert "search_chat_history" not in names
    assert "get_chat_context" not in names
    prompt = chat._prompt_builder.build("bot-test", "DustinQ")
    assert "get_chat_history" not in prompt
    assert "search_chat_history" not in prompt
    assert "get_chat_context" not in prompt


def test_build_monitor_wires_morning_greeting_when_enabled(
    tmp_path, monkeypatch
):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "MORNING_GREETING_ENABLED": "true",
            "MORNING_GREETING_FILE": str(
                root / "prompts" / "morning_greeting.json"
            ),
            "MORNING_GREETING_STATE_FILE": str(
                tmp_path / "morning_state.json"
            ),
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._runtime._morning_greeting is not None
    assert (
        monitor._runtime._morning_greeting
        is monitor._deps.morning_greeting
    )


def test_build_monitor_omits_morning_greeting_by_default(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._runtime._morning_greeting is None


def test_build_monitor_wires_goodnight_greeting_when_enabled(
    tmp_path, monkeypatch
):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "GOODNIGHT_GREETING_ENABLED": "true",
            "MORNING_GREETING_FILE": str(
                root / "prompts" / "morning_greeting.json"
            ),
            "GOODNIGHT_GREETING_STATE_FILE": str(
                tmp_path / "goodnight_state.json"
            ),
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._runtime._goodnight_greeting is not None
    assert (
        monitor._runtime._goodnight_greeting
        is monitor._deps.goodnight_greeting
    )
    assert monitor._runtime._morning_greeting is None


def test_build_monitor_omits_goodnight_greeting_by_default(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._runtime._goodnight_greeting is None


def test_switch_chat_and_back_clicks_fallback_then_group(monkeypatch):
    import app as app_module
    from bridge.models import OcrRow
    from bridge.window import WindowInfo

    class FakeImage:
        def __init__(self, rows):
            self.rows = rows

    window = WindowInfo(1, 0.0, 0.0, 880.0, 640.0)
    rows = [
        OcrRow("bot-test（2）", 697, 42, 163, 30),
        OcrRow("bot-test", 235, 137, 110, 27),
        OcrRow("DustinQ", 235, 526, 107, 28),
    ]
    captures = iter([FakeImage(rows), FakeImage(rows)])
    clicks = []
    monkeypatch.setattr(
        app_module, "find_wechat_window", lambda: window
    )
    monkeypatch.setattr(app_module, "activate_wechat", lambda: None)
    monkeypatch.setattr(
        app_module, "set_minimized", lambda window, flag: None
    )
    monkeypatch.setattr(
        app_module,
        "capture_region_image",
        lambda *args: next(captures),
    )
    monkeypatch.setattr(app_module, "recognize", lambda image: image.rows)
    monkeypatch.setattr(
        app_module, "image_size", lambda image: (1760, 1280)
    )
    monkeypatch.setattr(
        app_module, "click_at", lambda x, y: clicks.append((x, y))
    )
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)

    assert app_module.switch_chat_and_back("DustinQ", 0.32) is True
    assert len(clicks) == 2
    assert clicks[0] == pytest.approx((144.25, 270.0))
    assert clicks[1] == pytest.approx((145.0, 75.25))


def test_switch_chat_and_back_skips_when_fallback_missing(monkeypatch):
    import app as app_module
    from bridge.models import OcrRow
    from bridge.window import WindowInfo

    class FakeImage:
        def __init__(self, rows):
            self.rows = rows

    window = WindowInfo(1, 0.0, 0.0, 880.0, 640.0)
    rows = [
        OcrRow("bot-test（2）", 697, 42, 163, 30),
        OcrRow("bot-test", 235, 137, 110, 27),
    ]
    clicks = []
    monkeypatch.setattr(app_module, "find_wechat_window", lambda: window)
    monkeypatch.setattr(app_module, "activate_wechat", lambda: None)
    monkeypatch.setattr(
        app_module, "set_minimized", lambda window, flag: None
    )
    monkeypatch.setattr(
        app_module,
        "capture_region_image",
        lambda *args: FakeImage(rows),
    )
    monkeypatch.setattr(app_module, "recognize", lambda image: image.rows)
    monkeypatch.setattr(
        app_module, "image_size", lambda image: (1760, 1280)
    )
    monkeypatch.setattr(
        app_module, "click_at", lambda x, y: clicks.append((x, y))
    )
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)

    assert app_module.switch_chat_and_back("DustinQ", 0.32) is False
    assert clicks == []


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


def test_persona_and_system_prompt_files_have_full_persona():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    persona = (root / "prompts" / "persona.md").read_text(encoding="utf-8")
    system = (root / "prompts" / "system.md").read_text(encoding="utf-8")
    assert "<待补充" not in persona
    for token in (
        "1992",
        "诗人",
        "马尔克斯",
        "莫言",
        "余华",
        "柳永",
        "辛弃疾",
        "万能青年旅店",
        "Coldplay",
        "棱镜",
        "莫奈",
        "印象派",
        "唱、跳、rap、篮球",
        "埃利斯顿商学院",
        "流行语",
        "王阳明",
        "达芬奇",
        "天文地理",
        "女人的心",
        "毒舌",
        "独立",
        "拉进群",
        "从小一起长大",
        "潜移默化",
        "真实身世",
        "父母",
        "出生地",
        "传道授业解惑",
        "我看你们熄",
    ):
        assert token in persona or token in system
    assert "承认自己是 AI 助手" not in persona
    assert "不冒充大号" not in persona
    assert "六耳猕猴" not in persona
    assert "六耳猕猴" not in system
    assert "家庭群里的 AI 助手" not in system
    assert "智能助手" not in system


def test_focus_chat_clicks_sidebar_row(monkeypatch):
    import app as app_module
    from bridge.models import OcrRow
    from bridge.window import WindowInfo

    class FakeImage:
        def __init__(self, rows):
            self.rows = rows

    window = WindowInfo(1, 0.0, 0.0, 880.0, 640.0)
    rows = [
        OcrRow("bot-test2", 235, 400, 110, 27),
        OcrRow("bot-test", 235, 137, 110, 27),
    ]
    clicks = []
    monkeypatch.setattr(app_module, "find_wechat_window", lambda: window)
    monkeypatch.setattr(app_module, "activate_wechat", lambda: None)
    monkeypatch.setattr(
        app_module, "set_minimized", lambda window, flag: None
    )
    monkeypatch.setattr(
        app_module,
        "capture_region_image",
        lambda *args: FakeImage(rows),
    )
    monkeypatch.setattr(app_module, "recognize", lambda image: image.rows)
    monkeypatch.setattr(
        app_module, "image_size", lambda image: (1760, 1280)
    )
    monkeypatch.setattr(
        app_module, "click_at", lambda x, y: clicks.append((x, y))
    )
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)

    assert app_module.focus_chat("bot-test", 0.32) is True
    assert len(clicks) == 1
    assert clicks[0] == pytest.approx((145.0, 75.25))


def test_focus_chat_returns_false_when_target_missing(monkeypatch):
    import app as app_module
    from bridge.models import OcrRow
    from bridge.window import WindowInfo

    class FakeImage:
        def __init__(self, rows):
            self.rows = rows

    window = WindowInfo(1, 0.0, 0.0, 880.0, 640.0)
    rows = [OcrRow("bot-test2", 235, 400, 110, 27)]
    clicks = []
    monkeypatch.setattr(app_module, "find_wechat_window", lambda: window)
    monkeypatch.setattr(app_module, "activate_wechat", lambda: None)
    monkeypatch.setattr(
        app_module, "set_minimized", lambda window, flag: None
    )
    monkeypatch.setattr(
        app_module,
        "capture_region_image",
        lambda *args: FakeImage(rows),
    )
    monkeypatch.setattr(app_module, "recognize", lambda image: image.rows)
    monkeypatch.setattr(
        app_module, "image_size", lambda image: (1760, 1280)
    )
    monkeypatch.setattr(
        app_module, "click_at", lambda x, y: clicks.append((x, y))
    )
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)

    assert app_module.focus_chat("bot-test", 0.32) is False
    assert clicks == []


def test_build_monitor_wires_auto_focus_chat(tmp_path, monkeypatch):
    import app as app_module

    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "AUTO_FOCUS_CHAT": "bot-test",
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    calls = []
    monkeypatch.setattr(
        app_module,
        "focus_chat",
        lambda target, ratio, logger=None: calls.append(
            (target, ratio)
        )
        or True,
    )
    assert monitor._transport._focus_chat() is True
    assert calls == [("bot-test", 0.32)]


def test_build_monitor_disables_auto_focus_when_unset(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert monitor._transport._focus_chat is None


def test_build_monitor_wires_quote_resolver_and_row_checker(tmp_path, monkeypatch):
    import app as app_module

    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    assert isinstance(monitor._transport._quote_resolver, app_module.QuoteResolver)
    assert monitor._transport._quote_row_checker is app_module.build_quote_row_checker


def test_build_monitor_wires_sender_canonicalization(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config({**BASE, "LEARNING_ENABLED": "false"})
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    resolve = monitor._transport._sender_resolver
    assert resolve is not None
    assert resolve("bot-test", "DustinO") == "DustinQ"
    assert resolve("bot-test", "陌生人") == "陌生人"
    known_sender_names = (
        monitor._transport._known_sender_names
    )
    assert known_sender_names is not None
    assert "DustinQ" in known_sender_names("bot-test")


def test_build_monitor_unifies_configured_member_aliases(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    config = load_config(
        {
            **BASE,
            "LEARNING_ENABLED": "false",
            "MEMBER_ALIASES": "DustinQ,我看你们熄",
        }
    )
    monitor, _ = build_monitor(config, logging.getLogger("test"))
    resolve = monitor._transport._sender_resolver
    assert resolve is not None
    assert resolve("bot-test", "我看你们熄") == "DustinQ"
    assert resolve("bot-test", "我看你们熄。") == "DustinQ"
    assert resolve("bot-test", "DustinO") == "DustinQ"
