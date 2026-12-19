"""DPGF intake: priced lines read from a workbook and given to the items they price."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from zeal.domain.dpgf import DpgfLine, article_number, check_sizes, link_lines, marks_in
from zeal.domain.items import ItemBook, ItemKind, ItemSize, JoineryItem
from zeal.domain.sizes import sizes_in
from zeal.ingest.dpgf import read_dpgf
from zeal.recap import draft_recap, recap_to_xlsx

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


def test_an_estimating_software_s_export_spreads_a_line_over_several_rows() -> None:
    # a technical header, the readable one under it, then each line as its code, its
    # designation and where it goes, and a row with only its unit and quantity
    data = _workbook(
        {
            "Export": [
                ["CODE", "LIBELLE", "UNITE", "QTE", "PU", "MONTANT"],
                [],
                ["Code", "Désignation", "Unité", "Quantité", "Prix unitaire", "Montant"],
                ["3.1", "FENETRES"],
                ["3.1.1"],
                [None, "Fenêtre 2 vantaux ME01 - 1200 x 1350"],
                [None, "Localisation : logements"],
                [None, None, "U", 8],
                ["3.1.2"],
                [None, "Porte-fenêtre ME02 - 900 x 2150"],
                [None, None, "U", 2],
                ["3.2", "Porte d'entrée ME05", "U", 1],
            ]
        }
    )
    lines = read_dpgf(data, "export.xlsx")
    assert [(ln.number, ln.designation, ln.heading, ln.quantity) for ln in lines] == [
        (
            "3.1.1",
            "Fenêtre 2 vantaux ME01 - 1200 x 1350 Localisation : logements",
            "FENETRES",
            8.0,
        ),
        ("3.1.2", "Porte-fenêtre ME02 - 900 x 2150", "FENETRES", 2.0),
        ("3.2", "Porte d'entrée ME05", "FENETRES", 1.0),
    ]
    assert lines[0].marks == ("ME01",) and lines[0].dimensions == ("1200 x 1350",)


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
        ("7.4.2.1", ("ME01",), 6.0),  # the first entry ranked under 7.4.2
    ]


def _claiming(data: bytes, ref: str, empty_rows: int = 0) -> bytes:
    """The workbook with each sheet declaring the range ``ref``, as some exporters write it,
    and ``empty_rows`` rows without a value after its last one."""
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            body = source.read(info.filename)
            if info.filename.startswith("xl/worksheets/sheet"):
                xml = re.sub(
                    r'<dimension ref="[^"]*"\s*/>', f'<dimension ref="{ref}"/>', body.decode()
                )
                last = max(int(n) for n in re.findall(r'<row r="(\d+)"', xml))
                empty = "".join(f'<row r="{n}"/>' for n in range(last + 1, last + 1 + empty_rows))
                body = xml.replace("</sheetData>", f"{empty}</sheetData>").encode()
            target.writestr(info, body)
    return out.getvalue()


def test_a_sheet_is_read_by_the_cells_it_holds_not_the_range_it_declares(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openpyxl import load_workbook as open_workbook

    from zeal.ingest import dpgf

    monkeypatch.setattr(dpgf, "_MAX_ROWS", 50)
    data = _claiming(DPGF, "A1:XFD1048576", empty_rows=200)
    sheet = open_workbook(io.BytesIO(data), read_only=True)["Lot 02"]
    rows = dpgf._sheet_rows(sheet)
    # each row ends with its last value, and the rows stop at the bound
    assert len(rows) == 50 and max(len(row) for row in rows) == 7  # the header's
    assert rows[5][:2] == ["", "Fenêtre 2 vantaux M1 - 1200 x 1350"]
    assert [ln.row for ln in read_dpgf(data, "dpgf.xlsx")] == [6, 7, 8, 9, 10]


def test_a_workbook_with_more_cells_than_a_dpgf_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from zeal.ingest import dpgf

    monkeypatch.setattr(dpgf, "_MAX_CELLS", 20)  # the price list alone holds 31
    with pytest.raises(dpgf.DpgfTooLargeError, match="more than a DPGF holds"):
        read_dpgf(DPGF, "dpgf.xlsx")


def test_an_old_excel_file_is_read_like_a_current_one() -> None:
    # the same made-up DPGF, saved in the older format
    old = (Path(__file__).parent / "fixtures" / "dpgf_made_up.xls").read_bytes()
    assert read_dpgf(old, "dpgf.xls") == read_dpgf(DPGF, "dpgf.xlsx")
    with pytest.raises(ValueError, match=r"\.xls"):
        read_dpgf(b"", "dpgf.ods")


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("07.4.1", "7.4.1"),
        ("5,1,1,1", "5.1.1.1"),
        ("07.4.2 1", "7.4.2"),
        ("C.1.1", None),
        ("1.0016", None),  # a reference, not article 1
        ("3-01", "3-1"),  # a tender that numbers its articles with hyphens
        ("3-08-1 Châssis", "3-8-1"),
        ("3-01/02", None),  # a range
        ("12-2026", None),  # a month
    ],
)
def test_article_numbers_lose_leading_zeros_and_commas(text: str, number: str | None) -> None:
    assert article_number(text) == number


def test_marks_are_whole_words_only() -> None:
    assert marks_in("Châssis ME02, SR01ab et ME05bis") == ("ME02", "SR01ab", "ME05bis")
    assert marks_in("Fenêtre BA-F1-01 au R-1, niveau SS-1") == ("BA-F1-01",)
    assert marks_in("Châssis EME02 conforme RE-2020") == ()


def test_each_line_goes_to_the_item_it_prices() -> None:
    book, _ = _book()  # 2.2 Fenêtres PVC M1, 2.3 Porte d'entrée P1
    links = link_lines(book, read_dpgf(DPGF, "dpgf.xlsx"))
    assert [[ln.row for ln in lines] for lines in links.by_item] == [[6, 7], [8, 9]]
    assert [ln.row for ln in links.unlinked] == [10]


def test_a_ranked_entry_s_line_goes_to_that_entry_or_its_article() -> None:
    data = _workbook(
        {
            "DPGF": [
                ["N°", "Désignation", "U", "Qté"],
                ["6.2.1", "Fenêtres du bâtiment A"],
                ["6.2.1 1 ", "Fenêtre oscillo-battante - 120 x 135 cm", "U", 6],
                ["6.2.1 2 ", "Porte-fenêtre 2 vantaux - 140 x 215 cm", "U", 2],
                ["6.4 1 ", "Volet roulant électrique", "U", 8],
            ]
        }
    )
    lines = read_dpgf(data, "dpgf.xlsx")
    assert [ln.number for ln in lines] == ["6.2.1.1", "6.2.1.2", "6.4.1"]
    book = ItemBook(
        items=[
            JoineryItem(
                name="6.2.1.1 Fenêtre oscillo-battante - 120 x 135 cm", kind=ItemKind.WINDOW
            ),
            JoineryItem(
                name="6.2.1.2 Porte-fenêtre 2 vantaux - 140 x 215 cm", kind=ItemKind.WINDOW
            ),
            JoineryItem(name="6.4 Volets roulants", kind=ItemKind.SHUTTER),
        ]
    )
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[3], [4], [5]]


def test_a_dpgf_numbered_its_own_way_links_by_mark() -> None:
    book, _ = _book()
    line = DpgfLine(sheet="s", row=4, number=None, designation="Porte P1", marks=("P1",))
    chapter = DpgfLine(sheet="s", row=5, number="2", designation="Menuiseries")
    links = link_lines(book, [line, chapter])
    assert links.by_item[1] == [line.model_copy(update={"linked_by": "mark"})]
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


def test_each_cctp_size_says_whether_the_item_s_dpgf_lines_give_it() -> None:
    book, name = _book()  # the DPGF gives the window 1200 x 1350 and 600 x 900, the door none
    window, door = book.items
    window.sizes = [
        ItemSize(size="1200 x 1350", page=3),
        ItemSize(size="1300 x 1350", page=3),
        ItemSize(size="600 x 900/1100", page=3),  # sloped: its width and first height agree
        ItemSize(size="500 x 1350", page=3, note="part"),  # a DPGF need not give a part's
    ]
    door.sizes = [ItemSize(size="900 x 2150", quote="Porte de 0,90 x 2,15 m.", page=4)]
    recap = draft_recap(book, filename=name, dpgf=read_dpgf(DPGF, "dpgf.xlsx"))
    assert [s.dpgf for s in recap.columns[1].sizes] == [True, False, True, None]
    assert [s.dpgf for s in recap.columns[2].sizes] == [None]  # its lines give no size
    ws = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    rows = {row[0]: row for row in ws["Recap"].iter_rows(values_only=True)}
    assert rows["Sizes (mm)"][1:] == (
        None,
        "1200 x 1350 (p. 3) = DPGF\n1300 x 1350 (p. 3) ≠ DPGF\n600 x 900/1100 (p. 3) = DPGF\n"
        "500 x 1350 (part, p. 3)",
        "900 x 2150 (p. 4)",
    )
    sources = [r for r in ws["Sources"].iter_rows(values_only=True) if r[1] == "Sizes (mm)"]
    assert sources[-1][2:6] == ("900 x 2150", 4, None, "Porte de 0,90 x 2,15 m.")
    assert ("500 x 1350 (part)", 3) in [(r[2], r[3]) for r in sources]
    # without a DPGF, sizes are only shown
    assert [s.dpgf for s in draft_recap(book, filename=name).columns[1].sizes] == [None] * 4


def test_a_size_whose_sides_add_parts_up_shows_how_the_cctp_writes_it() -> None:
    book, name = _book()
    _, door = book.items
    door.sizes = [ItemSize(size="1020 x 3000", written="102 / 170+130", page=4)]
    ws = load_workbook(io.BytesIO(recap_to_xlsx(draft_recap(book, filename=name))))
    rows = {row[0]: row for row in ws["Recap"].iter_rows(values_only=True)}
    assert rows["Sizes (mm)"][3] == "1020 x 3000 (written 102 / 170+130, p. 4)"
    sources = [r for r in ws["Sources"].iter_rows(values_only=True) if r[1] == "Sizes (mm)"]
    assert sources[-1][2] == "1020 x 3000 (written 102 / 170+130)"


def test_an_item_the_cctp_gives_no_size_shows_the_sizes_of_its_dpgf_lines() -> None:
    book, name = _book()  # the CCTP gives no size; the DPGF gives the window two, the door none
    recap = draft_recap(book, filename=name, dpgf=read_dpgf(DPGF, "dpgf.xlsx"))
    window, door = recap.columns[1:]
    assert [s.line() for s in window.sizes] == [
        "1200 x 1350 (DPGF row 6)",
        "600 x 900 (DPGF row 7)",
    ]
    assert [s.dpgf for s in window.sizes] == [None, None]  # nothing to check them against
    assert door.sizes == []


def test_an_item_only_its_dpgf_prices_apart_says_so() -> None:
    book, name = _book()
    data = _workbook(
        {
            "DPGF": [
                ["N°", "Désignation", "U", "Qté"],
                ["02.2", "PSE1 Fenêtres PVC M1", "U", 4],
                ["02.3", "Porte d'entrée P1", "U", 1],
            ]
        }
    )
    recap = draft_recap(book, filename=name, dpgf=read_dpgf(data, "dpgf.xlsx"))
    window, door = recap.columns[1:]
    assert window.priced_apart is not None
    assert window.priced_apart.quote == "DPGF row 2: PSE1 Fenêtres PVC M1"
    assert door.priced_apart is None


def test_a_part_the_dpgf_prices_apart_is_the_item_s_own() -> None:
    whole = (
        "Ensemble de 2600 x 2200 composé d'une porte de 1000 x 2200 et d'un fixe de 1600 x 2200."
    )
    sizes = [
        ItemSize(size="2600 x 2200", quote=whole),
        ItemSize(size="1000 x 2200", quote=whole, note="part"),
        ItemSize(size="1600 x 2200", quote=whole, note="part"),
        ItemSize(size="900 x 2040", quote="Passage libre au moins 900 x 2040.", note="minimum"),
    ]

    def checked(*designations: str) -> list[tuple[str, str | None, bool | None]]:
        lines = [
            DpgfLine(sheet="DPGF", row=row, designation=d, dimensions=tuple(sizes_in(d)))
            for row, d in enumerate(designations, start=5)
        ]
        return [(s.size, s.note, dpgf) for s, dpgf in check_sizes(sizes, lines)]

    # a line that repeats the CCTP's sentence leaves the parts parts
    assert checked("Ensemble E1 2600 x 2200 dont porte 1000 x 2200 et fixe 1600 x 2200") == [
        ("2600 x 2200", None, True),
        ("1000 x 2200", "part", True),
        ("1600 x 2200", "part", True),
        ("900 x 2040", "minimum", None),
    ]
    # a line of its own prices the door apart: its size is the item's own
    assert checked("Ensemble E1 2600 x 2200", "Porte E1a 1000 x 2200") == [
        ("2600 x 2200", None, True),
        ("1000 x 2200", None, True),
        ("1600 x 2200", "part", None),  # a DPGF need not give a part's size
        ("900 x 2040", "minimum", None),
    ]
    # only the item's own size can differ, and nothing is checked against no size
    assert [dpgf for _, _, dpgf in checked("Ensemble E1 2400 x 2200")] == [False, None, None, None]
    assert [dpgf for _, _, dpgf in checked("Ensemble E1")] == [None] * 4


def test_a_recap_whose_items_have_no_size_has_no_size_row() -> None:
    book, name = _book()
    ws = load_workbook(io.BytesIO(recap_to_xlsx(draft_recap(book, filename=name))))
    assert all(row[0] != "Sizes (mm)" for row in ws["Recap"].iter_rows(values_only=True))


def test_unusual_headers_are_still_found() -> None:
    short_labels = [["Art.", "Désignation", "U", "Q MOE", "Q ENT"], ["1.1", "Fenêtre", "U", 3, 4]]
    two_rows = [["N°", "Désignation", "Unité", "Quantités", ""], ["", "", "", "Client", "Entr."]]
    two_rows.append(["1.1", "Fenêtre", "U", 3, None])
    no_unit_label = [["N°", "Désignation", "", "Quantité"], ["1.1", "Fenêtre", "u", 3]]
    no_unit_label.append(["1.2", "Porte", "ens", 1])
    one_label = [["Désignation", "", "U", "Qté"], ["1.1", "Fenêtre ME01", "U", 3]]
    one_label.append(["1.2", "Porte d'entrée ME02", "U", 1])
    for rows in (short_labels, two_rows, no_unit_label, one_label):
        lines = read_dpgf(_workbook({"DPGF": rows}), "dpgf.xlsx")
        assert lines, rows
        first = lines[0]
        assert (first.number, first.quantity) == ("1.1", 3.0), rows  # the client's quantity
        assert first.designation.startswith("Fenêtre"), rows


def test_totals_lot_heads_and_noted_rows() -> None:
    rows = [
        ["N°", "Désignation", "U", "Qté"],
        ["3", "LOT 3 MENUISERIES EXTERIEURES"],
        ["A", "Fenêtres"],
        [None, "Fenêtre type 1", "U", 2],
        [None, "Variante volet motorisé", "", "PM (variante)"],
        [None, "Sous-total fenêtres", "", 2],
    ]
    lines = read_dpgf(_workbook({"DPGF": rows}), "dpgf.xlsx")
    assert [(ln.designation, ln.number, ln.for_memory) for ln in lines] == [
        ("Fenêtre type 1", None, False),
        ("Variante volet motorisé", None, True),
    ]


def test_a_workbook_with_one_sheet_per_lot_reads_the_joinery_lot() -> None:
    def lot(title: str) -> list[list[object]]:
        return [[title], ["N°", "Désignation", "U", "Qté"], ["1.1", "Ouvrage", "U", 1]]

    data = _workbook(
        {
            "Lot 02": lot("LOT 02 GROS OEUVRE"),
            "Lot 05": lot("LOT 05 MENUISERIES EXTERIEURES ALUMINIUM"),
            "Lot 06": lot("LOT 06 MENUISERIES INTERIEURES"),
        }
    )
    assert [ln.sheet for ln in read_dpgf(data, "dpgf.xlsx")] == ["Lot 05"]


def test_a_whole_chapter_item_prices_no_deeper_line() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(name="1 Menuiseries", kind=ItemKind.WINDOW),
            JoineryItem(name="1.5 Porte d'entrée", kind=ItemKind.DOOR),
        ]
    )
    lines = [
        DpgfLine(sheet="s", row=2, number="1.2", designation="Fenêtre"),
        DpgfLine(sheet="s", row=3, number="1.5", designation="Porte"),
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[], [3]]
    assert links.by_item[1][0].linked_by == "number"
    assert links.unlinked == [lines[0]]


def test_text_beside_a_column_of_codes_is_the_designation() -> None:
    rows = [
        ["N°", "Désignation", "", "U", "Qté"],
        ["1.0", "Installation de chantier", "", "ft", 1],
        ["1.1", "PSE1a", "Fenêtre oscillo-battante 1200 x 1350", "U", 2],
        ["1.2", "PSE1b", "Porte-fenêtre 900 x 2150", "U", 1],
    ]
    lines = read_dpgf(_workbook({"DPGF": rows}), "dpgf.xlsx")
    assert [ln.designation.split()[0] for ln in lines] == ["Installation", "PSE1a", "PSE1b"]
    assert [ln.dimensions for ln in lines] == [(), ("1200 x 1350",), ("900 x 2150",)]


def test_a_lot_number_in_the_number_column_is_no_section() -> None:
    rows = [["Réf.", "Désignation", "U", "Qté"], ["LOT 03", "Menuiseries"], ["", "Fenêtre", "U", 2]]
    rows.insert(2, ["03", "LOT 03 MENUISERIES"])
    (line,) = read_dpgf(_workbook({"DPGF": rows}), "dpgf.xlsx")
    assert line.number is None


def test_a_cut_sheet_title_still_names_the_joinery_lot() -> None:
    def lot(rows_title: str) -> list[list[object]]:
        return [[rows_title], ["N°", "Désignation", "U", "Qté"], ["1.1", "Ouvrage", "U", 1]]

    data = _workbook(
        {"LOT 03 MENUISERIES EXTERIE": lot("Lot 03"), "LOT 02 GROS OEUVRE": lot("Lot 02")}
    )
    assert {ln.sheet for ln in read_dpgf(data, "dpgf.xlsx")} == {"LOT 03 MENUISERIES EXTERIE"}


def test_the_lot_is_named_above_the_header_not_in_its_lines() -> None:
    def lot(name: str) -> list[list[object]]:
        return [
            [name],
            ["N°", "Désignation", "U", "Qté"],
            ["1.1", "Raccord aux menuiseries extérieures", "U", 1],
        ]

    data = _workbook({"A": lot("LOT 02 GROS OEUVRE"), "B": lot("LOT 03 MENUISERIES EXTERIEURES")})
    assert {ln.sheet for ln in read_dpgf(data, "dpgf.xlsx")} == {"B"}


def _three_items() -> object:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    return ItemBook(
        items=[
            JoineryItem(name="4.3.4 Châssis fixes aluminium", kind=ItemKind.WINDOW),
            JoineryItem(name="4.3.5 Baies coulissantes aluminium", kind=ItemKind.WINDOW),
            JoineryItem(name="4.3.6 Porte d'entrée", kind=ItemKind.DOOR),
        ]
    )


def test_a_dpgf_numbered_its_own_way_links_by_heading_words() -> None:
    def line(row: int, text: str, heading: str | None = None) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=None, designation=text, heading=heading)

    lines = [
        line(2, "Ensemble 1200 x 2000", heading="Châssis fixe"),
        line(3, "Baie coulissante 2 vantaux"),
        line(4, "Porte aluminium vitrée d'entrée"),
        line(5, "Habillages intérieurs"),
        line(6, "Fenêtre aluminium"),  # names no item's own words
    ]
    links = link_lines(_three_items(), lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[2], [3], [4]]
    assert [ln.row for ln in links.unlinked] == [5, 6]
    assert links.by_item[0][0].line().startswith("≈ ")  # a guess the estimator checks


def test_lines_numbered_with_hyphens_link_to_the_articles_numbered_so() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    rows = [
        ["N°", "Désignation", "U", "Qté"],
        ["2-01", "Fenêtre fixe cintrée", "U", 2],
        ["", "2-08-1 Châssis de toit basculant", "U", 1],
        ["", "Brise-soleil orientables motorisés", "U", 4],
        ["2-06", "Motorisation des brise-soleil", "U", 4],
        ["", "2-12 fenêtres", "U", 12],  # a count, not an article
    ]
    lines = read_dpgf(_workbook({"DPGF": rows}), "dpgf.xlsx")
    assert [ln.number for ln in lines] == ["2-1", "2-8-1", None, "2-6", None]
    book = ItemBook(
        items=[
            JoineryItem(name="2-01 Fenêtre fixe cintrée", kind=ItemKind.WINDOW),
            JoineryItem(name="2-05 Brise-soleil orientables", kind=ItemKind.SHUTTER),
            JoineryItem(name="2-08-1 Châssis de toit basculant", kind=ItemKind.WINDOW),
            JoineryItem(name="2.1 Porte de service", kind=ItemKind.DOOR),
        ],
        articles={"2-1": "Fenêtre fixe cintrée", "2-5": "Brise-soleil orientables",
                  "2-6": "Motorisation", "2-8-1": "Châssis de toit basculant",
                  "2.1": "Porte de service"},
    )  # fmt: skip
    links = link_lines(book, lines)
    assert [[(ln.row, ln.linked_by) for ln in item] for item in links.by_item] == [
        [(2, "number")],
        [(4, "words")],  # a DPGF that numbers some lines like the CCTP still links by words
        [(3, "number")],
        [],  # "2-1" is no "2.1"
    ]
    # an article the book made no item of: its line is no other item's
    assert [ln.row for ln in links.unlinked] == [5, 6]


def test_a_dpgf_that_repeats_the_numbers_links_no_line_by_words() -> None:
    lines = [
        DpgfLine(sheet="s", row=2, number="4.3.4", designation="Châssis fixe"),
        DpgfLine(sheet="s", row=3, number="4.3.5", designation="Baie coulissante"),
        # an article the item book lacks: its words must not pull it onto 4.3.4
        DpgfLine(sheet="s", row=4, number="4.3.9", designation="Châssis fixe d'imposte"),
    ]
    links = link_lines(_three_items(), lines)
    assert [ln.row for ln in links.unlinked] == [4]


def test_section_heads_give_their_lines_a_heading() -> None:
    rows = [
        ["Réf.", "Désignation", "U", "Qté"],
        ["A", "Châssis fixes"],
        ["A.1", "Ensemble 1200 x 2000", "U", 2],
    ]
    (line,) = read_dpgf(_workbook({"DPGF": rows}), "dpgf.xlsx")
    assert line.heading == "Châssis fixes"


def test_word_links_need_a_distinctive_word_and_skip_site_lines() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(name="2.1 Châssis de désenfumage", kind=ItemKind.WINDOW),
            JoineryItem(name="2.2 Imposte", kind=ItemKind.WINDOW),
            JoineryItem(name="2.3 Volets roulants PSE 2", kind=ItemKind.SHUTTER),
        ]
    )

    def line(row: int, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=f"A.{row}", designation=text)

    lines = [
        line(1, "Châssis fixe trapézoïdal"),  # shares only the bare noun "châssis"
        line(2, "Fenêtre 2 vantaux avec imposte fixe"),  # "imposte" alone names nothing
        line(3, "Châssis de désenfumage motorisé"),
        line(4, "Évacuation des déchets de chantier du désenfumage"),
        line(5, "PSE 3 Volets roulants motorisés"),  # another option
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[3], [], []]


def test_a_word_link_needs_the_frame_material_of_the_item() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(items=[JoineryItem(name="1.2 Porte de hall aluminium", kind=ItemKind.DOOR)])

    def line(row: int, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=None, designation=text)

    lines = [
        line(2, "Porte de hall acier 2 vantaux"),  # another door
        line(3, "Porte de hall vitrée, seuil acier"),  # a part's steel
        line(4, "Porte de hall aluminium 1 vantail"),
    ]
    links = link_lines(book, lines)
    assert [ln.row for ln in links.by_item[0]] == [3, 4]


def test_a_line_numbered_like_the_cctp_is_a_book_gap_not_a_guess() -> None:
    lines = [DpgfLine(sheet="s", row=2, number="4.3.9", designation="Châssis fixes aluminium")]
    lines += [DpgfLine(sheet="s", row=r, number=f"Z.{r}", designation="Divers") for r in (3, 4, 5)]
    links = link_lines(_three_items(), lines)  # own numbering, yet 4.3.9 sits in 4.3
    assert links.by_item[0] == []


def test_a_number_is_refused_when_the_line_says_it_is_something_else() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(name="3.1 Fenêtres oscillo-battantes", kind=ItemKind.WINDOW),
            JoineryItem(name="3.2 Châssis fixes", kind=ItemKind.WINDOW),
            JoineryItem(name="3.3 Stores intérieurs", kind=ItemKind.SHUTTER),
            JoineryItem(name="3.4 Porte de service", kind=ItemKind.DOOR),
        ]
    )

    def line(row: int, number: str, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=number, designation=text)

    lines = [
        line(1, "3.1", "Fenêtre oscillo-battante 1200 x 1350"),
        line(2, "3.1", "Châssis fixe 600 x 2000"),  # a shifted number: it names 3.2 only
        line(3, "3.3.1", "Store occultant pour porte vitrée"),  # a blind names its door
        line(4, "3.3.2", "Store à lames 1200 x 1350"),
        line(5, "3.4", "- Sur une provision pour adaptations"),
        line(6, "3.4", "Porte de service 900 x 2150"),
        line(7, "3.2", "Fourniture et pose"),  # says nothing against its number
        line(8, "3.1", "Volet roulant intégré"),  # a window's accessory, priced with it
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[1, 8], [7], [3, 4], [6]]
    assert [(ln.row, ln.doubt) for ln in links.unlinked] == [
        (2, "its words name 3.2 Châssis fixes"),
        (5, "prices the site or a provision, not a joinery item"),
    ]


def test_a_word_link_takes_a_makers_name_misspelt_by_one_letter() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(name="2.4 Stores extérieurs Brisalux", kind=ItemKind.SHUTTER),
            JoineryItem(name="2.5 Stores intérieurs Occultex", kind=ItemKind.SHUTTER),
        ]
    )
    lines = [
        DpgfLine(sheet="s", row=2, number=None, designation="Stores Brissalux bâtiment A"),
        DpgfLine(sheet="s", row=3, number=None, designation="Stores Brasilux bâtiment B"),
    ]
    links = link_lines(book, lines)
    assert [ln.row for ln in links.by_item[0]] == [2]  # one letter apart, not two


def test_a_gate_line_links_by_words_only_to_a_gate() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(name="3.7 Porte métallique à deux vantaux", kind=ItemKind.DOOR),
            JoineryItem(name="3.8 Fenêtre aluminium deux vantaux", kind=ItemKind.WINDOW),
        ]
    )
    lines = [
        DpgfLine(sheet="s", row=2, number=None, designation="Porte métallique deux vantaux"),
        DpgfLine(sheet="s", row=3, number=None, designation="Portail métallique deux vantaux"),
    ]
    links = link_lines(book, lines)
    assert [ln.row for ln in links.by_item[0]] == [2]
    assert all(ln.row != 3 for rows in links.by_item for ln in rows)


def test_a_word_link_reads_short_forms_leaf_counts_and_the_item_s_model() -> None:
    from zeal.domain.items import ItemBook, ItemKind, ItemValue, JoineryItem
    from zeal.domain.spec import Citation, Requirement, SpecField

    said = "Stores à lames de chez Dupont modèle LAMELOR, manœuvre par treuil."
    model = Requirement(
        field=SpecField.SHUTTERS, value="Dupont", citation=Citation(chunk_id="c", quote=said)
    )
    book = ItemBook(
        items=[
            JoineryItem(name="1.0031 Ouvrants à la française deux vantaux", kind=ItemKind.WINDOW),
            JoineryItem(name="1.0032 Porte aluminium deux vantaux et imposte", kind=ItemKind.DOOR),
            JoineryItem(
                name="1.0033 Stores à lames orientables",
                kind=ItemKind.SHUTTER,
                values={SpecField.SHUTTERS: [ItemValue(requirement=model)]},
            ),
        ]
    )

    def line(row: int, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=None, designation=text)

    lines = [
        line(2, "Dépose et pose OF 2 vtx 1250 x 1300"),  # more of the window's words
        line(3, "Pose OF 1 vantail 650 x 850"),  # one leaf: not the two-leaf window
        line(4, "Porte 2 vantaux avec imposte 1650 x 2350"),
        line(5, "Porte deux vantaux acier isolée"),  # another material
        line(6, "Dépose et pose stores LAMMELOR 1850 x 3700"),  # the model its text names
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[2], [4], [6]]


def test_a_word_link_reads_of_as_a_window_and_takes_the_item_matching_best() -> None:
    from zeal.domain.items import ItemBook, ItemKind, ItemValue, JoineryItem
    from zeal.domain.spec import Citation, Requirement, SpecField

    said = "Stores de chez Dupont modèle LAMELOR."
    model = Requirement(
        field=SpecField.SHUTTERS, value="Dupont", citation=Citation(chunk_id="c", quote=said)
    )
    book = ItemBook(
        items=[
            JoineryItem(name="1.0041 Ouvrants à la française deux vantaux", kind=ItemKind.WINDOW),
            JoineryItem(name="1.0042 Porte à la française deux vantaux", kind=ItemKind.DOOR),
            JoineryItem(
                name="1.0043 Châssis composé deux vantaux et fixes latéraux", kind=ItemKind.WINDOW
            ),
            JoineryItem(
                name="1.0044 PSE1 Stores à lames orientables",
                kind=ItemKind.SHUTTER,
                values={SpecField.SHUTTERS: [ItemValue(requirement=model)]},
            ),
        ]
    )

    def line(row: int, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=None, designation=text)

    lines = [
        line(2, "Dépose et pose OF 2 vantaux 1250 x 1300"),  # "OF" opens a window, not a door
        line(3, "Compo OF 2 vantaux et fixes latéraux 2450 x 2250"),  # more of 1.0043's words
        line(4, "Stores LAMMELOR PSE2b 1850 x 3700"),  # its model, whatever option it says
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[2], [], [3], [4]]


def test_a_word_link_reads_a_model_run_on_to_its_size() -> None:
    from zeal.domain.items import ItemBook, ItemKind, ItemValue, JoineryItem
    from zeal.domain.spec import Citation, Requirement, SpecField

    said = "Stores de chez Martin modèle VENTALIS."
    model = Requirement(
        field=SpecField.SHUTTERS, value="Martin", citation=Citation(chunk_id="c", quote=said)
    )
    book = ItemBook(
        items=[
            JoineryItem(name="1.0061 Fenêtres à soufflet", kind=ItemKind.WINDOW),
            JoineryItem(
                name="1.0062 Stores à lames orientables",
                kind=ItemKind.SHUTTER,
                values={SpecField.SHUTTERS: [ItemValue(requirement=model)]},
            ),
        ]
    )
    lines = [DpgfLine(sheet="s", row=2, number=None, designation="Stores VENTALIS1000 x 1500")]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[], [2]]


def test_a_word_link_weighs_rare_words_and_reads_a_composed_frame() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(
                name="1.0051 Fenêtres ouvrant à la française deux vantaux", kind=ItemKind.WINDOW
            ),
            JoineryItem(
                name="1.0052 Fenêtres ouvrant à la française un vantail", kind=ItemKind.WINDOW
            ),
            # a door by its heading, though most of it is glazed
            JoineryItem(
                name="1.0053 Châssis composé fixe avec ouvrant ou porte", kind=ItemKind.DOOR
            ),
            JoineryItem(name="1.0054 Porte de service deux vantaux", kind=ItemKind.DOOR),
        ]
    )

    def line(row: int, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=None, designation=text)

    lines = [
        line(2, "OF 2 vantaux 1200 x 1350"),
        # "composé" names one item; "française" and "deux" name two each
        line(3, "Compo OF 2 vantaux fixe latéraux 2450 x 2250"),
        line(4, "Châssis fixe 1200 x 2000"),  # the composed frame's fixed part, at best
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[2], [], [3, 4], []]
    assert [ln.doubt for ln in links.by_item[2]] == [
        None,
        "it names one part of a composed frame",
    ]


def test_a_line_numbered_off_by_a_slip_takes_the_item_with_its_title() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    book = ItemBook(
        items=[
            JoineryItem(name="3.2.1.4 Bloc vitré A", kind=ItemKind.WINDOW),
            JoineryItem(name="3.2.1.5 Bloc vitré B", kind=ItemKind.WINDOW),
            JoineryItem(name="3.2.1.4 Bloc vitré C", kind=ItemKind.WINDOW),  # a slip
            JoineryItem(name="3.2.1.5 Bloc vitré D", kind=ItemKind.WINDOW),  # another
            JoineryItem(name="3.3.5 Porte de chantier", kind=ItemKind.DOOR),
            JoineryItem(name="3.3.6 Châssis fixe", kind=ItemKind.WINDOW),
            JoineryItem(name="3.4.1 Châssis fixe", kind=ItemKind.WINDOW),
        ]
    )

    def line(row: int, number: str, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=number, designation=text)

    lines = [
        line(2, "3.2.1.4", "Bloc vitré A"),
        line(3, "3.2.1.5", "Bloc vitré B"),
        line(4, "3.2.1.6", "Bloc vitré C - 1,40 x 2,25 m"),
        line(5, "3.2.1.7", "Bloc vitré D de 1400 x 2250 mm"),
        line(6, "3.3.3", "PORTE DE CHANTIER"),  # the CCTP numbers it two further on
        line(7, "3.3.1", "Signalétique adhésive"),  # no item has its title
        line(8, "3.5.1", "Châssis fixe"),  # no item under 3.5 has it
    ]
    links = link_lines(book, lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [
        [2],
        [3],
        [4],
        [5],
        [6],
        [],
        [],
    ]
    assert [ln.linked_by for item in links.by_item[2:5] for ln in item] == ["title"] * 3
    assert [ln.row for ln in links.unlinked] == [7, 8]


def test_a_line_whose_number_shifted_goes_to_the_article_with_its_title() -> None:
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    articles = {
        "6.2": "Menuiseries aluminium",
        "6.2.1.1": "Châssis coulissant",
        "6.2.2.1": "Ensemble châssis fixes et ouvrants",
        "6.2.3.1": "Châssis vitré fixe",
        "6.2.4.1": "Grille de ventilation",
    }
    names = ["6.2.1.1 Châssis coulissant", "6.2.2.1 Ensemble châssis fixes et ouvrants"]
    items = [
        JoineryItem(name=n, kind=ItemKind.WINDOW) for n in [*names, "6.2.3.1 Châssis vitré fixe"]
    ]

    def line(row: int, number: str, text: str, heading: str | None = None) -> DpgfLine:
        return DpgfLine(
            sheet="s", row=row, number=number, designation=text, heading=heading,
            dimensions=tuple(sizes_in(text)),
        )  # fmt: skip

    # the DPGF uses 6.2.1 twice: from there on, its numbers are one article behind
    lines = [
        line(2, "6.2.1.1", "Châssis coulissant 2400 x 2150"),
        line(3, "6.2.1.1", "Ensemble châssis fixes et ouvrants"),
        line(4, "6.2.2.1", "930 x 2040 (salle de réunion)", heading="6.2.2.1 Châssis vitré fixe"),
        line(5, "6.2.3.1", "Grille de ventilation"),  # an article that is no item
        line(6, "6.2.1.1", "Pose en applique"),  # says nothing against its number
        line(7, "6.2.2.1", "Ensemble 1200 x 2150", heading="Menuiseries aluminium"),  # a chapter's
    ]
    links = link_lines(ItemBook(items=items, articles=articles), lines)
    assert [[(ln.row, ln.linked_by) for ln in item] for item in links.by_item] == [
        [(2, "number"), (6, "number")],
        [(3, "title"), (7, "number")],
        [(4, "title")],
    ]
    assert [(ln.row, ln.doubt) for ln in links.unlinked] == [(5, "the CCTP numbers it 6.2.4.1")]
    # the size goes to the window that has it, not to the item its number points to
    recap = draft_recap(ItemBook(items=items, articles=articles), filename="x", dpgf=lines)
    assert [[s.line() for s in c.sizes] for c in recap.columns[1:]] == [
        ["2400 x 2150 (DPGF row 2)"],
        ["1200 x 2150 (DPGF row 7)"],
        ["930 x 2040 (DPGF row 4)"],
    ]


def test_a_line_numbered_for_an_article_the_cctp_lacks_says_so() -> None:
    from zeal.domain.documents import Chunk
    from zeal.domain.dpgf import NOT_IN_CCTP, cctp_articles
    from zeal.domain.items import ItemBook, ItemKind, JoineryItem

    lot = ["4 Menuiseries extérieures"]
    chunks = [
        Chunk(id="c0", index=0, text="4.1.1 Fenêtres\nTexte.", section_path=[*lot, "4.1 Baies", "4.1.1 Fenêtres"]),
        Chunk(id="c1", index=1, text="Texte.", section_path=[*lot, "4.1 Baies", "4.1.2 Portes-fenêtres"]),
        # a sub-article the outline did not read as a heading
        Chunk(id="c2", index=2, text="Texte.\n4.2.9 Joint souple\nTexte.", section_path=[*lot, "4.2 Habillages"]),
        Chunk(id="c3", index=3, text="Texte libre.", section_path=[*lot, "4.4 Divers"]),
        Chunk(id="c4", index=4, text="Texte.", section_path=[*lot, "4.5 Protection des ouvrages"]),
    ]  # fmt: skip
    articles = cctp_articles(chunks)
    assert articles == {
        "4": "Menuiseries extérieures",
        "4.1": "Baies",
        "4.1.1": "Fenêtres",
        "4.1.2": "Portes-fenêtres",
        "4.2": "Habillages",
        "4.2.9": "Joint souple",
        "4.4": "Divers",
        "4.5": "Protection des ouvrages",
    }
    items = [
        JoineryItem(name="4.1.1 Fenêtres", kind=ItemKind.WINDOW),
        JoineryItem(name="4.1.2 Portes-fenêtres", kind=ItemKind.WINDOW),
    ]

    def line(row: int, number: str, text: str) -> DpgfLine:
        return DpgfLine(sheet="s", row=row, number=number, designation=text)

    lines = [
        line(2, "4.1.1", "Fenêtres"),
        line(3, "4.1.2", "Portes-fenêtres"),
        line(4, "4.1.1.1", "Fenêtre F1"),
        line(5, "4.1.5", "Châssis fixe"),  # 4.1 ends at 4.1.2
        line(6, "4.2.9", "Joint souple"),
        line(7, "4.3", "Nettoyage"),  # no 4.3
        line(8, "4.4.2", "Main courante"),  # 4.4 is not divided: a line of it
        line(9, "4.6", "PROTECTION DES OUVRAGES"),  # the CCTP numbers it 4.5
    ]
    links = link_lines(ItemBook(items=items, articles=articles), lines)
    assert [[ln.row for ln in item] for item in links.by_item] == [[2, 4], [3]]
    assert [(ln.row, ln.doubt) for ln in links.unlinked] == [
        (5, NOT_IN_CCTP),
        (6, None),
        (7, NOT_IN_CCTP),
        (8, None),
        (9, "the CCTP numbers it 4.5"),
    ]
    assert links.unknown == 3
    unknown = link_lines(ItemBook(items=items), lines)  # numbers not known: nothing said
    assert unknown.unknown == 0 and all(ln.doubt is None for ln in unknown.unlinked)

    recap = draft_recap(ItemBook(items=items, articles=articles), filename="x", dpgf=lines)
    assert recap.unknown_numbers == 3
    note = load_workbook(io.BytesIO(recap_to_xlsx(recap)))["Recap"]["A2"].value
    assert "3 DPGF lines carry an article number this CCTP does not have" in note
