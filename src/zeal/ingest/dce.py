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
from collections.abc import Callable, Iterable, Set
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Any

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
    (Kind.DPGF, r"c?dpgf|d\.p\.g\.f|dpg|decomposition du prix global|bpu|dqe|bqe|"
                r"bordereau des prix|quantitatifs?|cadre de decomposition"),
    # a joinery schedule lists the frames: it goes with the drawings, it is no spec
    (Kind.PLAN, r"nomenclatures?|tableaux? des menuiseries|carnet des menuiseries"),
    (Kind.CCTP, r"cctp|c\.c\.t\.p|cahier des clauses techniques|clauses techniques particulieres|"
                r"descriptifs?"),
    (Kind.CCAP, r"ccap|c\.c\.a\.p|clauses administratives particulieres"),
    (Kind.RC, r"rc|r\.c|reglement de (la )?consultation|reglement consultation"),
    (Kind.AE, r"ae|acte (?:d.)?engagement|atri"),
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
    r"(?<![a-z])men(?:ui?)? ?ext|"
    r"fermetures?|occultations?|chassis|fenetres?|vitrerie|facades? (?:legeres?|vitrees?)|"
    r"murs? rideaux?"
)
_OTHER_JOINERY = re.compile(r"menuiseries? int|menuiserie interieure|agencement")
# "lot 5", "lot n°05", and the pieces shared by several: "lots 01 a 06", "lot 2 et 4 a 11"
_LOT = re.compile(
    r"(?<![a-z0-9])lots?\s*n?[°o.]?\s*(\d{1,3}(?:\s*(?:a|au|et|,|\s)\s*\d{1,3})*)(?!\d)"
)
_SPREADSHEET = {".xlsx", ".xlsm", ".xls", ".ods", ".csv"}
# a later issue of a piece: it replaces the first
_LATER = re.compile(
    r"(?<![a-z])(?:modif\w*|rectificatif|avenant|relance|ind(?:ice)? ?[b-z]|v[2-9])(?![a-z0-9])"
)
# what tells one issue of a piece from another: "V2", "indice C", "modificatif", "MAJ1205"
_VERSION = re.compile(r"(?<![a-z])(?:v|ver|version|rev)\s?(\d{1,2})(?!\d)")
_INDICE = re.compile(r"(?<![a-z])ind(?:ice)?\s?([a-z])(?![a-z])")
_CHANGE = re.compile(
    r"(?<![a-z])(?:modif\w*|rectif\w*|correctif|erratum|avenant|relance|maj|mis(?:e)? a jour|"
    r"report\w*)(?![a-z])"
)
_ISSUE_WORD = re.compile(
    r"(?:v|ver|version|rev|ind|indice)\d{0,2}|\d{4,8}|"
    r"(?:modif|rectif|correctif|erratum|avenant|relance|maj|mise|jour|report)\w*"
)
# a sub-lot: "lot 2B" of a lot split into 2A to 2E, each bid for apart
_SUB_LOT = re.compile(r"([a-h])(?![a-z0-9])")
_SUB_LETTERS = "ABCDEFGH"
# "05-CCTP menuiseries.pdf": a lot's own pieces often start with its number
_LOT_PREFIX = re.compile(r"^0*(\d{1,2})\s*[-_ ]")

_FIRST_PAGE_CHARS = 3000

# A line of the consultation rules' list of lots: "Lot n°05 : Menuiseries extérieures",
# "LOT 5 - MENUISERIES", or, in a table, "05 Menuiseries extérieures PVC".
_LOT_LINE = re.compile(
    r"^\s*(?P<lot>lots?\s*(?:n\s*[°o.]*|numero)?\s*)?0*(?P<n>\d{1,2})(?![\d,.]\d)"
    r"\s*(?:[-–—:.)/|]\s*)*(?P<title>[a-z].{2,120})$"
)
# what follows a number that is no lot's title: a range, a page, a count
_NOT_TITLE = re.compile(r"^(?:a|au|et|ou|lots?|pages?|jours?|mois|semaines?|ans?|ex\w*|%)(?![a-z])")
# the lot a window and door firm bids for, before shutters, glazing or curtain walls
_OWN_JOINERY = re.compile(
    r"menuiseries? (?:exterieures?|ext\b|pvc|alu\w*|mixtes?|bois[ -]alu\w*)|"
    r"(?<![a-z])men(?:ui?)? ?ext|(?<![a-z])mext?(?![a-z])|fenetres?|chassis"
)
_RULES_PAGES = 12


@dataclass
class DceFile:
    """One file of the folder: where it was, its bytes, and what it is."""

    path: str
    data: bytes
    kind: Kind = Kind.OTHER
    lot: str | None = None
    joinery: bool = False
    by: str = "name"  # how its kind was told: name, first page, or not at all
    earlier: bool = False  # a later issue of the same piece is in the folder

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name

    @property
    def suffix(self) -> str:
        return PurePosixPath(self.path).suffix.lower()


@dataclass(frozen=True)
class LotFound:
    """The joinery lot as the consultation rules list it."""

    numbers: str  # "5", or "4,5" when the rules list two joinery lots
    title: str  # as written: "Menuiseries extérieures PVC"
    path: str  # the piece it was read in
    page: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {"numbers": self.numbers, "title": self.title, "path": self.path, "page": self.page}


@dataclass
class Dce:
    files: list[DceFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    lot: LotFound | None = None  # the joinery lot, read in the rules

    def of(self, kind: Kind) -> list[DceFile]:
        return [f for f in self.files if f.kind == kind]

    @property
    def cctp(self) -> DceFile | None:
        return _one(self.of(Kind.CCTP))

    @property
    def dpgf(self) -> DceFile | None:
        books = [f for f in self.of(Kind.DPGF) if f.suffix in _BOOKS]
        return _one(books)


_READABLE = {".pdf": 0, ".docx": 1, ".xlsx": 0, ".xlsm": 1, ".xls": 2, ".md": 2, ".txt": 3}
_BOOKS = {".xlsx", ".xlsm", ".xls"}


def _one(found: list[DceFile]) -> DceFile | None:
    """The joinery lot's file when it is told apart, else the only one, else none. The
    same piece given twice (a PDF and its Word file) counts once: the PDF, which has pages."""
    found = [f for f in found if not f.earlier] or found
    joinery = [f for f in found if f.joinery] or found
    # the same bytes in two places (a folder copied, a zip sent twice) are one file
    readable = list({f.data: f for f in joinery if f.suffix in _READABLE}.values())
    pieces = _pieces(readable)
    if len(pieces) > 1:
        # a piece issued again ("modificatif", "indice B") replaces the first issue
        later = {k: v for k, v in pieces.items() if any(_LATER.search(_said(f.path)) for f in v)}
        pieces = later if len(later) == 1 else pieces
    if len(pieces) != 1:
        return None
    (files,) = pieces.values()
    return min(files, key=lambda f: _READABLE[f.suffix])


def _pieces(files: list[DceFile]) -> dict[str, list[DceFile]]:
    pieces: dict[str, list[DceFile]] = {}
    for f in files:
        pieces.setdefault(PurePosixPath(f.path).with_suffix("").as_posix().lower(), []).append(f)
    return pieces


def lots_of(lot: str | None) -> set[str]:
    """The lot numbers a file's lot stands for: "5", or "1,2,3" for a shared piece; a
    sub-lot ("2B") stands for its lot."""
    return {n.rstrip(_SUB_LETTERS) for n in lot.split(",")} if lot else set()


def _sub_lots(lot: str | None) -> set[str]:
    """The lots a file's lot stands for, sub-lots told apart: "2B" is not "2C"."""
    return set(lot.split(",")) if lot else set()


def _meet(mine: Set[str], lots: Set[str]) -> bool:
    """Whether two sets of lots share one; a lot without a letter holds its sub-lots."""
    return any(a == b or a == b.rstrip(_SUB_LETTERS) or a.rstrip(_SUB_LETTERS) == b
               for a in mine for b in lots)  # fmt: skip


def lot_numbers(said: str) -> str:
    """ "2 et 4 a 6" -> "2,4,5,6"; numbers without their leading zeros."""
    numbers: list[int] = []
    for part in re.split(r"\s*(?:et|,)\s*", said):
        # "00 01 03 a 18": numbers in a row, the last two a range
        words = re.findall(r"\d+|(?<![a-z])au?(?![a-z])", part)
        i = 0
        while i < len(words):
            if not words[i].isdigit():
                i += 1
                continue
            start = int(words[i])
            end = words[i + 2] if i + 2 < len(words) and not words[i + 1].isdigit() else ""
            if end.isdigit() and 0 <= int(end) - start < 100:
                numbers += range(start, int(end) + 1)
                i += 3
            else:
                numbers.append(start)
                i += 1
    return ",".join(str(n) for n in dict.fromkeys(numbers))


def _said(path: str) -> str:
    """A path as words: separators to spaces, glued words split, folded, lower case."""
    path = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", path)
    return re.sub(r"\s+", " ", fold(re.sub(r"[_\-.+()\[\]]+", " ", path)).lower())


# --------------------------------------------------------------------------- unpack


class DceError(ValueError):
    """The folder cannot be taken: too large, too many files, or a damaged archive."""


@dataclass(frozen=True)
class Limits:
    total_bytes: int = 1000 * 1024 * 1024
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
    said = _said(path)
    name = _said(PurePosixPath(path).stem)
    lot = _LOT.search(said)
    joinery = bool(_JOINERY.search(said)) and not _OTHER_JOINERY.search(said)
    number = lot_numbers(lot.group(1)) if lot else None
    sub = _SUB_LOT.match(said, lot.end()) if lot else None
    if number and sub and "," not in number:
        number += sub.group(1).upper()
    suffix = PurePosixPath(path).suffix.lower()
    kind = _kind(name, said, suffix)
    if number is None and kind in {Kind.CCTP, Kind.DPGF}:
        prefix = _LOT_PREFIX.match(name)
        number = str(int(prefix.group(1))) if prefix else None
    return kind, joinery, number


def _kind(name: str, said: str, suffix: str) -> Kind:
    if suffix in _PLAN_SUFFIX:
        return Kind.PLAN
    if suffix in _PHOTO_SUFFIX:
        return Kind.PHOTO
    kind = next((k for k, pattern in _PATTERNS if pattern.search(name)), None)
    # the folder the file sits in may say it: "Plans/RDC.pdf", "DIAGNOSTICS/rapport.pdf";
    # two letters in a folder name (RC, AE) say too little
    kind = kind or next(
        (k for k, p in _PATTERNS if k not in {Kind.RC, Kind.AE} and p.search(said)), Kind.OTHER
    )
    # a spec is written, never a spreadsheet: one in the "CCTP + DPGF" folder is the prices
    return Kind.DPGF if kind is Kind.CCTP and suffix in _SPREADSHEET else kind


Pages = Callable[[DceFile], list[tuple[int | None, str]]]


def sort(
    dce: Dce,
    first_page: Callable[[DceFile], str] | None = None,
    pages: Pages | None = None,
) -> Dce:
    """Give each file its kind; a technical spec or price breakdown of another lot than
    the joinery's is told apart once the joinery lot is known: from the consultation
    rules' list of lots when ``pages`` reads them, else from the files' own names."""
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
    for path in newer_issues((f.path, f.kind) for f in dce.files):
        next(f for f in dce.files if f.path == path).earlier = True
    if pages:
        dce.lot = _lot_in_rules(dce, pages)
    if dce.lot and _names_disagree(dce, lots_of(dce.lot.numbers)):
        rules = next((f for f in dce.files if f.path == dce.lot.path), None)
        # only the consultation rules outweigh a file named for the windows lot
        if rules is None or rules.kind is not Kind.RC:
            dce.lot = None
    known: Set[str] = lots_of(dce.lot.numbers) if dce.lot else frozenset()
    _other_lots(dce, Kind.CCTP, Kind.CCTP_OTHER, known)
    _other_lots(dce, Kind.DPGF, Kind.DPGF_OTHER, known)
    if first_page and dce.cctp is None:
        _cctp_by_cover(dce, first_page, known)
    if pages and dce.cctp is None:
        _common_cctp(dce, pages, known)
    return dce


def issue_of(path: str) -> int:
    """How far along a piece's issues its path says it is: 0 for the first issue, 1 for a
    modified one or V1, 2 for V2 or indice C."""
    said = _said(path)
    level = max((int(n) for n in _VERSION.findall(said)), default=0)
    letters = _INDICE.findall(said)
    if letters:
        level = max(level, ord(letters[-1]) - ord("a"))
    return max(level, 1) if _CHANGE.search(said) else level


def _core(path: str) -> str:
    """A piece's name without what tells its issues apart or its place in the folder."""
    words = _said(PurePosixPath(path).stem).split()
    kept = [w for w in words if not (w.isalpha() and len(w) == 1) and not _ISSUE_WORD.fullmatch(w)]
    return " ".join(kept[1:] if kept and kept[0].isdigit() else kept)


def newer_issues(files: Iterable[tuple[str, str]]) -> dict[str, str]:
    """For a piece given in several issues (a consultation rules reissued "V2", in a
    "Modif" folder), each earlier issue's path and the latest's. Pieces their names do not
    tell apart are left as they are, so a lot's own piece is never taken for a reissue."""
    groups: dict[tuple[str, str], list[str]] = {}
    for path, kind in files:
        groups.setdefault((kind, _core(path)), []).append(path)
    newer: dict[str, str] = {}
    for paths in groups.values():
        if len(paths) < 2:
            continue
        top = max(issue_of(p) for p in paths)
        latest = [p for p in paths if issue_of(p) == top]
        # the latest issue once, maybe as a PDF and its Word file
        if len({PurePosixPath(p).with_suffix("").as_posix() for p in latest}) != 1:
            continue
        newer.update({p: latest[0] for p in paths if issue_of(p) < top})
    return newer


def _common_cctp(dce: Dce, pages: Pages, known: Set[str]) -> None:
    """One spec for every lot: an estimator opens it at its contents and goes to the
    joinery lot's chapter. Among the specs no lot number sets apart, the only one whose
    first pages list the joinery lot (the rules' number, else a joinery title) is the
    joinery's; its other lots' chapters are left aside when it is read."""
    candidates = [
        f
        for f in dce.of(Kind.CCTP)
        if not f.earlier and (not f.lot or known <= lots_of(f.lot)) and f.suffix in _READABLE
    ]
    found = []
    for piece in _pieces(candidates).values():
        f = min(piece, key=lambda f: _READABLE[f.suffix])
        text = "\n".join(t for _, t in pages(f)[:_RULES_PAGES])
        listed = {n for n, _ in lots_listed(text)}
        if (known and known <= listed) or (not known and joinery_lots(text)):
            found.append(f)
    if len(found) == 1:
        found[0].joinery, found[0].by = True, "contents"


def _names_window_lot(f: DceFile) -> bool:
    said = _said(f.path)
    return bool(_OWN_JOINERY.search(said)) and not _OTHER_JOINERY.search(said)


def _names_disagree(dce: Dce, known: Set[str]) -> bool:
    """A spec or price breakdown named for the windows lot carries another number."""
    return any(
        f.kind in {Kind.CCTP, Kind.DPGF}
        and _names_window_lot(f)
        and lots_of(f.lot)
        and not lots_of(f.lot) & known
        for f in dce.files
    )


def lots_listed(text: str) -> list[tuple[str, str]]:
    """The lots a text lists, as (number, title): lines that say "lot" and a number, and
    tables of three numbers or more in a row with their titles."""
    found: list[tuple[str, str, bool]] = []
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        said = fold(line).lower()
        m = _LOT_LINE.match(said)
        if not m or _NOT_TITLE.match(m["title"]):
            continue
        title = line[m.start("title") :] if len(said) == len(line) else m["title"]
        title = re.sub(r"(?:\s*\.{3,}|\s+\.?)\s*\d{0,3}$", "", title).strip(" .:-–—")
        found.append((str(int(m["n"])), title, bool(m["lot"])))
    listed = [(n, title) for n, title, named in found if named]
    # a table of lots: numbers that follow each other, the lot word only in its header
    run: list[tuple[str, str]] = []
    for n, title, named in [*found, ("0", "", False)]:
        if not named and run and int(n) == int(run[-1][0]) + 1:
            run.append((n, title))
            continue
        if len(run) >= 3:
            listed += run
        run = [(n, title)] if not named else []
    return listed


def joinery_lots(text: str) -> tuple[str, str] | None:
    """The joinery lot a text lists, as ("5", its title), or ("4,5", first title) when it
    lists two; none when it lists none or no lot at all."""
    joinery = [
        (n, title)
        for n, title in lots_listed(text)
        if _JOINERY.search(fold(title).lower()) and not _OTHER_JOINERY.search(fold(title).lower())
    ]
    # the lot whose title starts with windows, then one that names them, then any joinery:
    # "Porte automatique en menuiserie aluminium" is a door lot, not the windows'
    led = [(n, t) for n, t in joinery if _OWN_JOINERY.match(fold(t).lower())]
    own = led or [(n, t) for n, t in joinery if _OWN_JOINERY.search(fold(t).lower())] or joinery
    numbers = list(dict.fromkeys(n for n, _ in own))
    if not numbers or len(numbers) > 3:
        return None
    return ",".join(numbers), own[0][1]


def _lot_in_rules(dce: Dce, pages: Pages) -> LotFound | None:
    """The joinery lot as the consultation rules list it; the contract terms or the
    tender form when the rules are not there or do not list it."""
    readable = [f for f in dce.files if f.suffix in {".pdf", ".docx", ".md", ".txt"}]
    order = {Kind.RC: 0, Kind.CCAP: 1, Kind.AE: 2}
    rules = sorted(
        (f for f in readable if f.kind in order),
        key=lambda f: (order[f.kind], f.earlier, -issue_of(f.path), f.path),
    )
    for f in rules:
        for page, text in pages(f)[:_RULES_PAGES]:
            found = joinery_lots(text)
            if found:
                return LotFound(found[0], found[1], f.path, page)
    return None


_COVER_CHARS = 800
_SPEC = next(p for k, p in _PATTERNS if k is Kind.CCTP)


def _cctp_by_cover(
    dce: Dce, first_page: Callable[[DceFile], str], known: Set[str] = frozenset()
) -> None:
    """When the names leave the joinery lot's spec unknown, the covers may say it: among
    several specs, the one whose cover names the joinery lot; with none named, a written
    piece whose cover says it is the technical spec."""

    def cover(f: DceFile) -> str:
        return _said(first_page(f)[:_COVER_CHARS]) if f.suffix in {".pdf", ".docx"} else ""

    def names_joinery(head: str) -> bool:
        if known:
            lot = _LOT.search(head)
            if lot and lots_of(lot_numbers(lot.group(1))) <= known:
                return True
        return bool(_JOINERY.search(head)) and not _OTHER_JOINERY.search(head)

    specs = dce.of(Kind.CCTP)
    if len(specs) > 1:
        for f in specs:
            if names_joinery(cover(f)):
                f.joinery, f.by = True, "first page"
        return
    if specs:
        return
    written = [f for f in dce.files if f.kind in {Kind.OTHER, Kind.DPGF, Kind.CCTP_OTHER}]
    found = [(f, head) for f in written if _SPEC.search(head := cover(f))]
    for f, head in found:
        f.kind, f.by = Kind.CCTP, "first page"
        f.joinery = f.joinery or names_joinery(head)


def _other_lots(dce: Dce, kind: Kind, other: Kind, known: Set[str] = frozenset()) -> None:
    """Once the joinery lot is known, a spec or price breakdown of another lot is set
    apart; one with the joinery lot's number is the joinery's even if it does not say so.
    The lot comes from the rules (``known``), else from the files that name the joinery."""
    found = dce.of(kind)
    if known:
        lots = known
        # the rules' lot has its own piece: one whose name says joinery under another
        # number is another joinery lot (shutters, glazing), not the firm's
        has_own = any(lots_of(f.lot) and lots_of(f.lot) <= known for f in found)
        for f in found:
            mine = lots_of(f.lot)
            if mine and mine <= known:
                f.joinery = True
            elif (
                mine
                and not mine & known
                and (has_own or not f.joinery)
                and not _names_window_lot(f)
            ):
                f.kind, f.joinery = other, False
        return
    pieces = [f for f in dce.files if f.joinery and f.kind in {Kind.CCTP, Kind.DPGF}]
    own = [_sub_lots(f.lot) for f in pieces if len(_sub_lots(f.lot)) == 1]
    lots = set().union(*own) if own else set().union(*(_sub_lots(f.lot) for f in pieces))
    if len(found) <= 1 or not (lots or any(f.joinery for f in found)):
        return
    for f in found:
        if f.joinery or (lots and _sub_lots(f.lot) == lots):
            f.joinery = True
        elif f.lot is not None and not _meet(_sub_lots(f.lot), lots):
            f.kind = other
        # no lot named (one spec for every lot), or several with the joinery's among them:
        # the file stays what it is, behind the joinery lot's own if there is one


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


def rules_pages(f: DceFile) -> list[tuple[int | None, str]]:
    """The words of the first pages of a PDF, a Word file or a text, page by page; where
    the consultation rules list the lots. Empty when the file cannot be read."""
    try:
        if f.suffix == ".pdf":
            import pypdfium2 as pdfium  # noqa: PLC0415

            pdf = pdfium.PdfDocument(f.data)
            try:
                found: list[tuple[int | None, str]] = []
                for n in range(min(len(pdf), _RULES_PAGES)):
                    page = pdf[n]
                    found.append((n + 1, str(page.get_textpage().get_text_range())))
                    page.close()
                return found
            finally:
                pdf.close()
        if f.suffix == ".docx":
            import docx  # noqa: PLC0415

            paragraphs = docx.Document(io.BytesIO(f.data)).paragraphs[:600]
            return [(None, "\n".join(p.text for p in paragraphs))]
        if f.suffix in {".md", ".txt"}:
            return [(None, f.data.decode("utf-8", "replace"))]
    except Exception:
        return []
    return []


__all__ = [
    "Dce",
    "DceError",
    "DceFile",
    "Kind",
    "Limits",
    "LotFound",
    "first_page",
    "issue_of",
    "joinery_lots",
    "kind_of_name",
    "lot_numbers",
    "lots_listed",
    "newer_issues",
    "rules_pages",
    "sort",
    "unpack",
]
