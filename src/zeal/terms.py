"""The consultation rules (RC) and the contract terms (CCAP, AE) of a tender: when the offer
is due, whether the site visit is mandatory, how offers are judged, what qualifications and
variants are asked for, how long the works last, the delay penalty, the price form.

Each term is read by patterns from a passage and keeps that passage, its page and its file:
the reader quotes, it never makes up a term. A term the documents do not give is missing, not
guessed; two documents giving different values both show."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from zeal.ingest.dce import kind_of_name, lot_numbers, lots_of, newer_issues
from zeal.ingest.parsers import docx_to_pdf, parse_document

if TYPE_CHECKING:
    from zeal.config import Settings
    from zeal.storage.workspace import Workspace

# Where each term is looked for first: the rules for the consultation, the contract for the
# works. The other documents are read too, behind.
RC_FIELDS = (
    "place",
    "deadline",
    "visit",
    "criteria",
    "qualifications",
    "variants",
    "options",
    "validity",
)
CONTRACT_FIELDS = ("duration", "preparation", "penalty", "price", "retention")
FIELDS = RC_FIELDS + CONTRACT_FIELDS
KINDS = ("rc", "ccap", "ae")

_QUOTE_CHARS = 320


@dataclass
class Term:
    """One term as a passage gives it. `code` is a fixed answer (mandatory, not allowed,
    revisable…), `amount` and `unit` a figure, `text` what is read word for word (a date,
    criteria and weights, qualification codes)."""

    field: str
    quote: str
    document: str
    kind: str
    page: int | None = None
    code: str | None = None
    amount: float | None = None
    unit: str | None = None
    text: str | None = None
    lot: str | None = None  # "joinery" or "other" when its passage names a lot
    earlier: bool = False  # from a piece the folder also holds in a later issue

    @property
    def value(self) -> tuple[Any, ...]:
        if self.field == "visit":  # a visit told with its day and without it is one answer
            return (self.code,)
        return (self.code, self.amount, self.unit, self.text)


@dataclass
class Terms:
    """Every term found, by field, the first from the document it is looked for in first;
    the files read, and those that gave no text (scans without OCR, damaged files)."""

    fields: dict[str, list[Term]] = field(default_factory=dict)
    read: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "fields": {k: [asdict(t) for t in v] for k, v in self.fields.items()},
            "read": self.read,
            "unread": self.unread,
        }


# --------------------------------------------------------------------------- text


def _fold(text: str) -> str:
    """Lower case without accents, one character for one, so a match's place in the folded
    text is its place in the original."""
    out = []
    for c in text:
        base = unicodedata.normalize("NFD", c)[0] if c else c
        out.append(base.lower()[0] if base else c)
    return "".join(out).replace("’", "'").replace(" ", " ")


def _clean(text: str) -> tuple[str, list[int]]:
    """The text on one line, and where a line ended a sentence, a heading or a list item:
    a line that ends with a stop, or after which a new one starts with a capital, a number
    or a dash. A line cut in the middle of a sentence is joined back."""
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.replace("\u00a0", " ").splitlines()]
    lines = [line for line in lines if line]
    out: list[str] = []
    breaks: list[int] = []
    at = 0
    for i, line in enumerate(lines):
        if i:
            previous = lines[i - 1]
            if previous[-1] in ".:;!?" or re.match(r"[A-ZÀ-Ý0-9\-–•*]", line):
                breaks.append(at + 1)
            out.append(" ")
            at += 1
        out.append(line)
        at += len(line)
    return "".join(out), breaks


def _quote(text: str, breaks: Sequence[int], start: int, end: int) -> str:
    """The sentence or lines around a match, cut to a readable length."""
    stops = [i + 2 for i in (text.rfind(". ", 0, start), text.rfind(" ; ", 0, start)) if i >= 0]
    left = max([0, *stops, *(b for b in breaks if b <= start)])
    begin = max(left, start - 160)
    after = [i + 1 for i in (text.find(". ", end),) if i >= 0]
    right = min([len(text), *after, *(b - 1 for b in breaks if b > end)])
    stop = min(max(right, end), max(end, begin + _QUOTE_CHARS))
    quote = text[begin:stop].strip()
    return ("…" if begin > left else "") + quote + ("…" if stop < right else "")


_MONTHS = {
    "janvier": 1,
    "fevrier": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
}
_DATE = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:er)?\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4}|\d{2})(?!\d)|"
    r"(?<!\d)(\d{1,2})\s*(?:er)?\s+(" + "|".join(_MONTHS) + r")\s+(\d{4})"
)
# a day given without its year, as a visit's often is: "le mardi 12 janvier", "le 12/01"
_DAY = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:er)?\s+(" + "|".join(_MONTHS) + r")(?!\s*\d)|"
    r"\ble (?:(?:lun|mar|mercre|jeu|vendre|same)di |dimanche )?(\d{1,2})\s*/\s*(\d{1,2})(?![/\d])"
)
# a list of lots is not a date: "lots 01-02-04"
_LOTS_BEFORE = re.compile(r"lots?\s*(?:n\s*°|n°|no\.?)?\s*$")
_TIME = re.compile(r"(?<!\d)(\d{1,2})\s*(?:h|heures?|:)\s*(\d{2})?(?!\d)")
# a number of months, weeks or days, in figures or words: "8 mois", "trois (3) mois", "d'un
# mois", "(15) jours"
_NUMBER_WORDS = {
    "quatre-vingt-dix": 90,
    "quarante-cinq": 45,
    "dix-huit": 18,
    "soixante": 60,
    "quarante": 40,
    "trente": 30,
    "vingt": 20,
    "quinze": 15,
    "douze": 12,
    "onze": 11,
    "dix": 10,
    "neuf": 9,
    "huit": 8,
    "sept": 7,
    "six": 6,
    "cinq": 5,
    "quatre": 4,
    "trois": 3,
    "deux": 2,
    "une": 1,
    "un": 1,
}
_NUMBER = r"(\d{1,3}|" + "|".join(_NUMBER_WORDS) + r")"
_DURATION = re.compile(
    rf"(?<![\w-]){_NUMBER}\)?\s*(?:\(\s*(\d{{1,3}}|[a-z-]+)\s*\)\s*)?(mois|semaines?|jours?)"
    r"(?![a-z])"
)
_UNITS = {
    "mois": "months",
    "semaine": "weeks",
    "semaines": "weeks",
    "jour": "days",
    "jours": "days",
}


def _day(found: re.Match[str]) -> str | None:
    """A day without its year, "--MM-DD" as ISO 8601 writes it."""
    if found.group(1):
        day, month = int(found.group(1)), _MONTHS[found.group(2)]
    else:
        day, month = int(found.group(3)), int(found.group(4))
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    return f"--{month:02d}-{day:02d}"


def _date(found: re.Match[str]) -> str | None:
    if found.group(1):
        if found.group(3) and len(found.group(3)) == 2 and "-" in found.group(0):
            return None  # "01-02-04" lists lots or articles far more often than a date
        day, month, year = int(found.group(1)), int(found.group(2)), int(found.group(3))
    else:
        day, month, year = int(found.group(4)), _MONTHS[found.group(5)], int(found.group(6))
    year += 2000 if year < 100 else 0
    if not (1 <= day <= 31 and 1 <= month <= 12 and 2000 <= year <= 2100):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


# --------------------------------------------------------------------------- readers

Reader = Callable[[str, str], Iterable[tuple[int, int, dict[str, Any]]]]


def _deadline(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    anchor = re.compile(
        r"dates? (?:et heures? )?limites? (?:de |d')?(?:la )?(?:remise|reception|depot|"
        r"presentation)|(?:remise|reception|depot) des (?:offres|plis)[^.]{0,60}?au plus tard"
    )
    for a in anchor.finditer(folded):
        window = folded[a.end() : a.end() + 220]
        date = _DATE.search(window)
        if not date or not (day := _date(date)):
            continue
        after = window[date.end() : date.end() + 40]
        time = _TIME.search(after)
        when = day
        if time and int(time.group(1)) < 24:
            when += f" {int(time.group(1)):02d}:{time.group(2) or '00'}"
        yield a.start(), a.end() + date.end() + (time.end() if time else 0), {"text": when}


# what names the site visit: "visite des lieux", "visite du chantier", "cette visite"
_VISIT = re.compile(
    r"visites? (?:du site|des lieux|sur (?:le |les )?(?:site|lieux)|de site|prealable|"
    r"du chantier|des locaux|des batiments|de l'ouvrage|des ouvrages|des installations)"
    r"|(?:pas de|aucune) visite|cette visite|la visite (?=(?:est|sera|n'est|reste|aura)\b)"
)
# its answers, read together so "non obligatoire" is one answer, not two
_VISIT_ANSWER = re.compile(
    r"(?P<none>(?:pas de|aucune) visite|sans objet)|"
    r"(?P<optional>(?:non|pas|nullement) obligatoire\w*|facultati\w*|conseill\w*|"
    r"recommand\w*|libre|souhait\w*|possible)|"
    r"(?P<mandatory>obligatoire\w*)"
)
# a table cell that says there is none: "Visite du site | Sans", the next cell after it
_VISIT_NONE_CELL = re.compile(r"\s*[:\-–]?\s*(?i:sans|n[ée]ant)(?=\s*$|\s*[.;|]|\s+[A-Z0-9])")
# where the lines about a visit stop: a numbered heading or the next article
_NEXT_HEADING = re.compile(r" (?:article|chapitre) \d| \d+(?:\.\d+)+ [a-z]| [ivx]{1,4} ?[-–.] ")
_OTHER_LOTS = re.compile(r"(?:les |tous les )?autres(?: lots)?|reste des lots")
_VISIT_REACH = 400
_OTHERS_REACH = 1500  # how far above "the other lots" the lots their clause sets apart are


# other trades named in words: "obligatoire pour les lots gros œuvre et électricité"
_OTHER_TRADES = re.compile(
    r"gros[- ](?:oe|œ)uvre|electricit\w*|plomberie|chauffage|\bcvc\b|ventilation|peinture|"
    r"charpente|couverture|etancheite|platrerie|cloisons?|doublages?|carrelage|faience|"
    r"revetements? de sols?|\bvrd\b|terrassements?|demolition|desamiantage|ascenseurs?|"
    r"menuiseries? interieures?|espaces verts|courants? faibles?|ravalement|isolation|"
    r"maconnerie|voirie|reseaux divers"
)


# a clause for other trades it names: "pour les lots gros œuvre, terrassement et VRD"
_TRADES_FOR = re.compile(
    rf"(?:lots?|corps d'etats?|entreprises?|titulaires?)\b[^.;]{{0,40}}?(?:{_OTHER_TRADES.pattern})"
)


def _visit_lots(near: str, said: re.Match[str], before: int, after: int) -> dict[str, Any]:
    """The lots one of a clause's answers is for, when the clause gives each lot its own:
    "obligatoire pour les lots 1 et 2, facultative pour les autres"."""
    following = near[said.end() : after]
    # the words right after the answer are its own; after a comma they open the next one's
    lead = following if re.match(r"\s*(?:pour|aux?)\b", following) else near[before : said.start()]
    if (named := _LOT_SAID.search(lead)) and lots_of(lot_numbers(named.group(1))):
        return {"_lots": lots_of(lot_numbers(named.group(1)))}
    if _OTHER_LOTS.search(lead):
        return {"_others": True}
    if _JOINERY_SAID.search(lead):
        return {"_lot": "joinery"}
    if _OTHER_TRADES.search(lead):
        return {"_lot": "other"}
    return {}


def _opens(folded: str, start: int, at: int, end: int, after: int) -> bool:
    """Whether the words that name a visit head what follows, as a title does: they open
    their clause ("Article 6 - Visite des lieux", "Une visite du site est prévue.") or
    close it ("… 6.2 Visite des lieux."), rather than sit inside a sentence about
    something else."""
    lead = [w for w in folded[start:at].split() if any(c.isalpha() for c in w)]
    return len(lead) <= 3 or not folded[after:end].strip(" .:;-–")


def _the_others(folded: str, at: int, said: re.Match[str]) -> dict[str, Any]:
    """Whose a visit answer said "for the other lots" is: the lots an earlier visit clause
    of the same part named with another answer, a few sentences above ("obligatoire pour
    les lots gros œuvre et VRD. … Pour les autres lots, compte tenu de …, la visite du
    site est facultative")."""
    opening = max(0, at - 300, folded.rfind(" ; ", 0, at) + 1, folded.rfind(". ", 0, at) + 2)
    if not _OTHER_LOTS.search(folded, opening, min(at, said.start())):
        return {}
    code = said.lastgroup
    window = folded[max(0, opening - _OTHERS_REACH) : opening]
    if heading := list(_NEXT_HEADING.finditer(window)):
        window = window[heading[-1].end() :]
    for a in reversed(list(_VISIT.finditer(window))):
        stops = [i for i in (window.find(". ", a.end()), window.find(" ; ", a.end())) if i >= 0]
        clause = window[window.rfind(". ", 0, a.start()) + 1 : min([len(window), *stops])]
        their = _VISIT_ANSWER.search(clause)
        if not their or their.lastgroup == code or _JOINERY_SAID.search(clause):
            continue
        if numbers := _LOT_SAID.search(clause):
            return {"_others": lots_of(lot_numbers(numbers.group(1)))}
        if _TRADES_FOR.search(clause):
            return {"_lot": "joinery"}  # the other trades are named: ours is among the rest
    return {}


def _visit(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    for a in _VISIT.finditer(folded):
        if a.group(0).startswith(("pas de", "aucune")):
            yield a.start(), a.end(), {"code": "none"}
            continue
        if _VISIT_NONE_CELL.match(text, a.end()):
            yield a.start(), a.end() + 6, {"code": "none"}
            continue
        # from the start of its sentence or clause, as far back as a short lead
        start = max(
            0,
            a.start() - 80,
            folded.rfind(" ; ", 0, a.start()) + 1,
            folded.rfind(". ", 0, a.start()) + 2,
        )
        stop = min(len(folded), a.end() + _VISIT_REACH)
        if heading := _NEXT_HEADING.search(folded, a.end(), stop):
            stop = heading.start()
        # the sentence or clause: "… obligatoire ; pour le lot 5, facultative" says two
        cut = [i for i in (folded.find(". ", a.end()), folded.find(" ; ", a.end())) if i >= 0]
        end = min([stop, *cut])
        answers = list(_VISIT_ANSWER.finditer(folded, start, end))
        if not answers and _opens(folded, start, a.start(), end, a.end()):
            # a heading, then the lines that answer: read on to the next heading (not from a
            # sentence that only names the visit: "l'attestation remise lors de la visite")
            answers = list(_VISIT_ANSWER.finditer(folded, a.end(), stop))[:1]
            end = answers[0].end() if answers else end
        if not answers:
            continue
        each = []
        if len({m.lastgroup for m in answers}) > 1:
            for i, said in enumerate(answers):
                before = answers[i - 1].end() if i else start
                after = answers[i + 1].start() if i + 1 < len(answers) else end
                each.append((said, _visit_lots(folded, said, before, after)))
        if any(lots for _, lots in each):
            # one clause, an answer per lot: each answer with the lots its words name, "the
            # other lots" being those its other answers name
            named = set().union(*(lots.get("_lots", set()) for _, lots in each))
            trades = {lots.get("_lot") for _, lots in each}
            for said, lots in each:
                found: dict[str, Any] = {"code": said.lastgroup}
                if "_lots" in lots:
                    found["_lots"] = lots["_lots"]
                elif "_lot" in lots:
                    found["_lot"] = lots["_lot"]
                elif lots.get("_others") and named:
                    found["_others"] = named
                elif lots.get("_others") and "other" in trades and "joinery" not in trades:
                    found["_lot"] = "joinery"  # the other trades are named: ours is the rest
                if said.lastgroup != "none" and (when := _visit_date(folded, a.end())):
                    found["text"] = when[0]
                yield min(a.start(), said.start()), max(a.end(), said.end()), found
            continue
        # the answer closest after the words that name the visit, else the closest before
        later = [m for m in answers if m.start() >= a.start()]
        said = later[0] if later else answers[-1]
        found = {"code": said.lastgroup} | _the_others(folded, a.start(), said)
        stretch = max(a.end(), said.end())
        if said.lastgroup != "none" and (when := _visit_date(folded, a.end())):
            found["text"], stretch = when[0], max(stretch, when[1])
        yield min(a.start(), said.start()), stretch, found
        if rest := _visit_others(folded, start, end, stop, said.lastgroup):
            yield rest


def _visit_others(
    folded: str, start: int, end: int, stop: int, code: str | None
) -> tuple[int, int, dict[str, Any]] | None:
    """After a clause about some lots, the next sentence's answer for "the other lots":
    "… obligatoire pour les lots 1 et 2. Pour les autres lots, elle est recommandée"."""
    clause = folded[start:end]
    numbers = _LOT_SAID.search(clause)
    if not (numbers or _TRADES_FOR.search(clause)) or _JOINERY_SAID.search(clause):
        return None
    following = folded[end:stop].lstrip(". ;")
    at = stop - len(following)
    sentence = following[: following.find(". ") if ". " in following else None]
    other = _VISIT_ANSWER.search(sentence)
    if not (_OTHER_LOTS.search(sentence) and other and other.lastgroup != code):
        return None
    found: dict[str, Any] = {"code": other.lastgroup}
    if numbers:
        found["_others"] = lots_of(lot_numbers(numbers.group(1)))
    else:
        found["_lot"] = "joinery"
    return at, at + other.end(), found


# a day to ask for the visit by: "sur rendez-vous à prendre avant le 8 janvier"
_BOOK_BY = re.compile(
    r"avant le|au plus tard|jusqu'au|reserv\w*|inscri\w*|demande\w*|prendre rendez-vous"
)
# a date that is the offers' or the questions', not the visit's
_OTHER_DATE = re.compile(
    r"(?:remise|reception|depot|envoi) des (?:offres|plis|candidatures)|date limite|"
    r"questions?|limite de"
)


def _visit_date(folded: str, at: int) -> tuple[str, int] | None:
    """The day (and hour) of a visit, when the lines after it give one before they turn to
    another date or the next heading: "Elle aura lieu le 8 janvier 2027 à 10h00", "le mardi
    12 janvier à 14 h" (the year is the offers' then)."""
    window = folded[at : at + _VISIT_REACH]
    if heading := _NEXT_HEADING.search(window):
        window = window[: heading.start()]
    dated = [
        (m, _date(m))
        for m in _DATE.finditer(window)
        if not _LOTS_BEFORE.search(window[max(0, m.start() - 12) : m.start()])
    ]
    days = [
        (m, _day(m))
        for m in _DAY.finditer(window)
        if not any(d.start() <= m.start() < d.end() for d, _ in dated)
    ]
    found = sorted([(m, d) for m, d in (*dated, *days) if d], key=lambda md: md[0].start())
    # a day to book by is not the visit's: the next date may be
    visit = next(
        (
            (m, d)
            for m, d in found
            if _OTHER_DATE.search(window[: m.start()])
            or not _BOOK_BY.search(window[max(0, m.start() - 40) : m.start()])
        ),
        None,
    )
    if visit is None or _OTHER_DATE.search(window[: visit[0].start()]):
        return None
    date, day = visit
    time = _TIME.search(window[date.end() : date.end() + 40])
    if time and int(time.group(1)) < 24:
        day += f" {int(time.group(1)):02d}:{time.group(2) or '00'}"
        return day, at + date.end() + time.end()
    return day, at + date.end()


_CRITERION_NAME = (
    r"(prix(?: des prestations| global| de l'offre| des travaux)?|critere prix|"
    r"cout(?: global)?(?: de l'offre)?|montant(?: de l'offre)?|offre (?:economique|financiere)|"
    r"valeur (?:economique|financiere)|"
    r"valeur technique(?: de l'offre)?|qualite technique|delais?(?: d'execution)?|"
    r"memoire technique|methodologie|planning|"
    r"performances? (?:en matiere de )?(?:protection de l'environnement|environnementales?)|"
    r"(?:valeur|qualite|criteres?) environnementa(?:le|l)s?|environnement|"
    r"developpement durable|insertion (?:sociale|professionnelle)|moyens humains)"
)
_WEIGHT = r"(?<!/)(?!(?<=sur )100(?!\d))(\d{1,3}(?:[.,]\d+)?)"  # not a mark's scale: "notée sur 100 points"
_WEIGHT_FIRST = re.compile(
    _WEIGHT + r"\s*(%|points?|pts)\s*[:\-–)]?\s*(?:pour (?:le |la )?)?" + _CRITERION_NAME
)
_CRITERION = re.compile(_CRITERION_NAME + r"[^%\d]{0,50}?" + _WEIGHT + r"\s*(%|points?|pts)")
# a weight in a table whose column heading gives the unit: "Critères | Pondération (%)"
_CRITERION_BARE = re.compile(
    _CRITERION_NAME + r"[^%\d]{0,50}?" + _WEIGHT + r"(?![\d%])"
    r"(?!\s*(?:%|points?|pts|mois|semaines?|jours?|€|euros?|ans?)(?![a-z]))"
)
_PRICE_NAMED = re.compile(r"prix|cout|montant|economique|financier")
# a sub-criterion's number just before its name: "2.1 -", "1.3", "Sous-critère 1.2 :"
_SUB_NUMBER = re.compile(
    r"(?:sous-?criteres? (?:n\s*°\s*)?\d{1,2}(?:\.\d{1,2})?|(?<![\d.])\d{1,2}\.\d{1,2})"
    r"\.?\s*[-–:)]?\s*$"
)


def _main(
    window: str, hits: list[tuple[int, int, str, str, str]]
) -> list[tuple[int, int, str, str, str]]:
    """The main criteria of a list that also weighs their parts: a part is numbered under
    its criterion ("2.1 - méthodologie 15 %"); with both % and points, the unit of the
    first, as the parts are often given in points out of their criterion's weight."""
    hits = [h for h in hits if not _SUB_NUMBER.search(window[max(0, h[0] - 25) : h[0]])]
    if len({h[4] == "%" for h in hits}) > 1:
        first = min(hits)[4] == "%"
        hits = [h for h in hits if (h[4] == "%") == first]
    return hits


def _criterion_key(name: str) -> str:
    """One criterion however often it is named: "prix" and "prix des prestations" are one,
    "valeur technique" and "valeur économique" two."""
    words = re.sub(r"^criteres? ", "", name).split(" ")
    return " ".join(words[:2]) if words[0] in ("valeur", "qualite", "offre") else words[0]


def _weights(
    text: str, window: str, at: int, hits: list[tuple[int, int, str, str, str]]
) -> tuple[list[str], float, int]:
    """The criteria a list gives in turn, to 100: a sub-criterion that would pass 100 is a
    main one's part ("valeur technique 40 % : méthodologie 20, moyens 20"), not the next."""
    parts: list[str] = []
    names: set[str] = set()
    total = 0.0
    end = at
    taken_to = -1
    for start, stop, name, weight, unit in sorted(hits):
        key = _criterion_key(name)
        amount = float(weight.replace(",", "."))
        if start < taken_to or key in names or total + amount > 100.001:
            continue
        names.add(key)
        taken_to = stop
        found = window.find(name, start, stop)
        original = text[at + found : at + found + len(name)]
        parts.append(f"{original} {weight} {'%' if unit == '%' else 'pts'}")
        total += amount
        end = at + stop
        if total >= 100 or len(parts) >= 6:
            break
    return parts, total, end


# a table laid flat with its criteria numbered "1-", "2 -", "3)" and their parts "2.1", "2.1-"
_MAIN_ITEM = re.compile(r"(?<![\w.,/])([1-9])\s*[-–)]\s*(?=[a-z])")
_PART_ITEM = re.compile(r"(?<![\w.,/])[1-9]\.\d{1,2}\.?\s*[-–)]?\s*(?=[a-z])")
_UNIT_WEIGHT = re.compile(_WEIGHT + r"\s*(%|points?|pts)(?![a-z])")
_BARE_WEIGHT = re.compile(r"(?<![\w.,/])(\d{1,3}(?:[.,]\d+)?)\s*[.;,|]?\s*$")
_NUMBERED_REACH = 400  # how far a numbered criterion's text may run to its weight


def _numbered(text: str, window: str, at: int, head_unit: str | None) -> tuple[list[str], int]:
    """The numbered main criteria of a table laid flat, each with the weight in its own
    text, before its first part or the next criterion: the parts' names and weights (a
    deadline in a part's name, a part's own weight) are not criteria."""
    marks = sorted(
        [(m.start(), m.end(), int(m.group(1))) for m in _MAIN_ITEM.finditer(window)]
        + [(m.start(), m.end(), 0) for m in _PART_ITEM.finditer(window)]
    )
    parts: list[str] = []
    total = 0.0
    end = at
    expected = 1
    for i, (_start, stop, number) in enumerate(marks):
        if number != expected:
            continue
        expected += 1
        until = marks[i + 1][0] if i + 1 < len(marks) else len(window)
        own = window[stop : min(until, stop + _NUMBERED_REACH)]
        weighed = _UNIT_WEIGHT.search(own)
        if weighed:
            weight, unit, said = weighed.group(1), weighed.group(2), weighed.start()
        else:
            bare = _BARE_WEIGHT.search(own.rstrip())
            if not bare or not head_unit:
                return [], at
            weight, unit, said = bare.group(1), head_unit, bare.start()
        name = re.split(r" : | ?\(|;", text[at + stop : at + stop + said].strip(" :-–|"))[0]
        name = " ".join(name.split()[:8]).rstrip(" :-–|,.")
        amount = float(weight.replace(",", "."))
        if not name or total + amount > 100.001:
            return [], at
        parts.append(f"{name} {weight} {'%' if unit == '%' else 'pts'}")
        total += amount
        end = at + stop + said + len(weight)
        if total >= 99.999:
            break
    if len(parts) < 2 or abs(total - 100) > 0.001:
        return [], at
    return parts, end


def _criteria(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    anchor = re.compile(
        r"criteres? (?:d'attribution|de jugement|de choix|de selection des offres|"
        r"d'evaluation|de classement|retenus pour le jugement|ponderes?|de notation)|"
        r"jugement des offres|(?:ponderation|notation) des (?:offres|criteres)"
    )
    for a in anchor.finditer(folded):
        window = folded[a.end() : a.end() + 1600]
        hits = [
            (c.start(), c.end(), c.group(1), c.group(2), c.group(3))
            for c in _CRITERION.finditer(window)
        ]
        hits += [
            (c.start(), c.end(), c.group(3), c.group(1), c.group(2))
            for c in _WEIGHT_FIRST.finditer(window)
        ]
        head = window[:300]
        head_unit = (
            ("%" if "%" in head else "pts")
            if re.search(r"%|ponderation|points|notes? maximales?|coefficient", head)
            else None
        )
        parts, end = _numbered(text, window, a.end(), head_unit)
        if parts and any(_PRICE_NAMED.search(_fold(p)) for p in parts):
            yield a.start(), end, {"text": "; ".join(parts)}
            continue
        parts, total, end = _weights(text, window, a.end(), _main(window, hits))
        if not parts and re.search(r"%|ponderation|points|notes? maximales?|coefficient", head):
            # the unit only in a column's heading: the bare weights, when they make 100
            unit = "%" if "%" in head else "pts"
            bare = [
                (c.start(), c.end(), c.group(1), c.group(2), unit)
                for c in _CRITERION_BARE.finditer(window)
            ]
            parts, total, end = _weights(text, window, a.end(), _main(window, bare))
            if abs(total - 100) > 0.001 or len(parts) < 2:
                parts = []
        if parts and any(_PRICE_NAMED.search(_fold(p)) for p in parts):
            yield a.start(), end, {"text": "; ".join(parts)}


def _qualifications(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    joins = r"\s*(?:,|et ?/ ?ou|et|ou|/|-)\s*"
    for a in re.finditer(rf"qualibat[^0-9.]{{0,25}}((?:\d{{4}}(?:{joins})?)+)", folded):
        codes = list(dict.fromkeys(re.findall(r"\d{4}", a.group(1))))
        yield a.start(), a.end(), {"text": "Qualibat " + ", ".join(codes)}
    for a in re.finditer(r"(?<![a-z])rge(?![a-z])", folded):
        yield a.start(), a.end(), {"text": "RGE"}


def _variants(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    no = re.compile(
        r"variantes? (?:ne sont pas|n'est pas|ne seront pas|non) (?:autorise|admis|accepte|"
        r"prevu)|(?:aucune|pas de) variante|variantes? (?:sont |est |seront )?(?:interdite|"
        r"refusee|exclue)|(?:ne sont|ne seront) pas (?:autorisees|admises|acceptees),? les "
        r"variantes|n'(?:est|sont) pas autorise\w* (?:a presenter )?(?:de |des )?variantes?"
    )
    yes = re.compile(
        r"variantes? (?:libres? )?(?:sont |est |seront )?(?:autorisee|admise|acceptee)|"
        r"(?:autoris|accept|admi)\w* (?:a presenter )?(?:des |les )?variantes"
    )
    heading = re.compile(
        r"variantes?(?: (?:a l'initiative (?:du|des) candidats?|libres?))? ?:? ?([^.]{0,60}?)"
        r"(sans objet|non autorisees?|interdites?|autorisees?|admises?)"
    )
    for a in heading.finditer(folded):
        between, answer = a.group(1), a.group(2)
        before = folded[max(0, a.start() - 12) : a.start()]
        negated = re.search(r"(?<![a-z])(?:ne|n'|pas|non|aucune?)(?![a-z])", before + " " + between)
        allowed = answer.startswith(("autoris", "admis")) and not negated
        yield a.start(), a.end(), {"code": "allowed" if allowed else "not allowed"}
    for a in no.finditer(folded):
        yield a.start(), a.end(), {"code": "not allowed"}
    for a in yes.finditer(folded):
        if not no.search(folded[max(0, a.start() - 30) : a.end() + 10]):
            yield a.start(), a.end(), {"code": "allowed"}


_OPTION = re.compile(
    r"prestations? supplementaires? eventuelles?|(?<![a-z])p\.?\s?s\.?\s?e(?![a-z])\.?"
)
_NO_OPTION = re.compile(
    r"aucune|pas de|sans objet|ne comporte pas|neant|n'(?:est|sont) pas prevue?s?|"
    r"ne (?:prevoit|sont|seront) pas|non prevue?s?|(?<![a-z])ni (?:de |d')?(?:pse|prestations?)|"
    r"sans (?:pse|prestations?)|non (?:autorisee?s?|admises?)|interdites?"
)
# the variants' answer just before, which is not the options': "Variantes : aucune. PSE …"
_VARIANTS_SAID = re.compile(
    r"(?:aucune|pas de) variantes?|variantes?\s*:?\s*(?:aucune|sans objet|non autorisee?s?|"
    r"interdites?|refusees?|(?:ne sont|n'est|ne seront) pas \w+|autorisee?s?|admises?)"
)
# a line of the contents: "Prestations supplémentaires éventuelles ........ 12", or its
# page number then the next line's section number: "Variantes et PSE 4 2.4 Délais 5"
_CONTENTS_LINE = re.compile(
    r"[^.]{0,60}?(?:\.{4,}|…{2,}|_{4,})\s*\d{1,3}(?!\d)|\s*\d{1,3} \d{1,2}(?:\.\d{1,2})+ [a-z]"
)
# a lot said by its trade: "PSE n° 01 : … - Concerne le lot : plomberie"
_LOT_BY_NAME = re.compile(r"concerne(?:nt)? (?:le |les )?lots?\s*:?\s*[a-z]")
# another line's options named in passing: "… en remplacement de la PSE 2"
_IN_PASSING = re.compile(r"(?:remplacement|place) (?:de |d')(?:la |les |l')?$")
_OPTIONS_REACH = 600  # how far the lines a heading or an opening sentence heads run


def _options(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    found = [
        a
        for a in _OPTION.finditer(folded)
        if not _CONTENTS_LINE.match(folded, a.end())
        and not _IN_PASSING.search(folded[max(0, a.start() - 30) : a.start()])
    ]
    codes = []
    for a in found:
        before = folded[max(0, a.start() - 60) : a.start()]
        before = _VARIANTS_SAID.sub(" ", before[before.rfind(". ") + 1 :])
        near = before + folded[a.start() : a.end() + 80]
        codes.append("none" if _NO_OPTION.search(near) else "yes")
    for i, a in enumerate(found):
        later = [
            (b, code)
            for b, code in zip(found[i + 1 :], codes[i + 1 :], strict=True)
            if b.start() - a.end() < _OPTIONS_REACH
        ]
        if codes[i] == "yes" and later:
            # a heading or an opening sentence whose lines answer: "Variantes et PSE" over
            # "PSE exigées : le marché n'en comporte pas", or over each lot's own options
            if any(code == "none" for _, code in later):
                continue
            own = folded[max(0, a.start() - 40) : a.end()]
            if not (_LOT_SAID.search(own) or _LOT_BY_NAME.search(own)) and any(
                _LOT_SAID.search(line) or _LOT_BY_NAME.search(line)
                for b, _ in later
                for line in (folded[max(a.end(), b.start() - 60) : b.end() + 80],)
            ):
                continue
        yield a.start(), a.end(), {"code": codes[i]}


# what a period is said to hold or leave out, which says nothing of whose its figure is:
# "(période de préparation exclue)", "préparation de 2 mois comprise", "hors DOE"
_LEFT_OUT = re.compile(
    r"(?:hors|y compris|non compris\w*|compris\w*|inclus\w*|exclu\w*|sans)\s+(?:la |le |les |l')?"
    r"(?:(?:periode|duree|delai) (?:de |d')?)?(?:preparation|doe(?:-[a-z]{2,6})?|documents?|etudes?)|"
    r"(?:(?:la |le )?(?:periode|duree|delai) (?:de |d')?)?(?:preparation|doe(?:-[a-z]{2,6})?)"
    r"(?: (?:de |d')[^,;()]{0,20}?)?\s+(?:non )?(?:inclu|exclu|compris)\w*"
)
# a period set apart from the CCAG's: "1 mois (CCAG). Par dérogation, la période est de 3
# semaines" is 3 weeks
# a period given further on, after its dates: "… est de : … du 2 mars au 30 novembre soit 39
# semaines"
_LISTED = re.compile(r"[^.:]{0,60}?(?:est|sont) (?:de|fixee?s? a)\s*:")
_LISTED_REACH = 320
_DEROGATION = re.compile(r"(?:par |en )derogation")
_DEROGATION_REACH = 300


def _said(n: re.Match[str]) -> dict[str, Any]:
    """A period's figure, the one in brackets first: "cent vingt (120) jours" is 120."""
    said = n.group(2) if n.group(2) and n.group(2).isdigit() else n.group(1)
    amount = float(said) if said.isdigit() else float(_NUMBER_WORDS[said])
    return {"amount": amount, "unit": _UNITS[n.group(3)]}


def _figure(
    pattern: str, skip: str | None = None, *, before: str | None = None, lead: str | None = None
) -> Reader:
    """A figure with its unit after a phrase, in the same sentence; `skip` passes over a
    figure whose words between say it is something else (the preparation inside the
    works' period, a documents' delay, a threshold), and the next figure may then be the
    one; `before` reads a figure said ahead of its phrase too ("1 mois de préparation");
    `lead` passes over a phrase in a sentence about something else ("Délai de paiement :
    délai global maximum de 30 jours")."""
    anchor = re.compile(pattern)
    skipped = re.compile(skip) if skip else None
    led = re.compile(lead) if lead else None
    ahead = re.compile(_DURATION.pattern + before) if before else None

    def read(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
        for a in anchor.finditer(folded):
            opening = max(
                0,
                a.start() - 200,
                # a list item's own words: "… comprenant : - une durée de préparation de 1 mois"
                *(folded.rfind(c, 0, a.start()) + 2 for c in (". ", "; ", ": -")),
            )
            if led and led.search(folded, opening, a.start()):
                continue
            stop = folded.find(". ", a.end())
            # "est de : pour la tranche ferme : début … fin … soit 40 semaines"
            listed = _LISTED.match(folded, a.end())
            reach = _LISTED_REACH if listed else 160
            stop = min(len(folded), a.end() + reach, stop if stop >= 0 else len(folded))
            for n in _DURATION.finditer(folded, a.end(), stop):
                between = folded[a.end() : n.start()]
                if listed and not folded.endswith("soit ", 0, n.start()):
                    continue
                if not listed and len(between) > 110:
                    break
                if skipped and skipped.search(_LEFT_OUT.sub(" ", between)):
                    continue
                d = _DEROGATION.search(folded, n.end(), n.end() + _DEROGATION_REACH)
                other = _DURATION.search(folded, d.end(), d.end() + 260) if d else None
                # the derogation about this period: said in its sentence or named again
                if (
                    d is not None
                    and other is not None
                    and not anchor.search(folded, n.end(), d.start())
                    and (
                        ". " not in folded[n.end() : d.start()]
                        or anchor.search(folded, d.start(), other.start())
                    )
                ):
                    yield a.start(), other.end(), _said(other)
                    break
                yield a.start(), n.end(), _said(n)
                break
        for n in ahead.finditer(folded) if ahead else ():
            yield n.start(), n.end(), _said(n)

    return read


_SUM = r"(\d{1,3}(?:[ .]\d{3})*(?:[.,]\d{1,2})?)"


def _sum(said: str) -> float:
    """ "1 500", "1.500", "300,00", "300.00" as a number: a separator before one or two
    digits is the decimal one."""
    said = said.replace(" ", "")
    if re.search(r"[.,]\d{1,2}$", said):
        whole, cents = said[: -3 if said[-3] in ".," else -2], said[-2:].lstrip(".,")
        return float(whole.replace(".", "").replace(",", "") + "." + cents)
    return float(said.replace(".", "").replace(",", ""))


_AROUND = 160
_LATE_PAPERS = re.compile(r"documents?|plans?|doe|dossiers?|remise|rendus?|reunions?|rapports?")


def _penalty(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    """The penalty for finishing late, not those for a missed meeting, late documents, the
    social clause or undeclared work, nor its floor or cap."""
    anchor = re.compile(
        r"penalites? (?:journalieres? )?(?:de |pour |en cas de |du )?retards?|"
        r"(?:par|pour chaque|chaque) jour (?:calendaire |ouvre |ouvrable )?de retard|"
        r"retard (?:dans l'execution|d'execution|sur (?:le |les )?delais?|dans l'achevement)|"
        r"depassement (?:du|des) delais?"
    )
    other = re.compile(
        r"absence|reunion|rendez|document|plans? d'execution|doe|dossier|remise|nettoyage|"
        r"repli|evacuation|levee des reserves|reserves|rapport|attestation|consultation|"
        r"insertion|renseignements?|dissimul|sous-trait|reservations?|interruption|"
        r"delais? (?:partiels?|intermediaires?|distincts?)"
    )
    amount = re.compile(
        _SUM + r"\s*(?:€|euros?)\s*(?:ht|h\.t\.?|ttc)?\s*"
        r"(?:\([^)]{0,30}\)\s*)?(?:par|/)\s*(?:jour|j\b)"
    )
    daily = re.compile(
        r"penalite journaliere (?:de |fixee a |egale a )?" + _SUM + r"\s*(?:€|euros?)"
    )
    fraction = re.compile(
        r"(?<!\d)1(?:[.,]0+)?\s*/\s*(\d{3,5})\s*(?:e|eme)?|p\s*=\s*v\s*[x×*.]\s*r\s*/\s*(\d{3,5})"
    )
    money = re.compile(_SUM + r"\s*(?:€|euros?)")
    bound = re.compile(
        r"(?:minimum|plancher|maximum|plafond|limite|ne (?:peut|pourra) (?:etre )?(?:inferieur|depasser))[^.;]{0,30}$"
    )
    seen: set[int] = set()
    for a in anchor.finditer(folded):
        lead = folded[max(0, a.start() - 160) : a.start()]
        cut = lead.rfind(". ")
        begin = a.start() - len(lead) + (cut + 2 if cut >= 0 else 0)
        if other.search(folded[begin : a.end() + 60]):
            continue
        # "par jour de retard" alone says nothing of what is late: the lines around may
        # be about documents or plans
        bare = a.group(0).startswith(("par", "pour", "chaque")) and not re.match(
            r"[^.;]{0,20}(?:execution|delai|achevement)", folded[a.end() : a.end() + 40]
        )
        if bare and _LATE_PAPERS.search(folded, max(0, a.start() - _AROUND), a.end() + _AROUND):
            continue
        # the anchor's sentence; when it gives no figure (a heading "Retard dans
        # l'exécution", then "Par dérogation au CCAG. La pénalité est de 1/300e…"), the
        # next sentences, up to one about another penalty
        stops = [
            a.end() + m.start() + 1 for m in re.finditer(r"\. ", folded[a.end() : a.end() + 400])
        ]
        ends = [e for e in stops if e - a.end() >= 40] + [a.end() + 400]
        window = folded[begin : ends[0]]
        for end in ends[1:3]:
            if amount.search(window) or fraction.search(window) or daily.search(window):
                break
            more = folded[begin + len(window) : end]
            if other.search(more):
                break
            window += more
        found = []
        # "for each day late, … 300 €": the day is in the anchor, any sum in the sentence
        per_day = [money] if "jour" in a.group(0) else []
        for pattern in (amount, daily, *per_day):
            for m in pattern.finditer(window):
                if not bound.search(window[: m.start()]):
                    found.append((m, {"amount": _sum(m.group(1)), "unit": "€ per day"}))
                    break
        for m in fraction.finditer(window):
            if not bound.search(window[: m.start()]):
                n = m.group(1) or m.group(2)
                found.append((m, {"text": f"1/{n}", "unit": "of the price per day"}))
                break
        if not found:
            continue
        m, value = min(found, key=lambda f: abs(begin + f[0].start() - a.end()))
        at = begin + m.start()
        if at in seen:
            continue
        seen.add(at)
        yield min(a.start(), at), max(a.end(), begin + m.end()), value


_LOT_CELL = re.compile(r"lot\s*(?:n\s*°|no\.?|n°)?\s*0*(\d{1,2})(?![\d.,])")
_CELL_AMOUNT = (
    r"(\d{1,4}(?:[ .]\d{3})?(?:[.,]\d{2})?)(?:\s*(?:€|euros?))?(?:\s*(?:ht|h\.t\.|ttc))?"
    r"(?![\d%])(?!\s*(?:mois|jours?|semaines?|ans?|%)(?![a-z]))"
)
# a row's name runs to its amount without another lot: "Lot 03 Lot 04" heads columns
_ROW = re.compile(_LOT_CELL.pattern + r"(?:(?!lot)[^0-9€]){0,80}?" + _CELL_AMOUNT)
_TABLE_LEAD = 400  # how far above a lot table its penalty's words are


def _penalty_tables(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    """A daily penalty set lot by lot in a table: a row per lot ("Lot 05 - Menuiseries
    | 150,00") or the lots as columns and their amounts under them. Each lot's amount is
    its own term, so the joinery lot's shows first; a table under another delay than the
    works' (intermediate deadlines) is not the delay penalty."""

    def led(at: int) -> bool:
        lead = folded[max(0, at - _TABLE_LEAD) : at]
        return (
            "penalit" in lead
            and "retard" in lead
            and "jour" in lead
            # the words since the table above, if any
            and not re.search(
                r"delais? (?:partiels?|intermediaires?|distincts?)", re.split(r"\d", lead)[-1]
            )
        )

    tables: list[tuple[int, list[tuple[int, int, str, float]]]] = []
    # a row per lot
    rows = list(_ROW.finditer(folded))
    run: list[re.Match[str]] = []
    for row in [*rows, None]:
        if row is not None and (not run or row.start() - run[-1].end() <= 20):
            run.append(row)
            continue
        if len(run) >= 3 and led(run[0].start()):
            tables.append(
                (
                    run[0].start(),
                    [(r.start(), r.end(), str(int(r.group(1))), _sum(r.group(2))) for r in run],
                )
            )
        run = [row] if row is not None else []
    # the lots as columns, then their amounts in the same order
    cells = list(_LOT_CELL.finditer(folded))
    i = 0
    while i < len(cells):
        j = i
        while j + 1 < len(cells) and cells[j + 1].start() - cells[j].end() <= 3:
            j += 1
        heads = cells[i : j + 1]
        i = j + 1
        if len(heads) < 3 or not led(heads[0].start()):
            continue
        # the amounts in the same order, "1 000 800 500" split so that each lot has one
        amounts = re.compile((r"\s*" + _CELL_AMOUNT) * len(heads) + r"(?!\s*\d)").match(
            folded, heads[-1].end()
        )
        if amounts:
            tables.append(
                (
                    heads[0].start(),
                    [
                        (h.start(), amounts.end(), str(int(h.group(1))), _sum(said))
                        for h, said in zip(heads, amounts.groups(), strict=True)
                    ],
                )
            )
    # tables for several delays: the overall delay's when one says it
    overall = [
        t
        for t in tables
        if "global" in re.split(r"\d", folded[max(0, t[0] - _TABLE_LEAD) : t[0]])[-1]
    ]
    for _, cells_ in overall or tables:
        for start, end, lot, amount in cells_:
            yield (
                start,
                end,
                {
                    "amount": amount,
                    "unit": "€ per day",
                    "_lots": {lot},
                    "_table": True,
                },
            )


def _penalties(text: str, folded: str) -> list[tuple[int, int, dict[str, Any]]]:
    """The delay penalty in sentences, and lot by lot in tables: a sentence's figure inside
    a table is a lot's cell read alone, or the row run together."""
    tables = list(_penalty_tables(text, folded))
    said = list(_penalty(text, folded))
    if tables:
        first, last = min(t[0] for t in tables), max(t[1] for t in tables)
        said = [t for t in said if not first <= t[1] <= last + 40]
    return [*said, *tables]


def _price(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    said = re.compile(
        r"prix (?:sont |seront |est |du marche sont )?(?:reputes? |traites? (?:a|en) prix )?"
        r"(?:fermes?|actualisables?|revisables?|non revisables?|revises?|actualises?)"
        r"(?: et (?:actualisables?|non revisables?|definitifs?))?|"
        r"(?:variation|forme|nature|modalites? de variation) des prix ?:? ?(?:les prix sont )?"
        r"(?:fermes?|actualisables?|revisables?|revision|actualisation|prix fermes?)|"
        r"(?:marche|offre) (?:est )?(?:conclu|traite) a prix (?:fermes?|revisables?|actualisables?)"
    )
    for a in said.finditer(folded):
        words = a.group(0)
        code = (
            "firm"
            if "non revisable" in words
            else "revisable"
            if re.search(r"revis", words)
            else "firm, updatable"
            if "actualis" in words
            else "firm"
        )
        yield a.start(), a.end(), {"code": code}


def _retention(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    for a in re.finditer(r"retenue de garantie[^.]{0,90}?(\d{1,2}(?:[.,]\d+)?)\s*%", folded):
        yield a.start(), a.end(), {"amount": float(a.group(1).replace(",", ".")), "unit": "%"}
    for a in re.finditer(
        r"(?:pas de|aucune) retenue de garantie|retenue de garantie[^.]{0,30}"
        r"(?:sans objet|n'est pas (?:appliquee|prevue))",
        folded,
    ):
        yield a.start(), a.end(), {"code": "none"}


# where the works are: "Lieu d'exécution : …", "Adresse du chantier : …"
_PLACE = re.compile(
    r"lieu(?:\(x\)|x)? d'execution(?: (?:avec|et) adresses?,?)?|"
    r"adresse (?:du chantier|des travaux|de l'operation|du site)|"
    r"(?:situation|localisation) (?:du chantier|des travaux|de l'operation)|"
    r"(?:lieu de )?(?:rendez-vous|rdv)(?: (?:sur (?:le )?site|sur place))?(?=\s*:)"
)
# an object sentence that says where: "… de l'école élémentaire, sise 2 rue …"
_PLACE_IN_OBJECT = re.compile(
    r"(?:travaux|marche|operation|chantier|batiments?|residence|logements|immeubles?|ecole|"
    r"groupe scolaire|college|lycee|gymnase|mairie|equipement|site)\b[^.;]{0,200}?"
    r"\b(?:sise?s?|situee?s?|localisee?s?|implantee?s?)\s*(?:(?:a|au|aux|sur|dans)\s|:\s*)?"
)
# a lead-in before the place itself: "Les travaux se dérouleront au …"
_PLACE_LEAD = re.compile(
    r"(?:les travaux|le chantier|l'operation|le site)\s+(?:se (?:derouleront|deroulent|situent|"
    r"situe|trouvent|trouve)|sont situes?|seront (?:realises|executes)|auront lieu|ont lieu)\s*"
    r"(?:(?:a|au|aux|en|sur|dans)\s)?|"
    r"(?:\w+\W+){0,30}?(?:sise?s?|situee?s?|localisee?s?|implantee?s?)\s*"
    r"(?:(?:a|au|aux|sur|dans)\s|:\s*)?"
)
_PLACE_SAID = re.compile(
    r"(?:\s*(?:des (?:travaux|prestations)|du (?:marche|chantier)|de l'operation))?"
    r"\s*(?:(?::|-|–|est|sont|se (?:situe|trouve)\w*)\s*(?:situee?s? )?(?:(?:a|au|aux|en|sur|:)\s)?)"
)
_NO_PLACE = re.compile(
    r"(?:voir|cf\.?|precise|defini|indique|mentionne|figurant|sans objet|le titulaire|"
    r"l'entreprise|les travaux|du present|des prestations|de livraison)(?![a-z])"
)


# where a place given in a line stops: the next clause, heading or article
_PLACE_END = re.compile(
    r" (?:article|chapitre|code nuts|durees?|delais?|dates?|forme|objet|nature|"
    r"le (?:marche|delai|present)|les (?:travaux|prestations))(?![a-z])|"
    r" \d+(?:\.\d+)+ | [ivx]{1,4} ?[-–.] "
)
_TOWN_NAME = r"[A-ZÀ-Ý][\wÀ-ÿ'\-]*(?: (?:l[eè]s|sur|sous|en|de|du|des|aux?|à) [A-ZÀ-Ý][\wÀ-ÿ'\-]*)*"
# a town with its postcode, "57000 Metz", "57 000 Metz", or "Metz (57000)"
_TOWN = re.compile(rf"(?<!\d)\d{{2}} ?\d{{3}} {_TOWN_NAME}|{_TOWN_NAME} \(\d{{2}} ?\d{{3}}\)")


def _place_value(text: str, folded: str, start: int, ends: list[int]) -> str:
    """The place a passage gives from `start`: past a lead-in ("les travaux se dérouleront
    au", an object's "… sis"), to its town or the end of its clause."""
    raw = text[start : min([start + 300, len(text), *(e for e in ends if e >= 0)])]
    lead = _PLACE_LEAD.match(_fold(raw))
    if lead and re.match(r"[A-Z0-9]", raw[lead.end() : lead.end() + 1]):
        raw = raw[lead.end() :]
    value = raw[:140]
    # an address ends with its town: "… 57000 Metz"
    if town := _TOWN.search(value):
        value = value[: town.end()]
    return value.strip(" ,.:;-–")


def _place(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    for a in _PLACE.finditer(folded):
        said = _PLACE_SAID.match(folded, a.end())
        start = said.end() if said else a.end()
        if not said and not re.match(r" [A-Z0-9]", text[a.end() : a.end() + 2]):
            continue  # named in a sentence, not given: "… sur le lieu d'exécution."
        start += len(text[start:]) - len(text[start:].lstrip(" :-–"))
        ends = [folded.find(". ", start), folded.find(" ; ", start)]
        if cut := _PLACE_END.search(folded, start + 1):
            ends.append(cut.start())
        value = _place_value(text, folded, start, ends)
        said_again = _PLACE.match(_fold(value))  # a heading, then the line that gives it
        if sum(c.isalpha() for c in value) < 3 or said_again or _NO_PLACE.match(_fold(value)):
            continue
        yield a.start(), start + len(value), {"text": value}
    # no line given to the place: the object's sentence may say where ("… sis 2 rue …")
    for a in _PLACE_IN_OBJECT.finditer(folded):
        start = a.end()
        if not re.match(r"[A-Z0-9]", text[start : start + 1]):
            continue  # "situés en zone urbaine", "sis dans le périmètre"
        ends = [folded.find(". ", start), folded.find(" ; ", start)]
        value = _place_value(text, folded, start, ends)
        if not _TOWN.search(value) or _NO_PLACE.match(_fold(value)):
            continue  # an address without its town is too often another's
        yield a.start(), start + len(value), {"text": value}


_READERS: dict[str, Reader] = {
    "place": _place,
    "deadline": _deadline,
    "visit": _visit,
    "criteria": _criteria,
    "qualifications": _qualifications,
    "variants": _variants,
    "options": _options,
    "validity": _figure(
        r"(?:(?:delai de )?validite des (?:offres|propositions)|"
        r"(?:offres|propositions) (?:sont|seront|restent|resteront|demeurent) valables)"
    ),
    "duration": _figure(
        r"(?:delais?|durees?) (?:(?:global|globale|contractuel|contractuelle|previsionnel|"
        r"previsionnelle|d'intervention|maximum|maximal|maximale|total|totale|prevus?|prevues?) )*"
        r"(?:(?:pour |de )l'execution|d'execution|des travaux|de realisation)(?: des travaux)?"
        r"(?: du (?:present )?lot)?|"
        r"delai global (?:maximum|maximal)|"
        r"(?:travaux|chantier|prestations) [^.]{0,60}?sur une (?:periode|duree) "
        r"(?:previsionnelle )?(?:de |d')|"
        # "le marché court à compter de la période de préparation, pour une période de 14
        # mois": the works' period, not the contract's term from its notification
        r"marche [^.:]{0,200}?preparation[^.:]{0,40}?pour (?:une |la )?(?:periode|duree) "
        r"(?:globale |totale )?(?:de |d')",
        # a threshold, bad weather or an extension is not the works' period
        skip=r"preparation|remise|documents?|doe|plans?|garantie|reception|offres?|etudes?|"
        r"excede|depasse|inferieure?|superieure?|egale?|au-dela|intemperi|prolong|"
        r"paiement|reglement|mandat|validite|nouveau delai",
        # a payment's or an insurance's sentence: "pendant toute la durée d'exécution …"
        lead=r"paiement|reglement|assurance|pendant|garantie",
    ),
    "preparation": _figure(
        r"(?:periode|duree|delai) (?:de |d')?(?:la )?preparation"
        r"(?! (?:exclue?|non comprise?|en sus))|periode preparatoire",
        skip=r"exclue?|non comprise?|ordre de service|demarr|transmi|remise",
        # the preparation as a start point: "à compter du début de la période de préparation"
        lead=r"ordre de service|demarr|transmi|a compter|a partir|debut",
        before=r"(?: calendaires| ouvres| ouvrables)? (?:de |d')(?:(?:la )?periode (?:de )?)?"
        r"preparation(?! (?:exclue?|non comprise?|en sus))",
    ),
    "penalty": _penalties,
    "price": _price,
    "retention": _retention,
}


# "lot 5", "lots 1, 2 et 4", "lots n°3 a 6": the lots a clause is about
_LOT_SAID = re.compile(
    r"(?<![a-z0-9])lots?\s*(?:n\s*°|no\.?|numero|n°)?\s*"
    r"(\d{1,2}(?:\s*(?:,|et|a|au|&)\s*(?:lots?\s*(?:n\s*°|n°)?\s*)?\d{1,2}(?!\d))*)(?!\d)"
)
_LOT_HEADING = re.compile(r"lots?\s*(?:n\s*°|no\.?|numero|n°)?\s*0*(\d{1,2})(?!\d)")
_JOINERY_SAID = re.compile(r"menuiseries? (?:exterieures?|ext|aluminium|alu|pvc|bois exterieures?)")
_ALL_LOTS = re.compile(r"(?:tous|chacun des|l'ensemble des|chaque) (?:les )?lots?|tous corps")
_HEADING_REACH = 600


def _clause(folded: str, breaks: Sequence[int], start: int, end: int) -> tuple[int, int]:
    """Where the sentence, list item or table line holding a match begins and ends."""
    stops = [i + 2 for i in (folded.rfind(". ", 0, start), folded.rfind(" ; ", 0, start)) if i >= 0]
    left = max([0, *stops, *(b for b in breaks if b <= start)])
    after = [i for i in (folded.find(". ", end), folded.find(" ; ", end)) if i >= 0]
    right = min([len(folded), *after, *(b for b in breaks if b > end)])
    return left, max(right, end)


def _lot_of(
    folded: str,
    breaks: Sequence[int],
    start: int,
    end: int,
    lots: set[str],
    *,
    own: set[str] | None = None,
) -> str | None:
    """Whether a passage is about the joinery lot or another one, as an estimator tells it:
    the lots its own clause names ("pour les lots 2 et 5 : …"), else the lot heading just
    above it, else the lot the document is for (one form of agreement per lot, `own`).
    Every lot, or no lot said, says neither."""
    left, right = _clause(folded, breaks, start, end)
    near = folded[left:right]
    if _ALL_LOTS.search(near):
        return None
    if _JOINERY_SAID.search(near):
        return "joinery"
    if _TRADES_FOR.search(near) and not _LOT_SAID.search(near):
        return "other"  # "obligatoire pour les lots gros œuvre et VRD": other trades, in words
    if _LOT_BY_NAME.search(near) and not _LOT_SAID.search(near):
        return "other"  # "concerne le lot : plomberie", a trade that is not the joinery
    named = set().union(*(lots_of(lot_numbers(m.group(1))) for m in _LOT_SAID.finditer(near)))
    if not named:
        # a heading "Lot 05 - …" opening the lines above, in the same part of the document
        # (a short line of its own: a line of a list of lots heads nothing)
        above = sorted({b for b in (0, *breaks) if left - _HEADING_REACH <= b < left})
        for b, line_end in reversed(
            list(zip(above, [*above[1:], left][: len(above)], strict=True))
        ):
            heading = _LOT_HEADING.match(folded, b)
            if heading:
                listed = any(_LOT_HEADING.match(folded, x) for x in (line_end, *above) if x != b)
                if line_end - b < 90 and not listed:
                    named = {str(int(heading.group(1)))}
                break
    if not named and own and lots:
        # one piece per lot: another lot's sets its terms apart; the joinery lot's own
        # piece ranks as any other, so the rules stay first for the rules' terms
        return None if own & lots else "other"
    if not named or not lots:
        return None
    return "joinery" if named & lots else "other"


_OWN_PAGE = frozenset({"penalty"})
_NEXT_PAGE = 1500  # characters of the next page a passage at a page's foot reads on into


def read_terms(
    pages: Sequence[tuple[int | None, str]],
    document: str,
    kind: str,
    lots: set[str] | None = None,
) -> list[Term]:
    """Every term one document gives, page by page, in reading order; `lots` are the joinery
    lot's numbers, to tell a passage about another lot."""
    found: list[Term] = []
    own = lots_of(kind_of_name(document)[2])
    for i, (page, raw) in enumerate(pages):
        # a passage that runs on to the next page is read with that page's first lines
        # ("Critères de jugement" at a page's foot, their table on the next one); what
        # starts on the next page is that page's
        own_end = len(_clean(raw)[0])
        after = pages[i + 1][1][:_NEXT_PAGE] if i + 1 < len(pages) else ""
        text, breaks = _clean(f"{raw}\n{after}")
        folded = _fold(text)
        for name, reader in _READERS.items():
            # a penalty's other clauses are told by the words after it, on its own page
            alone = name in _OWN_PAGE
            for start, end, value in reader(
                text[:own_end] if alone else text, folded[:own_end] if alone else folded
            ):
                if start >= own_end:
                    continue
                lot = _lot_of(folded, breaks, start, end, lots or set(), own=own)
                # a clause that answers lot by lot says itself whose each answer is
                if value.pop("_table", False) and not lots:
                    continue  # a lot's row of a table, with no joinery lot to pick it
                if "_lots" in value:
                    named = value.pop("_lots")
                    lot = ("joinery" if named & lots else "other") if lots else None
                elif "_others" in value:
                    named = value.pop("_others")
                    lot = ("other" if named & lots else "joinery") if lots else None
                elif "_lot" in value:
                    lot = value.pop("_lot")
                found.append(
                    Term(
                        field=name,
                        quote=_quote(text, breaks, start, end),
                        document=document,
                        kind=kind,
                        page=page,
                        lot=lot,
                        **value,
                    )
                )
    return found


# a document issued again: its terms replace the first issue's
_LATER = re.compile(
    r"(?<![a-z])(?:modif\w*|rectificatif|avenant|relance|ind(?:ice)? ?[b-z]|v[2-9]|"
    r"mis(?:e)? a jour|maj\d*|correctif|report)(?![a-z0-9])"
)


def gather(found: Iterable[Term]) -> dict[str, list[Term]]:
    """Each field's terms: one per value, the document it is looked for in first before the
    others; a field no document gives is left out."""
    order = {k: i for i, k in enumerate(KINDS)}
    contract = {k: i for i, k in enumerate(("ccap", "ae", "rc"))}
    fields: dict[str, list[Term]] = {}
    for term in found:
        fields.setdefault(term.field, []).append(term)
    for name, terms in fields.items():
        rank = contract if name in CONTRACT_FIELDS else order
        # the joinery lot's own passage first, another lot's last; a later issue of a document
        # before the first; then the document the term belongs in; reading order otherwise
        lot = {"joinery": 0, None: 1, "other": 2}
        terms.sort(
            key=lambda t: (
                t.lot == "other",
                t.earlier,
                lot[t.lot],
                t.field == "place" and not _PLACE.search(_fold(t.quote)),
                0 if _LATER.search(_fold(re.sub(r"[_\-.]+", " ", t.document))) else 1,
                rank.get(t.kind, 9),
            )
        )
        kept: dict[tuple[Any, ...], int] = {}
        shown: list[Term] = []
        for t in terms:
            if t.value not in kept:
                kept[t.value] = len(shown)
                shown.append(t)
                continue
            first = shown[kept[t.value]]
            # the same visit told again with its day, for the same lot: the day is kept
            if t.text and not first.text and t.lot == first.lot and t.earlier == first.earlier:
                shown[kept[t.value]] = t
        fields[name] = shown
    return {name: fields[name] for name in FIELDS if name in fields}


Pages = Callable[[bytes, str], Sequence[tuple[int | None, str]]]


def read_folder(
    files: Iterable[tuple[str, str, bytes]],
    pages_of: Pages,
    lots: set[str] | None = None,
    newer: dict[str, str] | None = None,
) -> Terms:
    """The terms of a tender's RC, CCAP and AE: `files` gives each one's path, kind and
    bytes; `pages_of` its text page by page; `lots` the joinery lot's numbers; `newer`
    each piece given again with its latest issue's path.

    A later issue replaces the first, as an estimator reads it: an earlier issue's term is
    dropped when the latest gives the same field, and shown last, marked, when it does not."""
    newer = newer or {}
    terms = Terms()
    found: list[Term] = []
    for path, kind, data in files:
        if kind not in KINDS:
            continue
        try:
            pages = pages_of(data, path)
        except Exception:
            pages = []
        if not any(text.strip() for _, text in pages):
            terms.unread.append(path)
            continue
        terms.read.append(path)
        found += read_terms(pages, path, kind, lots)
    given = {(t.document, t.field) for t in found}
    kept: list[Term] = []
    for t in found:
        latest = newer.get(t.document)
        if latest in terms.read:
            if (latest, t.field) in given:
                continue
            t.earlier = True
        kept.append(t)
    terms.fields = gather(kept)
    _year_visits(terms.fields)
    return terms


def _year_visits(fields: dict[str, list[Term]]) -> None:
    """A visit's day given without its year takes the offers' year: the visit comes before
    the offers are due, in the same year unless its month comes after theirs."""
    deadline = next((t.text for t in fields.get("deadline", []) if t.text), None)
    if not deadline:
        return
    year, month = int(deadline[:4]), int(deadline[5:7])
    for t in fields.get("visit", []):
        if t.text and t.text.startswith("--"):
            visit_month = int(t.text[2:4])
            t.text = f"{year - (visit_month > month):04d}{t.text[1:]}"


_OLD_WORD = {".doc", ".rtf", ".odt"}


def pages_with(parse: Callable[..., Any], **options: Any) -> Pages:
    """Text page by page with the app's own parser; a Word file read without pages is one
    page with no number."""

    def pages_of(data: bytes, path: str) -> list[tuple[int | None, str]]:
        name = path.rsplit("/", 1)[-1]
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if suffix in _OLD_WORD:
            # an older word processor file, read once LibreOffice has made it a PDF
            pdf = docx_to_pdf(data, suffix=suffix)
            if pdf is None:
                return []
            data, name = pdf, f"{name}.pdf"
        doc, _ = parse(data, name, **options)
        if any(p.text.strip() for p in doc.pages):
            return [(p.number, p.text) for p in doc.pages]
        return [(None, "\n".join(b.text for b in doc.blocks))]

    return pages_of


def read_tender(workspace: Workspace, document_id: str, settings: Settings) -> dict[str, Any]:
    """Read the terms of a tender kept with its folder, keep them beside it and return them,
    each file with the link it is downloaded from."""
    listing = workspace.folder_files(document_id)
    wanted = [(n, f) for n, f in enumerate(listing) if f["kind"] in KINDS]
    files = [
        (f["path"], f["kind"], workspace.folder_file(document_id, n) or b"") for n, f in wanted
    ]
    pages = pages_with(
        parse_document,
        parser=settings.parser,
        ocr=settings.ocr_enabled,
        ocr_language=settings.ocr_language,
    )
    listed = workspace.folder_lot(document_id)
    joinery = [f["lot"] for f in listing if f.get("joinery") and f.get("lot")]
    lots = {lot for lot in joinery if "," not in lot} or {
        n for lot in joinery for n in lot.split(",")
    }
    if listed:
        lots = set(listed["numbers"].split(","))
    newer = newer_issues((f["path"], f["kind"]) for f in listing)
    found = read_folder(files, pages, lots, newer).to_json()
    found["lot"] = listed
    found["links"] = {f["path"]: f"/api/v1/documents/{document_id}/folder/{n}" for n, f in wanted}
    found["folder"] = bool(listing)
    workspace.save_terms(document_id, found)
    return found
