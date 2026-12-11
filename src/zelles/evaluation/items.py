"""Item keys: what each item's column of the recap should show.

An item key lists the tender's joinery items (a window type, a door, a curtain
wall, a shutter) with every value that applies to each one: stated in its own
article or in a general clause that binds it. Standards, certifications and
regulations bind the whole tender and are left out, as the item book leaves them.

Scoring pairs the key's items with the item book's by heading, then matches the
values of each pair one to one under the strict scorer. A right value on the
wrong item is a miss on one item and an extra on the other.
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
from zelles.domain.spec import SpecSheet
from zelles.evaluation.harness import Expected, ItemCounts, group_predictions, match_pairs
from zelles.pipeline import read_chunks
from zelles.recap import item_book
from zelles.retrieval.text import comparable

ITEMS_FILE = "items.json"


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


def score_items(book: ItemBook, keys: Sequence[ItemKey]) -> ItemCounts:
    """Items found and values shown on the right item, against an item key."""
    pairs = pair_items(keys, book.items)
    counts = ItemCounts(expected=len(keys), found=len(pairs), predicted=len(book.items))
    for k, key in enumerate(keys):
        wanted = [e for e in key.values if e.field not in TENDER_WIDE]
        counts.values_expected += len(wanted)
        if k not in pairs:
            continue
        item = book.items[pairs[k]]
        shown = group_predictions(
            [v.requirement for f, vs in item.values.items() if f not in TENDER_WIDE for v in vs]
        )
        counts.values_shown += len(shown)
        counts.values_found += len(match_pairs(shown, wanted, strict=True))
    return counts


def case_items(
    case_dir: Path,
    source: Path,
    sheet: SpecSheet,
    chunks: Sequence[Chunk] | None,
    settings: Settings,
) -> ItemCounts | None:
    """Score a case's items when it has an item key; parse the source if no chunks are given."""
    keys = load_item_keys(case_dir)
    if keys is None:
        return None
    if chunks is None:
        chunks = read_chunks(source.read_bytes(), source.name, settings)
    return score_items(item_book(sheet, chunks), keys)
