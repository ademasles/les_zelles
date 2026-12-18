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
_TIME = re.compile(r"(?<!\d)(\d{1,2})\s*(?:h|heures?|:)\s*(\d{2})?(?!\d)")
_DURATION = r"(\d{1,3})\s*(mois|semaines?|jours?)"
_UNITS = {
    "mois": "months",
    "semaine": "weeks",
    "semaines": "weeks",
    "jour": "days",
    "jours": "days",
}


def _date(found: re.Match[str]) -> str | None:
    if found.group(1):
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


def _visit(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    answers = [
        ("none", re.compile(r"(?:pas de|aucune) visite|sans objet")),
        (
            "optional",
            re.compile(
                r"(?:non|pas|nullement) obligatoire|facultati\w*|conseill\w*|"
                r"recommand\w*|libre|souhait\w*|possible"
            ),
        ),
        ("mandatory", re.compile(r"obligatoire")),
    ]
    for a in re.finditer(
        r"visites? (?:du site|des lieux|sur (?:le )?site|de site|prealable)"
        r"|(?:pas de|aucune) visite",
        folded,
    ):
        start = max(0, a.start() - 80, folded.rfind(" ; ", 0, a.start()) + 1)
        near = folded[start : a.end() + 160]
        # the sentence or clause: "… obligatoire ; pour le lot 5, facultative" says two
        stops = [
            i
            for i in (near.find(". ", a.end() - start), near.find(" ; ", a.end() - start))
            if i >= 0
        ]
        near = near[: min(stops) if stops else None]
        for code, pattern in answers:
            if said := pattern.search(near):
                end = max(a.end(), start + said.end())
                found: dict[str, Any] = {"code": code}
                if code != "none" and (when := _visit_date(folded, a.end())):
                    found["text"], end = when[0], max(end, when[1])
                yield a.start(), end, found
                break


def _visit_date(folded: str, at: int) -> tuple[str, int] | None:
    """The day (and hour) of a visit, when the lines after it give one before they turn to
    another date: "Elle aura lieu le 8 janvier 2027 à 10h00"."""
    window = folded[at : at + 250]
    date = _DATE.search(window)
    if not date or re.search(
        r"remise|reception|depot|limite|offres?|questions?", window[: date.start()]
    ):
        return None
    if not (day := _date(date)):
        return None
    time = _TIME.search(window[date.end() : date.end() + 40])
    if time and int(time.group(1)) < 24:
        day += f" {int(time.group(1)):02d}:{time.group(2) or '00'}"
        return day, at + date.end() + time.end()
    return day, at + date.end()


_CRITERION_NAME = (
    r"(prix(?: des prestations| global| de l'offre| des travaux)?|critere prix|"
    r"valeur technique(?: de l'offre)?|qualite technique|delais?(?: d'execution)?|"
    r"memoire technique|methodologie|planning|"
    r"performances? (?:en matiere de )?(?:protection de l'environnement|environnementales?)|"
    r"developpement durable|insertion (?:sociale|professionnelle)|moyens humains)"
)
_WEIGHT_FIRST = re.compile(
    r"(\d{1,3}(?:[.,]\d+)?)\s*(%|points?|pts)\s*[:\-–)]?\s*(?:pour (?:le |la )?)?" + _CRITERION_NAME
)
_CRITERION = re.compile(
    r"(prix(?: des prestations| global| de l'offre| des travaux)?|valeur technique|"
    r"qualite technique|delais?(?: d'execution)?|memoire technique|methodologie|planning|"
    r"performances? (?:en matiere de )?(?:protection de l'environnement|environnementales?)|"
    r"developpement durable|insertion (?:sociale|professionnelle)|moyens humains)"
    r"[^%\d]{0,50}?(\d{1,3}(?:[.,]\d+)?)\s*(%|points?|pts)"
)


def _criteria(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    anchor = re.compile(
        r"criteres? (?:d'attribution|de jugement|de choix|de selection des offres|"
        r"d'evaluation|de classement|retenus pour le jugement|ponderes?|de notation)|"
        r"jugement des offres|(?:ponderation|notation) des (?:offres|criteres)"
    )
    for a in anchor.finditer(folded):
        window = folded[a.end() : a.end() + 1600]
        hits: list[tuple[int, int, str, str, str]] = []
        for c in _CRITERION.finditer(window):
            hits.append((c.start(), c.end(), c.group(1), c.group(2), c.group(3)))
        for c in _WEIGHT_FIRST.finditer(window):
            hits.append((c.start(), c.end(), c.group(3), c.group(1), c.group(2)))
        hits.sort()
        parts: list[str] = []
        names: set[str] = set()
        total = 0.0
        end = a.end()
        taken_to = -1
        for start, stop, name, weight, unit in hits:
            key = re.sub(r"^critere ", "", name).split(" ")[0]
            if start < taken_to or key in names:
                continue
            names.add(key)
            taken_to = stop
            at = window.find(name, start, stop)
            original = text[a.end() + at : a.end() + at + len(name)]
            parts.append(f"{original} {weight} {'%' if unit == '%' else 'pts'}")
            total += float(weight.replace(",", "."))
            end = a.end() + stop
            if total >= 100 or len(parts) >= 6:
                break
        if parts and any("prix" in _fold(p) for p in parts):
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


def _options(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    for a in re.finditer(
        r"prestations? supplementaires? eventuelles?|(?<![a-z])pse(?![a-z])", folded
    ):
        near = folded[max(0, a.start() - 60) : a.end() + 80]
        code = (
            "none" if re.search(r"aucune|pas de|sans objet|ne comporte pas|neant", near) else "yes"
        )
        yield a.start(), a.end(), {"code": code}


def _figure(pattern: str, skip: str | None = None) -> Reader:
    """A figure with its unit after a phrase; `skip` passes over a figure whose words
    between say it is something else (the preparation inside the works' period, a
    documents' delay)."""
    compiled = re.compile(pattern + r"([^.]{0,110}?)" + _DURATION)
    skipped = re.compile(skip) if skip else None

    def read(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
        for a in compiled.finditer(folded):
            between, n, unit = a.group(1), a.group(2), a.group(3)
            if skipped and skipped.search(between):
                continue
            yield a.start(), a.end(), {"amount": float(n), "unit": _UNITS[unit]}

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


def _penalty(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    """The penalty for finishing late, not those for a missed meeting, late documents, the
    social clause or undeclared work, nor its floor or cap."""
    anchor = re.compile(
        r"penalites? (?:journalieres? )?(?:de |pour |en cas de |du )?retards?|"
        r"(?:par|pour chaque|chaque) jour (?:calendaire |ouvre |ouvrable )?de retard|"
        r"retard (?:dans l'execution|d'execution|sur (?:le|les) delais?|dans l'achevement)|"
        r"depassement (?:du|des) delais?"
    )
    other = re.compile(
        r"absence|reunion|rendez|document|plans? d'execution|doe|dossier|remise|nettoyage|"
        r"repli|evacuation|levee des reserves|reserves|rapport|attestation|consultation|"
        r"insertion|renseignements?|dissimul|sous-trait|reservations?|interruption"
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
    r"lieu(?:\(x\)|x)? d'execution|adresse (?:du chantier|des travaux|de l'operation|du site)|"
    r"(?:situation|localisation) (?:du chantier|des travaux|de l'operation)"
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
_TOWN = re.compile(
    r"\d{5} [A-ZÀ-Ý][\wÀ-ÿ'\-]*(?: (?:l[eè]s|sur|sous|en|de|du|des|aux?|à) [A-ZÀ-Ý][\wÀ-ÿ'\-]*)*"
)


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
        value = text[start : min([start + 140, len(text), *(e for e in ends if e >= 0)])]
        # an address ends with its town: "… 57000 Metz"
        if town := _TOWN.search(value):
            value = value[: town.end()]
        value = value.strip(" ,.:;-–")
        said_again = _PLACE.match(_fold(value))  # a heading, then the line that gives it
        if sum(c.isalpha() for c in value) < 3 or said_again or _NO_PLACE.match(_fold(value)):
            continue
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
        r"(?:delai|duree) (?:global |globale |contractuel |previsionnel |d'intervention )?"
        r"(?:d'execution|des travaux|de realisation)(?: des travaux)?(?: du (?:present )?lot)?",
        skip=r"preparation|remise|documents?|doe|plans?|garantie|reception|offres?|etudes?",
    ),
    "preparation": _figure(
        r"periode (?:de )?preparation(?! (?:exclue?|non comprise?|en sus))",
        skip=r"exclue?|non comprise?",
    ),
    "penalty": _penalty,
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
    for page, raw in pages:
        text, breaks = _clean(raw)
        folded = _fold(text)
        for name, reader in _READERS.items():
            for start, end, value in reader(text, folded):
                found.append(
                    Term(
                        field=name,
                        quote=_quote(text, breaks, start, end),
                        document=document,
                        kind=kind,
                        page=page,
                        lot=_lot_of(folded, breaks, start, end, lots or set(), own=own),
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
                0 if _LATER.search(_fold(re.sub(r"[_\-.]+", " ", t.document))) else 1,
                rank.get(t.kind, 9),
            )
        )
        seen: set[tuple[Any, ...]] = set()
        fields[name] = [t for t in terms if not (t.value in seen or seen.add(t.value))]  # type: ignore[func-returns-value]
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
    return terms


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
