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
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import PurePath

from zelles.domain.dpgf import DpgfLine, article_number, marks_in
from zelles.retrieval.text import fold

_HEADER_ROWS = 30  # the header sits in the first rows
# A sheet may declare every column of a million rows while it holds a few hundred cells:
# its cells are read, not its declared range, and within these bounds.
_MAX_ROWS = 10_000  # per sheet: a DPGF prices a few thousand lines at most
_MAX_COLUMNS = 60
_MAX_CELLS = 1_000_000  # cells kept in the whole workbook
# openpyxl reads the Office Open XML workbooks; calamine the older binary ones
_OPEN_XML = (".xlsx", ".xlsm")
_BINARY = (".xls",)
FORMATS = (*_OPEN_XML, *_BINARY)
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
_DOTTED = re.compile(r"^\s*\d{1,3}\s?[.,]\s?\d")


class DpgfTooLargeError(ValueError):
    """A workbook with more cells than any DPGF holds."""


def read_dpgf(data: bytes, filename: str) -> list[DpgfLine]:
    """The priced lines of a DPGF workbook (.xlsx, .xlsm or .xls)."""
    suffix = PurePath(filename).suffix.lower()
    if suffix not in FORMATS:
        raise ValueError(f"{filename}: a DPGF is read from .xlsx, .xlsm or .xls")
    sheets: list[tuple[str, list[list[str]]]] = []
    kept = 0
    for title, rows in _sheets(data, suffix):
        kept += sum(len(row) for row in rows)
        if kept > _MAX_CELLS:
            raise DpgfTooLargeError(
                f"{filename}: over {_MAX_CELLS:,} cells, more than a DPGF holds"
            )
        sheets.append((title, rows))
    read = [(title, rows, lines) for title, rows in sheets if (lines := _sheet_lines(title, rows))]
    if len(read) > 1:  # one sheet per lot: the joinery lot's, by title, else by its top rows
        named = [r for r in read if _JOINERY_SHEET.search(fold(r[0]))]
        read = named or [r for r in read if _names_joinery(r[1])] or read
    return [line for _, _, lines in read for line in lines]


def _sheets(data: bytes, suffix: str) -> Iterator[tuple[str, list[list[str]]]]:
    """Each sheet's title and its rows as text, each row cut after its last filled cell.

    The cells a file holds are read, not the range it declares, and only the first
    ``_MAX_ROWS`` rows of ``_MAX_COLUMNS`` cells.
    """
    if suffix in _OPEN_XML:
        from openpyxl import load_workbook  # noqa: PLC0415

        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            for sheet in workbook.worksheets:
                sheet.reset_dimensions()
                cells = sheet.iter_rows(max_row=_MAX_ROWS, max_col=_MAX_COLUMNS, values_only=True)
                yield sheet.title, _rows(cells, str)
        finally:
            workbook.close()
        return
    from python_calamine import CalamineWorkbook, SheetTypeEnum  # noqa: PLC0415

    with CalamineWorkbook.from_filelike(io.BytesIO(data)) as book:
        for sheet in book.sheets_metadata:
            if sheet.typ is not SheetTypeEnum.WorkSheet:
                continue  # a chart or a macro sheet
            # a sheet is loaded whole, but an .xls sheet is 65,536 rows of 256 cells at most
            values = book.get_sheet_by_name(sheet.name).to_python(
                skip_empty_area=False, nrows=_MAX_ROWS
            )
            yield sheet.name, _rows((row[:_MAX_COLUMNS] for row in values), _binary_text)


def _rows(rows: Iterable[Sequence[object]], text: Callable[[object], str]) -> list[list[str]]:
    kept = []
    for values in rows:
        cells = ["" if v is None else text(v).strip() for v in values]
        while cells and not cells[-1]:
            cells.pop()
        kept.append(cells)
    return kept


def _binary_text(value: object) -> str:
    """A cell of an .xls as text, as Excel shows it: a whole number has no decimals."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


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
    for offset, row in enumerate(body, start=start + 2):
        designation = _designation(row, cols)
        own_number = _number(_at(row, cols.number), designation)
        unit = _at(row, cols.unit)
        values = [_at(row, i) for i in cols.quantities]
        for_memory = any(_FOR_MEMORY.search(fold(v)) for v in [unit, *values] if v)
        if _TOTAL.match(fold(designation)):
            continue
        if not unit and not for_memory:
            if not any(_LOT_HEAD.match(fold(c)) for c in row if c):
                section = own_number or section  # a section head: its lines take its number
                heading = designation or heading
            continue
        if not designation and not own_number:
            continue
        quantity = next((q for v in values if (q := _quantity(v)) is not None), None)
        lines.append(
            DpgfLine(
                sheet=sheet,
                row=offset,
                number=own_number or section,
                designation=designation,
                heading=heading,
                unit=None if for_memory else unit,
                quantity=None if for_memory else quantity,
                for_memory=for_memory,
                marks=marks_in(f"{_at(row, cols.mark)} {designation}"),
                dimensions=tuple(dimensions(designation)),
            )
        )
    return lines


def _at(row: list[str], index: int | None) -> str:
    return row[index] if index is not None and index < len(row) else ""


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


def dimensions(text: str) -> Iterator[str]:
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
