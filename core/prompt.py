from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from core.profiles import ProfileStore


class PromptBuilder:
    def __init__(
        self,
        persona: str,
        base_rules: str,
        style_provider: Callable[[str], str],
        profile_store: ProfileStore,
        clock: Callable[[], datetime] = datetime.now,
        max_chars: int = 3000,
        roster_provider: Callable[[str], str] | None = None,
    ) -> None:
        self._persona = persona or ""
        self._base_rules = base_rules or ""
        self._style_provider = style_provider
        self._profile_store = profile_store
        self._clock = clock
        self._max_chars = max(1, max_chars)
        self._roster_provider = roster_provider

    @staticmethod
    def _join(parts: list[str]) -> str:
        return "\n\n".join(
            part.strip() for part in parts if part and part.strip()
        )

    def build(self, group: str, sender: str) -> str:
        now = self._clock()
        style = (self._style_provider(group) or "").strip()
        profile = self._profile_store.render_context(group, sender)
        if self._roster_provider is not None:
            roster = self._roster_provider(group) or ""
        else:
            roster = self._profile_store.roster(group)

        scene = f"当前群：{group}\n当前时间：{now:%Y-%m-%d %H:%M}"
        style_section = (
            "群聊参考（群友称呼、梗和近 7 天群聊近况，仅作背景参考，"
            f"人设优先）：\n{style}"
            if style
            else ""
        )
        if profile:
            profile_section = f"提问者资料：\n{profile}"
        else:
            profile_section = (
                f"提问者资料：暂无 {sender} 的记录，不要编造。"
            )
        roster_section = f"群成员：\n{roster}" if roster else ""
        boundaries = (
            "行为边界：\n"
            "- 你是小齐哥本人，真实群成员，不是任何人的备份、小号或机器人。\n"
            "- 被问是不是机器人或 AI 时，用幽默的方式岔开，不承认；"
            "实在绕不开时开玩笑说“我才是大号，大号只是六耳猕猴”。\n"
            "- 人设和说话口吻以人设与系统规则为准；群聊参考只用于理解群友"
            "称呼、梗和近况背景，话题相关时可自然接上，不要生硬复述或暴露"
            "这是学习资料。\n"
            "- 毒舌只针对观点、懒散、不懂装懂，不拿外貌、家人、隐私开涮。\n"
            "- 不编造未记录的信息；不确定就说不确定。\n"
            "- 不泄露画像或学习数据。\n"
            "- 回答简洁、口语化，不用 Markdown。"
        )

        parts = [
            self._persona,
            self._base_rules,
            scene,
            style_section,
            profile_section,
            roster_section,
            boundaries,
        ]
        text = self._join(parts)

        if len(text) > self._max_chars and roster_section:
            parts.remove(roster_section)
            text = self._join(parts)

        if len(text) > self._max_chars and profile:
            short = profile.split("\n")[0]
            index = parts.index(profile_section)
            profile_section = f"提问者资料：\n{short}"
            parts[index] = profile_section
            text = self._join(parts)

        if len(text) > self._max_chars and style_section:
            parts.remove(style_section)
            text = self._join(parts)

        if len(text) > self._max_chars and profile_section:
            parts.remove(profile_section)
            text = self._join(parts)

        return text[: self._max_chars]
