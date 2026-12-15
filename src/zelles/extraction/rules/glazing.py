"""Glazing: composition, type, safety glass and spacer."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _GLASS_SUBJECT,
    _I,
    _TYPE_X,
    MARKING,
    F,
    Rule,
)

# Glass said not to be laminated or toughened: "vitrage non feuilleté", "ne sera pas trempé".
_NOT = r"(?<!\bnon\s)(?<!\bnon-)(?<!\bpas\s)"
_SAFETY_GLASS = re.compile(
    _NOT + r"feuillet|stadip|anti-?\s?chute|effraction|s[ée]curit|\bSP\s?\d", _I
)
_SAFETY_CONTEXT = re.compile(rf"{_GLASS_SUBJECT.pattern}|{_SAFETY_GLASS.pattern}", _I)
# A product named "type X ou équivalent" is not the glass's when a device comes after the
# last glass word before it: "vitrage feu, équipé d'un système d'ouverture de type X ou
# équivalent", "ouvrant de désenfumage de type X ou équivalent". The glass may lead to it
# from far ("vitrages ... résistants aux chocs (ballons, ...) : de type X ou équivalent").
_DEVICE = (
    r"syst[èe]mes?|dispositifs?|m[ée]canismes?|commandes?|d[ée]senfumage|exutoires?"
    r"|v[ée]rins?|treuils?|moteurs?|motorisations?|serrures?|ferme-?\s?portes?|poign[ée]es?"
    r"|joints?|profil[ée]s?|stores?|volets?|grilles?"
)
_DEVICE_LEADS = re.compile(
    rf"\b(?:{_DEVICE})\b(?:(?!\b(?:vitrages?|verres?|glaces?)\b)[^.;\n])*$", _I
)
# The glass's own light and solar figures, which have no field of their own: text under the
# glazing type ("Sg ≤ 0,35", "TL ≥ 60 %"). A window's Sw and TLw have fields of their own.
_GLASS_CMP = (
    r"\s*(?:(?::\s*)?(?:[<>]\s*(?:ou\s*=|ou\s+égale?\s+à|/?\s*=)?|[≤≥⩽⩾=])|:"
    r"|(?:inférieure?|supérieure?)\s+(?:ou\s+égale?\s+)?à)\s*"
)
_GLASS_FIGURE = r"(?:0?[.,]\d+|1(?:[.,]0+)?(?![.,]?\d)|\d{1,3}(?:[.,]\d+)?\s*%)"
# The lower end of a range: "0,50 < g ≤ 0,70".
_GLASS_FLOOR = r"(?:(?<![\w.,])0?[.,]\d+\s*(?:<\s*(?:ou\s*)?=?|[≤⩽])\s*)?"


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
    Rule(  # a laminated pane named with its product word inside the build-up: "44.2 silence/16/6"
        F.GLAZING_COMPOSITION,
        re.compile(
            r"(?<![\w/.-])\d{2}\.\d(?:\s+[A-Za-zÀ-ÿ]{3,15}){1,2}\s*/\s*\d{1,2}"
            r"(?:\s*(?:argon|krypton))?\s*/\s*\d{1,2}(?:[.,]\d)?(?![\w/-])",
            _I,
        ),
        0.75,
        requires=re.compile(r"vitrage|verre|glace", _I),
    ),
    Rule(
        F.GLAZING_TYPE,
        re.compile(
            # its thickness, then up to its gas or coating, read as whole words ("Vitrage"
            # holds no "ITR")
            r"\b(?:double|triple)\s+vitrage(?:\s+isolant)?(?:\s+(?:de\s+)?\d{2}\s?mm\b)?"
            r"(?:[^.;\n]{0,70}?\b(?:argon|krypton|émissif|ITR\b|contrôle\s+solaire))?"
            r"|\b(?:très\s+)?(?:basse|faible)\s+[ée]missivit[ée]\b|\bcontrôle\s+solaire\b",
            _I,
        ),
        0.75,
    ),
    Rule(  # obscured or special glass, the gas filling, a named float glass
        F.GLAZING_TYPE,
        re.compile(
            r"\b(?:verres?\s+|vitrages?\s+|glaces?\s+)?(?:sablé|dépoli|translucide|imprimé|granité|(?<!paroi\s)(?<!parois\s)opaque|occultant)e?s?\b|\b(?:remplissage\s+|lame\s+d'|gaz\s+)?argon\b|\bpeu\s+émissi(?:fs?|ves?)\b|\bisolation\s+thermique\s+renforcée\b|\bplanilux\b",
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
            r"\b"
            + _NOT
            + r"(?:vitrage\s+)?"
            + _NOT
            + r"(?:feuillet[ée]|tremp(?:[é]|(?-i:E)))"  # not the noun "trempe"
            r"(?:\s+de\s+s[ée]curit[ée])?"
            # which faces: "feuilleté 1 face", "feuilleté sur les 2 faces", "(feuilleté
            # face extérieure)"
            r"(?:\s+(?:(?:sur\s+les|sur|aux)\s+)?(?:(?:1|une|2|deux)\s+faces?\b|faces?\s+"
            r"(?:ext|int)[ée]rieures?)|\s+\d{2}[./]\d)?"
            r"|\b(?:1|une|2|deux)\s+faces?\s+feuillet[ée]e?s?|\bSP\s?\d{2,3}\b|\bP[1-8][AB]\b",
            _I,
        ),
        0.75,
        # how the glass is marked, not which glass: "les vitrages feuilletés devront être
        # identifiables"
        excludes=re.compile(r"\bidentifi(?:ables?|ation)\b", _I),
        # a metal's temper is no glass: "profilés en aluminium trempé"
        before_excludes=re.compile(r"\b(?:aluminium|alu|alliage|acier|profil\w*)\s+$", _I),
    ),
    Rule(  # "STADIP PROTECT 44.2", "sécurit", "anti-effraction", "anti-chute"
        F.SAFETY_GLAZING,
        re.compile(
            r"\bstadip(?:\s+protect)?(?:\s+\d{2}[.,/-]\d)?\b|\bs[ée]curit\b|\b(?:retardateur\s+d'|anti-?\s?)effraction\b|\banti-?\s?chutes?\b|(?<![\w.,/-])([1-9])\1[.,/]\d(?![\w.,/-])",
            _I,
        ),
        0.7,
        requires=_SAFETY_CONTEXT,
        excludes=re.compile(r"\bserrures?\b|\bportes?\b(?!-fen)|\bvolets?\b", _I),
    ),
    Rule(
        F.SAFETY_GLAZING,
        re.compile(_TYPE_X, _I),
        0.65,
        requires=_SAFETY_GLASS,
        before_excludes=_DEVICE_LEADS,
    ),
    Rule(
        F.GLAZING_TYPE,
        re.compile(_TYPE_X, _I),
        0.6,
        requires=_GLASS_SUBJECT,
        excludes=_SAFETY_GLASS,
        before_excludes=_DEVICE_LEADS,
    ),
    Rule(  # fire-resisting glass: "vitrage coupe-feu EI 30", "vitrage pare-flammes E 30"
        F.GLAZING_TYPE,
        re.compile(
            r"\bvitrages?\s+(?:coupe-?\s?feu|pare-?\s?flammes?|feu|anti-?\s?feu)\b"
            r"(?:\s+(?:EI|EW|E)\s?\d{2,3}\b)?",
            _I,
        ),
        0.65,
    ),
    Rule(
        F.SPACER,
        re.compile(r"\bintercalaires?\s+[^.;,\n)]{2,40}|\bwarm[- ]edge\b|\bbord chaud\b", _I),
        0.7,
        excludes=re.compile(r"transport|emball|frottement", _I),
        # glazing bars set between the panes ("petits bois intercalaires") are no spacer
        before_excludes=re.compile(r"(?:petits?[- ]bois|croisillons?)\s+(?:\w+\s+)?$", _I),
    ),
    Rule(  # a laminated make-up on a door's glass or in a table of glazings: "44/2", "55.2"
        F.SAFETY_GLAZING,
        re.compile(
            r"\bstadip(?:\s+protect)?\s+\d{2}[.,/]\d\b|(?<![\w.,/-])([3-9])\1[.,/][1-4](?![\w.,/-])",
            _I,
        ),
        0.65,
        context_requires=_SAFETY_CONTEXT,
    ),
    Rule(  # the pendulum class of NF EN 12600: "classement 1(B)1"
        F.SAFETY_GLAZING,
        re.compile(r"(?<![\w/-])[1-3]\s?\(?[BC]\)?\s?[1-3](?![\w/-])"),
        0.65,
        requires=re.compile(r"12\s?600|pendul|\bchocs?\b", _I),
        normalize=lambda m: re.sub(r"[\s()]", "", m.group(0)),
    ),
    Rule(  # the glass's solar factor, light reflection or transmission by symbol: "Sg ≤ 0,35",
        # "g = 0,40", "RL ext ≤ 15 %", "0,50 < g < ou = 0,70"
        F.GLAZING_TYPE,
        re.compile(
            rf"{_GLASS_FLOOR}(?:\bS\s?g\b|(?<![\w,.])g(?:\s?⊥)?(?![\w])|\bT\s?L\s?g\b"
            rf"|\bR\s?L\s?[eig]?\b(?:\s+ext(?:érieure|\.)?)?){_GLASS_CMP}{_GLASS_FIGURE}"
        ),
        0.7,
    ),
    Rule(  # ...or by name: "facteur solaire du vitrage ≤ 0,40", "réflexion lumineuse
        # extérieure : ≤ 15 %", "transmission lumineuse des vitrages ≥ 70 %"
        F.GLAZING_TYPE,
        re.compile(
            r"\b(?:(?:facteur\s+solaire|transmission\s+lumineuse)(?:\s+\(?(?:S\s?g|g|TL\s?g?)\)?)?"
            r"\s+(?:du|des|de\s+la)\s+(?:vitrages?|verres?|glaces?|vitrerie)(?:\s+\(?(?:S\s?g|g|TL\s?g?)\)?)?"
            r"|facteur\s+solaire\s+\(?(?:S\s?g|g)\)?|réflexion\s+lumineuse(?:\s+(?:extérieure|intérieure))?"
            r"(?:\s+\(?R\s?L\s?[eig]?\)?)?)(?:\s+(?:sera|devra\s+être|doit\s+être|est))?"
            rf"{_GLASS_CMP}{_GLASS_FIGURE}",
            _I,
        ),
        0.7,
    ),
    Rule(  # the glass's light transmission by its bare symbol, beside the glass's other
        # figures: "Vitrage : Ug = 1,0 ; TL ≥ 60 %". Beside the window's Uw and Sw, it is
        # the window's.
        F.GLAZING_TYPE,
        re.compile(rf"\bT\s?L\b{_GLASS_CMP}{_GLASS_FIGURE}"),
        0.6,
        before_requires=re.compile(
            r"\b(?:vitrages?|verres?|glaces?|Ug|Sg)\b|(?<![\w,.])g\s*[:=<>≤≥]", _I
        ),
        before_excludes=re.compile(r"\b(?:Uw|Ud|Ucw|S\s?w|TL\s?w)\b", _I),
    ),
    Rule(  # a film that decorates or hides the glass: "vitrophanie dégradée"; the marking
        # for the partially sighted is accessibility (MARKING)
        F.GLAZING_TYPE,
        re.compile(r"\bvitrophanies?\b", _I),
        0.6,
        excludes=MARKING,
        heading_excludes=MARKING,
    ),
]
