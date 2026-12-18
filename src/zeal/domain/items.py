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

from zeal.domain.colours import colour_said
from zeal.domain.contents import contents_entries
from zeal.domain.documents import Chunk, is_price_head
from zeal.domain.qualifiers import kinds_named, line_kinds, names_fire
from zeal.domain.qualifiers import label as label_of
from zeal.domain.sizes import added_up, size_matches
from zeal.domain.spec import FIELD_CATALOG, Requirement, SpecField, SpecSheet
from zeal.retrieval.text import comparable

_I = re.IGNORECASE
F = SpecField


class ItemKind(StrEnum):
    WINDOW = "window"
    DOOR = "door"
    FACADE = "facade"
    SHUTTER = "shutter"


# A roller shutter's initials, with its drive's ("VRE", "VRM")
_ROLLER_INITIALS = r"(?-i:\bVR[EM]?\b)"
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
    # a roller shutter by its initials ("VR à manœuvre électrique"), when the heading names
    # nothing else: "Fenêtre + VR" is a window
    (ItemKind.SHUTTER, re.compile(_ROLLER_INITIALS)),
)
# "Menuiseries aluminium" names a family, not an item: an item only when nothing under
# it or beside it describes an item more precisely. The family word leads the heading:
# "7.6 Intégration dans les menuiseries" or a drawing's title is about something else.
_FAMILY = re.compile(
    r"^\W*(?:[\d.,]+\s*[-–.)]?\s*)?(?:chapitre\s+\w{1,3}\s*[-–:.]?\s*|[A-Z]\s*[-–:.)]\s+)?"
    r"menuiseries?\b",
    _I,
)
# what a family heading's own text states when it describes joinery, not just clauses
_DESCRIBES = frozenset(
    {
        F.FRAME_MATERIAL,
        F.OPENING_TYPE,
        F.PROFILE_SYSTEM,
        F.GLAZING_COMPOSITION,
        F.GLAZING_TYPE,
        F.UW,
    }
)
# Joinery the lot removes, keeps or fits inside, not new joinery of the envelope: its
# heading names no item and its clauses bind none ("4.4 Dépose des menuiseries
# existantes", "4.5.6 Menuiserie intérieure"), unless it replaces the old joinery.
_NOT_NEW = re.compile(r"d[ée]pos|conserv|existant|int[ée]rieur", _I)
_NEW = re.compile(r"\bremplac|\bneu(?:f|ve)s?\b|\bnouv", _I)
# a chapter on what the items are made of: "4.0.1 Caractéristiques des matériaux"
_MATERIALS = re.compile(r"\bmat[ée]riaux\b", _I)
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
    r"^\s*(?:[\w.]+(?:-\d+)*\s+)?(?:g[ée]n[ée]ralit[ée]s|objet|prescriptions?|sp[ée]cifications?|"
    r"principes?|dispositions?|conditions?|normes?|r[ée]glementation|documents?|"
    r"essais|contr[ôo]les?(?!\s+d['’]\s*acc[èe]s)|garanties?|limites?|interfaces?|nature|"
    r"caract[ée]ristiques|"
    r"calfeutrements?|joints?|mise\s+en\s+(?:œ|oe)uvre|pose|d[ée]pose|fixations?|nettoyage|"
    r"ouvrages?\s+annexes|dispositifs?\s+anti)\b",
    _I,
)
# Accessories of the joinery: their values bind no item.
_ACCESSORY = re.compile(
    r"^\s*(?:[\w.]+(?:-\d+)*\s+)?(?:tablettes?|appuis?\b|habillages?|couvre-?joints?|seuils?|grilles?|bavettes?|"
    r"bandeaux?\s+d'habillage|poteaux?\b|trumeaux?\b)",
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
# A part named just before a material: "ferme-porte en aluminium" is no aluminium door
_PARTS = (
    r"seuils?|fermes?[\s-]?portes?|b[ée]quilles?|butoirs?|pivots?|cr[ée]mones?|g[âa]ches?|"
    r"serrures?|cylindres?|poign[ée]es?|paumelles?|charni[èe]res?|renforts?|capots?|joints?|"
    r"parcloses?|tablettes?|appuis?|bavettes?|habillages?|pr[ée]-?cadres?|coffres?|lames?|"
    r"grilles?|quincailleries?|"
    # the blinds fitted to it
    r"volets?|tabliers?|stores?|brise[- ]?soleil|BSO|persiennes?"
)
_PART_BEFORE = re.compile(
    rf"\b(?:{_PARTS})(?:\s+[\w'’-]+){{0,2}}?\s+(?:en\s+)?$"
    # a clause about a part, however far its material comes, unless it names the joinery
    r"|[.;:\n]\s*(?:[-–•*]\s*)?(?:(?:les?|la|l['’]|une?|des?|du|d['’]|profil[ée]s?)\s*){0,3}"
    rf"(?:{_PARTS})\b"
    r"(?:(?!menuiseries?|fen[êe]tres?|\bportes?\b|ch[âa]ssis|dormants?|ouvrants?|vantaux|baies?)"
    r"[^.;:\n])*$",
    _I,
)
# Where an article applies, when it says ("Localisation : porte du hall et bureaux"); an
# "Emplacement" is where a part goes on the joinery ("en traverse haute"), not which ...
_LOCATION = re.compile(r"^\W*localisations?\b[ \t]*:?[ \t]*(.*)$", re.M | _I)
# ... unless it applies everywhere
_EVERYWHERE = re.compile(r"\b(?:ensemble|tou(?:te)?s|chaque|g[ée]n[ée]rale?s?)\b", _I)
# Tender-wide fields: they stay with the general clauses.
TENDER_WIDE = frozenset({F.STANDARDS, F.CERTIFICATIONS, F.REGULATION})
# Classes and materials: an item's own replaces its parent's, like a measured value.
_CLASSES = frozenset({F.FRAME_MATERIAL, F.AEV, F.ACOUSTIC, F.SECURITY_CLASS, F.FIRE_RATING})
# Fields an item's own value replaces in full, even a parent item's.
_OWN_ONLY = frozenset({F.OPENING_TYPE, F.FINISH})
# What a shutter, blind or roller grille takes from the windows' general clauses: its
# own clauses, colours and finish, and the fitting clauses that name it. Glazing, Uw,
# acoustics or PMR clauses, and the frames' trims, sills and pre-frames, describe the
# windows, not it.
_SHUTTER_INHERITS = frozenset({F.SHUTTERS, F.COLOR, F.FINISH})
_SHUTTER_WORDS = re.compile(
    r"\bvolets?\b|\bstores?\b|\bcoffres?\b|\btabliers?\b|brise[- ]?soleil|\bBSO\b|"
    rf"persiennes?|\bgrilles?\b|\brideaux?\b|{_ROLLER_INITIALS}",
    _I,
)
# Kinds of sun protection. A clause on one kind binds the windows unless the tender
# describes that kind as items of their own: "BSO" apart, the windows keep their
# roller shutters.
_SUN_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("roller", re.compile(rf"volets?\s+roulants?|{_ROLLER_INITIALS}", _I)),
    ("bso", re.compile(r"\bBSO\b|brise[- ]?soleil|lames?\s+orientables?|v[ée]nitiens?", _I)),
    ("blind", re.compile(r"\bstores?\b(?!\s+v[ée]nitiens?)|\btoiles?\b|\bscreens?\b", _I)),
    ("swing", re.compile(r"volets?\s+(?:battants?|pliants?|coulissants?)|persiennes?", _I)),
    ("grille", re.compile(r"rideaux?\s+m[ée]talliques?|\bgrilles?\b", _I)),
)
# An opening said to have no sun protection ("châssis fixe sans volet")
_UNSHELTERED = re.compile(
    r"\bsans\s+(?:volets?|occultations?|BSO|brise[- ]?soleil|stores?|protections?\s+solaires?)\b",
    _I,
)
# Kinds of opening. An article often sorts its clauses under titles in its text, by
# kind of opening ("Châssis ouvrants coulissants", "Portes vitrées d'accès"): a clause
# on hardware, opening, profile or shutters binds the items that hold that kind.
_OPENINGS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sliding", re.compile(r"coulissant|galandage|\btranslation\b", _I)),
    ("tilt", re.compile(r"oscillo[- ]?battant|\bOB\b", _I)),
    (
        "side",
        re.compile(r"(?<!oscillo[- ])(?<!oscillo)battant|[àa]\s+la\s+fran[çc]aise|\bOF\b", _I),
    ),
    ("fixed", re.compile(r"\bfixes?\b", _I)),
    ("door", re.compile(r"\bportes?\b(?![- ]fen[êe]tres?)", _I)),
    ("top", re.compile(r"soufflet|basculant|[àa]\s+projection|italienne", _I)),
)
_BY_OPENING = frozenset({F.OPENING_TYPE, F.HARDWARE, F.PROFILE_SYSTEM, F.SHUTTERS})
# a title inside an article's text: a short line with no sentence in it ...
_TEXT_TITLE = re.compile(r"^[ \t\-–•*]*([A-ZÀ-Ÿ][^.;:!?\n]{2,80}?)[ \t]*:?[ \t]*$", re.M)
# ... or a title the PDF ran into the sentence after it ("Portes vitrées d'accès L'ensemble
# des portes ..."): a part of the joinery named first, then a sentence's first words
_JOINED_TITLE = re.compile(
    r"^[ \t\-–•*]*((?:Ensembles?|Ch[âa]ssis|Menuiseries?|Portes?|Fen[êe]tres?|Baies?|Ouvrants?|"
    r"Vantaux|Vantail)\b[^.;:!?\n]{0,60}?)[ \t]+"
    r"(?=(?:Pour\s+)?[LC]['’]ensemble\s+d|L[ae]s?\s|Ces\s|Chaque\s|Tou(?:te)?s\s+les\s)",
    re.M,
)
_VERB = re.compile(r"\b(?:ser(?:a|ont)|devr(?:a|ont)|doi(?:t|vent)|recevr(?:a|ont))\b", _I)
# ... that names a part of the joinery
_BLOCK = re.compile(
    r"\b(?:ensembles?|ch[âa]ssis|menuiseries?|portes?|fen[êe]tres?|baies?|ouvrants?|vantaux|"
    r"vantail)\b",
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
_SOLID = re.compile(
    r"\b(?:pleines?|aveugles?)\b|\bsans\s+(?:vitrage|oculus|hublot)\b|\bt[ôo]l[ée]e?s?\b|"
    r"\bt[ôo]les?\b[^.;]{0,30}\bfaces?\b|\b(?:vantaux|vantail|parements?)\s+(?:en\s+)?t[ôo]les?\b",
    _I,
)
# A gate or a fence is no part of the envelope: it takes no glazing, thermal, air or
# sealing clause of the windows, only their colour, finish and door hardware.
_GATE = re.compile(r"\bportails?\b|\bportillons?\b|\bcl[ôo]tures?\b", _I)
_GATE_INHERITS = frozenset({F.COLOR, F.FINISH, F.HARDWARE, F.SECURITY_CLASS, F.ACCESSIBILITY})


def names_gate(text: str) -> bool:
    """Whether a heading or a line names a gate or a fence."""
    return bool(_GATE.search(text))


_GLAZED = re.compile(
    r"\bvitr(?:[ée]e?s?|ages?)\b|\boculus\b|\bhublots?\b|\bremplissage\s+verre", _I
)
# A frame filled with solid panels: "châssis à remplissage par panneaux pleins".
_PANELLED = re.compile(
    r"\b(?:panneaux?|remplissages?)\b[^.;]{0,30}?\b(?:pleins?|opaques?|sandwichs?)\b", _I
)
# glass named in any words, not glass wool
_GLASS = re.compile(rf"{_GLAZED.pattern}|(?<!laine\sde\s)\bverres?\b", _I)
# a window or a bay is glazed by its name, whatever panels it also has
_GLAZED_BY_NAME = re.compile(r"fen[êe]tres?|\bbaies?\b|lanterneaux?|oscillo", _I)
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
    """The kind of joinery item a heading names, or None for a general heading.

    What it is fitted with does not make its kind: "Fenêtres de toit avec store intérieur"
    is a window, unless the heading names nothing else ("Store avec coffre"). Nor does
    the opening it is for: "Volet roulant pour porte-fenêtre" is a shutter.
    """
    if _GENERAL.search(heading) or _ACCESSORY.search(heading) or _OTHER_TRADE.search(heading):
        return None
    for named in dict.fromkeys((_FITTED.sub("", _FOR_OPENING.sub("", heading)), heading)):
        for kind, pattern in _KINDS:
            if pattern.search(named):
                return kind
    return ItemKind.WINDOW if _CODE.search(heading) else None


def _named_kind(heading: str) -> ItemKind | None:
    """The kind a heading's words name, not its plan mark alone."""
    return kind_of(_CODE.sub(" ", heading))


# what opens an item's text when it describes the item: its kind, before any other words
_TEXT_LEAD = re.compile(
    r"^\W*(?:(?:fourniture|f\.?\s*et\s*p\.?|mise en (?:œ|oe)uvre)\s+(?:et\s+pose\s+)?"
    r"(?:d['’]\s*|de\s+(?:la\s+|l['’]\s*)?|des\s+)|pose\s+(?:d['’]\s*|de\s+|des\s+))?"
    r"(?:(?:une?|les?|la|l['’]|des)\s*)?",
    _I,
)


def _without(text: str, heading: str) -> str:
    """An item's text without its heading's lines, which each of its chunks opens with."""
    return "\n".join(line for line in text.splitlines() if line.strip() != heading.strip())


def _first_kind(text: str) -> ItemKind | None:
    """The kind an item's text names first, when the text opens on the item itself:
    "Porte d'entrée vitrée, …", "Fourniture et pose d'un bloc-porte …"."""
    first = re.split(r"(?<=[.;:])\s|\n", text.strip(), maxsplit=1)[0][:160]
    lead = _TEXT_LEAD.match(first)
    rest = first[lead.end() :] if lead else first
    # the kind is one of its first words: "Porte …", "Bloc-porte …", not "… pour les portes"
    head = " ".join(rest.split()[:3])
    if not any(pattern.search(head) for _, pattern in _KINDS):
        return None
    return _named_kind(rest)


# What a heading says the item is fitted with: "avec store intérieur", "équipée de volets".
# A door it is built with is part of what it is: "Ensemble menuisé avec bloc-porte".
_FITTED = re.compile(
    r"\s(?:avec|équipée?s?\s+d[e'’]|munie?s?\s+d[e'’]|y\s+compris)\s+"
    r"(?:(?:une?|des|leurs?|son|sa|ses)\s+)?"
    r"(?=(?:stores?|volets?|brise-?\s?soleils?|BSO|persiennes?|occult\w*|moustiquaires?"
    r"|coffres?|moteurs?|motorisations?|grilles?|entrées?\s+d['’]air|lames?)\b).*$",
    _I | re.S,
)


# The opening an item is for: "VR à treuil pour baie de 120 x 135 cm".
_FOR_OPENING = re.compile(
    r"\s+pour\s+(?:(?:les?|la|l['’]|une?|des|chaque)\s*)?"
    r"(?=(?:baies?|fen[êe]tres?|portes?|ch[âa]ssis|menuiseries?|ouvertures?)\b).*$",
    _I | re.S,
)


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
    label: str | None = Field(
        default=None,
        description="What the value is for on this item, as the lines that bind it say: a"
        " window's 'Fenêtres' of a class the list gives windows and doors alike.",
    )
    held_for: str | None = Field(
        default=None, description="Why the value is only offered to check on this item."
    )
    sun_protection: bool = Field(
        default=False,
        description="A colour, finish, fire class or material its own text says of its"
        " shutters or blinds alone, not of its frame: the recap shows it with them, or says"
        " whose it is.",
    )

    @property
    def mine(self) -> bool:
        """Whether the item states the value itself, of its own frame."""
        return not self.inherited and not self.sun_protection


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
    written: str | None = Field(
        default=None,
        description="The size as the CCTP writes it when a side adds parts up: '102 / 170+130'"
        " is 1020 x 3000 for a bay and its transom, but may be a sloped bay's two heights.",
    )


class PricedApart(BaseModel, frozen=True):
    """Words of the CCTP that price an item apart from the base offer, and where they are."""

    quote: str = Field(description="The heading or sentence: 'Châssis fixes, en option'.")
    page: int | None = None
    chunk_id: str | None = None

    def line(self) -> str:
        page = f" (p. {self.page})" if self.page is not None else ""
        return f'"{self.quote}"{page}'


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
    priced_apart: PricedApart | None = Field(
        default=None,
        description="What prices it apart from the base offer, in its heading, its own text or"
        " a heading above it: a variant, an option, an optional work or phase, or a price"
        " 'pour mémoire' only.",
    )
    values: dict[SpecField, list[ItemValue]] = Field(default_factory=dict)
    held: dict[SpecField, list[ItemValue]] = Field(
        default_factory=dict,
        description="Values of the rules held apart, its own and the clauses it would inherit:"
        " offered to check, not shown.",
    )

    def own(self, field: SpecField) -> list[Requirement]:
        return [v.requirement for v in self.values.get(field, []) if v.mine]

    def own_fields(self) -> set[SpecField]:
        """The fields the item states itself: its frame's, not its blinds' colour."""
        return {f for f, values in self.values.items() if any(v.mine for v in values)}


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
    other_work: dict[str, list[Requirement]] = Field(
        default_factory=dict,
        description="Values of articles on joinery the lot removes, keeps or fits inside, by"
        " heading.",
    )
    held: dict[SpecField, list[Requirement]] = Field(
        default_factory=dict,
        description="General clauses of the rules held apart: offered to check, not inherited.",
    )
    located: dict[str, str] = Field(
        default_factory=dict,
        description="Where an article held apart says it applies, by heading.",
    )
    price_list: dict[str, list[Requirement]] = Field(
        default_factory=dict,
        description="Values read in a price list bound into the CCTP, by heading: no item's.",
    )
    articles: dict[str, str] | None = Field(
        default=None,
        description="Every article number the CCTP gives, with its title: what a DPGF line's"
        " number is checked against. None when not known.",
    )


_NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s")


# An opening's size in an entry's title: "120 x 135 cm".
_ENTRY_SIZE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mm|cm|m)?\s*[x×]\s*\d+", _I)


def _entry_kinds(scopes: set[str], outline: dict[str, list[str]]) -> dict[str, ItemKind]:
    """The kind of the sized entries an article lists without naming it again: under
    "8.2 Brise-soleil fixe", "8.2.1 Lames horizontales - 300 x 40 cm" is a sun shade.
    A part or a general heading stays none."""
    kinds: dict[str, ItemKind] = {}
    for scope in scopes:
        path = outline.get(scope, [])
        if scope not in path or path.index(scope) == 0 or not _ENTRY_SIZE.search(scope):
            continue
        if _GENERAL.search(scope) or _ACCESSORY.search(scope) or _OTHER_TRADE.search(scope):
            continue
        article = path[path.index(scope) - 1]
        own, above = _NUMBER.match(scope), _NUMBER.match(article)
        if own is None or above is None or not own.group(1).startswith(f"{above.group(1)}."):
            continue
        if own.group(1).count(".") != above.group(1).count(".") + 1:
            continue
        if (kind := kind_of(article)) is not None:
            kinds[scope] = kind
    return kinds


def _below(
    scopes: set[str], outline: dict[str, list[str]], lots: dict[str, str | None]
) -> dict[str, set[str]]:
    """The headings under each heading: "2.2 Fenêtres M1" under "2 Menuiseries".

    By number, since a PDF's outline can lose the nesting: every heading with that
    number heads them (a contents line and its article share it), unless they sit in
    another lot, since lots reuse numbers. And by the outline, for unnumbered headings.
    """
    numbers: dict[str, list[str]] = {}
    for scope in scopes:
        if m := _NUMBER.match(scope):
            numbers.setdefault(m.group(1), []).append(scope)
    below: dict[str, set[str]] = {scope: set() for scope in scopes}
    for number, same in numbers.items():
        under = [s for other, ss in numbers.items() if other.startswith(f"{number}.") for s in ss]
        for scope in same:
            lot = lots.get(scope)
            below[scope].update(s for s in under if lot is None or lots.get(s) in (None, lot))
    for scope, path in outline.items():
        if scope in path:
            for head in path[: path.index(scope)]:
                if head in below:
                    below[head].add(scope)
    return below


def _shuttered(scope: str, under: set[str], stated: dict[str, set[SpecField]]) -> bool:
    """Whether an item heading that describes itself heads only its own sun protection:
    "5.2.3 Fenêtre type C" over "5.2.3.1 Store" stays an item, beside it."""
    return (
        kind_of(scope) is not ItemKind.SHUTTER
        and all(kind_of(s) is ItemKind.SHUTTER for s in under)
        and bool(stated.get(scope, set()) & _DESCRIBES)
    )


def _not_new(heading: str) -> bool:
    """Whether a heading is about joinery the lot removes, keeps or fits inside."""
    return bool(_NOT_NEW.search(heading)) and not _NEW.search(heading)


def _siblings(
    scope: str, scopes: set[str], outline: dict[str, list[str]], lots: dict[str, str | None]
) -> set[str]:
    """The headings beside a heading: "3.2 Fenêtres" and "3.3 Portes" beside "3.1 Menuiseries"."""
    beside: set[str] = set()
    if m := _NUMBER.match(scope):
        up = m.group(1).rpartition(".")[0]
        depth = m.group(1).count(".")
        lot = lots.get(scope)
        for other in scopes - {scope}:
            if (n := _NUMBER.match(other)) and n.group(1).count(".") == depth:
                same_lot = lot is None or lots.get(other) in (None, lot)
                if n.group(1).rpartition(".")[0] == up and same_lot:
                    beside.add(other)
    path = outline.get(scope, [])
    if scope in path and path.index(scope):
        head = path[path.index(scope) - 1]
        beside |= {
            other
            for other, p in outline.items()
            if other != scope and other in p and p.index(other) and p[p.index(other) - 1] == head
        }
    return beside


def _families(
    scopes: set[str],
    named: set[str],
    below: dict[str, set[str]],
    outline: dict[str, list[str]],
    *,
    lots: dict[str, str | None],
    stated: dict[str, set[SpecField]],
) -> set[str]:
    """Family headings that stand for an item: "2 Menuiseries PVC - Logements".

    A family heading is the item when its own text describes joinery (a material, an
    opening, a glazing or a profile of its own), no heading under it names an item but
    its sun protection and no heading after it, beside it, names one: "3.1 Menuiseries
    aluminium" before "3.2 Fenêtres" and "3.3 Portes" holds the clauses its neighbours
    share, while "3.4 Menuiseries type B" after them is one more item.
    """
    named_items = {s for s in named if not below[s] & named}
    heads: dict[str, set[str]] = {}  # every heading of the outline, by number
    for path in outline.values():
        for head in path:
            if m := _NUMBER.match(head):
                heads.setdefault(m.group(1), set()).add(head)

    def under_general(scope: str) -> bool:
        """Whether it sits in a general chapter: "4.0.1.1 Menuiseries aluminium" under
        "4.0 Généralités" describes a material, not an item."""
        path = outline.get(scope, [])
        above = set(path[: path.index(scope)]) if scope in path else set()
        if m := _NUMBER.match(scope):
            parts = m.group(1).split(".")
            above.update(
                h for i in range(1, len(parts)) for h in heads.get(".".join(parts[:i]), ())
            )
        return any(_GENERAL.search(h) or _MATERIALS.search(h) for h in above)

    order = {scope: i for i, scope in enumerate(outline)}

    def after(other: str, scope: str) -> bool:
        """Whether a heading comes after another: shared clauses come before the items."""
        return order.get(other, 0) > order.get(scope, 0)

    return {
        scope
        for scope in scopes
        if _FAMILY.search(scope)
        and stated.get(scope, set()) & _DESCRIBES
        and not (
            _GENERAL.search(scope)
            or _ACCESSORY.search(scope)
            or _OTHER_TRADE.search(scope)
            or _not_new(scope)
        )
        and not {s for s in below[scope] & named if kind_of(s) is not ItemKind.SHUTTER}
        and not {
            s for s in _siblings(scope, scopes, outline, lots) & named_items if after(s, scope)
        }
        and not under_general(scope)
    }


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
        self.by_index = {c.index: c for c in chunks or ()}

    def chunk(self, req: Requirement) -> Chunk | None:
        return self.by_id.get(req.citation.chunk_id) if req.citation else None

    def article(self, chunk: Chunk) -> list[Chunk]:
        """The chunks of the article a chunk is part of, in reading order."""
        first = chunk
        while (
            prev := self.by_index.get(first.index - 1)
        ) and prev.section_path == chunk.section_path:
            first = prev
        parts = [first]
        while (
            nxt := self.by_index.get(parts[-1].index + 1)
        ) and nxt.section_path == chunk.section_path:
            parts.append(nxt)
        return parts

    def earlier(self, chunk: Chunk) -> Iterator[Chunk]:
        """The parts of the same article before a chunk, nearest first: a long article
        is cut into several chunks."""
        index = chunk.index - 1
        while (prev := self.by_index.get(index)) and prev.section_path == chunk.section_path:
            yield prev
            index -= 1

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
    priced = _price_list(chunks or ())
    bare = _bare_titles(chunks or ()) | priced | _contents_titles(chunks or ())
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
    named = {s for s in scopes if kind_of(s) is not None and not _OTHER_TRADE.search(s)}
    entry_kinds = _entry_kinds(scopes - named, outline)
    named |= set(entry_kinds)
    below = _below(scopes, outline, lots)
    stated: dict[str, set[SpecField]] = {}  # the fields each heading's own text states
    for req in reqs:
        stated.setdefault(req.scope or "", set()).add(req.field)
    candidates = named | _families(scopes, named, below, outline, lots=lots, stated=stated)
    parents = {
        scope
        for scope, under in below.items()
        if under & candidates
        and not (scope in candidates and _shuttered(scope, under & candidates, stated))
    }
    items: dict[str, JoineryItem] = {}
    for scope, path in outline.items():
        if scope in candidates and scope not in parents:
            group = path[path.index(scope) - 1] if scope in path and path.index(scope) else None
            items[scope] = JoineryItem(
                name=scope,
                group=group,
                codes=_codes(scope),
                kind=kind_of(scope) or entry_kinds.get(scope) or ItemKind.WINDOW,
            )
    texts = _read_texts(items, chunks or ())
    for scope, item in items.items():
        # a heading that names no kind ("ME03", "Type B") or only its family's: the item's
        # own first sentence says what it is ("Porte d'entrée vitrée …")
        if (
            scope not in entry_kinds
            and _named_kind(scope) is None
            and (said := _first_kind(_without(texts.get(scope, ""), scope))) is not None
        ):
            item.kind = said
    _note_priced_apart(items, outline, chunks or ())
    localised = _localised(chunks or (), keep=candidates | parents)
    sorted_ = _sort(
        reqs,
        items,
        candidates=candidates,
        below=below,
        place=place,
        check=check,
        localised=localised,
        priced=priced,
    )
    for scope in _contents_twins(items):
        del items[scope]
    above_items = {h for scope in items for h in outline.get(scope, [])}
    bind = [*sorted_.shared, *sorted_.general]
    offer_ = [*sorted_.held_shared, *sorted_.held]
    apart = _shutters_apart(items, texts, [*bind, *offer_], place)
    for scope, item in items.items():
        for bound, offer in ((bind, False), (offer_, True)):
            _inherit(
                item,
                outline.get(scope, []),
                bound,
                place,
                above_items,
                apart=apart,
                text=texts.get(scope, ""),
                offer=offer,
            )
        _drop_said_colours(item)
        _drop_located_openings(item)
        item.values = {f: item.values[f] for f in FIELD_CATALOG if f in item.values}
        item.held = {f: item.held[f] for f in FIELD_CATALOG if f in item.held}
    return ItemBook(
        items=list(items.values()),
        general=_by_field(sorted_.general),
        accessories=sorted_.accessories,
        outside=sorted_.outside,
        other_work=sorted_.other_work,
        held=_by_field(sorted_.held),
        located={r.scope: localised[r.scope] for r in sorted_.held if r.scope in localised},
        price_list=sorted_.price_list,
    )


class _Sorted:
    """The values sorted by what they describe: an item, a chapter or no item."""

    def __init__(self) -> None:
        self.general: list[Requirement] = []
        self.shared: list[Requirement] = []  # a parent item's values, for its children only
        self.held: list[Requirement] = []  # general clauses of the rules held apart
        self.held_shared: list[Requirement] = []
        self.accessories: dict[str, list[Requirement]] = {}
        self.outside: dict[str, list[Requirement]] = {}
        self.other_work: dict[str, list[Requirement]] = {}
        self.price_list: dict[str, list[Requirement]] = {}


def _sort(
    reqs: Sequence[Requirement],
    items: dict[str, JoineryItem],
    *,
    candidates: set[str],
    below: dict[str, set[str]],
    place: _Place,
    check: Collection[str],
    localised: Collection[str] = (),
    priced: Collection[str] = (),
) -> _Sorted:
    """Give each item its own values; sort the rest by what they bind.

    An article that is no item and heads none, but says where it applies, binds the
    items there only: its clauses are offered to check rather than given to every item.
    """
    out = _Sorted()
    for req in reqs:
        where = req.scope or ""
        if where in priced:
            out.price_list.setdefault(where, []).append(req)
        elif where and _OTHER_TRADE.search(where) and _states(req, where, place):
            out.outside.setdefault(where, []).append(req)
        elif where and _ACCESSORY.search(where):
            out.accessories.setdefault(where, []).append(req)
        elif where and _not_new(where) and not ({where} | below.get(where, set())) & candidates:
            out.other_work.setdefault(where, []).append(req)  # it is no item and heads none
        elif req.rule is not None and req.rule in check:
            if where in items:
                items[where].held.setdefault(req.field, []).append(ItemValue(requirement=req))
            else:
                (out.held_shared if where in candidates else out.held).append(req)
        elif where in items:
            sun = _sun_said(req) if items[where].kind is not ItemKind.SHUTTER else None
            items[where].values.setdefault(req.field, []).append(
                ItemValue(requirement=req, label=sun, sun_protection=sun is not None)
            )
        elif where in candidates:
            out.shared.append(req)
        elif where in localised and req.field not in TENDER_WIDE:
            out.held.append(req)
        else:
            out.general.append(req)
    return out


def _localised(chunks: Sequence[Chunk], *, keep: Collection[str]) -> dict[str, str]:
    """The articles, other than those in ``keep``, that say where they apply and that it
    is not everywhere ("Localisation : porte d'entrée et bureau", "suivant plans"), with
    where they say."""
    texts: dict[str, list[str]] = {}
    for chunk in chunks:
        if chunk.scope and chunk.scope not in keep:
            texts.setdefault(chunk.scope, []).append(chunk.text)
    found: dict[str, str] = {}
    for scope, parts in texts.items():
        text = "\n".join(parts)
        for m in _LOCATION.finditer(text):
            where = m.group(1).strip() or text[m.end() :].strip().split("\n", 1)[0]
            if where and not _EVERYWHERE.search(where):
                where = where.strip(" .;")
                found.setdefault(scope, where if len(where) <= 160 else f"{where[:157]}…")
    return found


def _price_list(chunks: Sequence[Chunk]) -> set[str]:
    """The headings of the price lists bound into the CCTP, each from its column heads to
    the end of its lot: they price the works, they describe no item."""
    seen: set[str] = set()  # headings of the text outside any price list
    priced: set[str] = set()
    lot: str | None = None  # the lot of the open price list, if one is open
    open_ = False
    for chunk in sorted(chunks, key=lambda c: c.index):
        if open_ and _lot_key(chunk.lot) != lot:
            open_ = False
        listed = open_  # whether this chunk's heading belongs to a price list
        if not open_:
            lines = chunk.text.splitlines()
            head = next((k for k, line in enumerate(lines) if is_price_head(line)), None)
            if head is not None:
                open_, lot = True, _lot_key(chunk.lot)
                # The heading the column heads follow: an article described above them is
                # not part of the list.
                listed = all(line.strip() in ("", chunk.heading) for line in lines[:head])
        if chunk.scope and chunk.scope not in seen:
            (priced if listed else seen).add(chunk.scope)
    return priced - seen


_SIZED_TITLE = re.compile(r"\d\s*[x×]\s*\d", re.IGNORECASE)


def _bare_titles(chunks: Sequence[Chunk]) -> set[str]:
    """Titles with no text of their own, kept only so that no word is lost, and the lines
    of a cover page read as titles.

    A numbered line of a list read as a title ("1 La reconnaissance des lieux") or a
    cover line names no item and no part of the outline, unless it carries a mark or a
    size ("3.1.4 M7", "Châssis 120x215").
    """
    bare = {c.scope for c in chunks if c.scope and c.text == c.heading}
    bare -= {c.scope for c in chunks if c.scope and c.text != c.heading}
    bare |= _cover_lines(chunks)
    return {s for s in bare if s and not _CODE.search(s) and not _SIZED_TITLE.search(s)}


def _contents_titles(chunks: Sequence[Chunk]) -> set[str]:
    """Contents lines read as headings ("4.2 Volets roulants 12"): an article's entry in
    the table of contents names no item, whatever its words; the article does."""
    ordered = sorted(chunks, key=lambda c: c.index)
    entries = contents_entries(ordered)
    titles = {c.scope for i, c in enumerate(ordered) if i in entries and c.scope == c.heading}
    titles -= {c.scope for i, c in enumerate(ordered) if i not in entries}
    return {t for t in titles if t}


# The most words a cover line has below it: an index, a date ("Indice B", "MARS 2026").
_COVER_WORDS = 6


def _cover_lines(chunks: Sequence[Chunk]) -> set[str]:
    """The titles with no number before the first numbered article, with a few words at
    most below them: the lines of a cover page ("OCCULTATIONS" under the lot's title)."""
    ordered = sorted(chunks, key=lambda c: c.index)
    first = next(
        (c.index for c in ordered if c.heading[:1].isdigit() and c.text != c.heading), None
    )
    if first is None:
        return set()  # nothing numbered: no article to come before
    words: dict[str, int] = {}
    later: set[str] = set()
    for chunk in ordered:
        if not chunk.scope or chunk.scope[:1].isdigit():
            continue
        if chunk.index >= first:
            later.add(chunk.scope)
        own = chunk.text.removeprefix(chunk.heading)
        words[chunk.scope] = words.get(chunk.scope, 0) + len(own.split())
    return {s for s, n in words.items() if n <= _COVER_WORDS and s not in later}


def _read_texts(items: dict[str, JoineryItem], chunks: Sequence[Chunk]) -> dict[str, str]:
    """Each item's plan marks and sizes from its own text, and whether a door or a frame
    is solid.

    Returns each item's own text.
    """
    own: dict[str, list[Chunk]] = {}
    for chunk in sorted(chunks, key=lambda c: c.index):
        if chunk.scope in items:
            item = items[chunk.scope]
            item.codes = list(dict.fromkeys([*item.codes, *_codes_in(chunk.text)]))
            own.setdefault(chunk.scope, []).append(chunk)
    for scope, item in items.items():
        texts = [chunk.text for chunk in own.get(scope, [])]
        item.solid = (item.kind is ItemKind.DOOR and _is_solid(scope, texts)) or (
            item.kind is ItemKind.WINDOW and _is_panelled(scope, texts)
        )
        item.sizes = _sizes(scope, own.get(scope, []))
    return {scope: "\n".join(c.text for c in chunks) for scope, chunks in own.items()}


# What prices an item apart from the base offer: a variant, an option, an optional work or
# phase ("PSE", "tranche optionnelle"), or a price "pour mémoire" only. A heading needs no
# price word with "pour mémoire"; a sentence does, as it may only remind ("Pour mémoire, ...").
_APART = (
    r"\bvariantes?\b|\ben\s+options?\b|\boptions?\s+(?:n[°º]\s*)?\d+\b"
    r"|\bprestations?\s+suppl[ée]mentaires?\s+[ée]ventuelles?\b"
    r"|(?-i:\bPSE(?:\s?(?:n[°º]\s?)?\d{1,2}[a-z]?)?\b)"  # "PSE", "PSE1", "PSE n° 2a"
    r"|\btranches?\s+(?:optionnelles?|conditionnelles?)\b"
)
_APART_TEXT = re.compile(
    rf"{_APART}|\bpour\s+m[ée]moire\b[^.;\n]{{0,25}}?\b(?:chiffr|compt|valoris)\w*"
    r"|\b(?:chiffr|compt|valoris|prix)\w*[^.;\n]{0,25}?\bpour\s+m[ée]moire\b",
    _I,
)
# a heading that is only "Option", after its number or label: "CHAPITRE D : OPTION"
_OPTION_TITLE = (
    r"^\s*(?:(?:chapitre|partie|titre)\s+[\w.]{1,4}\s*[:.\-–]?\s*|[\d.\-]+\s*[:.\-–]?\s*)?"
    r"options?\s*(?:$|[:\-–]\s)"
)
_APART_HEADING = re.compile(rf"{_APART}|\bpour\s+m[ée]moire\b|{_OPTION_TITLE}", _I)
# ... unless it rules variants out, or only allows the bidder to offer one
_NOT_APART = re.compile(
    r"\b(?:aucune|sans|sauf)\s+variantes?\b|\bpas\s+(?:\w+\s+){0,2}?d[e'’]\s*variantes?\b"
    r"|\bvariantes?\b[^.;\n]{0,40}?(?:\binterdite|\bnon\s+(?:autoris|admis|accept)"
    r"|\b(?:ne|n['’])\s*(?:sont|seront|est|sera)\s+pas\b|\bsans\s+objet\b|\bn[ée]ant\b"
    r"|\b(?:autoris|admis|accept|libre|facultati))"
    r"|\b(?:propos|présent)\w*\s+(?:une?|des|d['’]autres)\s+variantes?\b",
    _I,
)


_APART_WORDS = re.compile(_APART, _I)


def apart_words(text: str) -> bool:
    """Whether a short text, such as a DPGF line, prices its work apart: a variant, an
    option, an optional work or phase."""
    ruled_out = [m.span() for m in _NOT_APART.finditer(text)]
    return any(
        not any(a <= m.start() < b for a, b in ruled_out) for m in _APART_WORDS.finditer(text)
    )


def _note_priced_apart(
    items: dict[str, JoineryItem], outline: dict[str, list[str]], chunks: Sequence[Chunk]
) -> None:
    """Note on each item the first words that price it apart from the base offer.

    Its heading, its own text or a heading above it may say so ("Variante bois", "en
    option", "PSE n° 2"); the text of a chapter above it does not, as it may only say
    whether the bidder may offer variants.
    """
    own: dict[str, list[Chunk]] = {}
    for chunk in sorted(chunks, key=lambda c: c.index):
        if chunk.scope:
            own.setdefault(chunk.scope, []).append(chunk)
    for scope, item in items.items():
        said: list[tuple[str, re.Pattern[str], Chunk | None]] = [
            (scope, _APART_HEADING, next(iter(own.get(scope, [])), None)),
            *((chunk.text, _APART_TEXT, chunk) for chunk in own.get(scope, [])),
            *(
                (heading, _APART_HEADING, next(iter(own.get(heading, [])), None))
                for heading in reversed(outline.get(scope, []))
                if heading != scope
            ),
        ]
        for text, pattern, where in said:
            quote = _apart_in(text, pattern)
            if quote:
                item.priced_apart = PricedApart(
                    quote=quote,
                    page=where.page_start if where else None,
                    chunk_id=where.id if where else None,
                )
                break


def _apart_in(text: str, pattern: re.Pattern[str]) -> str | None:
    """The words of the first sentence of a text that price an item apart, if any."""
    for match in pattern.finditer(text):
        start, end = _sentence_at(text, match.start())
        sentence = text[start:end]
        at, to = match.start() - start, match.end() - start
        if not any(a <= at < b for a, b in (m.span() for m in _NOT_APART.finditer(sentence))):
            return _words_around(sentence, at, to)
    return None


def _words_around(sentence: str, at: int, to: int, width: int = 160) -> str:
    """A sentence, or the whole words around a place in it when it is long."""
    if len(sentence.strip()) <= width:
        return " ".join(sentence.split())
    start = max(0, at - 60)
    end = min(len(sentence), max(to, start + width))
    if start:
        space = sentence.find(" ", start, at)
        start = space + 1 if space >= 0 else start
    if end < len(sentence):
        space = sentence.rfind(" ", to, end)
        end = space if space >= 0 else end
    words = " ".join(sentence[start:end].split())
    return f"{'…' if start else ''}{words}{'…' if end < len(sentence) else ''}"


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
            written=added_up(match),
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
            written=added_up(match),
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


def _is_panelled(heading: str, texts: list[str]) -> bool:
    """A frame filled with solid panels that names no glass: "Châssis à remplissage par
    panneaux pleins", not a window with a solid spandrel panel."""
    text = " ".join([heading, *texts])
    return (
        not _GLAZED_BY_NAME.search(heading)
        and bool(_PANELLED.search(text))
        and not _GLASS.search(text)
    )


# What an item's text can say of its blinds alone rather than of its frame.
_SUN_SAID = frozenset({F.COLOR, F.FINISH, F.FIRE_RATING, F.FRAME_MATERIAL})
# A colour said for one side or part of the frame: "RAL 9010 face intérieure", "bicolore".
_SIDE = re.compile(
    r"\b(?:faces?|c[ôo]t[ée]s?|parements?)\s+(?:int|ext)[ée]rieure?s?\b|"
    r"\b(?:en|[àa]\s+l['’]\s?)(?:int|ext)[ée]rieure?\b|\b(?:int|ext)[ée]rieure?s?\s*[:=]|"
    r"\bRAL\s?\d{4}\s+(?:en\s+)?(?:int|ext)[ée]rieure?s?\b|\bbi-?colo",
    _I,
)


def names_side(text: str) -> bool:
    """Whether a colour is said for one side of the frame: "RAL 9010 face intérieure"."""
    return bool(_SIDE.search(text))


# The products a colour or finish clause can be said of: the joinery, its sun
# protection, a gate.
_PRODUCTS = {
    "joinery": re.compile(
        r"menuiseries?|ch[âa]ssis|fen[êe]tres?|\bportes?\b|profil[ée]s?|dormants?|ouvrants?|"
        r"murs?[- ]rideaux?",
        _I,
    ),
    "sun": re.compile(
        r"\bvolets?\b|\bstores?\b|\bcoffres?\b|\btabliers?\b|brise[- ]?soleil|\bBSO\b|"
        r"persiennes?|(?<!mur[- ])(?<!murs[- ])\brideaux?\b|\boccult(?:ants?|ations?)\b|"
        r"protections?\s+solaires?|\blames\b|\bcoulisses\b",
        _I,
    ),
    "gate": _GATE,
}


def _sun_said(req: Requirement) -> str | None:
    """The sun protection a colour, finish, fire class or material is said of, when its
    sentence names no other product: "occultants" in "Les occultants extérieurs seront de
    teinte RAL 8004", "stores" in "Les stores justifieront d'un classement M1"."""
    if req.field not in _SUN_SAID or not req.citation or not req.citation.quote:
        return None
    said = req.citation.quote
    if {name for name, pattern in _PRODUCTS.items() if pattern.search(said)} != {"sun"}:
        return None
    found = _PRODUCTS["sun"].search(said)
    return found.group(0).lower() if found else None


def _said_of_others(req: Requirement, own: str) -> bool:
    """Whether a colour or finish clause names products, none of them the item's own:
    "les menuiseries seront thermolaquées" is no blind's, "volets RAL 9010" no window's."""
    if req.field not in (F.COLOR, F.FINISH):
        return False
    said = req.citation.quote if req.citation and req.citation.quote else req.value
    named = {name for name, pattern in _PRODUCTS.items() if pattern.search(said)}
    return bool(named) and own not in named


def _fits(
    kind: ItemKind,
    req: Requirement,
    *,
    shutters_apart: bool,
    ud_stated: bool,
    solid: bool = False,
    gate: bool = False,
    door_leaf: bool = False,
    lights: bool = False,
) -> bool:
    """Whether a general clause can describe an item of this kind."""
    own = "gate" if gate else "sun" if kind is ItemKind.SHUTTER else "joinery"
    if _said_of_others(req, own):
        return False
    if gate and req.field not in _GATE_INHERITS:
        return False
    if kind is ItemKind.SHUTTER:
        if req.field == F.INSTALLATION:
            return bool(_SHUTTER_WORDS.search(req.value))
        return req.field in _SHUTTER_INHERITS
    if solid and _glazed(req):
        return False  # no glass: no glazing, no marking of glazed leaves
    if req.field == F.SHUTTERS:
        return not shutters_apart  # the tender describes its shutters as items of their own
    if req.field == F.HARDWARE:
        door_part = bool(_DOOR_PARTS.search(req.value))
        if kind is ItemKind.DOOR:
            return door_part or not _WINDOW_PARTS.search(req.value)
        return door_leaf or not door_part  # an "ensemble" with a door leaf takes door parts
    if req.field == F.FIRE_RATING:
        return kind is ItemKind.DOOR  # a chapter's fire classes are its doors' and walls'

    if req.field == F.UW:
        if kind is ItemKind.DOOR:  # a Uw binds doors only when the tender gives no Ud, or
            return lights or not (ud_stated and _UW.search(req.value))  # its fixed lights'
        return not _UD.search(req.value)
    return True


def _inherit(
    item: JoineryItem,
    path: list[str],
    general: list[Requirement],
    place: _Place,
    above_items: set[str],
    *,
    apart: Collection[int] = (),
    text: str = "",
    offer: bool = False,
) -> None:
    """Give an item the general clauses that bind it; with ``offer``, as held values.

    A class or material the item does not state comes from the nearest heading that
    states it: a chapter's "aluminium" is not joined by the lot's "PVC". When the item
    states no frame material, the nearest of its headings that names one stands for it,
    else the materials its own text names ("portail en acier thermolaqué"). ``apart``
    holds the sun-protection clauses of a kind the tender describes as items of their own.
    """
    ud_stated = any(r.field == F.UW and _UD.search(r.value) for r in general)
    material = _materials(r.value for r in item.own(F.FRAME_MATERIAL))
    if not material and item.kind is not ItemKind.SHUTTER:  # a shutter's heading names its slats
        material = _heading_material(path) or _frame_materials(text)
    gate = item.kind is ItemKind.DOOR and names_gate(item.name)
    openings = set() if item.kind is ItemKind.SHUTTER else _openings(f"{item.name}\n{text}")
    sun = _sun_kinds(f"{item.name}\n{text}") - {"grille"}  # its own sun protection, if named
    own = item.own_fields()
    finishes = {_finish_kind(r.value) for r in item.own(F.FINISH)}
    fire = F.FIRE_RATING in own or names_fire(f"{item.name}\n{text}")
    kinds = set() if gate else _joinery_kinds(item, openings, fire=fire)
    named_apart = _apart(general)
    bound: list[tuple[Requirement, int, str | None]] = []
    for req in general:
        field = req.field
        # A parent item's description adds to its children's ("Brise-soleil orientable"
        # above "Brise-soleil des bureaux"); a measured value of the child replaces the
        # parent's, and so do how the child says it opens, how it is finished and its
        # colour: the parent's "châssis composés" names the whole set, not the door that
        # opens "à la française", its stain is not the child's paint, and the blinds'
        # colour under it is not the windows'. A colour said of one side adds the other.
        from_parent = req.scope is not None and req.scope in path
        adds = (
            from_parent
            and not FIELD_CATALOG[field].numeric
            and field not in _CLASSES
            and field not in _OWN_ONLY
            and (field != F.COLOR or _sided(req, item))
        )
        # its own paint does not say what wood it is: "chêne" still binds it
        stated = field in own and (field != F.FINISH or _finish_kind(req.value) in finishes)
        if field in TENDER_WIDE or (stated and not adds):
            continue
        if not _fits(
            item.kind,
            req,
            shutters_apart=id(req) in apart,
            ud_stated=ud_stated,
            solid=item.solid,
            gate=gate,
            door_leaf="door" in openings,
            lights=_with_lights(item),
        ):
            continue
        if not _label_fits(req, kinds, named_apart.get(field, set())):
            continue  # its list line is for another kind of joinery: "- portes : Uw ≤ 1,9"
        described = _clause_openings(req, place)
        if described and openings and not described & openings:
            continue  # a clause on another kind of opening
        if (
            field == F.SHUTTERS
            and item.kind is not ItemKind.SHUTTER
            and not _shelters(req, place, sun, text)
        ):
            continue
        chapter = _chapter(place.path(req), req.scope, above_items)
        if path and chapter and path[: len(chapter)] != chapter:
            continue  # a general clause of another chapter or lot
        if not _material_fits(req, item, material, text):
            continue
        bound.append((req, len(chapter), None))
    if item.kind is ItemKind.DOOR and not fire and not gate:
        bound = _unrated(bound)
    bound = _products(bound)
    if _NOT_LAMINATED.search(f"{item.name}\n{text}"):
        bound = [
            (r, depth, _UNLAMINATED if r.field == F.SAFETY_GLAZING else why)
            for r, depth, why in bound
        ]
    nearest: dict[SpecField, int] = {}
    for req, depth, _ in bound:
        if req.field in _CLASSES:
            nearest[req.field] = max(nearest.get(req.field, depth), depth)
    # a nearer heading states this class or material
    bound = [b for b in bound if b[0].field not in _CLASSES or b[1] >= nearest[b[0].field]]
    steel = material or _materials(r.value for r, _, _ in bound if r.field == F.FRAME_MATERIAL)
    if item.kind is ItemKind.DOOR and not gate and _glassless(item.name, text, path, steel):
        bound = [(r, depth, _GLASSLESS if _glazed(r) else why) for r, depth, why in bound]
    for req, _, held_for in bound:
        into = item.held if offer or held_for else item.values
        label = _label_on(req, kinds, named_apart.get(req.field, set()))
        into.setdefault(req.field, []).append(
            ItemValue(requirement=req, inherited=True, label=label, held_for=held_for)
        )


def _sided(req: Requirement, item: JoineryItem) -> bool:
    """Whether a parent's colour or the item's own is said for one side of the frame."""
    return any(
        names_side(r.citation.quote if r.citation and r.citation.quote else r.value)
        for r in (req, *item.own(F.COLOR))
    )


def _material_fits(req: Requirement, item: JoineryItem, material: set[str], text: str) -> bool:
    """Whether a general clause can be said of an item of this material: "Menuiseries bois"
    clauses do not bind an aluminium door, the lot's "PVC" is not the frame of "3.2
    Fenêtres aluminium", "Les bois seront du chêne" is no fabric blind's."""
    if not same_material(_materials([req.scope or ""]), material):
        return False
    if req.field == F.FRAME_MATERIAL and not same_material(_materials([req.value]), material):
        return False
    return not _wood_only(req) or _wooden(item, material, text)


# Wood or a wood species, which a colour or finish clause names for wood joinery alone:
# "Les bois utilisés seront du chêne" ...
_WOOD = re.compile(
    r"\bbois\b|\bch[êe]nes?\b|\bpins?\b|\bsapins?\b|\bm[ée]l[èe]zes?\b|\bdouglas\b|"
    r"\b[ée]pic[ée]as?\b|\bh[êe]tres?\b|\bfr[êe]nes?\b|\bm[ée]rantis?\b|\bmoabis?\b|"
    r"\birokos?\b|\bsipos?\b|\bniangons?\b|\bmovinguis?\b|\bokoum[ée]s?\b|\bred\s+cedar\b|"
    r"\beucalyptus\b|\blamell[ée][- ]coll[ée]s?\b",
    _I,
)
# ... unless the wood is a look on another material: "plaxé chêne doré", "aspect bois"
_WOOD_LOOK = re.compile(
    r"plax|\bfilms?\b|\bd[ée]cors?\b|\baspects?\b|\bimitations?\b|\bton\s+bois\b|\bfa[çc]on\b",
    _I,
)


# A finish that says how the frame is coated or looks, not what wood it is.
_COATED = re.compile(
    r"lasur|peint|vern|laqu|huil|saturat|finition|teint|poudre|anodis|traitement|plax"
    r"|\bfilms?\b|aspect|d[ée]cor|imitation",
    _I,
)


def _finish_kind(value: str) -> str:
    """A finish names the wood ("chêne", "bois exotique") or how the frame is coated."""
    return "wood" if _WOOD.search(value) and not _COATED.search(value) else "coat"


def _wood_only(req: Requirement) -> bool:
    """Whether a colour or finish clause is said of wood alone: it names wood or a wood
    species, no other material and no wood look."""
    if req.field not in (F.COLOR, F.FINISH):
        return False
    said = req.citation.quote if req.citation and req.citation.quote else req.value
    return (
        bool(_WOOD.search(said)) and not _WOOD_LOOK.search(said) and _materials([said]) <= {"boi"}
    )


def _wooden(item: JoineryItem, material: set[str], text: str) -> bool:
    """Whether an item can be of wood: a shutter or blind whose own text names wood, any
    other item whose material is wood or not known."""
    if item.kind is ItemKind.SHUTTER:
        return bool(_WOOD.search(f"{item.name}\n{text}"))
    return not material or bool(material & {"boi", "mix"})


def _unrated(
    bound: list[tuple[Requirement, int, str | None]],
) -> list[tuple[Requirement, int, str | None]]:
    """A door that gives no fire rating of its own takes its chapter's only when the
    chapter gives one for all its doors ("- Portes : EI 60" too); classes said for some
    rooms ("EI 120 pour les locaux techniques") or several classes are offered to check."""
    ratings = {comparable(r.value) for r, _, _ in bound if r.field == F.FIRE_RATING}

    def for_some(req: Requirement) -> bool:
        return len(ratings) > 1 or (label_of(req) is not None and not line_kinds(req))

    return [
        (r, depth, _UNRATED) if r.field == F.FIRE_RATING and for_some(r) else (r, depth, why)
        for r, depth, why in bound
    ]


_UNRATED = "the door gives no fire rating of its own"
# An item's own text that says its glass is not laminated or toughened: the general
# chapter's safety glass is offered to check, not given ("vitrage non feuilleté").
_NOT_LAMINATED = re.compile(
    r"\b(?:non|pas)[- ]\s*(?:de\s+(?:vitrages?|verres?)\s+)?(?:feuillet|tremp)", _I
)
_UNLAMINATED = "the item's own text says its glass is not laminated"
# A steel door names its glass when it has any ("oculus", "imposte vitrée"): one whose own
# text names none is offered the windows' glazing to check, not given it.
_METAL = re.compile(r"\bm[ée]talliques?\b", _I)
_GLASSLESS = "the steel door's own text names no glass"


def _glassless(name: str, text: str, path: list[str], material: set[str]) -> bool:
    """Whether a door is of steel, by its material, inherited too, or by its own or its
    parent articles' headings ("Ensemble bloc-porte métallique"), and its heading and own
    text name no glass."""
    said = f"{name}\n{text}"
    metal = _METAL.search("\n".join([*path, said]))
    return (material == {"aci"} or (not material and bool(metal))) and not _GLAZED.search(said)


def _glazed(req: Requirement) -> bool:
    """Whether a clause is about glass: a glazing field, or the marking of glazed leaves."""
    return req.field in _GLAZING or (
        req.field == F.ACCESSIBILITY and bool(_GLAZED.search(req.value))
    )


def _products(
    bound: list[tuple[Requirement, int, str | None]],
) -> list[tuple[Requirement, int, str | None]]:
    """The safety glass of the products a general chapter lists under their own titles
    ("Vitrage isolant 2 faces feuilletées", then its description) is offered to check
    when it lists two or more: each item takes one, and nothing says which. A sentence
    ("Prévoir des vitrages feuilletés 2 faces pour les portes") still binds."""
    titled = {comparable(r.value) for r, _, _ in bound if r.field in _PRODUCT_FIELDS and _titled(r)}
    if len(titled) < 2:
        return bound
    return [
        (r, depth, _PRODUCT) if r.field in _PRODUCT_FIELDS and _titled(r) else (r, depth, why)
        for r, depth, why in bound
    ]


_PRODUCT_FIELDS = frozenset({F.SAFETY_GLAZING})
_PRODUCT = "one of the products its general chapter lists"
# A verb, which a product's bare title lacks.
_VERB = re.compile(
    r"\b(?:ser(?:a|ont)|sont|est|doi(?:t|vent)|devr(?:a|ont)|pr[ée]voir|pr[ée]vue?s?|"
    r"comprend\w*|assur\w*|permet\w*|r[ée]pond\w*|exig\w*|requis\w*|impos\w*|utilis\w*)\b",
    _I,
)
_LIST_LINE = re.compile(r"^\s*(?:[-–—•*·▪●○►]|[a-z0-9]\))", _I)
# Where a product's description starts when the text runs it on from its title, with no
# stop between them: "Vitrage isolant 2 faces feuilletées Fourniture et pose …".
_DESCRIPTION = re.compile(r"\s(?-i:Fourniture|Fourni|Mise\s+en\s+(?:œ|oe)uvre)\b")


def _titled(req: Requirement) -> bool:
    """Whether a value comes from a product's bare title: a short line with no verb, no
    bullet and no closing stop, or the start of a line that runs on to its description."""
    quote = req.citation.quote.strip() if req.citation else ""
    title = _DESCRIPTION.split(quote, maxsplit=1)[0].strip()
    return (
        0 < len(title.split()) <= 8
        and req.value.lower() in title.lower()
        and not title.endswith((".", ";", ":"))
        and not _LIST_LINE.match(title)
        and not _VERB.search(title)
    )


def _joinery_kinds(item: JoineryItem, openings: set[str], *, fire: bool) -> set[str]:
    """The kinds of joinery a list line's label can name that an item is: those its
    heading names, else a door's (a fire-rated one's if it has a fire rating), else any
    glazed opening's (and a door's if its text has a door leaf); a door built with fixed
    lights is a window too. None for a facade or a shutter: a label binds neither."""
    if item.kind in (ItemKind.SHUTTER, ItemKind.FACADE):
        return set()
    named = kinds_named(item.name)
    if item.kind is ItemKind.DOOR and fire and (not named or "door" in named):
        return (named - {"door"}) | {"fire_door"}
    lights = {"window"} if _with_lights(item) else set()
    if named:
        return named | lights
    if item.kind is ItemKind.DOOR:
        return {"door"} | lights
    return {"window", "french_window"} | ({"door"} if "door" in openings else set())


# A door built with fixed lights or windows in one frame: "Ensemble menuisé avec
# bloc-porte", "Porte d'entrée et châssis latéral". It takes the windows' Uw beside the
# doors' Ud.
_LIGHTS = re.compile(r"\bensembles?\b|\bch[âa]ssis\b|\bfen[êe]tres?\b|\bcompos[ée]e?s?\b", _I)


def _with_lights(item: JoineryItem) -> bool:
    return with_lights(item.kind, item.name)


def with_lights(kind: ItemKind | None, name: str) -> bool:
    """Whether a door item is a door set with fixed lights: "Ensemble vitré avec porte"."""
    return kind is ItemKind.DOOR and bool(_LIGHTS.search(name))


def _apart(general: list[Requirement]) -> dict[SpecField, set[str]]:
    """Per field, the kinds a line names apart from their family: the French windows
    beside the windows, the fire-rated doors beside the doors."""
    apart: dict[SpecField, set[str]] = {}
    for req in general:
        for _, named, _ in line_kinds(req):
            apart.setdefault(req.field, set()).update(named & {"french_window", "fire_door"})
    return apart


def _label_fits(req: Requirement, kinds: set[str], apart: set[str]) -> bool:
    """Whether one of the lines that state a value can be for an item of these kinds:
    "- portes : …" is no window's, "- hors portes : …" no door's, "- Fenêtres : …" no
    French window's and "- Portes : …" no fire-rated door's when another line of the
    field names them apart."""
    lines = line_kinds(req)
    return not kinds or not lines or any(_fits_line(n, o, kinds, apart) for _, n, o in lines)


def _label_on(req: Requirement, kinds: set[str], apart: set[str]) -> str | None:
    """The labels of the lines that bind a value to an item of these kinds: a window shows
    "Fenêtres", not the doors' lines that give the same class. None leaves the recap to
    show every line's."""
    lines = line_kinds(req)
    if not kinds or not lines:
        return None
    fitting = [label for label, n, o in lines if _fits_line(n, o, kinds, apart)]
    return ", ".join(dict.fromkeys(fitting)) or None


def _fits_line(named: set[str], left: set[str], kinds: set[str], apart: set[str]) -> bool:
    out = left | ({"fire_door"} if "door" in left else set())
    if out and kinds <= out:
        return False
    if not named:
        return True
    covered = set(named)
    if "window" in named and "french_window" not in apart | left:
        covered.add("french_window")
    if "door" in named and "fire_door" not in apart:
        covered.add("fire_door")
    return bool(covered & kinds)


def _shelters(req: Requirement, place: _Place, sun: set[str], text: str) -> bool:
    """Whether a sun-protection clause can describe an opening's own: not when its text
    says it has none, nor when it names its kind and the clause another ("coffre de
    volet roulant" on a window with a BSO)."""
    if _UNSHELTERED.search(text):
        return False
    kinds = _sun_kinds_of(req, place)
    return not (sun and kinds and not kinds & sun)


def _drop_said_colours(item: JoineryItem) -> None:
    """Drop a colour another colour of the item says in full, or says first: "coloris au
    choix de l'architecte" beside "Teinte RAL au choix de l'architecte"."""
    values = item.values.get(F.COLOR, [])
    words = [comparable(v.requirement.value) for v in values]
    said = [comparable(colour_said(v.requirement.value)) for v in values]
    kept = [
        v
        for i, (v, mine) in enumerate(zip(values, said, strict=True))
        if not any(
            (other != mine and mine in other) or (other == mine and j < i and words[j] != words[i])
            for j, other in enumerate(said)
        )
    ]
    if values and len(kept) < len(values):
        item.values[F.COLOR] = kept


def _drop_located_openings(item: JoineryItem) -> None:
    """Drop the opening types read on the item's location line when its own text says
    elsewhere how it opens: "Localisation : ensemble des châssis fixes et ouvrants" names
    every kind of the places it goes, and only when the item says nothing else is it the
    item's own."""
    values = item.values.get(F.OPENING_TYPE, [])
    located = {id(v) for v in values if v.mine and _located(v.requirement)}
    if located and any(v.mine and id(v) not in located for v in values):
        item.values[F.OPENING_TYPE] = [v for v in values if id(v) not in located]


def _located(req: Requirement) -> bool:
    """Whether every sentence that gives the value gives it after "Localisation :", on a
    line of its own or run into the line before it when a PDF's lines come joined."""
    value = " ".join(req.value.split()).casefold()
    quotes = [req.citation.quote if req.citation else "", *req.also_quoted]
    return all(_after_where(value, quote) for quote in quotes)


def _after_where(value: str, quote: str) -> bool:
    where = _WHERE.search(quote)
    return where is not None and value in " ".join(quote[where.end() :].split()).casefold()


_WHERE = re.compile(r"\blocalisations?\s*:", _I)


def _openings(text: str) -> set[str]:
    return {kind for kind, pattern in _OPENINGS if pattern.search(text)}


def _clause_openings(req: Requirement, place: _Place) -> set[str]:
    """The kinds of opening a clause describes, if it says.

    An opening type or a part of the hardware names its own ("ferrure oscillo-battante");
    else the title the clause sits under in its article's text names them
    ("Châssis ouvrants coulissants"), if any title does.
    """
    if req.field not in _BY_OPENING:
        return set()
    if req.field in (F.OPENING_TYPE, F.HARDWARE):
        # "crémone cote D fixe": hardware is never a fixed light's
        own = _openings(req.value) - ({"fixed"} if req.field == F.HARDWARE else set())
        if own:
            return own
    chunk = place.chunk(req)
    if chunk is None or req.citation is None:
        return set()
    quote = req.citation.quote[:60]
    kinds: set[str] = set()
    # a clause said again under another title ("Châssis fixes") binds that kind too
    for part in place.article(chunk):
        at = part.text.find(quote)
        while at >= 0:
            title = _last_title(part.text, at)
            for earlier in place.earlier(part):  # a title on the page before still holds
                if title is not None:
                    break
                title = _last_title(earlier.text, len(earlier.text))
            opened = _openings(title) if title else set()
            if not opened:
                return set()  # said under no kind of opening: it binds them all
            kinds |= opened
            at = part.text.find(quote, at + 1)
    return kinds


def _last_title(text: str, at: int) -> str | None:
    """The last title naming a part of the joinery before ``at`` in an article's text."""
    line = text.rfind("\n", 0, at) + 1  # the clause's own line is no title ...
    end = text.find("\n", at)
    found = [(m.start(), m.group(1)) for m in _TEXT_TITLE.finditer(text, 0, line)]
    found += [  # ... unless a title was run into it
        (m.start(), m.group(1))
        for m in _JOINED_TITLE.finditer(text, 0, len(text) if end < 0 else end)
        if m.start() <= at and not _VERB.search(m.group(1))
    ]
    blocks = [title for _, title in sorted(found) if _BLOCK.search(title)]
    return blocks[-1] if blocks else None


def _sun_kinds(text: str) -> set[str]:
    return {kind for kind, pattern in _SUN_KINDS if pattern.search(text)}


def _sun_kinds_of(req: Requirement, place: _Place) -> set[str]:
    """The kinds of sun protection a clause is about: named in its value or its sentence,
    else the kind its article names last before it ("BSO ... commande individuelle")."""
    quote = req.citation.quote if req.citation else ""
    if found := _sun_kinds(req.value) or _sun_kinds(quote):
        return found
    chunk = place.chunk(req)
    at = chunk.text.find(quote[:60]) if chunk and quote else -1
    if chunk is None or at < 0:
        return set()
    last = {
        kind: max((m.start() for m in pattern.finditer(chunk.text, 0, at)), default=-1)
        for kind, pattern in _SUN_KINDS
    }
    nearest = max(last, key=last.__getitem__)
    return {nearest} if last[nearest] >= 0 else set()


def _shutters_apart(
    items: dict[str, JoineryItem],
    texts: dict[str, str],
    clauses: Sequence[Requirement],
    place: _Place,
) -> set[int]:
    """The sun-protection clauses that describe items of their own, by ``id``.

    A clause about a kind the shutter items cover is theirs. A clause about no kind
    is theirs when its article names no kind the shutter items leave out. A shutter
    item whose heading and text name no kind covers every kind.
    """
    covered: set[str] = set()
    for scope, item in items.items():
        if item.kind is ItemKind.SHUTTER:
            named = _sun_kinds(scope) or _sun_kinds(texts.get(scope, ""))
            covered |= named or {kind for kind, _ in _SUN_KINDS}
    if not covered:
        return set()
    shutters = [r for r in clauses if r.field == F.SHUTTERS]
    kinds = {id(r): _sun_kinds_of(r, place) for r in shutters}
    # the articles that name a kind no shutter item covers
    left = {r.scope for r in shutters if kinds[id(r)] - covered}
    return {
        id(r)
        for r in shutters
        if (kinds[id(r)] <= covered if kinds[id(r)] else r.scope not in left)
    }


def _materials(texts: Iterable[str]) -> set[str]:
    """The frame materials some texts name, by their first three letters: {"alu", "pvc"}."""
    return {m.group(1).lower()[:3] for text in texts for m in _MATERIAL.finditer(text)}


def same_material(named: set[str], material: set[str]) -> bool:
    """Whether a text naming these materials can describe an item of this material."""
    return not named or not material or "mix" in named | material or bool(named & material)


def _frame_materials(text: str) -> set[str]:
    """The materials a text names for the joinery itself, not for one of its parts."""
    return {
        m.group(1).lower()[:3]
        for m in _MATERIAL.finditer(text)
        if not _PART_BEFORE.search(text[max(0, m.start() - 60) : m.start()])
    }


def materials_in(text: str) -> set[str]:
    """The frame materials a text names, by their first three letters: {"alu", "aci"}."""
    return _materials([text])


def item_materials(item: JoineryItem) -> set[str]:
    """The frame materials an item states, else those its heading names."""
    return _materials(r.value for r in item.own(F.FRAME_MATERIAL)) or _materials([item.name])


def _heading_material(path: list[str]) -> set[str]:
    """The materials named by the nearest heading of an item's path that names any."""
    for heading in reversed(path):
        if found := _materials([heading]):
            return found
    return set()
