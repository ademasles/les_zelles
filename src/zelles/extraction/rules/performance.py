"""Performance values: thermal (Uw, Ug, Sw, TLw), air-water-wind and acoustic."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _BOX_DB,
    _I,
    DB,
    F,
    Rule,
)

NUM = r"(\d+(?:[.,]\d+)?)"
CMP = (
    r"(?:\s*(?:[:=]|[≤≦⩽]|[≥≧⩾]|<\s*/?\s*=|>\s*/?\s*=|[<>]\s*ou\s+égale?\s+à|<|>"
    r"|inférieure?\s+(?:ou\s+égale?\s+)?à|supérieure?\s+(?:ou\s+égale?\s+)?à|de|d'au plus"
    r"|d'au moins|max(?:i(?:mum|male?)?)?\.?|min(?:i(?:mum|male?)?)?\.?)\s*)*"
)
# A U-value's unit as tenders write it: "W/m².K", "W/(m2.K)", "W/m²°K", "W/m².°C".
_PER_M2K = r"W\s*/\s*\(?\s*m\s*[2²]\s*[.·]?\s*°?\s*[KC](?![^\W\d_])\s*\)?"
U_UNIT = rf"(?:\s*{_PER_M2K})?"
PAREN = r"(?:\s*\([^)\n]{0,60}\))?"  # "SWC (facteur solaire hiver sans protection) = 0,38"
U_STATED = rf"\s*{_PER_M2K}"
# The element a U-value is given for, between its symbol and its value: "Uw fenêtre",
# "Uw des portes-fenêtres", "Ud de la porte d'entrée", "Uw des fenêtres et portes-fenêtres".
_ELEMENT = (
    r"(?:portes?-fen[êe]tres?|fen[êe]tres?|baies?|ch[âa]ssis|menuiseries?|ensembles?"
    r"|blocs?-portes?|portes?(?:[ \t]+d['’][ \t]?entrée)?|murs?[- ]rideaux?)"
)
_FOR_ELEMENT = (
    r"[ \t]+(?:(?:(?:de[ \t]+)?tou(?:te)?s[ \t]+les|de[ \t]+la|de[ \t]+l['’]|des|du|d['’]une?"
    r"|pour[ \t]+(?:les|la|le|l['’]))[ \t]*)?"
    rf"{_ELEMENT}(?:[ \t]+(?:vitrée?s?|extérieure?s?))?"
    rf"(?:[ \t]*(?:,|et|ou)[ \t]+(?:(?:les|la|le|l['’]|des)[ \t]*)?{_ELEMENT})*"
)

# What sits just before a dB value that belongs to a shutter box or an air inlet.
_NOT_FACADE_DB = re.compile(
    r"(?:Dn\s*,\s*e|coffres?|\bEA\b|entr[ée]es?\s+d'air|grilles?|bouches?)"
    r"(?:(?!\d\s*d\s?\(?B)[^\n]){0,70}$",  # ...with no other dB value in between
    _I,
)
# Shutter-box sound rating: "Coffres … Dn,e,w + Ctr ≥ 48 dB", "Dne,w,Ctr = 45 dB".
DNEW = r"\bDn\s*,?\s*e\s*,?\s*w\s*[,+]?\s*\+?\s*C\s*tr\b"
_BOX_HEADING = re.compile(r"coffres?|volets?\s+roulants?", _I)
_INLET_ITEM = re.compile(
    r"(?:entr[ée]es?\s+d'air|grilles?|bouches?)(?:(?!\d\s*d\s?\(?B)[^\n]){0,70}$", _I
)


RULES: list[Rule] = [
    # Uw is the whole element's U-value: Ud for doors and Ucw for curtain walls count too.
    # The value may follow its symbol with no sign between: "Ud 1,8 W/m².K".
    Rule(F.UW, re.compile(rf"\b(?:Uw|Ud|Ucw)\b(?:\s+moyen)?{PAREN}{CMP}\s*{NUM}{U_UNIT}", _I), 0.9),
    Rule(  # a U-value given for its element, or split by a PDF: "Uw fenêtre ≤ 1,3",
        # "Uw des portes-fenêtres : 1,5", "Ud de la porte d'entrée = 1,8", "U w = 1,3"
        F.UW,
        re.compile(
            rf"(?:\bU[ \t]w\b(?:{_FOR_ELEMENT})?|\b(?:Uw|Ud|Ucw)\b{_FOR_ELEMENT})"
            rf"{PAREN}{CMP}{NUM}{U_UNIT}",
            _I,
        ),
        0.85,
    ),
    Rule(  # the U-value in words, with its unit: "le coefficient de transmission thermique
        # de la fenêtre sera de 1,3 W/m².K"
        F.UW,
        re.compile(
            r"\bcoefficients?\s+(?:de\s+transmission\s+)?(?:thermiques?|surfaciques?)"
            rf"(?:\s+globale?)?{_FOR_ELEMENT}(?:\s+(?:sera|devra\s+être|doit\s+être|est))?"
            rf"{CMP}{NUM}{U_STATED}",
            _I,
        ),
        0.7,
    ),
    Rule(  # the U-value in words with a bare symbol, in its element's own article:
        # "coefficient de transmission thermique U ≤ 1,8 W/m².K" under a door's heading
        F.UW,
        re.compile(
            r"\bcoefficients?\s+(?:de\s+transmission\s+)?(?:thermiques?|surfaciques?)"
            rf"(?:\s+globale?)?[ \t]+U\b{CMP}{NUM}{U_STATED}",
            _I,
        ),
        0.6,
        near_requires=re.compile(_ELEMENT, _I),
        # an infill panel's, a shutter box's or a wall's U-value is not the element's
        excludes=re.compile(
            r"\bpanneaux?\b|remplissages?|coffres?|caissons?|\bparois?\b|\bmurs?\b(?![- ]rideaux?)"
            r"|toitures?|planchers?|isolants?",
            _I,
        ),
    ),
    Rule(  # a second U-value for another part of the works: "Uw ≤ 1,4 W/m².K pour le
        # neuf et 1,6 pour l'existant"
        F.UW,
        re.compile(
            rf"\b(?:Uw|Ud|Ucw)\b{PAREN}{CMP}\s*\d+(?:[.,]\d+)?{U_UNIT}[ \t]+pour[ \t]+[^.;,\n]{{2,50}}?"
            rf"[ \t]+et[ \t]+(?:de[ \t]+)?(?P<second>\d+(?:[.,]\d+)?)(?={U_UNIT}[ \t]+pour\b)",
            _I,
        ),
        0.6,
        normalize=lambda m: m.group("second"),
    ),
    Rule(F.UG, re.compile(rf"\bUg\b{PAREN}{CMP}{NUM}{U_UNIT}", _I), 0.9),
    Rule(F.UJN, re.compile(rf"\b(?:Ujn|Uws)\b{PAREN}{CMP}{NUM}{U_UNIT}", _I), 0.85),
    Rule(F.SW, re.compile(rf"\b(?:Sw|facteur solaire(?:\s+Sw)?)\b{CMP}{NUM}\s*%?", _I), 0.85),
    Rule(  # "SWC (facteur solaire hiver …) = 0,38", "SW (avec protection) = 0,25"
        F.SW,
        re.compile(rf"\bS\s?W\s?[CE]?\b{PAREN}{CMP}{NUM}\s*%?", _I),
        0.8,
    ),
    Rule(
        F.TLW,
        re.compile(
            rf"\b(?:TLw|TL\s+global|transmission lumineuse(?:\s+TLw)?)\b{PAREN}{CMP}{NUM}\s*%?",
            _I,
        ),
        0.85,
    ),
    Rule(
        F.AEV,
        re.compile(
            r"\bA\s*\*\s*[1-4]\s*[-,/]?\s*E\s*\*\s*(?:[1-9]\s*[AB]?|E\s*\d{3,4})\s*[-,/]?\s*V\s*\*\s*(?:[ABC]\s*[1-5]|E\s*\d{3,4})",
            _I,
        ),
        0.95,
    ),
    Rule(  # "classe A 3 / eau E 7B / vent V A3", "A3 - E7B - VA2"
        F.AEV,
        re.compile(
            r"\bA\s*\*?\s*[1-4]\b[\s\S]{0,45}?\bE\s*\*?\s*(?:[1-9]\s?[AB]?|E\s*\d{3,4})\b[\s\S]{0,45}?\bV\s*\*?\s*(?:[ABC]\s?[1-5]|E\s*\d{3,4})\b",
            _I,
        ),
        0.85,
        requires=re.compile(r"\bair\b|AEV|étanchéité|perméabilité|classement", _I),
    ),
    Rule(  # the three classes run together: "A4E7BVA2", "A*3E*7BV*C2"
        F.AEV,
        re.compile(
            r"\bA\*?[1-4]E\*?(?:[1-9][AB]?|E\d{3,4})V\*?(?:[ABC][1-5]|E\d{3,4})\b",
            _I,
        ),
        0.9,
    ),
    Rule(
        F.ACOUSTIC,
        re.compile(
            rf"\b(?:R\s*A\s*,?\s*tr|Rw\s*\(\s*C\s*;\s*Ctr\s*\)|Rw\s*\+\s*C\s*tr|Rw)\b{CMP}\s*{NUM}{DB}",
            _I,
        ),
        0.85,
        heading_excludes=re.compile(r"coffres?|volets?|entr[ée]es?\s+d'air|grilles?", _I),
    ),
    Rule(
        F.ACOUSTIC,
        re.compile(
            rf"\b(?:DnT\s*,?\s*A\s*,\s*tr|isolement(?:\s+\w+){{0,2}}\s+de\s+façades?|isolement\s+acoustique|affaiblissement\s+acoustique|classement\s+des?\s+façades?|façades?\s+à)\b[^.;\n]{{0,40}}?{NUM}{DB}",
            _I,
        ),
        0.75,
        before_excludes=_NOT_FACADE_DB,
        heading_excludes=re.compile(r"coffres?|volets?|entr[ée]es?\s+d'air|grilles?", _I),
        normalize=lambda m: f"{m.group(1)} dB",
    ),
    Rule(  # further values in the same sentence: "..., 28 dB pour les autres façades"
        F.ACOUSTIC,
        re.compile(rf"(?<![\w,.])(\d{{2}}){DB}"),
        0.7,
        requires=re.compile(r"Ra\s*,\s*tr|acoustique|affaiblissement|DnT|isolement", _I),
        before_excludes=_NOT_FACADE_DB,
        heading_excludes=re.compile(r"coffres?|volets?|entr[ée]es?\s+d'air|grilles?", _I),
        normalize=lambda m: f"{m.group(1)} dB",
    ),
    Rule(  # a shutter box rated in a list of items: "Coffres de VR … Dn,e,w + Ctr ≥ 48 dB"
        F.ACOUSTIC,
        re.compile(rf"{DNEW}\s*(?:[≥=:]\s*)?(\d{{2}}){DB}", _I),
        0.75,
        before_requires=_BOX_DB,
        normalize=lambda m: f"{m.group(1)} dB",
    ),
    Rule(  # ...or under a shutter heading: "Volets roulants" > "Dne,w,Ctr = 45 dB"
        F.ACOUSTIC,
        re.compile(rf"{DNEW}\s*(?:[≥=:]\s*)?(\d{{2}})(?:\s*(?:à|-)\s*\d{{2}})?{DB}", _I),
        0.75,
        heading_requires=_BOX_HEADING,
        before_excludes=_INLET_ITEM,
        normalize=lambda m: f"{m.group(1)} dB",
    ),
    Rule(  # the upper end of a box range: "Dn,e,w + Ctr ≥ 47 à 42 dB"
        F.ACOUSTIC,
        re.compile(rf"(?<=\d)\s*à\s*(\d{{2}}){DB}", _I),
        0.7,
        requires=re.compile(DNEW, _I),
        heading_requires=_BOX_HEADING,
        before_excludes=_INLET_ITEM,
        normalize=lambda m: f"{m.group(1)} dB",
    ),
]
