"""The go/no-go summary of a tender: what an agency reads first to decide whether to answer.

It gathers what the readers found, under fixed headings: the joinery lot and where the
works are, the frame materials and how much joinery the lot holds, the dates and terms of
the consultation and contract, the asbestos surveys' pages on joinery, and what the folder
holds, lacks, or gives no text to read. Each fact keeps its passage, page and file; a
fact no document gives is listed as not found. It decides nothing for the reader."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from zeal.asbestos import garbled
from zeal.domain.dpgf import DpgfLine
from zeal.domain.items import ItemKind, materials_in
from zeal.domain.spec import RequirementStatus, SpecField, SpecSheet
from zeal.ingest.pdf_lock import PDFIUM
from zeal.recap import Recap, RecapValue
from zeal.terms import FIELDS

# pieces whose words a reader uses or an estimator must read: a scan among them is read
# by OCR, slowly, or not at all
WRITTEN = frozenset(
    {"cctp", "dpgf", "rc", "ccap", "ae", "asbestos", "lead", "thermal", "acoustic", "survey"}
)
# the pieces a consultation is expected to hold, in the order an estimator looks for them
EXPECTED = ("rc", "ccap", "ae", "cctp", "dpgf")
_FEW_MARKS = 20  # a page number, a stamp: no text to read
_SHOWN = 3  # asbestos passages shown; the asbestos step lists them all
# a unit that counts openings: "U", "pce", "ens" (an assembly: a window with its fixed light)
_COUNTED = re.compile(
    r"u|un|unite|unites|nb|nombre|pce|pc|pcs|piece|pieces|nbre|ens|ensembles?|ensbl"
)
# a line that prices a part of the item, not more of it: a shutter's switch or motor
_PART = re.compile(
    r"\b(?:commandes?|automatismes?|motorisations?|moteurs?|t[ée]l[ée]commandes?|"
    r"interrupteurs?|inverseurs?|centralisations?|[ée]metteurs?|capteurs?|horloges?|"
    r"plus[- ]value|moins[- ]value)\b",
    re.IGNORECASE,
)


def text_layer(data: bytes, path: str) -> tuple[int, list[int]]:
    """A PDF's page count and the pages whose text layer gives nothing to read (a scan, a
    font that maps its letters to nothing), without OCR; (0, []) for any other file."""
    if not path.lower().endswith(".pdf"):
        return 0, []
    import pypdfium2 as pdfium  # noqa: PLC0415

    try:
        with PDFIUM:
            pdf = pdfium.PdfDocument(data)
            pages = len(pdf)
    except Exception:
        return 0, []
    try:
        empty: list[int] = []
        for i in range(pages):
            try:
                with PDFIUM:  # page by page: a parse in another thread waits a page
                    page = pdf[i]
                    try:
                        textpage = page.get_textpage()
                        try:
                            text = textpage.get_text_range()
                        finally:
                            textpage.close()
                    finally:
                        page.close()
            except Exception:  # a damaged page gives nothing to read
                text = ""
            if len("".join(text.split())) < _FEW_MARKS or garbled(text):
                empty.append(i + 1)
        return pages, empty
    finally:
        with PDFIUM:
            pdf.close()


def scan_folder(files: Iterable[tuple[str, str, bytes]]) -> list[dict[str, Any]]:
    """For each written PDF of the folder (`files` gives its path, kind and bytes), its
    pages and those with no text to read."""
    found = []
    for path, kind, data in files:
        if kind not in WRITTEN:
            continue
        pages, empty = text_layer(data, path)
        if pages:
            found.append({"path": path, "kind": kind, "pages": pages, "unread": empty})
    return found


def materials(sheet: SpecSheet, recap: Recap | None = None) -> list[dict[str, Any]]:
    """The frame materials of the joinery to supply, most used first: those the recap's
    windows, doors and glazed walls are made of, each with how many of their types are
    (an item's own material, else the clause it inherits). A material the CCTP only cites
    (another lot's, the old joinery's, a shutter's, a comparison) is no item's, so it is
    not shown. `made` lists each item with the passage it takes the material from. With no
    item that gives one, the materials the CCTP names, each with the
    first passage that names it."""
    found: dict[str, dict[str, Any]] = {}
    for column in recap.columns if recap else []:
        if column.kind is None or column.kind == ItemKind.SHUTTER:
            continue
        said = [v for cell in column.cells for v in cell if v.field == SpecField.FRAME_MATERIAL]
        # two materials it is given for the same thing are held from its cell and asked
        # which holds: both are the tender's (a steel frame with aluminium ones in it)
        said += [
            v
            for cell in column.to_check
            for v in cell
            if v.field == SpecField.FRAME_MATERIAL and v.asked
        ]
        # its own value, else what its heading names ("Portes acier") or the heading above
        # it ("Ensembles aluminium"), else the clause it inherits
        own = [v for v in said if not v.inherited]
        for heading in (column.title, column.group or ""):
            if not own and materials_in(heading):
                own = [RecapValue(value=heading, quote=heading)]
        own = own or said
        for material in sorted(set().union(*(materials_in(v.value) for v in own))):
            value = next(v for v in own if material in materials_in(v.value))
            entry = found.setdefault(
                material,
                {
                    "material": material,
                    "value": value.value,
                    "quote": value.quote or value.value,
                    "page": value.page,
                    "chunk_id": value.chunk_id,
                    "items": 0,
                    "made": [],
                },
            )
            entry["items"] += 1
            # each item made of it, with the passage that says so: a drop rule weighs them
            entry["made"].append(
                {"title": column.title, "quote": value.quote or value.value, "page": value.page}
            )
    if found:
        return sorted(found.values(), key=lambda m: -m["items"])
    for req in sheet.requirements:
        if req.field != SpecField.FRAME_MATERIAL or req.status == RequirementStatus.INVALID:
            continue
        for material in sorted(materials_in(req.value)):
            if material in found:
                continue
            quote = req.citation.quote if req.citation else req.value
            found[material] = {
                "material": material,
                "value": req.value,
                "quote": quote,
                "page": req.citation.page if req.citation else None,
                "chunk_id": req.citation.chunk_id if req.citation else None,
            }
    return list(found.values())


def _unit(line: DpgfLine) -> bool:
    unit = re.sub(r"[^a-z]", "", (line.unit or "").lower().replace("é", "e").replace("è", "e"))
    return bool(_COUNTED.fullmatch(unit))


def items(recap: Recap) -> list[dict[str, Any]]:
    """The joinery items the CCTP describes, by kind, and how many units the DPGF prices
    for them where its lines count units (none where it gives no count). `uncounted` is
    how many items no DPGF line counts (a blank quantity is no count, never 0): their
    kind's units then fall short. `titles` are the items' headings; `fire` the items given
    a fire class of their own, with its passage."""
    kinds: dict[str, dict[str, Any]] = {}
    seen: set[tuple[str, int]] = set()
    for column in recap.columns:
        if column.kind is None:
            continue
        entry = kinds.setdefault(
            column.kind.value,
            {"kind": column.kind.value, "items": 0, "uncounted": 0, "titles": []},
        )
        entry["items"] += 1
        entry["titles"].append(column.title)
        # its own fire class (not a clause of its chapter): a fire door is a product apart
        fire = next(
            (v for cell in column.cells for v in cell
             if v.field == SpecField.FIRE_RATING and not v.inherited),
            None,
        )  # fmt: skip
        if fire is not None:
            entry.setdefault("fire", []).append(
                {"title": column.title, "value": fire.value, "quote": fire.quote or fire.value,
                 "page": fire.page}
            )  # fmt: skip
        counted = False
        for line in column.lines:
            if line.for_memory or not line.quantity:
                continue
            if not _unit(line) or _PART.search(line.designation):
                continue
            counted = True
            if (line.sheet, line.row) in seen:
                continue
            seen.add((line.sheet, line.row))
            entry["units"] = entry.get("units", 0) + line.quantity
        entry["uncounted"] += not counted
    return list(kinds.values())


def dpgf_lines(lines: Sequence[DpgfLine], filename: str) -> dict[str, Any]:
    """How the DPGF is filled: its lines, those priced for memory only, and those that
    leave the quantity to the bidder."""
    return {
        "filename": filename,
        "lines": len(lines),
        "for_memory": sum(line.for_memory for line in lines),
        "left": sum(line.quantity is None and not line.for_memory for line in lines),
    }


def _terms(terms: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Each field's first answer, and how many others the documents give; the fields no
    document gives."""
    given = terms.get("fields", {})
    first = {
        name: {**given[name][0], "others": len(given[name]) - 1}
        for name in FIELDS
        if given.get(name)
    }
    return first, [name for name in FIELDS if name not in first]


def _asbestos(found: dict[str, Any]) -> dict[str, Any]:
    pages = found.get("pages", [])
    joinery = [p for p in pages if p["reason"] == "joinery"]
    conclusions = [p for p in pages if p["reason"] == "conclusions"]
    return {
        "surveys": found.get("surveys", 0),
        "read": found.get("read", []),
        "unread": found.get("unread", []),
        "skipped": found.get("skipped", {}),
        "joinery": joinery[:_SHOWN],
        "joinery_count": len(joinery),
        "conclusions": conclusions[:1],
        "conclusions_count": len(conclusions),
    }


def summarise(
    *,
    listing: Sequence[dict[str, Any]],
    links: dict[str, str],
    lot: dict[str, Any] | None,
    terms: dict[str, Any] | None,
    asbestos: dict[str, Any] | None,
    scans: Sequence[dict[str, Any]] | None,
    sheet: SpecSheet | None,
    recap: Recap | None,
    dpgf: tuple[str, Sequence[DpgfLine]] | None,
    cctp: str,
    ocr: bool,
    pending: Sequence[str] = (),
) -> dict[str, Any]:
    """The summary from what each reader found: a part not read yet is None, and named in
    `pending` while a reader is still at work on it, so the summary can be shown at once
    and filled in as they end."""
    by_kind: dict[str, list[str]] = {}
    for f in listing:
        if not f.get("earlier"):
            by_kind.setdefault(f["kind"], []).append(f["path"])
    found_terms, missing_terms = _terms(terms) if terms else ({}, [])
    pieces = {kind: by_kind.get(kind, []) for kind in EXPECTED}
    pieces["cctp"] = pieces["cctp"] or [cctp]
    if dpgf:  # the one read, by its path in the folder when it came with it
        named = [f["path"] for f in listing if f["path"].rsplit("/", 1)[-1] == dpgf[0]]
        pieces["dpgf"] = named[:1] or [dpgf[0]]
    # a survey's pages the asbestos part already lists are not listed twice
    surveyed = (
        set(asbestos.get("unread", [])) | set(asbestos.get("skipped", {})) if asbestos else set()
    )
    return {
        "folder": bool(listing),
        "pending": list(pending),
        "lot": {**lot, "link": links.get(lot["path"])} if lot else None,
        "terms": found_terms,
        "missing_terms": missing_terms if terms and terms.get("read") else [],
        "terms_read": bool(terms and terms.get("read")),
        "materials": materials(sheet, recap) if sheet else [],
        "items": items(recap) if recap else [],
        "dpgf": dpgf_lines(dpgf[1], dpgf[0]) if dpgf else None,
        "asbestos": _asbestos(asbestos) if asbestos is not None else None,
        "pieces": pieces,
        "missing": [kind for kind in EXPECTED if not pieces[kind]] if listing else [],
        "lead": by_kind.get("lead", []),
        "studies": {kind: by_kind.get(kind, []) for kind in ("thermal", "acoustic")},
        "plans": len(by_kind.get("plan", [])),
        "earlier": sum(bool(f.get("earlier")) for f in listing),
        "unread": [s for s in scans or [] if s["unread"] and s["path"] not in surveyed],
        "ocr": ocr,
        "links": links,
    }


__all__ = ["WRITTEN", "items", "materials", "scan_folder", "summarise", "text_layer"]
