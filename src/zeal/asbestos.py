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
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from zeal.ingest.dce import Kind

if TYPE_CHECKING:
    from zeal.config import Settings
    from zeal.storage.workspace import Workspace

# what a survey's conclusions are headed by
_CONCLUSION = re.compile(
    r"(?<![a-z])(?:conclusions?(?: du (?:rapport|reperage|diagnostic))?|synthese des resultats|"
    r"(?:liste|tableau|recapitulatif) des (?:materiaux|produits)(?: et produits)? "
    r"(?:contenant|amiantes?)|materiaux et produits contenant de l'amiante|"
    r"resultats? (?:du reperage|des investigations))(?![a-z])"
)
# a material found to hold asbestos, by analysis or on the surveyor's judgement
_SAID_FOUND = re.compile(
    r"presence d'amiante|(?<![a-z])(?:contient|contiennent|contenant) (?:de l')?amiante|"
    r"amiante (?:detecte|identifie|present)|(?<![a-z])positifs?(?![a-z])|"
    r"(?:a dire d'expert|sur jugement (?:personnel|de l'operateur))[^.;]{0,40}amiante|"
    r"materiau (?:amiante|contenant)"
)
# a table's result column: "Présence", which its header shares with "Absence"
_FOUND = re.compile(_SAID_FOUND.pattern + r"|(?<![a-z])presence(?![a-z])")
_NOT_FOUND = re.compile(r"(?<![a-z])(?:absence|negatif|non detecte|ne contient pas|pas d'amiante)")
# what the joinery lot removes, fits or seals: frames, their glazing putty and sealants,
# sills and shutter boxes
_JOINERY = re.compile(
    r"(?<![a-z])(?:menuiser\w*|fenetres?|portes?-fenetres?|chassis|baies?|vitrages?|"
    r"mastics?|calfeutrements?|joints? (?:de |d')?(?:vitrage|menuiserie|fenetre|chassis|"
    r"calfeutrement|dormant)|alleges?|appuis? de (?:fenetre|baie)|tablettes?|"
    r"coffres? (?:de )?volets?|volets?|occultations?|garde-corps|linteaux?)(?![a-z])"
)
_MENTION = re.compile(r"amiante")
_QUOTE = 220
_MOST = 30  # pages listed for one survey: the estimator reads them, not a hundred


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
    gave no text, and whether the folder holds a survey at all."""

    pages: list[Page] = field(default_factory=list)
    read: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "pages": [asdict(p) for p in self.pages],
            "read": self.read,
            "unread": self.unread,
        }


def _fold(text: str) -> str:
    """Lower case without accents, one character for one."""
    out = []
    for c in text:
        base = unicodedata.normalize("NFD", c)[0] if c else c
        out.append(base.lower()[0] if base else c)
    return "".join(out).replace("’", "'")


def _lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]


def survey_pages(pages: Sequence[tuple[int | None, str]], document: str) -> list[Page]:
    """The pages of one survey to read: where its conclusions are, then every page where a
    line, or a line and the next (a table row cut in two), names a joinery material and
    finds asbestos in it."""
    conclusions: list[Page] = []
    joinery: list[Page] = []
    for number, text in pages:
        lines = _lines(text)
        folded = [_fold(line) for line in lines]
        heads = [i for i, line in enumerate(folded) if _CONCLUSION.search(line) and len(line) < 120]
        if heads and _MENTION.search(" ".join(folded)):
            i = heads[0]
            conclusions.append(Page(document, number, "conclusions", _cut(lines[i : i + 3])))
        for i, line in enumerate(folded):
            row = line if _FOUND.search(line) else " ".join(folded[i : i + 2])
            if not _JOINERY.search(line) or not _FOUND.search(row):
                continue
            # "absence" in the row says the material was cleared; a passage that also says
            # asbestos was found in it is kept: a missed finding costs more than a page read
            if _NOT_FOUND.search(row) and not _SAID_FOUND.search(row):
                continue
            joinery.append(Page(document, number, "joinery", _cut(lines[i : i + 2])))
            break
    # a survey says its conclusions twice (summary, then report): the first pages suffice
    return conclusions[:3] + joinery[:_MOST]


def _cut(lines: Iterable[str]) -> str:
    quote = " ".join(lines)
    return quote if len(quote) <= _QUOTE else quote[:_QUOTE].rsplit(" ", 1)[0] + "…"


KINDS = {Kind.ASBESTOS.value, Kind.SURVEY.value, Kind.LEAD.value}


def read_surveys(
    files: Iterable[tuple[str, str, bytes]],
    pages_of: Any,
) -> Surveys:
    """The pages to read in a tender's surveys: `files` gives each one's path, kind and
    bytes, `pages_of` its text page by page. Other surveys (lead, general diagnostics)
    count when they speak of asbestos: one report often holds several."""
    found = Surveys()
    for path, kind, data in files:
        if kind not in KINDS:
            continue
        try:
            pages = pages_of(data, path)
        except Exception:
            pages = []
        text = " ".join(t for _, t in pages)
        if not text.strip():
            if kind == Kind.ASBESTOS.value:
                found.unread.append(path)
            continue
        if kind != Kind.ASBESTOS.value and not _MENTION.search(_fold(text)):
            continue
        found.read.append(path)
        found.pages += survey_pages(pages, path)
    return found


def read_tender_surveys(
    workspace: Workspace, document_id: str, settings: Settings
) -> dict[str, Any]:
    """Find the pages to read in a tender's surveys, keep them beside it and return them,
    each survey with the link it is downloaded from."""
    from zeal.ingest.parsers import parse_document  # noqa: PLC0415
    from zeal.terms import pages_with  # noqa: PLC0415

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
    found = read_surveys(files, pages).to_json()
    found["links"] = {f["path"]: f"/api/v1/documents/{document_id}/folder/{n}" for n, f in wanted}
    found["folder"] = bool(listing)
    found["surveys"] = sum(f["kind"] == Kind.ASBESTOS.value for f in listing)
    workspace.save_asbestos(document_id, found)
    return found


__all__ = ["Page", "Surveys", "read_surveys", "read_tender_surveys", "survey_pages"]
