"""The frame: colour, material, opening type, profile system, finish, security class."""

from __future__ import annotations

import re

from zeal.domain.colours import colour_said
from zeal.extraction.rules.base import (
    _FABRIC_MAKERS,
    _GLASS_SUBJECT,
    _HARDWARE_SUBJECT,
    _I,
    _SHUTTER_SUBJECT,
    F,
    Rule,
)


def _material(match: re.Match[str]) -> str:
    word = match.group(0).lower()
    if "bois" in word and "alu" in word:
        return "Bois-aluminium"
    if "pvc" in word and "alu" in word:
        return "PVC-aluminium"
    return {"pvc": "PVC", "aluminium": "Aluminium", "alu": "Aluminium", "bois": "Bois"}.get(
        word, match.group(0)
    )


_MATERIAL_NAMES = {
    "alu": "Aluminium",
    "aluminium": "Aluminium",
    "acier": "Acier",
    "bois": "Bois",
    "pvc": "PVC",
}
# A material named in a standard's title ("DTU 36.1 / Menuiseries en bois") is no requirement.
_STANDARD_TITLE = re.compile(
    r"\b(?:NF\s+)?DTU\b|D\.T\.U|\b(?:NF|XP|FD)\s?[A-Z]?\s?\d|\bnormes?\b", _I
)
# The material of a part, not of the frame: "joint d'étanchéité en PVC",
# "bavettes en aluminium", "tablettes PVC". The verb of a sentence about the frame is
# not crossed: "les menuiseries avec joints seront en aluminium". Nor is a material
# that something is put on ("thermolaquage sur aluminium").
_PARTS = (
    r"joints?|garnitures?|cales?|mastics?|bavettes?|habillages?|tapées?|pré-?cadres?|"
    r"fourrures?|seuils?|tablettes?|appuis?|parcloses?|capots?|quincailleries?|"
    r"fermes?[\s-]?portes?|b[ée]quilles?|butoirs?|pivots?|cr[ée]mones?|g[âa]ches?|serrures?|"
    r"cylindres?"
)
# A clause about a part, however far its material comes: "- profilé seuil avec ressaut
# de 2 cm maximum, en aluminium anodisé". Unless the joinery is named on the way:
# "- seuils intégrés aux menuiseries en aluminium".
_PART_CLAUSE = re.compile(
    r"[.;:\n]\s*(?:[-–•*]\s*)?(?:(?:les?|la|l['’]|une?|des?|du|d['’]|profil[ée]s?)\s*){0,3}"
    rf"(?:{_PARTS})\b"
    r"(?:(?!menuiseries?|fen[êe]tres?|\bportes?\b|ch[âa]ssis|dormants?|ouvrants?|vantaux|baies?)"
    r"[^.;:\n])*$",
    _I,
)
_PART_BEFORE = re.compile(
    rf"\b(?:{_PARTS})"
    r"(?:\s+(?!(?:seront|sera|sont|est|réalisée?s?|exécutée?s?)\b)[\w'’-]+){0,2}?\s+(?:en\s+)?$"
    r"|\bsur\s+(?:l['’]\s*|les?\s+|la\s+|du\s+|des\s+)?$"
    rf"|{_PART_CLAUSE.pattern}",
    _I,
)
# What a frame stands on or is stiffened with, just before the steel it is made of.
_STIFFENER_BEFORE = re.compile(
    r"\b(?:cadres?\s+d['’]\s?ossature|renforts?|raidisseurs?|pré-?cadres?|sous-?cadres?"
    r"|premiers?\s+cadres?)"
    r"\b[^.;:\n]{0,30}$",
    _I,
)
# An article on sealing products or caulking names the frames it suits, not their material.
_SEALING_ARTICLE = re.compile(
    r"(?:^|>\s)[^>]*(?:[ée]tanch[ée]it[ée]|calfeutrements?|\bjoints?\b|\bmastics?\b)[^>]*$", _I
)
# An article on window films or stickers: the colours it leaves to choose are theirs.
_FILM_ARTICLE = re.compile(
    r"(?:^|>\s)[^>]*(?:vitrophanies?|\bfilms?\b|adh[ée]sifs?|stickers?)[^>]*$", _I
)
# The last heading names a shutter or a blind: the windows its text names are where it goes.
_SHUTTER_ARTICLE = re.compile(
    r"(?:^|>\s)[^>]*(?:\bvolets?\b|\bstores?\b|brises?[- ]soleils?|\bBSO\b|persiennes?"
    r"|\boccultations?\b|\bjalousies?\b)[^>]*$",
    _I,
)
_SEAL_SUBJECT = re.compile(r"\bjoints?\b|\bmousses?\b|\bbandes?\b|calfeutrement|compriband", _I)
_PRODUCT_NOT_PROFILE = re.compile(
    rf"{_GLASS_SUBJECT.pattern}|{_SHUTTER_SUBJECT.pattern}|{_HARDWARE_SUBJECT.pattern}|"
    rf"{_SEAL_SUBJECT.pattern}|entr[ée]es?\s+d'air|grilles?|isolation|isolants?|laine|panneaux?|"
    rf"\btoiles?\b|{_FABRIC_MAKERS}|"
    # a lock's, an access device's or a drive's maker is no profile's
    r"cylindres?|g[âa]ches?|verrous?|contr[ôo]les?\s+d['’]\s*acc[eè]s|lecteurs?|badges?|"
    r"digicodes?|interphon|visiophon|automatismes?|op[ée]rateurs?|motorisations?",
    _I,
)


def _ral(match: re.Match[str]) -> str:
    """'RAL Gris 7007' -> 'gris RAL 7007'; a plain 'gris anthracite RAL 7016' is kept."""
    text = " ".join(match.group(0).split())
    inner = re.match(r"(?i)(.*?)\bRAL\s+([A-Za-zÀ-ÿ ]+?)\s+(\d{4})(.*)", text)
    if inner:
        before, words, code, after = inner.groups()
        return " ".join(f"{before} {words.lower()} RAL {code}{after}".split())
    return text


# Who a colour is left to ("de l'architecte conseil", "du maître d'œuvre"), and the range it
# is chosen in.
_CHOOSER = (
    r"de\s+l['’]\s*architecte(?:[\s-]+conseil)?|du\s+ma[îi]tre\s+d['’]\s*(?:(?:œ|oe)uvre|ouvrage)"
)
_RANGE = r"(?:\s+dans\s+(?:toute\s+)?(?:la\s+gamme|le\s+nuancier)\s+[^.;,\n]{3,60})?"


# The class a finish label gives: "Qualicoat classe 2", "Qualicoat Seaside".
_LABEL_CLASS = r"(?:\s+(?:seaside|classe\s+\d))*"


def _finish(match: re.Match[str]) -> str:
    """One spelling per finish: 'teintées dans la masse' -> 'teinté dans la masse'."""
    text = " ".join(match.group(0).split())
    text = re.sub(r"(?i)\bteint[ée]e?s?(?=\s+dans)", "teinté", text)
    return re.sub(r"(?i)\bthermolaqu[ée]e?s?\b", "thermolaqué", text)


# The colour of a part of the joinery that is not its frame: air inlets, gaskets, hardware
# ("Paumelles en acier, de teinte blanche" is no window's colour).
_NOT_THE_FRAME = re.compile(
    r"entr[ée]es?\s+d'air|grilles?|Aldès|Aldes|joints?|quincailleries?|poignées?|paumelles?|"
    r"b[ée]quilles?|cr[ée]mones?|ferrages?|charni[èe]res?|serrures?|garnitures?|butoirs?",
    _I,
)
# ... nor a film stuck on the glass: "vitrophanie de couleur au choix"
_NOT_THE_FRAME_NOR_FILM = re.compile(
    rf"{_NOT_THE_FRAME.pattern}|vitrophanies?|\bfilms?\b|adh[ée]sifs?", _I
)

# What the contractor may choose to make, not what the tender asks for: "on pourra
# réaliser des châssis composés", "les ouvrants pourront être réalisés …".
_MAY = r"\bpourr(?:a|ont|ait|aient)\s+(?:réaliser|être\s+réalisée?s?|proposer|prévoir)\b"
# How a part moves is no opening type: "tringles coulissantes", "ferme-porte à bras
# coulissant". (A location line still says how an item opens when its text does not.)
_NO_OPENING_BEFORE = re.compile(
    r"\b(?:tringles?|ferrures?|fermes?-?\s?portes?)(?:\s+[\w'’-]+){0,2}\s+$", _I
)
# A door's leaf count: "un vantail", "2 vantaux", "double vantail".
_LEAVES = (
    r"(?:un|1)\s+vantail\b|(?:deux|trois|quatre|[234])\s+vantaux\b"
    r"|(?:simples?|doubles?)\s+vanta(?:il|ux)\b"
)
# How the leaves open, said right after them: "2 vantaux ouvrant à la française" is one
# opening type, as an estimator writes it.
_LEAVES_OPEN = (
    r"(?:(?:ouvrant(?:e|s|es)?[ \t]+)?à[ \t]+la[ \t]+française"
    r"|oscillo[- ]?battant(?:e|s|es)?|coulissant(?:e|s|es)?)\b"
)
# Joinery said to open in some way; without it a pivot or a fold is a hardware part
# ("pivots de sol").
_OPENS = (
    r"(?:ch[âa]ssis|portes?-fen[êe]tres?|fen[êe]tres?|ouvrants?|ouvertures?|vantaux|vantail"
    r"|blocs?-portes?|portes?|baies?|impostes?|ensembles?|menuiseries?)"
)
_AXIS = r"(?:horizonta(?:l|ux)|vertica(?:l|ux)|centra(?:l|ux)|désaxée?s?)\b"
# A part fitted to such joinery, a shutter's or a gate's leaves, or a scope ("pour les
# portes à deux vantaux") say nothing of the item's own opening.
_FOR_A_PART = re.compile(
    r"(?:crémones?|serrures?|ferme-?\s?portes?|quincailleries?|poignées?|paumelles?"
    r"|anti-?\s?paniques?|barres?|ventouses?|béquilles?|sélecteurs?|verrous?|gâches?"
    r"|volets?|persiennes?|contrevents?|portails?|portillons?|grilles?)\b[^.;:\n]*$"
    r"|\bpour\s+(?:les\s+|des\s+|la\s+|une\s+|l['’]\s*)?$",
    _I,
)


RULES: list[Rule] = [
    Rule(
        F.COLOR,
        re.compile(
            r"(?:\b(?:blanc|gris(?:\s+anthracite|\s+clair|\s+foncé)?|noir|beige|ivoire|bronze|chêne doré)\s+)?\bRAL\s*(?:[A-Za-zé]+\s+){0,2}?\d{4}(?:\s+(?:sablé|mat|satiné|brillant|texturé|fine structure))?",
            _I,
        ),
        0.85,
        normalize=_ral,
    ),
    Rule(
        F.COLOR,
        re.compile(
            r"\b(?:teinte|coloris|couleur|finition)\s*:?\s*(?:blanc(?:he)?|gris(?:\s+(?:anthracite|clair|foncé))?|noir|beige|ivoire|sable|chêne\s+doré|ton\s+bois)\b(?:\s+(?:mat|satiné|brillant|sablé|texturé))?|\b(?:PVC\s+)?blanc(?=\s+teinté\s+dans\s+la\s+masse)|\bPVC\s+blanc\b|\bgris\s+anthracite\b|\bcanon\s+de\s+fusil\b"
            # a paint's colour: "deux couches de peinture blanche"
            r"|\bpeintures?\s+(?:de\s+teinte\s+)?(?:blanche|noire|grise|beige|ivoire)s?\b",
            _I,
        ),
        0.7,
        excludes=_NOT_THE_FRAME,
    ),
    Rule(  # a colour left to the architect: the recap says so rather than nothing, in the
        # text's words from its colour word ("Teinte RAL au choix de l'architecte")
        F.COLOR,
        re.compile(
            r"\b(?:teintes?|coloris|couleurs?)\b(?:\s+(?:des\s+)?(?:lames|profil[ée]s|toiles?))?"
            r"\s*:?\s*(?:RAL\s+)?(?:(?:et|ou)\s+(?:aspects?|autres?)\s+)?(?:aux?|suivant|selon)\s+"
            rf"(?:le\s+)?choix\s+(?:{_CHOOSER}){_RANGE}",
            _I,
        ),
        0.7,
        excludes=_NOT_THE_FRAME,
        said=colour_said,  # its wordings that say the same in an article are one
    ),
    Rule(
        F.FRAME_MATERIAL,
        re.compile(
            r"\b(?:mixtes?\s+)?(?:bois[- ]alu(?:minium)?|pvc[- ]alu(?:minium)?|PVC|aluminium|bois)\b",
            _I,
        ),
        0.6,
        requires=re.compile(
            r"menuiserie|fenêtre|porte|châssis|ensemble vitré|ouvrant|murs?[- ]rideaux?"
            r"|fa[çc]ades?\s+(?:vitrées?|rideaux?|légères?)|verrières?",
            _I,
        ),
        excludes=re.compile(
            rf"volet|lame|poignée|renfort|coffre|grille|paumelle|charnière|\bbâtis?\b"
            rf"|menuiseries?\s+intérieures?|{_STANDARD_TITLE.pattern}"
            r"|\bBET\b|\bcales?\b|\blaiton\b|\(\s*(?:bois|alu\w*|PVC)\s*,\s*(?:bois|alu\w*|PVC)\s*,",
            _I,
        ),
        before_excludes=_PART_BEFORE,
        heading_excludes=_SEALING_ARTICLE,
        normalize=_material,
    ),
    Rule(  # "Bois massif", "bois lamellé-collé": wood named by its kind, even near "lame"
        F.FRAME_MATERIAL,
        re.compile(r"\bbois\s+(?:massif|exotique|résineux|lamellé[- ]collé|aboutés?)\b", _I),
        0.6,
        # a list of timber standards names no frame: "NF EN 14080 Bois lamellé-collé"
        excludes=re.compile(rf"{_STANDARD_TITLE.pattern}|\b(?:EN|ISO)\s?\d{{3,}}", _I),
        normalize=lambda m: "Bois",
    ),
    Rule(  # steel doors and frames of a mixed lot: "Porte acier", "profilés acier"
        F.FRAME_MATERIAL,
        re.compile(
            r"\b(?:portes?|menuiseries?|châssis|profilés?|blocs?-?portes?)\s+(?:en\s+)?acier\b", _I
        ),
        0.6,
        # the steel a frame stands on or is stiffened with, not its material: "cadre
        # d'ossature en profilés acier", "renforts en profilés acier galvanisé" (a frame's
        # own "ossature en profilés acier" is its material)
        before_excludes=_STIFFENER_BEFORE,
        normalize=lambda m: "Acier",
    ),
    Rule(  # a curtain wall's title names its frame: "5.2 MUR-RIDEAU EN ALUMINIUM"
        F.FRAME_MATERIAL,
        re.compile(
            r"\b(?:murs?[- ]rideaux?|fa[çc]ades?\s+(?:vitrées?|rideaux?|légères?)|verrières?)"
            r"\s+(?:en\s+)?(alu(?:minium)?|acier|bois|pvc)\b",
            _I,
        ),
        0.6,
        heading_only=True,
        normalize=lambda m: _MATERIAL_NAMES[m.group(1).lower()],
    ),
    Rule(  # the frame by its own name: "cadre en acier", "cadre métallique (acier ou alu)"
        F.FRAME_MATERIAL,
        re.compile(
            r"(?<![\w-])cadres?\s+(?:en\s+)?(alu(?:minium)?|acier|bois|pvc)\b"
            r"|(?<![\w-])cadres?\s+m[ée]talliques?\s*\(\s*((?:acier|alu|inox)[^()]{0,40})\)",
            _I,
        ),
        0.6,
        before_excludes=_PART_BEFORE,
        normalize=lambda m: (
            _MATERIAL_NAMES[m.group(1).lower()] if m.group(1) else m.group(2).strip().capitalize()
        ),
    ),
    Rule(  # a steel sash and frame: "ouvrant et dormant en tôle pliée acier"
        F.FRAME_MATERIAL,
        re.compile(
            r"\b(?:ouvrants?|dormants?)(?:\s+et\s+(?:ouvrants?|dormants?))?\s+(?:en\s+)?"
            r"(?:tôles?\s+(?:pliées?\s+)?(?:d['’]\s?)?)?acier\b",
            _I,
        ),
        0.6,
        # the steel stiffeners of a PVC frame, a shutter's or a hatch's
        excludes=re.compile(r"renfor|\bvolets?\b|\bcoffres?\b|\bgrilles?\b|\btrappes?\b", _I),
        normalize=lambda m: "Acier",
    ),
    Rule(
        F.OPENING_TYPE,
        re.compile(
            r"\b(?:oscillo[- ]?(?:battant|coulissant)(?:e|s|es)?|(?:ouvrants?|ouvertures?)\s+à\s+la\s+française|à\s+la\s+française"
            r"|(?:ouvrants?\s+)?à\s+l['’]anglaise|(?<!poignée\s)(?<!poignées\s)basculant(?:e|s|es)?"
            r"|projetant(?:e|s|es)?|(?:\d|deux|trois|quatre)\s+vantaux\s+coulissants?"
            r"|portes?\s+coulissantes?(?:\s+automatiques?)?"
            r"|(?<!attache\s)(?<!attaches\s)(?<!pêne\s)(?<!volet\s)(?<!volets\s)coulissant(?:e|s|es)?(?:\s+à\s+galandage)?"
            r"|galandage|levant[- ]coulissant"
            r"|ch[âa]ssis\s+(?:vitrés?\s+)?fixes?(?:\s+(?:de\s+forme\s+)?(?:trap[ée]zo[ïi]d\w*|triangulaires?|pentagon\w*|cintrés?|en\s+imposte))?"
            r"|ch[âa]ssis\s+composés?|impostes?\s+(?:vitrées?\s+)?fixes?"
            r"|(?:ch[âa]ssis|ouvrants?|exutoires?)\s+(?:de\s+)?désenfumage"
            r"|(?:parties\s+)?ouvrant(?:e|s|es)?\s+(?:à|en)\s+soufflets?"
            r"|(?:ouvrants?|vantaux|vantail|ch[âa]ssis|fenêtres?|impostes?)\s+rabatt(?:ables?|ant(?:e|s|es)?)"
            # "tierce" without its accent is the adjective ("une tierce entreprise") unless
            # it follows the leaves or the door it divides: "porte tierce vitrée"
            r"|(?:fenêtres?\s+|ouvrants?\s+|ch[âa]ssis\s+)?tierc[é](?:e|s|es)?"
            r"|(?:fenêtres?|ouvrants?|ch[âa]ssis|portes?|portails?|(?:(?:\d|deux|trois)\s+)?vantaux)"
            r"\s+tierces?"
            r"|ouvrants?\s+cachés?"
            r"|(?:(?<!-)portes?\s+(?:à\s+)?|à\s+)?(?:simple|double)\s+action|portes?\s+d['’]entrée"
            r"|portes?\s+battantes?\s+motorisées?|soufflets?)\b",
            _I,
        ),
        0.7,
        # a standard's title, the removal of the old windows or what the contractor may
        # choose to make is not the new opening type
        excludes=re.compile(
            r"\b(?:NF\s+)?(?:DTU|EN)\s?\d|\bdépose|\banciens?\b|\banciennes?\b|anti-?\s?paniques?"
            rf"|{_MAY}",
            _I,
        ),
        before_excludes=_NO_OPENING_BEFORE,
    ),
    Rule(  # a door's leaves: "porte vitrée à deux vantaux", "bloc-porte double vantail"
        F.OPENING_TYPE,
        re.compile(
            # the words between a door and its leaves name no second door: a title run on
            # into its first sentence is read from the sentence's door
            r"(?<![\w-])(?:blocs?-?)?portes?(?:[ \t]+(?!à\b|(?:blocs?-?)?portes?\b)[^\s.;,:()]+){0,4}?"
            r"[ \t]+(?:à[ \t]+)?"
            rf"(?:{_LEAVES})(?:\s+(?:égaux|inégaux|tiercés|battants?|{_LEAVES_OPEN}|ouvrants?|vitrés?"
            r"|pleins?))?"
            rf"|\b(?:simples?|doubles?)\s+vanta(?:il|ux)\b(?:\s+(?:égaux|inégaux|tiercés))?"
            rf"|\b(?:(?:deux|trois|[23])\s+)?vantaux\s+(?:égaux|inégaux|tiercés)\b",
            _I,
        ),
        0.6,
        excludes=re.compile(
            rf"\b(?:NF\s+)?(?:DTU|EN)\s?\d|\bdépose|\banciens?\b|\banciennes?\b|existant|{_MAY}",
            _I,
        ),
        in_heading=True,  # a door item's title: "Bloc-porte du hall à double vantail"
        before_excludes=_FOR_A_PART,
    ),
    Rule(  # fixed parts named by where they sit: "fixe en allège", "fixes latéraux"
        F.OPENING_TYPE,
        re.compile(
            r"\b(?:parties?\s+|ch[âa]ssis\s+)?fixes?\s+(?:en\s+(?:allèges?|impostes?|soubassements?)"
            r"|latéra(?:l|ux))\b|\b(?:allèges?|soubassements?)\s+(?:vitrée?s?\s+)?fixes?\b",
            _I,
        ),
        0.6,
        excludes=re.compile(
            rf"\b(?:NF\s+)?(?:DTU|EN)\s?\d|\bdépose|\banciens?\b|\banciennes?\b|{_MAY}",
            _I,
        ),
    ),
    Rule(  # "type … ou équivalent" names a profile only when the subject is a profile/window
        F.PROFILE_SYSTEM,
        re.compile(
            r"\b(?:type|gamme|profilés?)\s+[^.;\n]{2,60}?ou\s+(?:techniquement\s+)?"
            r"(?:équivalent|similaire)",
            _I,
        ),
        0.65,
        excludes=_PRODUCT_NOT_PROFILE,
    ),
    Rule(  # joinery system makers and their ranges: "TECHNAL", "gamme SOLEAL", "WICSTYLE 65FP"
        F.PROFILE_SYSTEM,
        re.compile(
            r"\b(?:TECHNAL|SCH[ÜU]CO|REYNAERS|KAWNEER|WICONA|SAPA|K-?LINE|INSTALLUX|ALUK|K[ÖO]MMERLING|"
            r"REHAU|VEKA|PROFINE|DECEUNINCK|BIEBER|LORILLARD|MILLET|MINCO|TRYBA|JANNEAU|INTERNORM|JANSEN|"
            r"FORSTER|SEPALUMIC|SOLEAL|LUMEAL|GALENE|WICLINE|WICSTYLE)\b"
            # a depth and a capital suffix ("65FP"), not the colour or the words after it
            r"(?:\s?\d{2,3}(?:\s?(?!(?:RAL|OU|ET|DE|EN|AU)\b)(?-i:[A-Z]{1,3})\b)?)?",
            _I,
        ),
        0.65,
        excludes=re.compile(r"entr[ée]es?\s+d'air|stores?|volets?", _I),
    ),
    Rule(  # glazing bars and traditional wood profiles
        F.PROFILE_SYSTEM,
        re.compile(
            r"\bpetits?\s+bois(?:\s+(?:rapportés|collés|incorporés|intégrés|traversants?))?"
            r"(?:\s+face\s+(?:interne|externe|intérieure|extérieure))?|\bmouton\s+et\s+gueule\s+de\s+loup\b",
            _I,
        ),
        0.65,
        in_heading=True,
    ),
    Rule(
        F.PROFILE_SYSTEM,
        re.compile(
            r"\b(?:\d{2,3}\s*mm[^.;\n]{0,25}?)?\b(?:[3-8]|trois|quatre|cinq|six|sept|huit)\s+chambres\b(?:[^.;\n]{0,50})?",
            _I,
        ),
        0.65,
    ),
    Rule(  # a range listed by name and depth: "- XYZLINE 65 EVO pour les châssis ouvrants"
        F.PROFILE_SYSTEM,
        re.compile(r"\b[A-Z]{4,}\s\d{2,3}(?:\s[A-Z]{2,4})?\b(?=\s+(?:à|pour)\b)"),
        0.6,
        requires=re.compile(r"châssis|murs?\s+rideaux?|portes?|ouvrants?|fenêtres?", _I),
    ),
    Rule(
        F.PROFILE_SYSTEM,
        re.compile(r"\b(?:à\s+)?rupture\s+de\s+pont\s+thermique\b", _I),
        0.65,
        # a property of the profiles, said of them or of the joinery made from them
        requires=re.compile(r"profil|menuiseries?|châssis|fenêtres?|ouvrants?|dormants?", _I),
        excludes=re.compile(rf"{_SHUTTER_SUBJECT.pattern}|{_GLASS_SUBJECT.pattern}", _I),
        before_excludes=_PART_CLAUSE,  # "- profilé seuil …, à rupture de pont thermique"
    ),
    Rule(
        F.FINISH,
        re.compile(
            r"\bteint[ée]e?s?\s+dans\s+la\s+masse\b|\b(?:thermolaqu\w*(?:\s+(?:d['’]\s*usine|en\s+usine))?"
            r"|laquage|anodisation|plaxage|lasure)\b(?:[^.;,\n]{0,40}?(?:Qualicoat|Qualimarine|Qualanod)"
            rf"{_LABEL_CLASS})?|\b(?:label\s+)?(?:Qualicoat|Qualimarine|Qualanod){_LABEL_CLASS}\b",
            _I,
        ),
        0.75,
        # the finish of a shutter's guides or of a handle is not the joinery's finish
        excludes=re.compile(
            r"coulisses?|volets?|\blames?\b|tabliers?|coffres?|bavettes?|poignées?|quincaillerie|"
            r"paumelles?|fiches?|garnitures?",
            _I,
        ),
        # a step done before or after the coating, or a warranty given on it ("la garantie
        # décennale sur le laquage"), names it in passing; a warranty said elsewhere in the
        # sentence does not
        before_excludes=re.compile(
            r"\b(?:avant|après)\s+(?:le\s+|la\s+|l['’]\s*)?$"
            r"|\bgaranti\w*\b[^.;\n]{0,60}?\b(?:pour|sur|de|du|des|au|aux)\s+"
            r"(?:le\s+|la\s+|les\s+|l['’]\s*)?$",
            _I,
        ),
        normalize=_finish,
    ),
    Rule(  # "PVC plaxé", "plaxés ou laqués bi-couleur": the profiles' own finish
        F.FINISH,
        re.compile(r"\bplax[ée]e?s?\b|\blaqu[ée]e?s?\b|\bbi-?\s?couleurs?\b|\bbicolores?\b", _I),
        0.65,
        requires=re.compile(r"PVC|menuiseries?|profil|châssis|ouvrants?|dormants?|fenêtres?", _I),
        excludes=re.compile(
            r"\blames?\b|volets?|coffres?|tabliers?|quincaillerie|poignées?|bavettes?|visserie|"
            r"coulisses?|accessoires?|articles?|paumelles?|fiches?|garnitures?",
            _I,
        ),
    ),
    Rule(  # the wood species and the coating: "mélèze lasuré", "poudre polyester …", "Traitement IFH"
        F.FINISH,
        re.compile(
            r"\b(?:chêne|mélèze|eucalyptus|pin\s+sylvestre|douglas|méranti|moabi|niangon|sipo|iroko|"
            r"red\s+cedar|épicéa|sapin|bois\s+exotique)\b|\bfinition\s+(?:peinte|laquée|lasurée|vernie)"
            r"[^.;,\n]{0,40}|\bpoudre\s+polyester[^.;,\n]{0,60}|\baspect\s+(?:satiné|mat|brillant|sablé)\b|"
            r"\btraitement\s+(?:IFH|fongicide|insecticide)[^.;,\n]{0,40}|\balu(?:minium)?\s+anodisé\b",
            _I,
        ),
        0.6,
        requires=re.compile(
            r"menuiseries?|bois|profil|châssis|fenêtres?|portes?|dormants?|ouvrants?|finition", _I
        ),
        excludes=re.compile(
            r"volets?|\blames?\b|tabliers?|coffres?|quincaillerie|poignées?|paumelles?|fermes?-?\s?portes?"
            r"|charpente|parquet|bardage",
            _I,
        ),
        before_excludes=_PART_BEFORE,  # "seuil en aluminium anodisé" is the threshold's
    ),
    Rule(  # a varnish is a finish only when it is applied to the joinery, not a site protection
        F.FINISH,
        re.compile(r"\bvernis\b[^.;,\n]{0,25}", _I),
        0.6,
        excludes=re.compile(r"protection|adhési|film|connexes|peinture|ou\s+autres", _I),
    ),
    Rule(
        F.SECURITY_CLASS, re.compile(r"\b(?:RC|CR)\s?[1-6]N?\b(?:\s+selon\s+NF\s+EN\s+1627)?"), 0.85
    ),
    Rule(  # VEMCROS class string
        F.SECURITY_CLASS,
        re.compile(r"\bV\s?\*\s?\d\s+E\s?\*\s?\d\s+M\s?\*\s?\d\s+C\s?R?O\s?S\s?\*\s?\d\b"),
        0.8,
    ),
    Rule(  # a projecting sash said by how it opens: "ouverture par projection"
        F.OPENING_TYPE,
        re.compile(
            r"\b(?:ouvertures?|ouvrants?|fen[êe]tres?|ch[âa]ssis|vantaux|vantail)\s+(?:par|à)\s+"
            r"projection(?:\s+(?:extérieure|à\s+l['’]italienne))?\b",
            _I,
        ),
        0.6,
        excludes=re.compile(rf"\b(?:NF\s+)?(?:DTU|EN)\s?\d|\bdépose|\banciens?\b|{_MAY}", _I),
    ),
    Rule(  # the other usual ways of opening, said of the joinery: "châssis pivotant",
        # "porte à frappe", "fenêtre à guillotine", "fenêtre 2 vantaux ouvrant à la française"
        F.OPENING_TYPE,
        re.compile(
            rf"(?<![\w-]){_OPENS}(?:[ \t]+(?:vitrée?s?|de[ \t]+toit))?[ \t]+(?:"
            rf"pivotant(?:e|s|es)?(?:[ \t]+(?:à[ \t]+axe[ \t]+)?{_AXIS})?"
            rf"|à[ \t]+pivots?(?:[ \t]+{_AXIS})?|(?:à[ \t]+)?guillotine|à[ \t]+frappe"
            r"|pliante?s?|repliables?|(?:en[ \t]+)?accordéon|à[ \t]+l['’]italienne"
            r"|(?:à|par)[ \t]+rotation|sectionnelles?|tournantes?"
            r"|(?:à[ \t]+)?tambour)\b"
            # a window's leaves, with how they open (a door's, and equal or unequal ones, are
            # read above)
            r"|(?<![\w-])(?:ch[âa]ssis|portes?-fen[êe]tres?|fen[êe]tres?)(?:[ \t]+vitrée?s?)?"
            rf"[ \t]+(?:à[ \t]+)?(?:{_LEAVES})(?![ \t]+(?:égaux|inégaux|tiercés))"
            rf"(?:[ \t]+{_LEAVES_OPEN})?"
            r"|\b(?:fen[êe]tres?|baies?)(?:[ \t]+vitrée?s?)?[ \t]+fixes?\b"
            r"|\bfen[êe]tres?[ \t]+de[ \t]+désenfumage\b",
            _I,
        ),
        0.6,
        excludes=re.compile(
            rf"\b(?:NF\s+)?(?:DTU|EN)\s?\d|\bdépose|\banciens?\b|\banciennes?\b|{_MAY}", _I
        ),
        before_excludes=_FOR_A_PART,
        heading_excludes=_SHUTTER_ARTICLE,
        inside_once=True,  # "fenêtre fixe" inside "fenêtre fixe en imposte" is one type
    ),
    Rule(  # a schedule's shorthand, read as the words it stands for so that it is the
        # same value as the long form: "OB" oscillo-battant, "OF2" ouvrant à la française
        F.OPENING_TYPE,
        re.compile(r"(?<![\w-])O([FB])(?![^\W\d]|-)"),
        0.5,
        requires=re.compile(
            r"fen[êe]tres?|ch[âa]ssis|ouvrants?|vantaux|vantail|menuiseries?|baies?", _I
        ),
        # a sensor's sentence names the openings it watches, not the joinery's types
        excludes=re.compile(
            rf"\b(?:NF\s+)?(?:DTU|EN)\s?\d|\bdépose|\banciens?\b|\bcontacts?\b|\bdétect\w*"
            rf"|\bcapteurs?\b|{_MAY}",
            _I,
        ),
        heading_excludes=_SHUTTER_ARTICLE,
        inside_once=True,  # the "OF" of a door's "porte d'entrée OF 2 vantaux"
        normalize=lambda m: "oscillo-battant" if m.group(1) == "B" else "ouvrant à la française",
    ),
    Rule(  # a paint finish: "une couche de finition de peinture blanche"
        F.FINISH,
        re.compile(
            r"\b(?:couches?\s+de\s+)?finition\s+(?:de\s+|en\s+)?peinture\b[^.;,\n]{0,40}"
            r"|\bpeinture\s+(?:de\s+finition|glycérophtalique|acrylique|microporeuse|"
            r"polyuréthann?e)\b[^.;,\n]{0,40}",
            _I,
        ),
        0.6,
        requires=re.compile(
            r"menuiseries?|bois|profil|châssis|fenêtres?|portes?|dormants?|ouvrants?|finition", _I
        ),
        excludes=re.compile(
            r"volets?|\blames?\b|tabliers?|coffres?|quincaillerie|poignées?|paumelles?|"
            r"\blot\s+peinture|\bpar\s+le\s+lot\b|\bà\s+la\s+charge\b|charge\s+du\s+lot"
            r"|murs?\b|plafonds?",
            _I,
        ),
    ),
    Rule(  # a colour left to a choice, with words between: "teintes du nuancier RAL au choix
        # du maître d'œuvre"; not a RAL code given, nor an aspect left to choose, nor a colour
        # named before it ("teinte blanche, volets teinte au choix …" leaves the volets' alone)
        F.COLOR,
        re.compile(
            r"\b(?:teintes?|coloris|couleurs?)\b"
            r"(?:(?!RAL\s*\d|\b\d{4}\b|\baspects?\b|\bfinitions?\b|\bbrillances?\b"
            r"|\b(?:blanc(?:he)?|gris[e]?|noire?|beige|ivoire|sable|bronze|anthracite)s?\b)[^.;\n]){0,80}?"
            rf"\b(?:aux?|suivant|selon|et)\s+(?:le\s+)?choix\s+"
            rf"(?:{_CHOOSER}|de\s+la\s+ma[îi]trise\s+d['’]\s*(?:œ|oe)uvre){_RANGE}",
            _I,
        ),
        0.6,
        excludes=_NOT_THE_FRAME_NOR_FILM,
        heading_excludes=_FILM_ARTICLE,
        said=colour_said,
    ),
    Rule(  # a RAL code listed by its number after another: "RAL 8004 ou 8003", "RAL 9010/7016"
        F.COLOR,
        re.compile(r"\b\d{4}\b(?![.,]\d|\s*(?:mm|cm|m\b|kg|€|x\b|\d))", _I),
        0.6,
        before_requires=re.compile(
            r"\bRAL\s*\d{4}(?:\s*(?:,|/|ou|et)\s*\d{4})*\s*(?:,|/|ou|et)\s*$", _I
        ),
        excludes=_NOT_THE_FRAME_NOR_FILM,
        heading_excludes=_FILM_ARTICLE,
        normalize=lambda m: f"RAL {m.group(0)}",
    ),
    Rule(  # a joinery set by its material: "Ensemble menuisé en acier thermolaqué"
        F.FRAME_MATERIAL,
        re.compile(
            r"\bensembles?\s+(?:menuis[ée]s?\s+|vitr[ée]s?\s+|compos[ée]s?\s+)?"
            r"(?:enti[èe]rement\s+)?en\s+(alu(?:minium)?|acier|bois|pvc)\b",
            _I,
        ),
        0.6,
        excludes=re.compile(r"renfor|\bvolets?\b|\bcoffres?\b|\bgrilles?\b", _I),
        normalize=lambda m: _MATERIAL_NAMES[m.group(1).lower()],
    ),
    Rule(  # a blind's slats, in a blind's article: "tablier à lames en aluminium"
        F.FRAME_MATERIAL,
        re.compile(
            r"\b(?:lames?|tabliers?|profil[ée]s?[^\S\n]+de[^\S\n]+charge|volets?|persiennes?"
            r"|jalousies?|brise[- ]?soleil|BSO)\b"
            r"(?:[^\S\n]+(?!(?:coffres?|coulisses?|axes?|moteurs?|treuils?|manivelles?|sangles?"
            r"|guides?|consoles?|joues?|enrouleurs?)\b)[\w'’-]+){0,4}?[^\S\n]+(?:en[^\S\n]+)?"
            r"(alu(?:minium)?|acier|bois|pvc|ch[êe]ne)\b",
            _I,
        ),
        0.6,
        # the joinery the blind is fitted to has its own frame
        excludes=re.compile(
            r"\bfen[êe]tres?\b|\bmenuiseries?\b|\bch[âa]ssis\b|\bportes?\b|\bbaies?\b", _I
        ),
        heading_requires=re.compile(
            r"(?:^|>)[^>]*\b(?:volets?|stores?|brise[- ]?soleil|BSO|persiennes?|jalousies?"
            r"|occult(?:ants?|ations?)|(?<!mur[- ])(?<!murs[- ])rideaux?)\b[^>]*$",
            _I,
        ),
        normalize=lambda m: (
            "Bois"
            if m.group(1).lower() in {"chêne", "chene"}
            else (_MATERIAL_NAMES[m.group(1).lower()])
        ),
    ),
    Rule(  # a colour left to the architect in other words: "teinte suivant indications de
        # l'architecte", "coloris selon les directives du maître d'œuvre"
        F.COLOR,
        re.compile(
            r"\b(?:teintes?|coloris|couleurs?)\s*:?\s*(?:RAL\s+)?(?:suivant|selon|sur|d['’]après)\s+"
            r"(?:les\s+)?(?:indications?|directives?|instructions?|prescriptions?|demandes?)\s+"
            rf"(?:{_CHOOSER}|de\s+la\s+ma[îi]trise\s+d['’]\s*(?:œ|oe)uvre)",
            _I,
        ),
        0.6,
        excludes=_NOT_THE_FRAME_NOR_FILM,
        heading_excludes=_FILM_ARTICLE,
        said=colour_said,
    ),
]
