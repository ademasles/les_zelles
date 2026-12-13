"""What is fitted to the window: shutters, blinds and air inlets."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _BOX_DB,
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    _TYPE_X,
    DB,
    F,
    Rule,
)

# The inlets themselves, and what the lot does with them: supplied, fitted, slotted for.
_INLET = r"(?:grilles?\s+d['’]\s*)?entr[ée]es?\s+d['’]\s*air"
_INLET_SUBJECT = re.compile(rf"{_INLET}|grilles?\s+de\s+ventilation|bouches?\s+d['’]\s*air", _I)
_INLET_KIND = (
    r"(?:\s+(?:acoustiques?|(?:auto|hygro)\s*-?\s*r[ée]g(?:l|ul)(?:ables?|ée?s?)|type\s+[AB]\b|"
    r"insonoris[ée]e?s?))*"
)
_INLET_WORK = re.compile(
    r"\b(?:fourni\w*|pos(?:e|er|é|ée|és|ées)|réservations?|mortais\w*|percements?|découpes?|"
    r"mise\s+en\s+place|équipée?s?|intégrée?s?|munie?s?|incorporée?s?)\b",
    _I,
)

RULES: list[Rule] = [
    Rule(
        F.SHUTTERS,
        re.compile(
            r"\bvolets?\s+roulants?(?:(?![,\s]+(?:seront\s+munis|devr(?:a|ont)|choisis|ne|le\s+cas)\b)[^.;\n]){0,90}|\bstores?\s+(?:intérieurs?|extérieurs?|occultants?|vénitiens?|bannes?|à\s+projection|à\s+l'italienne|enrouleurs?|screens?)[^.;,\n]{0,40}|\bmanivelle\b|\bpersiennes?\b[^.;\n]{0,80}|\bvolets?\s+battants?[^.;\n]{0,60}|\bBSO\b|\bbrise-soleil[^.;,\n]{0,40}|\bcoffre\s+(?![-–]|afin\b|de\s+serrure|avec\s+cylindre|en\s+tôle)[^.;,\n]{2,40}|\bman(?:œ|oe)uvre\s+(?:manuelle|électrique|motorisée|radio|solaire|par\s+(?:sangle|treuil|manivelle))(?:(?!\s+(?:pour|avec)\b)[^.;\n]){0,40}",
            _I,
        ),
        0.65,
        excludes=re.compile(r"\b(?:Sw|Uw|Ug|TLw)\b", _I),  # a performance line, not a shutter spec
    ),
    Rule(  # box form and drive anywhere in a shutter sentence, even past the clause window
        F.SHUTTERS,
        re.compile(
            r"\b(?:monoblocs?|blocs?[- ]baies?|coffres?\s+(?:tunnels?|demi[- ]linteaux?)|"
            r"treuils?|sangles?|tringles?|motoris[ée]e?s?|radio|filaires?)\b",
            _I,
        ),
        0.6,
        requires=_SHUTTER_SUBJECT,
        excludes=re.compile(r"facteur\s+solaire|\bSw\b|entr[ée]es?\s+d'air", _I),
    ),
    Rule(  # an item listed under a shutter article: "- tablier composé de lames …", "- motorisation …"
        F.SHUTTERS,
        re.compile(
            r"(?<=\n)[-*•–]?\s*((?:la\s+|le\s+|les\s+)?(?:motorisation|moteurs?|tabliers?|lames?|coulisses?|"
            r"commandes?|inverseurs?|verrouillages?|treuils?|sangles?|manivelles?|fins?\s+de\s+course|"
            r"capteurs?|anémomètres?|stations?\s+météo|automatismes?|télécommandes?|lame\s+finale)"
            r"\b(?!\s*:)[^;\n]{3,80})",
            _I,
        ),
        0.6,
        heading_requires=re.compile(
            r"volets?|stores?|brise-?\s?soleil|BSO|persiennes?|protections?\s+solaires?|occultations?",
            _I,
        ),
        normalize=lambda m: m.group(1).strip(" ;:,"),
    ),
    Rule(  # decorative or fixed shutters, motors, anti-lift locks, named makers
        F.SHUTTERS,
        re.compile(
            r"\bvolets?\s+(?:décoratifs|fixes|bois)(?:\s+(?:fixes|décoratifs))?\b|\bmoteurs?\s+tubulaires?\b|\bmoteurs?\s+(?:de\s+chez\s+)?(?-i:[A-Z]{4,})\b|\banti-?\s?soul[èe]vement\b|\b(?:Griesser|Somfy|Simu|Bubendorff|Profalux)\b",
            _I,
        ),
        0.6,
    ),
    Rule(
        F.SHUTTERS,
        re.compile(_TYPE_X, _I),
        0.6,
        requires=_SHUTTER_SUBJECT,
        excludes=re.compile(rf"{_HARDWARE_SUBJECT.pattern}|{_GLASS_SUBJECT.pattern}", _I),
    ),
    Rule(  # a maker named under a shutter heading: "volets pleins de chez Dupont"
        F.SHUTTERS,
        re.compile(r"\bde\s+chez\s+((?-i:[A-Z][a-zà-ÿ]+|[A-Z]{3,}))\b", _I),
        0.6,
        heading_requires=re.compile(r"volets?|persiennes?|stores?|fermetures?", _I),
        excludes=re.compile(rf"{_HARDWARE_SUBJECT.pattern}|{_GLASS_SUBJECT.pattern}", _I),
        normalize=lambda m: m.group(1),
    ),
    Rule(  # where the inlets go: "entrées d'air … dans les coffres de volets roulants"
        F.AIR_INLETS,
        re.compile(
            r"\bentr[ée]es?\s+d'air[^.;\n]{0,60}?\b(?:dans|sur|en)\s+(?:les?\s+|la\s+)?(?:coffres?[^.;,\n]{0,30}|traverses?\s+hautes?|façades?\s+maçonnées?|imposte)",
            _I,
        ),
        0.7,
    ),
    Rule(  # a location item under an air-inlet article: "- dans les coffres de VR des pièces sèches"
        F.AIR_INLETS,
        re.compile(
            r"\b(?:dans|sur)\s+les?\s+(?:coffres?\s+de\s+(?:VR|volets?\s+roulants?)|traverses?\s+(?:hautes?|supérieures?))\b",
            _I,
        ),
        0.65,
        context_requires=re.compile(r"entr[ée]es?\s+d'air|grilles?\s+d'entr|bouches?\s+d'", _I),
    ),
    Rule(  # acoustic rating of the inlet: "Entrées d'air dans châssis Dn,e,w + Ctr ≥ 39 dB"
        F.AIR_INLETS,
        re.compile(rf"\bDn\s*,\s*e\s*,\s*w\s*\+?\s*C\s*tr\s*(?:[≥=:]\s*)?(\d{{2}}){DB}", _I),
        0.7,
        context_requires=re.compile(r"entr[ée]es?\s+d'air|grilles?|bouches?", _I),
        before_excludes=_BOX_DB,
        normalize=lambda m: f"{m.group(1)} dB",
    ),
    Rule(  # "entrée d'air hygro-régulée à affaiblissement acoustique -37dB minimum"
        F.AIR_INLETS,
        re.compile(rf"\bentr[ée]es?\s+d'air\b[^.;\n]{{0,70}}?(\d{{2}}){DB}", _I),
        0.7,
        # a shutter box's rating, or the facade's isolation the inlets are part of
        excludes=re.compile(r"coffres?|\bEA\b|\bDnT\b|isolement", _I),
        normalize=lambda m: f"{m.group(1)} dB",
    ),
    Rule(  # a maker named for the inlets
        F.AIR_INLETS,
        re.compile(r"\b(?:Aldes|Aldès|Anjos|Renson|Aereco|France\s+Air)\b", _I),
        0.65,
        requires=re.compile(r"\bair\b|ventilation|VMC|mortais|grilles?|bouches?", _I),
    ),
    Rule(
        F.AIR_INLETS,
        re.compile(
            r"\bclapets?\s+de\s+ventilation\b[^.;,\n]{0,30}|\b(?:auto|hygro)\s*-?\s*r[ée]g(?:l|ul)(?:ables?|ée?s?)\b(?:\s+type\s+[AB]\b)?",
            _I,
        ),
        0.65,
        requires=re.compile(r"\bair\b|ventilation|VMC|mortais|grilles?|bouches?", _I),
    ),
    Rule(  # the inlets the lot supplies, fits or slots for: "pose des entrées d'air acoustiques"
        F.AIR_INLETS,
        re.compile(rf"\b(?:{_INLET}{_INLET_KIND}|grilles?\s+de\s+ventilation)\b", _I),
        0.6,
        requires=_INLET_WORK,
        excludes=re.compile(r"\bsans\s+entr[ée]es?\s+d['’]\s*air", _I),
        in_heading=True,  # "3.2 Pose des entrées d'air"
    ),
    Rule(  # the airflow: "module 30", "débit 22 et 30 m3/h"
        F.AIR_INLETS,
        re.compile(
            r"\bmodules?\s+(?:de\s+)?\d{2}(?:\s*(?:,|et|ou)\s*\d{2})*(?:\s*m[3³]\s*/\s*h)?\b"
            r"|\b\d{2}\s*m[3³]\s*/\s*h(?:\s*(?:,|et|ou)\s*\d{2}\s*m[3³]\s*/\s*h)*",
            _I,
        ),
        0.6,
        context_requires=_INLET_SUBJECT,
    ),
    Rule(  # "entrées d'air … type X ou similaire"
        F.AIR_INLETS,
        re.compile(_TYPE_X, _I),
        0.6,
        requires=_INLET_SUBJECT,
        excludes=re.compile(
            rf"{_HARDWARE_SUBJECT.pattern}|{_GLASS_SUBJECT.pattern}|{_SHUTTER_SUBJECT.pattern}", _I
        ),
    ),
]
