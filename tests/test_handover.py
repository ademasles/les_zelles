"""The firm's hand-over sheet: its rows ticked from the tender, its column drafted.

Every form and tender here is made up: a firm's own sheet stays with its data.
"""

from __future__ import annotations

import io
import time
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import ValidationError

from tests.conftest import SERVER_KEY, SIGNED_IN
from zeal.api.app import create_app
from zeal.config import Settings
from zeal.domain.dpgf import DpgfLine
from zeal.domain.items import build_items
from zeal.domain.spec import SpecSheet
from zeal.extraction.confidence import RuleRecord
from zeal.extraction.rules import extract_with_rules
from zeal.handover import (
    FormRow,
    Handover,
    HandoverForm,
    choose_form,
    fill_form,
    handover_html,
    handover_xlsx,
    load_forms,
)
from zeal.ingest.chunking import chunk_document
from zeal.ingest.parsers import parse_document
from zeal.recap import draft_recap, load_templates, recap_to_xlsx

EXAMPLE = Path(__file__).parents[1] / "docs/handover-form.example.toml"

CCTP = (
    "# 5 Menuiseries extérieures\n\n"
    "## 5.1 Généralités\n\n"
    "Les menuiseries seront en PVC blanc RAL 9016, posées en applique intérieure.\n\n"
    "Isolement acoustique de façade DnT,A,tr ≥ 32 dB.\n\n"
    "Affaiblissement acoustique des menuiseries Ra,tr ≥ 30 dB.\n\n"
    "Classement AEV A*3 E*7B V*A2. Un repérage amiante est joint au dossier.\n\n"
    "## 5.2 Fenêtres\n\n"
    "### 5.2.1 Fenêtres des séjours\n\n"
    "Fenêtres oscillo-battantes, double vitrage 4/16/4 argon, Uw ≤ 1,3 W/m².K.\n\n"
    "### 5.2.2 Fenêtres des cuisines\n\nFenêtres à soufflet, Uw ≤ 1,3 W/m².K.\n\n"
    "## 5.3 Porte d'entrée\n\nPorte pleine avec serrure 3 points.\n"
)


def _recap(text: str = CCTP, dpgf: list[DpgfLine] | None = None, check=None):  # type: ignore[no-untyped-def]
    document, _ = parse_document(text.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    book = build_items(sheet, chunks, check=check or {})
    return draft_recap(book, filename="cctp.md", dpgf=dpgf, check=check), chunks


def _form() -> HandoverForm:
    (form,) = load_forms(EXAMPLE)
    return form


def _filled(text: str = CCTP, **kw) -> Handover:  # type: ignore[no-untyped-def]
    recap, chunks = _recap(text, **kw)
    return fill_form(recap, _form(), chunks)


def _row(handover: Handover, section: str, label: str):  # type: ignore[no-untyped-def]
    found = next(s for s in handover.sections if s.title == section)
    return next(r for r in found.rows if r.label == label)


def test_the_example_sheet_loads_as_a_hand_over_sheet_not_a_recap_form() -> None:
    assert load_templates(EXAMPLE) == []
    form = _form()
    assert form.proposed == "Study" and len(form.roles) == 5


def test_a_colour_ticks_its_row_and_nothing_else() -> None:
    sheet = _filled()
    assert _row(sheet, "Colours", "White RAL 9016").text == "X"
    assert _row(sheet, "Colours", "Anthracite RAL 7016").text == ""
    white = _row(sheet, "Colours", "White RAL 9016")
    assert not white.check and "RAL 9016" in white.evidence[0].quote


def test_two_ticks_in_a_one_choice_list_are_flagged() -> None:
    text = CCTP.replace("Fenêtres à soufflet,", "Fenêtres à soufflet en RAL 7016,")
    sheet = _filled(text)
    white = _row(sheet, "Colours", "White RAL 9016")
    grey = _row(sheet, "Colours", "Anthracite RAL 7016")
    assert white.text == grey.text == "X"
    assert white.check == grey.check == ["several lines of this list are ticked: keep one"]


def test_the_ladder_ticks_the_first_line_meeting_the_joinery_figure() -> None:
    sheet = _filled()
    ticked = [r.label for r in sheet.sections[5].rows if r.text == "X"]
    assert ticked == ["33 dB  31 dB  6/16/4"]  # Ra,tr 30 dB: the 31 dB line, not the 28


def test_without_a_joinery_figure_the_facade_s_picks_the_line() -> None:
    text = CCTP.replace("Affaiblissement acoustique des menuiseries Ra,tr ≥ 30 dB.\n\n", "")
    sheet = _filled(text)
    ticked = [r.label for r in sheet.sections[5].rows if r.text == "X"]
    assert ticked == ["33 dB  31 dB  6/16/4"]  # facade 32 dB: the 33 dB line


def test_a_shutter_box_s_rating_is_no_rung() -> None:
    text = CCTP.replace(
        "Affaiblissement acoustique des menuiseries Ra,tr ≥ 30 dB.\n\n",
        "Affaiblissement acoustique des menuiseries Ra,tr ≥ 30 dB.\n\n"
        "Les coffres de volets auront un Dn,e,w + Ctr ≥ 44 dB.\n\n",
    )
    sheet = _filled(text)
    ticked = [r.label for r in sheet.sections[5].rows if r.text == "X"]
    assert ticked == ["33 dB  31 dB  6/16/4"]


def test_a_figure_above_the_ladder_goes_to_its_other_line() -> None:
    text = CCTP.replace("Ra,tr ≥ 30 dB", "Ra,tr ≥ 40 dB").replace("≥ 32 dB", "≥ 42 dB")
    sheet = _filled(text)
    rows = sheet.sections[5].rows
    assert [r.text for r in rows[:3]] == ["", "", ""]
    assert "40 dB" in rows[3].text


def test_a_fitting_mode_ticks_its_row() -> None:
    sheet = _filled()
    assert _row(sheet, "Fitting", "New build, inside insulation").text == "X"
    assert _row(sheet, "Fitting", "Renovation, frame removed").text == ""


def test_a_value_row_takes_the_value_once_for_all_its_items() -> None:
    sheet = _filled()
    uw = _row(sheet, "Thermal", "Uw =")
    assert uw.text == "Uw ≤ 1,3 W/m2.K" and not uw.check
    assert len(uw.evidence[0].items) >= 2
    assert _row(sheet, "Weather tightness", "AEV class asked").text == "A*3 E*7B V*A2"


def test_two_figures_for_one_row_are_flagged() -> None:
    sheet = _filled(CCTP.replace("Fenêtres à soufflet, Uw ≤ 1,3", "Fenêtres à soufflet, Uw ≤ 1,5"))
    uw = _row(sheet, "Thermal", "Uw =")
    assert uw.check == ["the tender gives several values: say which holds"]


def test_door_rows_take_door_values_only() -> None:
    sheet = _filled()
    locks = _row(sheet, "Hardware", "Door locks")
    assert locks.text == "serrure 3 points"
    assert locks.evidence[0].items == ["5.3 Porte d'entrée"]


def test_the_firm_s_product_choices_stay_for_the_estimator() -> None:
    sheet = _filled()
    for row in next(s for s in sheet.sections if s.title == "Frame profiles").rows:
        assert row.manual and row.text == ""


def test_asbestos_is_never_ticked_only_flagged_with_its_passage() -> None:
    sheet = _filled()
    asbestos = _row(sheet, "Site", "Asbestos on site (yes or no)")
    assert asbestos.text == "?" and asbestos.check
    assert "amiante" in asbestos.evidence[0].quote
    silent = _filled(CCTP.replace(" Un repérage amiante est joint au dossier.", ""))
    assert _row(silent, "Site", "Asbestos on site (yes or no)").text == ""


def test_frames_are_counted_from_the_dpgf_lines_of_the_items() -> None:
    lines = [
        DpgfLine(sheet="DPGF", row=5, number="5.2.1", designation="Fenêtre OB", unit="U", quantity=12),
        DpgfLine(sheet="DPGF", row=6, number="5.2.2", designation="Fenêtre soufflet", unit="u", quantity=4),
        DpgfLine(sheet="DPGF", row=7, number="5.3", designation="Porte", unit="ens", quantity=1),
        DpgfLine(sheet="DPGF", row=8, number="5.2.2", designation="Habillage", unit="ml", quantity=30),
    ]  # fmt: skip
    sheet = _filled(dpgf=lines)
    frames = _row(sheet, "Quantities", "Number of frames")
    assert frames.text == "17" and frames.check  # the 30 m of trims are not frames
    assert _row(sheet, "Quantities", "Number of shutters").text == ""


def test_a_mark_from_a_rule_often_wrong_is_to_check() -> None:
    record = RuleRecord(predicted=20, correct=2)
    rules = {
        req.rule
        for req in extract_with_rules(chunk_document(parse_document(CCTP.encode(), "c.md")[0]))
        if req.field.value == "installation" and req.rule
    }
    sheet = _filled(check=dict.fromkeys(rules, record))
    fitting = _row(sheet, "Fitting", "New build, inside insulation")
    assert fitting.text == "X" and fitting.doubtful and not fitting.check
    french = load_workbook(io.BytesIO(handover_xlsx(sheet, "fr")))["Transmission"]
    cell = next(r for r in french.iter_rows() if r[0].value == fitting.label)[1]
    assert cell.value == "X ?" and "its rule" not in cell.comment.text
    assert "sa règle" in cell.comment.text


def test_a_form_must_name_one_of_its_columns_and_one_way_per_row() -> None:
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    with pytest.raises(ValidationError, match="proposed column"):
        HandoverForm.model_validate({**data, "proposed": "Nobody"})
    with pytest.raises(ValidationError, match="one"):
        FormRow(label="x", fields=("color",), tick=("blanc",), other=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="needs its fields"):
        FormRow(label="x", tick=("blanc",))


def test_the_sheet_matching_the_items_material_is_chosen() -> None:
    recap, _ = _recap()
    alu = _form().model_copy(update={"name": "alu", "materials": ("aluminium",)})
    pvc = _form().model_copy(update={"name": "pvc", "materials": ("pvc",)})
    chosen = choose_form([alu, pvc], recap)
    assert chosen is not None and chosen.name == "pvc"
    assert choose_form([], recap) is None


def test_the_page_lays_out_the_firm_s_rows_and_team_columns() -> None:
    sheet = _filled()
    page = handover_html(sheet)
    assert page.count("<th class") == len(sheet.roles)
    assert '<th class="proposed">Study</th>' in page
    assert "White RAL 9016" in page and 'href="#n1"' in page and 'id="n1"' in page
    assert "<style" not in page and "<script" not in page  # the page's policy allows neither
    french = handover_html(sheet, "fr")
    assert "Observations (brouillon)" in french


def test_the_page_escapes_the_tender_s_words() -> None:
    sheet = _filled(CCTP.replace("serrure 3 points", "serrure 3 points <b>x</b>"))
    assert "<b>x</b>" not in handover_html(sheet)


def test_the_workbook_puts_the_sheet_first_with_its_sources() -> None:
    recap, chunks = _recap()
    sheet = fill_form(recap, _form(), chunks)
    workbook = load_workbook(io.BytesIO(recap_to_xlsx(recap, "en", sheet)))
    assert workbook.sheetnames[:3] == ["Hand-over", "Hand-over sources", "Observations (draft)"]
    assert "Recap" in workbook.sheetnames and "Sources" in workbook.sheetnames
    form = workbook["Hand-over"]
    heads = next(r for r in form.iter_rows(values_only=True) if r[1] == "Study")
    assert list(heads[1:6]) == sheet.roles
    white = next(r for r in form.iter_rows() if r[0].value == "White RAL 9016")
    assert white[1].value == "X" and "blanc RAL 9016" in white[1].comment.text
    assert white[2].value is None  # the other teams' columns stay theirs
    sources = list(workbook["Hand-over sources"].iter_rows(values_only=True))
    assert any(r[1] == "White RAL 9016" and "RAL 9016" in r[6] for r in sources[1:])
    alone = load_workbook(io.BytesIO(handover_xlsx(sheet, "fr")))
    assert alone.sheetnames == ["Transmission", "Sources transmission", "Observations (brouillon)"]


def _wait(client: TestClient, job_id: str) -> None:
    for _ in range(100):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] in ("done", "failed"):
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_the_api_serves_the_sheet_when_the_firm_has_one(tmp_path: Path) -> None:
    def settings(template: Path | None) -> Settings:
        return Settings(
            data_dir=tmp_path / "data", llm_model="none", embedding_model="none",
            ocr_enabled=False, recap_template=template, api_key=SERVER_KEY,
        )  # fmt: skip

    with TestClient(create_app(settings(None)), headers=SIGNED_IN) as client:
        assert client.get("/api/v1/info").json()["handover"] is False
        res = client.post(
            "/api/v1/documents", files={"file": ("c.md", CCTP.encode(), "text/markdown")}
        )
        _wait(client, res.json()["job_id"])
        doc = res.json()["document_id"]
        assert client.get(f"/api/v1/documents/{doc}/handover.html").status_code == 404
    with TestClient(create_app(settings(EXAMPLE)), headers=SIGNED_IN) as client:
        assert client.get("/api/v1/info").json()["handover"] is True
        page = client.get(f"/api/v1/documents/{doc}/handover.html?lang=fr")
        assert page.status_code == 200 and "text/html" in page.headers["content-type"]
        assert "Fiche" not in page.text and "Observations (brouillon)" in page.text
        assert client.get("/handover.css").status_code == 200
        book = load_workbook(io.BytesIO(client.get(f"/api/v1/documents/{doc}/recap.xlsx").content))
        assert book.sheetnames[0] == "Transmission"
        sheet = client.get(f"/api/v1/documents/{doc}/handover?lang=fr").json()
        assert sheet["proposed"] == "Study" and sheet["observations"]
        site = next(s for s in sheet["sections"] if s["title"] == "Site")
        asbestos = next(r for r in site["rows"] if r["label"].startswith("Asbestos"))
        assert asbestos["mark"] == "?" and asbestos["evidence"][0]["chunk_id"]
        assert "the tender mentions it" not in asbestos["check"][0]  # said in French
        colours = next(s for s in sheet["sections"] if s["title"] == "Colours")
        ticked = [r for r in colours["rows"] if r["mark"] == "X"]
        assert ticked and all(ev["chunk_id"] for r in ticked for ev in r["evidence"])
