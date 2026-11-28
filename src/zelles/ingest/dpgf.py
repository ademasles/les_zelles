"""Read the priced lines of a DPGF workbook.

A DPGF is a spreadsheet whose header row, somewhere in its first rows, names a
designation, a unit and a quantity column, often an article number column before
them. Below it, rows with a unit are priced lines and rows without one are section
heads, whose number a line without its own number belongs to. Sheets without such a
header (a cover page, a summary) are skipped.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator, Sequence

from zelles.domain.dpgf import DpgfLine, article_number, marks_in
from zelles.retrieval.text import fold

_HEADER_ROWS = 30  # the header sits in the first rows
_DESIGNATION = re.compile(
    r"designation|libelle|objet|description|ouvrages?|travaux|nature|prestations?|intitule"
)
_UNIT = re.compile(r"^u\.?$|^unite?s?\b|^unit\b|^u\s*\(")
_QUANTITY = re.compile(r"\bqt[ey]s?\b|\bqte\b|quantite|\bnombre\b|^nb\b|^qt")
# a bidder's own quantity column, next to the client's
_BIDDER = re.compile(r"entreprise|soumissionnaire|candidat|titulaire|verifie|propos")
_NUMBER_HEAD = re.compile(r"^n\s?[°o]|^no\b|article|^art\b|^ref|^code|^poste|^item|^rep|^num")
_MARK_HEAD = re.compile(r"repere|^marque|^mark")
_FOR_MEMORY = re.compile(r"^\s*(?:p\.?\s?m\.?|pour\s+memoire)\s*$")
_DIMENSIONS = re.compile(
    r"\b(\d{2,4}(?:[.,]\d+)?)\s*(?:mm|cm|m)?\s*[x×*]\s*(?:h\s*)?(\d{2,4}(?:[.,]\d+)?)\s*(?:mm|cm|m)?\b"
    r"|\bL\s*[=:]?\s*(\d{2,4})\s*(?:mm|cm)?\s*[x×*/,]?\s*H\s*[=:]?\s*(\d{2,4})",
    re.IGNORECASE,
)
_DOTTED = re.compile(r"^\s*\d{1,3}\s?[.,]\s?\d")


def read_dpgf(data: bytes, filename: str) -> list[DpgfLine]:
    """The priced lines of every sheet of a DPGF workbook (.xlsx, .xlsm)."""
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise ValueError(f"{filename}: a DPGF is read from .xlsx or .xlsm (save an .xls as .xlsx)")
    from openpyxl import load_workbook  # noqa: PLC0415

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return [
            line
            for sheet in workbook.worksheets
            for line in _sheet_lines(sheet.title, _rows(sheet.iter_rows(values_only=True)))
        ]
    finally:
        workbook.close()


def _rows(rows: Iterator[tuple[object, ...]]) -> list[list[str]]:
    return [["" if v is None else str(v).strip() for v in row] for row in rows]


class _Columns:
    def __init__(self, header: Sequence[str]) -> None:
        heads = [fold(h).strip() for h in header]
        self.designation = _first(heads, _DESIGNATION)
        self.unit = _first(heads, _UNIT)
        quantities = [i for i, h in enumerate(heads) if _QUANTITY.search(h)]
        own = [i for i in quantities if not _BIDDER.search(heads[i])]
        self.quantities = own + [i for i in quantities if i not in own]
        before = self.designation if self.designation is not None else len(heads)
        self.number = _first(heads[:before], _NUMBER_HEAD)
        self.mark = _first(heads, _MARK_HEAD)

    def ok(self) -> bool:
        return self.unit is not None and bool(self.quantities)


def _first(heads: Sequence[str], pattern: re.Pattern[str]) -> int | None:
    return next((i for i, h in enumerate(heads) if h and pattern.search(h)), None)


def _sheet_lines(sheet: str, rows: list[list[str]]) -> list[DpgfLine]:
    found = next(
        ((i, cols) for i, row in enumerate(rows[:_HEADER_ROWS]) if (cols := _Columns(row)).ok()),
        None,
    )
    if found is None:
        return []
    start, cols = found
    body = rows[start + 1 :]
    if cols.designation is None:  # the widest text column below the header
        cols.designation = _widest(body, exclude={cols.unit, *cols.quantities})
    if cols.number is None and cols.designation is not None:  # an unnamed number column
        cols.number = _number_column(body, before=cols.designation)
    lines: list[DpgfLine] = []
    section: str | None = None
    for offset, row in enumerate(body, start=start + 2):
        designation = _at(row, cols.designation)
        own_number = _number(_at(row, cols.number), designation)
        unit = _at(row, cols.unit)
        if not unit:
            if own_number:
                section = own_number  # a section head: its lines take its number
            continue
        if not designation and not own_number:
            continue
        values = [_at(row, i) for i in cols.quantities]
        quantity = next((q for v in values if (q := _quantity(v)) is not None), None)
        for_memory = bool(_FOR_MEMORY.match(fold(unit))) or any(
            _FOR_MEMORY.match(fold(v)) for v in values
        )
        lines.append(
            DpgfLine(
                sheet=sheet,
                row=offset,
                number=own_number or section,
                designation=" ".join(designation.split()),
                unit=None if for_memory else unit,
                quantity=quantity,
                for_memory=for_memory,
                marks=marks_in(f"{_at(row, cols.mark)} {designation}"),
                dimensions=tuple(_dimensions(designation)),
            )
        )
    return lines


def _at(row: list[str], index: int | None) -> str:
    return row[index] if index is not None and index < len(row) else ""


def _number_column(rows: list[list[str]], before: int) -> int | None:
    """A column left of the designation that mostly holds article numbers."""
    best: tuple[float, int] | None = None
    for i in range(before):
        cells = [row[i] for row in rows if i < len(row) and row[i]]
        if not cells:
            continue
        share = sum(article_number(c) is not None for c in cells) / len(cells)
        if share >= 0.5 and (best is None or share > best[0]):
            best = (share, i)
    return best[1] if best else None


def _number(number_cell: str, designation: str) -> str | None:
    if number_cell:
        return article_number(number_cell)
    # a number written into the designation must be dotted: "2 fenêtres" is a count
    return article_number(designation) if _DOTTED.match(designation) else None


def _quantity(text: str) -> float | None:
    text = text.replace(" ", "").replace(" ", "")
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _dimensions(text: str) -> Iterator[str]:
    for match in _DIMENSIONS.finditer(text):
        width, height = (g for g in match.groups() if g)
        yield f"{width} x {height}"


def _widest(rows: list[list[str]], exclude: set[int | None]) -> int | None:
    lengths: dict[int, int] = {}
    for row in rows:
        for i, value in enumerate(row):
            if i not in exclude:
                lengths[i] = lengths.get(i, 0) + len(value)
    return max(lengths, key=lengths.__getitem__) if lengths else None
