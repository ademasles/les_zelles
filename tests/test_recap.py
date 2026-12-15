"""The drafted recap: items laid out on a form's rows, every value with its page."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from zelles.domain.items import ItemKind, build_items
from zelles.domain.spec import FIELD_CATALOG, SpecField, SpecSheet
from zelles.extraction.confidence import RuleRecord
from zelles.extraction.rules import extract_with_rules
from zelles.ingest.chunking import chunk_document
from zelles.ingest.parsers import parse_document
from zelles.recap import (
    DEFAULT_TEMPLATE,
    GENERAL_COLUMN,
    Recap,
    RecapColumn,
    RecapRow,
    RecapSection,
    RecapTemplate,
    RecapValue,
    draft_recap,
    gaps,
    offered_once,
    questions,
    recap_to_xlsx,
)

F = SpecField

CCTP = (
    "# 2 Menuiseries extérieures\n\n"
    "## 2.1 Généralités\n\n"
    "Toutes les menuiseries auront un coefficient Uw ≤ 1,4 W/m².K.\n\n"
    "Les ouvrages seront conformes au NF DTU 36.5.\n\n"
    "## 2.2 Fenêtres PVC M1\n\n"
    "Fenêtres en PVC blanc, ouvrant à la française, Uw ≤ 1,3 W/m².K.\n\n"
    "## 2.3 Porte d'entrée P1\n\n"
    "Porte en aluminium avec serrure 3 points.\n"
)


def _book(check: dict[str, RuleRecord] | None = None) -> tuple[object, str]:
    document, _ = parse_document(CCTP.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    return build_items(sheet, chunks, check=check or ()), sheet.filename


def _cell(recap, column: int, label: str) -> list[str]:
    index = next(i for i, row in enumerate(recap.template.rows()) if row.label == label)
    return [v.line() for v in recap.columns[column].cells[index]]


def _asked(recap, column: int, label: str) -> list[str]:
    """The lines held from a cell because which of them holds is asked."""
    index = next(i for i, row in enumerate(recap.template.rows()) if row.label == label)
    return [v.line() for v in recap.columns[column].to_check[index] if v.asked]


def test_a_line_gives_the_page_and_marks_an_inherited_value() -> None:
    assert RecapValue(value="Uw ≤ 1,3", page=12).line() == "Uw ≤ 1,3 (p. 12)"
    assert RecapValue(value="Uw ≤ 1,4", page=3, inherited=True).line() == "↑ Uw ≤ 1,4 (p. 3)"


def test_a_value_said_by_a_longer_one_is_left_out() -> None:
    from zelles.recap import _distinct

    lines = _distinct(
        [
            RecapValue(value="remplissage argon", page=2),
            RecapValue(value="double vitrage 4/16/4 à remplissage argon", page=2),
            RecapValue(value="Double vitrage 4/16/4 à remplissage argon", page=5, inherited=True),
            RecapValue(value="intercalaire warm edge", page=5, inherited=True),
        ]
    )
    assert [v.line() for v in lines] == [
        "double vitrage 4/16/4 à remplissage argon (p. 2)",
        "↑ intercalaire warm edge (p. 5)",
    ]
    # a tied letter is the same as written out
    lines = _distinct(
        [
            RecapValue(value="au choix du Maître d'oeuvre", page=4),
            RecapValue(value="RAL au choix du Maître d'Œuvre", page=4),
        ]
    )
    assert [v.value for v in lines] == ["RAL au choix du Maître d'Œuvre"]
    # a colour left to a choice is said once, whatever its words
    lines = _distinct(
        [
            RecapValue(value="coloris au choix de l'architecte", page=6),
            RecapValue(value="Teinte RAL suivant choix de l'architecte", page=2, inherited=True),
        ]
    )
    assert [v.value for v in lines] == ["Teinte RAL suivant choix de l'architecte"]
    # nor does the range it is chosen in
    lines = _distinct(
        [
            RecapValue(value="Teinte RAL au choix de l'architecte dans toute la gamme", page=3),
            RecapValue(
                value="coloris au choix de l'architecte dans le nuancier standard",
                page=8,
                inherited=True,
            ),
        ]
    )
    assert [v.value for v in lines] == ["Teinte RAL au choix de l'architecte dans toute la gamme"]
    lines = _distinct(
        [
            RecapValue(value="coloris au choix de l'architecte", page=6),
            RecapValue(value="Teinte au choix de l'architecte", page=2, inherited=True),
            RecapValue(value="Teinte RAL au choix du maître d'œuvre", page=3, inherited=True),
        ]
    )
    assert [v.value for v in lines] == [
        "coloris au choix de l'architecte",
        "Teinte RAL au choix du maître d'œuvre",
    ]


def test_columns_are_general_clauses_then_items_in_order() -> None:
    book, name = _book()
    recap = draft_recap(book, filename=name)
    assert [c.title for c in recap.columns] == [
        "General clauses",
        "2.2 Fenêtres PVC M1",
        "2.3 Porte d'entrée P1",
    ]
    assert recap.columns[1].codes == ["M1"]
    assert all(len(c.cells) == len(DEFAULT_TEMPLATE.rows()) for c in recap.columns)


def test_an_item_states_its_own_value_and_inherits_the_rest() -> None:
    book, name = _book()
    recap = draft_recap(book, filename=name)
    uw = "Uw (window)"
    assert _cell(recap, 1, uw) == ["Uw ≤ 1,3 W/m2.K"]  # its own value replaces the chapter's
    assert _cell(recap, 2, uw) == ["↑ Uw ≤ 1,4 W/m2.K"]  # the door takes the chapter's clause
    assert _cell(recap, 0, "Standards") == ["NF DTU 36.5"]
    assert _cell(recap, 2, "Standards") == []  # tender-wide: stated once, in the general column


def test_values_no_row_takes_stay_in_their_column() -> None:
    from zelles.recap import OTHER_VALUES

    book, name = _book()
    template = RecapTemplate(
        name="short",
        sections=(RecapSection(title="Thermal", rows=(RecapRow(label="Uw", fields=(F.UW,)),)),),
    )
    recap = draft_recap(book, filename=name, template=template)
    last = recap.template.sections[-1]
    assert last.title == OTHER_VALUES
    assert F.UW not in {f for row in last.rows for f in row.fields}
    assert _cell(recap, 1, "Frame material") == ["PVC"]  # the window's own, in its column
    assert _cell(recap, 0, "Standards") == ["NF DTU 36.5"]
    assert all(len(c.cells) == len(recap.template.rows()) for c in recap.columns)


def test_the_workbook_shows_values_with_their_page() -> None:
    book, name = _book()
    data = recap_to_xlsx(draft_recap(book, filename=name))
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Recap", "Empty cells", "Sources", "Not on an item"]
    form = wb["Recap"]
    assert [form.cell(3, c).value for c in range(2, 5)] == [
        "General clauses",
        "2.2 Fenêtres PVC M1",
        "2.3 Porte d'entrée P1",
    ]
    labels = [form.cell(r, 1).value for r in range(1, form.max_row + 1)]
    uw_row = labels.index("Uw (window)") + 1
    assert form.cell(uw_row, 4).value == "↑ Uw ≤ 1,4 W/m2.K"
    sources = wb["Sources"]
    assert sources.max_row > 1
    assert {sources.cell(r, 2).value for r in range(2, sources.max_row + 1)} >= {"Uw (window)"}


def test_a_company_form_is_read_from_its_toml_file() -> None:
    from pathlib import Path

    from zelles.recap import load_templates

    (template,) = load_templates(Path(__file__).parents[1] / "docs/recap-template.example.toml")
    assert template.materials == ("pvc",)
    assert [s.title for s in template.sections] == [
        "Joinery",
        "Glazing and performance",
        "Installation",
        "Equipment",
    ]
    assert template.rows()[3].fields == (F.COLOR, F.FINISH)
    assert [r.topics for r in template.sections[2].rows] == [
        (),
        ("preframes", "trims"),
        ("sealing", "fixings"),
    ]
    assert template.rows()[-1].fields == ()  # left for the estimator


def test_the_form_follows_the_material_of_most_items() -> None:
    from zelles.recap import choose_template

    book, _ = _book()  # a PVC window and an aluminium door: a tie goes to the first form
    pvc = RecapTemplate(name="pvc", materials=("pvc",), sections=())
    alu = RecapTemplate(name="alu", materials=("aluminium", "alu"), sections=())
    assert choose_template([pvc, alu], book).name == "pvc"
    assert choose_template([alu, pvc], book).name == "alu"
    book.items[0].values.pop(F.FRAME_MATERIAL)
    assert choose_template([pvc, alu], book).name == "alu"
    assert choose_template([], book) is DEFAULT_TEMPLATE


def test_a_row_for_one_kind_of_item_is_filled_by_that_kind_only() -> None:
    from zelles.domain.items import ItemKind

    book, name = _book()  # a window (no hardware) and a door with a 3-point lock
    template = RecapTemplate(
        name="kinds",
        sections=(
            RecapSection(
                title="Hardware",
                rows=(
                    RecapRow(
                        label="Window hardware", fields=(F.HARDWARE,), kinds=(ItemKind.WINDOW,)
                    ),
                    RecapRow(label="Door hardware", fields=(F.HARDWARE,), kinds=(ItemKind.DOOR,)),
                ),
            ),
        ),
    )
    recap = draft_recap(book, filename=name, template=template)
    assert _cell(recap, 2, "Door hardware") == ["serrure 3 points"]
    assert _cell(recap, 2, "Window hardware") == []


def test_the_general_clauses_state_a_field_once_on_its_first_row() -> None:
    from zelles.domain.items import ItemBook, ItemKind
    from zelles.domain.spec import Requirement

    book = ItemBook(general={F.HARDWARE: [Requirement(field=F.HARDWARE, value="paumelles inox")]})
    template = RecapTemplate(
        name="kinds",
        sections=(
            RecapSection(
                title="Hardware",
                rows=(
                    RecapRow(label="Window", fields=(F.HARDWARE,), kinds=(ItemKind.WINDOW,)),
                    RecapRow(label="Door", fields=(F.HARDWARE,), kinds=(ItemKind.DOOR,)),
                ),
            ),
        ),
    )
    recap = draft_recap(book, filename="x", template=template)
    assert [len(cell) for cell in recap.columns[0].cells] == [1, 0]


def _installation_book() -> object:
    from zelles.domain.items import ItemBook
    from zelles.domain.spec import Requirement

    values = (
        "pose en applique intérieure",
        "calfeutrement par mastic élastomère sur fond de joint",
        "bavettes aluminium laqué",
    )
    return ItemBook(
        general={F.INSTALLATION: [Requirement(field=F.INSTALLATION, value=v) for v in values]}
    )


def test_rows_with_topics_split_a_field_without_repeating_values() -> None:
    template = RecapTemplate(
        name="topics",
        sections=(
            RecapSection(
                title="Installation",
                rows=(
                    RecapRow(label="Fitting", fields=(F.INSTALLATION,)),
                    RecapRow(label="Sealing", fields=(F.INSTALLATION,), topics=("sealing",)),
                    RecapRow(label="Sills", fields=(F.INSTALLATION,), topics=("trims",)),
                ),
            ),
        ),
    )
    recap = draft_recap(_installation_book(), filename="x", template=template)
    assert _cell(recap, 0, "Fitting") == ["pose en applique intérieure"]
    assert _cell(recap, 0, "Sealing") == ["calfeutrement par mastic élastomère sur fond de joint"]
    assert _cell(recap, 0, "Sills") == ["bavettes aluminium laqué"]


def test_values_on_a_topic_no_row_takes_are_listed_at_the_end() -> None:
    from zelles.recap import OTHER_VALUES

    row = RecapRow(label="Sealing", fields=(F.INSTALLATION,), topics=("sealing",))
    template = RecapTemplate(name="t", sections=(RecapSection(title="Pose", rows=(row,)),))
    recap = draft_recap(_installation_book(), filename="x", template=template)
    assert recap.template.sections[-1].title == OTHER_VALUES
    assert len(recap.columns[0].cells[0]) == 1
    assert len(recap.columns[0].cells[1]) == 2  # the fitting mode and the sills


def test_a_form_row_names_only_topics_its_fields_have() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="no topic"):
        RecapRow(label="Uw", fields=(F.UW,), topics=("sealing",))


@pytest.mark.parametrize(
    ("value", "topic"),
    [
        ("Calfeutrement entre précadre et dormant par mousse imprégnée", "sealing"),
        ("posées sur précadres bois traités", "preframes"),
        ("Couvre-joints en aluminium laqué", "trims"),
        ("Fixation par pattes galvanisées", "fixings"),
        ("Dépose de toutes les menuiseries existantes", "removal"),
        ("Pose en applique intérieure", "fitting"),
        ("Mise en œuvre selon les prescriptions du fabricant", None),
    ],
)
def test_an_installation_value_is_about_its_first_topic_word(value: str, topic: str | None) -> None:
    from zelles.domain.topics import topic_of

    assert topic_of(F.INSTALLATION, value) == topic


def test_a_cctp_for_every_trade_keeps_the_joinery_lots_items() -> None:
    from zelles.extraction.scope import focus_on_joinery
    from zelles.recap import _read_chunks

    text = (
        "# LOT 01 DÉMOLITION - MENUISERIES INTÉRIEURES\n\n"
        "## 1.4 Portes intérieures\n\n"
        "Dépose des portes existantes et évacuation en décharge.\n\n"
        + "Travaux de démolition des cloisons et des faux plafonds. "
        * 20
        + "\n\n# LOT 05 MENUISERIES EXTÉRIEURES\n\n"
        "## 5.2 Fenêtres PVC\n\n"
        "Fenêtres en PVC blanc, ouvrant à la française, Uw ≤ 1,3 W/m².K.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    chunks = chunk_document(document)
    focus = focus_on_joinery(chunks)
    assert focus.lots  # the test needs a CCTP the extraction reads in part

    def items(read: list) -> list[str]:
        sheet = SpecSheet(
            document_id="d",
            filename="cctp.md",
            model="rules",
            requirements=extract_with_rules(read),
        )
        return [i.name for i in build_items(sheet, _read_chunks(sheet, chunks)).items]

    assert items(focus.chunks) == ["5.2 Fenêtres PVC"]
    assert "1.4 Portes intérieures" in items(chunks)  # read whole, every lot's items stay


WEAK = RuleRecord(predicted=20, correct=5)


def test_lines_of_rules_often_wrong_are_offered_to_check_not_shown() -> None:
    check = {"hardware.2": WEAK}
    book, filename = _book(check)
    recap = draft_recap(book, filename=filename, check=check)  # type: ignore[arg-type]
    hardware = next(i for i, r in enumerate(recap.template.rows()) if r.fields == (F.HARDWARE,))
    door = recap.columns[2]
    assert door.cells[hardware] == []
    assert [(v.value, v.check) for v in door.to_check[hardware]] == [
        ("serrure 3 points", WEAK.note())
    ]
    assert "serrure" in door.to_check[hardware][0].quote

    wb = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    assert wb.sheetnames == ["Recap", "To check", "Empty cells", "Sources", "Not on an item"]
    assert "To check sheet" in wb["Recap"]["A2"].value
    offered = list(wb["To check"].iter_rows(min_row=2, values_only=True))
    assert [(r[0], r[1], r[2], r[6]) for r in offered] == [
        (door.title, FIELD_CATALOG[F.HARDWARE].label, "serrure 3 points", WEAK.note())
    ]
    shown = [c.value for row in wb["Recap"].iter_rows(min_row=3) for c in row]
    assert not any("serrure" in v for v in shown if isinstance(v, str))


def test_a_clause_several_items_inherit_is_read_once() -> None:
    cctp = (
        "# 2 Menuiseries extérieures\n\n"
        "## 2.1 Généralités\n\n"
        "Toutes les menuiseries auront un coefficient Uw ≤ 1,4 W/m².K.\n\n"
        "## 2.2 Fenêtres\n\n"
        "Les fenêtres de ce chapitre seront en aluminium laqué.\n\n"
        "### 2.2.1 Fenêtre F1\n\n"
        "Fenêtre ouvrant à la française.\n\n"
        "### 2.2.2 Fenêtre F2\n\n"
        "Fenêtre oscillo-battante, Uw ≤ 1,3 W/m².K.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    check = {"frame_material.1": WEAK, "uw.1": WEAK}
    recap = draft_recap(build_items(sheet, chunks, check=check), filename="cctp.md", check=check)
    f1, f2 = "2.2.1 Fenêtre F1", "2.2.2 Fenêtre F2"
    # both windows would inherit the general Uw: it is read once, in the general clauses;
    # the material stated under their parent heading is read once too, on the first window
    once = [(recap.columns[c].title, v.value, v.inherited) for c, _, v in offered_once(recap)]
    assert once == [
        (GENERAL_COLUMN, "Uw ≤ 1,4 W/m2.K", False),
        (f1, "Aluminium", True),
        (f2, "Uw ≤ 1,3 W/m2.K", False),
    ]
    # the second window still holds its copy, which a take on the first one reaches
    assert any(v.value == "Aluminium" for cell in recap.columns[2].to_check for v in cell)
    listed = load_workbook(io.BytesIO(recap_to_xlsx(recap)))["To check"]
    rows = [(r[0], r[2], r[4], r[7]) for r in listed.iter_rows(min_row=2, values_only=True)]
    both = f"2: {f1}; {f2}"
    assert rows == [
        (GENERAL_COLUMN, "Uw ≤ 1,4 W/m2.K", None, both),
        (f1, "Aluminium", "yes", both),
        (f2, "Uw ≤ 1,3 W/m2.K", None, None),
    ]


def test_a_line_held_for_its_location_says_where_it_applies() -> None:
    cctp = (
        "# 3 Menuiseries\n\n"
        "## 3.1 Porte du hall\n\n"
        "Porte vitrée à deux vantaux.\n\n"
        "## 3.2 Porte de la réserve\n\n"
        "Porte pleine à un vantail.\n\n"
        "## 3.3 Contrôle d'accès\n\n"
        "Ventouses électromagnétiques et lecteur de badge.\n\n"
        "Localisation : porte du hall.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename="cctp.md")
    held = [v for c, _, v in offered_once(recap) if recap.columns[c].title == GENERAL_COLUMN]
    assert [(v.value, v.check) for v in held] == [
        ("Ventouses électromagnétiques", "its article applies to: porte du hall")
    ]


def test_a_line_to_check_the_cell_already_says_is_not_offered() -> None:
    row = RecapRow(label="Frame", fields=(F.COLOR, F.FRAME_MATERIAL))
    template = RecapTemplate(name="t", sections=(RecapSection(title="Frame", rows=(row,)),))
    check = {"frame_material.1": WEAK}
    book, filename = _book(check)
    recap = draft_recap(book, filename=filename, template=template, check=check)  # type: ignore[arg-type]
    window, door = recap.columns[1], recap.columns[2]
    # the window's "PVC blanc" already says its held "PVC"; the door states no colour
    assert [v.value for v in window.cells[0]] == ["PVC blanc"] and window.to_check[0] == []
    assert [v.value for v in door.to_check[0]] == ["Aluminium"]


def test_a_cell_keeps_the_longer_of_two_lines_that_say_the_same() -> None:
    from zelles.recap import _distinct

    own = RecapValue(value="pose en tunnel", field=F.INSTALLATION)
    other = RecapValue(value="calfeutrement par mousse imprégnée", field=F.INSTALLATION)
    parent = RecapValue(value="pose en tunnel sur précadre", field=F.INSTALLATION, inherited=True)
    twin = RecapValue(
        value="calfeutrement par mousse imprégnée", field=F.INSTALLATION, inherited=True
    )
    lines = _distinct([parent, own, twin, other])
    assert [(v.value, v.inherited) for v in lines] == [
        ("calfeutrement par mousse imprégnée", False),
        ("pose en tunnel sur précadre", True),
    ]


def test_the_work_on_old_or_interior_joinery_is_listed_apart() -> None:
    document, _ = parse_document(
        (
            "# 4 Menuiseries extérieures\n\n"
            "## 4.1 Menuiseries neuves\n\n"
            "Fenêtres en aluminium, Uw ≤ 1,4 W/m².K.\n\n"
            "## 4.2 Menuiserie intérieure\n\n"
            "Les huisseries seront en bois avec affaiblissement acoustique Rw ≥ 35 dB.\n"
        ).encode(),
        "cctp.md",
    )
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename=sheet.filename)
    assert [c.title for c in recap.columns][1:] == ["4.1 Menuiseries neuves"]
    wb = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    apart = wb["Not on an item"]
    rows = [[c.value for c in row] for row in apart.iter_rows(min_row=2)]
    assert [r[:2] for r in rows] == [["Other work", "4.2 Menuiserie intérieure"]]


def test_a_line_says_what_its_value_is_for_as_the_cctp_lists_it() -> None:
    cctp = (
        "# 7 Menuiseries\n\n"
        "## 7.1 Dispositions communes\n\n"
        "- menuiseries hors portes : Uw ≤ 1,7 W/m².K\n\n"
        "- portes d'accès : Uw ≤ 2,1 W/m².K\n\n"
        "## 7.2 Ensemble vitré E2\n\n"
        "Ensemble vitré avec porte d'accès à un vantail et châssis fixes latéraux.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename="cctp.md")
    column = next(i for i, c in enumerate(recap.columns) if c.title.startswith("7.2"))
    assert _cell(recap, column, "Uw (window)") == [
        "↑ Uw ≤ 1,7 W/m2.K (menuiseries hors portes)",
        "↑ Uw ≤ 2,1 W/m2.K (portes d'accès)",
    ]


def test_an_item_shows_the_labels_of_the_lines_that_bind_it() -> None:
    cctp = (
        "# 7 Menuiseries\n\n"
        "## 7.1 Dispositions communes\n\n"
        "- Fenêtres : classement A*4 - E*9A - V*A2\n\n"
        "- Portes : classement A*4 - E*9A - V*A2\n\n"
        "## 7.2 Fenêtres F8\n\nFenêtres en aluminium.\n\n"
        "## 7.3 Porte d'accès P8\n\nPorte d'accès en aluminium.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename="cctp.md")
    titles = [c.title for c in recap.columns]
    window, door = titles.index("7.2 Fenêtres F8"), titles.index("7.3 Porte d'accès P8")
    assert _cell(recap, window, "AEV classification") == ["↑ A*4 E*9A V*A2 (Fenêtres)"]
    assert _cell(recap, door, "AEV classification") == ["↑ A*4 E*9A V*A2 (Portes)"]
    assert _cell(recap, 0, "AEV classification") == ["A*4 E*9A V*A2 (Fenêtres, Portes)"]


def test_a_door_with_no_rating_of_its_own_is_offered_the_classes_to_check() -> None:
    cctp = (
        "# 6 Portes intérieures\n\n"
        "## 6.1 Généralités\n\n"
        "Blocs-portes EI 120 pour les locaux techniques.\n\n"
        "Blocs-portes EI 60 pour les circulations du sous-sol.\n\n"
        "## 6.2 Porte P7 des bureaux\n\nPorte vitrée à un vantail.\n\n"
        "## 6.3 Porte P8 du local technique\n\nPorte pleine EI 120 à un vantail.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename="cctp.md")
    held = [(recap.columns[c].title, v.value, v.check) for c, _, v in offered_once(recap)]
    assert held == [
        ("6.2 Porte P7 des bureaux", "EI 120", "the door gives no fire rating of its own"),
        ("6.2 Porte P7 des bureaux", "EI 60", "the door gives no fire rating of its own"),
    ]
    rated = next(c for c in recap.columns if c.title == "6.3 Porte P8 du local technique")
    assert [v.value for cell in rated.cells for v in cell if v.field == F.FIRE_RATING] == ["EI 120"]


@pytest.mark.parametrize(
    ("short", "long", "kept"),
    [
        (  # the same rails, the long line naming what they are for
            "coulisses en aluminium laqué 45 microns",
            "coulisses pour volets roulants en aluminium laqué 45 microns, profondeur 30 mm",
            1,
        ),
        ("tablier à lames double paroi", "tablier à lames double paroi, en aluminium", 1),
        # a few words put in may change the product, unless the bulk is said in one run
        (
            "volet roulant en aluminium motorisé",
            "volet roulant en PVC, coulisses aluminium motorisé",
            2,
        ),
        ("Uw ≤ 1,3 W/m².K", "Uw ≤ 1,4 W/m².K et Ug ≤ 1,3 W/m².K", 2),
    ],
)
def test_a_long_value_said_with_a_few_words_put_in_is_left_out(
    short: str, long: str, kept: int
) -> None:
    from zelles.recap import _distinct

    lines = _distinct([RecapValue(value=short, page=2), RecapValue(value=long, page=3)])
    assert len(lines) == kept and lines[0].value == long


def test_only_values_that_compete_on_an_item_raise_a_question() -> None:
    rows = (RecapRow(label="Colour", fields=(F.COLOR,)), RecapRow(label="AEV", fields=(F.AEV,)))
    template = RecapTemplate(name="t", sections=(RecapSection(title="s", rows=rows),))

    def said(field: SpecField, value: str, label: str | None = None, quote: str = "") -> RecapValue:
        return RecapValue(value=value, field=field, label=label, quote=quote or f"{value}.")

    def item(title: str, kind: ItemKind, *cells: list[RecapValue]) -> RecapColumn:
        return RecapColumn(title=title, kind=kind, cells=list(cells))

    columns = [
        item(
            "1 Fenêtres et portes-fenêtres",
            ItemKind.WINDOW,
            [said(F.COLOR, "RAL 8019"), said(F.COLOR, "au choix de l'architecte")],
            # each class says which leaves it is for
            [
                said(F.AEV, "A*3 E*7B V*A3", "Fenêtres"),
                said(F.AEV, "A*3 E*5B V*A3", "Portes-fenêtres"),
            ],
        ),
        item(
            "2 Châssis fixes",
            ItemKind.WINDOW,
            # one colour per side
            [
                said(F.COLOR, "RAL 7016", quote="Profilés laqués RAL 7016 face extérieure."),
                said(F.COLOR, "RAL 9010", quote="Profilés laqués RAL 9010 face intérieure."),
            ],
            [said(F.AEV, "A*3 E*7B V*A3"), said(F.AEV, "A*2 E*5B V*A2")],
        ),
        item("3 Porte", ItemKind.DOOR, [said(F.COLOR, "RAL 3004"), said(F.COLOR, "RAL 6005")], []),
        # the frame's colour, and two for its blinds
        item(
            "5 Baies du séjour",
            ItemKind.WINDOW,
            [
                said(F.COLOR, "RAL 7022"),
                said(F.COLOR, "RAL 8004", "occultants"),
                said(F.COLOR, "RAL 8003", "occultants"),
            ],
            [],
        ),
        # no code to choose between
        item("4 Volets", ItemKind.SHUTTER, [said(F.COLOR, "blanc"), said(F.COLOR, "beige")], []),
    ]
    recap = Recap(filename="cctp.md", template=template, columns=columns)
    assert [(q.row, q.text, q.items) for q in questions(recap)] == [
        ("Colour", "RAL 8019 or au choix de l'architecte?", ["1 Fenêtres et portes-fenêtres"]),
        ("AEV", "A*3 E*7B V*A3 or A*2 E*5B V*A2?", ["2 Châssis fixes"]),
        ("Colour", "RAL 3004 or RAL 6005?", ["3 Porte"]),
        ("Colour", "RAL 8004 or RAL 8003 (occultants)?", ["5 Baies du séjour"]),
    ]


SISTERS = (
    "# 5 Menuiseries extérieures\n\n"
    "## 5.1 Généralités\n\nLes menuiseries seront en aluminium laqué RAL 7016.\n\n"
    "## 5.2 Fenêtres\n\n"
    "### 5.2.1 Fenêtres des bureaux\n\n"
    "Fenêtres oscillo-battantes, double vitrage 4/16/4 argon, Uw ≤ 1,3 W/m².K.\n\n"
    "### 5.2.2 Fenêtres des sanitaires\n\nFenêtres à soufflet, Uw ≤ 1,3 W/m².K.\n\n"
    "### 5.2.3 Fenêtres de l'atelier\n\nFenêtres fixes, Uw ≤ 1,4 W/m².K.\n\n"
    "## 5.3 Porte de service\n\nPorte pleine.\n"
)


def _sisters_recap(cctp: str = SISTERS) -> Recap:
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    return draft_recap(build_items(sheet, chunks), filename=sheet.filename)


def test_a_cell_an_item_needs_that_nothing_fills_is_asked_with_what_its_sisters_say() -> None:
    recap = _sisters_recap()
    # the windows need a glazing; the door takes the chapter's material and colour
    (gap,) = gaps(recap)
    assert (gap.row, gap.text, gap.items) == (
        "Glazing composition",
        "Which glazing? None was read for them; 5.2.1 has double vitrage 4/16/4 argon.",
        ["5.2.2 Fenêtres des sanitaires", "5.2.3 Fenêtres de l'atelier"],
    )
    workbook = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    assert "Empty cells sheet" in workbook["Recap"]["A2"].value
    row, question, items, sources = (c.value for c in workbook["Empty cells"][2])
    assert (row, question) == (gap.row, gap.text)
    assert items == "2: 5.2.2 Fenêtres des sanitaires; 5.2.3 Fenêtres de l'atelier"
    assert sources.startswith("5.2.1: double vitrage 4/16/4 argon: Fenêtres oscillo-battantes")


def test_an_empty_cell_is_asked_only_of_the_items_that_need_it() -> None:
    recap = _sisters_recap(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Généralités\n\nLes menuiseries seront en aluminium laqué RAL 7016.\n\n"
        "## 5.2 Fenêtres\n\n"
        "### 5.2.1 Fenêtres des bureaux\n\n"
        "Fenêtres oscillo-battantes, double vitrage 4/16/4 argon, Uw ≤ 1,3 W/m².K.\n\n"
        "### 5.2.2 Châssis vitré intérieur\n\nChâssis fixe, double vitrage 4/16/4.\n\n"
        "### 5.2.3 Châssis à panneaux pleins\n\nChâssis fixe.\n\n"
        "### 5.2.4 Réfection des fenêtres de la loge\n\nRemplacement des joints.\n\n"
        "### 5.2.5 Fenêtres de l'atelier\n\n"
        "Fenêtres fixes, vitrage feuilleté 44.2, Uw ≤ 1,4 W/m².K.\n\n"
        "### 5.2.6 Châssis du local de stockage\n\n"
        "Châssis fixe à remplissage par panneaux pleins.\n\n"
        "### 5.2.7 Adaptation des fenêtres de la cuisine\n\nReprise des pièces d'appui.\n\n"
        "### 5.2.8 Fenêtres de la salle\n\n"
        "Fenêtres à soufflet sur allège en panneau plein, Uw ≤ 1,3 W/m².K.\n\n"
        "## 5.3 Ensemble vitré avec porte\n\nEnsemble à un vantail.\n"
    )
    # no Uw for an indoor frame, no glass for solid panels by their title or their text,
    # nothing for a repair or an adaptation; a window's solid spandrel leaves its glass
    # asked; a safety glass is a glazing; a door set with fixed lights needs glass and a Uw
    assert [(gap.row, gap.items) for gap in gaps(recap)] == [
        ("Glazing composition", ["5.2.8 Fenêtres de la salle"]),
        ("Glazing composition", ["5.3 Ensemble vitré avec porte"]),
        ("Uw (window)", ["5.3 Ensemble vitré avec porte"]),
    ]
    recap = _sisters_recap(
        "# 6 Occultations\n\n"
        "## 6.1 Volets roulants\n\nVolets roulants à commande électrique.\n\n"
        "## 6.2 Stores toile\n\nStores à projection, commande par treuil.\n\n"
        "## 6.3 Porte provisoire de chantier\n\nPorte d'accès au chantier.\n"
    )
    # a blind in fabric has no frame to price, a temporary door no colour
    assert [(gap.row, gap.items) for gap in gaps(recap)] == [
        ("Frame material", ["6.1 Volets roulants", "6.3 Porte provisoire de chantier"]),
        ("Colors", ["6.1 Volets roulants", "6.2 Stores toile"]),
    ]


def test_a_variant_s_empty_cell_is_offered_the_values_of_the_article_it_repeats() -> None:
    recap = _sisters_recap(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Fenêtres\n\n"
        "Nota : les fenêtres de ce chapitre auront un Uw ≤ 1,3 W/m².K.\n\n"
        "### 3.1.1 Fenêtres des bureaux\n\n"
        "Fenêtres en bois, double vitrage 4/16/4, teinte RAL 9010.\n\n"
        "## 3.8 Variante\n\n"
        "### 3.8.1 Fenêtres des bureaux\n\nFenêtres en aluminium, double vitrage 4/16/4.\n"
    )
    # what the article says, or its chapter says of it
    assert [gap.text for gap in gaps(recap)] == [
        "Which Uw? None was read for it; 3.1.1 has Uw ≤ 1,3 W/m2.K.",
        "Which colour? None was read for it; 3.1.1 has RAL 9010.",
    ]


def test_a_blind_with_two_colours_of_its_own_is_asked_which_not_the_windows_one() -> None:
    recap = _sisters_recap(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Fenêtres et volets\n\n"
        "Teinte RAL 7022.\n\n"
        "### 3.1.1 Fenêtres des bureaux\n\nFenêtres en aluminium.\n\n"
        "### 3.1.2 Volets roulants\n\nVolets roulants, lames et coulisses RAL 8004 ou 8003.\n"
    )
    assert [(q.text, q.items) for q in questions(recap)] == [
        ("RAL 8004 or RAL 8003?", ["3.1.2 Volets roulants"])
    ]


def _blinds_recap(template: RecapTemplate = DEFAULT_TEMPLATE) -> object:
    cctp = (
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Généralités\n\nLes menuiseries seront thermolaquées, teinte RAL 7016.\n\n"
        "## 4.2 Châssis des logements\n\n"
        "Châssis aluminium à deux vantaux.\n\n"
        "Les occultants extérieurs seront de teinte RAL 8004 ou RAL 8003.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    return draft_recap(build_items(sheet, chunks), filename=sheet.filename, template=template)


def test_the_colour_an_item_says_of_its_blinds_goes_with_them() -> None:
    recap = _blinds_recap()
    # the frame takes the general colour: its own text gives only the blinds'
    assert _cell(recap, 1, "Colors") == ["↑ RAL 7016"]
    # the blinds take one of two colours: both are held, and which one holds is asked
    assert _cell(recap, 1, "Shutters and sun protection") == []
    assert _asked(recap, 1, "Shutters and sun protection") == ["RAL 8004", "RAL 8003"]
    (asked,) = questions(recap)
    assert (asked.row, asked.text) == (
        "Shutters and sun protection (colour)",
        "RAL 8004 or RAL 8003?",
    )


def test_a_blind_s_material_said_by_a_window_shows_with_the_blind() -> None:
    recap = _sisters_recap(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Généralités\n\nLes menuiseries seront en PVC.\n\n"
        "## 3.2 Fenêtres avec volets roulants\n\n"
        "Fenêtres à la française.\n\nLes volets auront un tablier en aluminium.\n"
    )
    assert _cell(recap, 1, "Frame material") == ["↑ PVC"]
    assert _cell(recap, 1, "Shutters and sun protection") == ["Aluminium"]


def test_a_blind_s_fire_class_stays_on_its_row_and_says_whose_it_is() -> None:
    cctp = (
        "# 4 Menuiseries extérieures\n\n"
        "## 4.3 Fenêtres de toit avec store intérieur\n\n"
        "Fenêtres de toit en bois, ouverture par projection.\n\n"
        "Les stores intérieurs devront justifier d'une réaction au feu M1.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename=sheet.filename)
    assert recap.columns[1].kind is ItemKind.WINDOW
    assert _cell(recap, 1, "Fire rating") == ["M1 (stores)"]


def test_a_form_with_no_shutter_row_shows_the_blinds_colour_as_theirs() -> None:
    form = RecapTemplate(
        name="frames",
        sections=(RecapSection(title="s", rows=(RecapRow(label="Teinte", fields=(F.COLOR,)),)),),
    )
    recap = _blinds_recap(form)
    assert _cell(recap, 1, "Teinte") == ["↑ RAL 7016"]
    assert _asked(recap, 1, "Teinte") == ["RAL 8004 (occultants)", "RAL 8003 (occultants)"]
    (asked,) = questions(recap)
    assert asked.text == "RAL 8004 or RAL 8003 (occultants)?"


def test_an_item_priced_apart_says_so_on_the_recap() -> None:
    cctp = (
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Fenêtres des bureaux\n\n"
        "Fenêtres en aluminium laqué.\n\n"
        "## 4.2 Châssis fixes du hall\n\n"
        "Châssis fixes en aluminium. À chiffrer en option.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename=sheet.filename)
    assert recap.columns[1].priced_apart is None
    apart = recap.columns[2].priced_apart
    assert apart is not None and apart.quote == "À chiffrer en option."
    assert apart.chunk_id is not None  # the web recap opens its source

    wb = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    heads = {row[0]: row[1:] for row in wb["Recap"].iter_rows(min_row=3, values_only=True)}
    assert heads["Priced apart"] == (None, None, '"À chiffrer en option."')
    assert "Priced apart" not in _head_rows(CCTP)


def _head_rows(cctp: str) -> list[str]:
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename=sheet.filename)
    wb = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    return [row[0] for row in wb["Recap"].iter_rows(min_row=3, values_only=True)]
