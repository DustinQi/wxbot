from __future__ import annotations

from dataclasses import dataclass

from core.deepseek import DeepSeekError
from core.memory import GroupMemory

ERROR_NOTICE = "AI 暂时不可用，请稍后再试"


@dataclass(frozen=True)
class ChatResult:
    reply: str | None
    error: str | None = None


class ChatService:
    def __init__(
        self,
        client,
        memory: GroupMemory,
        system_prompt: str,
        error_notice_in_group: bool = True,
    ) -> None:
        self._client = client
        self._memory = memory
        self._system_prompt = system_prompt
        self._error_notice_in_group = error_notice_in_group

    def handle_group_message(
        self, group: str, sender: str, text: str
    ) -> ChatResult:
        self._memory.clear_if_expired(group)
        self._memory.append_user(group, sender, text)
        messages = [{"role": "system", "content": self._system_prompt}]
        messages.extend(self._memory.get_messages(group))

        try:
            reply = self._client.reply(messages)
        except DeepSeekError as exc:
            return ChatResult(
                reply=ERROR_NOTICE if self._error_notice_in_group else None,
                error=str(exc),
            )

        self._memory.append_assistant(group, reply)
        return ChatResult(reply=reply)
