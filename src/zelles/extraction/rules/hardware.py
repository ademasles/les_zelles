"""Hardware parts, and the accessibility of what a user operates."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    _STATEMENT_VERB,
    _TYPE_X,
    F,
    Rule,
)

# One character of a hardware part's description. The description keeps the part's
# material, model and maker ("paumelles en acier bichromaté laqué", "… de chez Dorma") and
# ends where a second part or another clause starts ("… avec poignée", "… et permettant",
# "… ou équivalent", "… suivant tableau"). A component of the part itself ("… avec bras
# à compas", "… avec son coffre de serrure") or another material ("en inox ou laiton")
# goes on. A note in brackets is read whole; a closing bracket alone ends the part. The
# verb of the part's sentence ends it too ("le ferme-porte de force 3 à 6 | sera encastré"),
# and so does a label's colon before the sentence it heads ("serrures | : Il sera mis …").
_COMPONENT = r"(?:bras|barres?|coffres?\s+de\s+serrure|renvois?\s+d['’]angles?)"
_OTHER_MATERIAL = (
    r"(?:en\s+)?(?:acier|alu(?:minium)?|inox(?:ydable)?|laiton|zamak|bronze|fonte|polyamide)"
)
_SENTENCE_START = (
    r"(?:il|elle|ils|elles|on|le|la|les|l['’]|une?|des|ce|cette|ces|chaque|tout(?:e|es)?|tous)\b"
)
_HW = (
    rf"(?:(?!\s+(?:avec(?!\s+{_COMPONENT}\b)|ou(?!\s+{_OTHER_MATERIAL}\b)|et|pour|suivant|selon|"
    rf"compris)\b|\s+{_STATEMENT_VERB}|\s*:\s*{_SENTENCE_START})"
    r"(?:[^.;,\n()]|\([^.;,\n()]{0,30}\)))"
)
# Parts whose product a tender names: the key keeps the part with it.
_NAMED_PART = (
    r"serrures?|crémones?|ferme-?\s?portes?|poignées?|béquilles?|cylindres?|paumelles?|gâches?|"
    r"barres?\s+anti-?\s?paniques?|ventouses?"
)
# A part named as missing is no requirement: "vantail non muni de poignée", "sans serrure".
_ABSENT = re.compile(
    r"(?:\bnon\s+munie?s?|\bdépourvue?s?|\bdémunie?s?)\s+(?:de|d['’])\s*(?:une?\s+|la\s+|les\s+)?$"
    r"|\bsans\s+(?:une?\s+|la\s+|les\s+)?$",
    _I,
)
# A part name that starts a word, also as a list item ("-serrure"), but not the end of a
# compound ("demi-cylindre").
_START = r"(?<!\w)(?<!\w-)"

# Parts named in a fitting list, each with what tells it apart.
_PARTS = "|".join(
    [
        r"tringlerie",
        r"demi-cylindres?",
        r"barres?\s+(?:anti-?\s?paniques?|de\s+tirage)",
        r"bâtons?\s+de\s+maréchal",
        r"serrures?",
        r"(?:doubles?\s+)?béquill(?:es?|ages?)",
        r"(?:ferrage\s+(?:par\s+)?|paumelles\s+ou\s+)fiches",
        r"fiches\s+(?:bichromat\w+|réglables|laquées)",
        r"gâches?(?:\s+de\s+sécurité)?",
        r"ferme[- ]portes?",
        r"bandeaux?\s+ventouses?",
        r"ventouses?",
        r"anti-?\s?paniques?",
        r"contacteurs?\s+d'ouverture",
        r"contacteurs?\s+à\s+cl[ée]f?s?",
        r"compas(?:\s+(?:limiteurs?|de\s+sécurité))?",
        r"loqueteaux?",
        r"limiteurs?\s+d'ouverture",
        r"limitateurs?\s+de\s+débattement",
        r"houssette",
        r"rosettes?",
        r"cylindres?",
        r"butées?",
        r"sélecteurs?\s+de\s+(?:vantail|vantaux|fermeture)",
        r"supports?\s+d'angle",
        r"ailes?\s+de\s+préhension",
        r"ferrures?",
        r"arrêts?\s+de\s+portes?",
        r"verrous?",
        # parts named by their function: an arm, a knob, a guard, a lock-out, a count of points
        r"entreb[âa]illeurs?",
        r"bras\s+(?:de\s+compas|à\s+(?:compas|coulisse)|articulés?)",
        r"boutons?\s+moletés?",
        r"molettes?\s+d['’]ouverture",
        r"caches?[- ]paumelles?",
        r"(?:systèmes?\s+|dispositifs?\s+)?anti-?\s?fausses?[- ]?\s?man(?:œ|oe)uvres?",
        r"(?:dispositifs?\s+(?:de\s+protection\s+)?|joints?\s+)?anti-?\s?pinces?[- ]?\s?doigts",
        r"(?:dispositifs?\s+)?anti-?\s?dégond\w*",
        r"(?:\d|deux|trois|quatre|cinq)\s+points\s+de\s+(?:fermeture|condamnation|verrouillage)s?",
        r"condamnations?\s+(?:à|par)\s+cl[ée]f?s?",
        r"accessoires?\s+de\s+condamnation",
        r"carrés?\s+pompiers?",
        r"ferme[- ]impostes?",
        r"garnitures?\s+de\s+(?:fenêtres?|portes?|crémones?|béquilles?)",
        r"fiches?\s+à\s+(?:platines?|broches?)",
        r"bo[iî]tiers?\s+(?:de\s+)?crémones?",
        r"commandes?\s+déportées?",
        # what opens a window by motor: an actuator, a chain drive
        r"(?:doubles?\s+)?vérins?",
        r"motorisations?\s+à\s+cha[îi]nes?",
        r"(?:parties\s+)?ouvrantes?\s+motorisées?",
    ]
)
# A part named alone, with nothing that tells it apart: "poignées", "accessoires de
# condamnation". The engine drops it from an article that describes a part.
_BARE_PART = re.compile(
    rf"(?:{_PARTS}|{_NAMED_PART}|crémones?-serrures?|renvois?\s+d['’]angles?|"
    r"barres?\s+de\s+man(?:œ|oe)uvre)",
    _I,
)
# The makers of window and door hardware.
_MAKERS = (
    r"Winkhaus|Roto|Siegenia|Ferco|Maco|Sobinco|Hoppe|Assa\s+Abloy|Dormakaba|Dorma|Vachette|"
    r"GEZE|Bricard"
)


RULES: list[Rule] = [
    Rule(
        F.HARDWARE,
        re.compile(
            rf"{_START}(?:crémone(?:-serrure)?{_HW}{{0,60}}|(?:\d\s+(?:à\s+\d\s+)?)?paumelles?{_HW}{{0,50}}|ferme-?\s?portes?{_HW}{{0,60}}|poignées?{_HW}{{0,50}}|renvois?\s+d'angle{_HW}{{0,30}}|barres?\s+de\s+man(?:œ|oe)uvre{_HW}{{0,30}})",
            _I,
        ),
        0.6,
        before_excludes=_ABSENT,
    ),
    Rule(  # further hardware named in a fitting list
        F.HARDWARE,
        re.compile(rf"{_START}(?:{_PARTS})\b{_HW}{{0,60}}", _I),
        0.6,
        # a part the contractor must not supply is no requirement ("pas d'option serrures");
        # a stop on a shutter's slat is a shutter part ("lame finale … butée d'arrêt");
        # the locks of toilet doors belong to interior doors, and a blind's arms to the blind
        excludes=re.compile(
            r"\bvolets?\s+roulants?\b|\bpas\s+d'option|\bhors\s+lot\b|options?\s+(?:sont\s+)?disponibles"
            r"|\btabliers?\b|\blames?\s+finales?\b|\bWC\b|water-?\s?closets?|bec[- ]de[- ]cane"
            r"|\bstores?\b|\bbannes?\b",
            _I,
        ),
        before_excludes=_ABSENT,
    ),
    Rule(  # a part's product, named with the part: "serrure à larder type X ou équivalent"
        F.HARDWARE,
        re.compile(
            rf"(?:{_START}(?:{_NAMED_PART})\b(?:(?!\s+{_STATEMENT_VERB})[^.;,\n]){{0,30}}?\s+)?"
            rf"{_TYPE_X}",
            _I,
        ),
        0.6,
        requires=_HARDWARE_SUBJECT,
        excludes=re.compile(rf"{_GLASS_SUBJECT.pattern}|{_SHUTTER_SUBJECT.pattern}", _I),
    ),
    Rule(  # stainless or tamper-proof screws: "vis inox", "les vis seront en acier inoxydable"
        F.HARDWARE,
        re.compile(
            r"(?<!\w)(?<!à-)(?:visseries?|vis)(?!-à-vis)\b(?:(?!\s+(?:ou|pour)\b)[^.;:,\n]){0,40}?"
            r"\b(?:inox(?:ydables?)?|anti[- ]?vandalismes?)\b",
            _I,
        ),
        0.6,
        # the screws of a roof or of cladding are not the joinery's
        excludes=re.compile(r"charpente|couverture|toiture|bardage|crochets?", _I),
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
    Rule(  # a maker, alone or with its range: "quincaillerie Ferco", "… de chez Vachette"
        F.HARDWARE,
        re.compile(rf"{_START}(?:système\s+|quincaillerie\s+)?(?:{_MAKERS})\b{_HW}{{0,30}}", _I),
        0.6,
        before_excludes=_ABSENT,
        # the maker of a part is a value of its own: "cylindre européen de chez Vachette"
        inside_once=False,
    ),
]
