"""The estimator's review of a drafted recap: lines kept, edited, removed or added.

A review is the list of changes the estimator made, each naming its cell (the column's
title and the row's label), the line's field and the line as the estimator saw it. Replayed
on a fresh draft, the changes give the recap the estimator sends. A change to a general
clause also reaches the items that inherit it, so a wrong general value is fixed once.

Two measures follow from a review: the share of drafted lines kept as they are (pasteable,
the recap gate of the roadmap), and the time from the first change to the last. Lines
offered to check are not drafted lines: one the estimator takes into the recap counts as
added, and keeps its page and quote. A clause offered to check for several items, in the
general clauses or under their parent heading, counts once, not again on each item. The lines that stand after the review are the tender's draft
keys, in the answer-key format of docs/annotation.md, so a checked review becomes one more
keyed tender.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field

from zelles.domain.spec import FIELD_CATALOG, Category, SpecField
from zelles.i18n import Lang, reword, reword_note
from zelles.recap import (
    GENERAL_COLUMN,
    Recap,
    RecapColumn,
    RecapGap,
    RecapQuestion,
    RecapValue,
    gaps,
    offered_once,
    questions,
    same_clause,
)
from zelles.retrieval.text import comparable

Change = Literal["edit", "remove", "restore", "add", "leave"]
EXPECTED_DRAFT = "expected.draft.json"
ITEMS_DRAFT = "items.draft.json"


class ReviewAction(BaseModel):
    """One change the estimator made to a line of the recap."""

    column: str = Field(
        max_length=500, description="The column's title: an item, or the general clauses."
    )
    row: str = Field(max_length=500, description="The row's label on the form.")
    field: SpecField
    action: Change
    value: str = Field(
        default="", max_length=4000, description="The line as the estimator saw it; empty to add."
    )
    new_value: str | None = Field(default=None, max_length=4000)
    at: datetime | None = None
    by: str | None = Field(
        default=None,
        description="Who made it, as the server signed them in; not read from a request.",
    )


class ReviewCounts(BaseModel):
    drafted: int = Field(default=0, description="Lines the draft showed.")
    kept: int = Field(default=0, description="Drafted lines the estimator left as they were.")
    edited: int = 0
    removed: int = 0
    added: int = 0
    taken: int = Field(
        default=0,
        description="Lines to check the estimator took into the recap (also added), each once.",
    )
    to_check: int = Field(
        default=0, description="Lines to check left out of the recap: a shared clause once."
    )
    left: int = Field(
        default=0, description="Lines to check the estimator read and left out, each once."
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def pasteable(self) -> float:
        """The share of drafted lines that needed no change."""
        return self.kept / self.drafted if self.drafted else 0.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def from_draft(self) -> float:
        """The share of the reviewed recap's lines that came from the draft unchanged."""
        final = self.kept + self.edited + self.added
        return self.kept / final if final else 0.0


class ReviewedRecap(BaseModel):
    recap: Recap
    counts: ReviewCounts
    minutes: float | None = Field(
        default=None, description="From the first change to the last, the estimator's time."
    )
    unmatched: int = Field(
        default=0, description="Changes to lines the current draft no longer shows."
    )
    questions: list[RecapQuestion] = Field(
        default_factory=list,
        description="Classes an item still shows two of after the review: which holds?",
    )
    gaps: list[RecapGap] = Field(
        default_factory=list,
        description="Cells an item needs that are still empty after the review: which value?",
    )


@dataclass
class _Line:
    field: SpecField
    drafted: RecapValue | None  # None for a line the estimator added
    current: str | None  # None once removed


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _bound(spec_field: SpecField, text: str) -> float | None:
    """The number a measured field's line states ("Uw ≤ 1,3 W/m².K" is 1.3)."""
    if not FIELD_CATALOG[spec_field].numeric:
        return None
    match = _NUMBER.search(text)
    return float(match.group().replace(",", ".")) if match else None


def _apply(lines: list[_Line], change: ReviewAction, *, inherited_only: bool = False) -> bool:
    """Apply one change to a cell's lines; False when no line of the cell is the one named."""

    def find(wanted: str, *, drafted: bool = False) -> _Line | None:
        for line in lines:
            if line.field != change.field:
                continue
            if inherited_only and not (line.drafted is not None and line.drafted.inherited):
                continue
            text = line.drafted.value if drafted and line.drafted else line.current
            if text is not None and text == wanted:
                return line
        return None

    value = _clean(change.value)
    if change.action == "add":
        added = _clean(change.new_value)
        if inherited_only or not added:
            return False
        if find(added) is None:
            lines.append(_Line(change.field, None, added))
        return True
    if change.action == "restore":
        line = find(value, drafted=True)
        if line is None or line.drafted is None:
            return False
        line.current = line.drafted.value
        return True
    line = find(value)
    if line is None:
        return False
    if change.action == "remove":
        if line.drafted is None:
            lines.remove(line)
        else:
            line.current = None
        return True
    edited = _clean(change.new_value)
    if not edited:
        return False
    line.current = edited
    return True


def _shown(line: _Line) -> RecapValue:
    drafted = line.drafted
    if drafted is None:
        text = line.current or ""
        return RecapValue(
            value=text, field=line.field, numeric=_bound(line.field, text), review="added"
        )
    if line.current is None:
        return drafted.model_copy(update={"review": "removed", "drafted": drafted.value})
    if line.current == drafted.value:
        return drafted
    return drafted.model_copy(
        update={
            "value": line.current,
            "numeric": _bound(line.field, line.current),
            "review": "edited",
            "drafted": drafted.value,
        }
    )


def _offers(column: RecapColumn, row: int, field: SpecField, text: str) -> bool:
    """Whether an item offers to check, on a row, a general clause it would inherit."""
    offered = column.to_check[row] if row < len(column.to_check) else []
    return any(v.inherited and v.field == field and _clean(v.value) == text for v in offered)


def _spread(lines: list[_Line], change: ReviewAction, column: RecapColumn, row: int) -> bool:
    """A general clause's change, on an item that inherits the clause.

    The item shows the clause in its cell, or offers it to check: taking the clause in the
    general clauses takes it on the item too, and removing it there takes it back out.
    """
    if change.action == "add":
        return _offers(column, row, change.field, _clean(change.new_value)) and _apply(
            lines, change
        )
    applied = _apply(lines, change, inherited_only=True)
    if change.action == "remove" and _offers(column, row, change.field, _clean(change.value)):
        applied = _apply(lines, change) or applied
    return applied


def _clause(column: RecapColumn, row: int, field: SpecField, text: str) -> RecapValue | None:
    """The inherited clause an item offers to check on a row, read from a passage."""
    offered = column.to_check[row] if row < len(column.to_check) else []
    for v in offered:
        if v.inherited and v.chunk_id is not None and v.field == field and _clean(v.value) == text:
            return v
    return None


def _shared(grid: list[list[list[_Line]]], recap: Recap, change: ReviewAction, row: int) -> bool:
    """A clause several items inherit, taken or taken back on one of them: on all of them."""
    if change.action not in ("add", "remove"):
        return False
    text = _clean(change.new_value if change.action == "add" else change.value)
    first = next(c for c in recap.columns if c.title == change.column)
    clause = _clause(first, row, change.field, text)
    if clause is None:
        return False
    applied = False
    for c, column in enumerate(recap.columns):
        if column.title in (change.column, GENERAL_COLUMN):
            continue
        for r, cell in enumerate(grid[c]):
            other = _clause(column, r, change.field, text)
            if other is not None and same_clause(other, clause):
                applied = _apply(cell, change) or applied
    return applied


def _taken(value: RecapValue, offered: list[RecapValue]) -> RecapValue | None:
    """The line to check an added line takes into the recap, no longer offered."""
    for index, line in enumerate(offered):
        if line.field == value.field and _clean(line.value) == _clean(value.value):
            return offered.pop(index).model_copy(update={"review": "added"})
    return None


def _taken_once(columns: Sequence[RecapColumn]) -> int:
    """Lines to check taken into the recap: a clause items inherit once, not on each item."""
    taken = [
        (column.title == GENERAL_COLUMN, v)
        for column in columns
        for cell in column.cells
        for v in cell
        if v.check is not None and v.review == "added"
    ]
    general = {(v.field, v.value) for in_general, v in taken if in_general}
    counted: list[RecapValue] = []
    for in_general, v in taken:
        if not in_general and v.inherited and (v.field, v.value) in general:
            continue
        if not in_general and any(same_clause(v, seen) for seen in counted):
            continue
        counted.append(v)
    return len(counted)


def _offered(recap: Recap, column: str, row: int, field: SpecField, text: str) -> RecapValue | None:
    """The line to check a column offers on a row, as the draft offers it."""
    for col in recap.columns:
        if col.title != column or row >= len(col.to_check):
            continue
        for v in col.to_check[row]:
            if v.field == field and _clean(v.value) == text:
                return v
    return None


def _still_offered(
    column: RecapColumn,
    row: int,
    value: RecapValue,
    left: dict[tuple[str, int, str, str], RecapValue],
) -> bool:
    """Whether a line to check is still offered once the estimator left some out: a general
    clause left out leaves its copies on the items, and a clause several items inherit,
    left out on one, leaves it on all."""
    text = _clean(value.value)
    if (column.title, row, str(value.field), text) in left:
        return False
    for (title, _, field, said), out in left.items():
        if column.title != GENERAL_COLUMN and value.inherited:
            if title == GENERAL_COLUMN and field == str(value.field) and said == text:
                return False
            if same_clause(value, out):
                return False
    return True


def _leave(
    recap: Recap,
    change: ReviewAction,
    row: int,
    left_out: dict[tuple[str, int, str, str], RecapValue],
) -> bool | None:
    """Leave out a line to check, or offer one left out again: whether a line was named,
    or None for a change to the recap's own lines."""
    key = (change.column, row, str(change.field), _clean(change.value))
    if change.action == "leave":
        offered = _offered(recap, change.column, row, change.field, key[3])
        if offered is None:
            return False
        left_out[key] = offered
        return True
    if change.action == "restore" and key in left_out:
        del left_out[key]
        return True
    return None


def review_recap(recap: Recap, changes: Sequence[ReviewAction]) -> ReviewedRecap:
    """Replay the estimator's changes, in order, on a drafted recap.

    Removed lines stay in their cells, marked, so the reviewer can bring them back; the
    workbook leaves them out. A line the draft gave without a field cannot be reviewed. A
    line to check is taken by adding its text to its cell; a general clause taken in the
    general clauses is taken on the items that offer it too, and so is a clause several
    items inherit from their parent heading, taken on the first of them. A line to check
    left out is no longer offered, and restoring it offers it again.
    """
    labels = [row.label for row in recap.template.rows()]
    grid = [
        [[_Line(v.field, v, v.value) for v in cell if v.field is not None] for cell in col.cells]
        for col in recap.columns
    ]
    titles = [column.title for column in recap.columns]
    unmatched = 0
    left_out: dict[tuple[str, int, str, str], RecapValue] = {}
    for change in changes:
        if change.column not in titles or change.row not in labels:
            unmatched += 1
            continue
        row = labels.index(change.row)
        if (handled := _leave(recap, change, row, left_out)) is not None:
            unmatched += not handled
            continue
        applied = False
        for c, title in enumerate(titles):
            if title == change.column:
                applied = _apply(grid[c][row], change) or applied
        if change.column == GENERAL_COLUMN:
            # the items that inherit the clause show it too, on whichever row fits them
            for c, title in enumerate(titles):
                if title != GENERAL_COLUMN:
                    for r, cell in enumerate(grid[c]):
                        applied = _spread(cell, change, recap.columns[c], r) or applied
        else:
            # a clause its parent heading gives several items is taken on all of them
            applied = _shared(grid, recap, change, row) or applied
        unmatched += not applied
    counts = ReviewCounts()
    columns: list[RecapColumn] = []
    for column, cells in zip(recap.columns, grid, strict=True):
        offered = [
            [v for v in lines if _still_offered(column, r, v, left_out)]
            for r, lines in enumerate(column.to_check)
        ] or [[] for _ in cells]
        shown: list[list[RecapValue]] = []
        for cell, left in zip(cells, offered, strict=True):
            shown.append([])
            for line in cell:
                value = _shown(line)
                if value.review == "added" and (taken := _taken(value, left)) is not None:
                    value = taken
                shown[-1].append(value)
        for value in (v for cell in shown for v in cell):
            if value.review == "added":
                counts.added += 1
                continue
            counts.drafted += 1
            if value.review == "drafted":
                counts.kept += 1
            elif value.review == "edited":
                counts.edited += 1
            else:
                counts.removed += 1
        columns.append(column.model_copy(update={"cells": shown, "to_check": offered}))
    reviewed = recap.model_copy(update={"columns": columns})
    counts.to_check = len(offered_once(reviewed))
    counts.taken = _taken_once(columns)
    counts.left = len(left_out)
    times = [c.at for c in changes if c.at is not None]
    minutes = (max(times) - min(times)).total_seconds() / 60 if times else None
    return ReviewedRecap(
        recap=reviewed,
        counts=counts,
        minutes=minutes,
        unmatched=unmatched,
        questions=questions(reviewed),
        gaps=gaps(reviewed),
    )


def in_language(reviewed: ReviewedRecap, lang: Lang) -> ReviewedRecap:
    """The reviewed recap as the web app shows it in ``lang``: its questions, why its lines
    are offered to check, the DPGF rows its sizes come from. Rows, columns and values stay
    as they are: the estimator's changes name them, and the app puts their labels in
    ``lang`` itself."""
    if lang == "en":
        return reviewed
    recap = reviewed.recap.model_copy(deep=True)
    for column in recap.columns:
        for cell in (*column.cells, *column.to_check):
            for v in cell:
                v.check = reword_note(v.check, lang) or None
        column.sizes = [
            s.model_copy(update={"from_dpgf": reword(s.from_dpgf, lang)}) if s.from_dpgf else s
            for s in column.sizes
        ]
    return reviewed.model_copy(
        update={"recap": recap, "questions": questions(recap, lang), "gaps": gaps(recap, lang)}
    )


def _key_entry(value: RecapValue) -> dict[str, Any] | None:
    if value.field is None:
        return None
    if FIELD_CATALOG[value.field].numeric:
        bound = value.numeric if value.numeric is not None else _bound(value.field, value.value)
        return None if bound is None else {"field": value.field.value, "numeric": bound}
    return {"field": value.field.value, "value": value.value}


def _entry_key(entry: dict[str, Any]) -> tuple[str, str]:
    if "numeric" in entry:
        return entry["field"], f"{entry['numeric']:g}"
    return entry["field"], comparable(entry["value"])


def draft_keys(reviewed: ReviewedRecap) -> tuple[dict[str, Any], dict[str, Any]]:
    """The lines that stand after the review, as an answer key and an item key.

    Every line counts once in the answer key. The item key gives each item its own lines,
    the general clauses it inherits included, without the tender-wide standards,
    certifications and regulations.
    """
    counts = reviewed.counts
    requirements: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    items: list[dict[str, Any]] = []
    for column in reviewed.recap.columns:
        own: list[dict[str, Any]] = []
        own_seen: set[tuple[str, str]] = set()
        for value in (v for cell in column.cells for v in cell if v.review != "removed"):
            entry = _key_entry(value)
            if entry is None or value.field is None:
                continue
            key = _entry_key(entry)
            if key not in seen:
                seen.add(key)
                requirements.append(entry)
            tender_wide = FIELD_CATALOG[value.field].category == Category.COMPLIANCE
            if column.title != GENERAL_COLUMN and not tender_wide and key not in own_seen:
                own_seen.add(key)
                own.append(entry)
        if column.title != GENERAL_COLUMN:
            items.append({"heading": column.title, "codes": column.codes, "values": own})
    expected = {
        "description": (
            f"Draft key from the estimator's review of the recap: {counts.kept} lines kept, "
            f"{counts.edited} edited, {counts.added} added, {counts.removed} removed. "
            "Check it against docs/annotation.md before it becomes expected.json; "
            "accessory articles (sills, trims) are not in the review."
        ),
        "requirements": requirements,
    }
    item_key = {
        "description": (
            "Draft item key from the same review: each item's lines, general clauses it "
            "inherits included, without standards, certifications and regulations. Check it "
            "before it becomes items.json."
        ),
        "items": items,
    }
    return expected, item_key


def keys_zip(reviewed: ReviewedRecap) -> bytes:
    """The two draft keys in one archive, named as a corpus case keeps them."""
    expected, items = draft_keys(reviewed)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in ((EXPECTED_DRAFT, expected), (ITEMS_DRAFT, items)):
            archive.writestr(name, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return buffer.getvalue()
