"""Codes the works must meet: standards, certifications, fire ratings, regulations."""

from __future__ import annotations

import re

from zelles.extraction.rules.base import (
    _BEFORE,
    _I,
    F,
    Rule,
)

# The head of a list of European numbers, up to a bare number that continues it: "NF EN
# 12207, ", "PR-EN 1207/", or a range's first end, "NF EN 1627 à ".
_EN_LIST_HEAD = re.compile(
    r"\b((?:(?:PR|XP|FD)\s*-?\s*|pr)?(?:NF\s?)?EN)\s?\d{3,5}(?:-\d+)*"
    r"(?:\s*(?:,|/|et|&|\bà\b)\s*(?:EN\s?)?\d{3,5}(?:-\d+)*)*\s*(?:,|/|et|&|\bà\b)\s*$"
)
# A unit after a number makes it a quantity, not a code: "jusqu'à 2000 m".
_UNIT_AFTER = re.compile(
    r"\s*(?:mm|cm|km|m\b|m2|m²|kg|%|°|dB|Pa\b|N\b|h\b|heures?\b|cycles?\b|ans?\b)"
)


def _continued_code(match: re.Match[str]) -> str:
    """A bare number in a list of standards takes the prefix the list's first code has.

    "NF EN 12207, 12208" gives "NF EN 12208", as the annotation guide repeats a
    list's prefix; "EN 12207, 12208" gives "EN 12208" and "PR-EN 1207/1208" gives
    "PR-EN 1208". A range is keyed by its two ends: "NF EN 1627 à 1630" gives
    "NF EN 1630".
    """
    if _UNIT_AFTER.match(match.string, match.end()):
        return ""
    head = _EN_LIST_HEAD.search(match.string, max(0, match.start() - _BEFORE), match.start())
    prefix = re.sub(r"^NF\s?EN$", "NF EN", " ".join(head.group(1).split())) if head else "EN"
    return f"{prefix} {match.group(0)}"


# A text's number: "n° 2006-555", "N°2006-555", "no 2006-555", "n° 69 596" (a space or a
# point may split its groups of three, never a year and dash number from the next figure).
_TEXT_NUMBER = re.compile(r"\bn\s?[°o]\s*(\d{2,4}-\d+|\d+(?:[ .]\d{3})*)\b", _I)


def _date_text(match: re.Match[str]) -> str:
    """Keep the kind of text, its number and its date, drop the title in between: two
    decrees of one day are told apart by their numbers."""
    number = _TEXT_NUMBER.search(match.group(0))
    kind = f"{match.group(1)} n° {number.group(1)}" if number else match.group(1)
    return f"{kind} du {match.group(2)}"


# A regulation text and its date: "Arrêté … du 12 mars 2001"; a comma ends the text, so one
# text never takes the next one's date.
_DATED_TEXT = re.compile(
    r"\b(arrêtés?|décrets?|circulaires?|ordonnances?)\b[^.;,\n]{0,70}?\bdu\s+(\d{1,2}(?:er)?\s+[a-zéû]+\s+\d{4})\b",
    _I,
)
# A line above starts with a regulation text ("- Décret … du 12 mars 2001"): an earlier item
# of a list of them, whose titles may run over several lines.
_DATED_LINE_ABOVE = re.compile(
    r"\n[\s\-–•*]*(?:arrêtés?|décrets?|circulaires?|ordonnances?|lois?)\b",
    _I,
)


# The DTU alias of an AFNOR code just named: "NF P 85-210 (DTU 44.1)".
_AFNOR_ALIAS = re.compile(
    r"\b(?:NF|XP|FD)\s*\.?\s*[A-Z]\s*\.?\s?\d{2}\s?[.\-]\s?\d{3}(?:-\d+)*\s*\(\s*$", _I
)
# The AFNOR alias of a DTU just named, or an index code: "DTU 44.1 (NF P85-210-1)".
_DTU_ALIAS = re.compile(
    r"D\.?\s?T\.?\s?U\.?\s*(?:N°\s*)?\d+(?:[.\-]\d+)*(?:\s+P\s?\d(?:-\d)?)?\s*\(\s*$"
    r"|indice\s+de\s+classement\s*:?\s*$",
    _I,
)
# A standards list whose later codes drop the prefix: the head code, then its items.
_LIST_HEAD = (
    r"(?P<prefix>\b(?:(?:NF|XP|FD)\s*\.?\s*|N\.\s?F\.\s*)[A-Z]\s*\.?\s?|\b(?:XP|FD)\s+(?=\d)"
    r"|\b(?:(?:NF|FD|XP)\s+)?D\.?\s?T\.?\s?U\.?\s*(?:N\s*[°º]\s*)?)"
    r"(?P<num>\d{2}(?:\s?[.\-]\s?\d{1,3}|\s\d{3})?)"
)
_LIST_SEP = r"\s*(?:,|/|\bet\b|&)\s*"
# A range is keyed by its two ends, as a list is by its codes: "NF P 85-401 à 409".
_RUN_SEP = r"\s*(?:,|/|\bet\b|&|\bà\b)\s*"
_LIST_ITEM = rf"{_RUN_SEP}(?:\d{{2}}\s?[.\-]\s?\d{{1,3}}|\d{{3}})"
_LIST_RUN = re.compile(rf"{_LIST_HEAD}((?:{_LIST_ITEM})*){_RUN_SEP}$", re.IGNORECASE)


def _list_item(match: re.Match[str]) -> str:
    """'NF P 85-530/540' -> 'NF P 85-540'; 'D.T.U. n° 39.1, 39.4' -> 'D.T.U. n° 39.4';
    'XP P 24 400/401' -> 'XP P 24 401'.

    The prefix is repeated as the first code writes it. An item that does not fit
    the head's shape gives an empty value, which validation drops.
    """
    before = match.string[max(0, match.start() - 120) : match.start()]
    runs = list(_LIST_RUN.finditer(before))
    if not runs:
        return ""
    run = runs[-1]
    prefix, num, item = run.group("prefix"), run.group("num"), match.group(0).replace(" ", "")
    if re.search(r"D\.?\s?T\.?\s?U", prefix, re.IGNORECASE):
        return f"{prefix}{item}" if re.fullmatch(r"\d{2}\.\d{1,2}", item) else ""
    head = re.fullmatch(r"(\d{2})\s?([.\-]|\s)\s?(\d{3})", num)
    if head is None:
        return ""
    if re.fullmatch(r"\d{3}", item):
        return f"{prefix}{head.group(1)}{head.group(2)}{item}"
    return f"{prefix}{item}" if re.fullmatch(r"\d{2}[.\-]\d{3}", item) else ""


# A DTU's later parts listed by the part alone: "NF DTU 36.5 P1-1, P1-2 et P3".
_DTU_PARTS = re.compile(
    r"(?P<code>\b(?:(?:NF|FD|XP)\s+)?D\.?\s?T\.?\s?U\.?\s*(?:N\s*[°º]\s*)?\d+(?:\.\d+)*\s+)"
    rf"P\s?\d(?:-\d)?(?:{_LIST_SEP}P\s?\d(?:-\d)?)*{_LIST_SEP}$"
)
# A code's later parts listed by their number alone: "NF EN 13501-1 et 2", "NF P 21-203-1
# et -2".
_NUMBERED_PARTS = re.compile(
    r"(?P<code>\b(?:(?:NF|PR|XP|FD)\s*-?\s*)?(?:EN|ISO)(?:\s+ISO)?\s?\d{3,5}(?:-\d{1,2})*-"
    r"|\b(?:NF|XP|FD)\s*\.?\s*[A-Z]\s*\.?\s?\d{2}(?:\s?[.\-]\s?|\s)\d{3}(?:-\d{1,2})*-)"
    rf"\d{{1,2}}(?:{_LIST_SEP}-?\d{{1,2}})*{_LIST_SEP}$"
)
# Codes of one AFNOR family listed after the first with their own letter, or by a number
# written like the first's: "NF P 34601 et P 34602", "NF P 78-201-1, P 78-203", "NF A 57350
# et 91450".
_LETTERED = r"[A-Z]\s?\d{2}\s?[.\-]?\s?\d{3}(?:-\d{1,2})*"
_LETTERED_LIST = re.compile(
    r"(?P<nf>\b(?:NF\s*\.?\s*|N\.\s?F\.\s*))(?P<letter>[A-Z]\s*\.?\s?)(?P<num>\d{2}\s?[.\-]?\s?\d{3})"
    rf"(?:-\d{{1,2}})*(?:{_LIST_SEP}(?:{_LETTERED}|\d{{5}}))*{_LIST_SEP}$"
)


def _head_before(head: re.Pattern[str], match: re.Match[str]) -> re.Match[str] | None:
    """The head of the list a match continues, in the words just before it."""
    return head.search(match.string, max(0, match.start() - _BEFORE), match.start())


def _dtu_part(match: re.Match[str]) -> str:
    """'NF DTU 36.5 P1-1, P1-2' -> 'NF DTU 36.5 P1-2'."""
    head = _head_before(_DTU_PARTS, match)
    return f"{' '.join(head.group('code').split())} {match.group(0)}" if head else ""


def _numbered_part(match: re.Match[str]) -> str:
    """'NF EN 13501-1 et 2' -> 'NF EN 13501-2'."""
    head = _head_before(_NUMBERED_PARTS, match)
    return f"{' '.join(head.group('code').split())}{match.group(0).lstrip('-')}" if head else ""


def _lettered_item(match: re.Match[str]) -> str:
    """'NF P 34601 et P 34602' -> 'NF P 34602'; 'NF A 57350 et 91450' -> 'NF A 91450'.

    A number alone continues only a first code written as five figures, like itself.
    """
    head = _head_before(_LETTERED_LIST, match)
    if head is None:
        return ""
    item = match.group(0)
    if not item[:1].isdigit():
        return f"{head.group('nf')}{item}"
    if re.fullmatch(r"\d{5}", head.group("num")) is None:
        return ""
    return f"{head.group('nf')}{head.group('letter')}{item}"


RULES: list[Rule] = [
    Rule(  # quality mark of hinges and locks, a certification like NF Fermetures
        F.CERTIFICATIONS,
        re.compile(r"\b(?:NF\s*[-./]?\s*)?S\.?N\.?F\.?Q\.?(?:\s*-?\s*1)?\b"),
        0.6,
    ),
    Rule(
        F.STANDARDS,
        re.compile(
            r"\b(?<!NF )(?<!FD )(?<!XP )(?<!PR )D\.?\s?T\.?\s?U\.?\s*(?:N°\s*)?\d+(?:\.\d+)?(?:-\d{1,2}\b)?"
            r"(?:\s*/\s*\d+(?:\.\d+)?)*(?:\s+P\s?\d(?:-\d)?\b)?|\bEurocode\s?\d\b"
            # an ISO standard, in its German notation too; a management system's is a
            # certification, not a product standard
            r"|(?:\bDIN\s+)?\b(?<!EN )(?<!NF )ISO\s?(?!(?:9001|14001|45001|50001)\b)\d{3,5}(?:-\d+)*\b",
            _I,
        ),
        0.9,
        # one code in two notations is one value, the first: its alias is not another code
        before_excludes=_AFNOR_ALIAS,
        in_heading=True,
    ),
    Rule(  # AFNOR: "NF DTU 36.5", "NF EN 14351-1", "NF.P 08.322", "N.F. P 26 102", "NFP 01-010"
        F.STANDARDS,
        re.compile(
            r"\b(?<!FD )(?<!XP )(?<!PR )(?:NF|N\.\s?F\.)\s*\.?\s*(?:(?:D\.?\s?T\.?\s?U\.?|EN(?:\s+ISO)?)\s*\.?\s?\d{1,5}"
            r"|[A-Z]\s*\.?\s?(?:\d{3,5}|\d{1,2}(?=\s?[.\-]\s?\d|\s\d{3}\b)))(?:\s?[.\-]\s?\d{1,4}|\s\d{3}\b)*"
            r"(?:\s+P\s?\d(?:-\d)?)?(?:\s*/\s*(?:A\d|NA|IN\d?))?\b"
        ),
        0.9,
        before_excludes=_DTU_ALIAS,
        in_heading=True,
    ),
    Rule(  # bare European numbers in a standards context: "conforme à la norme EN 1125"
        F.STANDARDS,
        re.compile(r"(?<![\w.])(?<!NF )(?<!ISO )EN\s?(?:\d{2}\s\d{3}|\d{3,5})(?:-\d+)*\b"),
        0.8,
        requires=re.compile(r"normes?|conformes?|essais?|classification|selon", _I),
        in_heading=True,
    ),
    Rule(  # a list continued with bare numbers: "EN 12207, 12208 et 12210"
        F.STANDARDS,
        re.compile(r"(?<![\w.\-])\d{4,5}(?:-\d+)*\b"),
        0.8,
        before_requires=_EN_LIST_HEAD,
        normalize=_continued_code,
        in_heading=True,
    ),
    Rule(  # AFNOR without the NF prefix: "XP P 20-650", "FD P 20-201", "D.T.U. P 06.011",
        # or without its letter: "XP 20-650"
        F.STANDARDS,
        re.compile(
            r"\b(?:(?:XP|FD)\s+(?:[PBASTEX]\s*\.?\s?)?|(?:XP|FD|GA|BP|D\.?\s?T\.?\s?U\.?)\s*(?:N°\s*)?"
            r"[PBASTEX]\s*\.?\s?)\d{2}(?:\s?[.\-]\s?|\s)\d{3}"
            r"(?:-\d+)*\b"
        ),
        0.85,
        before_excludes=_DTU_ALIAS,
        in_heading=True,
    ),
    Rule(  # ...or bare in a reference context: "Règles NV 65 (P 06-011)"
        F.STANDARDS,
        re.compile(r"(?<![\w.])(?<!NF )(?<!XP )(?<!FD )[PB]\s?\.?\s?\d{2}\s?[.\-]\s?\d{3}\b"),
        0.75,
        requires=re.compile(r"normes?|règles|conformes?|selon|DTU|D\.T\.U", _I),
        # a prefix of its own, or the AFNOR alias of a DTU just named: "NF DTU 37.1 (P24-203)"
        before_excludes=re.compile(
            r"(?:XP|FD|GA|BP|D\.?\s?T\.?\s?U\.?|NF)\s*(?:N°\s*)?$"
            r"|D\.?\s?T\.?\s?U\.?\s*(?:N°\s*)?\d+(?:[.\-]\d+)*\s*\(\s*$"
            r"|indice\s+de\s+classement\s*:?\s*$",
            _I,
        ),
        in_heading=True,
    ),
    Rule(  # numbered CSTB guides: "Cahier du CSTB n° 3521", "e-cahier du CSTB 3600"
        F.STANDARDS,
        re.compile(r"\b(?:e-?\s?)?cahiers?\s+(?:du\s+)?CSTB\s*(?:n\s*[°º]\s*)?(\d{4})\b", _I),
        0.8,
        normalize=lambda m: f"Cahier du CSTB {m.group(1)}",
        in_heading=True,
    ),
    Rule(  # the prefix is part of the code: "FD DTU 34.2", "XP CEN/TS 1234", "PR NF EN 1279",
        # "PR-EN 1279", "prEN 1279"
        F.STANDARDS,
        re.compile(
            r"\b(?:FD|XP|PR)(?:\s+|\s*-\s*)(?:NF\s+)?(?:D\.?\s?T\.?\s?U\.?\s*(?:N°\s*)?\d+(?:\.\d+)?"
            r"(?:\s+P\s?\d(?:-\d)?\b)?|(?:EN|CEN\s*/\s*TS)(?:\s+ISO)?\s?\d{3,5}(?:-\d+)*\b)"
            r"|\bprEN\s?\d{3,5}(?:-\d+)*\b"
        ),
        0.85,
        in_heading=True,
    ),
    Rule(  # other bodies' codes: "DIN 18055", "ENV 13050", "UTE C 73.897", "CM 66"
        F.STANDARDS,
        re.compile(
            r"\bDIN\s+(?:EN\s+)?\d{3,5}(?:-\d+)*\b|\bENV\s?\d{3,5}(?:-\d+)*\b"
            r"|\bUTE\s+C\s?\d{2}\s?[.\-]\s?\d{3}\b|\bCM\s?66\b"
        ),
        0.8,
        in_heading=True,
    ),
    Rule(  # a list sharing the first code's prefix: "NF P 85-530/540", "DTU 31.2 et 31.4"
        F.STANDARDS,
        re.compile(
            r"(?<![\w.\-])(?:\d{2}\s?[.\-]\s?\d{1,3}|\d{3})(?![\w]|\s?[.\-]\s?\d)"
            r"(?!\s*(?:mm|cm|m\b|m2|m²|kg|%|°|dB|Pa\b|h\b))"
        ),
        0.75,
        before_requires=re.compile(rf"{_LIST_HEAD}(?:{_LIST_ITEM})*{_RUN_SEP}$", _I),
        normalize=_list_item,
        in_heading=True,
    ),
    Rule(  # snow and wind rules
        F.STANDARDS,
        re.compile(r"\bN\.?\s?V\.?\s?(?:65|84)\b|\b(?<!R)N\s?84\b"),
        0.8,
        in_heading=True,
    ),
    Rule(  # a DTU's later parts: "NF DTU 36.5 P1-1, P1-2 et P3"
        F.STANDARDS,
        re.compile(r"(?<![\w.\-])P\s?\d(?:-\d)?\b(?![.,]\d)"),
        0.75,
        before_requires=_DTU_PARTS,
        normalize=_dtu_part,
        in_heading=True,
    ),
    Rule(  # a code's later parts by number: "NF EN 13501-1 et 2", "NF P 21-203-1 et -2"
        F.STANDARDS,
        re.compile(
            r"(?<![\w.,\-])-?\d{1,2}\b(?![.,]\d|\s*(?:mm|cm|m\b|%|°|dB|h\b|Pa\b|kg))"
            r"(?!\s+(?!(?:et|ou|de|du|des)\b)[a-zà-ÿ])"  # "et 2 vantaux" counts, it lists no part
        ),
        0.75,
        before_requires=_NUMBERED_PARTS,
        normalize=_numbered_part,
        in_heading=True,
    ),
    Rule(  # an AFNOR family's later codes: "NF P 34601 et P 34602", "NF A 57350 et 91450"
        F.STANDARDS,
        re.compile(
            rf"(?<![\w.\-])(?:{_LETTERED}|\d{{5}}(?!\s*(?:mm|cm|m\b|kg|%|°|Pa\b|N\b|h\b)))\b"
        ),
        0.75,
        before_requires=_LETTERED_LIST,
        normalize=_lettered_item,
        in_heading=True,
    ),
    Rule(
        F.CERTIFICATIONS,
        re.compile(
            r"\b(?:marquage\s+CE|Avis\s+Technique(?:\s+du\s+CSTB)?|\bDTA\b|CEKAL"
            r"|Acotherm(?:\s+AC\s?[1-4]?(?:\s*[-/]?\s*Th\s?\d{1,2})?)?"
            r"|AC\s?[1-4]\s*[-/]?\s*Th\s?(?:[5-9]|1[0-2])|marque\s+NF(?:\s+Fermetures?)?|PEFC|FSC"
            r"|NF\s+Fermetures?|(?:NF\s*[/-]\s*)?CSTB[aâ]t|certification\s+QB|C\.?E\.?R\.?F\.?F"
            r"|S\.?N\.?J\.?F|NF\s?\.?\s?CTB|NF\s+Habitat(?:\s+HQE)?|VEMCROS|label\s+NF\s?Q"
            r"|ECCA|E\.?\s?W\.?\s?A\.?\s?A|NF\s*-?\s*CSTB\s+certified)\b",
            _I,
        ),
        0.85,
    ),
    Rule(  # numbered NF marks: "marque NF040", "certification « NF 252 »"
        F.CERTIFICATIONS,
        re.compile(r"\b(?:marque|certification|label)\s+\"?\s*(NF\s?-?\s?\d{3})\b", _I),
        0.75,
        normalize=lambda m: m.group(1),
    ),
    Rule(  # the NF mark alone: "La certification minimale requise est la certification NF."
        F.CERTIFICATIONS,
        re.compile(r"\b[Cc]ertification\s+(NF)\b(?![\s\-]*(?:\d|[A-Z]))"),
        0.7,
        normalize=lambda m: m.group(1),
    ),
    Rule(  # lock, wood and quality marks: "A2P", "CTB-P+", "certification D.24", "ISO 14001"
        F.CERTIFICATIONS,
        re.compile(r"\b[Aa]\s?2\s?[Pp]\b|\bCTB\s?-?\s?(?:P\+|B\+|LCA\b|[AF]\b)"),
        0.75,
    ),
    Rule(
        F.CERTIFICATIONS,
        re.compile(
            r"\bcertification\s+(D\.\s?\d{2})\b|\bcertificat\w*\s+(?:de\s+qualité\s+)?"
            r"(ISO\s?(?:9001|14001|45001|50001))\b",
            _I,
        ),
        0.7,
        normalize=lambda m: m.group(1) or m.group(2),
    ),
    Rule(  # a management system's certification named alone: "entreprise certifiée ISO 9001"
        F.CERTIFICATIONS,
        re.compile(r"\bISO\s?(?:9001|14001|45001|50001)\b", _I),
        0.7,
    ),
    Rule(  # fire resistance: "EI 30", "E30", "(EI / 60)" in a fire context
        F.FIRE_RATING,
        re.compile(
            r"\b(E\s?I|EW|E)\s?(?:/\s?)?(15|20|30|45|60|90|120|180|240)\b(?!\s*(?:mm|cm|%|°|kg|dB))"
        ),
        0.85,
        context_requires=re.compile(
            r"\bfeu\b|incendie|coupe|pare-?\s?flammes?|\bCF\b|\bPF\b|\bEI\b|résistance", _I
        ),
        normalize=lambda m: f"{m.group(1).replace(' ', '')} {m.group(2)}",
    ),
    Rule(  # fire degrees: "CF1h", "PF ½ heure", "coupe-feu 1/2 heure"
        F.FIRE_RATING,
        re.compile(
            r"\b(?:CF|PF|coupe-?\s?feu|pare-?\s?flammes?)\s*(?:de\s+)?(?:1\s?[/⁄]\s?2|[12])\s*h(?:eures?)?\b",
            _I,
        ),
        0.8,
    ),
    Rule(  # reaction to fire, Euroclass: "B-s2,d0", "A2-s1, d0"
        F.FIRE_RATING,
        re.compile(r"\b(?:A[12]|[B-F])\s?-\s?s\s?[123]\s?,\s?d\s?[012]\b"),
        0.85,
    ),
    Rule(  # reaction to fire, M class: "classement M1"
        F.FIRE_RATING,
        re.compile(r"\b(?:classement|classé|classe)\s+M[0-4]\b", _I),
        0.8,
    ),
    Rule(  # fire reaction class under a fire heading: "Les menuiseries PVC sont M1 ou M2"
        F.FIRE_RATING,
        re.compile(r"(?<![/.])\bM[0-4]\b(?!\s*[.·]?\s*K\b|\s*/)"),  # not the unit "M2.K/W"
        0.7,
        context_requires=re.compile(r"\bfeu\b|incendie", _I),
    ),
    Rule(
        F.REGULATION,
        _DATED_TEXT,
        0.85,
        normalize=_date_text,
        # a copied list of dated texts: only its first item, the rest restate the
        # general regulations rather than bind the joinery
        before_excludes=_DATED_LINE_ABOVE,
        before_reach=400,
    ),
    Rule(
        F.REGULATION,
        re.compile(
            r"\b(?:RE\s?2020|RT\s?2012|RT\s+existant|réglementation\s+(?:incendie|parasismique|thermique)(?:\s+20\d\d)?|\bERP\b)",
            _I,
        ),
        0.85,
    ),
    Rule(  # the fire regulation's technical instructions and its façade rule, keyed with
        # the regulation's articles: "IT 249", "règle du C+D"
        F.REGULATION,
        re.compile(
            r"\bI\.?T\.?\s?2\d{2}\b|\b[Rr]ègle\s+(?:dite\s+)?(?:du\s+)?«?\s*C\s*\+\s*D\b\s*»?"
        ),
        0.8,
    ),
    Rule(  # an article of the fire regulation for public buildings: "article CO 48"
        F.REGULATION,
        re.compile(r"\bCO\s?\.?\s?\d{2,3}\b(?!\s*(?:%|ppm|mg|g\b|kg))"),
        0.7,
        context_requires=re.compile(
            r"\bERP\b|établissements?\s+recevant|incendie|\bsécurité\b|règlement|\barticles?\b", _I
        ),
    ),
    Rule(  # a dated text of a list that binds the joinery's thermal performance, which a key
        # keeps while it skips the list's other texts
        F.REGULATION,
        _DATED_TEXT,
        0.8,
        requires=re.compile(r"caractéristiques\s+thermiques|performances?\s+énergétiques?", _I),
        normalize=_date_text,
    ),
]
