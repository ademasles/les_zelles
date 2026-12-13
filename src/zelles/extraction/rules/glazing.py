"""Glazing: composition, type, safety glass and spacer."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _GLASS_SUBJECT,
    _I,
    _TYPE_X,
    F,
    Rule,
)

_SAFETY_GLASS = re.compile(r"feuillet|stadip|anti-?\s?chute|effraction|sécurit|\bSP\s?\d", _I)


RULES: list[Rule] = [
    Rule(
        F.GLAZING_COMPOSITION,
        re.compile(
            r"(?<![\w/.-])(?!0\d)\d{1,2}(?:[.,]\d)?(?:\s*[/-]\s*(?!0\d)\d{1,2}(?:[.,]\d)?){2,4}(?![\w/-])"
        ),
        0.8,
        requires=re.compile(r"vitrage|verre|glace", _I),
    ),
    Rule(  # the gas or a named safety glass inside the build-up: "4/16 argon/4", "SP510/14/4"
        F.GLAZING_COMPOSITION,
        re.compile(
            r"(?<![\w/.-])(?:SP\s?\d{2,3}|\d{1,2}(?:[.,]\d)?)\s*/\s*\d{1,2}\s*(?:argon|krypton|air)?"
            r"\s*/\s*\d{1,2}(?:[.,]\d)?(?![\w/-])",
            _I,
        ),
        0.75,
        requires=re.compile(r"vitrage|verre|glace", _I),
    ),
    Rule(  # "4.16.4": dotted notation, the middle number being the gap in mm
        F.GLAZING_COMPOSITION,
        re.compile(r"(?<![\w.])\d{1,2}\.(?:[6-9]|1\d|2[0-4])\.\d{1,2}(?![\w.])"),
        0.7,
        requires=re.compile(r"vitrage|verre|glace", _I),
    ),
    Rule(  # the unit's total thickness: "vitrage isolant de 28 mm d'épaisseur"
        F.GLAZING_COMPOSITION,
        re.compile(r"(?<![\w.,])(\d{2})\s*mm\s+d'épaisseur\b", _I),
        0.65,
        before_requires=re.compile(r"vitrages?(?:\s+isolants?)?\s*(?:\(|de\s+|:)?\s*$", _I),
        normalize=lambda m: f"{m.group(1)} mm",
    ),
    Rule(  # "442+16+442": laminated panes written with plus signs
        F.GLAZING_COMPOSITION,
        re.compile(r"(?<![\w+])\d{1,3}(?:\s*\+\s*\d{1,3}){2,4}(?![\w+])"),
        0.75,
        requires=re.compile(r"vitrage|verre|glace", _I),
    ),
    Rule(
        F.GLAZING_TYPE,
        re.compile(
            r"\b(?:double|triple)\s+vitrage(?:\s+isolant)?(?:[^.;\n]{0,70}?(?:argon|krypton|émissif|ITR|contrôle solaire))?|\b(?:très\s+)?(?:basse|faible)\s+[ée]missivit[ée]\b|\bcontrôle\s+solaire\b",
            _I,
        ),
        0.75,
    ),
    Rule(  # obscured or special glass, the gas filling, a named float glass
        F.GLAZING_TYPE,
        re.compile(
            r"\b(?:verre\s+|vitrage\s+)?(?:sablé|dépoli|translucide|imprimé|granité|(?<!paroi\s)(?<!parois\s)opaque|occultant)\b|\b(?:remplissage\s+|lame\s+d'|gaz\s+)?argon\b|\bpeu\s+émissif\b|\bisolation\s+thermique\s+renforcée\b|\bplanilux\b",
            _I,
        ),
        0.7,
        requires=_GLASS_SUBJECT,
        excludes=re.compile(r"\bRAL\b|teinte|coloris", _I),
    ),
    Rule(  # the gas filling as an item of a glazing make-up: "- Gaz argon entre les verres"
        F.GLAZING_TYPE,
        re.compile(r"\b(?:remplissage\s+|lame\s+d'|gaz\s+)?(?:argon|krypton)\b", _I),
        0.65,
        before_requires=_GLASS_SUBJECT,
    ),
    Rule(
        F.SAFETY_GLAZING,
        re.compile(
            r"\b(?:vitrage\s+)?(?:feuilleté|trempé)(?:\s+de\s+sécurité)?(?:\s+\d{2}\.\d)?|\bSP\s?\d{2,3}\b|\bP[1-8][AB]\b",
            _I,
        ),
        0.75,
    ),
    Rule(  # "STADIP PROTECT 44.2", "sécurit", "anti-effraction", "anti-chute"
        F.SAFETY_GLAZING,
        re.compile(
            r"\bstadip(?:\s+protect)?(?:\s+\d{2}[.,/-]\d)?\b|\bs[ée]curit\b|\b(?:retardateur\s+d'|anti-?\s?)effraction\b|\banti-?\s?chutes?\b|(?<![\w.,/-])([1-9])\1[.,]\d(?![\w.,/-])",
            _I,
        ),
        0.7,
        requires=re.compile(rf"{_GLASS_SUBJECT.pattern}|{_SAFETY_GLASS.pattern}", _I),
        excludes=re.compile(r"\bserrures?\b|\bportes?\b(?!-fen)|\bvolets?\b", _I),
    ),
    Rule(
        F.SAFETY_GLAZING,
        re.compile(_TYPE_X, _I),
        0.65,
        requires=_SAFETY_GLASS,
    ),
    Rule(
        F.GLAZING_TYPE,
        re.compile(_TYPE_X, _I),
        0.6,
        requires=_GLASS_SUBJECT,
        excludes=_SAFETY_GLASS,
    ),
    Rule(
        F.SPACER,
        re.compile(r"\bintercalaires?\s+[^.;,\n)]{2,40}|\bwarm[- ]edge\b|\bbord chaud\b", _I),
        0.7,
        excludes=re.compile(r"transport|emball|frottement", _I),
    ),
]
