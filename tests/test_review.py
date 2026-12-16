"""The estimator's review of a drafted recap: changes replayed, measured, and turned into keys."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from openpyxl import load_workbook

from zelles.domain.items import build_items
from zelles.domain.spec import SpecField, SpecSheet
from zelles.extraction.confidence import RuleRecord
from zelles.extraction.rules import extract_with_rules
from zelles.ingest.chunking import chunk_document
from zelles.ingest.parsers import parse_document
from zelles.recap import GENERAL_COLUMN, Recap, draft_recap, offered_once, recap_to_xlsx
from zelles.review import (
    EXPECTED_DRAFT,
    ITEMS_DRAFT,
    ReviewAction,
    draft_keys,
    keys_zip,
    review_recap,
)

F = SpecField
WINDOW, DOOR = "2.2 Fenêtres PVC M1", "2.3 Porte d'entrée P1"
UW_ROW = "Uw (window)"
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


@pytest.fixture
def recap() -> Recap:
    document, _ = parse_document(CCTP.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    return draft_recap(build_items(sheet, chunks), filename=sheet.filename)


def _change(column: str, row: str, field: SpecField, action: str, value: str = "", **kw: object):  # type: ignore[no-untyped-def]
    return ReviewAction.model_validate(
        {"column": column, "row": row, "field": field, "action": action, "value": value, **kw}
    )


def _lines(recap: Recap, column: str, row: str) -> list[tuple[str, str]]:
    index = next(i for i, r in enumerate(recap.template.rows()) if r.label == row)
    cells = next(c.cells for c in recap.columns if c.title == column)
    return [(v.value, v.review) for v in cells[index]]


def test_an_untouched_draft_is_all_kept(recap: Recap) -> None:
    reviewed = review_recap(recap, [])
    counts = reviewed.counts
    assert counts.drafted == counts.kept == 9
    assert (counts.pasteable, counts.from_draft) == (1.0, 1.0)
    assert reviewed.minutes is None and reviewed.unmatched == 0


def test_lines_are_edited_removed_added_and_restored(recap: Recap) -> None:
    changes = [
        _change(
            DOOR,
            "Hardware",
            F.HARDWARE,
            "edit",
            "serrure 3 points",
            new_value="serrure  3 points A2P",
        ),
        _change(WINDOW, "Colors", F.COLOR, "remove", "PVC blanc"),
        _change(WINDOW, "Colors", F.COLOR, "add", new_value="blanc RAL 9016"),
        _change(WINDOW, "Frame material", F.FRAME_MATERIAL, "remove", "PVC"),
        _change(WINDOW, "Frame material", F.FRAME_MATERIAL, "restore", "PVC"),
    ]
    reviewed = review_recap(recap, changes)
    done = reviewed.recap
    assert _lines(done, DOOR, "Hardware") == [("serrure 3 points A2P", "edited")]
    assert _lines(done, WINDOW, "Colors") == [("PVC blanc", "removed"), ("blanc RAL 9016", "added")]
    assert _lines(done, WINDOW, "Frame material") == [("PVC", "drafted")]
    counts = reviewed.counts
    assert (counts.drafted, counts.kept, counts.edited, counts.removed, counts.added) == (
        9,
        7,
        1,
        1,
        1,
    )
    assert counts.pasteable == pytest.approx(7 / 9)
    assert counts.from_draft == pytest.approx(7 / 9)  # 7 kept of 9 lines that stand


def test_an_added_line_is_edited_or_taken_back_by_its_text(recap: Recap) -> None:
    changes = [
        _change(DOOR, "Hardware", F.HARDWARE, "add", new_value="ferme-porte"),
        _change(
            DOOR, "Hardware", F.HARDWARE, "edit", "ferme-porte", new_value="ferme-porte à bras"
        ),
        _change(DOOR, "Colors", F.COLOR, "add", new_value="gris"),
        _change(DOOR, "Colors", F.COLOR, "remove", "gris"),
    ]
    done = review_recap(recap, changes).recap
    assert _lines(done, DOOR, "Hardware") == [
        ("serrure 3 points", "drafted"),
        ("ferme-porte à bras", "added"),
    ]
    assert _lines(done, DOOR, "Colors") == []


def test_a_general_clause_change_reaches_the_items_that_inherit_it(recap: Recap) -> None:
    change = _change(GENERAL_COLUMN, UW_ROW, F.UW, "edit", "Uw ≤ 1,4 W/m2.K", new_value="Uw ≤ 1,5")
    done = review_recap(recap, [change]).recap
    assert _lines(done, GENERAL_COLUMN, UW_ROW) == [("Uw ≤ 1,5", "edited")]
    assert _lines(done, DOOR, UW_ROW) == [("Uw ≤ 1,5", "edited")]  # inherited
    assert _lines(done, WINDOW, UW_ROW) == [("Uw ≤ 1,3 W/m2.K", "drafted")]  # its own value


def test_changes_the_draft_no_longer_shows_are_counted_not_applied(recap: Recap) -> None:
    changes = [
        _change("9.9 Verrière", "Hardware", F.HARDWARE, "remove", "crémone"),
        _change(DOOR, "No such row", F.HARDWARE, "remove", "serrure 3 points"),
        _change(DOOR, "Hardware", F.HARDWARE, "remove", "serrure 5 points"),
    ]
    reviewed = review_recap(recap, changes)
    assert reviewed.unmatched == 3
    assert reviewed.counts.kept == reviewed.counts.drafted


def test_the_review_time_runs_from_the_first_change_to_the_last(recap: Recap) -> None:
    start = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
    changes = [
        _change(DOOR, "Hardware", F.HARDWARE, "remove", "serrure 3 points", at=start),
        _change(
            DOOR,
            "Hardware",
            F.HARDWARE,
            "restore",
            "serrure 3 points",
            at=start + timedelta(minutes=12),
        ),
    ]
    assert review_recap(recap, changes).minutes == 12


def test_the_standing_lines_become_draft_keys(recap: Recap) -> None:
    changes = [
        _change(WINDOW, "Colors", F.COLOR, "remove", "PVC blanc"),
        _change(WINDOW, UW_ROW, F.UW, "edit", "Uw ≤ 1,3 W/m2.K", new_value="Uw ≤ 1,2 W/m².K"),
        _change(DOOR, "Hardware", F.HARDWARE, "add", new_value="ferme-porte"),
    ]
    expected, items = draft_keys(review_recap(recap, changes))
    requirements = expected["requirements"]
    assert {"field": "uw", "numeric": 1.2} in requirements
    assert {"field": "uw", "numeric": 1.4} in requirements
    assert {"field": "standards", "value": "NF DTU 36.5"} in requirements
    assert {"field": "hardware", "value": "ferme-porte"} in requirements
    assert not any(r.get("value") == "PVC blanc" for r in requirements)
    assert len(requirements) == len({json.dumps(r, sort_keys=True) for r in requirements})
    assert "1 edited, 1 added, 1 removed" in expected["description"]
    by_heading = {i["heading"]: i for i in items["items"]}
    assert list(by_heading) == [WINDOW, DOOR]
    assert by_heading[DOOR]["codes"] == ["P1"]
    door = by_heading[DOOR]["values"]
    assert {"field": "uw", "numeric": 1.4} in door  # inherited from the general clauses
    assert {"field": "hardware", "value": "ferme-porte"} in door
    assert all(v["field"] != "standards" for i in items["items"] for v in i["values"])


def test_the_keys_come_as_one_archive(recap: Recap) -> None:
    with zipfile.ZipFile(io.BytesIO(keys_zip(review_recap(recap, [])))) as archive:
        assert sorted(archive.namelist()) == sorted([EXPECTED_DRAFT, ITEMS_DRAFT])
        assert json.loads(archive.read(ITEMS_DRAFT))["items"][0]["heading"] == WINDOW


def test_the_workbook_leaves_removed_lines_out_and_notes_edits(recap: Recap) -> None:
    changes = [
        _change(DOOR, "Hardware", F.HARDWARE, "remove", "serrure 3 points"),
        _change(
            WINDOW, "Frame material", F.FRAME_MATERIAL, "edit", "PVC", new_value="PVC renforcé"
        ),
    ]
    wb = load_workbook(io.BytesIO(recap_to_xlsx(review_recap(recap, changes).recap)))
    shown = {c.value for row in wb["Recap"].iter_rows() for c in row if isinstance(c.value, str)}
    assert not any("serrure" in text for text in shown)
    assert "PVC renforcé" in shown
    notes = [r[-1].value for r in wb["Sources"].iter_rows(min_row=2)]
    assert "edited (draft: PVC)" in notes


def test_a_line_to_check_taken_into_the_recap_keeps_its_source() -> None:
    document, _ = parse_document(CCTP.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    check = {"hardware.2": RuleRecord(predicted=20, correct=5)}
    recap = draft_recap(build_items(sheet, chunks, check=check), filename="cctp.md", check=check)
    counts = review_recap(recap, []).counts
    assert (counts.drafted, counts.kept, counts.to_check, counts.taken) == (8, 8, 1, 0)

    take = _change(DOOR, "Hardware", F.HARDWARE, "add", new_value="serrure 3 points")
    done = review_recap(recap, [take])
    assert _lines(done.recap, DOOR, "Hardware") == [("serrure 3 points", "added")]
    door = next(c for c in done.recap.columns if c.title == DOOR)
    line = next(v for cell in door.cells for v in cell if v.review == "added")
    assert line.chunk_id and "serrure" in line.quote and line.check
    assert not any(door.to_check)
    assert (done.counts.added, done.counts.taken, done.counts.to_check) == (1, 1, 0)
    assert {"field": "hardware", "value": "serrure 3 points"} in draft_keys(done)[0]["requirements"]

    # taken back out, it is offered again
    out = _change(DOOR, "Hardware", F.HARDWARE, "remove", "serrure 3 points")
    back = review_recap(recap, [take, out]).counts
    assert (back.added, back.taken, back.to_check) == (0, 0, 1)


def test_a_general_clause_to_check_is_taken_on_the_items_that_offer_it() -> None:
    document, _ = parse_document(CCTP.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    check = {"uw.1": RuleRecord(predicted=20, correct=5)}
    recap = draft_recap(build_items(sheet, chunks, check=check), filename="cctp.md", check=check)
    general = "Uw ≤ 1,4 W/m2.K"
    # the clause is offered once, in the general clauses, for the two items it binds; the
    # window also offers its own Uw, read under its heading
    once = [(recap.columns[c].title, v.value) for c, _, v in offered_once(recap)]
    assert once == [(GENERAL_COLUMN, general), (WINDOW, "Uw ≤ 1,3 W/m2.K")]
    assert all(
        any(v.value == general and v.inherited for cell in c.to_check for v in cell)
        for c in recap.columns
        if c.title in (WINDOW, DOOR)
    )
    assert review_recap(recap, []).counts.to_check == 2

    take = _change(GENERAL_COLUMN, UW_ROW, F.UW, "add", new_value=general)
    done = review_recap(recap, [take])
    for column in (GENERAL_COLUMN, WINDOW, DOOR):
        assert (general, "added") in _lines(done.recap, column, UW_ROW)
    door = next(c for c in done.recap.columns if c.title == DOOR)
    line = next(v for cell in door.cells for v in cell if v.value == general)
    assert line.inherited and line.chunk_id
    assert (done.counts.added, done.counts.taken, done.counts.to_check) == (3, 1, 1)

    out = _change(GENERAL_COLUMN, UW_ROW, F.UW, "remove", general)
    back = review_recap(recap, [take, out])
    assert (back.counts.taken, back.counts.to_check) == (0, 2)
    for column in (GENERAL_COLUMN, WINDOW, DOOR):
        assert (general, "added") not in _lines(back.recap, column, UW_ROW)


def test_a_clause_items_inherit_from_their_heading_is_taken_on_all_of_them() -> None:
    cctp = (
        "# 2 Menuiseries extérieures\n\n"
        "## 2.2 Fenêtres\n\n"
        "Les fenêtres de ce chapitre seront en aluminium laqué.\n\n"
        "### 2.2.1 Fenêtre F1\n\n"
        "Fenêtre ouvrant à la française.\n\n"
        "### 2.2.2 Fenêtre F2\n\n"
        "Fenêtre oscillo-battante.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    check = {"frame_material.1": RuleRecord(predicted=20, correct=5)}
    recap = draft_recap(build_items(sheet, chunks, check=check), filename="cctp.md", check=check)
    f1, f2 = "2.2.1 Fenêtre F1", "2.2.2 Fenêtre F2"
    row = next(r.label for r in recap.template.rows() if F.FRAME_MATERIAL in r.fields)
    # the parent heading's material is offered once, on the first window, for both
    assert [(recap.columns[c].title, v.value) for c, _, v in offered_once(recap)] == [
        (f1, "Aluminium")
    ]
    assert review_recap(recap, []).counts.to_check == 1

    take = _change(f1, row, F.FRAME_MATERIAL, "add", new_value="Aluminium")
    done = review_recap(recap, [take])
    for column in (f1, f2):
        assert _lines(done.recap, column, row) == [("Aluminium", "added")]
    assert (done.counts.added, done.counts.taken, done.counts.to_check, done.unmatched) == (
        2,
        1,
        0,
        0,
    )

    out = _change(f1, row, F.FRAME_MATERIAL, "remove", "Aluminium")
    back = review_recap(recap, [take, out])
    assert (back.counts.taken, back.counts.to_check) == (0, 1)
    for column in (f1, f2):
        assert _lines(back.recap, column, row) == []


def _checked_recap(cctp: str, check: dict[str, RuleRecord]) -> Recap:
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    return draft_recap(build_items(sheet, chunks, check=check), filename="cctp.md", check=check)


def test_a_line_to_check_left_out_is_no_longer_offered_until_restored() -> None:
    recap = _checked_recap(CCTP, {"uw.1": RuleRecord(predicted=20, correct=5)})
    own = "Uw ≤ 1,3 W/m2.K"
    leave = _change(WINDOW, UW_ROW, F.UW, "leave", own)
    done = review_recap(recap, [leave])
    once = [(done.recap.columns[c].title, v.value) for c, _, v in offered_once(done.recap)]
    assert (WINDOW, own) not in once
    assert (done.counts.to_check, done.counts.left, done.counts.added, done.unmatched) == (
        1,
        1,
        0,
        0,
    )
    assert own not in [v for v, _ in _lines(done.recap, WINDOW, UW_ROW) if _ == "added"]

    back = review_recap(recap, [leave, _change(WINDOW, UW_ROW, F.UW, "restore", own)])
    assert (back.counts.to_check, back.counts.left, back.unmatched) == (2, 0, 0)


def test_a_general_clause_left_out_leaves_it_on_the_items_too() -> None:
    recap = _checked_recap(CCTP, {"uw.1": RuleRecord(predicted=20, correct=5)})
    general = "Uw ≤ 1,4 W/m2.K"
    done = review_recap(recap, [_change(GENERAL_COLUMN, UW_ROW, F.UW, "leave", general)])
    assert not any(
        v.value == general for c in done.recap.columns for cell in c.to_check for v in cell
    )
    assert (done.counts.to_check, done.counts.left) == (1, 1)


def test_leaving_out_a_line_nothing_offers_is_counted_not_applied() -> None:
    recap = _checked_recap(CCTP, {"uw.1": RuleRecord(predicted=20, correct=5)})
    done = review_recap(recap, [_change(WINDOW, UW_ROW, F.UW, "leave", "Uw ≤ 9")])
    assert (done.counts.left, done.unmatched, done.counts.to_check) == (0, 1, 2)


def test_an_empty_cell_is_asked_until_the_estimator_fills_it() -> None:
    from .test_recap import _sisters_recap

    recap = _sisters_recap()
    office, toilets = "5.2.1 Fenêtres des bureaux", "5.2.2 Fenêtres des sanitaires"
    workshop = "5.2.3 Fenêtres de l'atelier"
    row = "Glazing composition"
    glazing = _change(toilets, row, F.GLAZING_COMPOSITION, "add", new_value="4/16/4")
    (gap,) = review_recap(recap, [glazing]).gaps
    assert (gap.items, gap.text) == (
        [workshop],
        "Which glazing? None was read for it; 5.2.1 has double vitrage 4/16/4 argon.",
    )
    # a line removed leaves its cell empty: which value holds is asked
    uw = _change(office, "Uw (window)", F.UW, "remove", "Uw ≤ 1,3 W/m2.K")
    asked = {g.needed: g for g in review_recap(recap, [glazing, uw]).gaps}
    assert (asked["Uw"].items, asked["Uw"].text) == (
        [office],
        "Which Uw? None was read for it; 5.2.2 has Uw ≤ 1,3 W/m2.K; 5.2.3 has Uw ≤ 1,4 W/m2.K.",
    )


def test_an_item_given_two_classes_shows_neither_and_asks_until_one_is_taken() -> None:
    cctp = (
        "# 5 Menuiseries extérieures\n\n## 5.1 Dispositions communes\n\n"
        "Ensemble léger\n\nLes châssis qui suivent ont une ossature en profilés aluminium.\n\n"
        "Ensemble lourd\n\nLes châssis qui suivent ont une ossature en profilés acier.\n\n"
        "## 5.2 Châssis type 1\n\nChâssis fixe vitré.\n\n"
        "## 5.3 Châssis type 2\n\nChâssis ouvrant à la française.\n\n"
        "## 5.4 Porte d'accès\n\nPorte vitrée en acier.\n"
    )
    document, _ = parse_document(cctp.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    recap = draft_recap(build_items(sheet, chunks), filename=sheet.filename)
    one, two = "5.2 Châssis type 1", "5.3 Châssis type 2"
    # one question for the items given the same two, none for the door's own steel
    (asked,) = review_recap(recap, []).questions
    assert (asked.row, asked.text, asked.items) == (
        "Frame material",
        "Aluminium or Acier?",
        [one, two],
    )
    workbook = load_workbook(io.BytesIO(recap_to_xlsx(recap)))
    # with the sentence that gives each: they may describe two parts of one item
    assert [c.value for c in workbook["Questions"][2]] == [
        "Frame material", "Aluminium or Acier?", None, f"2: {one}; {two}",
        "Aluminium: Les châssis qui suivent ont une ossature en profilés aluminium.\n"
        "Acier: Les châssis qui suivent ont une ossature en profilés acier.",
    ]  # fmt: skip
    # the draft shows neither material on those items, and holds both to check
    assert _lines(recap, one, "Frame material") == []
    # the estimator takes one: the clause two items share is taken on both, and settled
    take = _change(one, "Frame material", F.FRAME_MATERIAL, "add", new_value="Aluminium")
    settled = review_recap(recap, [take])
    assert _lines(settled.recap, two, "Frame material") == [("Aluminium", "added")]
    assert settled.questions == []
    assert "Questions" not in load_workbook(io.BytesIO(recap_to_xlsx(settled.recap))).sheetnames
