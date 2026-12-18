"""The pages of a tender's asbestos surveys a joinery estimator must read.

An asbestos survey before works runs to a hundred pages or more: its conclusions, the
list of materials found to hold asbestos, a table per room, laboratory reports, photos and
plans. Before pricing, the estimator wants two things from it: where its conclusions are,
and whether a material the joinery lot touches (window putty, frame sealant, a fibre-cement
sill or shutter box) was found to hold asbestos, because removing those frames then needs
a licensed contractor and changes the price, or the decision to bid.

This finder points at those pages with their passages; it reads nothing as an answer.
It never says that a building holds no asbestos: when it finds no such page it says so,
and that the survey is still to be read. A survey that gives no text (a scan) is listed
as unread.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from zeal.ingest.dce import Kind
from zeal.ingest.pdf_lock import PDFIUM, page_text

if TYPE_CHECKING:
    from zeal.config import Settings
    from zeal.storage.workspace import Workspace

# what a survey's conclusions are headed by
_CONCLUSION = re.compile(
    r"(?<![a-z])(?:conclusions?(?: du (?:rapport|reperage|diagnostic))?|synthese des resultats|"
    r"(?:liste|tableau|recapitulatif) des (?:materiaux|produits)(?: et produits)? "
    r"(?:contenant|amiantes?)|fiche recapitulative|"
    r"resultats? (?:du reperage|des investigations))(?![a-z])"
)
# a report's own title, which names what it looks for: no conclusions
_REPORT_TITLE = re.compile(r"^\W*(?:rapport|dossier|reperage|diagnostic|mission|objet)(?![a-z])")
# a material found to hold asbestos, by analysis or on the surveyor's judgement
_SAID_FOUND = re.compile(
    r"presence d'amiante|(?<![a-z])(?:contient|contiennent|contenant) (?:de l')?amiante|"
    r"amiante (?:detecte|identifie|present)|(?<![a-z])positifs?(?![a-z])|"
    r"(?:a dire d'expert|sur jugement (?:personnel|de l'operateur))[^.;]{0,40}amiante|"
    r"materiau (?:amiante|contenant)"
)
# a table's result column: "Présence", which its header shares with "Absence"
_FOUND = re.compile(_SAID_FOUND.pattern + r"|(?<![a-z])presence(?![a-z])")
# a result that clears a material, with the column header or caption that says it
_NEGATIVE = re.compile(
    r"(?:presence (?:de fibres )?d'amiante\W{0,4})?(?<![a-z])(?:non (?:detecte|identifie|decele)\w*|"
    r"negati\w*|neant|absence|non(?=\s*(?:$|[|;,)])))|"
    r"(?:fibres? d')?amiante non (?:detecte|identifie|decele)\w*|ne contient pas(?: d'amiante)?|"
    r"pas d'amiante|sans amiante"
)
# a heading's words, not a result: "the materials containing asbestos"
_HEADING_WORDS = re.compile(
    r"(?:materiaux|produits)(?: et produits)? (?:susceptibles de )?conten\w* (?:de l')?amiante"
)
# the regulatory grid of a material's state of repair, which names the windows that air
# a room
_GRID = re.compile(r"ventilee? par (?:l')?ouverture|ouverture des fenetres")
# what the joinery lot removes, fits or seals: frames, their glazing putty and sealants,
# sills and shutter boxes
_JOINERY = re.compile(
    r"(?<![a-z])(?:menuiser\w*|fenetres?|portes?-fenetres?|chassis|baies?|vitrages?|"
    r"mastics?|calfeutrements?|joints? (?:de |d')?(?:vitrage|menuiserie|fenetre|chassis|"
    r"calfeutrement|dormant)|joints? (?:de |a )?compression|joints? comprim\w*|compriband|"
    r"alleges?|appuis? de (?:fenetre|baie)|tablettes?|"
    r"coffres? (?:de )?volets?|volets?|occultations?|garde-corps|linteaux?)(?![a-z])"
)
# a joint or foam named alone, as a table lists it under a frame or a joinery heading
_SEAL = re.compile(r"(?<![a-z])(?:joints?|mousses?(?: expansives?)?)(?![a-z])")
# a joint of another trade: tiles, floor slabs, pipes and boilers
_OTHER_SEAL = re.compile(
    r"(?<![a-z])joints? (?:de |d'|des |du )?(?:carrela\w*|faience|dalles?|sols?|plinthes?|"
    r"parquets?|dilatation|brides?|chaudieres?|conduits?|canalisations?|tuyau\w*|"
    r"porte (?:de )?(?:four|chaudiere)|plaques?|toiture|couverture)(?![a-z])"
)
_ABOVE = 6  # lines above a bare joint where the frame or heading it belongs to is named
# a conclusions page proper, headed so, rather than a cover or summary that mentions it
_TITLE = re.compile(
    r"^\W*(?:[ivxl]{1,5}\W{1,3}|[a-z]\W{1,3}|\d+(?:[.)]\d*)*\W*)?conclusions?(?:\s*\(s\))?(?: generales?| (?:du |de la )?"
    r"(?:rapport|reperage|diagnostic|mission))?\W*$"
)
# the list of the materials found to hold asbestos: every material under it holds some,
# whether or not its row says so, until a list of those that do not
_LISTED = re.compile(
    r"^\W*(?:[a-z0-9]{1,4}\W{1,3})?(?:(?:liste|tableau|recapitulatif|synthese) des "
    r"(?:materiaux|produits|elements)(?: et produits)?[^.]{0,30}(?:contenant de l'amiante|"
    r"amiantes?(?![a-z]))|materiaux et produits contenant de l'amiante\W*$)"
)
# a mission, a programme or a grid that names the materials it looks for
_NOT_LISTED = re.compile(
    r"etat de conservation|evaluation|programme|composants?|a reperer|a sonder|susceptibles|"
    r"mentionne|article|identifier|localiser|rechercher"
)
_NEGATED = re.compile(r"ne contenant pas|sans amiante|non amiantes?|n'ayant pas|(?<![a-z])absence")
# a heading of the materials found without asbestos
_SET = re.compile(r"(?:materiaux|produits|elements)[^|]{0,40}(?:" + _NEGATED.pattern + ")")
# where such a list ends: another list, table or annex begins
_NEXT_LIST = re.compile(r"^\W*(?:[a-z0-9]{1,3}\W{1,3})?(?:listes?|tableaux?|annexes?)(?![a-z])")
# a study of the ground the folder sorts with the surveys, told by its first pages
_GROUND = re.compile(
    r"(?<![a-z])(?:etudes? geotechni\w*|mission g[1-5](?![a-z0-9])|pressiometr\w*|"
    r"(?:etudes?|rapports?) de sols?(?![a-z]))"
)
_CONTENTS = re.compile(r"\.{4,}|…{2,}")  # a line of the table of contents
_MENTION = re.compile(r"amiante")
_QUOTE = 220
_MOST = 30  # pages listed for one survey: the estimator reads them, not a hundred
# a study the folder sorts with the surveys that is no survey of the building's materials
_NO_SURVEY = re.compile(
    r"(?<![a-z])(?:geotechni\w*|etudes? (?:de |des )?sols?|mecanique des sols|structur\w*|"
    r"sondages?|portance|topograph\w*|thermiques?|acoustiques?)(?![a-z])"
)
_FIRST_PAGES = 3  # where a diagnostic of several kinds says it covers asbestos
# reading a survey's pages again by OCR: pages of images under a header (plans, a
# laboratory's scanned report) and text layers that give no real words
_THIN = 150
_OCR_MOST = 120
_OCR_TENDER = 300  # pages read by OCR for all of a tender's surveys
_PUNCT = set(".,;:!?()[]«»\"'’/-–—°%+=|_€*")
_STOP = frozenset(
    {
        "a", "au", "aux", "ce", "d", "dans", "de", "des", "du", "en", "est", "et", "il",
        "l", "la", "le", "les", "ne", "ou", "par", "pas", "pour", "qu", "que", "qui", "se",
        "sont", "sur", "un", "une",
    }
)  # fmt: skip


@dataclass
class Page:
    """A page of a survey to read, why, and the passage that says so."""

    document: str
    page: int | None
    reason: str  # "conclusions", or "joinery": a joinery material with asbestos found
    quote: str


@dataclass
class Surveys:
    """The asbestos surveys of a tender: the pages to read, the surveys read, those that
    gave no text, and the pages of a survey read that could not be."""

    pages: list[Page] = field(default_factory=list)
    read: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    skipped: dict[str, list[int]] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "pages": [asdict(p) for p in self.pages],
            "read": self.read,
            "unread": self.unread,
            "skipped": self.skipped,
        }


SurveyText = tuple[list[tuple[int | None, str]], list[int]]
"""A survey's text page by page, and the numbers of the pages that gave none to trust."""


def _fold(text: str) -> str:
    """Lower case without accents, one character for one."""
    out = []
    for c in text:
        base = unicodedata.normalize("NFD", c)[0] if c else c
        out.append(base.lower()[0] if base else c)
    return "".join(out).replace("’", "'")


def _lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]


def garbled(text: str) -> bool:
    """Whether a page's text layer gives no real words: a font that maps its letters to
    nothing readable, so the page says something only once read as an image."""
    marks = [c for c in text if not c.isspace()]
    if len(marks) >= 80 and sum(c.isalnum() or c in _PUNCT for c in marks) < 0.7 * len(marks):
        return True
    tokens = [t.strip('.,;:!?()[]«»"/*-') for t in _fold(text).replace("'", " ").split()]
    lettered = [t for t in tokens if any(c.isalpha() for c in t)]
    if len(lettered) < 20:
        return False
    words = [t for t in lettered if re.fullmatch(r"[a-z]+(?:-[a-z]+)*", t)]
    if len(words) < 0.4 * len(lettered):
        return True
    return len(lettered) >= 60 and not any(w in _STOP for w in words)


def thin(text: str) -> bool:
    """Whether a page gives a header and little more: a plan, a photo board or a
    laboratory's report put in as an image."""
    return len(text.strip()) < _THIN


def unreadable(text: str) -> bool:
    return thin(text) or garbled(text)


def survey_pages(pages: Sequence[tuple[int | None, str]], document: str) -> list[Page]:
    """The pages of one survey to read: where its conclusions are, then every page where a
    line, or a line and the next (a table row cut in two), names a joinery material and
    finds asbestos in it."""
    conclusions: list[tuple[bool, Page]] = []
    joinery: list[Page] = []
    for number, text in pages:
        lines = _lines(text)
        folded = [_fold(line) for line in lines]
        titled = [i for i, line in enumerate(folded) if _TITLE.match(line) and len(line) < 60]
        heads = titled or [
            i
            for i, line in enumerate(folded)
            if _CONCLUSION.search(line)
            and len(line) < 120
            and not _CONTENTS.search(line)
            and not _REPORT_TITLE.match(line)
        ]
        if heads and _MENTION.search(" ".join(folded)):
            i = heads[0]
            quote = _cut(lines[i : i + 3])
            conclusions.append((not titled, Page(document, number, "conclusions", quote)))
        listed = False
        for i, line in enumerate(folded):
            if _CONTENTS.search(line):
                continue
            if (
                _LISTED.match(line)
                and len(line) < 100
                and not _NEGATED.search(line)
                and not _NOT_LISTED.search(line)
            ):
                listed = True
                continue
            if listed and len(line) < 90 and (_NEXT_LIST.search(line) or _SET.search(line)):
                listed = False
            if not _names_joinery(folded, i) or _GRID.search(line):
                continue
            # the row's own result, else the next line's (a table row cut in two); a row
            # that says both is kept: a missed finding costs more than a page read
            said = _result(line)
            if said is None and i + 1 < len(folded):
                said = _result(folded[i + 1])
            if said is False or (said is None and not listed):
                continue
            joinery.append(Page(document, number, "joinery", _cut(lines[i : i + 2])))
            break
    # a survey says its conclusions twice (summary, then report): the pages headed
    # "Conclusions" when it has them, else the first cover or summary that gives them
    headed = [page for untitled, page in conclusions if not untitled]
    first = headed[:3] or [page for _, page in conclusions[:2]]
    return first + joinery[:_MOST]


def _result(line: str) -> bool | None:
    """What a line says of asbestos: found, cleared, or nothing."""
    rest = _HEADING_WORDS.sub(" ", line)
    cleared = _NEGATIVE.search(rest)
    if _FOUND.search(_NEGATIVE.sub(" ", rest)):
        return True
    return False if cleared else None


def _names_joinery(folded: Sequence[str], i: int) -> bool:
    """Whether line ``i`` names a material the joinery lot touches: by its own name, or a
    joint or foam alone in a table under a frame or a joinery heading."""
    line = folded[i]
    if _JOINERY.search(line):
        return True
    if not _SEAL.search(line) or _OTHER_SEAL.search(line):
        return False
    return any(_JOINERY.search(above) for above in folded[max(0, i - _ABOVE) : i])


def _cut(lines: Iterable[str]) -> str:
    quote = " ".join(lines)
    return quote if len(quote) <= _QUOTE else quote[:_QUOTE].rsplit(" ", 1)[0] + "…"


KINDS = {Kind.ASBESTOS.value, Kind.SURVEY.value, Kind.LEAD.value}


def read_surveys(
    files: Iterable[tuple[str, str, bytes]],
    pages_of: Callable[[bytes, str], SurveyText],
    glance: Callable[[bytes, str], str] | None = None,
) -> Surveys:
    """The pages to read in a tender's surveys: `files` gives each one's path, kind and
    bytes, `pages_of` its text page by page and the pages that gave none to trust. Other
    surveys (lead, general diagnostics) count when their first pages say they cover
    asbestos: one report often holds several; a soil or structure study never does."""
    found = Surveys()
    for path, kind, data in files:
        if kind not in KINDS:
            continue
        asbestos = kind == Kind.ASBESTOS.value
        if not asbestos and _NO_SURVEY.search(_fold(path)):
            continue
        # a first look, before a slow read: a study of the ground, or another
        # diagnostic whose first pages say nothing of asbestos
        first = _fold(glance(data, path)) if glance and not _MENTION.search(_fold(path)) else ""
        if _GROUND.search(first) or (first.strip() and not asbestos and not _MENTION.search(first)):
            continue
        try:
            pages, skipped = pages_of(data, path)
        except Exception:
            pages, skipped = [], []
        readable = [(n, t) for n, t in pages if t.strip() and n not in skipped]
        if not readable:
            if asbestos:
                found.unread.append(path)
            continue
        first = " ".join(t for _, t in pages[:_FIRST_PAGES])
        if not asbestos and not _MENTION.search(_fold(first)):
            continue
        found.read.append(path)
        found.pages += survey_pages(readable, path)
        if skipped:
            found.skipped[path] = skipped
    return found


def glance(data: bytes, path: str) -> str:
    """The text of a PDF's first pages as its text layer gives it, without OCR: enough to
    tell what a file is before reading it whole."""
    if not path.lower().endswith(".pdf"):
        return ""
    try:
        import pypdfium2 as pdfium  # noqa: PLC0415

        with PDFIUM:
            pdf = pdfium.PdfDocument(data)
            try:
                return "\n".join(page_text(pdf, i) for i in range(min(len(pdf), _FIRST_PAGES)))
            finally:
                pdf.close()
    except Exception:
        return ""


def survey_reader(settings: Settings) -> Callable[[bytes, str], SurveyText]:
    """Read a survey page by page, its pages of images and its unreadable text layers
    again by OCR, up to a limit per survey and per tender; the pages still unread are told
    apart."""
    from zeal.ingest.parsers import ocr_engine, parse_document  # noqa: PLC0415
    from zeal.terms import pages_with  # noqa: PLC0415

    words = pages_with(
        parse_document,
        parser=settings.parser,
        ocr=settings.ocr_enabled,
        ocr_language=settings.ocr_language,
    )
    can_ocr = settings.ocr_enabled and ocr_engine() is not None
    left = [_OCR_TENDER]

    def read(data: bytes, path: str) -> SurveyText:
        if not path.lower().endswith(".pdf") or settings.parser == "docling":
            return list(words(data, path)), []
        doc, _ = parse_document(
            data,
            path.rsplit("/", 1)[-1],
            parser=settings.parser,
            ocr=settings.ocr_enabled,
            ocr_language=settings.ocr_language,
            reread=unreadable,
            ocr_most=min(_OCR_MOST, left[0]),
        )
        left[0] -= sum(p.ocr for p in doc.pages)
        over = {
            int(n) for n in re.findall(r"page (\d+) was not read by OCR", " ".join(doc.warnings))
        }
        skipped = [
            p.number
            for p in doc.pages
            if not p.ocr and (p.number in over or garbled(p.text) or (not can_ocr and thin(p.text)))
        ]
        return [(p.number, p.text) for p in doc.pages], skipped

    return read


def read_tender_surveys(
    workspace: Workspace, document_id: str, settings: Settings
) -> dict[str, Any]:
    """Find the pages to read in a tender's surveys, keep them beside it and return them,
    each survey with the link it is downloaded from."""
    listing = workspace.folder_files(document_id)
    wanted = [(n, f) for n, f in enumerate(listing) if f["kind"] in KINDS]
    files = [
        (f["path"], f["kind"], workspace.folder_file(document_id, n) or b"") for n, f in wanted
    ]
    found = read_surveys(files, survey_reader(settings), glance).to_json()
    found["links"] = {f["path"]: f"/api/v1/documents/{document_id}/folder/{n}" for n, f in wanted}
    found["folder"] = bool(listing)
    found["surveys"] = sum(f["kind"] == Kind.ASBESTOS.value for f in listing)
    workspace.save_asbestos(document_id, found)
    return found


__all__ = [
    "Page",
    "Surveys",
    "garbled",
    "read_surveys",
    "read_tender_surveys",
    "survey_pages",
    "survey_reader",
]
