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

from zeal.ingest.parsers import parse_document

if TYPE_CHECKING:
    from zeal.config import Settings
    from zeal.storage.workspace import Workspace

# Where each term is looked for first: the rules for the consultation, the contract for the
# works. The other documents are read too, behind.
RC_FIELDS = ("deadline", "visit", "criteria", "qualifications", "variants", "options", "validity")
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

    @property
    def value(self) -> tuple[Any, ...]:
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
        start = max(0, a.start() - 80)
        near = folded[start : a.end() + 160]
        stop = near.find(". ", a.end() - start)
        near = near[: stop if stop >= 0 else None]
        for code, pattern in answers:
            if said := pattern.search(near):
                yield a.start(), max(a.end(), start + said.end()), {"code": code}
                break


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
        r"d'evaluation|de classement|retenus pour le jugement)|jugement des offres"
    )
    for a in anchor.finditer(folded):
        window = folded[a.end() : a.end() + 1400]
        parts: list[str] = []
        names: set[str] = set()
        total = 0.0
        end = a.end()
        for c in _CRITERION.finditer(window):
            name = c.group(1)
            if name in names:
                continue
            weight = float(c.group(2).replace(",", "."))
            names.add(name)
            original = text[a.end() + c.start(1) : a.end() + c.end(1)]
            unit = "%" if c.group(3) == "%" else "pts"
            parts.append(f"{original} {c.group(2)} {unit}")
            total += weight
            end = a.end() + c.end()
            if total >= 100:
                break
        if parts and any(p.lower().startswith("prix") for p in parts):
            yield a.start(), end, {"text": "; ".join(parts)}


def _qualifications(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    for a in re.finditer(r"qualibat[^0-9.]{0,25}((?:\d{4}(?:\s*(?:,|et|ou|/|-)\s*)?)+)", folded):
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


def _figure(pattern: str) -> Reader:
    compiled = re.compile(pattern + r"[^.]{0,110}?" + _DURATION)

    def read(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
        for a in compiled.finditer(folded):
            n, unit = a.group(1), a.group(2)
            yield a.start(), a.end(), {"amount": float(n), "unit": _UNITS[unit]}

    return read


def _penalty(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    anchor = re.compile(r"penalites? (?:journalieres? )?(?:de |pour |en cas de )?retards?")
    amount = re.compile(
        r"(\d{1,3}(?:[ .]\d{3})*(?:,\d+)?)\s*(?:€|euros?)\s*(?:ht|h\.t\.?|ttc)?\s*"
        r"(?:\(?[^)]{0,30}\)?\s*)?par jour"
    )
    fraction = re.compile(r"(?<!\d)1\s*/\s*(\d{3,5})\s*(?:e|eme)?")
    for a in anchor.finditer(folded):
        window = folded[a.end() : a.end() + 320]
        money = amount.search(window)
        part = fraction.search(window)
        if money and (not part or money.start() < part.start()):
            figure = float(money.group(1).replace(" ", "").replace(".", "").replace(",", "."))
            yield a.start(), a.end() + money.end(), {"amount": figure, "unit": "€ per day"}
        elif part:
            yield (
                a.start(),
                a.end() + part.end(),
                {"text": f"1/{part.group(1)}", "unit": "of the price per day"},
            )


def _price(text: str, folded: str) -> Iterable[tuple[int, int, dict[str, Any]]]:
    for a in re.finditer(
        r"prix (?:sont |seront |est |du marche sont )?(?:reputes? |traites? "
        r"(?:a|en) prix )?(?:fermes?|actualisables?|revisables?|non revisables?)"
        r"(?: et (?:actualisables?|non revisables?|definitifs?))?",
        folded,
    ):
        said = a.group(0)
        code = (
            "firm"
            if "non revisable" in said
            else "revisable"
            if "revisable" in said
            else "firm, updatable"
            if "actualisable" in said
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


_READERS: dict[str, Reader] = {
    "deadline": _deadline,
    "visit": _visit,
    "criteria": _criteria,
    "qualifications": _qualifications,
    "variants": _variants,
    "options": _options,
    "validity": _figure(r"(?:delai de )?validite des (?:offres|propositions)"),
    "duration": _figure(
        r"(?:delai|duree) (?:global |globale |contractuel |previsionnel )?"
        r"(?:d'execution|des travaux|de realisation|du marche)"
    ),
    "preparation": _figure(r"periode (?:de )?preparation"),
    "penalty": _penalty,
    "price": _price,
    "retention": _retention,
}


def read_terms(pages: Sequence[tuple[int | None, str]], document: str, kind: str) -> list[Term]:
    """Every term one document gives, page by page, in reading order."""
    found: list[Term] = []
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
                        **value,
                    )
                )
    return found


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
        terms.sort(key=lambda t: rank.get(t.kind, 9))  # stable: reading order kept within a file
        seen: set[tuple[Any, ...]] = set()
        fields[name] = [t for t in terms if not (t.value in seen or seen.add(t.value))]  # type: ignore[func-returns-value]
    return {name: fields[name] for name in FIELDS if name in fields}


Pages = Callable[[bytes, str], Sequence[tuple[int | None, str]]]


def read_folder(files: Iterable[tuple[str, str, bytes]], pages_of: Pages) -> Terms:
    """The terms of a tender's RC, CCAP and AE: `files` gives each one's path, kind and
    bytes; `pages_of` its text page by page."""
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
        found += read_terms(pages, path, kind)
    terms.fields = gather(found)
    return terms


def pages_with(parse: Callable[..., Any], **options: Any) -> Pages:
    """Text page by page with the app's own parser; a Word file read without pages is one
    page with no number."""

    def pages_of(data: bytes, path: str) -> list[tuple[int | None, str]]:
        doc, _ = parse(data, path.rsplit("/", 1)[-1], **options)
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
    found = read_folder(files, pages).to_json()
    found["links"] = {f["path"]: f"/api/v1/documents/{document_id}/folder/{n}" for n, f in wanted}
    found["folder"] = bool(listing)
    workspace.save_terms(document_id, found)
    return found
