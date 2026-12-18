"""Parsers turn uploaded bytes into a normalized ParsedDocument.

Default stack, all permissively licensed and CPU-only:

* PDF  -> pypdfium2 (text + line boxes for highlighting). Pages without a text
  layer (scans) are OCR'd with Tesseract, or with Docling when only Docling is
  installed; Docling then reads those pages only, not the whole document.
* DOCX -> converted to PDF with LibreOffice when available (keeps pages and
  boxes for highlighting), else parsed with python-docx (headings, tables).
* TXT / MD -> read as is.

Docling can be enabled for complex layouts (``ZEAL_PARSER=docling``).
"""

from __future__ import annotations

import importlib.util
import io
import logging
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Collection, Iterable
from pathlib import Path
from typing import Any, Protocol

from zeal.domain.documents import BBox, Block, BlockKind, Page, ParsedDocument
from zeal.ingest.cleaning import clean_text
from zeal.ingest.furniture import strip_furniture
from zeal.ingest.outline import Heading, detect_heading, opens
from zeal.ingest.pdf_lock import PDFIUM

log = logging.getLogger(__name__)

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT = "text/plain"
SUPPORTED_SUFFIXES = {".pdf": PDF, ".docx": DOCX, ".txt": TEXT, ".md": TEXT}


class UnsupportedDocumentError(ValueError):
    """Raised for files we cannot parse."""


def sniff_media_type(data: bytes, filename: str) -> str:
    """Detect the media type from magic bytes, falling back to the extension."""
    if data.startswith(b"%PDF"):
        return PDF
    suffix = Path(filename).suffix.lower()
    if data.startswith(b"PK\x03\x04") and suffix == ".docx":
        return DOCX
    if suffix in (".txt", ".md"):
        try:
            data[:4096].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UnsupportedDocumentError("text file is not UTF-8") from exc
        return TEXT
    raise UnsupportedDocumentError(f"unsupported file type: {filename!r}")


class Parser(Protocol):
    name: str

    def parse(self, data: bytes, filename: str) -> ParsedDocument: ...


# --------------------------------------------------------------------------- helpers
# A line that holds only an article number, or a number and the rank of one of its
# entries: "02.3.4", "8.3.1 3", printed apart from its title.
_LONE_NUMBER = re.compile(r"^\d{1,2}(?:\.\d{1,4}){1,5}\.?(?:\s+[1-9]\d?)?$")
# A title printed before its article number: "Portes extérieures 8.3.1".
_NUMBER_LAST = re.compile(
    r"^(?P<title>[A-ZÀ-Ý].{0,140}?(?:[^\W\d_]|\)))\s+(?P<number>\d{1,2}(?:\.\d{1,4}){1,5})$"
)
# A line an article number opens, before a title or a rank and a title: its contents
# entry "8.3.1 Portes extérieures 35", its numbered entries "8.3.1 1 Bloc-porte …".
_OPENS_LINE = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,4}){1,5})\.?\s+(?:\d{1,2}\s+)?[A-ZÀ-Ý]")


def opened_numbers(lines: Iterable[str]) -> set[str]:
    """The article numbers that open a line of a document."""
    return {m.group(1) for line in lines if (m := _OPENS_LINE.match(clean_text(line)))}


# An article's ranked entry: its number, its rank and its title ("8.3.1 2 Fenêtre 2
# vantaux - 155 x 210 cm" is the second priced opening of article 8.3.1), or the number
# and rank alone, printed apart from a title that wraps onto two lines.
_RANKED = re.compile(
    r"^(?P<number>\d{1,2}(?:\.\d{1,4}){1,4})\s+(?P<rank>[1-9]\d?)(?:\s+(?P<title>[A-ZÀ-Ý].*))?$"
)
# A line an article heads with its number and title.
_HEADS_LINE = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,4}){1,5})\.?\s+[A-ZÀ-Ý]")
Ranked = Collection[tuple[str, str]]


def ranked_entries(lines: Iterable[str]) -> set[tuple[str, str]]:
    """The ranked entries of a document's articles, as (number, rank).

    An article heads a line of its own ("8.3.1 Fenêtres", or "Fenêtres 8.3.1") and ranks
    its entries 1, 2, 3 … in reading order. A count before a title ("4.2 2 Portes
    vitrées") ranks nothing, as its article's ranks do not run from 1, and no rank gives
    the number of an article the document heads.
    """
    texts = [clean_text(line) for line in lines]
    headed = {m.group(1) for text in texts if (m := _HEADS_LINE.match(text))}
    headed |= {m["number"] for text in texts if (m := _NUMBER_LAST.match(text))}
    ranks: dict[str, list[int]] = {}
    for text in texts:
        if (m := _RANKED.match(text)) is not None and m["number"] in headed:
            ranks.setdefault(m["number"], []).append(int(m["rank"]))
    return {
        (number, str(rank))
        for number, found in ranks.items()
        if all(r in (1, last + 1) for last, r in zip([0, *found[:-1]], found, strict=True))
        for rank in found
        if f"{number}.{rank}" not in headed
    }


# The size a ranked entry's title gives the opening it prices: "155 x 210 cm", "1,20 x
# 2,15", "largeur 300 cm". A sheet's gauge ("inox 30/10") or a count is no size.
_SIZE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:mm|cm|m)?\s*[x×]\s*\d+|\d+(?:[.,]\d+)?\s*(?:mm|cm|m)\b",
    re.IGNORECASE,
)


def _ranked_heading(number: str, rank: str, title: str, ranked: Ranked) -> Heading | None:
    """An article's ranked entry as a heading one level under it: "8.3.1 2 Fenêtre …"
    is entry 8.3.1.2, so its price line finds it by number. Its title gives the size of
    the opening it prices: a line with none is a part or a clause of the article."""
    title = title.strip().rstrip(" :.-–")
    if (number, rank) not in ranked or not title or not _SIZE.search(title):
        return None
    entry = f"{number}.{rank}"
    return Heading(level=entry.count(".") + 1, number=entry, title=title)


def _number_last(line: str, opened: Collection[str]) -> Heading | None:
    """A title printed before its article number ("Portes extérieures 8.3.1"), when that
    number also opens another line of the document: the article's contents entry or its
    numbered entries. A measure or a phone number at the end of a line opens none."""
    m = _NUMBER_LAST.match(line)
    if m is None or m["number"] not in opened:
        return None
    return detect_heading(f"{m['number']} {m['title']}")


def _same_row(a: BBox | None, b: BBox | None) -> bool:
    return a is not None and b is not None and abs(a.y0 - b.y0) < 2.0


# A title line that ends on a word no title ends on runs on to the next line:
# "10 INSTALLATION DE" / "PERSIENNES SUR" / "FENETRES DE L'ETAGE".
_OPEN_END = re.compile(
    r"(?:^|\s)(?:de|du|des|d['’]|sur|en|à|au|aux|et|ou|pour|avec|par|dans|sous|la|le|les|"
    r"l['’]|entre)$",
    re.IGNORECASE,
)


# A line of text cut on such a word goes on below, even in capitals that read as a title:
# "… À COMPTABILISER POUR" / "MEMOIRE EN VARIANTE", "… POUR MEMOIRE A" / "COMPTABILISER".
_CUT_LINE = re.compile(rf"{_OPEN_END.pattern}|(?-i:\b[A-ZÀ-Ý]{{2,}}\s+A)$", re.IGNORECASE)


class _LineGrouper:
    """Group a page's lines into headings and paragraphs, keeping boxes for highlighting."""

    def __init__(self, page: int | None, opened: Collection[str] = (), ranked: Ranked = ()) -> None:
        self.page = page
        self.opened = opened  # the article numbers that open a line of the document
        self.ranked = ranked  # the ranked entries of its articles
        self.blocks: list[Block] = []
        self.buffer: list[str] = []
        self.boxes: list[BBox | None] = []
        self.last_bottom: float | None = None
        self.last_height: float | None = None
        self.pending: tuple[str, BBox | None] | None = None  # a lone number awaiting its title
        # the lines of the last block, while it is a paragraph just flushed
        self.flushed: tuple[list[str], list[BBox | None]] | None = None

    def flush(self) -> None:
        self.flushed = None
        if self.buffer:
            text = clean_text(" ".join(self.buffer))
            if text:
                kind = BlockKind.LIST_ITEM if text[:1] in "-*" else BlockKind.PARAGRAPH
                self.blocks.append(
                    Block(kind=kind, text=text, page=self.page, bbox=_union(self.boxes))
                )
                self.flushed = (self.buffer, self.boxes)
        self.buffer, self.boxes = [], []

    def heading(self, heading: Heading, box: BBox | None) -> None:
        self.flush()
        self.blocks.append(
            Block(
                kind=BlockKind.HEADING,
                text=heading.label,
                page=self.page,
                bbox=box,
                heading_level=heading.level,
            )
        )
        self.flushed = None
        self.last_bottom = box.y1 if box else None
        if heading.rest:
            self.buffer.append(heading.rest)
            self.boxes.append(box)

    def numbered(self, number: str, title: str) -> Heading | None:
        """The heading an article number printed apart makes with its title: a ranked
        entry's when it carries a rank, the article's otherwise."""
        if (m := _RANKED.match(number)) is not None:
            return _ranked_heading(m["number"], m["rank"], title, self.ranked)
        return detect_heading(f"{number.rstrip('.')} {title}")

    def ranked_line(self, line: str) -> Heading | None:
        m = _RANKED.match(line)
        if m is None or m["title"] is None:
            return None
        return _ranked_heading(m["number"], m["rank"], m["title"], self.ranked)

    def lone_number(self, line: str, box: BBox | None) -> None:
        """An article number printed apart from its title, before or after it on the row:
        level with the first line of a title that wraps, it follows the whole title."""
        start = next((k for k in range(len(self.buffer)) if _same_row(self.boxes[k], box)), None)
        if start is not None:
            found = self.numbered(line, " ".join(self.buffer[start:]))
            if found is not None:
                del self.buffer[start:], self.boxes[start:]
                self.heading(found, box)
                return
        elif self.title_flushed(line, box):
            return
        self.pending = (line, box)

    def title_flushed(self, line: str, box: BBox | None) -> bool:
        """A ranked entry's number and rank level with the first line of a title that
        went into the paragraph above, as its last line opened with a dash: "Ensemble
        vitré à deux vantaux" / "- 380 x 220 cm", then "8.2.1 2"."""
        if self.flushed is None or len(self.buffer) > 1 or not _RANKED.match(line):
            return False
        lines, boxes = self.flushed
        start = next((k for k in range(len(lines)) if _same_row(boxes[k], box)), None)
        if start is None:
            return False
        found = self.numbered(line, " ".join([*lines[start:], *self.buffer]))
        if found is None:
            return False
        self.blocks.pop()
        self.buffer, self.boxes = lines[:start], boxes[:start]  # the text above it stays
        self.heading(found, box)
        return True

    def ranked_wrap(self, line: str, box: BBox | None) -> bool:
        """Join a ranked entry whose title wraps onto this short line with its size, the
        number and rank printed first: "6.2.1 3 Châssis fixe … - 300 x" / "250 cm"."""
        if not self.buffer or len(line) > 40 or not _SIZE.search(line):
            return False
        for start in (len(self.buffer) - 1, len(self.buffer) - 2):
            m = _RANKED.match(self.buffer[start]) if start >= 0 else None
            if m is None:
                continue
            rest = self.buffer[start + 1 :]
            if m["title"] is not None and not rest:
                title = f"{m['title']} {line}"
            elif m["title"] is None and len(rest) == 1:  # level with its title's first line
                if not _same_row(self.boxes[start], self.boxes[start + 1]):
                    return False
                title = f"{rest[0]} {line}"
            else:
                return False
            found = _ranked_heading(m["number"], m["rank"], title, self.ranked)
            if found is None:
                return False
            heading_box = _union([*self.boxes[start:], box])
            del self.buffer[start:], self.boxes[start:]
            self.heading(found, heading_box)
            return True
        return False

    def take_pending(self, line: str, box: BBox | None) -> bool:
        """Join a pending number to this line when they form a heading on one row."""
        if self.pending is None:
            return False
        number, number_box = self.pending
        self.pending = None
        found = self.numbered(number, line)
        if found is not None and (number_box is None or _same_row(number_box, box)):
            self.heading(found, box)
            return True
        self.buffer.append(number)
        self.boxes.append(number_box)
        return False

    def continue_title(self, heading: Heading, box: BBox | None) -> bool:
        """Join an unnumbered title line to the title just above when that one is cut."""
        if self.buffer or not self.blocks or heading.number is not None or heading.is_lot:
            return False
        last = self.blocks[-1]
        if last.kind != BlockKind.HEADING or not (_OPEN_END.search(last.text) or opens(last.text)):
            return False
        if box is None or last.bbox is None or box.y0 - last.bbox.y1 > 0.8 * (box.y1 - box.y0):
            return False
        self.blocks[-1] = last.model_copy(
            update={"text": f"{last.text} {heading.label}", "bbox": last.bbox.union(box)}
        )
        self.last_bottom = box.y1
        return True

    def goes_on(self, heading: Heading) -> bool:
        """Whether a line that reads as an unnumbered title goes on with the text above."""
        return (
            heading.number is None
            and not heading.is_lot
            and bool(self.buffer)
            and _CUT_LINE.search(self.buffer[-1]) is not None
        )

    def add(self, raw: str, box: BBox | None) -> None:
        line = clean_text(raw)
        if not line:
            self.flush()
            self.last_bottom = None
            return
        if _LONE_NUMBER.match(line):
            self.lone_number(line, box)
            return
        if self.take_pending(line, box) or self.ranked_wrap(line, box):
            return
        heading = detect_heading(line) or _number_last(line, self.opened) or self.ranked_line(line)
        if heading is not None and self.goes_on(heading):
            heading = None
        if heading is not None:
            if not self.continue_title(heading, box):
                self.heading(heading, box)
            return
        starts_item = line[:1] in "-*" or line[:2] in ("o ", "> ")
        big_gap = (
            box is not None
            and self.last_bottom is not None
            and self.last_height is not None
            and box.y0 - self.last_bottom > 0.8 * self.last_height
        )
        if starts_item or big_gap:
            self.flush()
        self.buffer.append(line)
        self.boxes.append(box)
        if box is not None:
            self.last_bottom, self.last_height = box.y1, box.y1 - box.y0

    def finish(self) -> list[Block]:
        if self.pending is not None:
            self.buffer.append(self.pending[0])
            self.boxes.append(self.pending[1])
            self.pending = None
        self.flush()
        return self.blocks


def _blocks_from_lines(
    lines: Iterable[tuple[str, BBox | None]],
    page: int | None,
    opened: Collection[str] | None = None,
    ranked: Ranked | None = None,
) -> list[Block]:
    """Group lines into headings and paragraphs, keeping boxes for highlighting.

    ``opened`` holds the article numbers that open a line of the whole document, and
    ``ranked`` the ranked entries of its articles; without them, those of these lines.
    """
    lines = list(lines)
    if opened is None:
        opened = opened_numbers(text for text, _ in lines)
    if ranked is None:
        ranked = ranked_entries(text for text, _ in lines)
    grouper = _LineGrouper(page, opened, ranked)
    for raw, box in lines:
        grouper.add(raw, box)
    return grouper.finish()


def _union(boxes: list[BBox | None]) -> BBox | None:
    box: BBox | None = None
    for b in boxes:
        if b is not None:
            box = b if box is None else box.union(b)
    return box


def _tesseract_available() -> bool:
    if shutil.which("tesseract") is None:
        return False
    try:
        import pytesseract  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


def _docling_available() -> bool:
    return importlib.util.find_spec("docling") is not None


def ocr_engine() -> str | None:
    """The OCR engine used for pages without text: Tesseract first, Docling second."""
    if _tesseract_available():
        return "tesseract"
    if _docling_available():
        return "docling"
    return None


# --------------------------------------------------------------------------- PDF
class PdfiumParser:
    """Fast, permissive PDF parser based on pdfium."""

    name = "pdfium"

    def __init__(
        self,
        *,
        ocr: bool = True,
        ocr_language: str = "fra",
        reread: Callable[[str], bool] | None = None,
        ocr_most: int | None = None,
    ) -> None:
        self.ocr = ocr
        self.ocr_language = ocr_language
        # pages whose text layer says too little to trust (a page of images under a
        # header, a font that gives no real letters) are read again by OCR, at most
        # ``ocr_most`` of them
        self.reread = reread
        self.ocr_most = ocr_most

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        import pypdfium2 as pdfium  # noqa: PLC0415

        doc = ParsedDocument(filename=filename, media_type=PDF, parser=self.name)
        with PDFIUM:
            pdf = pdfium.PdfDocument(data)
            pages = len(pdf)
        raw: list[tuple[list[tuple[str, BBox | None]], float | None]] = []
        try:
            for index in range(pages):
                with PDFIUM:  # page by page, so another thread waits a page, not a book
                    page = pdf[index]
                    try:
                        width, height = page.get_size()
                        raw.append((self._lines(page, height), height))
                    finally:
                        page.close()
                doc.pages.append(Page(number=index + 1, width=width, height=height))
            textless = [i for i, (lines, _) in enumerate(raw) if sum(len(t) for t, _ in lines) < 20]
            if self.reread is not None:
                reread, blank = self.reread, set(textless)
                textless = [
                    i
                    for i, (lines, _) in enumerate(raw)
                    if i in blank or reread("\n".join(t for t, _ in lines))
                ]
            if self.ocr and self.ocr_most is not None and len(textless) > self.ocr_most:
                doc.warnings += [
                    f"page {i + 1} was not read by OCR: over {self.ocr_most} pages"
                    for i in textless[self.ocr_most :]
                ]
                textless = textless[: self.ocr_most]
            if textless and self.ocr:
                self._ocr_pages(pdf, textless, raw, doc)
        finally:
            with PDFIUM:
                pdf.close()
        opened = opened_numbers(text for lines, _ in raw for text, _ in lines)
        ranked = ranked_entries(text for lines, _ in raw for text, _ in lines)
        for page_info, lines in zip(doc.pages, strip_furniture(raw), strict=True):
            blocks = _blocks_from_lines(lines, page_info.number, opened, ranked)
            doc.blocks.extend(blocks)
            page_info.text = "\n".join(b.text for b in blocks)
        return doc

    def _ocr_pages(
        self,
        pdf: object,
        indices: list[int],
        raw: list[tuple[list[tuple[str, BBox | None]], float | None]],
        doc: ParsedDocument,
    ) -> None:
        """Replace the lines of pages without text by OCR, in place."""
        engine = ocr_engine()
        found: dict[int, list[tuple[str, BBox | None]]] = {}
        if engine == "tesseract":
            for index in indices:
                found[index] = self._ocr(pdf, index)
        elif engine == "docling":
            try:
                found = docling_ocr(pdf, indices)
            except Exception as exc:  # a failed OCR must not lose the text pages
                log.warning("Docling OCR failed: %s", exc)
                doc.warnings.append(f"Docling OCR failed: {exc}")
            else:
                doc.parser = f"{self.name}+docling-ocr"
        for index in indices:
            if found.get(index):
                raw[index] = (found[index], raw[index][1])
                doc.pages[index].ocr = True
            elif not raw[index][0] or sum(len(t) for t, _ in raw[index][0]) < 20:
                reason = "OCR found no text" if engine else "OCR is unavailable"
                doc.warnings.append(f"page {index + 1} has no text layer and {reason}")

    @staticmethod
    def _lines(page: object, page_height: float) -> list[tuple[str, BBox | None]]:
        textpage = page.get_textpage()  # type: ignore[attr-defined]
        try:
            count = textpage.count_chars()
            text = textpage.get_text_range(0, count)
            if len(text) != count:  # rare (non-UCS-2 text): fall back to one call per char
                text = "".join((textpage.get_text_range(i, 1) or " ")[:1] for i in range(count))
            boxes = [
                None if text[i].isspace() else textpage.get_charbox(i, loose=True)
                for i in range(count)
            ]
            return lines_from_chars(text, boxes, page_height)
        finally:
            textpage.close()

    def _ocr(self, pdf: Any, index: int) -> list[tuple[str, BBox | None]]:
        import pytesseract  # noqa: PLC0415

        scale = 300 / 72
        with PDFIUM:  # rendered with the lock, read by Tesseract without it
            page = pdf[index]
            try:
                bitmap = page.render(scale=scale)
                try:
                    image = bitmap.to_pil().copy()
                finally:
                    bitmap.close()
            finally:
                page.close()
        data = pytesseract.image_to_data(
            image, lang=self.ocr_language, output_type=pytesseract.Output.DICT
        )
        rows: dict[tuple[int, int, int], list[int]] = {}
        for i, word in enumerate(data["text"]):
            if word.strip():
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                rows.setdefault(key, []).append(i)
        lines: list[tuple[str, BBox | None]] = []
        for indices in rows.values():
            words = " ".join(data["text"][i] for i in indices)
            x0 = min(data["left"][i] for i in indices) / scale
            y0 = min(data["top"][i] for i in indices) / scale
            x1 = max(data["left"][i] + data["width"][i] for i in indices) / scale
            y1 = max(data["top"][i] + data["height"][i] for i in indices) / scale
            lines.append((words, BBox(x0=x0, y0=y0, x1=x1, y1=y1)))
        return lines


def lines_from_chars(
    text: str,
    boxes: list[tuple[float, float, float, float] | None],
    page_height: float,
) -> list[tuple[str, BBox | None]]:
    """Split pdfium's page text into lines, each with the union box of its characters.

    pdfium's own text assembly keeps hyphens and small capitals intact
    ("NF EN 14351-1", "Emissivité"), which per-rectangle extraction does not:
    it returns the hyphen and a small-capital initial as separate rectangles.
    Boxes are (left, bottom, right, top) in PDF units; BBox uses a top-left origin.
    """
    lines: list[tuple[str, BBox | None]] = []
    start = 0
    for end in [*(i for i, c in enumerate(text) if c == "\n"), len(text)]:
        line = text[start:end].replace("\r", "").strip()
        chars = [b for b in boxes[start:end] if b is not None and b[2] > b[0]]
        start = end + 1
        if not line:
            continue
        box = (
            BBox(
                x0=min(b[0] for b in chars),
                y0=page_height - max(b[3] for b in chars),
                x1=max(b[2] for b in chars),
                y1=page_height - min(b[1] for b in chars),
            )
            if chars
            else None
        )
        lines.append((line, box))
    return lines


# --------------------------------------------------------------------------- DOCX
class DocxParser:
    """Structural DOCX parser: heading styles, paragraphs and tables, no pages."""

    name = "python-docx"

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        import docx  # noqa: PLC0415
        from docx.table import Table  # noqa: PLC0415
        from docx.text.paragraph import Paragraph  # noqa: PLC0415

        source = docx.Document(io.BytesIO(data))
        doc = ParsedDocument(filename=filename, media_type=DOCX, parser=self.name)
        body = source.element.body
        for child in body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                para = Paragraph(child, source)
                text = clean_text(para.text)
                if not text:
                    continue
                style = (para.style.name if para.style is not None else "") or ""
                style_level = _style_heading_level(style)
                heading = detect_heading(text, style_level=style_level)
                if heading is not None:
                    doc.blocks.append(
                        Block(
                            kind=BlockKind.HEADING, text=heading.label, heading_level=heading.level
                        )
                    )
                else:
                    kind = BlockKind.LIST_ITEM if "list" in style.lower() else BlockKind.PARAGRAPH
                    doc.blocks.append(Block(kind=kind, text=text))
            elif tag == "tbl":
                table = Table(child, source)
                rows = []
                for row in table.rows:
                    cells = [clean_text(c.text) for c in row.cells]
                    deduped = [c for i, c in enumerate(cells) if i == 0 or c != cells[i - 1]]
                    rows.append(" | ".join(deduped))
                text = "\n".join(r for r in rows if r.strip(" |"))
                if text:
                    doc.blocks.append(Block(kind=BlockKind.TABLE, text=text))
        doc.warnings.append(
            "DOCX parsed without pagination: install LibreOffice for page citations"
        )
        return doc


def _style_heading_level(style: str) -> int | None:
    lowered = style.lower()
    for prefix in ("heading", "titre", "title"):
        if lowered.startswith(prefix):
            digits = "".join(c for c in lowered if c.isdigit())
            return int(digits) if digits else 1
    return None


def docx_to_pdf(data: bytes, *, timeout_s: float = 120.0, suffix: str = ".docx") -> bytes | None:
    """Convert DOCX (or another word processor file: `suffix` .doc, .rtf, .odt) to PDF with
    LibreOffice headless. Returns None if unavailable."""
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if binary is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(data)
        try:
            subprocess.run(  # noqa: S603 - fixed argv, no shell
                [
                    binary,
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp,
                    str(src),
                ],
                check=True,
                capture_output=True,
                timeout=timeout_s,
                env={"HOME": tmp, "PATH": "/usr/bin:/bin:/usr/local/bin"},
            )
        except (subprocess.SubprocessError, OSError) as exc:
            log.warning("LibreOffice conversion failed: %s", exc)
            return None
        out = Path(tmp) / "input.pdf"
        return out.read_bytes() if out.exists() else None


# --------------------------------------------------------------------------- text
class TextParser:
    name = "text"

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        text = data.decode("utf-8")
        doc = ParsedDocument(filename=filename, media_type=TEXT, parser=self.name)
        lines = [
            (line.lstrip("#").strip() if line.startswith("#") else line, None)
            for line in text.splitlines()
        ]
        doc.blocks = _blocks_from_lines(lines, None)
        return doc


# --------------------------------------------------------------------------- docling
def _docling_box(box: object, page_height: float) -> BBox:
    """Docling boxes may use a bottom-left origin; BBox uses a top-left one."""
    left, top, right, bottom = (float(getattr(box, k)) for k in ("l", "t", "r", "b"))
    if str(getattr(box, "coord_origin", "")).upper().endswith("TOPLEFT"):
        return BBox(x0=left, y0=top, x1=right, y1=bottom)
    return BBox(x0=left, y0=page_height - top, x1=right, y1=page_height - bottom)


def _docling_convert(data: bytes, filename: str) -> object:  # pragma: no cover - optional
    from docling.datamodel.base_models import DocumentStream  # noqa: PLC0415
    from docling.document_converter import DocumentConverter  # noqa: PLC0415

    stream = DocumentStream(name=filename, stream=io.BytesIO(data))
    with PDFIUM:  # Docling reads PDFs with PDFium too
        return DocumentConverter().convert(stream).document


def docling_ocr(pdf: object, indices: list[int]) -> dict[int, list[tuple[str, BBox | None]]]:
    """OCR some pages of an open pdfium document with Docling.

    Only those pages are copied into a new PDF, so a 60-page CCTP with a scanned
    annex costs a few seconds, not a full Docling run. Returns lines per page index.
    """
    import pypdfium2 as pdfium  # noqa: PLC0415

    with PDFIUM:
        subset = pdfium.PdfDocument.new()
        try:
            subset.import_pages(pdf, pages=indices)
            buffer = io.BytesIO()
            subset.save(buffer)
        finally:
            subset.close()
        heights = {}
        for n, i in enumerate(indices):
            page = pdf[i]  # type: ignore[index]
            try:
                heights[n + 1] = page.get_size()[1]
            finally:
                page.close()
    source = _docling_convert(buffer.getvalue(), "ocr.pdf")
    lines: dict[int, list[tuple[str, BBox | None]]] = {}
    for item, _level in source.iterate_items():  # type: ignore[attr-defined]
        text = clean_text(getattr(item, "text", "") or "")
        prov = getattr(item, "prov", None)
        if not text or not prov:
            continue
        page_no = int(prov[0].page_no)
        if page_no not in heights:
            continue
        box = _docling_box(prov[0].bbox, heights[page_no])
        lines.setdefault(indices[page_no - 1], []).append((text, box))
    return lines


class DoclingParser:
    """Layout-aware parser (tables, reading order) for difficult PDFs. Optional extra."""

    name = "docling"

    def parse(self, data: bytes, filename: str) -> ParsedDocument:  # pragma: no cover - optional
        source: Any = _docling_convert(data, filename)
        doc = ParsedDocument(filename=filename, media_type=PDF, parser=self.name)
        heights: dict[int, float] = {}
        for number, page in getattr(source, "pages", {}).items():
            size = getattr(page, "size", None)
            if size is not None:
                heights[int(number)] = float(size.height)
                doc.pages.append(
                    Page(number=int(number), width=float(size.width), height=float(size.height))
                )
        for item, _level in source.iterate_items():
            label = str(getattr(item, "label", "")).lower()
            if "table" in label and hasattr(item, "export_to_markdown"):
                text, kind = item.export_to_markdown(source), BlockKind.TABLE
            else:
                text = clean_text(getattr(item, "text", "") or "")
                kind = (
                    BlockKind.HEADING
                    if "header" in label or "title" in label
                    else BlockKind.PARAGRAPH
                )
            if not text:
                continue
            page_no, bbox = None, None
            if getattr(item, "prov", None):
                prov = item.prov[0]
                page_no = int(prov.page_no)
                bbox = _docling_box(prov.bbox, heights.get(page_no, 0.0))
            level = None
            if kind == BlockKind.HEADING:
                heading = detect_heading(text, style_level=1)
                level = heading.level if heading else 1
            doc.blocks.append(
                Block(kind=kind, text=text, page=page_no, bbox=bbox, heading_level=level)
            )
        for page in doc.pages:
            page.text = "\n".join(b.text for b in doc.blocks if b.page == page.number)
        return doc


# --------------------------------------------------------------------------- facade
def parse_document(
    data: bytes,
    filename: str,
    *,
    parser: str = "auto",
    ocr: bool = True,
    ocr_language: str = "fra",
    convert_docx: bool = True,
    reread: Callable[[str], bool] | None = None,
    ocr_most: int | None = None,
) -> tuple[ParsedDocument, bytes | None]:
    """Parse bytes into a ParsedDocument.

    Returns the document and, when available, a PDF rendition used for page
    images and highlights (the original PDF, or a DOCX converted to PDF).
    """
    media_type = sniff_media_type(data, filename)
    if media_type == TEXT:
        return TextParser().parse(data, filename), None

    pdf_bytes: bytes | None = data if media_type == PDF else None
    if media_type == DOCX and convert_docx:
        pdf_bytes = docx_to_pdf(data)
    if media_type == DOCX and pdf_bytes is None:
        return DocxParser().parse(data, filename), None

    assert pdf_bytes is not None
    if parser == "docling":
        doc = DoclingParser().parse(pdf_bytes, filename)
    else:
        doc = PdfiumParser(
            ocr=ocr, ocr_language=ocr_language, reread=reread, ocr_most=ocr_most
        ).parse(pdf_bytes, filename)
    doc.filename = filename
    if media_type == DOCX:
        doc.media_type = DOCX
        doc.parser = f"libreoffice+{doc.parser}"
    return doc, pdf_bytes
