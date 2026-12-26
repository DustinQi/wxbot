"""Outgoing emoji support for WeChat plain-text replies.

WeChat renders Unicode emoji directly, and its own built-in yellow faces when
the text contains official bracketed codes such as ``[微笑]`` / ``[捂脸]``.
Both forms travel through the existing clipboard-paste text path; this module
normalizes the codes and applies a per-reply budget.
"""

from __future__ import annotations

import re

# Official WeChat built-in face names (the text inside the square brackets).
WECHAT_FACE_CODES: tuple[str, ...] = (
    "微笑", "撇嘴", "色", "发呆", "得意", "流泪", "害羞", "闭嘴", "睡",
    "大哭", "尴尬", "发怒", "调皮", "呲牙", "惊讶", "难过", "囧", "抓狂",
    "吐", "偷笑", "愉快", "白眼", "傲慢", "困", "惊恐", "憨笑", "悠闲",
    "咒骂", "疑问", "嘘", "晕", "衰", "骷髅", "敲打", "再见", "擦汗",
    "抠鼻", "鼓掌", "坏笑", "右哼哼", "鄙视", "委屈", "快哭了", "阴险",
    "亲亲", "可怜", "笑脸", "生病", "脸红", "破涕为笑", "恐惧", "失望",
    "无语", "嘿哈", "捂脸", "奸笑", "机智", "皱眉", "耶", "吃瓜", "加油",
    "汗", "天啊", "Emm", "社会社会", "旺柴", "好的", "打脸", "哇",
    "翻白眼", "666", "让我看看", "叹气", "苦涩", "裂开", "嘴唇", "爱心",
    "心碎", "拥抱", "强", "弱", "握手", "胜利", "抱拳", "勾引", "拳头",
    "OK", "合十", "啤酒", "咖啡", "蛋糕", "玫瑰", "凋谢", "菜刀", "炸弹",
    "便便", "月亮", "太阳", "庆祝", "礼物", "红包", "發", "福", "烟花",
    "爆竹", "猪头", "跳跳", "发抖", "转圈",
)

# Frequent model/human names that are not the official WeChat code.
WECHAT_FACE_ALIASES: dict[str, str] = {
    "狗头": "旺柴",
    "doge": "旺柴",
    "笑哭": "破涕为笑",
    "笑哭了": "破涕为笑",
    "赞": "强",
    "点赞": "强",
    "抱抱": "拥抱",
    "感谢": "合十",
    "okay": "OK",
    "ok": "OK",
    "emm": "Emm",
    "mm": "Emm",
    "耶耶": "耶",
    "捂脸笑": "捂脸",
}

_CANONICAL_BY_KEY = {
    **{name.casefold(): name for name in WECHAT_FACE_CODES},
    **{key.casefold(): value for key, value in WECHAT_FACE_ALIASES.items()},
}
_FACE_TOKEN_RE = re.compile(r"\[([^\[\]\r\n]{1,12})\]")


def canonical_wechat_face(name: str) -> str | None:
    """Return canonical official code for a bracket name, else None."""
    return _CANONICAL_BY_KEY.get(name.strip().casefold())


def _is_regional_indicator(cp: int) -> bool:
    return 0x1F1E6 <= cp <= 0x1F1FF


def _is_keycap_base(char: str) -> bool:
    return char in "#*0123456789"


def _is_emoji_base(cp: int) -> bool:
    if 0x1F3FB <= cp <= 0x1F3FF:  # skin-tone modifiers never stand alone
        return False
    if _is_regional_indicator(cp):
        return False
    if 0x1F000 <= cp <= 0x1FAFF:
        return True
    if 0x2600 <= cp <= 0x27BF:
        return True
    return (
        0x231A <= cp <= 0x231B
        or 0x23E9 <= cp <= 0x23EC
        or cp in {0x23F0, 0x23F3, 0x25FD, 0x25FE}
        or 0x2B1B <= cp <= 0x2B1C
        or cp in {0x2B50, 0x2B55}
        or cp in {0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139}
        or 0x2194 <= cp <= 0x2199
        or 0x21A9 <= cp <= 0x21AA
        or 0x2934 <= cp <= 0x2935
        or 0x3030 <= cp <= 0x303D
        or cp in {0x3297, 0x3299}
    )


def _consume_emoji(text: str, index: int) -> int:
    """Return end index of one emoji cluster at ``index`` or ``index``."""
    length = len(text)
    char = text[index]
    cp = ord(char)
    # Keycap: digit/#/* + optional VS16 + U+20E3.
    if _is_keycap_base(char):
        cursor = index + 1
        if cursor < length and ord(text[cursor]) == 0xFE0F:
            cursor += 1
        if cursor < length and ord(text[cursor]) == 0x20E3:
            return cursor + 1
        return index
    # Regional indicator pair = one flag.
    if _is_regional_indicator(cp):
        if index + 1 < length and _is_regional_indicator(
            ord(text[index + 1])
        ):
            return index + 2
        return index
    if not _is_emoji_base(cp):
        return index
    cursor = index + 1
    while cursor < length:
        current = ord(text[cursor])
        if (
            current in {0xFE0E, 0xFE0F, 0x20E3}
            or 0x1F3FB <= current <= 0x1F3FF
            or 0xE0020 <= current <= 0xE007F
        ):
            cursor += 1
            continue
        if current == 0x200D:  # ZWJ joins the next emoji into this cluster
            cursor += 1
            if cursor < length and _is_emoji_base(ord(text[cursor])):
                cursor += 1
                continue
            break
        break
    return cursor


def _cleanup(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return text.strip()


def sanitize_reply_emoji(
    text: str,
    *,
    enabled: bool = True,
    max_count: int = 3,
) -> str:
    """Keep supported outgoing emoji within budget and normalize face codes.

    Unicode emoji clusters and recognized WeChat built-in bracket codes share
    the same per-reply budget, counted left to right. Unknown bracket text is
    left untouched (it may be ordinary prose such as ``[注意]``).
    """
    if not text:
        return text
    limit = max(0, int(max_count)) if enabled else 0
    output: list[str] = []
    used = 0
    index = 0
    length = len(text)
    while index < length:
        if text[index] == "[":
            match = _FACE_TOKEN_RE.match(text, index)
            if match is not None:
                canonical = canonical_wechat_face(match.group(1))
                if canonical is not None:
                    if used < limit:
                        output.append(f"[{canonical}]")
                        used += 1
                    index = match.end()
                    continue
        end = _consume_emoji(text, index)
        if end > index:
            if used < limit:
                output.append(text[index:end])
                used += 1
            index = end
            continue
        output.append(text[index])
        index += 1
    return _cleanup("".join(output))


def safe_emoji_cut(text: str, start: int, end: int) -> int:
    """Backtrack a hard split boundary that would cut an emoji token."""
    index = start
    while index < end:
        if text[index] == "[":
            match = _FACE_TOKEN_RE.match(text, index)
            if (
                match is not None
                and canonical_wechat_face(match.group(1)) is not None
            ):
                if match.end() > end:
                    return index
                index = match.end()
                continue
        cluster_end = _consume_emoji(text, index)
        if cluster_end > index:
            if cluster_end > end:
                return index
            index = cluster_end
            continue
        index += 1
    return end
