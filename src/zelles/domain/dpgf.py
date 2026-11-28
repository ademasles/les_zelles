"""DPGF lines and the joinery items they price.

The DPGF (décomposition du prix global et forfaitaire) prices the CCTP line by line.
It holds what the CCTP often leaves out: how many of each item, their marks on the
plans and their sizes. A line belongs to the CCTP article whose number it repeats,
"07.4.1" or "7,4,1" for article 7.4.1, or to a sub-line of one ("7.4.1.2"). When the
DPGF numbers its own way, a mark the item also has ("ME02") links them.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from zelles.domain.items import ItemBook, is_mark

# parts of one to three digits: "1.0016" is no article number, nor a DPGF's own "3-01"
_ARTICLE = re.compile(r"^\s*(\d{1,3}(?:\s?[.,]\s?\d{1,3})*)(?![.,]?\d|\s?[-–/]\s?\d)")


def article_number(text: str) -> str | None:
    """The article number a cell starts with, without leading zeros: '07.4,1 a' -> '7.4.1'."""
    match = _ARTICLE.match(text)
    if not match:
        return None
    parts = re.split(r"\s?[.,]\s?", match.group(1))
    return ".".join(str(int(p)) for p in parts)


class DpgfLine(BaseModel, frozen=True):
    """One priced line of a DPGF."""

    sheet: str
    row: int = Field(description="Row in the sheet, from 1, so the line can be found.")
    number: str | None = Field(
        default=None, description="Its CCTP article number, its own or its section's: '7.4.1'."
    )
    designation: str
    unit: str | None = None
    quantity: float | None = None
    for_memory: bool = Field(default=False, description="'Pour mémoire': listed, not priced.")
    marks: tuple[str, ...] = ()
    dimensions: tuple[str, ...] = Field(default=(), description="Sizes as written: '1200 x 1350'.")

    def line(self, width: int = 60) -> str:
        """The line as a recap shows it: quantity, marks, sizes, what it is, where it is."""
        if self.for_memory:
            amount = "PM"
        elif self.quantity is not None:
            amount = f"{self.quantity:g} {self.unit or ''}".strip()
        else:
            amount = f"? {self.unit or ''}".strip()  # left for the bidder to fill
        text = self.designation
        if len(text) > width:
            text = text[:width].rsplit(" ", 1)[0] + "…"
        parts = [amount, *self.marks, *self.dimensions, text]
        return f"{' · '.join(p for p in parts if p)} (row {self.row})"


class DpgfLinks(BaseModel):
    """DPGF lines by item, in item order, and the lines no item takes."""

    by_item: list[list[DpgfLine]] = Field(default_factory=list)
    unlinked: list[DpgfLine] = Field(default_factory=list)


def link_lines(book: ItemBook, lines: list[DpgfLine]) -> DpgfLinks:
    """Give each DPGF line to the item it prices.

    By number first: the item whose article number is the line's, or the longest one
    the line's number starts with (a sub-line per opening), unless that item is a
    whole chapter ("3"). Then by mark, for a DPGF numbered its own way. A chapter
    line ("7.4") prices no single item.
    """
    numbers = [article_number(item.name) for item in book.items]
    codes = [{c.replace(" ", "").upper() for c in item.codes} for item in book.items]
    links = DpgfLinks(by_item=[[] for _ in book.items])
    for line in lines:
        index = _by_number(numbers, line.number)
        if index is None:
            index = _by_mark(codes, line)
        if index is None:
            links.unlinked.append(line)
        else:
            links.by_item[index].append(line)
    return links


def _by_number(numbers: list[str | None], number: str | None) -> int | None:
    if number is None:
        return None
    parts = number.split(".")
    best: tuple[int, int] | None = None  # (depth, index)
    for index, item_number in enumerate(numbers):
        if item_number is None:
            continue
        depth = item_number.count(".") + 1
        exact = depth == len(parts)
        if (
            (exact or depth > 1)
            and parts[:depth] == item_number.split(".")
            and (best is None or depth > best[0])
        ):
            best = (depth, index)
    return best[1] if best else None


def _by_mark(codes: list[set[str]], line: DpgfLine) -> int | None:
    marks = {m.upper() for m in line.marks}
    found = [index for index, item_codes in enumerate(codes) if item_codes & marks]
    return found[0] if len(found) == 1 else None


# a mark in parts, building and floor first: "BA-F1-01" (not a level such as "R-1")
_HYPHEN_MARK = re.compile(r"[A-Z]{1,3}\d{0,2}(?:-[A-Z]{0,3}\d{1,3}[a-z]?){2,3}")


def marks_in(text: str) -> tuple[str, ...]:
    """Plan marks a DPGF cell names: 'ME02', 'SR01ab', 'ME05bis', 'BA-F1-01'."""
    words = (w.strip(".:-–") for w in re.split(r"[\s,;/()+]+", text))
    return tuple(dict.fromkeys(w for w in words if w and (is_mark(w) or _HYPHEN_MARK.fullmatch(w))))
