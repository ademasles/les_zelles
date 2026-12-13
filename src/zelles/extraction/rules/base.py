"""What every rule family shares: the rule itself and the subjects several families test."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from zelles.domain.spec import SpecField

F = SpecField
_I = re.IGNORECASE


@dataclass(frozen=True)
class Rule:
    field: SpecField
    pattern: re.Pattern[str]
    confidence: float = 0.75
    requires: re.Pattern[str] | None = None  # the sentence must also match this
    excludes: re.Pattern[str] | None = None  # ...and must not match this
    normalize: Callable[[re.Match[str]], str] | None = None
    # the few words just before the match must not match this ("Dn,e,w + Ctr ≥ 39 dB")
    before_excludes: re.Pattern[str] | None = None
    # the sentence or its section headings must match this ("Tenue au feu" > "... sont M1")
    context_requires: re.Pattern[str] | None = None
    # the section headings must not match this (coffre ranges are not facade values)
    heading_excludes: re.Pattern[str] | None = None
    in_heading: bool = False  # also match inside the heading line (standards listed as items)
    heading_only: bool = False  # match only inside the heading line ("6.1 Stores bannes")
    # the few words just before the match must match this (the item being rated)
    before_requires: re.Pattern[str] | None = None
    # the section headings must match this ("Volets roulants" > "Dne,w + Ctr = 45 dB")
    heading_requires: re.Pattern[str] | None = None
    # the sentence or its two nearest headings must match this (not a lot's title)
    near_requires: re.Pattern[str] | None = None
    # a value inside a longer one of its field in the article is that one read again; None
    # leaves it to the field ("serrure" in "boîtier de serrure"), False keeps it apart
    # (a maker: "Vachette" in "cylindre européen de chez Vachette")
    inside_once: bool | None = None
    name: str = ""  # "<field>.<n>", given by ``_named``; carried by every value it finds


_BEFORE = 80  # characters looked at by ``before_excludes``

# Fragments and subjects that rules of several families share.
DB = r"\s*d\s?\(?B\)?(?:\s*\(?A\)?)?"  # "dB", "dB(A)", "d(B)"
# What sits just before a dB value that belongs to a shutter box: an air inlet's own rating
# is not read when a shutter box is the item being rated.
_BOX_DB = re.compile(
    r"(?:coffres?|\bEA\b|volets?\s+roulants?)(?:(?!\d\s*d\s?\(?B)[^\n]){0,70}$", _I
)
# "type X de chez Y ou équivalent" (or "ou similaire"): the product family follows the
# sentence's subject.
_TYPE_X = (
    r"\b(?:type|gamme|modèle|marque)\s+(?:de\s+)?[^.;\n]{2,60}?"
    r"ou\s+(?:techniquement\s+)?(?:équivalent|similaire)"
)
# The verb of a statement about a part ("les ferrures seront dissimulées", "le ferme-porte
# devra rester accessible"); what the part is made of or its type is no statement ("les vis
# seront en inox", "la crémone sera de type X").
_STATEMENT_VERB = (
    r"(?:ne\s+)?(?:(?:seront|sera)(?!\s+(?:en|de\s+type|du\s+type|réalisée?s?\s+en|fabriquée?s?\s+en)\b)"
    r"|devront|devra|doivent|doit|pourront|pourra|porteront|bénéficieront|comprendront)\b"
)
_GLASS_SUBJECT = re.compile(r"\bvitrages?\b|\bverres?\b|\bglaces?\b", _I)
_SHUTTER_SUBJECT = re.compile(
    r"\bvolets?\b|\bcoffres?\b|\bstores?\b|\btabliers?\b|brises?[- ]soleils?|\bBSO\b|persiennes?|"
    r"rideaux?\s+métalliques?",
    _I,
)
_HARDWARE_SUBJECT = re.compile(
    r"crémone|serrures?|ferme-?\s?portes?|quincaillerie|poignées?|anti-?\s?panique|barres?|"
    r"ventouses?|béquilles?|paumelles?|bandeaux?|limiteurs?|butées?",
    _I,
)
