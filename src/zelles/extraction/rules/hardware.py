"""Hardware parts, and the accessibility of what a user operates."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    _TYPE_X,
    F,
    Rule,
)

# One character of a hardware part's description. The description keeps the part's
# material, model and maker ("paumelles en acier bichromaté laqué", "… de chez Dorma") and
# ends where a second part or another clause starts ("… avec poignée", "… et permettant",
# "… ou équivalent", "… suivant tableau").
_HW = r"(?:(?!\s+(?:avec|et|ou|pour|suivant|selon|compris)\b)[^.;,\n])"


RULES: list[Rule] = [
    Rule(
        F.HARDWARE,
        re.compile(
            rf"(?<![-\w])(?:crémone(?:-serrure)?{_HW}{{0,60}}|(?:\d\s+(?:à\s+\d\s+)?)?paumelles?{_HW}{{0,50}}|ferme-?\s?portes?{_HW}{{0,60}}|poignées?{_HW}{{0,50}}|renvois?\s+d'angle{_HW}{{0,30}}|barres?\s+de\s+man(?:œ|oe)uvre{_HW}{{0,30}}|(?:système\s+|quincaillerie\s+)?(?:Winkhaus|Roto|Siegenia|Ferco|Maco|Sobinco|Hoppe|Assa\s+Abloy|Dormakaba|Vachette)\b[^.;,\n]{{0,30}})",
            _I,
        ),
        0.6,
    ),
    Rule(  # further hardware named in a fitting list
        F.HARDWARE,
        re.compile(
            rf"(?<![-\w])(?:tringlerie|demi-cylindres?|barres?\s+(?:anti-?\s?paniques?|de\s+tirage)|bâtons?\s+de\s+maréchal|serrures?|béquilles?|(?:ferrage\s+(?:par\s+)?|paumelles\s+ou\s+)fiches|fiches\s+(?:bichromat\w+|réglables|laquées)|gâches?(?:\s+de\s+sécurité)?|ferme[- ]portes?|bandeaux?\s+ventouses?|ventouses?|anti-?\s?paniques?|contacteurs?\s+d'ouverture|contacteurs?\s+à\s+cl[ée]f?s?|compas(?:\s+(?:limiteurs?|de\s+sécurité))?|loqueteaux?|limiteurs?\s+d'ouverture|limitateurs?\s+de\s+débattement|houssette|rosettes?|cylindres?|butées?|sélecteurs?\s+de\s+vantail|supports?\s+d'angle|ailes?\s+de\s+préhension|ferrures|arrêts?\s+de\s+portes?|verrous?)\b{_HW}{{0,60}}",
            _I,
        ),
        0.6,
        # a part the contractor must not supply is no requirement ("pas d'option serrures");
        # a stop on a shutter's slat is a shutter part ("lame finale … butée d'arrêt")
        excludes=re.compile(
            r"\bvolets?\s+roulants?\b|\bpas\s+d'option|\bhors\s+lot\b|options?\s+(?:sont\s+)?disponibles"
            r"|\btabliers?\b|\blames?\s+finales?\b",
            _I,
        ),
    ),
    Rule(
        F.HARDWARE,
        re.compile(_TYPE_X, _I),
        0.6,
        requires=_HARDWARE_SUBJECT,
        excludes=re.compile(rf"{_GLASS_SUBJECT.pattern}|{_SHUTTER_SUBJECT.pattern}", _I),
    ),
    Rule(
        F.ACCESSIBILITY,
        re.compile(
            r"\bPMR\b[^.;\n]{0,60}|\bseuil[^.;,\n]{0,60}|\beffort de man(?:œ|oe)uvre[^.;,\n]{0,40}"
            r"|\b(?:hauteur|poignées?|organes?\s+de\s+man(?:œ|oe)uvre|commandes?|man(?:œ|oe)uvres?)\b[^.;\n]{0,50}?\b[01][.,]\d{2}\s*m\b(?:\s*(?:et|à|-)\s*[01][.,]\d{2}\s*m\b)?",
            _I,
        ),
        0.65,
        excludes=re.compile(
            r"\b(?:NF\s+)?EN\s?\d{4,5}\b", _I
        ),  # a standard's title, not a requirement
    ),
    Rule(  # clear passage for wheelchair users: "ouverture ≥ 80 cm"
        F.ACCESSIBILITY,
        re.compile(
            r"\b(?:ouverture|passage(?:\s+libre)?|largeur)\s*(?:de\s+|≥\s*|d'au\s+moins\s+|minimale?\s+de\s+)?\d{2,3}\s*cm\b",
            _I,
        ),
        0.65,
        context_requires=re.compile(r"accès|handicap|PMR|passage|seuil", _I),
    ),
]
