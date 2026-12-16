"""Sizes of joinery, as a CCTP or a DPGF writes them, read in millimetres.

A size is a width by a height: "1200 x 1350", "1,34 x 2,54 m", "130x240ht",
"L 600 x H 900", "102 / 170" (a bay in centimetres), "93+73 x 206" (two leaves added
up) or "(800+350) x 2100 mm". A sloped bay gives two heights: "1,10 x 2,20/2,55" is
read "1100 x 2200/2550". A third side makes a section or a volume, not a bay:
"tube 40 x 40 x 2".
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import NamedTuple

# a side, or two leaves added up: "93+73"
_NUM = r"\d{1,4}(?:[.,]\d{1,3})?(?:\s?\+\s?\d{1,4}(?:[.,]\d{1,3})?)*"
_UNIT = r"(?:mm|cm|ml|m)\b"
# not the last two sides of three: "40 x 40 x 2"
_NOT_THIRD = r"(?<!\d[x×*])(?<!\d\s[x×*])(?<!\d[x×*]\s)(?<!\d\s[x×*]\s)"
# a second height ends there: "2,20/2,55", not a list of heights "1350/1500/1800"
_NO_MORE = r"(?![\d.,]*\d)(?!\s*/\s*\d)"
_SIZE = re.compile(
    rf"(?<![\d.,]){_NOT_THIRD}\(?(?P<a1>{_NUM})\)?\s*(?P<u1>{_UNIT})?\s*"
    rf"(?:l\b|larg\w*)?\s*[x×*]\s*(?:h\b|ht\b|haut\w*)?\s*"
    rf"\(?(?P<a2>{_NUM})(?![\d.,]*\d)\)?(?:\s*/\s*(?P<a3>{_NUM}){_NO_MORE})?"
    rf"(?:\s*(?P<u2>{_UNIT}))?(?!\s*[x×*]\s*\d)"
    rf"|\bL\s*[=:]?\s*(?P<b1>{_NUM})\s*(?P<v1>{_UNIT})?\s*[x×*/,]?\s*H\s*[=:]?\s*"
    rf"(?P<b2>{_NUM})(?:\s*/\s*(?P<b3>{_NUM}){_NO_MORE})?(?:\s*(?P<v2>{_UNIT}))?"
    # "102 / 170+130" is one bay with its transom; "240/174 + 188/174" two bays side by side
    r"|(?<![\d/])(?P<c1>\d{3,4}(?:\s?\+\s?\d{2,4})*)\s*/\s*"
    rf"(?P<c2>\d{{3,4}}(?:\s?\+\s?\d{{2,4}}(?!\s*/))*)(?![\d/])(?:\s*(?P<w2>{_UNIT}))?",
    re.IGNORECASE,
)
# width, its unit, height, its unit (or both sides'), second height
_GROUPS = (
    ("a1", "u1", "a2", "u2", "a3"),
    ("b1", "v1", "b2", "v2", "b3"),
    ("c1", None, "c2", "w2", None),
)
_FACTOR = {"mm": 1, "cm": 10, "m": 1000, "ml": 1000}
# no joinery side is 30 m long: a stated unit that makes one is "m" typed for "mm"
_MAX_SIDE = 30_000


class SizeMatch(NamedTuple):
    """A size a text gives, in mm, the words that give it, and whether they state a unit."""

    size: str
    match: re.Match[str]
    unit_stated: bool


def sizes_in(text: str) -> Iterator[str]:
    """The sizes a text gives, in mm: '1,34 x 2,54' -> '1340 x 2540'."""
    for found in size_matches(text):
        yield found.size


def size_matches(text: str) -> Iterator[SizeMatch]:
    """Each size a text gives, in mm, with the words that give it.

    A stated unit is taken at its word: "30 x 30 mm" is a section, no bay; but no side
    is 30 m long, so "1500 x 2250 m" is in millimetres. Without one, a side with a
    decimal part under 30 is in metres; sides in whole numbers are in centimetres when
    one is under 400 and none reaches 1000 (no window is 130 mm wide, and "436 / 174" is
    a 4.36 m bay), otherwise in millimetres ("1200 x 350" is a transom). Sides under
    100 mm are no size: "crémone 2 x 3 points". A second height is kept when it can be
    another height of the same bay: from half to twice the first.
    """
    for match in _SIZE.finditer(text):
        groups = match.groupdict()
        first, unit1, second, unit2, third = next(g for g in _GROUPS if groups[g[0]] is not None)
        width, height = _parts(groups[first]), _parts(groups[second])
        if width is None or height is None:
            continue
        stated = [groups[unit1] if unit1 else None, groups[unit2]]
        units = [stated[0] or stated[1], stated[1] or stated[0]]
        whole = [
            v for side, unit in zip((width, height), units, strict=True) if not unit
            for t, v in side if not _metres(t, v)
        ]  # fmt: skip
        cm = bool(whole) and min(whole) < 400 and max(whole) < 1000
        wide, high = _side(width, units[0], cm=cm), _side(height, units[1], cm=cm)
        if wide < 100 or high < 100:
            continue
        size = f"{wide} x {high}"
        rise = _parts(groups[third]) if third and groups[third] else None
        if rise is not None:
            other = _side(rise, units[1], cm=cm)
            if other != high and high / 2 <= other <= high * 2:
                size += f"/{other}"
        yield SizeMatch(size, match, unit_stated=any(units))


def added_up(match: re.Match[str]) -> str | None:
    """The words of a size whose sides add parts up, as written: '102 / 170+130' may be a
    bay and its transom, or a sloped bay's two heights. None for a size of two sides."""
    written = " ".join(match.group(0).split())
    return written if "+" in written else None


def base_size(size: str) -> str:
    """A size by its width and first height: '1100 x 2200/2550' -> '1100 x 2200'.

    Two documents agree on a sloped bay when they agree on these, even if only one of
    them gives its second height.
    """
    return size.split("/", 1)[0]


def _parts(text: str) -> list[tuple[str, float]] | None:
    parts = [p.strip() for p in text.split("+")]
    try:
        return [(p, float(p.replace(",", "."))) for p in parts]
    except ValueError:
        return None


def _side(parts: list[tuple[str, float]], unit: str | None, *, cm: bool) -> int:
    if unit:
        total = sum(v for _, v in parts)
        mm = round(total * _FACTOR[unit.lower()])
        return mm if mm <= _MAX_SIDE else round(total)
    return sum(_one_size(t, v, cm=cm) for t, v in parts)


def _metres(text: str, value: float) -> bool:
    return bool(re.search(r"[.,]", text)) and value < 30


def _one_size(text: str, value: float, *, cm: bool) -> int:
    if _metres(text, value):
        return round(value * 1000)
    return round(value * 10) if cm else round(value)
