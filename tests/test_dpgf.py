"""DPGF intake: priced lines read from a workbook and given to the items they price."""

from __future__ import annotations

import io

import pytest
from openpyxl import Workbook, load_workbook

from zelles.domain.dpgf import DpgfLine, article_number, link_lines, marks_in
from zelles.ingest.dpgf import read_dpgf
from zelles.recap import draft_recap, recap_to_xlsx

from .test_recap import _book


def _workbook(sheets: dict[str, list[list[object]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


DPGF = _workbook(
    {
        "Garde": [["Opération de construction"], ["Lot 02"]],
        "Lot 02": [
            ["LOT 02 MENUISERIES EXTERIEURES"],
            [],
            ["N°", "Désignation", "U", "Qté client", "Qté entreprise", "P.U. HT", "Montant HT"],
            ["02", "MENUISERIES EXTERIEURES"],
            ["02.2", "Fenêtres PVC"],
            [None, "Fenêtre 2 vantaux M1 - 1200 x 1350", "U", 4],
            [None, "Fenêtre 1 vantail M2 L 600 x H 900", "U", "3"],
            ["02.3", "Porte d'entrée P1", "U", 1],
            ["2,3,1", "Ferme-porte", "U", "PM"],
            ["02.9", "Habillages", "ml", None],
        ],
    }
)


def test_lines_are_read_below_the_header_and_take_their_section_number() -> None:
    lines = read_dpgf(DPGF, "dpgf.xlsx")
    assert [(ln.row, ln.number, ln.quantity) for ln in lines] == [
        (6, "2.2", 4.0),
        (7, "2.2", 3.0),
        (8, "2.3", 1.0),
        (9, "2.3.1", None),
        (10, "2.9", None),
    ]
    window = lines[0]
    assert window.sheet == "Lot 02" and window.unit == "U"
    assert window.marks == ("M1",) and window.dimensions == ("1200 x 1350",)
    assert lines[1].dimensions == ("600 x 900",)
    assert lines[3].for_memory and lines[3].unit is None
    assert lines[4].line() == "? ml · Habillages (row 10)"  # left for the bidder


def test_a_header_without_names_still_finds_numbers_and_designations() -> None:
    data = _workbook(
        {
            "DPGF": [
                ["", "", "U", "Qté indicative", "PU", "Total"],
                ["07.4.1", "Châssis fixe pentagonal ME02", "U", 2],
                ["07.4.2 1", "Fenêtre oscillo-battante ME01", "U", 6],
            ]
        }
    )
    lines = read_dpgf(data, "dpgf.xlsx")
    assert [(ln.number, ln.marks, ln.quantity) for ln in lines] == [
        ("7.4.1", ("ME02",), 2.0),
        ("7.4.2", ("ME01",), 6.0),
    ]


def test_an_old_excel_file_is_refused_with_a_hint() -> None:
    with pytest.raises(ValueError, match=r"\.xlsx"):
        read_dpgf(b"", "dpgf.xls")


@pytest.mark.parametrize(
    ("text", "number"),
    [("07.4.1", "7.4.1"), ("5,1,1,1", "5.1.1.1"), ("07.4.2 1", "7.4.2"), ("C.1.1", None)],
)
def test_article_numbers_lose_leading_zeros_and_commas(text: str, number: str | None) -> None:
    assert article_number(text) == number


def test_marks_are_whole_words_only() -> None:
    assert marks_in("Châssis ME02, SR01ab") == ("ME02", "SR01ab")
    assert marks_in("BA-F1-01 fenêtre") == ()


def test_each_line_goes_to_the_item_it_prices() -> None:
    book, _ = _book()  # 2.2 Fenêtres PVC M1, 2.3 Porte d'entrée P1
    links = link_lines(book, read_dpgf(DPGF, "dpgf.xlsx"))
    assert [[ln.row for ln in lines] for lines in links.by_item] == [[6, 7], [8, 9]]
    assert [ln.row for ln in links.unlinked] == [10]


def test_a_dpgf_numbered_its_own_way_links_by_mark() -> None:
    book, _ = _book()
    line = DpgfLine(sheet="s", row=4, number=None, designation="Porte P1", marks=("P1",))
    chapter = DpgfLine(sheet="s", row=5, number="2", designation="Menuiseries")
    links = link_lines(book, [line, chapter])
    assert links.by_item[1] == [line]
    assert links.unlinked == [chapter]


def test_the_recap_lists_each_item_s_lines_and_the_rest() -> None:
    book, name = _book()
    recap = draft_recap(book, filename=name, dpgf=read_dpgf(DPGF, "dpgf.xlsx"))
    window = recap.columns[1]
    assert window.codes == ["M1", "M2"]  # the DPGF adds the M2 mark
    ws = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    rows = {row[0]: row for row in ws["Recap"].iter_rows(values_only=True)}
    assert rows["DPGF lines"][2].splitlines()[0].startswith("4 U · M1 · 1200 x 1350")
    items = [row[0] for row in ws["DPGF"].iter_rows(min_row=2, values_only=True)]
    assert items.count("Not on an item") == 1


def test_a_recap_without_dpgf_has_no_dpgf_row() -> None:
    book, name = _book()
    ws = load_workbook(io.BytesIO(recap_to_xlsx(draft_recap(book, filename=name))))
    assert "DPGF" not in ws.sheetnames
    assert all(row[0] != "DPGF lines" for row in ws["Recap"].iter_rows(values_only=True))
