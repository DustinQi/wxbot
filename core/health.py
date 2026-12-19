from __future__ import annotations

from bridge.layout import group_allowed


def health_error(
    *,
    network_ok: bool,
    bot_running: bool,
    window_found: bool,
    row_count: int,
    group_title: str,
    allowed_groups: tuple[str, ...],
    allowed_aliases: tuple[str, ...],
) -> str | None:
    if not network_ok:
        return "guest network unavailable"
    if not bot_running:
        return "wxbot process not running"
    if not window_found:
        return "WeChat window not found"
    if row_count <= 0:
        return "OCR returned no rows"
    if not group_allowed(group_title, allowed_groups, allowed_aliases):
        return f"chat pane not on whitelisted group: {group_title!r}"
    return None
