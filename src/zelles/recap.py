"""The drafted récapitulatif technique: a tender's joinery items, row by row, each value cited.

An estimator fills one recap per tender: a fixed list of rows (frame, glazing, Uw,
hardware...) read off the CCTP for every item. The draft lays the item book out on
those rows, one column per item, and gives the page of every value so each line can
be checked against the source. Rows the tender does not answer stay empty; values no
row takes are listed at the end, so nothing extracted is dropped silently. The values
of a rule that is often wrong are not put in the cells: each cell offers them apart,
as lines to check.
"""

from __future__ import annotations

import io
import re
import tomllib
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from pydantic import BaseModel, Field, computed_field, model_validator

from zelles.domain.colours import colour_said
from zelles.domain.documents import Chunk
from zelles.domain.dpgf import DpgfLine, cctp_articles, check_sizes, link_lines
from zelles.domain.items import (
    ItemBook,
    ItemKind,
    ItemSize,
    JoineryItem,
    PricedApart,
    apart_words,
    build_items,
    names_side,
    with_lights,
)
from zelles.domain.qualifiers import label as label_of
from zelles.domain.spec import FIELD_CATALOG, Category, Requirement, SpecField, SpecSheet
from zelles.domain.topics import known_topics, topic_of
from zelles.extraction.confidence import RuleRecord
from zelles.extraction.scope import focus_on_joinery
from zelles.i18n import COLON, SEMICOLON, Lang, reword, reword_note, tr
from zelles.retrieval.text import comparable, fold

if TYPE_CHECKING:
    from zelles.handover import Handover, HandoverForm

_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


class RecapRow(BaseModel, frozen=True):
    label: str
    fields: tuple[SpecField, ...] = ()
    kinds: tuple[ItemKind, ...] = Field(
        default=(), description="Only items of these kinds fill the row ('door' hardware)."
    )
    topics: tuple[str, ...] = Field(
        default=(),
        description="Only values on these topics fill the row ('sealing' installation clauses);"
        " a row without topics takes the values no other row's topics claim.",
    )

    @model_validator(mode="after")
    def _known_topics(self) -> RecapRow:
        unknown = set(self.topics) - known_topics(self.fields)
        if unknown:
            raise ValueError(f"row {self.label!r}: no topic {sorted(unknown)} for its fields")
        return self


class RecapSection(BaseModel, frozen=True):
    title: str
    rows: tuple[RecapRow, ...]


class RecapTemplate(BaseModel, frozen=True):
    """The rows of a recap form, in printed order, and the fields each row takes."""

    name: str
    materials: tuple[str, ...] = Field(
        default=(), description="Frame materials the form is for: ('pvc',) or ('aluminium', 'alu')."
    )
    sections: tuple[RecapSection, ...]

    def rows(self) -> list[RecapRow]:
        return [row for section in self.sections for row in section.rows]


_SECTION_TITLES = {
    Category.MATERIALS: "Materials and finishes",
    Category.GLAZING: "Glazing",
    Category.THERMAL: "Thermal and solar",
    Category.WEATHER: "Weather tightness",
    Category.ACOUSTICS: "Acoustics",
    Category.SECURITY: "Security and hardware",
    Category.EQUIPMENT: "Equipment",
    Category.ACCESSIBILITY: "Accessibility",
    Category.INSTALLATION: "Installation",
    Category.COMPLIANCE: "Compliance",
}

# One row per field of the catalogue, grouped by category: the form until a company's
# own recap template is set.
DEFAULT_TEMPLATE = RecapTemplate(
    name="default",
    sections=tuple(
        RecapSection(
            title=title,
            rows=tuple(
                RecapRow(label=info.label, fields=(info.field,))
                for info in FIELD_CATALOG.values()
                if info.category == category
            ),
        )
        for category, title in _SECTION_TITLES.items()
    ),
)


def load_templates(path: Path) -> list[RecapTemplate]:
    """A company's recap forms, read from TOML files kept with its data, not in the code.

    ``path`` is one file or a folder of them. A file lists sections in printed order,
    each with its rows and the fields a row takes; see docs/recap-template.example.toml.
    """
    files = sorted(path.glob("*.toml")) if path.is_dir() else [path]
    found = [tomllib.loads(f.read_text(encoding="utf-8")) for f in files]
    # a file with team columns is a hand-over sheet (zelles.handover), not a recap form
    return [RecapTemplate.model_validate(data) for data in found if "roles" not in data]


def choose_template(templates: Sequence[RecapTemplate], book: ItemBook) -> RecapTemplate:
    """The form for the material most items are made of (a PVC form, an aluminium form).

    Items vote with the material stated under their own heading; a general clause
    ("tablier de volet en PVC") only counts when no item states one.
    """
    if not templates:
        return DEFAULT_TEMPLATE
    own = [comparable(r.value) for i in book.items for r in i.own(SpecField.FRAME_MATERIAL)]
    materials = own or [
        comparable(v.requirement.value)
        for item in book.items
        for v in item.values.get(SpecField.FRAME_MATERIAL, [])
    ]

    def votes(template: RecapTemplate) -> int:
        words = [comparable(m) for m in template.materials]
        return sum(any(re.search(rf"\b{re.escape(w)}", m) for w in words) for m in materials)

    return max(templates, key=votes)  # the first form wins a tie


KIND_LABELS = {
    ItemKind.WINDOW: "Window",
    ItemKind.DOOR: "Door",
    ItemKind.FACADE: "Glazed facade",
    ItemKind.SHUTTER: "Shutter",
}


ReviewState = Literal["drafted", "edited", "removed", "added"]


class RecapValue(BaseModel):
    value: str
    field: SpecField | None = None
    numeric: float | None = Field(default=None, description="The bound of a measured field.")
    page: int | None = None
    inherited: bool = Field(
        default=False, description="Read in a general clause of the item's chapter."
    )
    quote: str = ""
    label: str | None = Field(
        default=None,
        description="What the value is for, as its line says: 'hors portes', 'Fenêtres'.",
    )
    chunk_id: str | None = Field(default=None, description="The passage the value is read in.")
    review: ReviewState = Field(
        default="drafted", description="What the estimator did with the line, if anything."
    )
    drafted: str | None = Field(
        default=None, description="The draft's wording of a line the estimator edited or removed."
    )
    check: str | None = Field(
        default=None,
        description="Why the line is only offered to check: where its article says it applies,"
        " or its rule's record on public tenders.",
    )
    asked: bool = Field(
        default=False,
        description="Held from its item's cell: the item is given another class or colour of"
        " which it takes one, and which one holds is asked.",
    )

    def line(self) -> str:
        label = f" ({self.label})" if self.label else ""
        page = f" (p. {self.page})" if self.page is not None else ""
        return f"{'↑ ' if self.inherited else ''}{self.value}{label}{page}"


class RecapSize(ItemSize):
    """A size the CCTP gives an item, and whether the item's DPGF lines give it too."""

    dpgf: bool | None = Field(
        default=None,
        description="Whether a DPGF line of the item gives the same size (a sloped bay's"
        " width and first height): None when its lines give no size, or there is no DPGF."
        " A part's size or a limit is only said to agree: a DPGF need not give them.",
    )
    from_dpgf: str | None = Field(
        default=None,
        description="When the CCTP gives the item no size, the DPGF line that gives this one:"
        " 'row 6', or '≈ row 6' for a line linked by its words.",
    )

    def line(self, lang: Lang = "en") -> str:
        if self.from_dpgf:
            return f"{self.size} (DPGF {reword(self.from_dpgf, lang)})"
        written = tr("written {written}", lang, written=self.written) if self.written else ""
        page = f"p. {self.page}" if self.page is not None else ""
        where = [n for n in (written, tr(self.note or "", lang), page) if n]
        said = f" ({', '.join(where)})" if where else ""
        check = "" if self.dpgf is None else " = DPGF" if self.dpgf else " ≠ DPGF"
        return f"{self.size}{said}{check}"


class RecapColumn(BaseModel):
    """One column of the recap: the general clauses, or one item."""

    title: str
    group: str | None = None
    codes: list[str] = Field(default_factory=list)
    kind: ItemKind | None = None
    solid: bool = Field(
        default=False, description="A solid door, or a frame of solid panels: it has no glass."
    )
    sizes: list[RecapSize] = Field(
        default_factory=list, description="The sizes the CCTP gives the item, in mm."
    )
    cells: list[list[RecapValue]] = Field(
        default_factory=list, description="One cell per template row, in row order."
    )
    to_check: list[list[RecapValue]] = Field(
        default_factory=list,
        description="Per template row, the lines offered to check: values of a rule often wrong.",
    )
    lines: list[DpgfLine] = Field(
        default_factory=list, description="The DPGF lines that price the item."
    )
    priced_apart: PricedApart | None = Field(
        default=None,
        description="What prices the item apart from the base offer: a variant, an option,"
        " an optional work or phase, or a price 'pour mémoire' only.",
    )


class Recap(BaseModel):
    filename: str
    template: RecapTemplate
    columns: list[RecapColumn]
    accessories: dict[str, list[tuple[SpecField, RecapValue]]] = Field(default_factory=dict)
    outside: dict[str, list[tuple[SpecField, RecapValue]]] = Field(default_factory=dict)
    other_work: dict[str, list[tuple[SpecField, RecapValue]]] = Field(
        default_factory=dict,
        description="Values of articles on joinery the lot removes, keeps or fits inside.",
    )
    price_list: dict[str, list[tuple[SpecField, RecapValue]]] = Field(
        default_factory=dict, description="Values read in a price list bound into the CCTP."
    )
    unlinked: list[DpgfLine] = Field(
        default_factory=list, description="DPGF lines that price no item of the book."
    )
    unknown_numbers: int = Field(
        default=0,
        description="DPGF lines numbered for an article the CCTP does not have: the DPGF may"
        " price another version of it.",
    )
    has_dpgf: bool = False


def _value(
    req: Requirement,
    *,
    inherited: bool = False,
    check: Mapping[str, RuleRecord] | None = None,
    where: str | None = None,
    label: str | None = None,
    held_for: str | None = None,
) -> RecapValue:
    """A recap line; ``where`` is where its article says it applies, if it is held for
    that, ``label`` what it is for on its item and ``held_for`` why it is held there."""
    citation = req.citation
    record = check.get(req.rule) if check and req.rule else None
    why = [
        f"its article applies to: {where}" if where else "",
        held_for or "",
        record.note() if record else "",
    ]
    return RecapValue(
        value=req.value,
        field=req.field,
        numeric=req.numeric_value,
        page=citation.page if citation else None,
        inherited=inherited,
        quote=citation.quote if citation else "",
        label=label or label_of(req),
        chunk_id=citation.chunk_id if citation else None,
        check="; ".join(w for w in why if w) or None,
    )


def _says(line: str, key: str) -> bool:
    """Whether a line, folded, already says a folded value word for word, or nearly: a
    long value with a few words put in, the bulk of it said in one run ("coulisses en
    aluminium laqué 45 microns" in "coulisses pour volets roulants en aluminium laqué 45
    microns, profondeur 30 mm")."""
    return re.search(rf"(?<!\S){re.escape(key)}(?!\S)", line) is not None or _nearly(line, key)


def _nearly(line: str, key: str) -> bool:
    want, said = _words(key), _words(line)
    if len(want) < _LONG_VALUE:
        return False
    run = max(4, -(-2 * len(want) // 3))  # the run said as one: two thirds of the words
    for cut in range(1, len(want)):
        head, tail = want[:cut], want[cut:]
        if max(len(head), len(tail)) < run:
            continue
        for at in range(len(said) - len(head) + 1):
            if said[at : at + len(head)] != head:
                continue
            end = at + len(head)
            if any(said[end + gap : end + gap + len(tail)] == tail for gap in range(5)):
                return True
    return False


_LONG_VALUE = 5  # words; a shorter value ("Uw ≤ 1,3 W/m².K") must be said word for word


def _words(text: str) -> list[str]:
    return [w for w in (w.strip(",;:()") for w in text.split()) if w]


def distinct[T](
    values: Iterable[T], text: Callable[[T], str], inherited: Callable[[T], bool]
) -> list[T]:
    """One line per value, the item's own statement first.

    A value that a longer line of the same cell already says is left out, even the
    item's own: "remplissage argon" beside "double vitrage 4/16/4 à remplissage argon",
    an item's "pose en tunnel" beside its parent's "pose en tunnel sur précadre", "au
    choix du maître d'oeuvre" beside "RAL au choix du maître d'œuvre", and a colour left
    to a choice said in other words ("coloris au choix de l'architecte" beside "Teinte RAL
    au choix de l'architecte").
    The item scores count the same lines (``zelles.evaluation.items``).
    """
    ordered = sorted(values, key=lambda v: (inherited(v), -len(text(v))))
    keys = [_spelt_out(comparable(colour_said(text(v)))) for v in ordered]
    return [
        value
        for i, (key, value) in enumerate(zip(keys, ordered, strict=True))
        if not any(
            _says(other, key) and (len(other) > len(key) or j < i)
            for j, other in enumerate(keys)
            if j != i
        )
    ]


def _spelt_out(text: str) -> str:
    """A tied letter written out, as tenders write it either way: "maître d'œuvre"."""
    return text.replace("œ", "oe").replace("æ", "ae")


def _distinct(values: list[RecapValue]) -> list[RecapValue]:
    return distinct(values, lambda v: v.value, lambda v: v.inherited)


# what a blind's own line can carry on the shutter row, in words ("RAL 9010", "laqué")
_SHUTTER_ROW_FIELDS = frozenset({SpecField.COLOR, SpecField.FINISH, SpecField.FRAME_MATERIAL})


def _item_values(item: JoineryItem, template: RecapTemplate) -> dict[SpecField, list[RecapValue]]:
    """An item's lines by field; the colour and material of its blinds on the form's
    shutter row, if it has one the item fills, where the row says what it is for. A class
    stays on its own row and says whose it is: "M1 (stores)"."""
    shutter_row = item.kind is not ItemKind.SHUTTER and any(
        SpecField.SHUTTERS in row.fields and (not row.kinds or item.kind in row.kinds)
        for row in template.rows()
    )
    values: dict[SpecField, list[RecapValue]] = {}
    for field, said in item.values.items():
        for v in said:
            moved = v.sun_protection and shutter_row and field in _SHUTTER_ROW_FIELDS
            values.setdefault(SpecField.SHUTTERS if moved else field, []).append(
                _value(v.requirement, inherited=v.inherited, label=None if moved else v.label)
            )
    return values


def _column(
    title: str,
    values: dict[SpecField, list[RecapValue]],
    template: RecapTemplate,
    kind: ItemKind | None = None,
    held: dict[SpecField, list[RecapValue]] | None = None,
) -> RecapColumn:
    """A column's cells, and per row the held values a line of the cell does not already say.

    An item given two classes or colours of which it takes one shows neither: both are
    held, first among its lines to check, until the estimator takes the one that holds.
    """
    cells = _cells(values, template, kind)
    to_check: list[list[RecapValue]] = []
    for row, offered in enumerate(_cells(held or {}, template, kind)):
        asked = _competing(cells[row]) if kind is not None else []
        cells[row] = [v for v in cells[row] if not any(v is a for a in asked)]
        said = [comparable(line.value) for line in [*cells[row], *asked]]
        to_check.append(
            [
                *(_held_asked(v) for v in asked),
                *(v for v in offered if not any(_says(s, comparable(v.value)) for s in said)),
            ]
        )
    return RecapColumn(title=title, cells=cells, to_check=to_check)


def _competing(cell: Sequence[RecapValue]) -> list[RecapValue]:
    """The lines of an item's cell that give it two or more of a class or colour it takes
    one of, for the same thing: "Aluminium" and "Acier" from two general articles."""
    competing: list[RecapValue] = []
    for field in _ONE_VALUE:
        by_label: dict[str | None, list[RecapValue]] = {}
        for v in _shown(cell):
            if v.field == field:
                by_label.setdefault(v.label, []).append(v)
        for lines in by_label.values():
            if len({comparable(v.value) for v in lines}) > 1 and _compete(field, lines):
                competing.extend(lines)
    return competing


def _held_asked(value: RecapValue) -> RecapValue:
    named = _ONE_VALUE[value.field] if value.field is not None else "value"
    why = f"asked: the tender gives this item another {named}"
    return value.model_copy(update={"asked": True, "check": why})


def _cells(
    values: dict[SpecField, list[RecapValue]], template: RecapTemplate, kind: ItemKind | None
) -> list[list[RecapValue]]:
    def fits(row: RecapRow) -> bool:  # a door's hardware goes on the door rows only
        return kind is None or not row.kinds or kind in row.kinds

    # topics some row of this column takes: the rows without topics leave those values
    claimed: dict[SpecField, set[str]] = {}
    for row in template.rows():
        if fits(row):
            for f in row.fields:
                claimed.setdefault(f, set()).update(row.topics)
    placed: set[int] = set()

    def takes(row: RecapRow, field: SpecField, value: RecapValue) -> bool:
        topic = topic_of(field, value.value)
        if row.topics:
            return topic in row.topics
        return topic is None or topic not in claimed.get(field, set())

    def cell(row: RecapRow) -> list[RecapValue]:
        if not fits(row):
            return []
        out = [v for f in row.fields for v in values.get(f, []) if takes(row, f, v)]
        if kind is None:  # the general clauses state a value once, on its first row
            out = [v for v in out if id(v) not in placed]
            placed.update(id(v) for v in out)
        return _distinct(out)

    return [cell(row) for row in template.rows()]


OTHER_VALUES = "Other values (no row of this form takes them)"
GENERAL_COLUMN = "General clauses"


def draft_recap(
    book: ItemBook,
    *,
    filename: str,
    template: RecapTemplate = DEFAULT_TEMPLATE,
    dpgf: Sequence[DpgfLine] | None = None,
    check: Mapping[str, RuleRecord] | None = None,
) -> Recap:
    """Lay an item book out on a recap form: general clauses first, then one column per item.

    Fields that no row of the form takes get rows of their own in a last section, so each
    value stays in its item's column. With the tender's DPGF, each item also lists the
    lines that price it, its marks gain theirs, and each size the CCTP gives it says
    whether those lines give the same. The values the book holds apart are
    offered to check on the row that would take them, with their rule's record from
    ``check``.
    """
    general = {f: [_value(r) for r in reqs] for f, reqs in book.general.items()}
    item_values = [_item_values(item, template) for item in book.items]
    held_general = {
        f: [_value(r, check=check, where=book.located.get(r.scope or "")) for r in reqs]
        for f, reqs in book.held.items()
    }
    item_held = [
        {
            f: [
                _value(
                    v.requirement,
                    inherited=v.inherited,
                    check=check,
                    label=v.label,
                    held_for=v.held_for,
                )
                for v in held
            ]
            for f, held in item.held.items()
        }
        for item in book.items
    ]
    # a field only on rows with topics still gets a row for the values on other topics
    taken = {f for row in template.rows() if not row.topics for f in row.fields}
    every = [general, *item_values, held_general, *item_held]
    left = {f for values in every for f in values if f not in taken}
    if left:
        rows = tuple(
            RecapRow(label=info.label, fields=(f,))
            for f, info in FIELD_CATALOG.items()
            if f in left
        )
        template = template.model_copy(
            update={"sections": (*template.sections, RecapSection(title=OTHER_VALUES, rows=rows))}
        )
    links = link_lines(book, list(dpgf or ()))
    columns = [_column(GENERAL_COLUMN, general, template, held=held_general)]
    for item, values, held, lines in zip(
        book.items, item_values, item_held, links.by_item, strict=True
    ):
        column = _column(item.name, values, template, item.kind, held)
        column.group, column.kind, column.lines = item.group, item.kind, lines
        column.solid = item.solid
        column.priced_apart = item.priced_apart or _apart_lines(lines)
        column.codes = list(dict.fromkeys([*item.codes, *(m for ln in lines for m in ln.marks)]))
        column.sizes = [
            RecapSize(**size.model_dump(), dpgf=dpgf)
            for size, dpgf in check_sizes(item.sizes, lines)
        ] or _dpgf_sizes(lines)
        columns.append(column)
    return Recap(
        filename=filename,
        template=template,
        columns=columns,
        accessories={
            heading: [(r.field, _value(r, check=check)) for r in reqs]
            for heading, reqs in book.accessories.items()
        },
        outside={
            heading: [(r.field, _value(r, check=check)) for r in reqs]
            for heading, reqs in book.outside.items()
        },
        other_work={
            heading: [(r.field, _value(r, check=check)) for r in reqs]
            for heading, reqs in book.other_work.items()
        },
        price_list={
            heading: [(r.field, _value(r, check=check)) for r in reqs]
            for heading, reqs in book.price_list.items()
        },
        unlinked=links.unlinked,
        unknown_numbers=links.unknown,
        has_dpgf=dpgf is not None,
    )


def _dpgf_sizes(lines: Sequence[DpgfLine]) -> list[RecapSize]:
    """The sizes an item's DPGF lines give, when its CCTP gives it none: each once, from the
    first line that gives it. A line linked with a doubt gives none."""
    sizes: dict[str, RecapSize] = {}
    for line in lines:
        if line.doubt:
            continue
        where = f"{'≈ ' if line.linked_by == 'words' else ''}row {line.row}"
        for size in line.dimensions:
            sizes.setdefault(size, RecapSize(size=size, quote=line.designation, from_dpgf=where))
    return list(sizes.values())


def _apart_lines(lines: Sequence[DpgfLine]) -> PricedApart | None:
    """What prices an item apart when only its DPGF lines say so: "PSE2 Dépose et pose …"."""
    apart = [ln for ln in lines if apart_words(f"{ln.heading or ''}\n{ln.designation}")]
    if not apart:
        return None
    first = apart[0]
    said = first.designation if apart_words(first.designation) else first.heading or ""
    some = f" ({len(apart)} of its {len(lines)} lines)" if len(apart) < len(lines) else ""
    return PricedApart(quote=f"DPGF row {first.row}: {said}{some}")


def draft_for(
    sheet: SpecSheet,
    chunks: Sequence[Chunk],
    templates: Sequence[RecapTemplate] = (),
    dpgf: Sequence[DpgfLine] | None = None,
    check: Mapping[str, RuleRecord] | None = None,
) -> Recap:
    """The drafted recap of an analysed document, on the form that fits its items.

    The values of the rules in ``check`` are offered to check rather than put in the cells.
    """
    book = item_book(sheet, chunks, check or ())
    template = choose_template(templates, book)
    return draft_recap(book, filename=sheet.filename, template=template, dpgf=dpgf, check=check)


def recap_workbook(
    sheet: SpecSheet,
    chunks: Sequence[Chunk],
    templates: Sequence[RecapTemplate] = (),
    dpgf: Sequence[DpgfLine] | None = None,
    check: Mapping[str, RuleRecord] | None = None,
    *,
    lang: Lang = "en",
    forms: Sequence[HandoverForm] = (),
) -> bytes:
    """The recap workbook of an analysed document, on the form that fits its items, with
    the firm's hand-over sheet first when it has one."""
    from zelles.handover import choose_form, fill_form  # noqa: PLC0415

    recap = draft_for(sheet, chunks, templates, dpgf, check)
    form = choose_form(forms, recap)
    handover = fill_form(recap, form, chunks, lang) if form else None
    return recap_to_xlsx(recap, lang, handover, sheet)


def item_book(sheet: SpecSheet, chunks: Sequence[Chunk], check: Collection[str] = ()) -> ItemBook:
    """The items of an analysed document, as its recap lists them.

    The values of the rules in ``check`` are held apart, as lines to check.
    """
    book = build_items(sheet, _read_chunks(sheet, chunks), check=check)
    book.articles = cctp_articles(chunks)  # the whole CCTP's, other lots' too
    return book


def _read_chunks(sheet: SpecSheet, chunks: Sequence[Chunk]) -> Sequence[Chunk]:
    """The chunks the extraction read: the joinery lots, when it skipped the other lots.

    A CCTP for every trade has door and window headings in other lots too (interior
    doors, a demolition lot); they are not the joinery lot's items.
    """
    focus = focus_on_joinery(chunks)
    if not focus.lots:
        return chunks
    dropped = {c.id for c in chunks} - {c.id for c in focus.chunks}
    if any(r.citation and r.citation.chunk_id in dropped for r in sheet.requirements):
        return chunks  # read whole: every lot's items stay
    return focus.chunks


def _shown(cell: Sequence[RecapValue]) -> list[RecapValue]:
    return [v for v in cell if v.review != "removed"]


def _review_note(value: RecapValue, lang: Lang) -> str:
    if value.review == "edited":
        return tr("edited (draft: {drafted})", lang, drafted=value.drafted)
    return tr("added", lang) if value.review == "added" else ""


def _safe(value: object) -> object:
    """Excel cells cannot hold control characters or non-characters such as U+FFFE."""
    return _ILLEGAL_XML.sub("", value) if isinstance(value, str) else value


def same_clause(a: RecapValue, b: RecapValue) -> bool:
    """Two items' copies of one inherited clause: the same line, read from the same passage."""
    return (
        a.inherited
        and b.inherited
        and a.chunk_id is not None
        and (a.field, a.value, a.chunk_id) == (b.field, b.value, b.chunk_id)
    )


def offered_once(recap: Recap) -> list[tuple[int, int, RecapValue]]:
    """The lines to check the estimator reads, as (column, row, line), column by column.

    A general clause is offered once, in the general clauses, for all the items it binds:
    its copies on those items are left out, and taking it there takes it on them. A clause
    several items inherit from their parent heading is offered once too, on the first of
    them, and taking it there takes it on the others.
    """
    general = {
        (v.field, v.value)
        for column in recap.columns
        if column.title == GENERAL_COLUMN
        for offered in column.to_check
        for v in offered
    }
    once: list[tuple[int, int, RecapValue]] = []
    for c, column in enumerate(recap.columns):
        for r, offered in enumerate(column.to_check):
            for value in offered:
                if column.title != GENERAL_COLUMN and value.inherited:
                    if (value.field, value.value) in general:
                        continue
                    if any(same_clause(value, seen) for _, _, seen in once):
                        continue
                once.append((c, r, value))
    return once


# The classes and colours an item takes one of: two shown on one item leave a choice the
# tender should have made, a question to ask before pricing. Each is named in the question
# where its row is for something else: "Shutters and sun protection (colour)".
_ONE_VALUE = {
    SpecField.FRAME_MATERIAL: "frame material",
    SpecField.AEV: "AEV class",
    SpecField.FIRE_RATING: "fire rating",
    SpecField.SECURITY_CLASS: "burglary resistance",
    SpecField.COLOR: "colour",
}
_RAL_CODE = re.compile(r"\bRAL\s?\d{4}\b", re.IGNORECASE)


class RecapQuestion(BaseModel):
    """Classes or colours the tender gives the same items where each item takes one:
    which holds?"""

    row: str = Field(
        description="The recap row the values are in, with what they are when the row is"
        " for something else: 'Shutters and sun protection (colour)'."
    )
    field: SpecField
    values: list[RecapValue] = Field(description="The values, as the first item shows them.")
    items: list[str] = Field(description="The items that show these values, in recap order.")
    lang: Lang = Field(default="en", exclude=True, description="The language of its text.")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def text(self) -> str:
        """The question: "Aluminium or Acier?", with what the values' lines say they are
        for: "RAL 8004 or RAL 8003 (occultants)?"."""
        said = [v.value for v in self.values]
        labels = {v.label for v in self.values}
        label = labels.pop() if len(labels) == 1 else None
        if len(labels) > 1:
            said = [f"{v.value} ({v.label})" if v.label else v.value for v in self.values]
        values, last = ", ".join(said[:-1]), said[-1]
        if label:
            return tr(
                "{values} or {last} ({label})?", self.lang, values=values, last=last, label=label
            )
        return tr("{values} or {last}?", self.lang, values=values, last=last)


def questions(recap: Recap, lang: Lang = "en") -> list[RecapQuestion]:
    """The classes or colours an item is given two or more of for the same thing, one
    question per row and set of values, with the items given them: "Aluminium or Acier?"
    for ten window types that two general articles each claim. Values whose lines say
    they are for different things ("Fenêtres", "Portes-fenêtres") are not asked about.

    The draft holds such values apart from the item's cell; the question stands until
    the cell shows one of that class or colour, taken by the estimator. Its row and text
    are in ``lang``."""
    rows = recap.template.rows()
    asked: dict[tuple[str, SpecField, str | None, tuple[str, ...]], RecapQuestion] = {}
    for column in recap.columns:
        if column.kind is None:
            continue
        offered = column.to_check or [[] for _ in column.cells]
        for row, cell, held in zip(rows, column.cells, offered, strict=True):
            for field, named in _ONE_VALUE.items():
                by_label: dict[str | None, dict[str, RecapValue]] = {}
                for v in _shown(cell):
                    if v.field == field:
                        by_label.setdefault(v.label, {}).setdefault(comparable(v.value), v)
                shown = set(by_label)  # a value the cell shows answers the held ones
                for v in held:
                    if v.asked and v.field == field and v.label not in shown:
                        by_label.setdefault(v.label, {}).setdefault(comparable(v.value), v)
                for label, firsts in by_label.items():
                    if len(firsts) < 2 or not _compete(field, [*firsts.values()]):
                        continue
                    where = tr(row.label, lang)
                    if field not in row.fields:
                        where = f"{where} ({tr(named, lang)})"
                    key = (where, field, label, tuple(sorted(firsts)))
                    values = [*firsts.values()]
                    question = asked.setdefault(
                        key,
                        RecapQuestion(row=where, field=field, values=values, items=[], lang=lang),
                    )
                    question.items.append(column.title)
    return list(asked.values())


def _compete(field: SpecField, values: list[RecapValue]) -> bool:
    """Whether values said for the same thing leave a choice: not colours said for a side
    or none of them a RAL code ("blanc", "gris anthracite")."""
    if field is SpecField.COLOR:
        return any(_RAL_CODE.search(v.value) for v in values) and not any(
            names_side(v.quote or v.value) for v in values
        )
    return True


# work on joinery that stays: a repair or an adaptation prices no new frame, glass or colour
_REPAIR = re.compile(
    r"\b(?:r[ée]fections?|remises?\s+en\s+(?:[ée]tat|jeu)|r[ée]parations?|r[ée]visions?"
    r"|entretien|adaptations?)\b",
    re.IGNORECASE,
)
_SOLID = re.compile(r"\b(?:panneaux?|remplissages?)\b[^.;]{0,30}?\b(?:pleins?|opaques?)\b", re.I)
_INDOORS = re.compile(
    r"\b(?:ch[âa]ssis|cloisons?|menuiseries?|ensembles?|baies?|fen[êe]tres?|portes?)\b"
    r"(?:\s+[\w-]+){0,2}?\s+int[ée]rieure?s?\b",
    re.IGNORECASE,
)
_TEMPORARY = re.compile(r"\bprovisoires?\b|\bde\s+chantier\b", re.IGNORECASE)
# a blind with no frame of its own: in fabric, or inside the glass
_SOFT_BLIND = re.compile(
    r"\btoiles?\b|\bscreens?\b|\btissus?\b|\btextiles?\b"
    r"|\b(?:int[ée]gr[ée]e?s?|incorpor[ée]e?s?)\s+(?:au|aux|dans\s+(?:le|les))\s+(?:double\s+)?"
    r"vitrages?\b|\bentre\s+(?:les\s+)?(?:deux\s+)?(?:verres|vitrages|vitres)\b",
    re.IGNORECASE,
)


def _solid(column: RecapColumn) -> bool:
    """Solid by its title, or by its own text read with the items."""
    return column.solid or bool(_SOLID.search(column.title))


def _indoors(column: RecapColumn) -> bool:
    return any(_INDOORS.search(text) for text in (column.title, column.group or ""))


def _temporary(column: RecapColumn) -> bool:
    return bool(_TEMPORARY.search(column.title))


def _soft_blind(column: RecapColumn) -> bool:
    """A blind in fabric or inside the glass, by its title or its own words."""
    if column.kind is not ItemKind.SHUTTER:
        return False
    own = [v.quote or v.value for cell in column.cells for v in cell if not v.inherited]
    return any(_SOFT_BLIND.search(text) for text in (column.title, *own))


class _Need(NamedTuple):
    """A cell an item cannot be priced without: the fields that fill it, on which items."""

    named: str
    fields: frozenset[SpecField]
    kinds: frozenset[ItemKind]
    waived: Callable[[RecapColumn], bool]  # an item that needs none, by what it is
    also: frozenset[SpecField] = frozenset()  # a line of these, on any row, gives it too
    lights: bool = False  # a door set with fixed lights needs it too


_GLAZED = frozenset({ItemKind.WINDOW, ItemKind.FACADE})
_NEEDS = (
    _Need(
        "frame material",
        frozenset({SpecField.FRAME_MATERIAL, SpecField.PROFILE_SYSTEM}),
        frozenset(ItemKind),
        _soft_blind,
    ),
    _Need(
        "glazing",
        frozenset({SpecField.GLAZING_TYPE, SpecField.GLAZING_COMPOSITION, SpecField.UG}),
        _GLAZED,
        _solid,
        also=frozenset({SpecField.SAFETY_GLAZING}),
        lights=True,
    ),
    _Need(
        "Uw", frozenset({SpecField.UW}), _GLAZED, lambda c: _solid(c) or _indoors(c), lights=True
    ),
    _Need("colour", frozenset({SpecField.COLOR}), frozenset(ItemKind), _temporary),
)
_SAID_AT_MOST = 3  # what other items say: a few values, not a chapter's every one
_ITEM_NUMBER = re.compile(r"^\s*(\d+(?:[.-]\d+)+[a-z]?)(?=\s)")


class RecapGap(BaseModel):
    """A cell an item cannot be priced without that nothing read fills: read its article
    again, then ask which value holds."""

    row: str = Field(description="The form row that takes the value.")
    needed: str = Field(description="What the cell needs: 'frame material', 'glazing'.")
    items: list[str] = Field(description="The items whose cell is empty, in recap order.")
    said: list[RecapValue] = Field(
        default_factory=list,
        description="What other items of their chapter say for it, each value once.",
    )
    said_by: list[str] = Field(
        default_factory=list,
        description="The item that says each of the values: its number, else its title.",
    )
    lang: Lang = Field(default="en", exclude=True, description="The language of its text.")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def text(self) -> str:
        """The question: "Which glazing? None was read for them; 5.2.1 has double vitrage"."""
        lang = self.lang
        none = "None was read for it" if len(self.items) == 1 else "None was read for them"
        by_item: dict[str, list[str]] = {}
        for who, v in zip(self.said_by, self.said, strict=True):
            by_item.setdefault(who, []).append(v.value)
        others = [
            tr("{who} has {said}", lang, who=who, said=tr(" and ", lang).join(said))
            for who, said in by_item.items()
        ]
        told = SEMICOLON[lang].join([tr(none, lang), *others])
        return f"{tr(f'Which {self.needed}?', lang)} {told}."


def gaps(recap: Recap, lang: Lang = "en") -> list[RecapGap]:
    """The cells an item cannot be priced without that nothing read fills, on the rows of
    its form: its frame material, a window's glazing and Uw (a door set's with fixed lights
    too), its colour. One per row and what the other items of the chapter, or an item
    with its title, say for it, with the items it is on. A line held to check fills the
    cell, as does a line the estimator added; a line removed does not. A repair or an
    adaptation of joinery that stays needs none; nor do solid panels glass, an indoor
    frame a Uw, a temporary door a colour or a blind in fabric or inside the glass a frame
    material. Its row and text are in ``lang``.
    """
    rows = recap.template.rows()
    found: dict[tuple[str, str, tuple[str, ...]], RecapGap] = {}
    for column in recap.columns:
        if column.kind is None or _REPAIR.search(column.title):
            continue
        for need in _NEEDS:
            lights = need.lights and with_lights(column.kind, column.title)
            if (column.kind not in need.kinds and not lights) or need.waived(column):
                continue
            at = [
                i
                for i, row in enumerate(rows)
                if set(row.fields) & need.fields and (not row.kinds or column.kind in row.kinds)
            ]
            if not at or _lines_for(column, at, need):
                continue
            said = _said_by_others(recap, column, at, need)
            key = (rows[at[0]].label, need.named, tuple(comparable(v.value) for v, _ in said))
            gap = found.setdefault(
                key,
                RecapGap(
                    row=tr(rows[at[0]].label, lang),
                    needed=need.named,
                    items=[],
                    said=[v for v, _ in said],
                    said_by=[who for _, who in said],
                    lang=lang,
                ),
            )
            gap.items.append(column.title)
    return list(found.values())


def _lines_for(column: RecapColumn, at: list[int], need: _Need) -> bool:
    """Whether a column's cells on these rows, or its lines to check, give the need, or
    a line of a field that gives it too on any row."""
    held = column.to_check or [[] for _ in column.cells]
    lines = [[*_shown(cell), *held[i]] for i, cell in enumerate(column.cells)]
    return any(v.field in need.fields for i in at for v in lines[i]) or any(
        v.field in need.also for found in lines for v in found
    )


def _said_by_others(
    recap: Recap, column: RecapColumn, at: list[int], need: _Need
) -> list[tuple[RecapValue, str]]:
    """The values other items of the same kind state for a need: in its own text, the
    sister article of the chapter that gives its glazing for all of them; in its own text
    or its chapter's, the article with its title that a variant repeats."""
    title = _bare_title(column.title)
    said: dict[str, tuple[RecapValue, str]] = {}
    for other in recap.columns:
        if other is column or other.kind is not column.kind:
            continue
        sister = column.group is not None and other.group == column.group
        twin = _bare_title(other.title) == title
        if not sister and not twin:
            continue
        for i in at:
            for v in _shown(other.cells[i]):
                if v.field in need.fields and (twin or not v.inherited):
                    said.setdefault(comparable(v.value), (v, _item_ref(other.title)))
    # one line per value: "4/16/4" is said by "double vitrage 4/16/4 argon"
    return distinct(said.values(), lambda s: s[0].value, lambda s: False)[:_SAID_AT_MOST]


def _bare_title(title: str) -> str:
    """An item's title without its number, to find the article a variant repeats."""
    m = _ITEM_NUMBER.match(title)
    return " ".join(fold(title[m.end() if m else 0 :]).split())


def _item_ref(title: str) -> str:
    """An item as a question names it: its article number, else its title."""
    m = _ITEM_NUMBER.match(title)
    return m.group(1) if m else title


def offered_on(recap: Recap, column: int, line: RecapValue) -> list[str]:
    """The items whose copy of a line to check it stands for: none for an item's own line."""
    if recap.columns[column].title == GENERAL_COLUMN:

        def copy(v: RecapValue) -> bool:
            return v.inherited and (v.field, v.value) == (line.field, line.value)

    elif line.inherited and line.chunk_id is not None:

        def copy(v: RecapValue) -> bool:
            return same_clause(v, line)

    else:
        return []
    holders = [
        c.title
        for c in recap.columns
        if c.title != GENERAL_COLUMN and any(copy(v) for cell in c.to_check for v in cell)
    ]
    return holders if len(holders) > 1 or recap.columns[column].title == GENERAL_COLUMN else []


def _offered(recap: Recap) -> list[tuple[str, str, RecapValue, list[str]]]:
    """The lines to check, as (column, row, line, items it stands for): a clause once."""
    rows = recap.template.rows()
    return [
        (recap.columns[c].title, rows[r].label, v, offered_on(recap, c, v))
        for c, r, v in offered_once(recap)
    ]


def _head_rows(recap: Recap, lang: Lang) -> list[list[object]]:
    """The rows above the form: each column's title, type, marks, sizes, chapter and so on."""
    columns = recap.columns
    rows: list[list[object]] = [
        ["", *(_safe(_title(c.title, lang)) for c in columns)],
        [tr("Type", lang), *(tr(KIND_LABELS[c.kind], lang) if c.kind else "" for c in columns)],
        [tr("Marks", lang), *(", ".join(c.codes) for c in columns)],
    ]
    if any(c.sizes for c in columns):
        sizes = ("\n".join(s.line(lang) for s in c.sizes) for c in columns)
        rows.append([tr("Sizes (mm)", lang), *(_safe(s) for s in sizes)])
    rows.append([tr("Chapter", lang), *(_safe(c.group or "") for c in columns)])
    if any(c.priced_apart for c in columns):
        apart = (c.priced_apart.line() if c.priced_apart else "" for c in columns)
        rows.append([tr("Priced apart", lang), *(_safe(a) for a in apart)])
    if recap.has_dpgf:
        lines = ("\n".join(ln.line(lang=lang) for ln in c.lines) for c in columns)
        rows.append([tr("DPGF lines", lang), *(_safe(ln) for ln in lines)])
    return rows


def _title(title: str, lang: Lang) -> str:
    """A column's title: an item's heading as the CCTP writes it, the general clauses'."""
    return tr(title, lang) if title == GENERAL_COLUMN else title


def recap_to_xlsx(
    recap: Recap,
    lang: Lang = "en",
    handover: Handover | None = None,
    sheet: SpecSheet | None = None,
) -> bytes:
    """The recap as a workbook: the form, every value with its quote, and what no item took.

    The lines to check have a sheet of their own, after the form: each with its quote and
    its rule's record, so the estimator can take the right ones into the recap. The sheets,
    heads and notes are in ``lang``; the tender's words stay as the CCTP writes them. With
    the firm's ``handover`` sheet drafted, it comes first, in the firm's layout, with its
    sources and its observations draft.
    """
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.styles import Alignment, Font, PatternFill  # noqa: PLC0415

    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2F4858")
    section_fill = PatternFill("solid", fgColor="DDE6EA")
    top = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    ws = wb.active
    ws.title = tr("Recap", lang)
    ws.append([_safe(tr("Technical recap (draft) - {filename}", lang, filename=recap.filename))])
    ws["A1"].font = Font(bold=True, size=13)
    offered = _offered(recap)
    asked = questions(recap, lang)
    found = gaps(recap, lang)
    ws.append([_note(recap, lang, offered=bool(offered), asked=bool(asked), found=bool(found))])
    ws["A2"].font = Font(italic=True, color="666666")
    for head in _head_rows(recap, lang):
        ws.append(head)
    body = ws.max_row + 1
    for row in ws.iter_rows(min_row=3, max_row=body - 1):
        for cell in row:
            cell.font, cell.fill, cell.alignment = head_font, head_fill, top
    index = 0
    for section in recap.template.sections:
        ws.append([_safe(tr(section.title, lang))])
        for cell in ws[ws.max_row][: len(recap.columns) + 1]:
            cell.font, cell.fill = Font(bold=True), section_fill
        for row in section.rows:
            lines = ["\n".join(v.line() for v in _shown(c.cells[index])) for c in recap.columns]
            ws.append([_safe(tr(row.label, lang)), *(_safe(t) for t in lines)])
            index += 1
    for row in ws.iter_rows(min_row=body):
        for cell in row:
            cell.alignment = top
    ws.column_dimensions["A"].width = 30
    for col in range(2, len(recap.columns) + 2):
        ws.column_dimensions[ws.cell(3, col).column_letter].width = 36
    ws.freeze_panes = f"B{body}"

    def add(
        name: str, write: Callable[[object], None], widths: dict[str, int], at: int | None = None
    ) -> None:
        sheet = wb.create_sheet(tr(name, lang), at)
        write(sheet)
        _header(sheet, head_font, head_fill, widths)

    add(
        "Sources", lambda s: _sources(s, recap, lang), {"A": 30, "B": 28, "C": 40, "F": 90, "G": 30}
    )
    if offered:
        widths = {"A": 30, "B": 28, "C": 40, "F": 90, "G": 40, "H": 50}
        add("To check", lambda s: _to_check(s, offered, lang), widths, 1)
    if asked:
        widths = {"A": 28, "B": 50, "C": 12, "D": 70}
        add("Questions", lambda s: _questions(s, asked, lang), widths, 2 if offered else 1)
    if found:
        widths = {"A": 28, "B": 60, "C": 70, "D": 70}
        at = 1 + bool(offered) + bool(asked)
        add("Empty cells", lambda s: _empty_cells(s, found, lang), widths, at)
    widths = {"B": 36, "C": 24, "D": 40, "F": 90}
    add("Not on an item", lambda s: _not_on_an_item(s, recap, lang), widths)
    if recap.has_dpgf:
        add("DPGF", lambda s: _dpgf(s, recap, lang), {"A": 30, "C": 36, "G": 70})
    _put_first(wb, handover, lang)
    return _saved(wb, sheet)


def _saved(wb: object, sheet: SpecSheet | None = None) -> bytes:
    """The workbook's bytes, marked with the version, rules and settings that made it."""
    from openpyxl import Workbook  # noqa: PLC0415

    from zelles.provenance import mark_workbook  # noqa: PLC0415

    assert isinstance(wb, Workbook)
    mark_workbook(wb, sheet)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _put_first(wb: object, handover: Handover | None, lang: Lang) -> None:
    """The firm's hand-over sheet and its sources, if it has one, before the recap, opened on."""
    from openpyxl import Workbook  # noqa: PLC0415

    from zelles.handover import add_handover_sheets  # noqa: PLC0415

    assert isinstance(wb, Workbook)
    if handover is None:
        return
    add_handover_sheets(wb, handover, lang)
    wb.active = 0


def _note(recap: Recap, lang: Lang, *, offered: bool, asked: bool, found: bool) -> str:
    """The line under the recap's title: what its marks mean and where the rest is."""
    lines = recap.unknown_numbers
    unknown = (
        "{n} DPGF lines carry an article number this CCTP does not have (DPGF sheet)"
        if lines > 1
        else "{n} DPGF line carries an article number this CCTP does not have (DPGF sheet)"
    )
    said = [
        "↑ read in a general clause of the item's chapter, not under the item itself",
        "lines of rules often wrong are on the To check sheet" if offered else "",
        "classes or colours an item shows two of are on the Questions sheet" if asked else "",
        "cells an item needs that nothing read fills are on the Empty cells sheet" if found else "",
    ]
    told = [tr(s, lang) for s in said if s]
    return " · ".join([*told, tr(unknown, lang, n=lines)] if lines else told)


def _dpgf(ws: object, recap: Recap, lang: Lang) -> None:
    """Every DPGF line, with the item it prices and how it was linked to it."""
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    heads = ["Item", "Linked by", "Check", "Sheet", "Row", "Article", "Designation", "Unit",
             "Quantity", "Marks", "Sizes"]  # fmt: skip
    ws.append([tr(head, lang, context="dpgf") for head in heads])
    placed = [(_title(c.title, lang), ln) for c in recap.columns for ln in c.lines]
    unlinked = tr("Not on an item", lang)
    for title, ln in [*placed, *((unlinked, ln) for ln in recap.unlinked)]:
        ws.append(
            [_safe(title), tr(ln.linked_by or "", lang), _safe(reword(ln.doubt or "", lang)),
             _safe(ln.sheet), ln.row,
             ln.number,
             _safe(ln.designation),
             "PM" if ln.for_memory else _safe(ln.unit or ""), ln.quantity,
             ", ".join(ln.marks), ", ".join(ln.dimensions)]
        )  # fmt: skip


def _to_check(
    ws: object, offered: list[tuple[str, str, RecapValue, list[str]]], lang: Lang
) -> None:
    """The lines to check, each with its quote, why it is not in the cells, and its items."""
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    heads = ["Column", "Row", "Value", "Page", "Inherited", "Quote", "Why", "Items"]
    ws.append([tr(head, lang) for head in heads])
    for title, label, v, items in offered:
        on = f"{len(items)}{COLON[lang]}" + "; ".join(items) if items else ""
        ws.append(
            [_safe(_title(title, lang)), _safe(tr(label, lang)), _safe(v.value), v.page,
             tr("yes", lang) if v.inherited else "", _safe(v.quote), _safe(reword_note(v.check, lang)),
             _safe(on)]
        )  # fmt: skip


def _sized(size: ItemSize, lang: Lang) -> str:
    written = tr("written {written}", lang, written=size.written) if size.written else ""
    said = [n for n in (written, tr(size.note or "", lang)) if n]
    return f"{size.size} ({', '.join(said)})" if said else size.size


def _sources(ws: object, recap: Recap, lang: Lang) -> None:
    """Every size and value of the recap with its page and quote, column by column."""
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    heads = ["Column", "Row", "Value", "Page", "Inherited", "Quote", "Review"]
    ws.append([tr(head, lang) for head in heads])
    rows = recap.template.rows()
    for column in recap.columns:
        title = _safe(_title(column.title, lang))
        for size in column.sizes:
            ws.append(
                [title, tr("Sizes (mm)", lang), _sized(size, lang), size.page, "",
                 _safe(size.quote), ""]
            )  # fmt: skip
        for row, cell in zip(rows, column.cells, strict=True):
            for v in _shown(cell):
                ws.append(
                    [title, _safe(tr(row.label, lang)), _safe(v.value), v.page,
                     tr("yes", lang) if v.inherited else "", _safe(v.quote),
                     _safe(_review_note(v, lang))]
                )  # fmt: skip


def _questions(ws: object, asked: list[RecapQuestion], lang: Lang) -> None:
    """The questions to ask before pricing: which of the classes or colours given holds,
    with the sentence that gives each, as they may describe two parts of one item."""
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    ws.append([tr(head, lang) for head in ("Row", "Question", "Pages", "Items", "Sources")])
    colon = COLON[lang]
    for q in asked:
        pages = ", ".join(dict.fromkeys(f"p. {v.page}" for v in q.values if v.page is not None))
        on = f"{len(q.items)}{colon}" + "; ".join(q.items)
        sources = "\n".join(
            f"{v.value}{f' (p. {v.page})' if v.page is not None else ''}{colon}{v.quote}"
            for v in q.values
        )
        ws.append([_safe(q.row), _safe(q.text), pages, _safe(on), _safe(sources)])


def _empty_cells(ws: object, found: list[RecapGap], lang: Lang) -> None:
    """The cells an item needs that nothing read fills, with what the other items of its
    chapter say for them: read the article again, then ask."""
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    ws.append([tr(head, lang) for head in ("Row", "Question", "Items", "Sources")])
    colon = COLON[lang]
    for gap in found:
        on = f"{len(gap.items)}{colon}" + "; ".join(gap.items)
        sources = "\n".join(
            f"{who}{colon}{v.value}{f' (p. {v.page})' if v.page is not None else ''}{colon}{v.quote}"
            for who, v in zip(gap.said_by, gap.said, strict=True)
        )
        ws.append([_safe(gap.row), _safe(gap.text), _safe(on), _safe(sources)])


def _not_on_an_item(ws: object, recap: Recap, lang: Lang) -> None:
    """The values of accessory, other-trade and other-work articles and of a price list
    bound into the CCTP, which no item takes."""
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    heads = ["Where", "Article", "Field", "Value", "Page", "Quote", "To check"]
    ws.append([tr(head, lang) for head in heads])
    groups_by_kind = (
        ("Accessory", recap.accessories),
        ("Other trade", recap.outside),
        ("Other work", recap.other_work),
        ("Price list", recap.price_list),
    )
    for where, groups in groups_by_kind:
        for heading, found in groups.items():
            for spec, value in found:
                ws.append(
                    [tr(where, lang), _safe(heading), tr(FIELD_CATALOG[spec].label, lang),
                     _safe(value.value), value.page, _safe(value.quote),
                     _safe(reword_note(value.check, lang))]
                )  # fmt: skip


def _header(ws: object, font: object, fill: object, widths: dict[str, int]) -> None:
    from openpyxl.styles import Alignment  # noqa: PLC0415
    from openpyxl.worksheet.worksheet import Worksheet  # noqa: PLC0415

    assert isinstance(ws, Worksheet)
    for cell in ws[1]:
        cell.font, cell.fill = font, fill
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for column, width in widths.items():
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "A2"
