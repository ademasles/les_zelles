"""What a value is for, as the lines that state it say.

A CCTP often lists one value per kind of joinery: "- hors portes : Uw ≤ 1,50" and
"- portes : Uw ≤ 1,90", or "- Fenêtres … A*3 E*7B V*A3" beside "- Portes-fenêtres …
A*3 E*6B V*A3". Two such values shown bare on one item leave the estimator to guess
which is which. The list line's label says it ("hors portes", "Fenêtres"), and a label
that names a kind of joinery binds the value to the items of that kind. A value several
lines state (the same class for windows and for doors) is for every kind they name.
A value followed by what it is for ("feuilleté 2 faces pour les portes et parties fixes
attenantes …") is shown with it but binds nothing: such a clause often reaches past the
kind it names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from zelles.domain.spec import Requirement, SpecField

_I = re.IGNORECASE

# A list line: a bullet or a dash, or a letter or a figure closed by a bracket ("a)").
_BULLET = re.compile(r"^\s*(?:[-–—•*·▪●○►]|[a-z0-9]\))\s*", _I)
# What a label can name: a kind of joinery, of opening or of sun protection, or a place
# in the building. A bare "châssis" or "baies" names none: "PVC (Châssis)" says nothing.
_WHAT = re.compile(
    r"\bportes?\b|\bfen[êe]tres?\b|\bcoulissant|\bouvrants?\b|\bfixes?\b|oscillo[- ]?battant|"
    r"[àa]\s+la\s+fran[çc]aise|\bbasculant|\bsoufflets?\b|\bvitrines?\b|\bverri[èe]res?\b|"
    r"\bmurs?[- ]rideaux?\b|\bv[ée]randas?\b|\bimpostes?\b|\bvolets?\b|\bstores?\b|\bBSO\b|"
    r"brise[- ]?soleil|\bportails?\b|\bportillons?\b|\brdc\b|rez[- ]de[- ]chauss[ée]e|"
    r"\b[ée]tages?\b|\br\s?\+\s?\d|\bfa[çc]ades?\b|\bb[âa]timents?\b|\blogements?\b|"
    r"parties\s+communes|\blocaux\b|\bhalls?\b|\bsous[- ]sol\b|\bcombles?\b|\bescaliers?\b|"
    r"\bpignons?\b",
    _I,
)
# A list line that opens on the joinery it is about: "- Fenêtres Uw ≤ 1,40, classement …"
_LEADING = re.compile(
    r"(?:(?:les?|la|l['’]|des)\s*)?(?:portes?|fen[êe]tres?|ch[âa]ssis|baies?|vitrines?|"
    r"verri[èe]res?|murs?[- ]rideaux?|v[ée]randas?|ensembles?)\b",
    _I,
)
# Where such a line's label ends: a value's symbol, a class, a figure or a comparison.
_LABEL_END = re.compile(
    r"(?:uw|ug|ud|sw|tlw?|rw|ra|aev|[aev]\*|classements?|coefficients?|performances?|"
    r"valeurs?)\b|[≤≥<>=]|\d",
    _I,
)
# What follows a value to say what it is for: "(feuilleté 2 faces) pour les portes …"
_FOR = re.compile(
    r"[\s)\]]*,?\s*(pour\s+(?:(?:toutes?\s+)?les|la|le|l['’]\s?|des|chaque)\s*"
    r"(?:[^.;:!?\n]|[.,](?=\d)){3,140}?)\s*(?:[.;:!?\n]|$)",
    _I,
)
# Where in the frame safety glass is asked for, said anywhere in its sentence: "vitrages
# en allège (jusqu'à 1 m) … feuilleté face extérieure".
_ZONE = re.compile(r"\ben\s+all[èe]ges?\b(?:\s*\(([^()]{1,30})\))?", _I)
_FOR_HEAD = re.compile(r"pour\s+(?:(?:toutes?\s+)?les|la|le|l['’]\s?|des|chaque)\s*", _I)
_EXCEPT = re.compile(
    r"\b(?:hors|sauf|except[ée]e?s?|autres?\s+que|[àa]\s+l['’]exception\s+des?)\b", _I
)
# A fire rating, which sets fire-rated doors apart from the others.
_FIRE = re.compile(
    r"pare[- ]?flammes?|coupe[- ]?feu|\bEI\s?\d{2,3}\b|\bE\s?\d{2,3}\b|"
    r"r[ée]sistance\s+au\s+feu",
    _I,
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


def qualifiers(req: Requirement) -> list[Qualifier | None]:
    """What each line that states the value says it is for: None for a line that says
    nothing, which makes the value everyone's."""
    first = [req.citation.quote] if req.citation and req.citation.quote else []
    zones = req.field is SpecField.SAFETY_GLAZING
    return [_qualifier(quote, req.value, zones=zones) for quote in [*first, *req.also_quoted]]


def label(req: Requirement) -> str | None:
    """What the value is for, to show beside it: the labels of all its lines, unless a
    line says it for every kind ("Fenêtres, Portes" for a class two lines give)."""
    said = qualifiers(req)
    if not said or any(q is None for q in said):
        return None
    return ", ".join(dict.fromkeys(q.label for q in said if q is not None))


def line_kinds(req: Requirement) -> list[tuple[str, set[str], set[str]]]:
    """Per line that states the value, its label, the kinds of joinery it is for and those
    it leaves out ("menuiseries hors portes" names none and leaves the doors out). Empty
    when a line names no kind, as the value is then for every kind."""
    kinds: list[tuple[str, set[str], set[str]]] = []
    for said in qualifiers(req):
        if said is None or not said.binds:
            return []
        if but := _EXCEPT.search(said.label):
            named = kinds_named(said.label[: but.start()])
            left = kinds_named(said.label[but.end() :])
        else:
            named, left = kinds_named(said.label), set()
        if not (named or left):
            return []
        kinds.append((said.label, named, left))
    return kinds


def kinds_named(text: str) -> set[str]:
    """The kinds of joinery a heading or a label names: window, french_window, door, or
    fire_door for a door with a fire rating ("Portes pare-flamme ou coupe-feu")."""
    kinds = {kind for kind, pattern in _KINDS if pattern.search(text)}
    if "door" in kinds and _FIRE.search(text):
        kinds = (kinds - {"door"}) | {"fire_door"}
    return kinds


def names_fire(text: str) -> bool:
    """Whether a text gives a fire rating: "EI 30", "coupe-feu", "pare-flammes"."""
    return bool(_FIRE.search(text))


def _qualifier(quote: str, value: str, *, zones: bool = False) -> Qualifier | None:
    if bullet := _BULLET.match(quote):
        line = quote[bullet.end() :].split("\n", 1)[0]
        head, colon, rest = line.partition(":")
        if colon and _names(head, words=6) and _says(rest, value) and not _says(head, value):
            return Qualifier(_closed(head.strip(" -–")), binds=True)
        lead = _lead(line)
        if lead and _names(lead, words=6) and not _says(lead, value):
            return Qualifier(lead, binds=True)
    at = quote.lower().find(value.lower()) if value else -1
    said = _FOR.match(quote, at + len(value)) if at >= 0 else None
    if said is not None:
        clause = _closed(said.group(1).strip())
        opening = _FOR_HEAD.match(clause)
        what = " ".join(clause[opening.end() :].split()[:3]) if opening else ""
        # what it is for comes first: "pour les portes …", not "pour le choix de la pression"
        if _names(what, words=3) and len(clause.split()) <= 24:
            return Qualifier(clause, binds=False)
    zone = _ZONE.search(quote) if zones else None
    if zone is None:
        return None
    up_to = f", {' '.join(zone.group(1).split())}" if zone.group(1) else ""
    return Qualifier(f"en allège{up_to}", binds=False)


def _lead(line: str) -> str | None:
    """The words a list line opens on, up to its first value: "Portes pare-flamme ou
    coupe-feu" in "Portes pare-flamme ou coupe-feu Uw ≤ 1,60 …"."""
    if not _LEADING.match(line):
        return None
    words: list[str] = []
    for token in line.split():
        word = token.rstrip(",;:")
        if not word or _LABEL_END.match(word) or word.startswith(("(", "[")):
            break
        words.append(word)
        if len(words) > 6:
            return None  # a sentence, not a label
        if token[-1] in ",;:":
            break
    else:
        return None  # no value after it
    return " ".join(words) or None


def _closed(text: str) -> str:
    """The text without a bracket left open at its end: "pour les locaux (TGBT, etc"."""
    depth, opened = 0, None
    for i, ch in enumerate(text):
        if ch == "(":
            opened = i if depth == 0 else opened
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            opened = None if depth == 0 else opened
    return text[:opened].rstrip(" ,") if opened is not None else text


def _names(text: str, *, words: int) -> bool:
    return bool(text.strip()) and len(text.split()) <= words and bool(_WHAT.search(text))


def _says(text: str, value: str) -> bool:
    """Whether a part of the line holds the value: its first word, at least."""
    first = value.lower().split(maxsplit=1)
    return bool(first) and first[0] in text.lower()
