"""Item keys: what each item's column of the recap should show.

An item key lists the tender's joinery items (a window type, a door, a curtain
wall, a shutter) with every value that applies to each one: stated in its own
article or in a general clause that binds it. Standards, certifications and
regulations bind the whole tender and are left out, as the item book leaves them.

Scoring pairs the key's items with the item book's by heading, then matches the
values of each pair one to one under the strict scorer. A right value on the
wrong item is a miss on one item and an extra on the other. Each miss and each
extra is then given its cause, so that a fix goes to the largest one.

Values of rules that are often wrong are offered to check, not shown: they count
apart, with the key values they would have found, and so do the lines the estimator
reads to check them (a clause shared by several items once).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, Field

from zelles.config import Settings
from zelles.domain.documents import Chunk
from zelles.domain.items import TENDER_WIDE, ItemBook, JoineryItem
from zelles.domain.spec import Requirement, SpecSheet
from zelles.evaluation.harness import (
    Expected,
    ItemCounts,
    group_predictions,
    match_pairs,
    matches,
)
from zelles.extraction.confidence import rules_to_check
from zelles.pipeline import read_chunks
from zelles.recap import distinct, draft_recap, item_book, offered_once
from zelles.retrieval.text import comparable

ITEMS_FILE = "items.json"

MISS_CAUSES = {
    "no_item": "on items not found",
    "cut": "cut differently",
    "to_check": "offered to check",
    "other_item": "on another item",
    "not_shown": "read, on no item",
    "not_read": "never read",
}
"""Why a key value is not shown on its own item, checked in this order."""

EXTRA_CAUSES = {
    "cut": "cut differently",
    "other_item": "from another item's key",
    "not_keyed": "in no item's key",
}
"""Why a value shown on an item is not in that item's key, checked in this order."""


class ItemKey(BaseModel):
    heading: str = Field(description="The item's heading as the tender writes it, number first.")
    codes: list[str] = Field(default_factory=list, description="Its plan marks, if any: 'ME02'.")
    values: list[Expected] = Field(default_factory=list)


def load_item_keys(case_dir: Path) -> list[ItemKey] | None:
    """A case's item key, or None when the case has none."""
    path = case_dir / ITEMS_FILE
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return [ItemKey.model_validate(item) for item in data["items"]]


_NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?(?=\s|$)")


def _number(heading: str) -> str | None:
    match = _NUMBER.match(heading)
    return match.group(1) if match else None


def _title(heading: str) -> str:
    return comparable(_NUMBER.sub("", heading)).strip()


def _same_number(key: ItemKey, item: JoineryItem) -> bool:
    number = _number(key.heading)
    return number is not None and number == _number(item.name)


def _same_mark(key: ItemKey, item: JoineryItem) -> bool:
    return bool(set(key.codes) & set(item.codes))


def _same_title(key: ItemKey, item: JoineryItem) -> bool:
    title = _title(key.heading)
    return bool(title) and title == _title(item.name)


def pair_items(keys: Sequence[ItemKey], items: Sequence[JoineryItem]) -> dict[int, int]:
    """One to one, as {key index: item index}: by article number, then plan mark, then title."""
    pairs: dict[int, int] = {}
    for same in (_same_number, _same_mark, _same_title):
        for k, key in enumerate(keys):
            if k in pairs:
                continue
            taken = set(pairs.values())
            for i, item in enumerate(items):
                if i not in taken and same(key, item):
                    pairs[k] = i
                    break
    return pairs


Groups = list[list[Requirement]]


def _states(groups: Sequence[Sequence[Requirement]], exp: Expected, *, strict: bool) -> bool:
    return any(matches(pred, exp, strict=strict) for group in groups for pred in group)


def _miss_cause(
    exp: Expected, left: Groups, offered: Groups, elsewhere: Groups, read: Groups
) -> str:
    """``left``: its item's unmatched values; ``offered``: its lines to check; ``elsewhere``:
    other items' values; ``read``: the sheet."""
    if _states(left, exp, strict=False):
        return "cut"
    if _states(offered, exp, strict=True):
        return "to_check"
    if _states(elsewhere, exp, strict=True):
        return "other_item"
    return "not_shown" if _states(read, exp, strict=True) else "not_read"


def _extra_cause(group: list[Requirement], missed: list[Expected], others: list[Expected]) -> str:
    """``missed``: its item's key values not found; ``others``: the other items' key values."""
    if any(_states([group], exp, strict=False) for exp in missed):
        return "cut"
    if any(_states([group], exp, strict=True) for exp in others):
        return "other_item"
    return "not_keyed"


def _shown(item: JoineryItem) -> Groups:
    """The values the item's recap column shows: one a longer one says is left out there."""
    return group_predictions(
        [
            v.requirement
            for f, vs in item.values.items()
            if f not in TENDER_WIDE
            for v in distinct(vs, lambda v: v.requirement.value, lambda v: v.inherited)
        ]
    )


def _to_check(item: JoineryItem) -> Groups:
    return group_predictions(
        [v.requirement for f, vs in item.held.items() if f not in TENDER_WIDE for v in vs]
    )


def score_items(
    book: ItemBook, keys: Sequence[ItemKey], read: Sequence[Requirement] = ()
) -> ItemCounts:
    """Items found and values shown on the right item, against an item key.

    ``read`` is everything the sheet holds: it tells a value read but shown on
    no item from a value never read.
    """
    pairs = pair_items(keys, book.items)
    counts = ItemCounts(expected=len(keys), found=len(pairs), predicted=len(book.items))
    shown_on = [_shown(item) for item in book.items]
    wanted_of = [[e for e in key.values if e.field not in TENDER_WIDE] for key in keys]
    read_groups = group_predictions([r for r in read if r.field not in TENDER_WIDE])

    def tally(causes: dict[str, int], cause: str) -> None:
        causes[cause] = causes.get(cause, 0) + 1

    for k, wanted in enumerate(wanted_of):
        counts.values_expected += len(wanted)
        for exp in wanted:
            tally(counts.expected_by_field, exp.field.value)
        if k not in pairs:
            for exp in wanted:
                tally(counts.missed, "no_item")
                tally(counts.missed_by_field, f"{exp.field.value} no_item")
            continue
        shown = shown_on[pairs[k]]
        found = match_pairs(shown, wanted, strict=True)
        counts.values_shown += len(shown)
        counts.values_found += len(found)
        for group in shown:
            tally(counts.shown_by_field, group[0].field.value)
        for e in found:
            tally(counts.found_by_field, wanted[e].field.value)
        used = set(found.values())
        left = [group for g, group in enumerate(shown) if g not in used]
        elsewhere = [grp for i, groups in enumerate(shown_on) if i != pairs[k] for grp in groups]
        missed = [exp for e, exp in enumerate(wanted) if e not in found]
        offered = _to_check(book.items[pairs[k]])
        counts.values_to_check += len(offered)
        counts.found_to_check += len(match_pairs(offered, missed, strict=True))
        others = [exp for j, values in enumerate(wanted_of) if j != k for exp in values]
        for exp in missed:
            cause = _miss_cause(exp, left, offered, elsewhere, read_groups)
            tally(counts.missed, cause)
            tally(counts.missed_by_field, f"{exp.field.value} {cause}")
        for group in left:
            tally(counts.extra, _extra_cause(group, missed, others))
    return counts


def case_items(
    case_dir: Path,
    source: Path,
    sheet: SpecSheet,
    chunks: Sequence[Chunk] | None,
    settings: Settings,
) -> ItemCounts | None:
    """Score a case's items when it has an item key; parse the source if no chunks are given.

    The items are the recap's: the values of rules often wrong are offered to check, as
    ``recap_check_below`` sets.
    """
    keys = load_item_keys(case_dir)
    if keys is None:
        return None
    if chunks is None:
        chunks = read_chunks(source.read_bytes(), source.name, settings)
    check = rules_to_check(settings.recap_check_below)
    book = item_book(sheet, chunks, check)
    counts = score_items(book, keys, read=sheet.requirements)
    counts.lines_to_check = len(offered_once(draft_recap(book, filename=source.name, check=check)))
    return counts
