"""Outline-aware chunking.

Chunks follow the CCTP structure: a new chunk starts at every heading, carries
the full section path (lot, article, sub-article) and is only split further
when an article is longer than ``max_chars``. Tables are never split.

A heading with no text of its own lives on in the section path of the chunks
below it. One that the next heading closes ("3.2 Sans objet" before "3.3", a
numbered line of a list read as a title) has no chunk below it, so it becomes a
chunk of its own: no text is lost. Lot titles and contents lines are left out.

A lot title that repeats the open lot ("Lot 3 - Menuiseries page 14/17") is the
page's running header: the article goes on across it.
"""

from __future__ import annotations

import re
from collections import Counter

from zelles.domain.documents import Block, BlockKind, Chunk, ParsedDocument
from zelles.ingest.outline import Heading, detect_heading

_PAGE_NUMBER = re.compile(r"\s+\d{1,3}$")
# An article number the outline did not read as one ("1,05 Portail"): it still says
# where the article sits, when its chapter is open ("1.04 ..." before it), unlike a
# measure in capitals ("0,90 PASSAGE LIBRE").
_NUMBER_LEAD = re.compile(r"^\s*(\d{1,2})((?:[.,]\d{1,4})+)\.?\s")
_CHAPTER = re.compile(r"^\s*(\d{1,2})(?:[.,\s]|$)")
# An unnumbered title that says it opens a chapter: "CHAPITRE B : SERRURERIE".
_CHAPTER_TITLE = re.compile(r"^\s*(?:chapitre|partie|titre)\b", re.IGNORECASE)


def _key(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(" .:")


def _contents_lines(blocks: list[Block]) -> set[str]:
    """Headings that repeat another heading, as a contents line or a running header does.

    "4.5.3 Menuiseries neuves 22" repeats "4.5.3 Menuiseries neuves" with its page.
    """
    titles = Counter(_key(b.text) for b in blocks if b.kind == BlockKind.HEADING)
    return {
        key
        for key in titles
        if titles[key] > 1 or (_PAGE_NUMBER.search(key) and _PAGE_NUMBER.sub("", key) in titles)
    }


def _same_lot(number: str | None, open_number: str | None) -> bool:
    """Whether a lot title names the lot already open: "Lot 03" is "Lot 3"."""
    return (
        number is not None
        and open_number is not None
        and (number.lstrip("0") or "0") == (open_number.lstrip("0") or "0")
    )


def _another_lots(heading: Heading | None, lot_number: str | None) -> bool:
    """Whether an article numbered with hyphens after a lot's number ("4-01 …") numbers
    another lot than the one open."""
    if heading is None or heading.number is None or "-" not in heading.number:
        return False
    return lot_number is not None and not _same_lot(heading.number.split("-")[0], lot_number)


def _chapters(stack: list[tuple[int, str]]) -> set[int]:
    """The chapter numbers of the open headings: 1 for "1.0019 Fenêtres"."""
    return {int(m.group(1)) for _, label in stack if (m := _CHAPTER.match(label))}


def _level(block: Block, heading: Heading | None, stack: list[tuple[int, str]]) -> int:
    """Where a heading opens in the outline, given the (level, label) headings open."""
    if heading is not None and heading.is_lot:
        return 0
    if heading is not None and heading.number is None:
        lead = _NUMBER_LEAD.match(block.text)
        if lead and int(lead.group(1)) in _chapters(stack):
            # numbered all the same: as deep as its number, beside "1.04", not under it
            return 2 * (lead.group(2).count(".") + lead.group(2).count(",") + 1)
        # "STORES" after "4.3 Protections solaires" belongs to that article and closes
        # with it: the next "4.4" does not nest under it. A chapter's title does not.
        article_level = next((lv for lv, label in reversed(stack) if label[:1].isdigit()), None)
        if article_level is not None and not _CHAPTER_TITLE.match(block.text):
            return article_level + 1
    # levels are doubled so an unnumbered heading can sit between two numbered ones
    return 2 * (block.heading_level if block.heading_level is not None else 1)


def chunk_document(doc: ParsedDocument, *, max_chars: int = 2400) -> list[Chunk]:
    chunks: list[Chunk] = []
    repeated = _contents_lines(doc.blocks)
    stack: list[tuple[int, str]] = []  # (level, label) of open headings
    lot: str | None = None
    lot_number: str | None = None
    current: list[tuple[int, Block]] = []

    def path() -> list[str]:
        return [label for _, label in stack]

    def article() -> str | None:
        for level, label in reversed(stack):
            if level > 0:
                return label
        return None

    def closed(level: int) -> bool:
        """Whether a heading at ``level`` closes the open heading before any text of it."""
        if not stack or stack[-1][0] == 0 or stack[-1][0] < level:
            return False  # nothing open, a lot title, or a parent of the new heading
        return _key(stack[-1][1]) not in repeated

    def emit(*, keep_title: bool = False) -> None:
        nonlocal current
        if not current:
            return
        body = [(i, b) for i, b in current if b.kind != BlockKind.HEADING]
        if not body and not keep_title:
            current = []
            return
        pages = [b.page for _, b in current if b.page is not None]
        offsets: list[tuple[int, int]] = []
        position = 0
        for _, b in current:
            if b.page is not None and (not offsets or offsets[-1][1] != b.page):
                offsets.append((position, b.page))
            position += len(b.text) + 1
        chunks.append(
            Chunk(
                id=f"c{len(chunks):04d}",
                index=len(chunks),
                text="\n".join(b.text for _, b in current),
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
                section_path=path(),
                lot=lot,
                article=article(),
                has_table=any(b.kind == BlockKind.TABLE for _, b in current),
                block_ids=[i for i, _ in current],
                page_offsets=offsets,
            )
        )
        current = []

    for index, given in enumerate(doc.blocks):
        block, heading = given, None
        if given.kind == BlockKind.HEADING:
            heading = detect_heading(given.text, style_level=given.heading_level)
            if _another_lots(heading, lot_number):  # a line of text that reads like one
                block = given.model_copy(
                    update={"kind": BlockKind.PARAGRAPH, "heading_level": None}
                )
        if block.kind == BlockKind.HEADING:
            if heading is not None and heading.is_lot and _same_lot(heading.number, lot_number):
                continue  # the page's running header
            level = _level(block, heading, stack)
            emit(keep_title=closed(level))
            if heading is not None and heading.is_lot:
                lot, lot_number, stack = heading.label, heading.number, []
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, block.text))
            current.append((index, block))
            continue

        size = sum(len(b.text) + 1 for _, b in current)
        if current and size + len(block.text) > max_chars:
            emit()  # continuation chunks keep the section path, not the heading text
        current.append((index, block))
    emit(keep_title=closed(0))
    return chunks
