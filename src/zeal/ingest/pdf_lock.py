"""One thread at a time in PDFium.

PDFium, the PDF engine pypdfium2 wraps, is not thread-safe: two threads in it at once,
even on two different documents, can crash the whole process. That happened on a real
folder when the summary looked at its PDFs while the tender's job and its asbestos
surveys were being read in other threads. Every call into PDFium holds `PDFIUM`, and each
object it gives (document, page, text page, bitmap) is closed while the lock is held, so
no finalizer runs PDFium code later from another thread. Slow work that needs no PDFium
(OCR of a rendered page) runs with the lock released."""

from __future__ import annotations

import threading
from typing import Any

PDFIUM = threading.RLock()


def page_text(pdf: Any, index: int) -> str:
    """The text layer of one page of an open `pdfium.PdfDocument`, its page closed after."""
    with PDFIUM:
        page = pdf[index]
        try:
            textpage = page.get_textpage()
            try:
                return str(textpage.get_text_range())
            finally:
                textpage.close()
        finally:
            page.close()


__all__ = ["PDFIUM", "page_text"]
