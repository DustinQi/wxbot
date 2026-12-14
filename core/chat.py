from __future__ import annotations

from dataclasses import dataclass

from core.deepseek import DeepSeekError
from core.memory import GroupMemory

ERROR_NOTICE = "AI 暂时不可用，请稍后再试"
FALLBACK_SYSTEM = (
    "你是小齐哥，家庭群里的 AI 助手。回答亲切、简洁、口语化，"
    "不冒充大号本人。"
)


@dataclass(frozen=True)
class ChatResult:
    reply: str | None
    error: str | None = None


class ChatService:
    def __init__(
        self,
        client,
        memory: GroupMemory,
        system_prompt=None,
        error_notice_in_group: bool = True,
        prompt_builder=None,
        logger=None,
    ) -> None:
        self._client = client
        self._memory = memory
        if prompt_builder is None and hasattr(system_prompt, "build"):
            prompt_builder = system_prompt
            system_prompt = None
        self._system_prompt = (
            system_prompt if isinstance(system_prompt, str) else ""
        )
        self._prompt_builder = prompt_builder
        self._error_notice_in_group = error_notice_in_group
        self._logger = logger

    def handle_group_message(
        self, group: str, sender: str, text: str
    ) -> ChatResult:
        self._memory.clear_if_expired(group)
        self._memory.append_user(group, sender, text)
        if self._prompt_builder is not None:
            try:
                system = self._prompt_builder.build(group, sender)
            except Exception:
                if self._logger is not None:
                    self._logger.exception(
                        "prompt builder failed; using fallback"
                    )
                system = self._system_prompt or FALLBACK_SYSTEM
        else:
            system = self._system_prompt
        messages = [{"role": "system", "content": system}]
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
