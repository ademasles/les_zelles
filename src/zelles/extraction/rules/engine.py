"""Run the rules over a tender's chunks: context checks, one value per slot, cited values."""

from __future__ import annotations

import re
from collections.abc import Iterator

from zelles.domain.contents import contents_entries
from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    FIELD_CATALOG,
    Citation,
    Requirement,
    RequirementSource,
    RequirementStatus,
    SpecField,
)
from zelles.domain.validators import validate
from zelles.extraction.rules.base import (
    _BEFORE,
    _I,
    _SHUTTER_SUBJECT,
    F,
    Rule,
    lead_in,
    tolerant,
)
from zelles.extraction.rules.catalog import RULES
from zelles.retrieval.text import comparable

_SENTENCE_END = re.compile(r"(?<=[.;!?])(?<!\b[A-Z]\.)\s+(?=[A-ZÀ-Ÿ0-9])|\n")

# Sections that describe the existing building, not what the contractor must supply.
_EXISTING = re.compile(r"\bexistant(?:e?s)?\b|\bétat\s+des\s+lieux\b|\bconstat\b", _I)
_WORKS = re.compile(r"\bdépose|démolition|remplacement|travaux|reprise|adaptation|neuf", _I)

# Descriptive fields: one value per article and trigger word is enough
# ("persienne", "persienne)", "Persienne offrant..." are the same requirement).
# Free-text fields where a match inside a longer match of the same field is the same
# requirement read twice by two rules ("serrure" in "boîtier de serrure encastré", "44.2" in
# "vitrage feuilleté 44.2").
_NESTED_ONCE = frozenset({F.INSTALLATION, F.HARDWARE, F.AIR_INLETS, F.SAFETY_GLAZING})

_ONE_PER_ARTICLE = frozenset(
    {
        F.SHUTTERS,
        F.HARDWARE,
        F.AIR_INLETS,
        F.COLOR,
        F.FINISH,
        F.INSTALLATION,
        F.ACCESSIBILITY,
        F.PROFILE_SYSTEM,
        F.GLAZING_TYPE,
        F.SPACER,
        F.OPENING_TYPE,
        F.SAFETY_GLAZING,
    }
)

# Descriptive fields are not read from a reference list item ("- NF P 78-303 Verre feuilleté",
# "N.F. P 26 303 Crémone : caractéristiques") nor from a list of works outside the lot.
_DESCRIPTIVE = frozenset(
    {
        F.HARDWARE,
        F.SAFETY_GLAZING,
        F.GLAZING_TYPE,
        F.ACCESSIBILITY,
        F.FINISH,
        F.OPENING_TYPE,
        F.FRAME_MATERIAL,
        F.SHUTTERS,
        F.INSTALLATION,
        F.AIR_INLETS,
    }
)
# A standard's reference, and a value inside the title that follows it when a list of
# standards is read as one run-on sentence: "… NF DTU 36.5 (P20-201) de 2010 : Mise en
# œuvre … NF DTU 39 : Travaux de vitrerie". Two references in the window make it a list;
# a title starts with a capital, a requirement after a colon seldom does.
_STANDARD_REF = re.compile(
    r"(?:\bD\.?\s?T\.?\s?U\.?|\b(?:NF|XP|FD)(?:\s?(?:EN|ISO|DTU|[A-Z]))?|\bEN|\bISO)\s?\d[\d.\-/]*",
    _I,
)
_IN_LISTED_TITLE = re.compile(
    rf"(?:{_STANDARD_REF.pattern})(?:\s*\([^)]{{0,30}}\))?[^.;:\n]{{0,40}}:\s*"
    r"(?-i:[A-ZÀ-Ý])[^:;\n]{0,80}$",
    _I,
)
_TITLE_WINDOW = 200  # characters looked at for a listed standard's title
# ... or a title written before its standard: "Bois dans les fenêtres : NF EN 14220". A
# material read there is no frame's.
_TITLE_OF_REF = re.compile(rf"[^.;:\n]{{0,80}}:\s*(?:{_STANDARD_REF.pattern})", _I)
# A list of documents to hand over names products without requiring them; so do the
# welds and plates of metalwork (but a hinge "à platine" is a part).
_DOCUMENT_LIST = re.compile(
    r"fiches?\s+techniques|documents?\s+à\s+fournir|plans?\s+de\s+repérage|\bDOE\b|notices?\s+d|"
    r"soudures?|(?<!fiches\sà\s)(?<!fiche\sà\s)platines?",
    _I,
)
_REFERENCE_ITEM = re.compile(
    r"^\W*(?:NF\b|N\.\s?F\.|EN\s?\d|ISO\s?\d|D\.?\s?T\.?\s?U\b|[PBA]\s?\d{2}[.\-]\d)"
)
# A label that starts another statement after a value, on lines a PDF joined: "… de
# type X Dimensions approximatives : suivant plan de repérage".
_NEXT_LABEL = re.compile(r"\s[A-ZÀ-Ý][\w'’-]*(?:\s+[\w'’-]+){0,3}\s*:(?=\s|$)")
_EXCLUSION_LEAD = re.compile(
    r"\bne\s+(?:font|fait)\s+pas\s+partie\b|\bprestations?\s+exclues?\b|\bsont\s+exclus\b", _I
)
# Sentences about parts in general, their upkeep or works outside the joinery: no part spec
# ("ferrures de bonne qualité", "serrure livrée avec 3 clés", "remise en état des paumelles",
# "graissage des crémones"); the lot's temporary cylinders are a part it supplies.
_NO_PART_SPEC = re.compile(
    r"bonne\s+qualité|notoirement|livrée?s?\s+avec\s+(?:\d|trois|deux)\s+cl|remise\s+en\s+état|"
    r"\bgraiss(?:er|age)\b|\blubrifi(?:er|cation)\b|"
    r"\bmaintenance\s+(?:des?|du|annuelle|préventive|curative)\b|\bcontrats?\s+de\s+maintenance\b|"
    r"\bcontrôle,|voir\s+article|\btels?\s+que\b|\betc\b|(?<!cylindres\s)(?<!cylindre\s)provisoires?|clé\s+de\s+chantier|"
    r"[àa]\s+charge\s+du\s+lot|titulaire\s+du\s+(?:présent\s+)?lot|le\s+cas\s+échéant|quelconque\s+oubli|"
    r"sont\s+décrits|raccordements?\s+électriques|\bminium\b|dimensionn|\bnoeuds?\b|\bassemblages?\b|"
    r"portail|clôtures?|boîtes?\s+aux\s+lettres|angle\s+rentrant|<\s*50\s*N\b|"
    r"(?:située?s?|comprise)\s+entre\s+0",
    _I,
)
# Articles that frame the works rather than describe a product.
_NO_SPEC_HEADING = re.compile(
    r"objet\s+du\s+marché|limites?\s+de\s+prestations|installation\s+de\s+chantier|\blégende\b|"
    r"reconnaissance|\bétudes\b|vérification|structure\s+bois|pièces\s+métalliques|portes?\s+provisoires?",
    _I,
)
# A table-of-contents line: "3.6 Volets bois extérieurs ........ 36".
_CONTENTS_LINE = re.compile(r"\.{5,}|…{3,}")
_PART_FIELDS = frozenset({F.HARDWARE, F.SHUTTERS})
# A list led by another lot's name says what that lot supplies: "Le lot menuiseries
# intérieures :" (not "Le présent lot :").
_OTHER_LOT_LEAD = re.compile(
    r"^\s*(?:[-–•*]\s*)?(?:le\s+|au\s+|à\s+la\s+charge\s+du\s+)?lot\b"
    r"(?![^\n]*\b(?:présent|titulaire|nos|notre)\b)[^:\n]{1,60}:\s*$",
    _I,
)
# The handle's position is an accessibility rule, not a hardware spec.
_HANDLE_POSITION = re.compile(r"\bpositionn[ée]|\bréglementation|\bconformément", _I)
# A part as the subject of a general statement ("les ferrures seront dissimulées …", "le
# ferme-porte devra rester accessible", "les paumelles auront la force voulue") is no part
# spec; what it is made of still is ("les vis seront en inox").
_STATEMENT = re.compile(
    r"\b(?:ne\s+)?(?:(?:seront|sera)(?!\s+(?:en|de\s+type|du\s+type|réalisée?s?\s+en|fabriquée?s?\s+en)\b)"
    r"|devront|devra|doivent|doit|pourront|pourra|porteront|bénéficieront|comprendront"
    r"|auront|aura|permettront|permettra|assureront|assurera|resteront|restera|présenteront"
    r"|présentera|éviteront|évitera)\b",
    _I,
)
# A label that offers a choice the text after it settles: "c) Crémone ou bouton de tirage :".
_CHOICE = re.compile(r"\W*(?:[a-z]\s?[/)]\s*)?[^:;.\n]{2,60}\bou\b[^:;.\n]{1,60}", _I)
# A part the text says is supplied is a requirement even when named alone: "il sera
# prévu une crémone selon le nuancier".
_SUPPLIED = r"(?:mise?s?\s+en\s+(?:œ|oe)uvre|prévue?s?|fournie?s?|posée?s?)\s+(?:une?|des|deux)\s+"
# A part removed, put back or handed over is none to supply: "dépose des volets", "dépose /
# repose des stores", "remise des cylindres au maître d'ouvrage".
_REMOVED_BEFORE = re.compile(
    r"\b(?:dépose|repose|remise)s?(?:\s+en\s+place)?\s*(?:/\s*(?:dépose|repose)\s*)?"
    r"(?:(?:de\s+)?(?:l['’]|la|le|les|des|du|d['’])\s*)?(?:(?:anciens?|anciennes?)\s+)?$",
    _I,
)
# Nor is a part listed under a removal: "Dépose des accessoires : poignées, crémones", on
# its line or under a lead-in; "pose, après dépose des anciens châssis : …" lists a supply.
_REMOVAL_LIST = re.compile(
    r"(?:^|[.;]\s+)[-–•*\s]*(?:la\s+)?(?:dépose|démontage|enlèvement)\b[^.;:\n]{0,60}:[^.;:\n]*$",
    _I,
)
_REMOVAL_LEAD = re.compile(r"^[-–•*\s]*(?:la\s+)?(?:dépose|démontage|enlèvement)\b[^\n]*:\s*$", _I)


# Head words too generic to tell two values apart on their own: "volets battants" and
# "volets roulants", "pose en tunnel" and "pose en applique" are different requirements.
_GENERIC_HEADS = frozenset(
    {"volet", "pose", "posé", "posée", "ral"}  # "RAL 8004 ou … RAL 8003": two colours
    | {"lame"}  # two things said of a shutter's slats: "lames aluminium", "lames de 40 mm"
    | {"caisson"}  # a box's make apart from its access: "caisson étanche", "caisson visitable"
    | {"toile"}  # a cloth's make apart from its weight: "toile type Soltis", "toile 380 g/m²"
    | {"dan", "sur"}  # location items: "dans les coffres …", "dans les traverses …"
)
_FILLERS = frozenset({"en", "de", "du", "des", "la", "le", "les", "l", "d", "sur", "à", "par"})


def _slot_word(value: str) -> str:
    """The word that names a descriptive value within its article.

    Usually the first word, so that "persienne" and "Persienne offrant …" count
    once; when that word is a generic head, its first qualifier is added.
    """
    words: list[str] = [str(w).rstrip("s") for w in re.findall(r"\w+", value.lower())]
    if not words:
        return ""
    head = words[0]
    if head not in _GENERIC_HEADS:
        return head
    qualifier = next((w for w in words[1:] if w not in _FILLERS), "")
    return f"{head} {qualifier}".strip()


_THRESHOLD = re.compile(r"(?:profilés?\s+(?:de\s+)?)?seuil")  # a match's start, lowercased
# What makes a threshold an accessibility item: PMR words, or a step of a few centimetres.
_ACCESS_CONTEXT = re.compile(
    r"\bPMR\b|handicap|accessib|mobilité\s+réduite|\b[0-4](?:[.,]\d+)?\s*cm\b|ressaut"
    r"|plan\s+incliné",
    _I,
)
_THRESHOLD_WORD = re.compile(r"\bseuils?\b", _I)

# The context checks read words written without their accents too, as the rules do
# (a heading in capitals: "DEPOSE DES MENUISERIES EXISTANTES").
_EXISTING, _WORKS, _EXCLUSION_LEAD, _NO_PART_SPEC, _NO_SPEC_HEADING, _HANDLE_POSITION = map(
    tolerant,
    (_EXISTING, _WORKS, _EXCLUSION_LEAD, _NO_PART_SPEC, _NO_SPEC_HEADING, _HANDLE_POSITION),
)
_STATEMENT, _REMOVED_BEFORE, _DOCUMENT_LIST, _THRESHOLD, _ACCESS_CONTEXT = map(
    tolerant, (_STATEMENT, _REMOVED_BEFORE, _DOCUMENT_LIST, _THRESHOLD, _ACCESS_CONTEXT)
)
_REMOVAL_LIST, _REMOVAL_LEAD = map(tolerant, (_REMOVAL_LIST, _REMOVAL_LEAD))


def _excluded_spans(body: str) -> list[tuple[int, int]]:
    """Lines listed after "Ne font pas partie du présent lot :" up to the next lead-in line."""
    spans: list[tuple[int, int]] = []
    for lead in _EXCLUSION_LEAD.finditer(body):
        start = body.find("\n", lead.end())
        if start < 0:
            continue
        end = start
        for line in re.finditer(r"[^\n]*\n?", body[start + 1 :]):
            text = line.group(0).strip()
            if not text.startswith(("-", "•", "▪", "–", "o ")):  # the list ends with its items
                break
            end = start + 1 + line.end()
        spans.append((start, end))
    return spans


_BINDING_ANYWHERE_RULES = [
    r for r in RULES if r.field in {F.STANDARDS, F.CERTIFICATIONS, F.REGULATION}
]


def describes_existing(chunk: Chunk) -> bool:
    """True when the chunk sits under a heading about the existing building."""
    return any(_EXISTING.search(s) and not _WORKS.search(s) for s in chunk.section_path)


def sentences(text: str) -> Iterator[tuple[int, int]]:
    start = 0
    for m in _SENTENCE_END.finditer(text):
        yield start, m.start()
        start = m.end()
    yield start, len(text)


def _sentence_around(text: str, pos: int) -> str:
    for start, end in sentences(text):
        if start <= pos <= end:
            return text[start:end].strip()
    return text.strip()


def _own_statement(body: str, match: re.Match[str]) -> str:
    """A match's sentence up to a label that starts another statement after the match."""
    for start, end in sentences(body):
        if start <= match.start() <= end:
            label = _NEXT_LABEL.search(body, match.end(), end)
            return body[start : label.start() if label else end]
    return body


def _keep(
    rule: Rule,
    match: re.Match[str],
    *,
    body: str,
    sentence: str,
    headings: str,
    outside_lot: list[tuple[int, int]],
) -> bool:
    """Apply a rule's context checks to one match."""
    if rule.requires is not None and not rule.requires.search(sentence):
        return False
    if rule.excludes is not None and rule.excludes.search(sentence):
        return False
    if rule.context_requires is not None and not rule.context_requires.search(
        f"{sentence} {headings} {lead_in(body, match.start())}"  # a list item's lead-in too
    ):
        return False
    if rule.near_requires is not None and not rule.near_requires.search(
        " ".join([sentence, *headings.split(" > ")[-2:]])
    ):
        return False
    if rule.lead_requires is not None and not (
        rule.lead_requires.search(headings)
        or rule.lead_requires.search(lead_in(body, match.start()))
    ):
        return False
    before = body[max(0, match.start() - _BEFORE) : match.start()]
    if rule.before_excludes is not None and rule.before_excludes.search(
        body[max(0, match.start() - rule.before_reach) : match.start()]
        if rule.before_reach > _BEFORE
        else before
    ):
        return False
    if rule.before_requires is not None and not rule.before_requires.search(before):
        return False
    if rule.field in _PART_FIELDS and (
        _NO_PART_SPEC.search(sentence) or _NO_SPEC_HEADING.search(headings.rsplit(" > ", 1)[-1])
    ):
        return False
    line_start = body.rfind("\n", 0, match.start()) + 1
    line_end = body.find("\n", match.start())
    line = body[line_start : line_end if line_end >= 0 else len(body)]
    if rule.field in _PART_FIELDS and (
        _REMOVAL_LIST.search(body[line_start : match.start()])
        or _REMOVAL_LEAD.search(lead_in(body, match.start()))
        or _OTHER_LOT_LEAD.search(lead_in(body, match.start()))
    ):
        return False
    if rule.field in _DESCRIPTIVE and _CONTENTS_LINE.search(line):
        return False
    if rule.field in _PART_FIELDS and _in_choice(body, match):
        return False  # the choice is settled by the text after it
    window = body[max(0, match.start() - _TITLE_WINDOW) : match.start()]
    if (
        rule.field in _DESCRIPTIVE
        and _IN_LISTED_TITLE.search(window)
        and len(_STANDARD_REF.findall(window)) > 1
    ):
        return False  # a standard's title in a list, not a requirement
    if rule.field == F.FRAME_MATERIAL and _TITLE_OF_REF.match(body, match.end()):
        return False
    if rule.field in _DESCRIPTIVE and (
        _REFERENCE_ITEM.search(sentence)
        or (_DOCUMENT_LIST.search(sentence) and _DOCUMENT_LIST.search(_own_statement(body, match)))
        or any(a <= match.start() < b for a, b in outside_lot)
    ):
        return False
    word = match.group(0).lower()
    if rule.field == F.HARDWARE and word.startswith("poign") and _HANDLE_POSITION.search(sentence):
        return False  # the accessibility note on handle height, not a handle spec
    near = " ".join([sentence, *headings.split(" > ")[-2:]])
    if rule.field == F.HARDWARE and word.startswith("bras") and _SHUTTER_SUBJECT.search(near):
        return False  # the arms of a blind or an awning are the blind's, not a window's
    if rule.field == F.HARDWARE and _STATEMENT.search(match.group(0)):
        return False
    if rule.field in _PART_FIELDS and (
        _EXISTING.search(match.group(0)) or _REMOVED_BEFORE.search(before)
    ):
        return False  # a part already there is none to supply: "repose des stores existants"
    if rule.field == F.SAFETY_GLAZING and _glass_in_passing(body, match):
        return False
    # a threshold is an accessibility item only in a PMR context, said of it
    return not (
        rule.field == F.ACCESSIBILITY
        and _THRESHOLD.match(word) is not None
        and not _ACCESS_CONTEXT.search(f"{_threshold_share(body, match)} {headings}")
    )


# A glass named only as the subject of its conformity ("les vitrages feuilletés seront
# conformes aux normes …", "Verre trempé : dimensions conformes à la norme …"), or as a
# quoted term that a definition explains.
_CONFORMS_AFTER = re.compile(
    r"\w*\s*(?::\s*(?:[\w'’-]+\s+){0,2}|(?:seront|sera|sont|est|doivent|devront|doit|devra)"
    r"\s+(?:être\s+)?)?conformes?\s+(?:aux?|à)\b",
    re.IGNORECASE,
)
_QUOTE_BEFORE = re.compile(r"[\"«“]\s*$")
_QUOTE_AFTER = re.compile(r"\w*\s*[\"»”]")


def _glass_in_passing(body: str, match: re.Match[str]) -> bool:
    if any(c.isdigit() for c in match.group(0)):
        return False  # a make-up or a class is a requirement however it is said
    before = body[max(0, match.start() - 3) : match.start()]
    if _QUOTE_BEFORE.search(before) and _QUOTE_AFTER.match(body, match.end()):
        return True
    return _CONFORMS_AFTER.match(body, match.end()) is not None


def _threshold_share(body: str, match: re.Match[str]) -> str:
    """A threshold's own part of its sentence, up to the next threshold the sentence names.

    The first threshold keeps the words before it ("Accessibilité PMR : seuil plat"). In
    "seuil ou bavette en tôle 20/10, seuil plat accessible PMR" only the second one is the
    PMR threshold.
    """
    span = next(((a, b) for a, b in sentences(body) if a <= match.start() <= b), None)
    start, end = span if span is not None else (0, len(body))
    earlier = _THRESHOLD_WORD.search(body, start, match.start())
    later = _THRESHOLD_WORD.search(body, match.end(), end)
    return body[match.start() if earlier else start : later.start() if later else end]


def _in_choice(body: str, match: re.Match[str]) -> bool:
    """Whether a match lies in a label that offers a choice: "c) Crémone ou bouton de
    tirage :", alone on its line or run into the sentence after it when a PDF's lines
    come joined ("… : Il sera prévu …"); "Poignée ou béquille : en inox" is a spec."""
    colon = body.find(":", match.start())  # a window may have read the colon itself
    if colon < 0 or colon - match.end() > 60 or _ENDS.search(body, match.start(), colon):
        return False
    if not _LABEL_END.match(body, colon + 1):
        return False
    start = max(body.rfind(end, 0, match.start()) for end in ".;!?\n") + 1
    return _CHOICE.fullmatch(body[start:colon].strip()) is not None


_ENDS = re.compile(r"[.;!?\n]")
_LABEL_END = re.compile(r"[ \t]*(?:\n|$|(?-i:[A-ZÀ-ÖØ-Þ]))")


def _whole_words(body: str, match: re.Match[str]) -> str:
    """The match, finished to the end of its last word.

    Rules take a bounded window after a keyword ("5 chambres" + up to 50
    characters), which can stop mid-word: "type Gamme Con", "épaisseur 14/1".
    The value an estimator reads must not end on a fragment.
    """
    end = match.end()
    if end == match.start() or not _in_word(body, end - 1):
        return match.group(0)
    while end < len(body) and end - match.end() < 40 and _in_word(body, end):
        end += 1
    return body[match.start() : end]


def _in_word(body: str, at: int) -> bool:
    """Whether a character belongs to a word: a letter or a figure, a decimal mark ("1,8")
    or the stroke of a thickness in tenths of a millimetre ("14/10ème"), not the one
    between two standards ("NF P 85-530/540")."""
    char = body[at]
    if char.isalnum():
        return True
    if not (0 < at < len(body) - 1 and body[at - 1].isdigit() and body[at + 1].isdigit()):
        return False
    tenths = body[at + 1 : at + 3] == "10" and not body[at + 3 : at + 4].isdigit()
    return char in ".," or (char == "/" and tenths)


# Quotes around a word are typography, not part of the value ('crémone "pompier"').
_QUOTES = re.compile(r"[\"“”«»]")
# Known text-extraction artefacts, mended in the value (the citation keeps the source as read).
_OCR_FIXES = ((re.compile(r"\bmanceuvre", _I), "manœuvre"),)


def _clean(text: str) -> str:
    """A value as an estimator reads it: one space between words, no quotes, no OCR slips."""
    for slip, fix in _OCR_FIXES:
        text = slip.sub(fix, text)
    return " ".join(_QUOTES.sub(" ", text).split()).rstrip(" ,;:")


def _value_of(rule: Rule, body: str, match: re.Match[str]) -> str:
    """The value a match gives, in its rule's form, ended on whole words and parts."""
    whole = _whole_words(body, match)
    tail = whole[len(match.group(0)) :]  # the rest of a word the rule's window cut
    if rule.normalize is None:
        value = _clean(whole)
    else:
        value = rule.normalize(match)
        if tail and rule.field in _DESCRIPTIVE and _clean(match.group(0)).endswith(_clean(value)):
            value = _clean(value + tail)  # a group read to the end of the match
    if rule.field == F.HARDWARE and _CHOICE_CLAUSE.search(value):
        value = _set_choice_left(value, body, match.start())
    if rule.field not in _DESCRIPTIVE:
        return value
    return _whole_parts(value, body[match.end() + len(tail) :], cut=bool(tail))


# A choice said after a set's listed parts is the set's ("… comprenant béquille, cylindre
# et bouton, modèle au choix …"), not its last part's; a part named alone keeps its own.
_CHOICE_CLAUSE = re.compile(r",[^,]*\bchoix\b[^,]*$", re.IGNORECASE)
_SET_LIST = re.compile(r"\b(?:comprenant|compos[ée]e?s?\s+d|constitu[ée]e?s?\s+d)", re.IGNORECASE)


def _set_choice_left(value: str, body: str, start: int) -> str:
    """A part listed in a set, without the set's choice."""
    opens = max((m.end() for m in _SENTENCE_END.finditer(body, 0, start)), default=0)
    if _SET_LIST.search(body, opens, start):
        return _CHOICE_CLAUSE.sub("", value)
    return value


def _whole_parts(value: str, after: str, *, cut: bool) -> str:
    """End a descriptive value on a whole part.

    A value its window cut inside a word drops the lone word after its last comma
    ("… fermée en haut, g" reads "… fermée en haut"), and no value ends inside a bracket:
    one that closes a few words on is finished, else the value stops before it. A value
    cut before its measure takes it ("… à partir de" + "1,50 m", "… de 1,50" + "m"), and
    one cut after a linking word or a dash ends before it ("… 1,50 m de" reads "… 1,50 m"). One that
    runs into the next statement ends before it ("… des châssis : les poignées seront").
    """
    if (open_end := _OPEN_MEASURE.search(value)) is not None:
        rest = _UNIT_AFTER if open_end.group(0)[-1].isdigit() else _MEASURE_AFTER
        if (measure := rest.match(after)) is not None:
            value, after = _clean(value + after[: measure.end()]), after[measure.end() :]
    value = _DANGLING.sub("", value) or value
    value = _STATED_TAIL.sub("", value) or value
    head, comma, last = value.rpartition(",")
    if cut and comma and head.strip() and len(last.split()) <= 1:
        value, after = head.rstrip(" ,;:"), ""
    opened: list[int] = []
    for at, char in enumerate(value):
        if char == "(":
            opened.append(at)
        elif char == ")" and opened:
            opened.pop()
    if not opened:
        return value
    closing = _CLOSING.match(after)
    if closing and len(opened) == 1:
        return re.sub(r"\s+\)$", ")", _clean(f"{value} {closing.group(0)}"))
    return value[: opened[0]].rstrip(" ,;:-–") or value


# The end of a bracket a value was cut inside: "(gamme du fabricant" + " retenu)".
_CLOSING = re.compile(r"[^.;()\n]{0,60}\)")
# A value that ends on the word before a measure, or on a figure without its unit.
_OPEN_MEASURE = re.compile(
    r"(?:\b(?:de|d['’]|à|jusqu['’]\s*à|partir\s+de|au-delà\s+de)|(?<![\w.,])\d+(?:[.,]\d+)?)$",
    re.IGNORECASE,
)
_UNIT_AFTER = re.compile(r"\s*(?:mm|cm|ml|m|kg|daN)\b")
_DANGLING = re.compile(
    r"(?:\s+(?:à\s+partir\s+de|au-delà\s+de|jusqu['’]\s*à|de|d['’]|du|des|à|au|aux|en|par|pour|"
    r"sur|avec|et|ou)|\s+[-–])+$",
    re.IGNORECASE,
)
_MEASURE_AFTER = re.compile(r"\s*\d+(?:[.,]\d+)?\s*(?:mm|cm|ml|m|kg|daN)\b")
# A clause after a colon or a comma that ends on its verb starts the next statement.
_STATED_TAIL = re.compile(
    r"\s*[:,]\s*[^:,]*?\b(?:seront|sera|sont|doivent|devront|doit|devra|pourront|pourra)$",
    re.IGNORECASE,
)


def extract_with_rules(chunks: list[Chunk]) -> list[Requirement]:
    """Run every rule over every chunk and return cited requirements."""
    found: dict[tuple[str, str, str], Requirement] = {}
    per_slot: dict[tuple[SpecField, str], list[tuple[str, str, str]]] = {}
    headed: set[tuple[str, str, str]] = set()  # values read from a heading line
    contents = contents_entries(chunks)
    for index, chunk in enumerate(chunks):
        if index in contents:
            continue
        # the values kept in this chunk and where they were read, so a value inside a
        # longer one of its field is not repeated
        spans: list[_Span] = []
        # A chapter on the existing building describes what is there, so its values are
        # not requirements; the standards and rules it cites still bind the works.
        rules = _BINDING_ANYWHERE_RULES if describes_existing(chunk) else RULES
        body = chunk.text
        # The heading line is context, not a requirement ("4.1 Volets roulants").
        skip = len(chunk.heading) if chunk.heading and body.startswith(chunk.heading) else 0
        headings = " > ".join(chunk.section_path)
        outside_lot = _excluded_spans(body)
        for rule in rules:
            if rule.heading_excludes is not None and rule.heading_excludes.search(headings):
                continue
            if rule.heading_requires is not None and not rule.heading_requires.search(headings):
                continue
            for match in rule.pattern.finditer(body):
                in_heading = match.start() < skip
                if (in_heading and not (rule.in_heading or rule.heading_only)) or (
                    rule.heading_only and not in_heading
                ):
                    continue
                sentence = _sentence_around(body, match.start())
                if not _keep(
                    rule,
                    match,
                    body=body,
                    sentence=sentence,
                    headings=headings,
                    outside_lot=outside_lot,
                ):
                    continue
                value = _value_of(rule, body, match)
                if len(value.split()) < rule.min_words:
                    continue
                check = validate(rule.field, value)
                if not check.ok:
                    continue
                req = Requirement(
                    field=rule.field,
                    value=check.normalized or value,
                    numeric_value=check.numeric_value,
                    unit=FIELD_CATALOG[rule.field].unit,
                    comparator=check.comparator,
                    scope=chunk.scope,
                    citation=Citation(
                        chunk_id=chunk.id,
                        quote=sentence,
                        page=chunk.page_at(match.start()),
                        locator=chunk.locator(),
                        match_score=1.0,
                    ),
                    source=RequirementSource.RULES,
                    status=RequirementStatus.VERIFIED,
                    confidence=rule.confidence,
                    rule=rule.name,
                )
                key = req.dedupe_key()
                if rule.said is not None:  # its wordings that say the same are one
                    key = (key[0], comparable(rule.said(value)), key[2])
                start, end = match.span()
                once = rule.field in _NESTED_ONCE or rule.inside_once
                if once and _inside(spans, rule.field, start, end):
                    continue  # "compribande" inside "calfeutrement par compribande"
                if rule.field in _ONE_PER_ARTICLE and rule.said is None:
                    slot = (rule.field, f"{chunk.id}:{_slot_word(value)}")
                    kept = per_slot[slot] = [k for k in per_slot.get(slot, []) if k in found]
                    if not _take_slot(kept, key, req, found, headed, in_heading=in_heading):
                        continue
                _drop_nested(spans, found, (rule.field, start, end), chunk.id)
                spans.append((rule.field, start, end, key, once))
                first = found.setdefault(key, req)
                quoted = [first.citation.quote if first.citation else "", *first.also_quoted]
                if sentence not in quoted:  # "- Portes : A*3 E*7B V*A3" said again
                    first.also_quoted.append(sentence)
    return _drop_component_said_fuller(
        _drop_said_fuller(
            _drop_repeated_standards(_drop_bare_parts(_drop_said_by_others(list(found.values()))))
        )
    )


# a kept value: its field, where it was read, its key, and whether a longer value drops it
_Span = tuple[SpecField, int, int, tuple[str, str, str], bool]


def _inside(spans: list[_Span], field: SpecField, start: int, end: int) -> bool:
    """Whether a longer value of the field kept in the chunk already says this one."""
    return any(f == field and a <= start and end <= b for f, a, b, _, _ in spans)


def _drop_nested(
    spans: list[_Span],
    found: dict[tuple[str, str, str], Requirement],
    read: tuple[SpecField, int, int],
    chunk_id: str,
) -> None:
    """Drop the values a longer value now says, where their rule reads them once."""
    field, start, end = read
    for f, a, b, inner, once in spans:
        mine = found.get(inner)
        cited = mine.citation if mine else None
        if once and f == field and start <= a and b <= end and cited and cited.chunk_id == chunk_id:
            del found[inner]


def _take_slot(
    kept: list[tuple[str, str, str]],
    key: tuple[str, str, str],
    req: Requirement,
    found: dict[tuple[str, str, str], Requirement],
    headed: set[tuple[str, str, str]],
    *,
    in_heading: bool,
) -> bool:
    """Whether a value takes its part's place in the article, dropping the one it betters.

    The most informative value of a part is kept, but a value read from the heading line
    never displaces one read in the body: the heading names what the body describes.
    """
    same = next((k for k in kept if _same_part(found[k], req)), None)
    if same is not None:
        if (in_heading and same not in headed) or (
            _informative(req) <= _informative(found[same]) and (same in headed) == in_heading
        ):
            return False
        del found[same]
        kept.remove(same)
    if key not in found:
        kept.append(key)
        if in_heading:
            headed.add(key)
        else:
            headed.discard(key)
    return True


# What makes an installation value specific: a size, a material, a sealant.
_INSTALL_DETAIL = tolerant(
    re.compile(
        r"\d|\balu|acier|galva|inox|\bpvc\b|\bbois\b|tôle|zinc|cuivre|plomb|laiton|élastom|silicon|"
        r"polyur|acryl|epdm|butyl|mastic|mousse|bande|compri",
        _I,
    )
)


# Hardware parts, openings and safety glass that share a name are told apart by what
# follows it ("poignée de tirage", "poignée de manœuvre"; "châssis fixe", "châssis de
# désenfumage"; "feuilleté 2 faces", "feuilleté face extérieure"); one is the other read
# again only when it repeats the other's start ("poignée", "poignée de tirage en inox").
_DISTINCT_PARTS = frozenset({F.HARDWARE, F.OPENING_TYPE, F.SAFETY_GLAZING})


def _same_part(kept: Requirement, new: Requirement) -> bool:
    """Whether two values of one slot word in an article are one requirement."""
    if new.field not in _DISTINCT_PARTS:
        return True
    a, b = comparable(kept.value), comparable(new.value)
    short, long = sorted((a, b), key=len)
    return long == short or long.startswith(short + " ")


def _informative(req: Requirement) -> tuple[bool, int]:
    """How much a value says: an installation value naming a material or size, or a
    threshold naming what makes it accessible ("Seuil PMR"), first; then length."""
    if req.field == F.INSTALLATION:
        specific = bool(_INSTALL_DETAIL.search(req.value))
    elif req.field == F.ACCESSIBILITY:
        value = req.value.lower()
        specific = bool(_THRESHOLD.match(value) and _ACCESS_CONTEXT.search(value))
    else:
        specific = False
    return specific, len(req.value)


# The rules that tell what a value says in one wording, by the name their values carry.
_SAYING = {rule.name: rule.said for rule in RULES if rule.said is not None}


def _drop_said_by_others(reqs: list[Requirement]) -> list[Requirement]:
    """Drop a value that another value of its field and scope says in full, where their
    rule tells what a value says: "coloris au choix de l'architecte" beside "Teinte RAL au
    choix de l'architecte", which says it with its RAL range."""
    said = {
        id(req): comparable(saying(req.value))
        for req in reqs
        if (saying := _SAYING.get(req.rule or "")) is not None
    }
    return [
        req
        for req in reqs
        if id(req) not in said
        or not any(
            id(other) in said
            and other.field == req.field
            and other.scope == req.scope
            and said[id(other)] != said[id(req)]
            and re.search(rf"(?<!\S){re.escape(said[id(req)])}(?!\S)", said[id(other)])
            for other in reqs
        )
    ]


def _drop_bare_parts(reqs: list[Requirement]) -> list[Requirement]:
    """Drop a bare hardware name ("serrures") from an article that describes its parts.

    An article that specifies "serrure à larder 3 points" names other parts in
    passing ("gâches", "poignée"); the bare word adds no requirement there, unless the
    text says the part is supplied ("il sera prévu une crémone"). A device named by a
    compound word ("ferme-porte", "anti-pince-doigts") is no bare name, unless the tender
    describes it at more length elsewhere ("ferme-porte à bras compas") or the word is a
    maker's name in capitals.
    """
    longer = [
        r
        for r in reqs
        if r.field == F.HARDWARE and r.citation is not None and len(r.value.split()) > 1
    ]
    described = {r.citation.chunk_id for r in longer if r.citation is not None}
    said = [comparable(r.value) for r in longer]

    def bare(value: str) -> bool:
        if "-" not in value or value.isupper():
            return True
        word = re.compile(rf"(?<!\w){re.escape(comparable(value))}(?!\w)")
        return any(word.search(other) for other in said)

    return [
        r
        for r in reqs
        if not (
            r.field == F.HARDWARE
            and r.citation is not None
            and len(r.value.split()) == 1
            and r.citation.chunk_id in described
            and bare(r.value)
            and not re.search(rf"{_SUPPLIED}{re.escape(r.value)}\b", r.citation.quote, _I)
        )
    ]


# What a value's fuller wording adds, by field: a finish label's class or where the
# coating is done, the body that issues a technical assessment; and what it puts before:
# the AFNOR prefix of a standard or a mark.
_SAID_MORE = {
    F.FINISH: re.compile(r"(?:\s+(?:seaside|classe?\s+\d|d'\s*usine|en\s+usine))+"),
    F.CERTIFICATIONS: re.compile(r"\s+du\s+cstb"),
}
_SAID_BEFORE = {F.STANDARDS: "nf ", F.CERTIFICATIONS: "nf "}


def _drop_said_fuller(reqs: list[Requirement]) -> list[Requirement]:
    """Drop a value that the tender says elsewhere in full: "Qualicoat" beside
    "Qualicoat classe 2", "thermolaqué" beside "thermolaqué d'usine", "Avis Technique"
    beside "Avis Technique du CSTB", "DTU 36.5" beside "NF DTU 36.5"."""

    def said(value: str) -> str:
        return re.sub(r"^label\s+", "", comparable(value))

    told = {
        field: {said(r.value) for r in reqs if r.field == field}
        for field in {*_SAID_MORE, *_SAID_BEFORE}
    }

    def fuller_elsewhere(req: Requirement) -> bool:
        mine, others = said(req.value), told.get(req.field, set())
        if (prefix := _SAID_BEFORE.get(req.field)) is not None and prefix + mine in others:
            return True
        more = _SAID_MORE.get(req.field)
        return more is not None and any(
            other.startswith(mine) and more.fullmatch(other[len(mine) :]) is not None
            for other in others
        )

    return [r for r in reqs if not fuller_elsewhere(r)]


# A shutter's component, which the tender describes once however many shutters it has.
_COMPONENT_HEAD = re.compile(
    r"^(?:(?:le|la|les|l')\s+)?(?:moteurs?|motorisations?|coffres?|caissons?|lames?|coulisses?|"
    r"tabliers?|treuils?|man(?:œ|oe)uvres?|commandes?)\b"
)


def _drop_component_said_fuller(reqs: list[Requirement]) -> list[Requirement]:
    """Drop a shutter component that the tender describes elsewhere at more length:
    "moteur électrique" beside "moteur électrique à couple motoréducteur"."""
    said = {comparable(r.value) for r in reqs if r.field == F.SHUTTERS}

    def fuller_elsewhere(value: str) -> bool:
        mine = comparable(value)
        return _COMPONENT_HEAD.match(mine) is not None and any(
            other.startswith(f"{mine} ") or other.startswith(f"{mine},") for other in said
        )

    return [r for r in reqs if not (r.field == F.SHUTTERS and fuller_elsewhere(r.value))]


def _drop_repeated_standards(reqs: list[Requirement]) -> list[Requirement]:
    """Drop a code that a longer code in the same sentence already states.

    A reference list repeats the code in its title ("NF DTU 34.5 P2 - DTU 34.5
    Travaux de bâtiment"): the bare repeat is the same standard, not another one.
    """
    by_sentence: dict[tuple[str, str], list[Requirement]] = {}
    for req in reqs:
        if req.field == F.STANDARDS and req.citation is not None:
            by_sentence.setdefault((req.citation.chunk_id, req.citation.quote), []).append(req)
    dropped: set[int] = set()
    for group in by_sentence.values():
        for req in group:
            short = re.compile(rf"(?<!\S){re.escape(comparable(req.value))}(?!\S)")
            if any(
                other is not req
                and len(comparable(other.value)) > len(comparable(req.value))
                and short.search(comparable(other.value))
                for other in group
            ):
                dropped.add(id(req))
    return [req for req in reqs if id(req) not in dropped]
