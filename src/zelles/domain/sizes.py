"""Sizes of joinery, as a CCTP or a DPGF writes them, read in millimetres.

A size is a width by a height: "1200 x 1350", "1,34 x 2,54 m", "130x240ht",
"L 600 x H 900", "102 / 170" (a bay in centimetres), "93+73 x 206" (two leaves added
up) or "(800+350) x 2100 mm". A third side makes a section or a volume, not a bay:
"tube 40 x 40 x 2".
"""

from __future__ import annotations

import re
from collections.abc import Iterator

# a side, or two leaves added up: "93+73"
_NUM = r"\d{1,4}(?:[.,]\d{1,3})?(?:\s?\+\s?\d{1,4}(?:[.,]\d{1,3})?)*"
_UNIT = r"(?:mm|cm|ml|m)\b"
# not the last two sides of three: "40 x 40 x 2"
_NOT_THIRD = r"(?<!\d[x×*])(?<!\d\s[x×*])(?<!\d[x×*]\s)(?<!\d\s[x×*]\s)"
_SIZE = re.compile(
    rf"(?<![\d.,]){_NOT_THIRD}\(?(?P<a1>{_NUM})\)?\s*(?P<u1>{_UNIT})?\s*"
    rf"(?:l\b|larg\w*)?\s*[x×*]\s*(?:h\b|ht\b|haut\w*)?\s*"
    rf"\(?(?P<a2>{_NUM})(?![\d.,]*\d)\)?(?:\s*(?P<u2>{_UNIT}))?(?!\s*[x×*]\s*\d)"
    rf"|\bL\s*[=:]?\s*(?P<b1>{_NUM})\s*(?P<v1>{_UNIT})?\s*[x×*/,]?\s*H\s*[=:]?\s*"
    rf"(?P<b2>{_NUM})(?:\s*(?P<v2>{_UNIT}))?"
    # "102 / 170+130" is one bay with its transom; "240/174 + 188/174" two bays side by side
    r"|(?<![\d/])(?P<c1>\d{3,4}(?:\s?\+\s?\d{2,4})*)\s*/\s*"
    rf"(?P<c2>\d{{3,4}}(?:\s?\+\s?\d{{2,4}}(?!\s*/))*)(?![\d/])(?:\s*(?P<w2>{_UNIT}))?",
    re.IGNORECASE,
)
_GROUPS = (("a1", "u1", "a2", "u2"), ("b1", "v1", "b2", "v2"), ("c1", None, "c2", "w2"))
_FACTOR = {"mm": 1, "cm": 10, "m": 1000, "ml": 1000}


def sizes_in(text: str) -> Iterator[str]:
    """The sizes a text gives, in mm: '1,34 x 2,54' -> '1340 x 2540'."""
    for size, _ in size_matches(text):
        yield size


def size_matches(text: str) -> Iterator[tuple[str, re.Match[str]]]:
    """Each size a text gives, in mm, with the words that give it.

    A stated unit is taken at its word: "30 x 30 mm" is a section, no bay. Without one,
    a side with a decimal part under 30 is in metres; sides in whole numbers are in
    centimetres when one is under 400 and none reaches 1000 (no window is 130 mm wide,
    and "436 / 174" is a 4.36 m bay), otherwise in millimetres ("1200 x 350" is a
    transom). Sides under 100 mm are no size: "crémone 2 x 3 points".
    """
    for match in _SIZE.finditer(text):
        groups = match.groupdict()
        first, unit1, second, unit2 = next(g for g in _GROUPS if groups[g[0]] is not None)
        width, height = _parts(groups[first]), _parts(groups[second])
        if width is None or height is None:
            continue
        sides = (width, height)
        stated = [groups[unit1] if unit1 else None, groups[unit2]]
        units = [stated[0] or stated[1], stated[1] or stated[0]]
        whole = [
            v for side, unit in zip(sides, units, strict=True) if not unit
            for t, v in side if not _metres(t, v)
        ]  # fmt: skip
        cm = bool(whole) and min(whole) < 400 and max(whole) < 1000
        sizes = [
            round(sum(v for _, v in side) * _FACTOR[unit.lower()])
            if unit
            else sum(_one_size(t, v, cm=cm) for t, v in side)
            for side, unit in zip(sides, units, strict=True)
        ]
        if all(s >= 100 for s in sizes):
            yield f"{sizes[0]} x {sizes[1]}", match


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
