"""Sizes of joinery, as a CCTP or a DPGF writes them, read in millimetres."""

from __future__ import annotations

import re
from collections.abc import Iterator

# a size, or two leaves added up: "93+73"
_NUM = r"\d{1,4}(?:[.,]\d{1,3})?(?:\s?\+\s?\d{1,4}(?:[.,]\d{1,3})?)*"
_DIMENSIONS = re.compile(
    rf"(?<![\d.,])({_NUM})\s*(?:mm|cm|m)?\s*(?:l\b|larg\w*)?\s*[x×*]\s*(?:h\b|ht\b|haut\w*)?\s*"
    rf"({_NUM})(?![\d.,]*\d)"
    rf"|\bL\s*[=:]?\s*({_NUM})\s*(?:mm|cm|m)?\s*[x×*/,]?\s*H\s*[=:]?\s*({_NUM})"
    # "102 / 170+130" is one bay with its transom; "240/174 + 188/174" two bays side by side
    r"|(?<![\d/])(\d{3,4}(?:\s?\+\s?\d{2,4})*)\s*/\s*(\d{3,4}(?:\s?\+\s?\d{2,4}(?!\s*/))*)(?![\d/])",
    re.IGNORECASE,
)


def sizes_in(text: str) -> Iterator[str]:
    """Sizes a designation gives, in mm: '1,34 x 2,54' -> '1340 x 2540'.

    A size with a decimal part under 30 is in metres. A size in whole numbers is in
    centimetres when one side is under 400 and none reaches 1000 (no window is 130 mm
    wide, and "436 / 174" is a 4.36 m bay), otherwise in millimetres ("1200 x 350" is a
    transom). Two leaves written "93+73" add up.
    """
    for match in _DIMENSIONS.finditer(text):
        sides = [_parts(g) for g in match.groups() if g]
        if any(side is None for side in sides):
            continue
        whole = [v for side in sides for t, v in side or () if not _metres(t, v)]
        cm = bool(whole) and min(whole) < 400 and max(whole) < 1000
        sizes = [sum(_one_size(t, v, cm=cm) for t, v in side or ()) for side in sides]
        if all(s >= 100 for s in sizes):  # "2 x 3 points" is no size
            yield f"{sizes[0]} x {sizes[1]}"


def _parts(text: str) -> list[tuple[str, float]] | None:
    parts = [p.strip() for p in text.split("+")]
    try:
        return [(p, float(p.replace(",", "."))) for p in parts]
    except ValueError:
        return None


def _metres(text: str, value: float) -> bool:
    return bool(re.search(r"[.,]", text)) and value < 30


def _one_size(text: str, value: float, *, cm: bool) -> int:
    if _metres(text, value):
        return round(value * 1000)
    return round(value * 10) if cm else round(value)
