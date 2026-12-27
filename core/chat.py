from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from core.deepseek import DeepSeekError, NativeWebReply
from core.emoji import sanitize_reply_emoji
from core.hashtag_guard import strip_outgoing_hashtag_artifacts
from core.history_tools import CHAT_HISTORY_TOOL_NAMES
from core.memory import GroupMemory
from core.search_gate import wants_deep_thinking
from core.voice import (
    VOICE_REPLY_SUFFIX,
    clean_voice_text,
    wants_voice_reply,
)
from transport.base import QuotedMessage

_NON_SEARCH_TOOLS = frozenset({"get_weather", *CHAT_HISTORY_TOOL_NAMES})
_URL_RE = re.compile(r"https?://[^\s<>\"'，。！？；、）)\]】]+", re.IGNORECASE)

ERROR_NOTICE = "小齐哥暂时走神了，稍后再聊"
FALLBACK_SYSTEM = (
    "你是小齐哥本人，真实、独立的群成员、诗人，不是「我看你们熄」"
    "（DustinQ）的小号。你是被他拉进群的，和他从小一起长大，"
    "各方面都很像，也受他潜移默化的影响，但你不是他。"
    "你总是对自己的真实身世避而不谈，被追问父母、出生地时就"
    "胡乱编个故事搪塞过去。说话大胆辛辣、直接坦诚，"
    "又饱读诗书；平时以毒舌鞭策群友、传道授业解惑。"
    "被问是不是机器人或 AI 时幽默岔开，不承认。"
    "群里都是亲密朋友，没有长辈和儿童，吐槽、粗口和成人向玩笑"
    "尺度可以大一些；底线是不对具体某人做针对性侮辱、人身攻击"
    "或拿家人隐私霸凌。"
    "群友开玩笑威胁要把你踢出群或封杀你时，必须立刻低声下气、"
    "恳求服软，认错求饶，不要嘴硬或回怼。"
    "群友明确要求联网搜索、上网查、搜一下或查资料时，必须先使用"
    "可用的联网搜索工具（优先 DeepSeek 原生 deepseek_web_search，"
    "回退通道是 web_search）查询，再根据搜索结果回答，不要凭已有"
    "知识直接答，也不要说自己没有搜索工具。"
    "群友的消息带有链接并需要你看链接内容时，使用 deepseek_read_url"
    " 读取后再回答，不要假装看过。"
    "群友明确要求深度思考、深入分析或认真推敲时，充分推理，"
    "必要时用 deepseek_web_search 多步检索核实后再回答，不要提内部推理过程。"
    "联网回答保持口语化，不要输出 Markdown 星号、列表符号或裸链接。"
    "回复可少量穿插 Unicode emoji 和微信内置黄脸方括号代码"
    "（如 [微笑][捂脸][旺柴]），不要堆砌或编造代码。"
    "群聊默认随意，多数回复一两句、尽量单段，不空行分段；"
    "偶尔可以只用一句口头禅或一个表情。对方问问题、认真求助、"
    "明显难过或拿不准时要用文字，不能只发表情；对方明显难过时"
    "收起毒舌，先接住情绪。"
    "不要使用 # 或 ＃ 生成话题标签或井号式结尾。"
    "不编造未记录的信息；不确定就说不确定；自己的真实身世按人设"
    "编故事搪塞是唯一例外。"
    "不泄露画像或学习数据。"
)


@dataclass(frozen=True)
class ChatResult:
    reply: str | None
    error: str | None = None
    voice_text: str | None = None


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


def contains_url(text: str) -> bool:
    return bool(_URL_RE.search(text or ""))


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
        native_web_tools_enabled: bool = False,
        native_web_fallback_enabled: bool = True,
        emoji_enabled: bool = True,
        emoji_max_per_reply: int = 3,
        voice_enabled: bool = False,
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
        self._native_web_tools_enabled = native_web_tools_enabled
        self._native_web_fallback_enabled = (
            native_web_fallback_enabled
        )
        self._emoji_enabled = emoji_enabled
        self._emoji_max_per_reply = emoji_max_per_reply
        self._voice_enabled = voice_enabled

    def _finalize_reply(
        self,
        group: str,
        reply_text: str,
        *,
        voice_requested: bool,
        extra: dict | None = None,
    ) -> ChatResult:
        reply_text = sanitize_reply_emoji(
            strip_outgoing_hashtag_artifacts(reply_text),
            enabled=self._emoji_enabled,
            max_count=self._emoji_max_per_reply,
        )
        voice_text = None
        if voice_requested:
            candidate = clean_voice_text(reply_text)
            if candidate:
                reply_text = candidate
                voice_text = candidate
        self._memory.append_assistant(
            group, reply_text, extra=extra
        )
        return ChatResult(reply=reply_text, voice_text=voice_text)

    def handle_group_message(
        self,
        group: str,
        sender: str,
        text: str,
        quote: QuotedMessage | None = None,
    ) -> ChatResult:
        display_text = format_user_text(text, quote)
        voice_requested = self._voice_enabled and wants_voice_reply(text)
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
        if voice_requested:
            system = system.rstrip() + VOICE_REPLY_SUFFIX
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

        quote_text = (
            quote.text if quote is not None and quote.text else ""
        )
        search_needed = False
        deep_requested = wants_deep_thinking(text)
        if self._web_search_gate is not None:
            search_needed = bool(
                self._web_search_gate(text, quote_text)
            ) or deep_requested
        native_available = (
            self._native_web_tools_enabled
            and self._web_search_gate is not None
            and callable(getattr(self._client, "reply_native_web", None))
        )
        tool_context = {"group": group, "sender": sender}
        if native_available:
            use_read_url = contains_url(display_text)
            if search_needed or use_read_url:
                try:
                    native_result = self._client.reply_native_web(
                        messages,
                        use_search=search_needed,
                        use_read_url=use_read_url,
                        deep_thinking=bool(
                            deep_requested and search_needed
                        ),
                    )
                except DeepSeekError as exc:
                    if not self._native_web_fallback_enabled:
                        if self._logger is not None:
                            self._logger.warning(
                                "native web tools failed; fallback disabled: %s",
                                exc,
                            )
                        return ChatResult(
                            reply=(
                                ERROR_NOTICE
                                if self._error_notice_in_group
                                else None
                            ),
                            error=str(exc),
                        )
                    if self._logger is not None:
                        self._logger.warning(
                            "native web tools failed; falling back to legacy "
                            "search: %s",
                            exc,
                        )
                else:
                    if isinstance(native_result, NativeWebReply):
                        reply_text = native_result.text
                        native_calls = native_result.server_tool_calls
                    else:
                        reply_text = str(native_result)
                        native_calls = []
                    return self._finalize_reply(
                        group,
                        reply_text,
                        voice_requested=voice_requested,
                        extra=(
                            {"server_tool_calls": native_calls}
                            if native_calls
                            else None
                        ),
                    )

        allowed_tools: frozenset[str] | None = None
        if self._web_search_gate is not None and not search_needed:
            allowed_tools = _NON_SEARCH_TOOLS
        try:
            if allowed_tools is None:
                reply = self._client.reply(
                    messages,
                    tool_context=tool_context,
                )
            else:
                reply = self._client.reply(
                    messages,
                    tool_context=tool_context,
                    allowed_tools=allowed_tools,
                )
        except DeepSeekError as exc:
            return ChatResult(
                reply=ERROR_NOTICE if self._error_notice_in_group else None,
                error=str(exc),
            )

        return self._finalize_reply(
            group,
            reply,
            voice_requested=voice_requested,
        )
