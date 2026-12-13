from __future__ import annotations

_BREAK_CHARS = {"。", "！", "？", "；", "\n"}


def split_reply(text: str, max_chars: int = 800) -> list[str]:
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + max_chars, length)
        if end == length:
            chunks.append(text[start:end])
            break

        cut = end
        for index in range(end - 1, start - 1, -1):
            if text[index] in _BREAK_CHARS:
                cut = index + 1
                break

        chunks.append(text[start:cut])
        start = cut

    return [chunk for chunk in chunks if chunk]
