"""Hardware parts, and the accessibility of what a user operates."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    _TYPE_X,
    MARKING,
    F,
    Rule,
)

# One character of a hardware part's description. The description keeps the part's
# material, model and maker ("paumelles en acier bichromaté laqué", "… de chez Dorma") and
# ends where a second part or another clause starts ("… avec poignée", "… et permettant",
# "… ou équivalent", "… suivant tableau"). A component of the part itself ("… avec bras
# à compas", "… avec son coffre de serrure") or another material ("en inox ou laiton")
# goes on. A note in brackets is read whole; a closing bracket alone ends the part.
_COMPONENT = (
    r"(?:(?:une?|son|sa|ses|leurs?)\s+)?(?:bras|barres?|coffres?\s+de\s+serrure|"
    r"renvois?\s+d['’]angles?|arrêts?|blocages?|verrouillages?|bagues?|rosaces?|capots?|"
    r"amortisseurs?|temporisations?|retardateurs?|réglages?|fonctions?|fermetures?|"
    r"dispositifs?|axes?|cl[ée]f?s?)"
)
_OTHER_MATERIAL = (
    r"(?:en\s+)?(?:acier|alu(?:minium)?|inox(?:ydable)?|laiton|zamak|bronze|fonte|polyamide)"
)
# "haut et bas", "en partie haute et basse": both ends of one part, not a second part.
_BOTH_ENDS = r"\s+(?:en\s+)?bas(?:se)?s?\b"
# What is done to a part or its finish, said after it: "réglables", "renforcées",
# "anti-dégondage", "laquées".
_QUALIFIER = (
    r"anti-?\s?(?!panique)\w+|renforcée?s?|réglables?|invisibles?|encastrée?s?|laquée?s?|"
    r"anodisée?s?|chromée?s?|satinée?s?|brossée?s?|zinguée?s?|bichromatée?s?|modulaires?"
)
# A comma that goes on describing the same part: what is done to it, its finish, size,
# force, model or maker ("… en acier, renforcées anti-arrachement", "… à bras compas,
# finition inox", "…, entraxe 150 mm", "…, modèle au choix de …"). A comma before another
# part, a place or a clause ends it.
_SAME_PART = (
    r",[ \t]*(?=(?:"
    rf"{_QUALIFIER}|{_OTHER_MATERIAL}|finition|modèle|marque|réf(?:érence)?|"
    r"de\s+(?:type|marque|chez)|de\s+force\s+\d|type|à\s+(?:bras|fixations?)|entraxe|"
    r"longueur|gamme|\d+\s+points?)\b)"
)
# "2 ou 3 points", "à bras compas ou à glissière", "fixe ou variable", "mural ou au sol":
# the same part, told in two ways.
_SAME_ALTERNATIVE = (
    rf"\s+(?:{_OTHER_MATERIAL}|\d|à|variable|laquée?s?|anodisée?s?|chromée?s?|au\s+sol|"
    r"mura(?:l|ux)|A2P)\b"
)
# Parts whose product a tender names: the key keeps the part with it.
_NAMED_PART = (
    r"serrures?|crémones?|fermes?-?\s?portes?|poignées?|béquilles?|cylindres?|paumelles?|gâches?|"
    r"barres?\s+anti-?\s?paniques?|ventouses?|charnières?|butoirs?"
)
# "et" before a word that qualifies the part goes on ("réglables et renforcées"), not
# before a second device ("anti-fausse manœuvre et anti-pince-doigts" are two). A part
# named with a capital starts the next part of a list whose lines ran together
# ("… sur passe générale Béquille double …"); a note in brackets is read whole, commas
# and all ("(3 points, type X ou équivalent)"), unless it says who supplies the part or
# where it is described.
_HW = (
    rf"(?:(?!\s+(?:avec(?!\s+{_COMPONENT}\b)|ou(?!{_SAME_ALTERNATIVE})"
    rf"|et(?!{_BOTH_ENDS}|\s+(?!anti)(?:{_QUALIFIER})\b)|pour|suivant|selon|compris|comprenant)\b"
    rf"|\s+(?=(?-i:[A-ZÀ-Ý]))(?:{_NAMED_PART})\b)"
    rf"(?:[^.;,\n()]|(?<=\d)[.,](?=\d)|\((?![^)]*(?:chapitre|charge|\bnom\b|fourni|posée?|voir))[^.;\n()]{{0,40}}\)|{_SAME_PART}))"
)
# A part named as missing is no requirement: "vantail non muni de poignée", "sans serrure",
# "pas de poignée côté extérieur", "aucune serrure".
_ABSENT = re.compile(
    r"(?:\bnon\s+munie?s?|\bdépourvue?s?|\bdémunie?s?|\bpas)\s+(?:de|d['’])\s*"
    r"(?:une?\s+|la\s+|les\s+)?$"
    r"|\b(?:sans|aucune?s?|ni)\s+(?:une?\s+|la\s+|les\s+)?$",
    _I,
)
# Nor is a part named to place something else: "à l'aplomb de la poignée", "au droit des
# paumelles", "au niveau de la serrure".
_PLACE = (
    r"\b(?:à\s+l['’]\s*aplomb|au\s+droit|au\s+niveau|à\s+(?:la\s+)?hauteur|au-?\s?dessus|"
    r"au-?\s?dessous|en\s+(?:dessous|dessus|face)|à\s+proximité|près)\s+"
    r"(?:de\s+(?:la\s+|l['’]\s*|ces?\s+|cette\s+|chaque\s+)?|du\s+|des\s+|d['’]\s*)$"
)
_NOT_SUPPLIED = re.compile(rf"{_ABSENT.pattern}|{_PLACE}", _I)
# A part name that starts a word, also as a list item ("-serrure"), but not the end of a
# compound ("demi-cylindre").
_START = r"(?<!\w)(?<!\w-)"

# One character of an automatic door part's description: a "+" starts the next part
# ("2 radars + sélecteur mural").
_AUTO_HW = rf"(?:(?!\s*\+){_HW})"
# The article of a shutter, a blind or a smoke vent: the motor and sensors it describes
# are its own, even in a sentence that does not name it ("Ce moteur devra …").
_FITTED_ARTICLE = re.compile(
    r"\b(?:volets?|stores?|BSO|brises?[- ]soleils?|persiennes?|occultations?|bannes?|"
    r"désenfumage|exutoires?)\b[^>]*$",
    _I,
)

# Parts named in a fitting list by more than their one word, each with what tells it apart.
_PARTS = "|".join(
    [
        r"demi-cylindres?",
        r"barres?\s+(?:anti-?\s?paniques?|de\s+tirage)",
        r"bâtons?\s+de\s+(?:maréchal|tirage)",
        r"doubles?\s+béquill(?:es?|ages?)",
        r"(?:ferrage\s+(?:par\s+)?|paumelles\s+ou\s+)fiches",
        r"fiches\s+(?:bichromat\w+|réglables|laquées)",
        r"gâches?\s+de\s+sécurité",
        r"fermes?[- ]portes?",
        r"bandeaux?\s+ventouses?",
        r"anti-?\s?paniques?",
        r"contacteurs?\s+d'ouverture",
        r"contacteurs?\s+à\s+cl[ée]f?s?",
        r"compas(?:\s+(?:limiteurs?|de\s+sécurité))?",
        r"limit(?:at)?eurs?\s+d['’]ouverture",
        r"limitateurs?\s+de\s+débattement",
        r"sélecteurs?\s+de\s+(?:vantail|vantaux|fermeture)",
        r"supports?\s+d'angle",
        r"ailes?\s+de\s+préhension",
        r"arrêts?\s+de\s+portes?",
        # parts named by their function: an arm, a knob, a guard, a lock-out, a count of points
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
        r"doubles?\s+vérins?",
        r"motorisations?\s+à\s+cha[îi]nes?",
        r"(?:parties\s+)?ouvrantes?\s+motorisées?",
        # a door's buttons and bolts; what holds it open
        r"boutons?\s+(?:de|à)\s+condamnation",
        r"(?:systèmes?\s+(?:à\s+)?)?pênes?\s+dormants?",
        r"(?:systèmes?|dispositifs?)\s+de\s+maintien\s+(?:en\s+position\s+)?(?:de\s+la\s+porte\s+)?ouverte?s?",
    ]
)

# Parts named by one word. Named alone, in passing, they are no requirement ("le plan de
# clés des serrures", "les verrous et pièces de rechange", "fourniture des ferrures"): the
# words that describe the part make it one, as does a count or the system it belongs to.
_WORD_PARTS = "|".join(
    [
        r"serrures?",
        r"cylindres?",
        r"béquill(?:es?|ages?)",
        r"gâches?",
        r"butées?",
        r"butoirs?",
        r"verrous?",
        r"ventouses?",
        r"charnières?",
        r"rosettes?",
        r"loqueteaux?",
        r"entreb[âa]illeurs?",
        r"vérins?",
        r"tringlerie",
        r"houssette",
        r"ferrures?",  # fittings in general
    ]
)
# What follows such a part names it in passing when it tells what is done with it rather
# than what it is: "les cylindres devant équiper les locaux", "chaque cylindre qui sera
# remis …", "les ventouses mises en œuvre par l'électricien".
_DESCRIBED = (
    r"(?![ \t]*(?:[,.;:)\n]|$|(?:et|ou|avec|pour|suivant|selon|compris|devant|devra|devront|"
    r"doit|doivent|qu['’]|qui|dont|mise?s?\s+en\s+(?:place|œuvre|oeuvre)|"
    r"prévue?s?\s+(?:au|à|aux|par|dans)|existante?s?|fournie?s?\s+par)\b))"
)
# Wiring or power brought to a part is another trade's work: "alimentation des ventouses",
# "raccordement électrique des gâches".
_WIRED = (
    r"\b(?:câbles?|câblages?|alimentations?|raccordements?|liaisons?)\s+(?:électriques?\s+)?"
    r"(?:vers|jusqu['’]\s*(?:aux?|à)|aux?|des|du|de\s+la|de\s+l['’])\s*"
    r"(?:les?\s+|la\s+|l['’]\s*)?$"
)
# A count or the system a part belongs to, said before it: "3 ventouses de 500 daN",
# "système de condamnation par clé". A count alone describes no part ("12 gâches").
_LEAD = r"(?:(?<![\d.,])(?:\d{1,2}|deux|trois|quatre)\s+|systèmes?\s+(?:de\s+|d['’]\s*)?)"


# The rest of a sentence, or of a clause: a point or comma between two digits is a
# decimal one ("à 1.10 ml du sol", "ressaut de 2,5 cm"), not the end of the value.
_RUN = r"(?:[^.;\n]|(?<=\d)\.(?=\d))"
_CLAUSE = r"(?:[^.;,\n]|(?<=\d)[.,](?=\d))"
# What a height protects from or bears on, not what a user reaches: a guard rail, a
# handrail, a sill; a part's length or width is no height, and a sign is not the joinery.
_GUARD = (
    r"garde-?\s?corps|\bprotections?\b|\ballèges?\b|\bchutes?\b|barres?\s+d['’]appui"
    r"|mains?\s+courantes?|\blongueurs?\b|\blargeurs?\b|\bentraxes?\b"
    r"|signalétiques?|\blettrages?\b|\benseignes?\b"
)
# The words that say a part is there for people with reduced mobility.
_ACCESS_WORD = r"accessib|handicap|mobilit|personnes?\s|PMR"
# A height a user reaches, from a low pull handle's 0,40 m to a door marking's 1,60 m, and
# the floor it is measured from.
_REACH = r"\b(?:0[.,][4-9]\d|1[.,][0-6]\d)\s*ml?\b"
_FROM_FLOOR = r"(?:\s+(?:du|au-dessus\s+du|par\s+rapport\s+au)\s+sol(?:\s+fini)?\b)?"


RULES: list[Rule] = [
    Rule(
        F.HARDWARE,
        re.compile(
            rf"{_START}(?:crémone(?:-serrure)?{_HW}{{0,60}}|(?:(?:\d|deux|trois|quatre)\s+(?:(?:à|ou)\s+(?:\d|deux|trois|quatre)\s+)?)?paumelles?{_HW}{{0,50}}|fermes?-?\s?portes?{_HW}{{0,60}}|poignées?{_HW}{{0,50}}|renvois?\s+d'angle{_HW}{{0,30}}|barres?\s+de\s+man(?:œ|oe)uvre{_HW}{{0,30}}|(?:système\s+|quincaillerie\s+)?(?:Winkhaus|Roto|Siegenia|Ferco|Maco|Sobinco|Hoppe|Assa\s+Abloy|Dormakaba|Dorma|Vachette|GEZE|Bricard)\b{_HW}{{0,30}})",
            _I,
        ),
        0.6,
        before_excludes=_NOT_SUPPLIED,
    ),
    Rule(  # further hardware named in a fitting list
        F.HARDWARE,
        re.compile(
            rf"{_START}(?:{_LEAD})?(?:(?:{_PARTS})\b|(?:{_WORD_PARTS})\b{_DESCRIBED}){_HW}{{0,60}}",
            _I,
        ),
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
        before_excludes=re.compile(rf"{_NOT_SUPPLIED.pattern}|{_WIRED}", _I),
    ),
    Rule(  # a part's product, named with the part: "serrure à larder type X ou équivalent"
        F.HARDWARE,
        re.compile(rf"(?:{_START}(?:{_NAMED_PART})\b[^.;,\n]{{0,30}}?\s+)?{_TYPE_X}", _I),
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
            # "PMR" opens a value only when a figure follows it: "PMR, passage utile 0,90 m"
            rf"\bPMR\b(?={_RUN}{{0,60}}?\d\s*(?:cm|mm|m|N)\b){_RUN}{{0,60}}"
            # a threshold's words end where a capitalised word starts the next line's item
            # ("seuil plat de 2 cm Ferme-porte à bras"), unless it says what the threshold
            # is for ("… la réglementation Accessibilité")
            r"|\b(?:profilés?\s+(?:de\s+)?)?seuil"
            rf"(?:(?!\s(?!{_ACCESS_WORD})(?-i:[A-ZÀ-Ý][a-zà-ÿ])){_CLAUSE}){{0,60}}"
            rf"|\beffort de man(?:œ|oe)uvre{_CLAUSE}{{0,40}}"
            r"|\b(?:hauteur|poignées?|organes?\s+de\s+man(?:œ|oe)uvre|commandes?|man(?:œ|oe)uvres?)\b"
            # a guard rail's or a sill's height keeps no one from reaching a handle
            rf"(?:(?!{_GUARD})[^.;\n]){{0,50}}?"
            rf"{_REACH}(?:\s*(?:et|à|-)\s*{_REACH})?{_FROM_FLOOR}"
            r"(?!\s*(?:de\s+)?(?:long|larg|d['’]\s*entraxe))",
            _I,
        ),
        0.65,
        excludes=re.compile(
            r"\b(?:NF\s+)?EN\s?\d{4,5}\b", _I
        ),  # a standard's title, not a requirement
        # a handrail's height, said before its figure, is no reach
        before_excludes=re.compile(r"mains?\s+courantes?[^.;\n]*$", _I),
    ),
    Rule(  # clear passage for wheelchair users: "ouverture ≥ 80 cm"
        F.ACCESSIBILITY,
        re.compile(
            r"\b(?:ouverture|passage(?:\s+(?:libre|utile|nominal))?|largeur)\s*"
            r"(?:de\s+|≥\s*|d'au\s+moins\s+|minimale?\s+de\s+)?\d{2,3}\s*cm\b",
            _I,
        ),
        0.65,
        context_requires=re.compile(r"accès|handicap|PMR|passage|seuil", _I),
    ),
    Rule(  # a door's closing force, and the marking of glazed doors for the partially sighted
        F.ACCESSIBILITY,
        re.compile(
            r"\b(?:efforts?|forces?)\s+(?:de\s+(?:fermeture|ouverture|poussée|tirage|manipulation)"
            r"|d['’]ouverture"
            r"|limitée?s?|maximale?s?)\b[^.;:\n]{0,30}?\b\d{1,3}\s*N\b"
            r"|\b(?:bandes?|bandeaux?)\s+(?:de\s+)?(?:visualisation|repérage|signalisation|vigilance)\b"
            rf"{_RUN}{{0,80}}|\b(?:bandes?|bandeaux?|éléments?)\s+(?:visuels?\s+)?contrastée?s?\b"
            rf"{_RUN}{{0,80}}|\b(?:marquages?|repérages?)\s+"
            r"(?:visuels?\s+)?des\s+(?:vitrages?|parois\s+vitrées|portes?\s+vitrées|surfaces?\s+vitrées)\b"
            rf"{_RUN}{{0,80}}",
            _I,
        ),
        0.6,
        excludes=re.compile(r"\b(?:NF\s+)?EN\s?\d{4,5}\b", _I),  # a standard's title
    ),
    Rule(  # an automatic door's own equipment, priced with the door: its operator, radars,
        # program selector, key switch, backup supply, manual release
        F.HARDWARE,
        re.compile(
            rf"{_START}(?:\d+\s+)?(?:opérateurs?|motorisations?|moteurs?|radars?|détecteurs?|"
            r"détections?|sélecteurs?|contacteurs?\s+à\s+clé|programmateurs?|horloges?|"
            r"consoles?\s+de\s+commande|batteries?\s+de\s+secours|alimentations?\s+(?:secourue|de\s+secours)|"
            r"verrouillages?\s+(?:électriques?|électromécaniques?|électromagnétiques?|motorisée?s?)|"
            r"dispositifs?\s+(?:à\s+)?énergie\s+mécanique\s+intrinsèque|déclencheurs?\s+manuels?|"
            r"boîtiers?\s+(?:BBG|bris\s+de\s+glace)|barrières?\s+immatérielles?|"
            rf"cellules?\s+photo-?électriques?)\b{_AUTO_HW}{{0,40}}"
            # what the detectors watch for: "détecteurs de mouvement et présence"
            r"(?:\s+et\s+(?:de\s+)?(?:présence|sécurités?\s+de\s+présence)\b)?",
            _I,
        ),
        0.6,
        # under an automatic door, never a shutter's or a smoke vent's motor
        context_requires=re.compile(
            r"\bautomati(?:que|ques|sme|smes|sée|sées)\b|\bsas\b|\bcarrousels?\b"
            r"|portes?\s+(?:[^\s.;,]+\s+){0,3}motorisée?s?",
            _I,
        ),
        excludes=re.compile(
            r"\bvolets?\b|\bstores?\b|\bBSO\b|brises?[- ]soleils?|\btabliers?\b|\bcoffres?\b|"
            r"persiennes?|\bbannes?\b|désenfumage|exutoires?|incendie|fumées?",
            _I,
        ),
        heading_excludes=_FITTED_ARTICLE,
        before_excludes=_NOT_SUPPLIED,
    ),
    Rule(  # a film on a glazed door, as its marking for the partially sighted
        F.ACCESSIBILITY,
        re.compile(rf"\bvitrophanies?\b{_RUN}{{0,80}}", _I),
        0.6,
        context_requires=MARKING,
    ),
]
