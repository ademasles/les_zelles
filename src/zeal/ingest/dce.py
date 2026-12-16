"""A tender's whole folder (the DCE): its files unpacked, each sorted by kind.

A consultation file holds a dozen to a hundred files: the consultation rules, the
contract terms, one technical spec (CCTP) and one price breakdown (DPGF) per lot, plans,
surveys and studies. The joinery estimator needs the joinery lot's CCTP and DPGF read,
and the rest at hand. Files are sorted from their names first, the way the people who
build a DCE name them, then, for a PDF or a Word file the name does not place, from the
words of its first page.

A folder arrives as several files with their paths, or as one archive (zip, zips inside
it too). Archives are read in memory with limits on their size, their number of files
and how far they nest, and no path from an archive is ever written to disk as given.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath

from zeal.retrieval.text import fold


class Kind(StrEnum):
    CCTP = "cctp"
    DPGF = "dpgf"
    RC = "rc"  # règlement de la consultation
    CCAP = "ccap"
    AE = "ae"  # acte d'engagement
    CCTP_OTHER = "cctp_other"  # another lot's technical spec
    DPGF_OTHER = "dpgf_other"
    PLAN = "plan"
    ASBESTOS = "asbestos"  # repérage amiante (with lead when one report holds both)
    LEAD = "lead"
    THERMAL = "thermal"
    ACOUSTIC = "acoustic"
    SURVEY = "survey"  # other diagnostics and site surveys
    SAFETY = "safety"  # PGC, PPSPS
    SCHEDULE = "schedule"  # planning
    FORM = "form"  # DUME, DC1, DC2, attestations, the technical answer frame
    PHOTO = "photo"
    OTHER = "other"


# Most specific first: "CCTP lot 05" before "CCTP"; asbestos before survey. Tokens are
# matched on the folded name (no accents, lower case), at word edges.
_BY_NAME: list[tuple[Kind, str]] = [
    (Kind.DPGF, r"dpgf|d\.p\.g\.f|decomposition du prix global|bpu|dqe|bordereau des prix|"
                r"detail quantitatif|cadre de decomposition"),
    (Kind.CCTP, r"cctp|c\.c\.t\.p|cahier des clauses techniques|clauses techniques particulieres"),
    (Kind.CCAP, r"ccap|c\.c\.a\.p|clauses administratives particulieres"),
    (Kind.RC, r"rc|r\.c|reglement de (la )?consultation|reglement consultation"),
    (Kind.AE, r"ae|acte d.engagement|atri"),
    (Kind.ASBESTOS, r"amiante|reperage|rat|dta|raat|asbestos"),
    (Kind.LEAD, r"plomb|crep"),
    (Kind.THERMAL, r"thermique|re ?2020|rt ?2012|rset|bbio|th-?bce|etude th"),
    (Kind.ACOUSTIC, r"acoustique|acoustic|notice acou"),
    (Kind.SAFETY, r"pgc|ppsps|plan general de coordination|securite"),
    (Kind.SCHEDULE, r"planning|calendrier"),
    (Kind.FORM, r"dume|dc ?1|dc ?2|dc ?4|attestation|kbis|noti|memoire technique|"
                r"cadre de (la )?reponse|cadre de memoire"),
    (Kind.SURVEY, r"diagnostics?|diag|sondage|geotechn\w*|g2|termites|releve|etat des lieux|hap"),
    (Kind.PLAN, r"plans?|pln|pl|coupes?|facades?|elevations?|niveaux?|rdc|r\+\d|"
                r"masse|situation|carnet de details|details|dwg|dxf|pieces graphiques"),
]  # fmt: skip
_PATTERNS = [(kind, re.compile(rf"(?<![a-z0-9])(?:{p})(?![a-z])")) for kind, p in _BY_NAME]
_PLAN_SUFFIX = {".dwg", ".dxf", ".ifc", ".rvt"}
_PHOTO_SUFFIX = {".jpg", ".jpeg", ".heic", ".png", ".tif", ".tiff"}
# drawing tools' and systems' own files, never part of the tender
_TOOL_SUFFIX = {".db", ".shx", ".ttf", ".pcp", ".pc3", ".ctb", ".stb", ".log", ".bak", ".tmp"}

# The joinery lot: its title, or its usual short codes.
_JOINERY = re.compile(
    r"menuiseries?|"
    r"menuiseries? pvc|menuiseries? bois exterieures?|(?<![a-z])mext?(?![a-z])|"
    r"fermetures?|occultations?|chassis|fenetres?|vitrerie|facades? (?:legeres?|vitrees?)|"
    r"murs? rideaux?"
)
_OTHER_JOINERY = re.compile(r"menuiseries? int|menuiserie interieure|agencement")
_LOT = re.compile(r"(?<![a-z0-9])lots?\s*n?[°o.]?\s*0*(\d{1,3})(?!\d)")
# "05-CCTP menuiseries.pdf": a lot's own pieces often start with its number
_LOT_PREFIX = re.compile(r"^0*(\d{1,2})\s*[-_ ]")

_FIRST_PAGE_CHARS = 3000


@dataclass
class DceFile:
    """One file of the folder: where it was, its bytes, and what it is."""

    path: str
    data: bytes
    kind: Kind = Kind.OTHER
    lot: str | None = None
    joinery: bool = False
    by: str = "name"  # how its kind was told: name, first page, or not at all

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name

    @property
    def suffix(self) -> str:
        return PurePosixPath(self.path).suffix.lower()


@dataclass
class Dce:
    files: list[DceFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def of(self, kind: Kind) -> list[DceFile]:
        return [f for f in self.files if f.kind == kind]

    @property
    def cctp(self) -> DceFile | None:
        return _one(self.of(Kind.CCTP))

    @property
    def dpgf(self) -> DceFile | None:
        books = [f for f in self.of(Kind.DPGF) if f.suffix in {".xlsx", ".xlsm"}]
        return _one(books)


_READABLE = {".pdf": 0, ".docx": 1, ".xlsx": 0, ".xlsm": 1, ".md": 2, ".txt": 3}


def _one(found: list[DceFile]) -> DceFile | None:
    """The joinery lot's file when it is told apart, else the only one, else none. The
    same piece given twice (a PDF and its Word file) counts once: the PDF, which has pages."""
    joinery = [f for f in found if f.joinery] or found
    readable = [f for f in joinery if f.suffix in _READABLE]
    pieces = {PurePosixPath(f.path).with_suffix("").as_posix().lower() for f in readable}
    if len(pieces) != 1:
        return None
    return min(readable, key=lambda f: _READABLE[f.suffix])


# --------------------------------------------------------------------------- unpack


class DceError(ValueError):
    """The folder cannot be taken: too large, too many files, or a damaged archive."""


@dataclass(frozen=True)
class Limits:
    total_bytes: int = 500 * 1024 * 1024
    files: int = 1000
    depth: int = 3
    ratio: int = 200  # an entry's unpacked size over its packed size: more is a zip bomb


_SKIP = re.compile(r"(^|/)(__macosx|\.ds_store|thumbs\.db|desktop\.ini|~\$)|(^|/)\.", re.I)


def unpack(items: Iterable[tuple[str, bytes]], limits: Limits = Limits()) -> Dce:
    """The folder's files, archives opened, with their paths inside the folder."""
    dce = Dce()
    total = 0

    def take(path: str, data: bytes, depth: int) -> None:
        nonlocal total
        path = _clean(path)
        if not path or _SKIP.search(path):
            return
        if path.lower().endswith(".zip") or (data[:4] == b"PK\x03\x04" and _not_office(path)):
            if depth >= limits.depth:
                raise DceError(f"archives nested more than {limits.depth} deep: {path}")
            # the archive sent is the folder itself; one inside it is a folder of it
            prefix = f"{path.removesuffix('.zip')}/" if depth else ""
            for inner, content in _entries(data, limits):
                take(prefix + inner, content, depth + 1)
            return
        suffix = PurePosixPath(path).suffix.lower()
        if suffix in {".rar", ".7z"}:
            dce.skipped.append(path)
            return
        if suffix in _TOOL_SUFFIX:
            return
        total += len(data)
        if total > limits.total_bytes:
            raise DceError(f"the folder is larger than {limits.total_bytes // 2**20} MB")
        if len(dce.files) >= limits.files:
            raise DceError(f"the folder holds more than {limits.files} files")
        dce.files.append(DceFile(path=path, data=data))

    for path, data in items:
        take(path, data, 0)
    _drop_common_root(dce)
    return dce


def _not_office(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() not in {
        ".docx",
        ".xlsx",
        ".xlsm",
        ".pptx",
        ".odt",
        ".ods",
    }


def _entries(data: bytes, limits: Limits) -> Iterable[tuple[str, bytes]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise DceError("the archive is damaged or not a zip") from exc
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            if info.file_size > limits.total_bytes:
                raise DceError(f"an entry of the archive is too large: {info.filename}")
            if info.compress_size and info.file_size / info.compress_size > limits.ratio:
                raise DceError(f"an entry of the archive unpacks too far: {info.filename}")
            yield _clean(_name(info)), archive.read(info)


def _name(info: zipfile.ZipInfo) -> str:
    """The entry's name; old Windows archives store it in code page 437 without saying."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        try:
            return info.filename.encode("cp437").decode("cp850")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return info.filename


def _clean(path: str) -> str:
    """A path inside the folder: forward slashes, no drive, no '..', no empty parts."""
    parts = [p for p in path.replace("\\", "/").split("/") if p not in {"", ".", ".."}]
    if parts and re.fullmatch(r"[A-Za-z]:", parts[0]):
        parts = parts[1:]
    return "/".join(parts)


def _drop_common_root(dce: Dce) -> None:
    """A folder dropped whole puts its own name before every path: leave it out."""
    roots = {f.path.split("/", 1)[0] for f in dce.files if "/" in f.path}
    if len(roots) == 1 and all("/" in f.path for f in dce.files):
        root = roots.pop() + "/"
        for f in dce.files:
            f.path = f.path.removeprefix(root)


# --------------------------------------------------------------------------- sort


def kind_of_name(path: str) -> tuple[Kind, bool, str | None]:
    """The kind a file's path says, whether it says the joinery lot, and the lot number."""
    said = fold(re.sub(r"[_\-.+()\[\]]+", " ", path)).lower()
    said = re.sub(r"\s+", " ", said)
    name = fold(re.sub(r"[_\-.+()\[\]]+", " ", PurePosixPath(path).stem)).lower()
    lot = _LOT.search(said)
    joinery = bool(_JOINERY.search(said)) and not _OTHER_JOINERY.search(said)
    number = lot.group(1) if lot else None
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in _PLAN_SUFFIX:
        return Kind.PLAN, joinery, number
    if suffix in _PHOTO_SUFFIX:
        return Kind.PHOTO, joinery, number
    for kind, pattern in _PATTERNS:
        if pattern.search(name):
            if number is None and kind in {Kind.CCTP, Kind.DPGF}:
                prefix = _LOT_PREFIX.match(name)
                number = prefix.group(1) if prefix else None
            return kind, joinery, number
    # the folder the file sits in may say it: "Plans/RDC.pdf", "DIAGNOSTICS/rapport.pdf"
    for kind, pattern in _PATTERNS:
        if kind in {Kind.RC, Kind.AE}:  # two letters in a folder name say too little
            continue
        if pattern.search(said):
            return kind, joinery, number
    return Kind.OTHER, joinery, number


def sort(dce: Dce, first_page: Callable[[DceFile], str] | None = None) -> Dce:
    """Give each file its kind; a technical spec or price breakdown of another lot than
    the joinery's is told apart once the joinery lot is known."""
    for f in dce.files:
        f.kind, f.joinery, f.lot = kind_of_name(f.path)
        if f.kind is Kind.OTHER and first_page and f.suffix in {".pdf", ".docx"}:
            text = first_page(f)[:_FIRST_PAGE_CHARS]
            if text:
                found, joinery, lot = kind_of_name(re.sub(r"\s+", " ", text))
                if found is not Kind.OTHER and found is not Kind.PLAN:
                    f.kind, f.by = found, "first page"
                    f.joinery = f.joinery or joinery
                    f.lot = f.lot or lot
        if f.kind is Kind.OTHER:
            f.by = "none"
    _other_lots(dce, Kind.CCTP, Kind.CCTP_OTHER)
    _other_lots(dce, Kind.DPGF, Kind.DPGF_OTHER)
    return dce


def _other_lots(dce: Dce, kind: Kind, other: Kind) -> None:
    """Once a file names the joinery lot, a spec or price breakdown of another lot is set
    apart; one with the joinery lot's number is the joinery's even if it does not say so."""
    found = dce.of(kind)
    lots = {f.lot for f in dce.files if f.joinery and f.lot and f.kind in {Kind.CCTP, Kind.DPGF}}
    if len(found) <= 1 or not (lots or any(f.joinery for f in found)):
        return
    for f in found:
        if f.joinery or (f.lot is not None and f.lot in lots):
            f.joinery = True
            continue
        f.kind = other


def first_page(f: DceFile) -> str:
    """The words of a PDF's first page or a Word file's first paragraphs; empty when the
    file cannot be read (a scan, a damaged file)."""
    try:
        if f.suffix == ".pdf":
            import pypdfium2 as pdfium  # noqa: PLC0415

            pdf = pdfium.PdfDocument(f.data)
            try:
                if len(pdf) == 0:
                    return ""
                page = pdf[0]
                text = page.get_textpage().get_text_range()
                page.close()
                return str(text)
            finally:
                pdf.close()
        if f.suffix == ".docx":
            import docx  # noqa: PLC0415

            paragraphs = docx.Document(io.BytesIO(f.data)).paragraphs[:40]
            return "\n".join(p.text for p in paragraphs)
    except Exception:
        return ""
    return ""


__all__ = [
    "Dce",
    "DceError",
    "DceFile",
    "Kind",
    "Limits",
    "first_page",
    "kind_of_name",
    "sort",
    "unpack",
]
