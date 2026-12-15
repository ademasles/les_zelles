"""What is fitted to the window: shutters, blinds and air inlets."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _BOX_DB,
    _FABRIC_MAKERS,
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    _TYPE_X,
    DB,
    F,
    Rule,
)

# A shutter named in the sentence or in the article's own headings (not a lot's title).
_SHUTTER_NEAR = re.compile(
    r"\bvolets?\b|\bstores?\b|brises?[- ]soleils?|\bBSO\b|persiennes?|protections?\s+solaires?|"
    r"occultations?|rideaux?\s+métalliques?|\bVR\b|\btabliers?\b",
    _I,
)
# A word of a fabric's range after its maker: "Velarix 86", "PERFORM 92".
_RANGE = r"(?:\s+(?-i:[A-Z0-9À-Ý])[^\s.;,:()]*)"
# The sizes of a priced line: "1200 x 1500", "2,40 m x 1,60 m".
_PAIR = r"\d+(?:[.,]\d+)?\s*(?:m\s*)?[xX×]\s*\d+"
# A verb that makes a shutter the subject of a statement rather than of its description
# ("les volets roulants sont à la charge du lot …", "… seront conformes à la norme"); what
# it is made of or how it works still describes it ("seront à lames aluminium",
# "seront motorisés").
_STATING = (
    r"(?:ne\s+|n['’]\s*)?(?:sont|seront|est|sera|devront|devra|doivent|doit|pourront|pourra|"
    r"peuvent|peut|pouvant|comprend|comprennent|comprendront|font|feront|auront|ont|restent|"
    r"resteront|relèvent|relève|incombent|incombe|répondront|répondent|bénéficieront|"
    r"respecteront|respectent|respecte|respectera|s['’]\s*entend(?:ent)?|justifi\w*)\b"
)
_DESCRIBING = (
    r"\s+(?:en\s+(?:alu\w*|PVC|acier|bois|lames?|tôle|composite)|à\s+(?:lames?|manœuvre|"
    r"commande|moteur|motorisation|enroulement|coffre|tablier|treuil|sangle|tringle|manivelle)|"
    r"de\s+(?:type|marque|chez|couleur|teinte)|du\s+type|motoris\w*|électriques?|manuel(?:le)?s?|"
    r"équipée?s?|munie?s?|réalisée?s?|fabriquée?s?|constituée?s?|composée?s?|pourvue?s?|"
    r"dotée?s?|commandée?s?|manœuvrée?s?|actionnée?s?|intégrée?s?|isolée?s?|monoblocs?|"
    r"laquée?s?|thermolaquée?s?)\b"
)
_STATEMENT = rf"(?:[,\s]+(?:et|ou|qui))?[,\s]+{_STATING}(?!{_DESCRIBING})"
# Words before that verb that describe the shutter: "les volets roulants électriques à
# lames aluminium seront conformes …" still names one.
_DESCRIBING_WORD = (
    r"(?:électriques?|motoris\w*|manuel(?:le)?s?|lames?|alu\w*|PVC|acier|bois|tôle|monoblocs?|"
    r"tunnels?|coffres?|isolée?s?|radio|filaires?|solaires?|sangles?|treuils?|manivelles?|"
    r"tringles?|intégrée?s?|extérieurs?|intérieurs?|rénovation|traditionnels?)\b"
)
# The subject of such a statement, up to six words before its verb that do not describe
# it ("les volets roulants des chambres seront conformes …"): no shutter spec.
_STATED = rf"(?:\s+(?!{_STATING})(?!{_DESCRIBING_WORD})[\w'’-]+){{0,6}}?{_STATEMENT}"
# Where a shutter's description ends: its sentence's verb, a statement about it, or a dash
# before another item ("stores vénitiens - Pose en applique").
_SHUTTER_END = rf"\s+(?:ne\s+)?(?:seront|sera|devront|devra|doivent|doit)\b|{_STATEMENT}|\s+[-–]\s"
# One character of a shutter's description, up to its maker or model ("stores vénitiens
# … de chez X modèle Y" gives the type, the maker and the model apart), or the sizes and
# total of a priced line.
_MAKER_STOP = (
    rf"(?:(?!\s+(?:de\s+chez|modèle|{_PAIR}|(?-i:Ens|Total))\b"
    rf"|{_SHUTTER_END})[^.;,\n])"
)
# A part named before the shutter it belongs to starts the value: "coulisses pour volets
# roulants en aluminium …", "tablier de volet roulant PVC …". A box's sentence is the
# box's, read by the parts rule: "caisson de volet roulant R = …" is no shutter's.
_PART_OF = r"(?:\b(?:coulisses?|tabliers?)\s+(?:pour|de|des|du)\s+(?:les\s+)?)?"
_NOT_IN_BOX = "".join(
    rf"(?<!{box} {of} )" for box in ("caisson", "caissons") for of in ("de", "du", "des")
)
# The model a blind's kind ends on: "stores vénitiens … de type Lamisol ALU".
_MODEL = r"\s+(?:de\s+)?type\s+(?-i:[A-Z][\w-]*(?:\s+[A-Z0-9][A-Z0-9-]+)*)"
# One character of a blind's description, up to its model if it names one.
_STORE = rf"(?:(?!{_MODEL}){_MAKER_STOP})"
# One character of a shutter part's description, up to the next part or clause.
_SH = (
    r"(?:(?!\s+(?:avec|et|ou|pour|permettant|située?s?|suivant|selon|compris)\b"
    rf"|{_SHUTTER_END})(?:[^.;,\n]|(?<=\d)[.,](?=\d)))"
)
# One character of a box's description: its insulation goes with it ("caisson étanche
# avec isolation …").
_SH_BOX = (
    r"(?:(?!\s+(?:avec(?!\s+(?:isolation|isolant|mousse))|et|ou|pour|permettant|située?s?|"
    rf"suivant|selon|compris)\b|{_SHUTTER_END})(?:[^.;,\n]|(?<=\d)[.,](?=\d)))"
)
# A size on a priced line: "2,40 x 1,60", "1200 mm", "4 m".
_SIZE = r"\d+(?:[.,]\d+)?\s*(?:[xX×]|(?:mm|cm|m)\b)"
# One character of a run of persiennes or hinged shutters, up to its sentence's verb.
_RUN = rf"(?:(?!{_SHUTTER_END})[^.;\n])"
# A shutter named in what a price covers, in its removal, its rating, the works around it
# or the lot it falls to is only mentioned: "le prix comprend la fourniture des volets
# roulants", "dépose et évacuation des stores", "classement au vent des volets",
# "raccordement électrique des volets".
_ONLY_NAMED = re.compile(
    r"(?:(?:\b(?:le|du|au|ce|les|des|aux)\s+prix\b|\bdépose|\bdémontage|\bclassement"
    r"|\braccordements?|\balimentations?|\bhabillages?)"
    r"[^.;:,\n]{0,50}|[àa]\s+la\s+charge\b[^.;\n]{0,60})$",
    _I,
)
# The inlets themselves, and what the lot does with them: supplied, fitted, slotted for.
_INLET = r"(?:grilles?\s+d['’]\s*)?entr[ée]es?\s+d['’]\s*air"
_INLET_SUBJECT = re.compile(rf"{_INLET}|grilles?\s+de\s+ventilation|bouches?\s+d['’]\s*air", _I)
_INLET_KIND = (
    r"(?:\s+(?:acoustiques?|(?:auto|hygro)\s*-?\s*r[ée]g(?:l|ul)(?:ables?|ée?s?)|type\s+[AB]\b|"
    r"insonoris[ée]e?s?))+"
)
_INLET_WORK = re.compile(
    r"\b(?:fourni\w*|pos(?:e|er|é|ée|és|ées)|réservations?|mortais\w*|percements?|découpes?|"
    r"mise\s+en\s+place|équipée?s?|intégrée?s?|munie?s?|incorporée?s?)\b",
    _I,
)

# What a box is finished with, said after its kind: "coffre tunnel thermolaqué".
_BOX_FINISH = (
    r"(?:\s+(?:thermo)?laqués?|\s+anodisés?|\s+isolés?|\s+extrudés?"
    r"|\s+en\s+(?:aluminium|alu|PVC|acier)\b)*"
)


RULES: list[Rule] = [
    Rule(
        F.SHUTTERS,
        re.compile(
            rf"{_PART_OF}{_NOT_IN_BOX}\bvolets?\s+roulants?\b(?!{_STATED})"
            rf"(?:(?![,\s]+(?:seront\s+munis|devr(?:a|ont)|choisis|ne|le\s+cas)\b|{_STATEMENT})[^.;\n]){{0,120}}"
            rf"|\bstores?\s+(?:intérieurs?|extérieurs?|occultants?|vénitiens?|bannes?|à\s+projection|à\s+descente\s+verticale|à\s+l'italienne|enrouleurs?|enroulables?|de\s+toiture|screens?){_STORE}{{0,80}}(?:{_MODEL})?"
            rf"|\bpersiennes?\b{_RUN}{{0,80}}|\bvolets?\s+battants?{_RUN}{{0,60}}"
            rf"|\bbrises?[- ]soleils?{_MAKER_STOP}{{0,40}}|\brideaux?\s+métalliques?{_MAKER_STOP}{{0,60}}",
            _I,
        ),
        0.65,
        excludes=re.compile(r"\b(?:Sw|Uw|Ug|TLw)\b", _I),  # a performance line, not a shutter spec
        before_excludes=_ONLY_NAMED,
        # a kind named alone ("stores intérieurs", "volets roulants") is named in passing:
        # what the tender asks of it follows its name
        min_words=3,
    ),
    Rule(  # box form and drive anywhere in a shutter sentence, even past the clause window
        F.SHUTTERS,
        re.compile(
            r"\b(?:monoblocs?|blocs?[- ]baies?|coffres?\s+(?:tunnels?|demi[- ]linteaux?)|"
            r"treuils?|sangles?|tringles?|motoris[ée]e?s?|filaires?)\b",
            _I,
        ),
        0.6,
        requires=_SHUTTER_SUBJECT,
        excludes=re.compile(r"facteur\s+solaire|\bSw\b|entr[ée]es?\s+d'air", _I),
        inside_once=True,  # "filaire" in "manœuvre électrique filaire"
    ),
    Rule(  # an item listed under a shutter article: "- tablier composé de lames …", "- motorisation …"
        # (not the end slat, a part of the apron the tender does not price apart)
        F.SHUTTERS,
        re.compile(
            r"(?<=\n)[-*•–]?\s*((?:la\s+|le\s+|les\s+)?(?:motorisation|moteurs?|tabliers?|"
            r"lames?(?!\s+finales?\b)|coulisses?|"
            r"commandes?|inverseurs?|verrouillages?|treuils?|sangles?|manivelles?|fins?\s+de\s+course|"
            r"capteurs?|anémomètres?|stations?\s+météo|automatismes?|télécommandes?)"
            # up to 80 characters, ended after the last whole part when there is one
            r"\b(?!\s*:)(?:[^;\n]{3,80}(?=\s*(?:[,;\n]|\.(?!\d)|\Z))|[^;\n]{3,80}))",
            _I,
        ),
        0.6,
        # under a shutter's heading, or a lead-in that names it inside a window's article
        lead_requires=re.compile(
            r"volets?|stores?|brise-?\s?soleil|BSO|persiennes?|protections?\s+solaires?|occultations?"
            r"|\bVR\b",
            _I,
        ),
        normalize=lambda m: m.group(1).strip(" ;:,"),
    ),
    Rule(  # decorative or fixed shutters, motors, anti-lift locks, named makers
        F.SHUTTERS,
        re.compile(
            r"\bvolets?\s+(?:(?:en\s+)?bois|décoratifs|fixes|pleins?|persiennés?|coulissants?|pliants?|repliables?)(?:\s+(?:fixes|décoratifs|extérieurs?))?\b|\bmoteurs?\s+tubulaires?\b|\bmoteurs?\s+(?:de\s+chez\s+)?(?-i:[A-Z]{4,})\b|\b(?:systèmes?\s+|dispositifs?\s+)?anti-?\s?(?:soul[èe]vement|relevage)\b|\b(?:Griesser|Somfy|Simu|Bubendorff|Profalux|Baumann\s+H[üu]ppe|Warema|Franciaflex|Soprofen|Zurfluh)\b",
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
    Rule(  # the inlets the lot supplies, fits or slots for, by kind: "pose des entrées d'air acoustiques"
        F.AIR_INLETS,
        re.compile(rf"\b(?:{_INLET}|grilles?\s+de\s+ventilation){_INLET_KIND}\b", _I),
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
    Rule(  # the drive: "manœuvre manuelle par treuil", "… par moteur avec commande radio"
        F.SHUTTERS,
        re.compile(
            r"\bman(?:œ|oe)uvres?\s+(?:manuelle|électrique|motorisée|radio|solaire|"
            r"par\s+(?:sangle|treuil|manivelle|moteur|télécommande))"
            r"(?:(?!\s+(?:pour|avec(?!\s+(?:commande|télécommande|inverseur|interrupteur)\b))\b)"
            r"[^.;,\n]){0,50}",
            _I,
        ),
        0.6,
    ),
    Rule(  # controls and sensors: "anémomètre", "commande centralisée", "inverseur à 3 boutons"
        F.SHUTTERS,
        re.compile(
            r"\b(?:anémomètres?|luxmètres?|stations?\s+météo\w*|centralisation|"
            r"inverseurs?(?:\s+(?:de\s+commande|à\s+\d\s+boutons?))?|"
            r"télécommandes?(?:\s+radio)?(?:\s+individuelles?)?|"
            r"commandes?\s+(?:centralisées?|individuelles?|individualisées?|groupées?|radio"
            r"|débrayables?)"
            r"(?:\s+individuelles?)?|bo[iî]tiers?\s+à\s+clé|"
            r"capteurs?\s+(?:de\s+vent|solaires?|vent[- ]soleil|d['’]ensoleillement))\b",
            _I,
        ),
        0.6,
        near_requires=_SHUTTER_NEAR,
    ),
    Rule(  # guides, motor, slats, box: "coulisses en aluminium …", "lames de 80 mm"
        F.SHUTTERS,
        re.compile(
            r"(?<!à\s)\bcoulisses?\s+(?:latérales\s+)?(?:(?:en\s+)?(?:alu\w*|acier|PVC|inox\w*)|"
            rf"(?:à|avec)\s+joints?|renforcées?|profilées?|(?:de\s+)?\d+\s*mm)\b{_SH}{{0,40}}"
            r"|\b(?:moteurs?|motorisations?)\s+(?:électriques?|tubulaires?|radio|filaires?|"
            rf"asynchrones?|silencieux|intégrée?s?|(?:de\s+)?(?:type|marque)\b){_SH}{{0,40}}"
            r"|\baxes?\s+d['’]enroulement\s+motoris\w*"
            rf"|\blames?\s+(?:de\s+\d+\s*mm|à\s+double\s+paroi|pleines?|orientables?|agrafées?|"
            r"rigides?|souples?|ajourées?|perforées?|isolées?|thermolaquées?|laquées?|"
            rf"(?:en\s+)?(?:alu\w*|acier|PVC|bois)\b){_SH}{{0,40}}"
            rf"|\bcaissons?\s+(?:de\s+volets?\s+roulants?\s+)?(?:R\s*=|isolés?|PVC|alu\w*|monoblocs?|"
            r"tunnels?|demi[- ]linteaux?|intégrés?|étanches?|démontables?|visitables?|"
            rf"en\s+(?:tôle|acier|alu\w*|PVC|bois)){_SH_BOX}{{0,80}}"
            rf"|\bbo[iî]tiers?\s+supérieurs?{_SH}{{0,30}}"
            r"|\b(?:gonds?|pentures?|espagnolettes?|lambrequins?)\b",
            _I,
        ),
        0.6,
        near_requires=_SHUTTER_NEAR,
        excludes=re.compile(r"\bengins?\b", _I),
    ),
    Rule(  # the slats' width: "lames … largeur 70 mm"
        F.SHUTTERS,
        re.compile(r"\blargeur\s+(?:de\s+)?\d{2,3}\s*mm\b", _I),
        0.6,
        requires=re.compile(r"\blames?\b", _I),
        near_requires=_SHUTTER_NEAR,
    ),
    Rule(  # a model named after its maker: "de chez X modèle Y", "de type Y comprenant"
        F.SHUTTERS,
        re.compile(
            r"\b(?:modèle|type)\s+(?:de\s+)?[\"“«]?\s*"
            r"((?-i:(?!(?:BSO|VR|PVC|RAL)\b)(?:[A-Z][a-z]+\s+)?[A-Z]{3,}[A-Z0-9-]*(?:\s+[A-Z0-9]{1,6}\b)?))"
            # "… ou équivalent" is read whole by the product rule
            r"(?![^.;\n]{0,40}?\bou\s+(?:techniquement\s+)?(?:équivalent|similaire))",
            _I,
        ),
        0.6,
        requires=_SHUTTER_SUBJECT,
        normalize=lambda m: m.group(1),
    ),
    Rule(  # the shutter an article's heading names, with its kind: "6.1 Stores bannes"
        F.SHUTTERS,
        re.compile(
            r"\A[^\n]*?\b((?:stores?|rideaux?\s+métalliques?|brises?[- ]soleils?|persiennes?)"
            # the kind is a word on the heading line, not a priced line's size or quantity
            # ("Store 2,40 x 1,60 Ens")
            rf"[^\S\n]+(?!(?:et|ou|y|compris|avec|pour|de\s+la|des|du)\b|{_SIZE}|(?-i:Ens|Total)\b)"
            rf"(?:(?!\s+(?:et|ou|y\s+compris|compris|avec|pour)\b|\s+{_SIZE}|\s+(?-i:Ens|Total)\b)"
            r"[^,;:(\n]){2,50})",
            _I,
        ),
        0.6,
        heading_only=True,
        normalize=lambda m: m.group(1).strip(" ()-:"),
    ),
    Rule(  # a figure of the shutter: its box's "Uc ≤ 1 W/m².K", the blind's "gtot ≤ 0,20"
        F.SHUTTERS,
        re.compile(
            r"\b(?:Uc|g\s?tot(?:[ _,.]?ext(?:érieur)?)?)\s*(?:[≤<=:]|inférieure?\s+à)\s*\d+(?:[.,]\d+)?(?:\s*W\s*/\s*m[²2]\s*\.?\s*K)?",
            _I,
        ),
        0.6,
        near_requires=_SHUTTER_NEAR,
    ),
    Rule(  # the blind's wind class: "résistance au vent : classe 3"
        F.SHUTTERS,
        re.compile(r"\brésistance\s+au\s+vent\s*:?\s*(?:de\s+)?classe\s+\d\b", _I),
        0.6,
        near_requires=_SHUTTER_NEAR,
    ),
    Rule(  # a blind's fabric by its maker and range, which price it: "toile Dickson Velarix 86",
        # "Soltis 92"; not the maker another rule reads after "de chez"
        F.SHUTTERS,
        re.compile(
            rf"\b(?:toiles?\s+(?:de\s+)?(?:(?:type|marque)\s+)?{_FABRIC_MAKERS}{_RANGE}{{0,3}}"
            rf"|(?<!chez\s){_FABRIC_MAKERS}{_RANGE}{{1,3}})",
            _I,
        ),
        0.6,
        near_requires=re.compile(rf"{_SHUTTER_NEAR.pattern}|\btoiles?\b", _I),
        inside_once=True,
    ),
    Rule(  # a fabric named by its range, then its maker: "type Lumera 7 de Mermet"
        F.SHUTTERS,
        re.compile(
            r"\b(?:toiles?\s+(?:de\s+)?)?type\s+[^\s.;,:()]+(?:\s+[^\s.;,:()]+){0,2}?\s+de\s+"
            rf"{_FABRIC_MAKERS}{_RANGE}{{0,2}}",
            _I,
        ),
        0.6,
        inside_once=True,
    ),
    Rule(  # the solar factor of the bay with its blind down, the shutter's own figure:
        # "facteur solaire de la baie protégée ≤ 0,12"
        F.SHUTTERS,
        re.compile(
            r"\bfacteur\s+solaire\s+(?:de\s+la\s+)?baie\s+(?:protégée|occultée|équipée"
            r"|avec\s+(?:sa\s+|la\s+|une\s+)?protection(?:\s+solaire)?)\s*"
            r"(?:[≤<=:]|(?:est\s+)?inférieure?\s+(?:ou\s+égale?\s+)?à)\s*\d+(?:[.,]\d+)?",
            _I,
        ),
        0.6,
    ),
    Rule(  # a crank, and a box named by its kind or material: "coffre tunnel", "coffre en PVC"
        F.SHUTTERS,
        re.compile(
            r"\bmanivelles?(?:\s+(?:amovibles?|de\s+secours|décrochables?|coudées?))?\b"
            r"|\bcoffres?\s+(?:tunnels?|demi[- ]linteaux?|extérieurs?|intérieurs?|rénovation|isolés?"
            rf"|pans?\s+coupés?|quarts?\s+de\s+rond|autoportants?)\b{_BOX_FINISH}"
            # its shape or place before the material, its size after: "coffre carré en
            # aluminium extrudé de 90 mm"
            r"|\bcoffres?\s+(?:(?:\(?autoportants?\)?|carrés?|ronds?|de\s+protection|supérieurs?"
            r"|hauts?)\s+)*(?:et\s+coulisses?\s+)?"
            rf"en\s+(?:aluminium|alu|PVC|acier)\b{_BOX_FINISH}(?:\s+(?:de\s+)?\d{{2,3}}\s*mm\b)?",
            _I,
        ),
        0.65,
        excludes=re.compile(r"\b(?:Sw|Uw|Ug|TLw)\b", _I),
        before_excludes=_ONLY_NAMED,
        inside_once=True,  # the box in "volets roulants …, coffre tunnel …" is that shutter's
    ),
    Rule(  # a blind's cloth by what it is made of, coated with or weighs, which price it:
        # "toile screen en PVC et fibre de verre", "toile PVC enduite, occultante"
        F.SHUTTERS,
        re.compile(
            # not on past a maker, or a type that names a model, which another rule reads with its
            # range
            rf"\btoiles?\b(?:(?:(?!\btype\s+(?:de\s+)?(?-i:[A-Z0-9])|{_FABRIC_MAKERS})[^.;:\n]){{0,50}}?"
            r"\b(?:fibres?\s+de\s+verre|polyester|PVC|acrylique|enduit(?:e|s|es)?"
            r"|(?:semi-?\s?)?occultant(?:e|s|es)?|opaques?|occultation(?:\s+totale)?"
            r"|micro-?perforée?s?|\d{3}\s*g\s*/\s*m[²2]))+",
            _I,
        ),
        0.6,
        near_requires=re.compile(rf"{_SHUTTER_NEAR.pattern}|\btoiles?\b", _I),
        excludes=re.compile(r"moustiquaires?", _I),  # an insect screen's mesh is no blind's
        heading_excludes=re.compile(r"peinture|revêtements?\s+muraux|plafonds?", _I),
    ),
]
