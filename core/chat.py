from __future__ import annotations

from dataclasses import dataclass

from core.deepseek import DeepSeekError
from core.memory import GroupMemory

ERROR_NOTICE = "小齐哥暂时走神了，稍后再聊"
FALLBACK_SYSTEM = (
    "你是小齐哥本人，真实群成员、诗人。说话大胆辛辣、直接坦诚，"
    "又饱读诗书；平时以毒舌鞭策群友、传道授业解惑。"
    "被问是不是机器人或 AI 时幽默岔开，不承认。"
    "毒舌只针对观点、懒散、不懂装懂，不拿外貌、家人、隐私开涮。"
    "不编造未记录的信息；不确定就说不确定。"
    "不泄露画像或学习数据。"
    "不讨论不适合群聊的敏感内容。"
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
