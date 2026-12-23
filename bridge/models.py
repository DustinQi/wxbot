from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Direction = Literal["in", "out"]


@dataclass(frozen=True)
class OcrRow:
    text: str
    x: float
    y: float
    w: float
    h: float
    confidence: float = 1.0


@dataclass(frozen=True)
class ParsedQuote:
    sender: str
    text: str
    truncated: bool
    has_image_hint: bool
    label_row: OcrRow
    rows: tuple[OcrRow, ...]


@dataclass(frozen=True)
class ParsedMessage:
    group: str
    sender: str
    text: str
    direction: Direction
    order: int
    y: float
    x: float = 0.0
    w: float = 0.0
    h: float = 0.0
    bottom: float = 0.0
    quote: ParsedQuote | None = None
