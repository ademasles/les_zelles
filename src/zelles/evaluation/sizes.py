"""The sizes the CCTP gives each item, checked against the tender's DPGF.

A case whose folder holds the tender's DPGF (``dpgf.xlsx``) is scored on sizes too:
the DPGF lines are linked to the item book as the recap links them, and each size the
CCTP gives an item counts as agreed when a DPGF line of that item gives the same (a
sloped bay's width and first height). Only the item's own sizes count, not its parts'
or a limit, but a part the DPGF prices apart is the item's own. A DPGF that cannot be
read is counted as such, and the case keeps its other scores.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from zelles.domain.documents import Chunk
from zelles.domain.dpgf import check_sizes, link_lines
from zelles.domain.spec import SpecSheet
from zelles.evaluation.harness import SizeCounts
from zelles.ingest.dpgf import read_dpgf
from zelles.recap import item_book

DPGF_FILES = ("dpgf.xlsx", "dpgf.xlsm")


def case_dpgf(case_dir: Path) -> Path | None:
    """The tender's DPGF in a case folder, if it has one."""
    return next((case_dir / n for n in DPGF_FILES if (case_dir / n).exists()), None)


def case_sizes(dpgf: Path, sheet: SpecSheet, chunks: Sequence[Chunk]) -> SizeCounts:
    """Count the sizes the CCTP gives the items against those of their DPGF lines."""
    book = item_book(sheet, chunks)
    counts = SizeCounts(items=len(book.items))
    try:
        dpgf_lines = read_dpgf(dpgf.read_bytes(), dpgf.name)
    except Exception:  # a corrupt, protected or oversized workbook
        counts.unread = 1
        counts.sized = sum(any(not s.note for s in item.sizes) for item in book.items)
        return counts
    links = link_lines(book, dpgf_lines)
    for item, lines in zip(book.items, links.by_item, strict=True):
        own = [dpgf for size, dpgf in check_sizes(item.sizes, lines) if not size.note]
        given = any(line.dimensions for line in lines)
        counts.sized += bool(own)
        counts.priced += given
        if own and given:
            counts.both += 1
            counts.checked += len(own)
            counts.agreed += sum(dpgf is True for dpgf in own)
    return counts
