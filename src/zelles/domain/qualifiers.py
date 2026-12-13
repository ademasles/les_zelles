"""What a value is for, as the line that states it says.

A CCTP often lists one value per kind of joinery: "- hors portes : Uw ≤ 1,50" and
"- portes : Uw ≤ 1,90", or "- Fenêtres … A*3 E*7B V*A3" beside "- Portes-fenêtres …
A*3 E*6B V*A3". Two such values shown bare on one item leave the estimator to guess
which is which. The list line's label says it ("hors portes", "Fenêtres"), and a label
that names a kind of joinery binds the value to the items of that kind. A value followed
by what it is for ("feuilleté 2 faces pour les portes et parties fixes attenantes …") is
shown with it but binds nothing: such a clause often reaches past the kind it names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from zelles.domain.spec import Requirement

_I = re.IGNORECASE

# A list line: a bullet or a dash, or a letter or a figure closed by a bracket ("a)").
_BULLET = re.compile(r"^\s*(?:[-–—•*·▪●○►]|[a-z0-9]\))\s*", _I)
# What a label can name: a kind of joinery or of opening, or a place in the building.
_WHAT = re.compile(
    r"\bportes?\b|\bfen[êe]tres?\b|\bch[âa]ssis\b|\bbaies?\b|\bcoulissant|\bouvrants?\b|"
    r"\bfixes?\b|\bvitrines?\b|\bverri[èe]res?\b|\bmurs?[- ]rideaux?\b|\bv[ée]randas?\b|"
    r"\bimpostes?\b|\bvolets?\b|\bstores?\b|\bBSO\b|brise[- ]?soleil|\bportails?\b|"
    r"\bportillons?\b|\brdc\b|rez[- ]de[- ]chauss[ée]e|\b[ée]tages?\b|\bniveaux?\b|"
    r"\br\s?\+\s?\d|\bfa[çc]ades?\b|\bb[âa]timents?\b|\blogements?\b|parties\s+communes|"
    r"\blocaux\b|\bhalls?\b|\bsous[- ]sol\b|\bcombles?\b|\bescaliers?\b|\bpignons?\b",
    _I,
)
# A list line that opens on the joinery it is about: "- Fenêtres Uw ≤ 1,40, classement …"
_LEADING = re.compile(
    r"(?:(?:les?|la|l['’]|des)\s*)?"
    r"(?:portes?[- ]fen[êe]tres?|fen[êe]tres?|portes?|ch[âa]ssis|baies?|vitrines?|"
    r"verri[èe]res?|murs?[- ]rideaux?|v[ée]randas?|ensembles?\s+(?:menuis|vitr)[ée]s?)"
    r"(?:\s+(?:fixes?|ouvrants?|coulissant(?:es?|s)?|vitr[ée]e?s?|pleines?|"
    r"d['’]\s?entr[ée]es?|de\s+service|oscillo[- ]battant(?:es?|s)?|"
    r"[àa]\s+la\s+fran[çc]aise|basculant(?:es?|s)?))*"
    r"(?=\s*[,:;(]|\s|$)",
    _I,
)
# What follows a value to say what it is for: "(feuilleté 2 faces) pour les portes …"
_FOR = re.compile(
    r"[\s)\]]*,?\s*(pour\s+(?:les?|la|l['’]\s?|des|toutes?\s+les|chaque)\s*"
    r"(?:[^.;:!?\n]|[.,](?=\d)){3,140}?)\s*(?:[.;:!?\n]|$)",
    _I,
)
_EXCEPT = re.compile(
    r"\b(?:hors|sauf|except[ée]e?s?|autres?\s+que|[àa]\s+l['’]exception\s+des?)\b", _I
)
# The kinds of joinery a label can bind a value to.
_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("french_window", re.compile(r"\bportes?[- ]fen[êe]tres?\b", _I)),
    ("window", re.compile(r"(?<!porte[- ])(?<!portes[- ])\bfen[êe]tres?\b", _I)),
    ("door", re.compile(r"\bportes?\b(?![- ]fen[êe]tres?)", _I)),
)


@dataclass(frozen=True)
class Qualifier:
    label: str  # as the tender words it: "hors portes", "Fenêtres"
    binds: bool  # a list line's label, which names what the value is for


def qualifier(req: Requirement) -> Qualifier | None:
    """What a value is for, if the line that states it says: its list line's label, or
    a "pour les …" clause after it."""
    quote = req.citation.quote if req.citation else ""
    if bullet := _BULLET.match(quote):
        line = quote[bullet.end() :].split("\n", 1)[0]
        head, colon, rest = line.partition(":")
        if (
            colon
            and _names(head, words=6)
            and _says(rest, req.value)
            and not _says(head, req.value)
        ):
            return Qualifier(head.strip(" -–"), binds=True)
        lead = _LEADING.match(line)
        if lead and _names(lead.group(0), words=6) and not _says(lead.group(0), req.value):
            return Qualifier(lead.group(0).strip(), binds=True)
    at = quote.lower().find(req.value.lower()) if req.value else -1
    said = _FOR.match(quote, at + len(req.value)) if at >= 0 else None
    if said and _names(said.group(1), words=24):
        return Qualifier(said.group(1).strip(), binds=False)
    return None


def kinds_named(text: str) -> set[str]:
    """The kinds of joinery a heading or a label names: window, french_window, door."""
    return {kind for kind, pattern in _KINDS if pattern.search(text)}


def label_kinds(req: Requirement) -> tuple[set[str], set[str]]:
    """The kinds of joinery a value's list line is for, and those it leaves out:
    "menuiseries hors portes" names none and leaves the doors out."""
    said = qualifier(req)
    if said is None or not said.binds:
        return set(), set()
    if but := _EXCEPT.search(said.label):
        return kinds_named(said.label[: but.start()]), kinds_named(said.label[but.end() :])
    return kinds_named(said.label), set()


def _names(text: str, *, words: int) -> bool:
    return bool(text.strip()) and len(text.split()) <= words and bool(_WHAT.search(text))


def _says(text: str, value: str) -> bool:
    """Whether a part of the line holds the value: its first word, at least."""
    words = value.lower().split(maxsplit=1)
    return bool(words) and words[0] in text.lower()
