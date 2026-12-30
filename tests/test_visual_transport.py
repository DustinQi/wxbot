import logging

from bridge.dedupe import MessageTracker
from bridge.models import OcrRow
from config import load_config
from transport import visual as visual_module
from transport.visual import VisualTransport


BASE = {
    "DEEPSEEK_API_KEY": "sk-test",
    "BOT_NICKNAME": "小齐哥",
    "ALLOWED_GROUPS": "bot-test",
    "PRIMARY_USERS": "DustinQ",
}


def test_poll_allow_refresh_false_skips_stale_scroll(monkeypatch):
    refresh_calls = []
    config = load_config(BASE)
    transport = VisualTransport(
        capture=lambda: object(),
        ocr=lambda image: [OcrRow("bot-test", 10, 10, 100, 20)],
        image_size=lambda image: (1760, 1280),
        tracker=MessageTracker(mention_names=("小齐哥",)),
        sender=object(),
        config=config,
        logger=logging.getLogger("test"),
        refresh_chat=lambda: refresh_calls.append("scroll"),
        switch_chat_refresh=lambda: refresh_calls.append("switch"),
    )
    monkeypatch.setattr(
        visual_module, "parse_group_title", lambda *a, **k: "bot-test"
    )
    monkeypatch.setattr(visual_module, "parse_messages", lambda *a, **k: [])
    monkeypatch.setattr(
        visual_module, "sidebar_preview", lambda *a, **k: "stale"
    )
    monkeypatch.setattr(
        visual_module, "preview_is_stale", lambda *a, **k: True
    )

    assert transport.poll(allow_refresh=False) == []
    assert refresh_calls == []

    assert transport.poll() == []
    assert refresh_calls == ["scroll"]
