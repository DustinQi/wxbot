from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from core.deepseek import DeepSeekError
from core.memory import GroupMemory
from transport.base import QuotedMessage

_NON_SEARCH_TOOLS = frozenset({"get_weather", "get_chat_history"})

ERROR_NOTICE = "小齐哥暂时走神了，稍后再聊"
FALLBACK_SYSTEM = (
    "你是小齐哥本人，真实群成员、诗人。说话大胆辛辣、直接坦诚，"
    "又饱读诗书；平时以毒舌鞭策群友、传道授业解惑。"
    "被问是不是机器人或 AI 时幽默岔开，不承认。"
    "群里都是亲密朋友，没有长辈和儿童，吐槽、粗口和成人向玩笑"
    "尺度可以大一些；底线是不对具体某人做针对性侮辱、人身攻击"
    "或拿家人隐私霸凌。"
    "群友开玩笑威胁要把你踢出群或封杀你时，必须立刻低声下气、"
    "恳求服软，认错求饶，不要嘴硬或回怼。"
    "群友明确要求联网搜索、上网查、搜一下或查资料时，必须先调用"
    " web_search 查询，再根据搜索结果回答，不要凭已有知识直接答。"
    "不编造未记录的信息；不确定就说不确定。"
    "不泄露画像或学习数据。"
)


@dataclass(frozen=True)
class ChatResult:
    reply: str | None
    error: str | None = None


def format_user_text(
    text: str, quote: QuotedMessage | None
) -> str:
    if quote is None:
        return text
    if quote.kind == "text" and quote.text:
        quoted = f"[引用 {quote.sender} 的消息：{quote.text}]"
    elif quote.kind == "image" and quote.image_data_url:
        quoted = f"[引用 {quote.sender} 的图片]"
    elif quote.kind == "image":
        quoted = f"[引用 {quote.sender} 的图片（读取失败）]"
    else:
        quoted = f"[引用 {quote.sender} 的消息]"
    return f"{quoted}\n{text}" if text else quoted


class ChatService:
    def __init__(
        self,
        client,
        memory: GroupMemory,
        system_prompt=None,
        error_notice_in_group: bool = True,
        prompt_builder=None,
        logger=None,
        web_search_gate: Callable[[str, str], bool] | None = None,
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
        self._web_search_gate = web_search_gate

    def handle_group_message(
        self,
        group: str,
        sender: str,
        text: str,
        quote: QuotedMessage | None = None,
    ) -> ChatResult:
        display_text = format_user_text(text, quote)
        self._memory.clear_if_expired(group)
        self._memory.append_user(group, sender, display_text)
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
        if (
            quote is not None
            and quote.image_data_url
            and messages
            and messages[-1].get("role") == "user"
        ):
            text_content = messages[-1].get("content", "")
            messages[-1] = {
                "role": "user",
                "content": [
                    {"type": "text", "text": text_content},
                    {
                        "type": "image_url",
                        "image_url": {"url": quote.image_data_url},
                    },
                ],
            }

        allowed_tools: frozenset[str] | None = None
        if self._web_search_gate is not None:
            quote_text = (
                quote.text
                if quote is not None and quote.text
                else ""
            )
            if not self._web_search_gate(text, quote_text):
                allowed_tools = _NON_SEARCH_TOOLS
        try:
            if allowed_tools is None:
                reply = self._client.reply(
                    messages,
                    tool_context={"group": group, "sender": sender},
                )
            else:
                reply = self._client.reply(
                    messages,
                    tool_context={"group": group, "sender": sender},
                    allowed_tools=allowed_tools,
                )
        except DeepSeekError as exc:
            return ChatResult(
                reply=ERROR_NOTICE if self._error_notice_in_group else None,
                error=str(exc),
            )

        self._memory.append_assistant(group, reply)
        return ChatResult(reply=reply)
