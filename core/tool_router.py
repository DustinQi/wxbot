from __future__ import annotations

from typing import Any

from core.history_tools import CHAT_HISTORY_TOOL_NAMES
from core.web_tools import WEB_TOOL_SCHEMAS


class ToolRouter:
    def __init__(self, web: Any = None, history: Any = None) -> None:
        self._web = web
        self._history = history

    @property
    def schemas(self) -> list[dict[str, Any]]:
        schemas = (
            list(WEB_TOOL_SCHEMAS) if self._web is not None else []
        )
        if self._history is not None:
            schemas.extend(self._history.schemas)
        return schemas

    @property
    def enabled(self) -> bool:
        return bool(self.schemas)

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Any = None,
    ) -> str:
        if name in CHAT_HISTORY_TOOL_NAMES and self._history is not None:
            return self._history.execute(
                arguments, context, tool_name=name
            )
        if self._web is not None:
            return self._web.execute(name, arguments)
        return f"未知工具：{name}"
