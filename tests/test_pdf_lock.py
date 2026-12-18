"""PDFium is not thread-safe: every call into it holds one lock."""

from __future__ import annotations

import re
import subprocess
import sys
import textwrap
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "zeal"

# Ten threads reading PDFs at once through every reader that uses PDFium. Run apart, as
# without the lock it crashes the process (a segfault or an abort, not an exception).
_STRESS = textwrap.dedent(
    """
    import sys, threading
    from pathlib import Path
    from fpdf import FPDF
    from zeal.asbestos import glance
    from zeal.ingest.dce import DceFile, first_page, rules_pages
    from zeal.ingest.parsers import parse_document
    from zeal.rendering import render_page
    from zeal.summary import text_layer

    def pdf(tag):
        doc = FPDF()
        doc.set_font("helvetica", size=11)
        for n in range(6):
            doc.add_page()
            for k in range(30):
                doc.cell(0, 6, f"{tag} line {n}.{k} windows Uw 1,3", new_x="LMARGIN", new_y="NEXT")
        return bytes(doc.output())

    books = [pdf(f"book {i}") for i in range(4)]
    path = Path(sys.argv[1])
    path.write_bytes(books[0])
    errors = []

    def work(kind):
        try:
            for r in range(4):
                data = books[(kind + r) % len(books)]
                if kind == 0:
                    parse_document(data, "spec.pdf")
                elif kind == 1:
                    text_layer(data, "piece.pdf")
                elif kind == 2:
                    glance(data, "survey.pdf")
                elif kind == 3:
                    piece = DceFile(path="rules.pdf", data=data)
                    first_page(piece)
                    rules_pages(piece)
                else:
                    render_page(path, 1 + r, [])
        except BaseException as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=work, args=(k % 5,)) for k in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(errors)
    sys.exit(1 if errors else 0)
    """
)


def test_threads_reading_pdfs_at_once_do_not_crash(tmp_path: Path) -> None:
    run = subprocess.run(
        [sys.executable, "-c", _STRESS, str(tmp_path / "page.pdf")],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert run.returncode == 0, (run.returncode, run.stdout[-500:], run.stderr[-500:])


def test_every_module_using_pdfium_holds_the_lock() -> None:
    using = [
        path
        for path in SRC.rglob("*.py")
        if re.search(r"^\s*import pypdfium2", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]
    assert using  # the guard looks at something
    unlocked = [
        str(path.relative_to(SRC))
        for path in using
        if path.name != "pdf_lock.py" and "with PDFIUM" not in path.read_text(encoding="utf-8")
    ]
    assert not unlocked, f"PDFium used without the lock in {unlocked}"
