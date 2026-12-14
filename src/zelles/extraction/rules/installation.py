"""Installation: fitting, pre-frames, sealing, trims and fixings."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    F,
    Rule,
)

# Sash-to-frame weatherstrips are part of the window, not of its installation.
_WEATHERSTRIP = re.compile(r"\bouvrants?\b|\bvantaux\b|brosses?|de\s+frappe|co-?extrud|clips", _I)
# Work another lot does is none of the joinery's: "… sera à la charge du lot plâtrerie",
# "réalisés par le lot gros œuvre"; the joinery's own lot is still this one.
_OTHER_LOT = (
    r"(?:à\s+(?:la\s+)?charge\s+d[ue]s?|réalisée?s?\s+par\s+les?"
    r"|fournie?s?\s+(?:et\s+posée?s?\s+)?par\s+les?|incomb(?:e|ent)\s+aux?|relèvent?\s+d[ue]s?)"
    r"\s+lots?\b(?![^.;,\n]{0,25}?(?:menuiser|serrurer|métallerie|occultation|fermeture|vitrerie))"
)
# Price scope, options, bans and other lots' work say what is paid, forbidden or done by
# others, not how to install.
_NO_INSTALL_SPEC = re.compile(
    r"compris\s+dans\s+(?:le|les)\s+prix|inclus\s+dans\s+(?:le|les)\s+prix|prix\s+unitaires?|"
    r"\bnécessaires?\b|le\s+cas\s+échéant|interdite?s?|proscrite?s?|"
    r"(?:ne|n['’])\s*(?:sera|seront|est|sont)\s+pas\s+(?:admise?s?|autorisée?s?)|"
    rf"{_OTHER_LOT}",
    _I,
)
# What a seal is made of or how it is laid: "calfeutrement périphérique" or "joints
# d'étanchéité" alone name what every frame has; "… par mousse imprégnée" says which.
_SEALANT = (
    r"mousses?|mastics?|silicones?|élastomères?|acryliques?|polyuréthann?es?|\bPU\b|butyles?|"
    r"EPDM|néoprènes?|compribandes?|\bbandes?|membranes?|fonds?\s+de\s+joints?|SNJF|"
    r"catégorie|pré-?comprimée?s?|imprégnée?s?|polymères?|hybrides?|injection|laine|"
    r"plastiques?|préformés?|étoupe|résine"
)
# Where a seal of the leaf or the glass sits, and what it is made of: "joint central en
# EPDM", "joints de frappe à brosse".
_SEAL_PLACE = (
    r"de\s+(?:frappe|battement|vitrage)|centra(?:l|ux)|périphériques?|tubulaires?|"
    r"d['’]étanchéité|à\s+lèvres?|intérieurs?|extérieurs?"
)
_SEAL_STUFF = r"EPDM|néoprènes?|TPE|thermoplastiques?|caoutchouc|brosses?|intumescents?"
# What a fixing is made of or how it holds: "pattes de fixation" or "fixations
# mécaniques" alone are every frame's; "… en acier galvanisé", "… par chevilles" say which.
_FIXING = (
    r"inox|acier|galva\w*|alumin\w*|zingu\w*|\bvis\b|chevilles?|goujons?|scellements?|"
    r"chimiques?|tous\s+les|entraxe|espac\w+|\d+\s*(?:cm|mm|m)\b|réglables?|coudées?|"
    r"équerres?|consoles?|déport\w*|tire-?fonds?"
)


RULES: list[Rule] = [
    Rule(
        F.INSTALLATION,
        re.compile(
            # "posées en applique", "la pose se fera en applique", "mise en place en tunnel";
            # not on into the next sentence where a PDF dropped its point ("… intérieur Les")
            r"\b(?:pos(?:e|ée?s?)|mise\s+en\s+place)"
            r"(?:\s+(?:se\s+fera|sera\s+(?:réalisée|faite)|est\s+prévue))?"
            r"\s+en\s+(?:applique|tunnel|rénovation)(?:(?!\s(?-i:[A-ZÀ-Ý][a-zà-ÿ]))[^.;,\n]){0,40}|\bdépose\s+(?:des?\s+)?(?:menuiseries|châssis|fenêtres|ouvrages)\s+existant(?:e?s)?\b|\bdépose\s+(?:du\s+ou\s+des|des?|du)\s+(?:vantaux|ouvrants?|dormants?)\b|\b(?:menuiseries?|fenêtres?|châssis)\s+(?:PVC\s+|aluminium\s+|bois\s+)?de\s+rénovation\b|\bdépose\s+totale\b[^.;,\n]{0,40}|\bsur\s+dormant\s+existant\b",
            _I,
        ),
        0.75,
        # a standard's title in a reference list: "DTU 37.2 : … en rénovation sur dormant existant"
        excludes=re.compile(r"\bD\.?\s?T\.?\s?U\.?\s*(?:N°\s*)?\d+(?:\.\d+)?\s*[:/–]", _I),
        # how a part is fixed to the leaf: "verrou à levier, pose en applique sur l'ouvrant",
        # "équipements de porte décrits ci-après, pose en applique"
        before_excludes=re.compile(
            rf"(?:{_HARDWARE_SUBJECT.pattern}|verrous?|fermes-?\s?portes?|équipements?)[^.;:\n]*$",
            _I,
        ),
    ),
    Rule(  # removal of the old joinery: "La dépose des portes, fenêtres ou volets existants"
        F.INSTALLATION,
        re.compile(
            r"\bdépose\s+(?:des?|du)\s+(?:portes?|fenêtres?|volets?|menuiseries|châssis)\b", _I
        ),
        0.65,
        requires=re.compile(r"existant", _I),
    ),
    Rule(  # rebate fixing of the frame; glass set in a rebate is glazing, not installation
        F.INSTALLATION,
        re.compile(r"\bpos(?:e|ée?s?)\s+en\s+feuillures?[^.;,\n]{0,40}", _I),
        0.7,
        excludes=re.compile(rf"{_GLASS_SUBJECT.pattern}|\bprofilés?\b", _I),
    ),
    Rule(  # short, typed installation details; no free-text caulking sentences
        F.INSTALLATION,
        re.compile(
            r"\bpos(?:e|ée?s?)\s+sur\s+(?:équerres?|cornières?|rejingots?|précadres?|chevêtres?)\b[^.;,\n]{0,60}|\btapées?(?:\s+(?:d'isolation|intégrées|rapportées|de\s+doublage|de\s+rattrapage))?\b[^.;,\n]{0,40}|\bcompriband\b|\bappui\s+déporté\b|\bILLMOD(?:\s+(?-i:[A-Z0-9][A-Z0-9]+))?\b",
            _I,
        ),
        0.65,
    ),
    Rule(  # sealing between frame and structure: "joint élastomère sur fond de joint"
        F.INSTALLATION,
        re.compile(
            r"\b(?:(?:calfeutrements?\s+(?:par|en|entre|au\s+moyen\s+d|à\s+l['’](?:aide|air)\s*d?|"
            r"périphériques?)|cordons?\s+d['’]étanchéité"
            r"|(?<![-\w])joints?\s+(?:de\s+calfeutrement|souples?|d['’]étanchéité))"
            rf"(?=[^.;,\n]{{0,120}}?(?:{_SEALANT}))"
            r"|cordons?\s+de\s+mastic"
            # the sealant's kind, said as such or as what it is made of: "mastic de type
            # élastomère", "mastic à base de résine acrylique"
            r"|(?<![-\w])(?:joints?|mastics?)\s+(?:(?:de\s+)?type\s+|à\s+base\s+(?:de\s+)?"
            r"(?:résines?\s+)?)?(?:élastomères?|silicones?|acryliques?|polyuréthann?es?|plastiques?|"
            r"butyles?|préformés?|(?:MS\s?)?polymères?|hybrides?|autovulcanisants?)"
            r"|(?<![-\w])mastics?\s+(?:de\s+calfeutrement|souples?|d['’]étanchéité|coupe-?\s?feu)"
            # how it is laid: "cordon souple à la pompe", "ruban adhésif"
            r"|(?<![-\w])(?:joints?|cordons?)\s+(?:(?:souples?|extrudés?|élastiques?)\s+)?à\s+la\s+pompe"
            r"|\brubans?\s+(?:adhésifs?|butyles?|d['’]étanchéité|expansifs?))"
            # "Joints d'étanchéité : Les matériaux …" leads in to a sentence
            r"(?!\s*:\s*(?-i:[A-ZÀ-ÖØ-Þ]))[^.;,\n]{0,120}",
            _I,
        ),
        0.6,
        # what it seals: the frame against the structure, or the joinery's own joints
        requires=re.compile(
            r"calfeutr|dormants?|maçonnerie|gros[\s-]+œuvre|\bbaies?\b|\bappuis?\b|tableaux?|"
            r"linteaux?|support|périph|menuiser|ch[âa]ssis|fen[êe]tres?|doublages?|isolants?",
            _I,
        ),
        excludes=re.compile(
            rf"{_GLASS_SUBJECT.pattern}|parcloses?|{_WEATHERSTRIP.pattern}|{_NO_INSTALL_SPEC.pattern}",
            _I,
        ),
    ),
    Rule(  # expanding tape, impregnated foam, air-tightness membrane
        F.INSTALLATION,
        re.compile(
            r"\b(?:mousses?\s+(?:de\s+)?(?:imprégnées?|expansives?|polyuréthann?es?|PU)\b"
            r"|bandes?\s+(?:expansives?|pré-?comprimées?|d['’]étanchéité|de\s+calfeutrement|butyles?)"
            r"|joints?\s+(?:mousses?\s+)?(?:expansifs?|pré-?comprimée?s?|imprégnée?s?)"
            r"|joints?\s+mousses?\b|compribandes?"
            r"|membranes?\s+(?:d['’]étanchéité|pare-?vapeur|pare-?pluie|EPDM))[^.;,\n]{0,80}",
            _I,
        ),
        0.6,
        excludes=re.compile(
            rf"{_GLASS_SUBJECT.pattern}|toitures?|terrasses?|{_WEATHERSTRIP.pattern}|"
            rf"{_NO_INSTALL_SPEC.pattern}",
            _I,
        ),
    ),
    Rule(  # sill flashings and sills fitted with the frame
        F.INSTALLATION,
        re.compile(
            r"\b(?:bavettes?|tablettes?\s+d['’]appui|tablettes?\s+(?:en\s+)?(?:tôle|alu\w*|PVC)"
            r"|appuis?\s+(?:en\s+)?(?:rapportés?|alu\w*|tôle|métalliques?)|couvre-?joints?)"
            r"[^.;,\n]{3,80}",
            _I,
        ),
        0.6,
        excludes=re.compile(rf"{_SHUTTER_SUBJECT.pattern}|{_NO_INSTALL_SPEC.pattern}", _I),
    ),
    Rule(  # where the frame sits: "posées dans les feuillures existantes", "au nu intérieur"
        F.INSTALLATION,
        re.compile(
            r"\bpos(?:e|ée?s?)\s+(?:dans\s+(?:les?\s+|la\s+)?feuillures?\s+existantes?|en\s+ITE\b"
            r"|adaptée?s?\s+à\s+l['’](?:ITE|isolation)[^.;,\n]{0,30})"
            r"|\bau\s+nu\s+(?:intérieur|extérieur)\s+(?:du|de\s+la|des)\s+[^.;,\n]{3,30}"
            r"|\bpos(?:e|ée?s?)\b[^.;,\n]{0,30}?\b(?:ITE|isolation\s+(?:thermique\s+)?"
            r"(?:par|à)\s+l['’]extérieur)\b[^.;,\n]{0,40}",
            _I,
        ),
        0.6,
    ),
    Rule(  # fixings and pre-frames
        F.INSTALLATION,
        re.compile(
            r"\b(?:patt?es?\s+(?:à\s+scellement|de\s+scellement|en\s+acier|galvanisées?)"
            r"|fixations?\s+(?:par\s+(?:vis|chevilles?|scellement|clous|pointes)|chimiques?)"
            r"|(?:patt?es?\s+de\s+fixation|fixations?\s+(?:par\s+patt?es?|mécaniques?))"
            rf"(?=[^.;,\n]{{0,60}}?(?:{_FIXING})))[^.;,\n]{{0,60}}|\bpré-?cadres?\b[^.;,\n]{{3,60}}",
            _I,
        ),
        0.6,
        excludes=re.compile(
            rf"{_GLASS_SUBJECT.pattern}|{_HARDWARE_SUBJECT.pattern}|charpente|crochets?|"
            rf"{_NO_INSTALL_SPEC.pattern}",
            _I,
        ),
    ),
    Rule(  # full replacement: "dépose de toutes les menuiseries existantes"
        F.INSTALLATION,
        re.compile(
            r"\bdépose\s+de\s+(?:toutes\s+)?(?:les\s+)?(?:menuiseries|fenêtres|châssis|portes)"
            r"[^.;,\n]{0,15}existant\w*|\bremplacement\s+(?:complet|total|intégral)\b[^.;,\n]{0,40}"
            # "dépose et évacuation des murs-rideaux existants"
            r"|\bdépose\s+et\s+(?:évacuation|enlèvement)\s+(?:de\s+(?:toutes?\s+)?(?:les\s+)?|des?\s+"
            r"|du\s+)(?:menuiseries|châssis|fenêtres|portes|murs?[- ]rideaux?|ouvrages)\b"
            r"[^.;,\n]{0,25}?existant\w*",
            _I,
        ),
        0.6,
    ),
    Rule(  # the sealant's bead and its class, said under a sealing or fitting heading
        F.INSTALLATION,
        re.compile(
            r"\bcordons?\s+de\s+mastic[^.;\n]{0,100}"
            # what follows the class ends after its last whole part: "…, de teinte grise"
            r"|\bmastics?\b[^.;,\n]{0,40}?\b(?:1(?:è|e)re|première)\s+catégorie\b"
            r"(?:[^.;\n]{0,40}(?=\s*(?:[,;\n]|\.(?!\d)|\Z))|[^.;\n]{0,40})"
            r"|\bmastics?\s+(?:[^\s.;,]+\s+){0,2}?(?:labellisés?|label)\s+SNJF\b[^.;,\n]{0,40}",
            _I,
        ),
        0.6,
        context_requires=re.compile(
            r"calfeutr|dormants?|maçonnerie|gros[\s-]+œuvre|mise\s+en\s+(?:œ|oe)uvre|\bpose\b|"
            r"tableaux?|\bappuis?\b|périph|étanchéité",
            _I,
        ),
        excludes=re.compile(
            rf"{_GLASS_SUBJECT.pattern}|parcloses?|{_WEATHERSTRIP.pattern}|{_NO_INSTALL_SPEC.pattern}",
            _I,
        ),
    ),
    Rule(  # the air-tightness membrane fitted with the frame, whatever words lead to it
        F.INSTALLATION,
        re.compile(r"\bmembranes?\b[^.;\n]{0,60}?\bétanchéité\s+à\s+l['’]air\b", _I),
        0.6,
        requires=re.compile(
            r"menuiser|ch[âa]ssis|fenêtres?|portes?|dormants?|\bbaies?\b|\bpos(?:e|ée?s?)\b|calfeutr",
            _I,
        ),
        excludes=re.compile(
            rf"{_GLASS_SUBJECT.pattern}|toitures?|terrasses?|{_NO_INSTALL_SPEC.pattern}", _I
        ),
    ),
    Rule(  # the fitting said after its subject: "la mise en place, sur appui …, se fera en applique"
        F.INSTALLATION,
        re.compile(
            r"\b(?:se\s+fera|sera\s+(?:réalisée|faite|exécutée))\s+en\s+(?:applique|tunnel|rénovation)"
            r"(?:(?!\s(?-i:[A-ZÀ-Ý][a-zà-ÿ]))[^.;,\n]){0,40}",
            _I,
        ),
        0.7,
        before_requires=re.compile(
            r"\b(?:pose|mise\s+en\s+(?:place|œuvre|oeuvre))\b[^.;:\n]*$", _I
        ),
        # right after its subject, the rule above reads it; a part fixed to the leaf is none
        before_excludes=re.compile(
            r"\b(?:pos(?:e|ée?s?)|mise\s+en\s+place)\s+$"
            rf"|(?:{_HARDWARE_SUBJECT.pattern}|verrous?|fermes-?\s?portes?|équipements?)[^.;:\n]*$",
            _I,
        ),
    ),
    Rule(  # fitting into the external insulation, and frames set on the slab before its
        # floor: "pose en ITE", "montage dans l'isolant", "posées avant chape"
        F.INSTALLATION,
        re.compile(
            r"\b(?:pos(?:e|ée?s?)|mise\s+en\s+place|montage)\s+(?:extérieure?\s+)?(?:intégrée?s?\s+)?"
            r"(?:en\s+ITE\b|(?:à|dans)\s+(?:l['’]\s*)?(?:isolation\s+(?:thermique\s+)?"
            r"(?:par\s+l['’]\s*)?extérieure?|isolant\b|ITE\b))"
            r"|\bpos(?:e|ée?s?)\s+(?:directement\s+)?(?:sur\s+(?:la\s+)?dalle(?:\s+brute)?\s+)?"
            r"(?:avant|après)\s+(?:la\s+|le\s+)?(?:chape|ragréage|carrelage|revêtement\s+de\s+sol)"
            r"(?:\s+ou\s+(?:chape|ragréage|carrelage))?\b",
            _I,
        ),
        0.65,
        excludes=_NO_INSTALL_SPEC,
    ),
    Rule(  # a leaf's or a glass's seal named with what it is made of: "joints de frappe en
        # EPDM", "joint à brosse", "joints intumescents"
        F.INSTALLATION,
        re.compile(
            r"(?:\b(?:doubles?|triples?)\s+(?:barrières?|rangées?)\s+de\s+)?(?<![-\w])joints?"
            rf"(?:\s+(?:{_SEAL_PLACE}))?\s*,?\s+(?:en\s+|à\s+)?(?:{_SEAL_STUFF})\b[^.;,\n]{{0,40}}"
            r"|(?<![-\w])joints?\s+de\s+(?:frappe|battement)\b[^.;,\n]{0,40}",
            _I,
        ),
        0.6,
        requires=re.compile(
            r"menuiser|ch[âa]ssis|fen[êe]tres?|portes?|ouvrants?|dormants?|vantaux|vantail|"
            r"vitrages?|profil[ée]s?|\bbaies?\b",
            _I,
        ),
        excludes=re.compile(
            rf"dilatation|carrelages?|toitures?|terrasses?|bardages?|{_NO_INSTALL_SPEC.pattern}", _I
        ),
    ),
    Rule(  # brackets and anchors named with what they are made of or how they hold:
        # "équerres en acier galvanisé", "pattes métalliques réglables", "scellement chimique"
        F.INSTALLATION,
        re.compile(
            r"\b(?:(?:équerres?|consoles?)(?:\s+(?:et|ou)\s+(?:équerres?|consoles?))?"
            r"(?:\s+de\s+fixation)?\s+(?:en\s+acier|galva\w*|réglables?|inox\w*)"
            r"|patt?es?\s+(?:métalliques?\s+)?(?:réglables?|métalliques?|à\s+scellements)"
            r"|scellements?\s+(?:galva\w*|chimiques?|au\s+mortier)"
            r"|fixations?\s+parasismiques?)[^.;,\n]{0,60}",
            _I,
        ),
        0.6,
        # a frame's corner cleats hold its profiles, not the frame to the wall
        excludes=re.compile(
            rf"{_GLASS_SUBJECT.pattern}|{_HARDWARE_SUBJECT.pattern}|charpente|crochets?|"
            rf"assembl\w*|sertie?s?\b|sertissage|onglets?|{_NO_INSTALL_SPEC.pattern}",
            _I,
        ),
    ),
]
