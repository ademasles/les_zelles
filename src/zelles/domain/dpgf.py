"""DPGF lines and the joinery items they price.

The DPGF (décomposition du prix global et forfaitaire) prices the CCTP line by line.
It holds what the CCTP often leaves out: how many of each item, their marks on the
plans and their sizes. A line belongs to the CCTP article whose number it repeats,
"07.4.1" or "7,4,1" for article 7.4.1, or to a sub-line of one ("7.4.1.2"). When the
DPGF numbers its own way, a mark the item also has ("ME02") links them, or failing
that the words of the item's heading ("Châssis fixes" for "Châssis fixe 1200 x 2000",
"OF 2 vtx" for "Ouvrants à la française deux vantaux") or a model its text names. A
word fewer items name weighs more, and a composed frame takes a window's line or a
door's. Where the CCTP's own numbering slips, a line takes the item of its parent
article that has its title. A line numbered for an article the CCTP does not have says so:
the DPGF may price another version of the CCTP.

A number is not taken on trust: a DPGF may number its own way with figures that look
like the CCTP's, or skip one and shift the lines after it. A line whose words say it is
something else than the article it repeats (a fixed light under a tilt-and-turn
window's number, a provision sum) goes to no item and says why.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from typing import NamedTuple

from pydantic import BaseModel, Field

from zelles.domain.documents import Chunk
from zelles.domain.items import (
    ItemBook,
    ItemKind,
    ItemSize,
    JoineryItem,
    is_mark,
    item_materials,
    kind_of,
    materials_in,
    names_gate,
    same_material,
)
from zelles.domain.sizes import base_size
from zelles.i18n import Lang, tr
from zelles.retrieval.text import fold, stem, tokenize

# parts of one to three digits: "1.0016" is no article number
_ARTICLE = re.compile(r"^\s*(\d{1,3}(?:\s?[.,]\s?\d{1,3})*)(?![.,]?\d|\s?[-–/]\s?\d)")
# what a tender that numbers its articles with hyphens writes: "3-01", a variant's "3-08-1"
_HYPHENED = re.compile(r"^\s*([1-9]\d?-\d{2}(?:-\d{1,2})?)(?!\d|[.,]\d|\s?[-–/]\s?\d)")


def article_number(text: str) -> str | None:
    """The article number a cell starts with, without leading zeros: '07.4,1 a' -> '7.4.1',
    '3-08-1' -> '3-8-1'. Hyphens are kept: a "3-1" is never a "3.1"."""
    if match := _ARTICLE.match(text):
        return ".".join(str(int(p)) for p in re.split(r"\s?[.,]\s?", match.group(1)))
    if match := _HYPHENED.match(text):
        return "-".join(str(int(p)) for p in match.group(1).split("-"))
    return None


def _separator(number: str) -> str:
    return "-" if "-" in number else "."


class DpgfLine(BaseModel, frozen=True):
    """One priced line of a DPGF."""

    sheet: str
    row: int = Field(description="Row in the sheet, from 1, so the line can be found.")
    number: str | None = Field(
        default=None, description="Its CCTP article number, its own or its section's: '7.4.1'."
    )
    designation: str
    heading: str | None = Field(default=None, description="The section head it sits under.")
    unit: str | None = None
    quantity: float | None = None
    for_memory: bool = Field(default=False, description="'Pour mémoire': listed, not priced.")
    marks: tuple[str, ...] = ()
    dimensions: tuple[str, ...] = Field(default=(), description="Sizes as written: '1200 x 1350'.")
    linked_by: str | None = Field(
        default=None,
        description="How it was given to its item: 'number', 'mark', 'title' or 'words'.",
    )
    doubt: str | None = Field(
        default=None,
        description="What to check: why the item its number points to was not given it, or"
        " why the item its words point to may price only part of it.",
    )

    def line(self, width: int = 60, lang: Lang = "en") -> str:
        """The line as a recap shows it: quantity, marks, sizes, what it is, where it is."""
        if self.for_memory:
            amount = "PM"
        elif self.quantity is not None:
            amount = f"{self.quantity:g} {self.unit or ''}".strip()
        else:
            amount = f"? {self.unit or ''}".strip()  # left for the bidder to fill
        text = self.designation
        if len(text) > width:
            text = text[:width].rsplit(" ", 1)[0] + "…"
        parts = [amount, *self.marks, *self.dimensions, text]
        guess = "≈ " if self.linked_by == "words" else ""  # matched on words: check it
        return f"{guess}{' · '.join(p for p in parts if p)} ({tr('row {row}', lang, row=self.row)})"


class DpgfLinks(BaseModel):
    """DPGF lines by item, in item order, and the lines no item takes."""

    by_item: list[list[DpgfLine]] = Field(default_factory=list)
    unlinked: list[DpgfLine] = Field(default_factory=list)
    unknown: int = Field(
        default=0, description="Lines numbered for an article the CCTP does not have."
    )


NOT_IN_CCTP = "no article of the CCTP has this number"


def cctp_articles(chunks: Sequence[Chunk]) -> dict[str, str] | None:
    """Every article number a CCTP gives, with its title: its headings', then those that
    start a line of its text (a heading its outline did not read as one). None when it
    numbers nothing."""
    found: dict[str, str] = {}
    for chunk in chunks:
        for heading in chunk.section_path:
            if (number := article_number(heading)) is not None:
                found.setdefault(number, _NUMBER_FIRST.sub("", heading))
    for chunk in chunks:
        for line in chunk.text.splitlines():
            if (number := article_number(line)) is not None and "." in number:
                found.setdefault(number, _NUMBER_FIRST.sub("", line))
    return dict(sorted(found.items())) or None


_NUMBER_FIRST = re.compile(r"^\s*(?:[1-9]\d?-\d{2}(?:-\d{1,2})?(?!\d)|[\d.,]+)\s*")


def link_lines(book: ItemBook, lines: list[DpgfLine]) -> DpgfLinks:
    """Give each DPGF line to the item it prices.

    By number first: the item whose article number is the line's, or the longest one
    the line's number starts with (a sub-line per opening), unless that item is a
    whole chapter ("3"), or the line has another article's title (its number shifted).
    Then by mark, for a DPGF numbered its own way. A chapter line ("7.4") prices no
    single item.
    """
    numbers = [article_number(item.name) for item in book.items]
    codes = [{c.replace(" ", "").upper() for c in item.codes} for item in book.items]
    by_number = [_by_number(numbers, line.number) for line in lines]
    # A DPGF that repeats the CCTP numbering leaves a line unlinked for a reason (an
    # article the book lacks); words only stand in for numbers the DPGF never repeats.
    # Hyphen numbers ("3-01") are not counted: a line that carries one is kept from the
    # words on its own when its article is the CCTP's.
    dotted = sum(
        i is not None and "-" not in (line.number or "")
        for i, line in zip(by_number, lines, strict=True)
    )
    own_numbering = dotted < _OWN_NUMBERING * len(lines)
    named = _named(book.items)
    known = frozenset(book.articles) if book.articles else None
    links = DpgfLinks(by_item=[[] for _ in book.items])
    for line, numbered in zip(lines, by_number, strict=True):
        index, how = numbered, "number"
        moved = None if index is None else _renumbered(line, book.articles or {})
        if moved is not None:  # a number used twice: the lines after it are shifted
            holders = [i for i, n in enumerate(numbers) if n == moved]
            index, how = (holders[0], "title") if len(holders) == 1 else (None, how)
            doubt = None if index is not None else f"the CCTP numbers it {moved}"
        else:
            doubt = None if index is None else _doubt(book.items, named, index, line)
        if doubt:
            index = None
        if index is None:
            index, how = _by_mark(codes, line), "mark"
        if index is None and not own_numbering and (titled := _by_title(book.items, line)):
            index, how, doubt = titled, "title", None
        by_words = own_numbering and not doubt and not _cctp_numbered(line.number, numbers, known)
        if index is None and by_words:
            index, how = _by_words(book.items, named, line), "words"
            if index is not None:
                doubt = _one_part(book.items[index], named[index], line)
        if index is None:
            if doubt is None and not own_numbering and _unknown(line.number, known):
                doubt = _numbered_otherwise(line, book.articles or {}) or NOT_IN_CCTP
                links.unknown += 1
            links.unlinked.append(line.model_copy(update={"doubt": doubt}))
        else:
            links.by_item[index].append(line.model_copy(update={"linked_by": how, "doubt": doubt}))
    return links


_OWN_NUMBERING = 0.2  # under this share of lines linked by number, the DPGF numbers its own way
# words that name no particular item: the trade, the materials, the work
_GENERIC = frozenset(
    stem(w)
    for w in (
        "menuiserie", "menuiseries", "exterieure", "exterieures", "interieure", "fourniture",
        "pose", "mise", "oeuvre", "ensemble", "type", "types", "compris", "ouvrage", "ouvrages",
        "lot", "travaux", "prestation", "aluminium", "alu", "pvc", "bois", "acier", "mixte",
        "metallique", "metalliques", "neuf", "neuve", "existant", "batiment", "niveau",
        # bare type nouns: "châssis" alone tells a fixed light from a smoke vent no better
        "chassis", "fenetre", "fenetres", "porte", "portes", "baie", "baies", "imposte",
        "vantail", "vantaux", "ouvrant", "ouvrants", "bloc", "element", "elements",
    )
)  # fmt: skip
# lines that price the site, not a joinery item
_SITE = re.compile(
    r"d[ée]chets|nettoyage|installations?\s+de\s+chantier|gravats|[ée]chafaudage|\bDOE\b|"
    r"plans?\s+d.ex[ée]cution|[ée]tudes|repli|amen[ée]e",
    re.IGNORECASE,
)
_OPTION = re.compile(r"\bPSE\s?(\d+)", re.IGNORECASE)
# the frame material a line gives its joinery ("Porte acier 2 vantaux"), not a part's
# ("Porte vitrée, seuil acier")
_FRAME_NAMED = re.compile(
    r"\b(?:portes?|blocs?[- ]portes?|ch[âa]ssis|fen[êe]tres?|ensembles?|menuiseries?|baies?|"
    r"vantaux|vantail|fa[çc]ades?)\b[^,;.()]{0,30}?\b(?:alu(?:minium)?|acier|bois|pvc|mixte)\b",
    re.IGNORECASE,
)
_PROVISION = re.compile(r"\bprovisions?\b|\bsommes?\s+[àa]\s+valoir", re.IGNORECASE)
# How a DPGF shortens a joinery name: "OF 2 vtx" is "ouvrant à la française deux vantaux",
# "Compo" a composed frame.
_SHORT_FORMS = (
    (re.compile(r"\bOF\b"), "ouvrant à la française"),
    (re.compile(r"\bOB\b"), "oscillo-battant"),
    (re.compile(r"\bvtx\b", re.IGNORECASE), "vantaux"),
    (re.compile(r"\bvtl\b", re.IGNORECASE), "vantail"),
    (re.compile(r"\bcompo\b", re.IGNORECASE), "composé"),
)
# "OF" and "OB" open windows: a line that names them and no door prices a window.
_WINDOW_FORM = re.compile(r"\b(?:OF|OB)\b")
_DOOR = re.compile(r"\bportes?\b(?![- ]fen)", re.IGNORECASE)
# A composed frame, fixed lights and leaves or a door in one frame ("Châssis composé fixe
# avec ouvrant ou porte"): a line may price it as a window or as a door.
_COMPOSED = re.compile(r"\bcompos[ée]e?s?\b", re.IGNORECASE)
_WINDOW_NOUN = re.compile(r"\bch[âa]ssis\b|\bfen[êe]tres?\b|\bbaies?\b", re.IGNORECASE)
_EITHER = frozenset({ItemKind.WINDOW, ItemKind.DOOR})
# A name run on to the figures after it: "VENTALIS1000 x 1500".
_GLUED = re.compile(r"([^\W\d_]{4,})(?=\d)")
_LEAF_COUNT = re.compile(
    r"\b([1-4]|une?|deux|trois|quatre)\s+(?:vantaux|vantail|ventaux)\b", re.IGNORECASE
)
_LEAVES = {"1": 1, "un": 1, "une": 1, "2": 2, "deux": 2, "3": 3, "trois": 3, "4": 4, "quatre": 4}
_SPELT = {"1": "un", "2": "deux", "3": "trois", "4": "quatre"}
# A model or maker the item's own text names ("stores … de chez Dupont modèle LAMELOR"),
# which a DPGF line may give where the heading does not.
_MODEL_NAME = re.compile(
    r"\b(?:mod[èe]les?|gammes?|s[ée]ries?|marques?|r[ée]f[ée]rences?|types?|de\s+chez)\s+"
    r"(?:de\s+)?[\"“«]?\s*((?-i:[A-Z][A-Za-z0-9-]{4,}))",
    re.IGNORECASE,
)


class _Score(NamedTuple):
    """How well a line names an item: the share of the item's heading words it names (all
    of them when it names the item's model), how well the item's words and the line's
    words that name any item match both ways, each word weighing less the more items
    name it, and how many words it names."""

    share: float
    fit: float
    said: int


_NONE = _Score(0.0, 0.0, 0)


class _Named(NamedTuple):
    """What names an item to a DPGF line: its distinctive heading words, the models only
    its own text names, the number of leaves its heading gives, and whether it is a
    composed frame that a window's or a door's line may price."""

    head: set[str]
    models: set[str]
    leaves: int | None
    composed: bool = False


def check_sizes(
    sizes: Sequence[ItemSize], lines: Sequence[DpgfLine]
) -> list[tuple[ItemSize, bool | None]]:
    """Each size the CCTP gives an item, and whether one of the item's DPGF lines gives it.

    A size agrees when a line gives its width and first height. A part's size that a line
    gives without the size of the item it is a part of is priced apart, as a variant or
    a part of its own: it is the item's own size. A part's size or a limit that no line
    gives does not differ, since a DPGF need not give it. None when the lines give no
    size to compare with.
    """
    by_line = [{base_size(s) for s in line.dimensions} for line in lines]
    given = set().union(*by_line)
    checked: list[tuple[ItemSize, bool | None]] = []
    whole: ItemSize | None = None  # the last size of the item's own, the one a part is of
    for size in sizes:
        base, shown = base_size(size.size), size
        if size.note is None:
            whole = size
        elif size.note == "part" and whole is not None and whole.quote == size.quote:
            of = base_size(whole.size)
            if any(base in sizes_given and of not in sizes_given for sizes_given in by_line):
                shown = size.model_copy(update={"note": None})
        if base in given:
            checked.append((shown, True))
        else:
            checked.append((shown, None if not given or shown.note else False))
    return checked


def _words(text: str) -> set[str]:
    return {t for t in tokenize(text) if len(t) >= 3 and not t[0].isdigit() and t not in _GENERIC}


def _heading_words(item: JoineryItem) -> set[str]:
    heading = re.sub(r"^\s*[\d.,]+\s*", "", item.name)
    return _words(heading) - {c.lower() for c in item.codes}


def _named(items: list[JoineryItem]) -> list[_Named]:
    heads = [_heading_words(item) for item in items]
    models = [_models(item) for item in items]
    once = Counter(w for found in models for w in found)
    headed = set().union(*heads)
    return [
        _Named(
            head,
            {w for w in found if once[w] == 1 and w not in headed},
            _leaves(item.name),
            _composed(item),
        )
        for item, head, found in zip(items, heads, models, strict=True)
    ]


def _composed(item: JoineryItem) -> bool:
    name = item.name
    return item.kind in _EITHER and bool(
        _COMPOSED.search(name) or (_DOOR.search(name) and _WINDOW_NOUN.search(name))
    )


def _models(item: JoineryItem) -> set[str]:
    said = [
        text
        for values in item.values.values()
        for v in values
        if not v.inherited
        for text in (
            v.requirement.value,
            v.requirement.citation.quote if v.requirement.citation else "",
        )
    ]
    return {w for text in said for m in _MODEL_NAME.finditer(text) for w in _words(m.group(1))}


def _spelt(text: str) -> str:
    """A line's short forms written out, its leaves counted in words, as headings do, and
    a name parted from the figures run on to it."""
    text = _GLUED.sub(r"\1 ", text)
    for short, full in _SHORT_FORMS:
        text = short.sub(full, text)
    return re.sub(
        r"\b([1-4])(?=\s+(?:vantaux|vantail|ventaux)\b)",
        lambda m: _SPELT[m.group(1)],
        text,
        flags=re.IGNORECASE,
    )


def _leaves(text: str) -> int | None:
    found = _LEAF_COUNT.search(text)
    return _LEAVES[found.group(1).lower()] if found else None


def _unknown(number: str | None, known: frozenset[str] | None) -> bool:
    """Whether a line's article number is one the CCTP does not have, nor a sub-line of an
    article the CCTP does not divide: "5.4.7" where the CCTP's 5.4 ends at 5.4.5, not
    "4.2.3" under a 4.2 with no sub-article. A chapter's number ("5") is not checked."""
    if known is None or number is None or "." not in number or number in known:
        return False
    parts = number.split(".")
    for depth in range(len(parts) - 1, 0, -1):
        if (prefix := ".".join(parts[:depth])) in known:
            return any(k.startswith(f"{prefix}.") for k in known)
    return True


def _numbered_otherwise(line: DpgfLine, articles: dict[str, str]) -> str | None:
    """Where the CCTP numbers a line's title, when one of its articles has that title: the
    DPGF's numbering may have slipped from the CCTP's."""
    said = _title(line.designation)
    found = [number for number, title in articles.items() if said and _title(title) == said]
    return f"the CCTP numbers it {found[0]}" if len(found) == 1 else None


def _cctp_numbered(
    number: str | None, numbers: list[str | None], known: frozenset[str] | None
) -> bool:
    """A line numbered like the CCTP's articles ("5.2.7" beside "5.2.1"), or with the
    hyphen number of one of its articles ("3-6"): the book lacks it."""
    if number is not None and "-" in number:
        return known is not None and number in known
    if number is None or "." not in number:
        return False
    chapter = number.split(".")[:2]
    return any(n is not None and n.split(".")[:2] == chapter for n in numbers)


def _by_words(items: list[JoineryItem], named: list[_Named], line: DpgfLine) -> int | None:
    """The one item most of whose distinctive heading words the line or its section names,
    or whose model only it names; among several, the one whose words and the line's match
    best both ways, then the one naming more of them."""
    if _SITE.search(line.designation):
        return None
    ranked = [
        (s.fit, s.said) if s.share >= 0.5 else (0.0, 0) for s in _word_scores(items, named, line)
    ]
    best = max(ranked, default=(0.0, 0))
    if best == (0.0, 0) or ranked.count(best) > 1:
        return None
    return ranked.index(best)


def _line_kind(said_as: str) -> ItemKind | None:
    kind = kind_of(_spelt(said_as))
    if kind is None and _WINDOW_FORM.search(said_as) and not _DOOR.search(said_as):
        return ItemKind.WINDOW  # "Pose OF 2 vantaux" prices a window
    return kind


def _one_part(item: JoineryItem, names: _Named, line: DpgfLine) -> str | None:
    """What to check about a line a composed frame takes though it names one kind of its
    parts only ("Châssis fixe" under "Châssis composé fixe avec ouvrant ou porte")."""
    said_as = f"{line.heading or ''} {line.designation}"
    kind = _line_kind(said_as)
    if not names.composed or kind in (None, item.kind) or _COMPOSED.search(_spelt(said_as)):
        return None
    return "it names one part of a composed frame"


def _word_scores(items: list[JoineryItem], named: list[_Named], line: DpgfLine) -> list[_Score]:
    """How well the line or its section names each item."""
    said_as = f"{line.heading or ''} {line.designation}"
    text = _spelt(said_as)
    words, kind = _words(text), _line_kind(said_as)
    option = _OPTION.search(text)
    material = _frame_material(line.designation) or _frame_material(line.heading or "")
    gate = names_gate(text)
    leaves = _leaves(_spelt(line.designation)) or _leaves(_spelt(line.heading or ""))
    # the line's words that name some item: those another item names count against one
    naming = {w for w in words if any(_near(h, w) for n in named for h in (*n.head, *n.models))}
    weights: dict[str, float] = {}

    def weight(word: str) -> float:
        """A word fewer items name weighs more: "composé" beside "française" or "deux"."""
        if word not in weights:
            items_naming = sum(any(_near(word, h) for h in (*n.head, *n.models)) for n in named)
            weights[word] = 1 / max(1, items_naming)
        return weights[word]

    def score(item: JoineryItem, names: _Named) -> _Score:
        if kind is not None and kind is not item.kind and not (names.composed and kind in _EITHER):
            return _NONE
        if gate and not names_gate(item.name):
            return _NONE  # a gate's line is no door's or window's
        if not same_material(material, item_materials(item)):
            return _NONE  # a steel door's line is no aluminium door's
        model = {w for w in words if any(_near(m, w) for m in names.models)}
        theirs = _OPTION.search(item.name)
        if option and theirs and option.group(1) != theirs.group(1) and not model:
            return _NONE  # another option, unless the line names the item's own model
        if leaves and names.leaves and leaves != names.leaves:
            return _NONE  # a one-leaf window's line is no two-leaf window's
        heads = [h for h in names.head if any(_near(h, w) for w in words)]
        if not heads and not model:
            return _NONE
        said = len(heads) + bool(model)
        mine = model | {w for w in naming if any(_near(h, w) for h in names.head)}
        recall = (sum(map(weight, heads)) + bool(model)) / (
            sum(map(weight, names.head)) + bool(model)
        )
        precision = sum(map(weight, mine)) / sum(map(weight, naming))
        fit = 2 * precision * recall / (precision + recall)
        return _Score(1.0 if model else len(heads) / len(names.head), fit, said)

    return [score(item, names) for item, names in zip(items, named, strict=True)]


def _near(a: str, b: str) -> bool:
    """The same word, or one letter apart in a long word: a DPGF misspells a maker's name
    ("Mettalunic") or a part as often as not."""
    if a == b:
        return True
    if min(len(a), len(b)) < 6 or abs(len(a) - len(b)) > 1 or a[0] != b[0]:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = next((k for k in range(len(a)) if a[k] != b[k]), len(a))
    # one letter more in the longer word, or one letter changed
    return a[i:] == b[i + 1 :] or (len(a) == len(b) and a[i + 1 :] == b[i + 1 :])


def _frame_material(text: str) -> set[str]:
    return set().union(*(materials_in(m.group(0)) for m in _FRAME_NAMED.finditer(text)))


def _doubt(items: list[JoineryItem], named: list[_Named], index: int, line: DpgfLine) -> str | None:
    """Why a line is not the article whose number it repeats, or None when nothing says so."""
    text = line.designation
    if kind_of(text) is None and (_SITE.search(text) or _PROVISION.search(text)):
        return "prices the site or a provision, not a joinery item"
    # The kind a line names proves nothing: a blind's line names the door or window it
    # goes on. But a line that names another item in full and none of its own
    # article's words is that other item, under a shifted number.
    words = _words(_spelt(f"{line.heading or ''} {text}"))
    scores = _word_scores(items, named, line)
    others = [i for i, s in enumerate(scores) if s.share == 1.0 and i != index]
    head = named[index].head
    if head and not head & words and len(others) == 1:
        return f"its words name {items[others[0]].name}"
    return None


def _by_number(numbers: list[str | None], number: str | None) -> int | None:
    if number is None:
        return None
    separator = _separator(number)
    parts = number.split(separator)
    best: tuple[int, int] | None = None  # (depth, index)
    for index, item_number in enumerate(numbers):
        if item_number is None or _separator(item_number) != separator:
            continue
        depth = item_number.count(separator) + 1
        exact = depth == len(parts)
        if (
            (exact or depth > 1)
            and parts[:depth] == item_number.split(separator)
            and (best is None or depth > best[0])
        ):
            best = (depth, index)
    return best[1] if best else None


def _by_title(items: list[JoineryItem], line: DpgfLine) -> int | None:
    """The one item of the line's parent article whose title the line repeats, when the
    CCTP numbers it otherwise: "5.1.1.9 Ensemble type 9" printed as a second 5.1.1.7, or
    numbers shifted by two. None for a line with no parent number."""
    if line.number is None or "." not in line.number:
        return None
    parent = line.number.rsplit(".", 1)[0]
    said = _title(line.designation)
    found = [
        index
        for index, item in enumerate(items)
        if (number := article_number(item.name)) is not None
        and number.rsplit(".", 1)[0] == parent
        and _title(_NUMBER_FIRST.sub("", item.name)) == said
    ]
    return found[0] if said and len(found) == 1 else None


def _renumbered(line: DpgfLine, articles: dict[str, str]) -> str | None:
    """The CCTP number of a line's title when its own number is another article's: a DPGF
    that uses a number twice shifts every number after it, so its "4.7.3.1 Châssis vitré
    fixe" is the CCTP's 4.7.4.1. None when the line or its section has its own article's
    title, or the title of no other article of that depth and chapter, or of several."""
    number = line.number
    if number is None or number not in articles or number.count(".") < 2:
        return None
    said = [
        title
        for text in (line.designation, line.heading or "")
        if (title := _title(_NUMBER_FIRST.sub("", text)))
    ]
    if not said or _title(articles[number]) in said:
        return None
    depth, chapter = number.count("."), number.split(".")[:2]
    found = [
        other
        for other, title in articles.items()
        if other != number
        and other.count(".") == depth
        and other.split(".")[:2] == chapter
        and _title(title) in said
    ]
    return found[0] if len(found) == 1 else None


# a size in a title, with what runs it on: "de 1400 x 2250 mm", "- 1,40 x 2,25 m ht"
_SIZE = re.compile(
    r"(?:\bde\s+)?(?:\b\d{2,4}|\b\d{1,2}[.,]\d{1,3})\s*[x×*]\s*(?:\d{2,4}|\d{1,2}[.,]\d{1,3})\b"
    r"(?:\s*(?:mm|cm|m)\b)?(?:\s*ht\b)?",
    re.IGNORECASE,
)


def _title(text: str) -> list[str]:
    return re.findall(r"[a-z0-9*]+", fold(_SIZE.sub(" ", text)))


def _by_mark(codes: list[set[str]], line: DpgfLine) -> int | None:
    marks = {m.upper() for m in line.marks}
    found = [index for index, item_codes in enumerate(codes) if item_codes & marks]
    return found[0] if len(found) == 1 else None


# a mark in parts, building and floor first: "BA-F1-01" (not a level such as "R-1")
_HYPHEN_MARK = re.compile(r"[A-Z]{1,3}\d{0,2}(?:-[A-Z]{0,3}\d{1,3}[a-z]?){2,3}")


def marks_in(text: str) -> tuple[str, ...]:
    """Plan marks a DPGF cell names: 'ME02', 'SR01ab', 'ME05bis', 'BA-F1-01'."""
    words = (w.strip(".:-–") for w in re.split(r"[\s,;/()+]+", text))
    return tuple(dict.fromkeys(w for w in words if w and (is_mark(w) or _HYPHEN_MARK.fullmatch(w))))
