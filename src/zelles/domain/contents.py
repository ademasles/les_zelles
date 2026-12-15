"""A table of contents read as headings: its lines name articles but require nothing."""

from __future__ import annotations

import re
from collections.abc import Sequence

from zelles.domain.documents import Chunk
from zelles.retrieval.text import fold

# A heading that ends on a page number after its title: "4.2 Volets roulants 12".
_PAGED = re.compile(r"^(?P<label>.*[a-z])\s+(?P<page>\d{1,3})$")
# Contents lines run together: a title, its page number, the next entry's number.
_CONTENTS_RUN = re.compile(r"[^\W\d_]{2,}\s+\d{1,3}\s+\d{1,2}(?:\.\d{1,2})+(?!\d)")
# A word that ends a sentence: running text, not contents lines.
_PROSE = re.compile(r"[^\W\d_]{2,}\.(?:\s|$)")
# The end of a contents line that wraps, read as the text under its heading: "imposte
# vitrée 31" under "8.3.1 Porte vitrée - 180 x 215 cm avec".
_WRAPPED_END = re.compile(r"[^\n]{1,60}\s\d{1,3}")


def contents_entries(chunks: Sequence[Chunk]) -> set[int]:
    """The positions, in ``chunks`` read in document order, of the chunks under a
    contents line read as a heading.

    "4.2 Volets roulants 12" names the article "4.2 Volets roulants" with its page, and
    the text under it is more contents lines, joined: titles and page numbers that
    require nothing. A heading on a page number is a contents line when another heading
    says it without the number, when the text under it runs on with more contents lines,
    or when it stands beside a contents line and points to a later page. A contents line
    that wraps has its page number on the short line under it. Text with sentences
    under it is never a contents page.
    """
    labels = {_label_key(label) for chunk in chunks for label in chunk.section_path}
    paged: dict[int, tuple[re.Match[str], str]] = {}
    for index, chunk in enumerate(chunks):
        below = _below_heading(chunk)
        if _PROSE.search(below):
            continue
        if line := _PAGED.match(_label_key(chunk.heading)):
            paged[index] = (line, below)
        elif _WRAPPED_END.fullmatch(below.strip()) and (
            line := _PAGED.match(_label_key(f"{chunk.heading} {below}"))
        ):
            paged[index] = (line, "")
    contents = {
        index
        for index, (line, below) in paged.items()
        if line["label"] in labels
        or (_CONTENTS_RUN.search(below) and _points_ahead(chunks[index], line))
    }
    grew = True
    while grew:  # the rest of the run: "8.3.2 Stores 38" beside "8.3.1 Volets 35"
        grew = False
        for index, (line, _) in paged.items():
            beside = index - 1 in contents or index + 1 in contents
            if index not in contents and beside and _points_ahead(chunks[index], line):
                contents.add(index)
                grew = True
    return contents


def _label_key(label: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", fold(label)))


def _points_ahead(chunk: Chunk, line: re.Match[str]) -> bool:
    """Whether a heading's page number is past the page the heading stands on."""
    return chunk.page_start is None or int(line["page"]) > chunk.page_start


def _below_heading(chunk: Chunk) -> str:
    """A chunk's text under its heading line."""
    text = chunk.text
    return text[len(chunk.heading) :] if chunk.heading and text.startswith(chunk.heading) else text
