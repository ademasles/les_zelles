"""Read the priced lines of a DPGF workbook.

A DPGF is a spreadsheet whose header, somewhere in its first rows, names a unit and
a quantity column, usually a designation and an article number column too; the
header may run over two rows, and a unit column may have no label at all. Below
it, rows with a unit are priced lines and rows without one are section heads, whose
number a line without its own number belongs to. Sheets without such a header (a
cover page, a summary) are skipped, and in a workbook with one sheet per lot only
the joinery lot's sheets are read.
"""

from __future__ import annotations

import io
import re
from collections.abc import Sequence
from typing import Any

from zeal.domain.dpgf import DpgfLine, article_number, marks_in
from zeal.domain.sizes import sizes_in
from zeal.retrieval.text import fold

_HEADER_ROWS = 30  # the header sits in the first rows
# A sheet may declare every column of a million rows while it holds a few hundred cells:
# its cells are read, not its declared range, and within these bounds.
_MAX_ROWS = 10_000  # per sheet: a DPGF prices a few thousand lines at most
_MAX_COLUMNS = 60
_MAX_CELLS = 1_000_000  # cells kept in the whole workbook
_DESIGNATION = re.compile(
    r"designation|libelle|objet|description|ouvrages?|travaux|nature|prestations?|intitule"
)
_UNIT = re.compile(r"^u\.?$|^unite?s?\b|^unit\b|^u\s*\(")
_QUANTITY = re.compile(
    r"\bqt[ey]s?\b|\bqte\b|quantite|\bnombre\b|^nb\b|^qt|^q\.?$|^q\.?\s+(?:moe?|ent|entreprise|client)\b"
)
# a bidder's own quantity column, next to the client's
_BIDDER = re.compile(r"entreprise|soumissionnaire|candidat|titulaire|verifie|propos|\bent\b")
_NUMBER_HEAD = re.compile(r"^n\s?[°o]|^no\b|article|^art\b|^ref|^code|^poste|^item|^rep|^num")
_MARK_HEAD = re.compile(r"repere|^marque|^mark")
_UNIT_VALUE = re.compile(r"^(?:u|un|unite|ens|ensemble|ml|m|m2|m²|m3|pm|p\.m\.?|ft|forfait|kg|nb)$")
_FOR_MEMORY = re.compile(r"(?:^|\s|\()p\.?\s?m\.?(?:$|\s|\))|pour\s+memoire")
_TOTAL = re.compile(r"^(?:sous[-\s]?total|s/total|total|montant|tva|report)\b")
_LOT_HEAD = re.compile(r"^lot\b")
_CODE_CELL = re.compile(r"^\S{1,8}$")
# the joinery lot's sheet in a workbook with one sheet per lot
_JOINERY_SHEET = re.compile(
    r"menuiseries?\s+(?:ext|alu|pvc|metal|bois\s+ext)|"
    r"facades?\s+(?:vitrees?|rideaux?)|murs?\s+rideaux?|\bmext\b"
)
_DOTTED = re.compile(r"^\s*\d{1,3}\s?[.,]\s?\d")
_HYPHENED = re.compile(r"^\s*[1-9]\d?-\d{2}(?:-\d{1,2})?\s+[A-ZÀ-Ý]")


class DpgfTooLargeError(ValueError):
    """A workbook with more cells than any DPGF holds."""


def xls_to_xlsx(data: bytes) -> bytes:
    """An older Excel workbook (.xls) as a current one, its cells' values only: many DPGFs
    are still sent in the older format."""
    import xlrd  # noqa: PLC0415
    from openpyxl import Workbook  # noqa: PLC0415

    old = xlrd.open_workbook(file_contents=data, on_demand=True)
    book = Workbook()
    book.remove(book.active)
    cells = 0
    try:
        for n in range(old.nsheets):
            sheet = old.sheet_by_index(n)
            cells += sheet.nrows * sheet.ncols
            if cells > _MAX_CELLS:
                raise DpgfTooLargeError(f"over {_MAX_CELLS:,} cells, more than a DPGF holds")
            new = book.create_sheet(sheet.name[:31] or f"Sheet{n + 1}")
            for r in range(sheet.nrows):
                for c, cell in enumerate(sheet.row(r)):
                    if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR}:
                        continue
                    new.cell(row=r + 1, column=c + 1, value=cell.value)
            old.unload_sheet(n)
    finally:
        old.release_resources()
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def read_dpgf(data: bytes, filename: str) -> list[DpgfLine]:
    """The priced lines of a DPGF workbook (.xlsx, .xlsm, or an older .xls)."""
    if filename.lower().endswith(".xls"):
        data, filename = xls_to_xlsx(data), filename + "x"
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise ValueError(f"{filename}: a DPGF is read from .xlsx, .xlsm or .xls")
    from openpyxl import load_workbook  # noqa: PLC0415

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheets: list[tuple[str, list[list[str]]]] = []
    kept = 0
    try:
        for sheet in workbook.worksheets:
            rows = _sheet_rows(sheet)
            kept += sum(len(row) for row in rows)
            if kept > _MAX_CELLS:
                raise DpgfTooLargeError(
                    f"{filename}: over {_MAX_CELLS:,} cells, more than a DPGF holds"
                )
            sheets.append((sheet.title, rows))
    finally:
        workbook.close()
    read = [(title, rows, lines) for title, rows in sheets if (lines := _sheet_lines(title, rows))]
    if len(read) > 1:  # one sheet per lot: the joinery lot's, by title, else by its top rows
        named = [r for r in read if _JOINERY_SHEET.search(fold(r[0]))]
        read = named or [r for r in read if _names_joinery(r[1])] or read
    return [line for _, _, lines in read for line in lines]


def _sheet_rows(sheet: Any) -> list[list[str]]:
    """A sheet's rows as text, each cut after its last filled cell.

    The cells the file holds are read, not the range it declares, and only the first
    ``_MAX_ROWS`` rows of ``_MAX_COLUMNS`` cells.
    """
    sheet.reset_dimensions()
    rows = []
    for values in sheet.iter_rows(max_row=_MAX_ROWS, max_col=_MAX_COLUMNS, values_only=True):
        cells = ["" if v is None else str(v).strip() for v in values]
        while cells and not cells[-1]:
            cells.pop()
        rows.append(cells)
    return rows


def _names_joinery(rows: list[list[str]]) -> bool:
    """Whether the rows above the header name the joinery lot."""
    found = _header(rows)
    top = rows[: found[0]] if found else []
    return bool(_JOINERY_SHEET.search(fold(" ".join(" ".join(row) for row in top))))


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


def _header(rows: list[list[str]]) -> tuple[int, _Columns] | None:
    """The last header row and its columns: one row, two rows read as one, or no unit label."""
    for i, row in enumerate(rows[:_HEADER_ROWS]):
        cols = _Columns(row)
        if cols.ok():
            return i, cols
        below = rows[i + 1] if i + 1 < len(rows) else []
        if below and not any(_quantity(c) is not None or article_number(c) for c in below if c):
            # a second header row carries labels, never numbers
            merged = [
                f"{_at(row, k)} {_at(below, k)}".strip() for k in range(max(len(row), len(below)))
            ]
            two = _Columns(merged)
            if two.ok() and not _Columns(below).ok():
                return i + 1, two
        if cols.quantities and cols.designation is not None:
            cols.unit = _unit_column(rows[i + 1 :], exclude={cols.designation, *cols.quantities})
            if cols.ok():
                return i, cols
    return None


def _sheet_lines(sheet: str, rows: list[list[str]]) -> list[DpgfLine]:
    found = _header(rows)
    if found is None:
        return []
    start, cols = found
    body = rows[start + 1 :]
    if cols.designation is not None and _mostly_numbers(body, cols.designation):
        # one label over the number and the text: the label sat on the number column
        cols.number = cols.number if cols.number is not None else cols.designation
        cols.designation = None
    if cols.designation is None:  # the widest text column below the header
        cols.designation = _widest(body, exclude={cols.unit, cols.number, *cols.quantities})
    if cols.number is None and cols.designation is not None:  # an unnamed number column
        cols.number = _number_column(body, before=cols.designation)
    lines: list[DpgfLine] = []
    section: str | None = None
    heading: str | None = None
    # the text rows since the last line: a line some software writes over several rows
    # (its code, its designation, where it goes) before the row of its unit and quantity
    above: list[str] = []
    heading_before: str | None = None
    for offset, row in enumerate(body, start=start + 2):
        designation = _designation(row, cols)
        own_number = _number(_at(row, cols.number), designation)
        unit = _at(row, cols.unit)
        values = [_at(row, i) for i in cols.quantities]
        for_memory = any(_FOR_MEMORY.search(fold(v)) for v in [unit, *values] if v)
        quantity = next((q for v in values if (q := _quantity(v)) is not None), None)
        if _TOTAL.match(fold(designation)):
            continue
        if quantity is None and not for_memory and _Columns(row).ok():
            continue  # the header again: an export's readable header under its own
        if not unit and not for_memory:
            if not any(_LOT_HEAD.match(fold(c)) for c in row if c):
                if own_number or not above:  # a number opens a section, or a line's rows
                    heading_before, above = heading, []
                section = own_number or section  # a section head: its lines take its number
                heading = designation or heading
                if designation:
                    above.append(designation)
            continue
        line_heading = heading
        if not designation and not own_number:
            if not above or quantity is None:
                continue
            # a unit and a quantity alone: the rows of text just above are its designation
            designation, line_heading = " ".join(above), heading_before
            heading = heading_before
        above = []
        lines.append(
            DpgfLine(
                sheet=sheet,
                row=offset,
                number=own_number or section,
                designation=designation,
                heading=line_heading,
                unit=None if for_memory else unit,
                quantity=None if for_memory else quantity,
                for_memory=for_memory,
                marks=marks_in(f"{_at(row, cols.mark)} {designation}"),
                dimensions=tuple(sizes_in(designation)),
            )
        )
    return lines


def _at(row: list[str], index: int | None) -> str:
    return row[index] if index is not None and index < len(row) else ""


# An article's ranked entry: its number, then its rank ("8.3.1 2"), the entry the CCTP
# numbers the same way under its article.
_RANKED_CELL = re.compile(r"^\s*(\d{1,3}(?:\s?[.,]\s?\d{1,3})+)\s+([1-9]\d?)\s*$")


def _number(number_cell: str, designation: str) -> str | None:
    if number_cell:
        # a rank is one level more: entry "8.3.1 2" is 8.3.1.2, and its line goes to
        # article 8.3.1 when the CCTP does not rank it
        if (ranked := _RANKED_CELL.match(number_cell)) and (
            number := article_number(ranked.group(1))
        ):
            return f"{number}.{ranked.group(2)}"
        return article_number(number_cell)
    # a number written into the designation must be dotted, or hyphened before a capital
    # ("3-01 Fenêtre"): "2 fenêtres" is a count
    written = _DOTTED.match(designation) or _HYPHENED.match(designation)
    return article_number(designation) if written else None


def _quantity(text: str) -> float | None:
    text = text.replace(" ", "").replace(" ", "")
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _designation(row: list[str], cols: _Columns) -> str:
    """The row's text; a short code under the label with the text on its right gives both."""
    text = " ".join(_at(row, cols.designation).split())
    if cols.designation is None or cols.designation + 1 in {cols.unit, *cols.quantities}:
        return text
    right = " ".join(_at(row, cols.designation + 1).split())
    if _CODE_CELL.match(text) and len(right) > 3 * len(text):
        return f"{text} {right}"  # "PSE1a Fenêtre oscillo-battante ..."
    return text


def _mostly_numbers(rows: list[list[str]], column: int) -> bool:
    cells = [row[column] for row in rows if column < len(row) and row[column]]
    numbers = sum(article_number(c) is not None and len(c.split()) <= 2 for c in cells)
    return bool(cells) and numbers / len(cells) >= 0.5


def _unit_column(rows: list[list[str]], exclude: set[int | None]) -> int | None:
    """An unlabelled column whose cells are mostly units: u, ens, ml, m², pm, ft."""
    best: tuple[float, int] | None = None
    width = max((len(row) for row in rows), default=0)
    for i in range(width):
        if i in exclude:
            continue
        cells = [fold(row[i]) for row in rows if i < len(row) and row[i]]
        if len(cells) < 2:
            continue
        share = sum(bool(_UNIT_VALUE.match(c)) for c in cells) / len(cells)
        if share >= 0.6 and (best is None or share > best[0]):
            best = (share, i)
    return best[1] if best else None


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


def _widest(rows: list[list[str]], exclude: set[int | None]) -> int | None:
    lengths: dict[int, int] = {}
    for row in rows:
        for i, value in enumerate(row):
            if i not in exclude:
                lengths[i] = lengths.get(i, 0) + len(value)
    return max(lengths, key=lengths.__getitem__) if lengths else None
