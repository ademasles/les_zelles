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
    # how far back ``before_excludes`` looks, when a list's earlier items sit further
    # than the usual few words (0: the usual)
    before_reach: int = 0
    # the sentence, its section headings or its list's lead-in must match this ("Tenue au
    # feu" > "... sont M1"; "Porte automatique comprenant : - radars …")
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
    # the section headings or the list's lead-in must match this: the line ending on a
    # colon above the match names its subject ("Volets roulants comprenant : - tablier …")
    lead_requires: re.Pattern[str] | None = None
    # a value inside a longer one of its field in the article is that one read again
    inside_once: bool = False
    # what a value says in one wording, when a text words it several ways: the wordings
    # that say the same in one scope are one requirement, in the first one's words, and
    # hold no place among the field's other values in the article ("Teinte RAL au choix de
    # l'architecte", then "teintes RAL au choix de l'architecte")
    said: Callable[[str], str] | None = None
    # a value of fewer words names a kind in passing ("BSO", "volets roulants"), not what
    # the tender asks of it
    min_words: int = 0
    name: str = ""  # "<field>.<n>", given by ``_named``; carried by every value it finds


# Letters a tender may write without their accent: capitals often lose them ("DEPOSE",
# "CREMONE POMPIER"), and so does hasty typing.
_BARE = str.maketrans("éèêëàâäîïôöûüùçÉÈÊËÀÂÄÎÏÔÖÛÜÙÇ", "eeeeaaaiioouuucEEEEAAAIIOOUUUC")


def tolerant(pattern: re.Pattern[str]) -> re.Pattern[str]:
    """The pattern with each accented letter also matching the letter without its accent.

    A letter inside a character class is left as written: a class names the letters it
    takes ("[ée]"), and a range ("À-Ÿ") must keep its ends. So a rule whose word changes
    meaning without its accent writes the letter as a class of one: "tremp[é]" is the
    tempered glass, never the noun "trempe".
    """
    source = pattern.pattern
    out: list[str] = []
    at, in_class, class_body = 0, False, 0
    while at < len(source):
        char = source[at]
        if char == "\\":
            out.append(source[at : at + 2])
            at += 2
            continue
        if in_class:
            in_class = not (char == "]" and at > class_body)  # "[]…]" opens on a literal ]
        elif char == "[":
            in_class = True
            class_body = at + 2 if source.startswith("^", at + 1) else at + 1
            out.append(source[at:class_body])
            at = class_body
            continue
        elif (bare := char.translate(_BARE)) != char:
            char = f"[{char}{bare}]"
        out.append(char)
        at += 1
    return re.compile("".join(out), pattern.flags)


_BEFORE = 80  # characters looked at by ``before_excludes``
_LEAD = 600  # characters looked at by ``lead_requires``: a lead-in and the list under it
_LEAD_IN = re.compile(r"[^\n]*:[ \t]*$", re.MULTILINE)


def lead_in(body: str, start: int) -> str:
    """The line ending on a colon that the list a match is in starts under, within
    ``_LEAD`` characters above it: "Volets roulants intégrés comprenant :". Empty when
    there is none: a shutter named in a paragraph above leads in no window's list."""
    line = body.rfind("\n", 0, start) + 1
    leads = _LEAD_IN.findall(body, max(0, line - _LEAD), line)
    return str(leads[-1]) if leads else ""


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
_GLASS_SUBJECT = re.compile(r"\bvitrages?\b|\bverres?\b|\bglaces?\b", _I)
# Words that make a film on a glazed door the marking for the partially sighted, an
# accessibility item; without them, a "vitrophanie" decorates or hides the glass.
MARKING = re.compile(
    r"\bPMR\b|malvoyant|handicap|contrast|repérage|visualisation|signalisation|vigilance"
    r"|\bmarquages?\b|\bhauteurs?\b",
    _I,
)
# The makers of blind fabrics, whose name in a joinery CCTP is a blind's fabric: never a
# frame's profile.
_FABRIC_MAKERS = r"(?:Soltis|(?:Serge\s+)?Ferrari|Dickson|Sattler|Mermet|Copaco|Verosol)\b"
_SHUTTER_SUBJECT = re.compile(
    r"\bvolets?\b|\bcoffres?\b|\bstores?\b|\btabliers?\b|brises?[- ]soleils?|\bBSO\b|persiennes?|"
    r"rideaux?\s+métalliques?",
    _I,
)
_HARDWARE_SUBJECT = re.compile(
    r"crémone|serrures?|fermes?-?\s?portes?|quincaillerie|poignées?|anti-?\s?panique|barres?|"
    r"ventouses?|béquilles?|paumelles?|bandeaux?|limiteurs?|butées?|charnières?|butoirs?",
    _I,
)
