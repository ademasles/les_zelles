"""The company's hand-over sheet: its own rows and team columns, one column drafted.

Some firms pass a tender from team to team on one sheet: a column per team (study,
survey, sales, works, design office), and rows that are mostly the firm's own option
list, each ticked or given a short value. Its layout is the firm's, kept with its data
(``ZEAL_RECAP_TEMPLATE``) like its recap forms, never in the code.

The draft fills one team's column from the recap. A value read in the tender ticks the
row it selects: a colour its colour row, a fitting mode its row, a sound insulation the
first line of an acoustic ladder that meets it. Every mark keeps the values that made it,
with their items, pages and quotes, and says why it is to check when it is: a rule often
wrong, two rows ticked in a one-choice list, two values for one figure. Rows that hold the
firm's product choices (a profile reference for a lining depth) have no fields: the
estimator fills them, as the draft cannot read them in a tender.
"""

from __future__ import annotations

import html
import io
import re
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from zeal.domain.documents import Chunk
from zeal.domain.items import ItemKind
from zeal.domain.spec import FIELD_CATALOG, SpecField
from zeal.domain.topics import known_topics, topic_of
from zeal.i18n import Lang, reword_note, tr
from zeal.recap import (
    GENERAL_COLUMN,
    Recap,
    RecapColumn,
    RecapValue,
    questions,
)
from zeal.retrieval.text import comparable, fold

# ------------------------------------------------------------------------------ form


class Ladder(BaseModel, frozen=True):
    """A rung of a ladder of options: the figures in dB a line of the list meets."""

    facade: float | None = Field(default=None, description="Facade sound insulation (DnT,A,tr).")
    joinery: float | None = Field(default=None, description="Joinery's own (Ra,tr, Rw+Ctr).")
    value: float | None = Field(default=None, description="One figure: an air inlet's Dn,e,w.")

    @model_validator(mode="after")
    def _some(self) -> Ladder:
        if self.facade is None and self.joinery is None and self.value is None:
            raise ValueError("a ladder line needs facade, joinery or value")
        return self


class FormRow(BaseModel, frozen=True):
    """A row of the sheet, and how the draft fills it.

    With fields only, the row takes their values ("Uw ="). ``tick`` words tick it when a
    value says one; ``ladder`` ticks the first line of its section's ladder that meets
    the figure read; ``other`` takes the values of its section no other row took;
    ``mentions`` flags the row when the tender says one of the words anywhere, to check;
    ``count`` adds up the DPGF quantities of the items of these kinds. A row without any
    is the estimator's.
    """

    label: str
    fields: tuple[SpecField, ...] = ()
    kinds: tuple[ItemKind, ...] = Field(
        default=(), description="Only items of these kinds fill the row (door hardware)."
    )
    topics: tuple[str, ...] = Field(
        default=(), description="Only values on these topics fill the row (installation)."
    )
    tick: tuple[str, ...] = ()
    ladder: Ladder | None = None
    other: bool = False
    mentions: tuple[str, ...] = ()
    count: tuple[ItemKind, ...] = ()

    @model_validator(mode="after")
    def _one_way(self) -> FormRow:
        ways = [bool(self.tick), self.ladder is not None, self.other, bool(self.mentions)]
        ways.append(bool(self.count))
        if sum(ways) > 1:
            raise ValueError(f"row {self.label!r}: tick, ladder, other, mentions or count, one")
        if (self.tick or self.ladder or self.other) and not self.fields:
            raise ValueError(f"row {self.label!r}: a row that ticks needs its fields")
        unknown = set(self.topics) - known_topics(self.fields)
        if unknown:
            raise ValueError(f"row {self.label!r}: no topic {sorted(unknown)} for its fields")
        return self


class FormSection(BaseModel, frozen=True):
    title: str
    one: bool = Field(default=False, description="One row of the list holds: tick only one.")
    rows: tuple[FormRow, ...]


class HandoverForm(BaseModel, frozen=True):
    """The firm's hand-over sheet: its header lines, team columns and rows, in printed order."""

    name: str
    materials: tuple[str, ...] = ()
    roles: tuple[str, ...] = Field(min_length=1, description="One column per team.")
    proposed: str = Field(description="The team column the draft fills.")
    header: tuple[str, ...] = Field(default=(), description="Lines above the rows: town, quote…")
    sections: tuple[FormSection, ...]

    @model_validator(mode="after")
    def _proposed_is_a_role(self) -> HandoverForm:
        if self.proposed not in self.roles:
            raise ValueError(f"proposed column {self.proposed!r} is not one of {self.roles}")
        return self


def is_form(data: dict[str, object]) -> bool:
    """Whether a TOML file is a hand-over sheet (it has team columns), not a recap form."""
    return "roles" in data


def load_forms(path: Path) -> list[HandoverForm]:
    """The firm's hand-over sheets among its TOML forms (a file, or a folder of them)."""
    files = sorted(path.glob("*.toml")) if path.is_dir() else [path]
    found = [tomllib.loads(f.read_text(encoding="utf-8")) for f in files]
    return [HandoverForm.model_validate(data) for data in found if is_form(data)]


def choose_form(forms: Sequence[HandoverForm], recap: Recap) -> HandoverForm | None:
    """The sheet for the material most of the recap's items are made of; the first on a tie."""
    if not forms:
        return None
    materials = [
        comparable(v.value)
        for column in recap.columns
        for cell in column.cells
        for v in cell
        if v.field == SpecField.FRAME_MATERIAL and not v.inherited
    ]

    def votes(form: HandoverForm) -> int:
        words = [comparable(m) for m in form.materials]
        return sum(any(re.search(rf"\b{re.escape(w)}", m) for w in words) for m in materials)

    return max(forms, key=votes)


# ------------------------------------------------------------------------------ draft

Mark = Literal["", "X", "value", "?"]


class Evidence(BaseModel):
    """A value behind a mark, with where the tender says it."""

    value: str
    field: SpecField | None = None
    page: int | None = None
    quote: str = ""
    chunk_id: str | None = Field(default=None, description="The passage it is read in.")
    items: list[str] = Field(default_factory=list, description="The columns it is read on.")
    check: str | None = Field(default=None, description="Why it is only offered to check.")


class FilledRow(BaseModel):
    label: str
    mark: Mark = ""
    text: str = Field(default="", description="What the drafted cell shows: X, a value, ?.")
    evidence: list[Evidence] = Field(default_factory=list)
    check: list[str] = Field(default_factory=list, description="Why the mark is to check.")
    manual: bool = Field(default=False, description="The estimator's row: nothing fills it.")

    @property
    def doubtful(self) -> bool:
        """To check: for a reason of its own, or because every value behind it is."""
        held = bool(self.evidence) and all(ev.check for ev in self.evidence)
        return bool(self.check) or held


class FilledSection(BaseModel):
    title: str
    rows: list[FilledRow]


class Entry(BaseModel):
    """What a person wrote in one cell of the sheet: it stands over the draft."""

    section: str = Field(max_length=500)
    row: str = Field(max_length=500)
    role: str = Field(max_length=200)
    text: str | None = Field(
        default=None,
        max_length=2000,
        description="Empty clears the draft's mark; null, in a change, goes back to the draft.",
    )
    by: str | None = None
    at: str | None = None


class Edits(BaseModel):
    """Everything people wrote on a tender's sheet, kept beside it (``handover.json``)."""

    cells: list[Entry] = Field(default_factory=list)
    header: dict[str, str] = Field(default_factory=dict)
    observations: str | None = Field(
        default=None, max_length=20000, description="The observations as written; None: the draft."
    )
    by: str | None = None
    at: str | None = None

    def cell(self, section: str, row: str, role: str) -> Entry | None:
        return next(
            (e for e in self.cells if (e.section, e.row, e.role) == (section, row, role)), None
        )


class Handover(BaseModel):
    """The hand-over sheet of one tender, its proposed column drafted, with what people
    wrote over it."""

    filename: str
    form: str
    roles: list[str]
    proposed: str
    header: list[str]
    sections: list[FilledSection]
    observations: list[str] = Field(default_factory=list)
    edits: Edits = Field(default_factory=Edits)

    def written(self, section: str, row: str, role: str) -> Entry | None:
        return self.edits.cell(section, row, role)

    def observations_text(self) -> list[str]:
        """The observations as written when someone wrote them, else the draft."""
        if self.edits.observations is None:
            return self.observations
        return [line for line in self.edits.observations.splitlines() if line.strip()]


def edit(handover: Handover, edits: Edits, change: Edits, by: str | None, at: str) -> Edits:
    """``edits`` with ``change`` written over it: a cell whose text is None goes back to
    the draft. Cells, header lines and roles must be the sheet's own."""
    rows = {(s.title, r.label) for s in handover.sections for r in s.rows}
    kept = {(e.section, e.row, e.role): e for e in edits.cells}
    for entry in change.cells:
        if (entry.section, entry.row) not in rows or entry.role not in handover.roles:
            raise ValueError(f"the sheet has no cell {entry.section} / {entry.row} / {entry.role}")
        kept.pop((entry.section, entry.row, entry.role), None)
        if entry.text is not None:
            kept[(entry.section, entry.row, entry.role)] = entry.model_copy(
                update={"text": entry.text.strip(), "by": by, "at": at}
            )
    header = dict(edits.header)
    for line, text in change.header.items():
        if line not in handover.header:
            raise ValueError(f"the sheet has no header line {line}")
        if text.strip():
            header[line] = text.strip()
        else:
            header.pop(line, None)
    result = Edits(cells=list(kept.values()), header=header, observations=edits.observations,
                   by=edits.by, at=edits.at)  # fmt: skip
    if "observations" in change.model_fields_set:
        result.observations = change.observations
        result.by, result.at = by, at
    return result


_DB = re.compile(r"(\d{2}(?:[.,]\d)?)\s*db\b", re.IGNORECASE)
_FACADE = re.compile(r"\bdnt\b|\bd\s*n\s*t\b|isolement|fa[cç]ade|\bd2m", re.IGNORECASE)
_JOINERY = re.compile(
    r"\br\s*a\s*,?\s*tr\b|\brw\b|affaiblissement|menuiseries?|ch[aâ]ssis", re.IGNORECASE
)
_ELEMENT = re.compile(
    r"\bd\s*n\s*,?\s*e\b|coffres?\b|entr[ée]es?\s+d.air|grilles?\b|bouches?\b", re.IGNORECASE
)
_COUNTED_UNITS = re.compile(
    r"^(u|un|unit[eé]?s?|nb|nbre|nombre|ens|ensembles?|pces?|pi[eè]ces?|p)\.?$", re.IGNORECASE
)
_SHOWN_VALUES = 3


def _values(recap: Recap, row: FormRow) -> list[tuple[RecapColumn, RecapValue, bool]]:
    """The values a row may take, from every column (or the items of its kinds), each with
    whether it is only offered to check."""
    found = []
    rows = recap.template.rows()
    for column in recap.columns:
        if row.kinds and column.kind not in row.kinds:
            continue
        for at, (cell, held) in enumerate(zip(column.cells, _held(column), strict=True)):
            fields = rows[at].fields
            for value, offered in [*((v, False) for v in cell), *((v, True) for v in held)]:
                if value.review == "removed":
                    continue
                field = value.field or (fields[0] if len(fields) == 1 else None)
                if field not in row.fields:
                    continue
                if row.topics and topic_of(field, value.value) not in row.topics:
                    continue
                found.append((column, value.model_copy(update={"field": field}), offered))
    return found


def _held(column: RecapColumn) -> list[list[RecapValue]]:
    return column.to_check or [[] for _ in column.cells]


def _evidence(values: Sequence[tuple[RecapColumn, RecapValue, bool]]) -> list[Evidence]:
    """Each value once, with the columns it is read on."""
    merged: dict[tuple[object, ...], Evidence] = {}
    for column, value, offered in values:
        key = (value.field, comparable(value.value), value.page)
        title = column.title
        if key not in merged:
            check = (value.check or "offered to check") if offered else None
            merged[key] = Evidence(
                value=value.value, field=value.field, page=value.page, quote=value.quote,
                chunk_id=value.chunk_id, check=check,
            )  # fmt: skip
        if title not in merged[key].items:
            merged[key].items.append(title)
    return list(merged.values())


def _says_word(value: Evidence, words: Sequence[str]) -> bool:
    said = comparable(value.value)
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(comparable(w))}(?![a-z0-9])", said) for w in words
    )


def _decibels(value: Evidence) -> float | None:
    m = _DB.search(value.value) or _DB.search(value.quote)
    return float(m.group(1).replace(",", ".")) if m else None


def _element(value: Evidence) -> bool:
    """Whether a figure is a small element's own rating (Dn,e,w of a box or an inlet)."""
    at = value.quote.find(value.value)
    before = value.quote[max(0, at - 60) : at] if at >= 0 else ""
    return bool(_ELEMENT.search(value.value) or _ELEMENT.search(before))


def _indicator(value: Evidence) -> str:
    """Whether a figure is the facade's or the joinery's own: by its own words, else by the
    words just before it in its sentence; the joinery's when nothing says."""
    if _JOINERY.search(value.value):
        return "joinery"
    if _FACADE.search(value.value):
        return "facade"
    at = value.quote.find(value.value)
    before = value.quote[max(0, at - 80) : at] if at >= 0 else value.quote
    near = _FACADE.search(before[-50:]) or (not _JOINERY.search(before) and _FACADE.search(before))
    return "facade" if near else "joinery"


def _rung(rows: Sequence[FormRow], need: dict[str, float]) -> int | None:
    """The first ladder line that meets what the tender asks: by the joinery's own figure
    if it gives one, else by the facade's, else by the single figure of the ladder."""
    for indicator in ("joinery", "facade", "value"):
        if indicator not in need:
            continue
        rungs = [
            (getattr(r.ladder, indicator), i)
            for i, r in enumerate(rows)
            if r.ladder and getattr(r.ladder, indicator) is not None
        ]
        meeting = sorted((v, i) for v, i in rungs if v >= need[indicator])
        if rungs:
            return meeting[0][1] if meeting else None
    return None


def _fill_section(recap: Recap, section: FormSection, chunks: Sequence[Chunk]) -> FilledSection:
    filled: list[FilledRow] = []
    used: set[tuple[object, ...]] = set()
    ladder_rows = [r for r in section.rows if r.ladder]
    rung_at: int | None = None
    ladder_ev: list[Evidence] = []
    if ladder_rows:
        values = _evidence([v for r in ladder_rows[:1] for v in _values(recap, r)])
        only_value = all(r.ladder and r.ladder.value is not None for r in ladder_rows)
        need: dict[str, float] = {}
        for ev in values:
            db = _decibels(ev)
            if db is None or (not only_value and _element(ev)):
                continue  # a shutter box's or an air inlet's own rating is no rung
            indicator = "value" if only_value else _indicator(ev)
            if db > need.get(indicator, 0):
                need[indicator] = db
            ladder_ev.append(ev)
        rung_at = _rung(ladder_rows, need)
        if rung_at is not None:
            used |= {_key(ev) for ev in ladder_ev}
    for row in section.rows:
        if row.ladder:
            if rung_at is not None and ladder_rows[rung_at] is row:
                filled.append(_ticked(row, ladder_ev))
            else:
                filled.append(FilledRow(label=row.label))
        elif row.tick:
            said = [ev for ev in _evidence(_values(recap, row)) if _says_word(ev, row.tick)]
            used |= {_key(ev) for ev in said}
            filled.append(_ticked(row, said) if said else FilledRow(label=row.label))
        elif row.mentions:
            filled.append(_mentioned(row, chunks))
        elif row.count:
            filled.append(_counted(recap, row))
        elif row.fields and not row.other:
            filled.append(_valued(row, _evidence(_values(recap, row))))
        else:
            filled.append(FilledRow(label=row.label, manual=not row.other))
    for at, row in enumerate(section.rows):
        if row.other:
            left = [ev for ev in _evidence(_values(recap, row)) if _key(ev) not in used]
            filled[at] = _valued(row, left)
    ticked = [r for r in filled if r.mark == "X"]
    if section.one and len(ticked) > 1:
        for r in ticked:
            r.check.append("several lines of this list are ticked: keep one")
    return FilledSection(title=section.title, rows=filled)


def _key(ev: Evidence) -> tuple[object, ...]:
    return (ev.field, comparable(ev.value), ev.page)


def _ticked(row: FormRow, evidence: list[Evidence]) -> FilledRow:
    return FilledRow(label=row.label, mark="X", text="X", evidence=evidence)


def _valued(row: FormRow, evidence: list[Evidence]) -> FilledRow:
    if not evidence:
        return FilledRow(label=row.label)
    shown = list(dict.fromkeys(ev.value for ev in evidence))
    text = "; ".join(shown[:_SHOWN_VALUES])
    if len(shown) > _SHOWN_VALUES:
        text += f" (+{len(shown) - _SHOWN_VALUES})"
    check: list[str] = []
    numeric = [f for f in row.fields if FIELD_CATALOG[f].numeric]
    if numeric and len(shown) > 1:
        check.append("the tender gives several values: say which holds")
    return FilledRow(label=row.label, mark="value", text=text, evidence=evidence, check=check)


def _mentioned(row: FormRow, chunks: Sequence[Chunk]) -> FilledRow:
    """A row the tender only mentions ("amiante"): never ticked, flagged with the passages."""
    found: list[Evidence] = []
    words = [fold(w) for w in row.mentions]
    for chunk in chunks:
        text = fold(chunk.text)  # the same length as the text, so its offsets hold
        for w in words:
            m = re.search(rf"(?<![a-z0-9]){re.escape(w)}", text)
            if m:
                start = chunk.text.find(" ", max(0, m.start() - 120)) + 1
                start = start if 0 < start <= m.start() else max(0, m.start() - 120)
                end = chunk.text.rfind(" ", m.end(), m.end() + 160)
                end = end if end > 0 else m.end() + 160
                quote = " ".join(chunk.text[start:end].split())
                found.append(
                    Evidence(value=w, page=chunk.page_at(m.start()), quote=quote, chunk_id=chunk.id)
                )
                break
    if not found:
        return FilledRow(label=row.label)
    return FilledRow(
        label=row.label, mark="?", text="?", evidence=found,
        check=["the tender mentions it: read the passages and answer"],
    )  # fmt: skip


def _counted(recap: Recap, row: FormRow) -> FilledRow:
    """The DPGF quantities of the items of these kinds, summed: a lead, to check."""
    total = 0.0
    evidence = []
    for column in recap.columns:
        if column.kind not in row.count:
            continue
        lines = [
            ln
            for ln in column.lines
            if not ln.doubt and not ln.for_memory and ln.quantity is not None
            and (ln.unit is None or _COUNTED_UNITS.match(ln.unit.strip()))
        ]  # fmt: skip
        if not lines:
            continue
        amount = sum(ln.quantity or 0 for ln in lines)
        total += amount
        rows = ", ".join(str(ln.row) for ln in lines)
        evidence.append(
            Evidence(value=f"{amount:g}", items=[column.title], quote=f"DPGF rows {rows}")
        )
    if not evidence:
        return FilledRow(label=row.label)
    return FilledRow(
        label=row.label, mark="value", text=f"{total:g}", evidence=evidence,
        check=["summed from the DPGF lines linked to the items: check"],
    )  # fmt: skip


def fill_form(
    recap: Recap, form: HandoverForm, chunks: Sequence[Chunk] = (), lang: Lang = "en"
) -> Handover:
    """Draft the proposed column of the firm's sheet from a recap (reviewed or not)."""
    return Handover(
        filename=recap.filename,
        form=form.name,
        roles=list(form.roles),
        proposed=form.proposed,
        header=list(form.header),
        sections=[_fill_section(recap, s, chunks) for s in form.sections],
        observations=observations(recap, lang),
    )


def handover_in(handover: Handover, lang: Lang) -> Handover:
    """The sheet as the web app shows it in ``lang``: why its marks and values are to
    check. The firm's rows, sections and columns stay in the firm's own words."""
    if lang == "en":
        return handover
    said = handover.model_copy(deep=True)
    for section in said.sections:
        for row in section.rows:
            row.check = [reword_note(c, lang) for c in row.check]
            for ev in row.evidence:
                ev.check = reword_note(ev.check, lang) or None
    return said


# ------------------------------------------------------------------------------ observations


def observations(recap: Recap, lang: Lang = "en") -> list[str]:
    """A draft of the sheet's last page: what is priced apart, out of the lot, to ask, and
    where the CCTP and the DPGF disagree. The estimator rewrites it; nothing here is final."""
    said: list[str] = []
    items = [c for c in recap.columns if c.title != GENERAL_COLUMN]
    for column in items:
        if column.priced_apart:
            said.append(
                tr("Priced apart: {item}: {why}", lang, item=column.title,
                   why=column.priced_apart.line())
            )  # fmt: skip
    for heading in recap.outside:
        said.append(tr("Other trade (out of the lot?): {heading}", lang, heading=heading))
    for heading in recap.other_work:
        said.append(
            tr("Existing joinery removed, kept or fitted: {heading}", lang, heading=heading)
        )
    for q in questions(recap, lang):
        said.append(tr("To ask: {question}", lang, question=q.text))
    for column in items:
        if any(s.dpgf is False for s in column.sizes):
            said.append(tr("CCTP and DPGF sizes differ: {item}", lang, item=column.title))
    if recap.unlinked:
        said.append(tr("{n} DPGF lines price no item of the CCTP", lang, n=len(recap.unlinked)))
    return said


# ------------------------------------------------------------------------------ print


def _sources_line(ev: Evidence, lang: Lang) -> str:
    page = f" (p. {ev.page})" if ev.page is not None else ""
    on = f" [{_where(ev.items, lang)}]" if ev.items else ""
    check = f" ? {reword_note(ev.check, lang)}" if ev.check else ""
    return f"{ev.value}{page}{on}{check}"


def _where(items: Sequence[str], lang: Lang) -> str:
    """The columns a value is read on: the general clauses alone stand for the items that
    inherit them."""
    if GENERAL_COLUMN in items:
        others = len(items) - 1
        said = tr(GENERAL_COLUMN, lang)
        return f"{said} (+{others})" if others else said
    return ", ".join(items)


def _column_title(title: str, lang: Lang) -> str:
    return tr(title, lang) if title == GENERAL_COLUMN else title


_LEAD = (
    "Draft from {filename}: the {role} column is proposed by the tool, to correct. Marks with ?"
    " are to check; each number leads to its sources."
)


def handover_html(handover: Handover, lang: Lang = "en") -> str:
    """The sheet as a page to read on screen and print: the firm's rows and team columns,
    the proposed column drafted, each mark numbered to its sources under the sheet."""
    e = html.escape
    notes: list[str] = []
    body: list[str] = []
    cols = len(handover.roles)
    for section in handover.sections:
        body.append(f'<tr class="section"><th colspan="{cols + 1}">{e(section.title)}</th></tr>')
        for row in section.rows:
            cells = []
            for role in handover.roles:
                written = handover.written(section.title, row.label, role)
                if written is not None:
                    by = f' title="{e(written.by)}"' if written.by else ""
                    cells.append(f'<td class="role written"{by}>{e(written.text or "")}</td>')
                    continue
                if role != handover.proposed or not row.mark:
                    cells.append('<td class="role"></td>')
                    continue
                notes.append(_note_html(row, lang))
                n = len(notes)
                doubt = " doubt" if row.doubtful else ""
                mark = f"{e(row.text)}{' ?' if row.doubtful and row.mark != '?' else ''}"
                title = e("\n".join(_sources_line(ev, lang) for ev in row.evidence))
                cells.append(
                    f'<td class="role proposed{doubt}" title="{title}">{mark}'
                    f'<a class="ref" href="#n{n}">{n}</a></td>'
                )
            label_class = ' class="manual"' if row.manual else ""
            body.append(f"<tr><td{label_class}>{e(row.label)}</td>{''.join(cells)}</tr>")
    heads = "".join(
        f'<th class="{"proposed" if r == handover.proposed else ""}">{e(r)}</th>'
        for r in handover.roles
    )
    header = "".join(
        f'<div class="field"><span>{e(h)}</span><span class="blank">'
        f"{e(handover.edits.header.get(h, ''))}</span></div>"
        for h in handover.header
    )
    observations_html = "".join(f"<li>{e(o)}</li>" for o in handover.observations_text())
    obs_title = (
        "Observations" if handover.edits.observations is not None else "Observations (draft)"
    )
    sources = "".join(f'<li id="n{i}">{n}</li>' for i, n in enumerate(notes, start=1))

    def t(text: str) -> str:
        return e(tr(text, lang))

    lead = e(tr(_LEAD, lang, filename=handover.filename, role=handover.proposed))
    nothing = f"<li>{t('Nothing found to note.')}</li>"
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8">
<title>{e(handover.form)} - {e(handover.filename)}</title>
<link rel="stylesheet" href="/handover.css"></head>
<body>
<header><h1>{e(handover.form)}</h1>
<p class="muted">{lead}</p>
<div class="head">{header}</div></header>
<table class="sheet"><thead><tr><th></th>{heads}</tr></thead><tbody>{"".join(body)}</tbody></table>
<section class="observations"><h2>{t(obs_title)}</h2>
<ul>{observations_html or nothing}</ul></section>
<section class="sources"><h2>{t("Sources of the proposed column")}</h2><ol>{sources}</ol></section>
</body></html>
"""


def _note_html(row: FilledRow, lang: Lang) -> str:
    e = html.escape
    lines = "".join(
        f"<div><b>{e(ev.value)}</b>{f' (p. {ev.page})' if ev.page is not None else ''}"
        f"{' · ' + e(_where(ev.items, lang)) if ev.items else ''}"
        f"{f' — <q>{e(ev.quote)}</q>' if ev.quote else ''}"
        f"{f' <i>{e(reword_note(ev.check, lang))}</i>' if ev.check else ''}</div>"
        for ev in row.evidence
    )
    why = "".join(f'<div class="why">? {e(tr(c, lang))}</div>' for c in row.check)
    return f'<span class="row">{e(row.label)}</span>{lines}{why}'


# ------------------------------------------------------------------------------ workbook


def add_handover_sheets(wb: object, handover: Handover, lang: Lang = "en") -> None:
    """The sheet first in the workbook, in the firm's layout, each drafted cell commented
    with its sources; then every mark with its values, items, pages and quotes; then the
    observations draft."""
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.comments import Comment  # noqa: PLC0415
    from openpyxl.styles import Alignment, Font, PatternFill  # noqa: PLC0415

    assert isinstance(wb, Workbook)
    bold, top = Font(bold=True), Alignment(wrap_text=True, vertical="top")
    section_fill = PatternFill("solid", fgColor="DDE6EA")
    proposed_fill = PatternFill("solid", fgColor="EAF4EA")
    doubt_fill = PatternFill("solid", fgColor="FFF2CC")
    ws = wb.create_sheet(_sheet(tr("Hand-over", lang)), 0)
    ws.append([_cell(handover.form)])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([_cell(tr(_LEAD, lang, filename=handover.filename, role=handover.proposed))])
    ws["A2"].font = Font(italic=True, color="666666")
    for line in handover.header:
        ws.append([_cell(line), _cell(handover.edits.header.get(line, ""))])
    ws.append(["", *handover.roles])
    for cell in ws[ws.max_row]:
        cell.font = bold
    proposed_col = 2 + handover.roles.index(handover.proposed)
    for section in handover.sections:
        ws.append([_cell(section.title)])
        for cell in ws[ws.max_row][: len(handover.roles) + 1]:
            cell.font, cell.fill = bold, section_fill
        for row in section.rows:
            ws.append([_cell(row.label)])
            for at, role in enumerate(handover.roles, start=2):
                written = handover.written(section.title, row.label, role)
                if written is not None:
                    ws.cell(ws.max_row, at).value = _cell(written.text or "")
            if not row.mark or handover.written(section.title, row.label, handover.proposed):
                continue
            cell = ws.cell(ws.max_row, proposed_col)
            cell.value = _cell(f"{row.text}{' ?' if row.doubtful and row.mark != '?' else ''}")
            cell.fill = doubt_fill if row.doubtful else proposed_fill
            note = "\n".join([
                *(_sources_line(ev, lang) for ev in row.evidence),
                *(f"? {tr(c, lang)}" for c in row.check),
            ])  # fmt: skip
            cell.comment = Comment(_cell(note)[:2000], "zeal", width=360, height=160)
    for row in ws.iter_rows(min_row=3):
        for cell in row:
            cell.alignment = top
    ws.column_dimensions["A"].width = 48
    for col in range(2, len(handover.roles) + 2):
        ws.column_dimensions[ws.cell(1, col).column_letter].width = 16
    ws.column_dimensions[ws.cell(1, proposed_col).column_letter].width = 28
    ws.print_options.gridLines = True
    ws.page_setup.fitToWidth = 1

    src = wb.create_sheet(_sheet(tr("Hand-over sources", lang)), 1)
    heads = ["Section", "Row", "Mark", "Value", "Items", "Page", "Quote", "To check"]
    src.append([tr(h, lang) for h in heads])
    for section in handover.sections:
        for row in section.rows:
            if not row.mark:
                continue
            why = "; ".join(tr(c, lang) for c in row.check)
            for ev in row.evidence or [Evidence(value="")]:
                src.append(
                    [_cell(section.title), _cell(row.label), _cell(row.text), _cell(ev.value),
                     _cell(", ".join(_column_title(i, lang) for i in ev.items)), ev.page,
                     _cell(ev.quote), _cell("; ".join(w for w in (reword_note(ev.check, lang), why) if w))]
                )  # fmt: skip
    for cell in src[1]:
        cell.font = bold
    for column, width in {"A": 24, "B": 36, "C": 16, "D": 36, "E": 30, "G": 80, "H": 40}.items():
        src.column_dimensions[column].width = width
    src.freeze_panes = "A2"

    written = handover.edits.observations is not None
    title = tr("Observations" if written else "Observations (draft)", lang)
    obs = wb.create_sheet(_sheet(title), 2)
    obs.append([title])
    obs["A1"].font = bold
    for line in handover.observations_text() or [tr("Nothing found to note.", lang)]:
        obs.append([_cell(line)])
    obs.column_dimensions["A"].width = 120


_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _cell(text: str) -> str:
    """Text safe in a cell: no control characters, and never read as a formula."""
    text = _ILLEGAL.sub("", text)
    return f" {text}" if text.startswith("=") else text


def _sheet(name: str) -> str:
    return re.sub(r"[\[\]:*?/\\]", "", name)[:31]


def handover_xlsx(handover: Handover, lang: Lang = "en") -> bytes:
    """The sheet alone, as a workbook."""
    from openpyxl import Workbook  # noqa: PLC0415

    wb = Workbook()
    blank = wb.active
    add_handover_sheets(wb, handover, lang)
    wb.remove(blank)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


__all__ = [
    "Edits",
    "Entry",
    "Evidence",
    "FilledRow",
    "FilledSection",
    "FormRow",
    "FormSection",
    "Handover",
    "HandoverForm",
    "Ladder",
    "add_handover_sheets",
    "edit",
    "choose_form",
    "fill_form",
    "handover_html",
    "handover_xlsx",
    "is_form",
    "load_forms",
    "observations",
]
