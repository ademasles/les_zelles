"""Joinery items: the spec sheet grouped by what each value applies to.

A récapitulatif technique lists each joinery item of a tender (a window type, a
door, a curtain wall, a shutter) with its own material, glazing, Uw, hardware
and so on. The spec sheet holds the same values as a flat list, each with the
heading it was read under (its scope). This module groups that list into items.

A value read under a heading that names no item ("2.1 Généralités", "Prescriptions
communes") is a general clause. An item that states nothing for a field inherits
the general clauses of its own chapter, marked as inherited so the estimator can
tell a general clause from the item's own. Standards, certifications and
regulations bind the whole tender and stay with the general clauses.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Iterator, Sequence
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from zelles.domain.documents import Chunk
from zelles.domain.sizes import size_matches
from zelles.domain.spec import FIELD_CATALOG, Requirement, SpecField, SpecSheet

_I = re.IGNORECASE
F = SpecField


class ItemKind(StrEnum):
    WINDOW = "window"
    DOOR = "door"
    FACADE = "facade"
    SHUTTER = "shutter"


# Checked in this order: "Porte-fenêtre" is a window, "Façades vitrées et baies d'accès"
# a facade, "Volet roulant électrique" a shutter even though it sits on a window.
_KINDS: tuple[tuple[ItemKind, re.Pattern[str]], ...] = (
    (ItemKind.WINDOW, re.compile(r"portes?[- ]fen[êe]tres?", _I)),
    (
        ItemKind.FACADE,
        re.compile(
            r"fa[çc]ades?\s+(?:vitr[ée]es?|rideaux?)|murs?[- ]rideaux?|verri[èe]res?|v[ée]randas?",
            _I,
        ),
    ),
    (
        ItemKind.SHUTTER,
        re.compile(
            r"\bvolets?\b|\bstores?\b|brise[- ]?soleil|\bBSO\b|persiennes?|occultations?|"
            r"rideaux?\s+m[ée]talliques?",
            _I,
        ),
    ),
    (
        ItemKind.DOOR,
        re.compile(
            r"\bportes?\b|blocs?[- ]portes?|\bportails?\b|\bportillons?\b|baies?\s+d'acc[èe]s|"
            r"\bissues?\b",
            _I,
        ),
    ),
    (
        ItemKind.WINDOW,
        re.compile(
            r"fen[êe]tres?|ch[âa]ssis|\bbaies?\b|ensembles?\s+(?:de\s+)?(?:vitr|menuis|ch[âa]ssis|type|fen|porte)|"
            r"lanterneaux?|oscillo|coulissants?|"
            r"impostes?",
            _I,
        ),
    ),
)
# "Menuiseries aluminium" names a family, not an item: an item only when the
# tender describes no item more precisely.
_FAMILY = re.compile(r"\bmenuiseries?\b", _I)
# The item's mark on the plans: "M2", "PE 3", "CH1a", "ME01".
_MARK = r"(?:M|F|P|PE|PF|PV|CH|VR|BS|ME|EN|MR|SR)\s?\d{1,3}(?:bis|ter|[a-z]{1,2}|')?"
# not a standard's reference: "NF P 01-012", "XP P 20-650"
_CODE = re.compile(rf"(?<!\bNF\s)(?<!\bXP\s)\b({_MARK})(?=\W|$)")
# A mark that opens a line of the item's text: "ME11 - Porte d'entrée".
_CODE_LINE = re.compile(rf"(?m)^\W*({_MARK})\s*[-–:]")
# A mark that introduces a described item inside a paragraph: "… ME12 - Châssis vitré".
# A mark only cited ("localisation : voir ME02") is not the item's own.
_CODE_INTRO = re.compile(rf"\b({_MARK})\s+[-–]\s+(?=[A-ZÀ-Ÿ])")
# Headings that organise the text rather than name a part of the works.
_GENERAL = re.compile(
    r"^\s*(?:[\w.]+\s+)?(?:g[ée]n[ée]ralit[ée]s|objet|prescriptions?|sp[ée]cifications?|"
    r"principes?|dispositions?|conditions?|normes?|r[ée]glementation|documents?|"
    r"essais|contr[ôo]les?|garanties?|limites?|interfaces?|nature|caract[ée]ristiques|"
    r"calfeutrements?|joints?|mise\s+en\s+(?:œ|oe)uvre|pose|d[ée]pose|fixations?|nettoyage|"
    r"ouvrages?\s+annexes|dispositifs?\s+anti)\b",
    _I,
)
# Accessories of the joinery: their values bind no item.
_ACCESSORY = re.compile(
    r"^\s*(?:[\w.]+\s+)?(?:tablettes?|appuis?\b|habillages?|couvre-?joints?|seuils?|grilles?|bavettes?|"
    r"bandeaux?\s+d'habillage)",
    _I,
)
# Other trades that a joinery lot sometimes carries: their values are set aside.
_OTHER_TRADE = re.compile(
    r"signal[ée]tique|bo[îi]tes?\s+aux\s+lettres|\bprovisions?\b|\bD\.?O\.?E\b|"
    r"dossier\s+des\s+ouvrages|^\W*modifications?\b|indices?\s+de\s+r[ée]vision|"
    r"date\s+de\s+cr[ée]ation",
    _I,
)
_MATERIAL = re.compile(r"\b(alu(?:minium)?|bois|pvc|acier|mixte)\b", _I)
# Tender-wide fields: they stay with the general clauses.
TENDER_WIDE = frozenset({F.STANDARDS, F.CERTIFICATIONS, F.REGULATION})
# Classes and materials: an item's own replaces its parent's, like a measured value.
_CLASSES = frozenset({F.FRAME_MATERIAL, F.AEV, F.ACOUSTIC, F.SECURITY_CLASS, F.FIRE_RATING})
# What a shutter, blind or roller grille takes from the windows' general clauses: its
# own clauses, colours and finish, and the fitting clauses that name it. Glazing, Uw,
# acoustics or PMR clauses, and the frames' trims, sills and pre-frames, describe the
# windows, not it.
_SHUTTER_INHERITS = frozenset({F.SHUTTERS, F.COLOR, F.FINISH})
_SHUTTER_WORDS = re.compile(
    r"\bvolets?\b|\bstores?\b|\bcoffres?\b|\btabliers?\b|brise[- ]?soleil|\bBSO\b|"
    r"persiennes?|\bgrilles?\b|\brideaux?\b",
    _I,
)
# Hardware that only a door has, and hardware that only a window has: a chapter clause
# listing both binds each item with its own kind of parts.
_DOOR_PARTS = re.compile(
    r"ferme[\s-]?portes?|anti[\s-]?panique|cr[ée]mones?\b[^.;]{0,40}?\b(?:pompiers?|[àa]\s+mortaiser)|"
    r"tirage|b[âa]ton\s+de\s+mar[ée]chal|butoirs?|g[âa]ches?\s+[ée]lectriques?|ventouses?|"
    r"cylindres?|serrures?|b[ée]quilles?|pivots?|s[ée]lecteurs?",
    _I,
)
_WINDOW_PARTS = re.compile(
    r"oscillo|cr[ée]mones?|poign[ée]es?\s+de\s+fen[êe]tres?|limiteurs?\s+d'ouverture", _I
)
_SOLID = re.compile(r"\b(?:pleines?|aveugles?)\b|\bsans\s+(?:vitrage|oculus|hublot)\b", _I)
_GLAZED = re.compile(
    r"\bvitr(?:[ée]e?s?|ages?)\b|\boculus\b|\bhublots?\b|\bremplissage\s+verre", _I
)
_GLAZING = frozenset(
    {F.GLAZING_COMPOSITION, F.GLAZING_TYPE, F.SAFETY_GLAZING, F.SPACER, F.UG, F.SW, F.TLW}
)
_UD = re.compile(r"\bUd\b")
_UW = re.compile(r"\bUw\b", _I)
# a size just after these words, with no unit stated, is a profile's section: "tube 40 x 40"
_SECTION = re.compile(
    r"\b(?:tubes?|profil\w*|corni[èe]res?|fers?|plats?|sections?|t[ôo]les?|lames?|montants?|"
    r"traverses?|poteaux?|raidisseurs?|renforts?|parcloses?|(?:couvre-)?joints?)\b"
    r"[^.;:,]{0,30}$",
    _I,
)
# after the item's own size, these bring in its parts: "2600 x 2200 composé d'une porte de ..."
_PART_LIST = re.compile(r"\b(?:compos|constitu)[ée]e?s?\s+d|\bcomprenant\b|\bdont\b", _I)
# a limit, not the size itself: "dimensions minimales : 900 x 2100", "1200 x 1350 au plus"
_MINIMUM = r"minim(?:um|ale?s?|aux)|mini|au\s+moins"
_MAXIMUM = r"maxim(?:um|ale?s?|aux)|maxi|au\s+plus"
SizeNote = Literal["part", "minimum", "maximum"]
# where a sentence ends, as the rules quote a value: a size is quoted the same way
_SENTENCE_END = re.compile(r"(?<=[.;!?])(?<!\b[A-Z]\.)\s+(?=[A-ZÀ-Ÿ0-9])|\n")


def kind_of(heading: str) -> ItemKind | None:
    """The kind of joinery item a heading names, or None for a general heading."""
    if _GENERAL.search(heading) or _ACCESSORY.search(heading) or _OTHER_TRADE.search(heading):
        return None
    for kind, pattern in _KINDS:
        if pattern.search(heading):
            return kind
    return ItemKind.WINDOW if _CODE.search(heading) else None


_WHOLE_MARK = re.compile(rf"(?-i:{_MARK})")


def is_mark(word: str) -> bool:
    """Whether a whole word is a plan mark: 'ME02', 'SR01ab', 'M1'."""
    return _WHOLE_MARK.fullmatch(word.replace(" ", "")) is not None


def code_of(heading: str) -> str | None:
    match = _CODE.search(heading)
    return match.group(1).replace(" ", "") if match else None


class ItemValue(BaseModel):
    requirement: Requirement
    inherited: bool = Field(
        default=False, description="Read in a general clause, not under the item's own heading."
    )


class ItemSize(BaseModel, frozen=True):
    """A size the CCTP gives an item, width by height in mm, and where it says so."""

    size: str = Field(
        description="Width x height in mm: '1200 x 1350'; a sloped bay's two heights:"
        " '1100 x 2200/2550'."
    )
    quote: str = Field(default="", description="The heading or sentence that gives it.")
    page: int | None = None
    chunk_id: str | None = None
    note: SizeNote | None = Field(
        default=None,
        description="A size that is not the item's own: a part's, listed after it (a leaf, a"
        " side light), or a limit ('900 x 2100 minimum').",
    )


class JoineryItem(BaseModel):
    """One joinery item of the tender and the values that apply to it."""

    name: str = Field(description="The heading that names the item, e.g. '3.2 Fenêtres PVC'.")
    group: str | None = Field(
        default=None, description="The heading above it, which tells same-named items apart."
    )
    codes: list[str] = Field(default_factory=list, description="Its marks on the plans: 'M2'.")
    kind: ItemKind
    solid: bool = Field(
        default=False, description="A solid door or panel: it takes no glazing clause."
    )
    sizes: list[ItemSize] = Field(
        default_factory=list,
        description="The sizes its heading gives, else those its own text gives, in order.",
    )
    values: dict[SpecField, list[ItemValue]] = Field(default_factory=dict)
    held: dict[SpecField, list[ItemValue]] = Field(
        default_factory=dict,
        description="Values of the rules held apart, its own and the clauses it would inherit:"
        " offered to check, not shown.",
    )

    def own(self, field: SpecField) -> list[Requirement]:
        return [v.requirement for v in self.values.get(field, []) if not v.inherited]

    def own_fields(self) -> set[SpecField]:
        return {f for f, values in self.values.items() if any(not v.inherited for v in values)}


class ItemBook(BaseModel):
    """The spec sheet as a list of items, plus the general clauses they inherit."""

    items: list[JoineryItem] = Field(default_factory=list)
    general: dict[SpecField, list[Requirement]] = Field(default_factory=dict)
    accessories: dict[str, list[Requirement]] = Field(
        default_factory=dict, description="Values of accessory articles (sills, trims), by heading."
    )
    outside: dict[str, list[Requirement]] = Field(
        default_factory=dict, description="Values of other trades' articles (signage), by heading."
    )
    held: dict[SpecField, list[Requirement]] = Field(
        default_factory=dict,
        description="General clauses of the rules held apart: offered to check, not inherited.",
    )


_NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s")


def _parents(scopes: set[str], lots: dict[str, str | None] | None = None) -> set[str]:
    """Scopes whose number heads other scopes: "2 Menuiseries" above "2.2 Fenêtres M1".

    A value lands on the parent heading when it sits under a general sub-heading
    ("2.1 Généralités"), so the parent holds the chapter's common clauses, not an item.
    Every heading with that number is a parent (a contents line and its article share
    it), unless all the headings below it sit in another lot: lots reuse numbers.
    """
    lots = lots or {}
    numbers: dict[str, list[str]] = {}
    for scope in scopes:
        if m := _NUMBER.match(scope):
            numbers.setdefault(m.group(1), []).append(scope)

    def heads_one(scope: str, number: str) -> bool:
        lot = lots.get(scope)
        return any(
            lot is None or lots.get(child) in (None, lot)
            for other, children in numbers.items()
            if other.startswith(f"{number}.")
            for child in children
        )

    return {scope for number, same in numbers.items() for scope in same if heads_one(scope, number)}


def _lot_key(label: str | None) -> str | None:
    """A lot by its number: "Lot 5 - Menuiserie page 14/17" and "LOT 05" are one lot."""
    if label is None:
        return None
    m = re.search(r"\blot\s*n?°?\s*0*(\d+)", label, re.IGNORECASE)
    return m.group(1) if m else re.sub(r"\s*page\s*\d+\s*/\s*\d+", "", label).strip().casefold()


class _Place:
    """Where a value sits in the outline, when the chunks are known."""

    def __init__(self, chunks: Sequence[Chunk] | None) -> None:
        self.by_id = {c.id: c for c in chunks or ()}

    def chunk(self, req: Requirement) -> Chunk | None:
        return self.by_id.get(req.citation.chunk_id) if req.citation else None

    def path(self, req: Requirement) -> list[str]:
        chunk = self.chunk(req)
        return list(chunk.section_path) if chunk else []

    def position(self, req: Requirement) -> int:
        chunk = self.chunk(req)
        return chunk.index if chunk else 0


def _chapter(path: list[str], scope: str | None, above_items: set[str]) -> list[str]:
    """The outline a general clause binds.

    A clause in "5.1.4.1 Dispositif anti-pince-doigts" under "5.1.4 Ouvrages annexes"
    binds the items of "5.1 Menuiseries du foyer": its own article and the general
    headings above it are dropped, the first chapter that names a part of the works stays.
    """
    if scope not in path:
        return path
    path = path[: path.index(scope) + 1]
    if path[-1] not in above_items:  # its own article, which heads no item
        path = path[:-1]
    while path and (_GENERAL.search(path[-1]) or _ACCESSORY.search(path[-1])):
        path = path[:-1]
    return path


def build_items(
    sheet: SpecSheet, chunks: Sequence[Chunk] | None = None, *, check: Collection[str] = ()
) -> ItemBook:
    """Group a spec sheet by joinery item, in document order.

    With the document's chunks, every item heading becomes an item, even one whose
    text only gives sizes and location; items carry their parent heading and plan
    marks, and inherit only the clauses of their own chapter. Without them, items
    come from the values' scopes and every general clause binds every item.

    The values of the rules in ``check`` are held apart (``held``), so the recap can
    offer them to check: they fill no item and no item inherits them, and an item whose
    own value is held inherits the general clause instead. Each item holds its own and
    the held clauses it would have inherited. Accessory and other-trade articles keep
    all their values.
    """
    place = _Place(chunks)
    reqs = sorted(sheet.requirements, key=place.position)
    bare = _bare_titles(chunks or ())
    # every heading of the outline, with its path, in reading order
    outline: dict[str, list[str]] = {}
    lots: dict[str, str | None] = {}
    for chunk in sorted(chunks or (), key=lambda c: c.index):
        if chunk.scope and chunk.scope not in bare:
            outline.setdefault(chunk.scope, list(chunk.section_path))
            lots.setdefault(chunk.scope, _lot_key(chunk.lot))
    for req in reqs:
        if req.scope and req.scope not in bare:
            outline.setdefault(req.scope, place.path(req))
    scopes = set(outline)
    candidates = {s for s in scopes if kind_of(s) is not None and not _OTHER_TRADE.search(s)}
    if not candidates:  # "3 Menuiseries PVC" is the item when nothing names one more precisely
        candidates = {s for s in scopes if _FAMILY.search(s) and not _GENERAL.search(s)}
    parents = _parents(scopes, lots) | _outline_parents(candidates, outline)
    items: dict[str, JoineryItem] = {}
    for scope, path in outline.items():
        if scope in candidates and scope not in parents:
            group = path[path.index(scope) - 1] if scope in path and path.index(scope) else None
            items[scope] = JoineryItem(
                name=scope, group=group, codes=_codes(scope), kind=kind_of(scope) or ItemKind.WINDOW
            )
    _read_texts(items, chunks or ())
    general: list[Requirement] = []
    shared: list[Requirement] = []  # a parent item's values, for its children only
    held: list[Requirement] = []  # general clauses of the rules held apart
    held_shared: list[Requirement] = []
    accessories: dict[str, list[Requirement]] = {}
    outside: dict[str, list[Requirement]] = {}
    for req in reqs:
        where = req.scope or ""
        if where and _OTHER_TRADE.search(where) and _states(req, where, place):
            outside.setdefault(where, []).append(req)
        elif where and _ACCESSORY.search(where):
            accessories.setdefault(where, []).append(req)
        elif req.rule is not None and req.rule in check:
            if where in items:
                items[where].held.setdefault(req.field, []).append(ItemValue(requirement=req))
            else:
                (held_shared if where in candidates else held).append(req)
        elif where in items:
            items[where].values.setdefault(req.field, []).append(ItemValue(requirement=req))
        elif where in candidates:
            shared.append(req)
        else:
            general.append(req)
    for scope in _contents_twins(items):
        del items[scope]
    above_items = {h for scope in items for h in outline.get(scope, [])}
    shutters_apart = any(i.kind is ItemKind.SHUTTER for i in items.values())
    for scope, item in items.items():
        for clauses, offer in (([*shared, *general], False), ([*held_shared, *held], True)):
            _inherit(
                item,
                outline.get(scope, []),
                clauses,
                place,
                above_items,
                shutters_apart=shutters_apart,
                offer=offer,
            )
        item.values = {f: item.values[f] for f in FIELD_CATALOG if f in item.values}
        item.held = {f: item.held[f] for f in FIELD_CATALOG if f in item.held}
    return ItemBook(
        items=list(items.values()),
        general=_by_field(general),
        accessories=accessories,
        outside=outside,
        held=_by_field(held),
    )


_SIZED_TITLE = re.compile(r"\d\s*[x×]\s*\d", re.IGNORECASE)


def _bare_titles(chunks: Sequence[Chunk]) -> set[str]:
    """Titles with no text of their own, kept only so that no word is lost.

    A numbered line of a list read as a title ("1 La reconnaissance des lieux") or a
    cover line names no item and no part of the outline, unless it carries a mark or a
    size ("3.1.4 M7", "Châssis 120x215").
    """
    bare = {c.scope for c in chunks if c.scope and c.text == c.heading}
    bare -= {c.scope for c in chunks if c.scope and c.text != c.heading}
    return {s for s in bare if s and not _CODE.search(s) and not _SIZED_TITLE.search(s)}


def _read_texts(items: dict[str, JoineryItem], chunks: Sequence[Chunk]) -> None:
    """Each item's plan marks and sizes from its own text, and whether a door is solid."""
    own: dict[str, list[Chunk]] = {}
    for chunk in sorted(chunks, key=lambda c: c.index):
        if chunk.scope in items:
            item = items[chunk.scope]
            item.codes = list(dict.fromkeys([*item.codes, *_codes_in(chunk.text)]))
            own.setdefault(chunk.scope, []).append(chunk)
    for scope, item in items.items():
        texts = [chunk.text for chunk in own.get(scope, [])]
        item.solid = item.kind is ItemKind.DOOR and _is_solid(scope, texts)
        item.sizes = _sizes(scope, own.get(scope, []))


def _sizes(heading: str, chunks: Sequence[Chunk]) -> list[ItemSize]:
    """The sizes the heading gives, else those of the item's own text, once each.

    A heading's size is the item's own ("Porte 1800 x 2150"); the text may follow it
    with its leaves' and transom's. A size given as the item's own and as a part or a
    limit is listed as the item's own.
    """
    first = chunks[0] if chunks else None
    named = [
        ItemSize(
            size=size,
            quote=heading,
            page=first.page_start if first else None,
            chunk_id=first.id if first else None,
            note=_limit(heading, match),
        )
        for size, match, _ in size_matches(heading)
    ]
    found = named or [size for chunk in chunks for size in _text_sizes(chunk)]
    once: dict[str, ItemSize] = {}
    for item_size in found:
        if item_size.size not in once or (once[item_size.size].note and not item_size.note):
            once[item_size.size] = item_size
    return list(once.values())


def _text_sizes(chunk: Chunk) -> Iterator[ItemSize]:
    """The sizes a chunk gives, each quoted by its sentence, but a profile's section.

    A size that states no unit just after a profile word is a section ("traverse 70 x
    50"). The sizes a sentence lists after the item's own are its parts' ("2600 x 2200
    composé d'une porte de 1000 x 2200"), and a size can be a limit ("900 x 2100
    minimum"): both are noted as such.
    """
    text = chunk.text
    own: tuple[int, int] | None = None  # the sentence of a size kept, and where that size ends
    for size, match, unit_stated in size_matches(text):
        start, end = _sentence_at(text, match.start())
        if not unit_stated and _SECTION.search(text[start : match.start()]):
            continue
        part = own and own[0] == start and _PART_LIST.search(text, own[1], match.start())
        if not own or own[0] != start:
            own = (start, match.end())
        yield ItemSize(
            size=size,
            quote=text[start:end].strip(),
            page=chunk.page_at(match.start()),
            chunk_id=chunk.id,
            note="part" if part else _limit(text[start:end], match, start),
        )


def _limit(sentence: str, match: re.Match[str], offset: int = 0) -> SizeNote | None:
    """Whether the words around a size make it a limit: 'au moins 900 x 2100'."""
    before, after = sentence[: match.start() - offset], sentence[match.end() - offset :]
    if _says(_MINIMUM, "≥>", before, after):
        return "minimum"
    if _says(_MAXIMUM, "≤<", before, after):
        return "maximum"
    return None


def _says(words: str, signs: str, before: str, after: str) -> bool:
    """Whether the words or signs of a limit come just before a size, or just after it."""
    return bool(
        re.search(rf"\b(?:{words})\b[^.;,]{{0,25}}$|[{signs}]\s*$", before, _I)
        or re.match(rf"\s*(?:{words})\b", after, _I)
    )


def _sentence_at(text: str, pos: int) -> tuple[int, int]:
    start = 0
    for end in _SENTENCE_END.finditer(text):
        if end.start() >= pos:
            return start, end.start()
        start = end.end()
    return start, len(text)


def _by_field(reqs: Sequence[Requirement]) -> dict[SpecField, list[Requirement]]:
    by_field: dict[SpecField, list[Requirement]] = {}
    for req in reqs:
        by_field.setdefault(req.field, []).append(req)
    return {f: by_field[f] for f in FIELD_CATALOG if f in by_field}


def _outline_parents(candidates: set[str], outline: dict[str, list[str]]) -> set[str]:
    """Item headings with item headings below them: "5.1 Façade vitrée" above "5.1.1 Châssis A".

    The parent describes what its children share; its values bind them, not the tender.
    """
    above: set[str] = set()
    for scope, path in outline.items():
        if scope in candidates and scope in path:
            above.update(h for h in path[: path.index(scope)] if h in candidates)
    return above


def _codes(heading: str) -> list[str]:
    code = code_of(heading)
    return [code] if code else []


def _codes_in(text: str) -> list[str]:
    marks = [m.group(1).replace(" ", "") for m in _CODE_LINE.finditer(text)]
    intro = [m.group(1).replace(" ", "") for m in _CODE_INTRO.finditer(text)]
    return list(dict.fromkeys([*marks, *intro]))


def _states(req: Requirement, scope: str, place: _Place) -> bool:
    """True when the value sits in the article its scope names.

    A chunk under "MODIFICATIONS > 4.0 Généralités" takes the revision block as its
    scope because "Généralités" is generic; its values are the lot's, not the block's.
    """
    chunk = place.chunk(req)
    return chunk is None or chunk.heading == scope


def _contents_twins(items: dict[str, JoineryItem]) -> list[str]:
    """Items read from a table-of-contents entry of an article that also has its own heading.

    The contents line "5.2.1 Porte de garage - Bat" and the article "5.2.1 Porte de
    garage - Battante" are one item: the twin without values goes. Same-numbered items
    with other names ("3.4.7 Châssis repère G", "3.4.7 Châssis repère H") are distinct.
    """
    by_number: dict[str, list[str]] = {}
    for scope in items:
        if m := _NUMBER.match(scope):
            by_number.setdefault(m.group(1), []).append(scope)
    twins: list[str] = []
    for scopes in by_number.values():
        for scope in scopes:
            empty = not (items[scope].values or items[scope].held)
            same = [
                other
                for other in scopes
                if other != scope and other[:25].casefold() == scope[:25].casefold()
            ]
            if (
                empty
                and same
                and any(items[o].values or items[o].held or o not in twins for o in same)
            ):
                twins.append(scope)
    return twins


def _is_solid(heading: str, texts: list[str]) -> bool:
    """A door said solid ("porte pleine", "bloc-porte aveugle") with no glass named."""
    for text in (heading, " ".join(texts)):
        if _SOLID.search(text):
            return not _GLAZED.search(_SOLID.sub(" ", text))
    return False


def _fits(
    kind: ItemKind,
    req: Requirement,
    *,
    shutters_apart: bool,
    ud_stated: bool,
    solid: bool = False,
) -> bool:
    """Whether a general clause can describe an item of this kind."""
    if kind is ItemKind.SHUTTER:
        if req.field == F.INSTALLATION:
            return bool(_SHUTTER_WORDS.search(req.value))
        return req.field in _SHUTTER_INHERITS
    if solid and (
        req.field in _GLAZING or (req.field == F.ACCESSIBILITY and _GLAZED.search(req.value))
    ):
        return False  # no glass: no glazing, no marking of glazed leaves
    if req.field == F.SHUTTERS:
        return not shutters_apart  # the tender describes its shutters as items of their own
    if req.field == F.HARDWARE:
        door_part = bool(_DOOR_PARTS.search(req.value))
        if kind is ItemKind.DOOR:
            return door_part or not _WINDOW_PARTS.search(req.value)
        return not door_part
    if req.field == F.FIRE_RATING:
        return kind is ItemKind.DOOR  # a chapter's fire classes are its doors' and walls'

    if req.field == F.UW:
        if kind is ItemKind.DOOR:  # a Uw binds doors only when the tender gives no Ud
            return not (ud_stated and _UW.search(req.value))
        return not _UD.search(req.value)
    return True


def _inherit(
    item: JoineryItem,
    path: list[str],
    general: list[Requirement],
    place: _Place,
    above_items: set[str],
    *,
    shutters_apart: bool = False,
    offer: bool = False,
) -> None:
    """Give an item the general clauses that bind it; with ``offer``, as held values.

    A class or material the item does not state comes from the nearest heading that
    states it: a chapter's "aluminium" is not joined by the lot's "PVC". When the item
    states no frame material, the nearest of its headings that names one stands for it.
    """
    ud_stated = any(r.field == F.UW and _UD.search(r.value) for r in general)
    material = _materials(r.value for r in item.own(F.FRAME_MATERIAL))
    if not material and item.kind is not ItemKind.SHUTTER:  # a shutter's heading names its slats
        material = _heading_material(path)
    own = item.own_fields()
    bound: list[tuple[Requirement, int]] = []
    for req in general:
        field = req.field
        # A parent item's description adds to its children's ("Brise-soleil orientable"
        # above "Brise-soleil des bureaux"); a measured value of the child replaces the parent's.
        from_parent = req.scope is not None and req.scope in path
        adds = from_parent and not FIELD_CATALOG[field].numeric and field not in _CLASSES
        if field in TENDER_WIDE or (field in own and not adds):
            continue
        if not _fits(
            item.kind, req, shutters_apart=shutters_apart, ud_stated=ud_stated, solid=item.solid
        ):
            continue
        chapter = _chapter(place.path(req), req.scope, above_items)
        if path and chapter and path[: len(chapter)] != chapter:
            continue  # a general clause of another chapter or lot
        if not _same_material(_materials([req.scope or ""]), material):
            continue  # "Menuiseries bois" clauses do not bind an aluminium door
        if field == F.FRAME_MATERIAL and not _same_material(_materials([req.value]), material):
            continue  # the lot's "PVC" is not the frame of "3.2 Fenêtres aluminium"
        bound.append((req, len(chapter)))
    nearest: dict[SpecField, int] = {}
    for req, depth in bound:
        if req.field in _CLASSES:
            nearest[req.field] = max(nearest.get(req.field, depth), depth)
    into = item.held if offer else item.values
    for req, depth in bound:
        if req.field in _CLASSES and depth < nearest[req.field]:
            continue  # a nearer heading states this class or material
        into.setdefault(req.field, []).append(ItemValue(requirement=req, inherited=True))


def _materials(texts: Iterable[str]) -> set[str]:
    """The frame materials some texts name, by their first three letters: {"alu", "pvc"}."""
    return {m.group(1).lower()[:3] for text in texts for m in _MATERIAL.finditer(text)}


def _same_material(named: set[str], material: set[str]) -> bool:
    """Whether a text naming these materials can describe an item of this material."""
    return not named or not material or "mix" in named | material or bool(named & material)


def _heading_material(path: list[str]) -> set[str]:
    """The materials named by the nearest heading of an item's path that names any."""
    for heading in reversed(path):
        if found := _materials([heading]):
            return found
    return set()
