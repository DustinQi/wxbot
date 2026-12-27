"""Guards against OCR misreads of the interjection "艹" becoming "#" hashtags.

Vision OCR can read ``艹，逆子`` as ``#，逆子``. Raw chat_log keeps the OCR
record, but learned style samples, history-tool context and outgoing replies
must not treat that ``#`` as a punctuation habit or generate hashtag endings.
"""

from __future__ import annotations

import re

# OCR hash used as a stand-alone interjection before a comma: "#，逆子".
_OCR_HASH_INTERJECTION_RE = re.compile(
    r"(?P<prefix>^|[\s，。！？；：、,.!?;:])[#＃]\s*(?=[，,、])"
)
# A real topic tag such as "#求你了" / "#话题#"。ASCII words like "C#" and
# URL fragments "/#section" are protected by the lookbehind; keycap "#️⃣"
# is protected by the lookahead.
_HASHTAG_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_/])[#＃](?!\uFE0F?\u20E3)"
    r"[0-9A-Za-z_\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af-]+[#＃]?"
)
_BARE_HASH_RE = re.compile(r"(?<![A-Za-z0-9_/])[#＃](?!\uFE0F?\u20E3)")


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return text.strip()


def sanitize_style_sample(text: str) -> str:
    """Clean OCR hash noise before any chat sample is sent to style learning.

    The known OCR misread before a comma is restored to the original
    interjection ``艹``. Other hash signs are removed from learning samples so
    they can never be distilled as a punctuation habit or topic tag.
    """
    if not text:
        return text
    cleaned = _OCR_HASH_INTERJECTION_RE.sub(
        lambda match: match.group("prefix") + "艹", str(text)
    )
    cleaned = re.sub(r"[#＃]+", "", cleaned)
    return _tidy(cleaned)


def strip_outgoing_hashtag_artifacts(text: str) -> str:
    """Remove hashtag-style endings/hash noise from a model reply.

    A misread interjection before a comma is restored to ``艹``; topic tags
    such as trailing ``#求你了`` are removed. Normal prose, ``C#`` and keycap
    emojis are left intact.
    """
    if not text:
        return text
    cleaned = _OCR_HASH_INTERJECTION_RE.sub(
        lambda match: match.group("prefix") + "艹", str(text)
    )
    cleaned = _HASHTAG_TOKEN_RE.sub("", cleaned)
    cleaned = _BARE_HASH_RE.sub("", cleaned)
    return _tidy(cleaned)
