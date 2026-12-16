"""The app in French: the recap workbook, its questions and notes, the messages it sends."""

from __future__ import annotations

import html
import io
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

from zelles.domain.items import build_items
from zelles.domain.spec import FIELD_CATALOG, SpecField, SpecSheet
from zelles.extraction.confidence import RuleRecord
from zelles.extraction.rules import extract_with_rules
from zelles.i18n import reword, reword_note, tr
from zelles.i18n.fr import COMPOSED, FRENCH
from zelles.ingest.chunking import chunk_document
from zelles.ingest.parsers import parse_document
from zelles.insights import ProductSpec, compare_product
from zelles.recap import (
    DEFAULT_TEMPLATE,
    GENERAL_COLUMN,
    KIND_LABELS,
    Recap,
    draft_recap,
    gaps,
    recap_to_xlsx,
)
from zelles.review import in_language, review_recap

F = SpecField
NBSP = " "
_SLOTS = re.compile(r"\{(\w+)\}")
WEAK = RuleRecord(predicted=20, correct=5)

CCTP = (
    "# 5 Menuiseries extérieures\n\n"
    "## 5.1 Généralités\n\nLes menuiseries seront en aluminium laqué RAL 7016.\n\n"
    "## 5.2 Fenêtres\n\n"
    "### 5.2.1 Fenêtres des bureaux\n\n"
    "Fenêtres oscillo-battantes, double vitrage 4/16/4 argon, Uw ≤ 1,3 W/m².K.\n\n"
    "### 5.2.2 Fenêtres des sanitaires\n\nFenêtres à soufflet, Uw ≤ 1,3 W/m².K.\n\n"
    "## 5.3 Porte de service\n\nPorte pleine avec serrure 3 points.\n"
)


def _recap() -> Recap:
    document, _ = parse_document(CCTP.encode(), "cctp.md")
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    check = {"hardware.2": WEAK}
    return draft_recap(build_items(sheet, chunks, check=check), filename="cctp.md", check=check)


def test_every_label_a_form_shows_is_in_french() -> None:
    labels = {info.label for info in FIELD_CATALOG.values()}
    labels |= {section.title for section in DEFAULT_TEMPLATE.sections}
    labels |= {row.label for row in DEFAULT_TEMPLATE.rows()}
    labels |= {*KIND_LABELS.values(), GENERAL_COLUMN}
    assert not labels - FRENCH.keys()


def test_a_french_text_fills_the_slots_of_its_english() -> None:
    for english, french in FRENCH.items():
        assert set(_SLOTS.findall(english)) == set(_SLOTS.findall(french)), english
    for template in COMPOSED:  # read back by a pattern: a slot may come once only
        slots = _SLOTS.findall(template)
        assert len(slots) == len(set(slots)), template


def test_french_sets_a_non_breaking_space_before_a_two_part_mark() -> None:
    for french in FRENCH.values():
        assert not re.search(r" [:;?!]", french), french
    assert tr("Which glazing?", "fr") == f"Quel vitrage{NBSP}?"


def test_a_text_is_looked_up_by_its_english_and_its_context() -> None:
    assert tr("{n} items", "fr", n=3) == "3 ouvrages"
    assert tr("{n} items", "en", n=3) == "3 items"
    assert tr("Row", "fr") == "Rubrique"
    assert tr("Row", "fr", context="dpgf") == "Ligne"
    assert tr("Row", "en", context="dpgf") == "Row"
    assert tr("Velarix 86", "fr") == "Velarix 86"  # the tender's own words stay as written


@pytest.mark.parametrize(
    ("english", "french"),
    [
        ("Indexing 52 passages", "Indexation de 52 passages"),
        ("Splitting unpaginated pages by article", "Découpage du document par article"),
        (
            "Reading the joinery articles with qwen3.5:9b: 12 calls, about 31,200 tokens of"
            " prompt, about $0.12",
            f"Lecture des articles de menuiserie avec qwen3.5:9b{NBSP}: 12 appels, environ"
            f" 31{NBSP}200 jetons de consigne, environ 0,12 $",
        ),
        ("row 14", "ligne 14"),
        ("≈ row 3", "≈ ligne 3"),
        ("its words name 2.3 Fenêtres", "ses mots désignent 2.3 Fenêtres"),
        ("Velarix 86 at 1.20 x 1.40", "Velarix 86 at 1.20 x 1.40"),  # no template: as written
    ],
)
def test_a_text_the_code_composed_is_read_back_in_french(english: str, french: str) -> None:
    assert reword(english, "fr") == french
    assert reword(english, "en") == english


def test_the_reasons_of_a_note_are_each_put_in_french() -> None:
    note = f"{WEAK.note()}; its article applies to: Fenêtres 1.20 x 1.40"
    assert reword_note(note, "fr") == (
        f"sa règle a eu raison 5 fois sur 20 sur des marchés publics{NBSP}; son article"
        f" s'applique à{NBSP}: Fenêtres 1.20 x 1.40"
    )
    assert reword_note(note, "en") == note
    assert reword_note(None, "fr") == ""


def test_a_product_check_gives_its_reasons_in_french() -> None:
    document, _ = parse_document(CCTP.encode(), "cctp.md")
    sheet = SpecSheet(
        document_id="d",
        filename="cctp.md",
        model="rules",
        requirements=extract_with_rules(chunk_document(document)),
    )
    checks = compare_product(sheet, ProductSpec(name="XR 40", uw=1.4, frame_material="PVC"))
    reasons = {reword_note(c.reason, "fr") for c in checks}
    assert "1,4 proposé, ≤ 1,3 exigé" in reasons
    assert "matériau différent" in reasons
    # every reason the check gives is in the catalogue
    assert not {c.reason for c in checks} & reasons


def test_the_workbook_is_written_in_french() -> None:
    recap = _recap()
    wb = load_workbook(io.BytesIO(recap_to_xlsx(recap, "fr")))
    assert wb.sheetnames == ["Récap", "À vérifier", "Cases vides", "Sources", "Hors ouvrage"]
    form = wb["Récap"]
    assert form["A1"].value == "Récapitulatif technique (brouillon) - cctp.md"
    assert "feuille À vérifier" in form["A2"].value
    # the general clauses' column is named in French, an item's as the CCTP writes it
    assert [form.cell(3, c).value for c in range(2, 5)] == [
        "Clauses générales",
        "5.2.1 Fenêtres des bureaux",
        "5.2.2 Fenêtres des sanitaires",
    ]
    labels = [form.cell(r, 1).value for r in range(1, form.max_row + 1)]
    assert "Uw (fenêtre)" in labels
    assert "Matériaux et finitions" in labels
    (offered,) = wb["À vérifier"].iter_rows(min_row=2, values_only=True)
    assert offered[1:3] == ("Quincaillerie", "serrure 3 points")
    assert offered[6] == "sa règle a eu raison 5 fois sur 20 sur des marchés publics"
    row, question, items, _ = (c.value for c in wb["Cases vides"][2])
    assert (row, question) == (
        "Composition du vitrage",
        f"Quel vitrage{NBSP}? Rien n'a été lu pour cet ouvrage{NBSP}; 5.2.1 indique double"
        " vitrage 4/16/4 argon.",
    )
    assert items == f"1{NBSP}: 5.2.2 Fenêtres des sanitaires"
    # no English text of the catalogue is left on any sheet
    english = {k for k, v in FRENCH.items() if k != v and "{" not in k and "|" not in k}
    shown = {c for ws in wb for row in ws.iter_rows(values_only=True) for c in row}
    assert not english & shown


def test_the_workbook_is_still_written_in_english() -> None:
    wb = load_workbook(io.BytesIO(recap_to_xlsx(_recap(), "en")))
    assert wb.sheetnames == ["Recap", "To check", "Empty cells", "Sources", "Not on an item"]


def test_the_web_app_s_recap_says_its_notes_and_questions_in_french() -> None:
    recap = _recap()
    reviewed = review_recap(recap, [])
    shown = in_language(reviewed, "fr")
    (gap,) = shown.gaps
    assert (gap.row, gap.text) == (
        "Composition du vitrage",
        f"Quel vitrage{NBSP}? Rien n'a été lu pour cet ouvrage{NBSP}; 5.2.1 indique double"
        " vitrage 4/16/4 argon.",
    )
    door = shown.recap.columns[-1]
    (line,) = (v for cell in door.to_check for v in cell)
    assert line.check == "sa règle a eu raison 5 fois sur 20 sur des marchés publics"
    # rows and values keep the names the estimator's changes use; the draft is unchanged
    assert shown.recap.template == recap.template
    assert reviewed.recap.columns[-1] == recap.columns[-1]
    assert in_language(reviewed, "en") is reviewed
    assert [g.text for g in gaps(recap)] == [
        "Which glazing? None was read for it; 5.2.1 has double vitrage 4/16/4 argon."
    ]


def test_a_line_held_for_a_question_says_why_in_french() -> None:
    from zelles.recap import _ONE_VALUE, RecapValue, _held_asked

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
    recap = draft_recap(build_items(sheet, chunks), filename="cctp.md")
    shown = in_language(review_recap(recap, []), "fr")
    held = [v.check for cell in shown.recap.columns[1].to_check for v in cell if v.asked]
    assert held == [f"question posée{NBSP}: le marché donne à cet ouvrage une autre couleur"] * 2
    # whatever the class or colour, the note is in French
    for field in [*_ONE_VALUE, None]:
        note = _held_asked(RecapValue(value="RAL 7016", field=field)).check
        assert reword_note(note, "fr") in FRENCH.values()


STATIC = Path(__file__).parents[1] / "src" / "zelles" / "web" / "static"
# The script's literals that are no text a person reads: headers, keys, graph link types.
_NOT_TEXT = {"CONFLICTS_WITH", "Content-Type", "EN", "Enter", "Escape", "FR", "POST", "REFERS_TO"}
_NOT_TEXT |= {"Accept-Language", "X-API-Key", "DELETE"}


WEB_SRC = Path(__file__).parents[1] / "web" / "src"


def test_every_text_the_new_interface_shows_is_in_french() -> None:
    # texts reach the screen through t("..."), count(n, "...", "...") or say("...")
    shown: set[str] = set()
    for source in WEB_SRC.rglob("*.ts*"):
        if source.name.endswith(".test.ts") or source.name == "Kit.tsx":
            continue  # tests and the component gallery are not shown to users
        code = source.read_text(encoding="utf-8")
        shown |= set(re.findall(r'\b(?:t|say)\("([^"]*)"', code))
        shown |= {
            text
            for pair in re.findall(r'count\([^,]+, "([^"]*)", "([^"]*)"', code)
            for text in pair
        }
    assert len(shown) > 60
    assert not shown - FRENCH.keys()


def test_every_text_the_web_app_shows_is_in_french() -> None:
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    shown = {html.unescape(m) for m in re.findall(r'data-i18n(?:-\w+)?="([^"]*)"', page)}
    # what the script writes: each capitalised literal, and what it counts or looks up
    shown |= set(re.findall(r'"([A-Z][^"]*)"', script)) - _NOT_TEXT
    shown |= set(re.findall(r'\bt\("([^"]*)"', script))
    shown |= {
        text for pair in re.findall(r'count\([^,]+, "([^"]*)", "([^"]*)"', script) for text in pair
    }
    assert len(shown) > 90
    assert not shown - FRENCH.keys()
    # a text marked in the page is the one it shows until the catalogue is read
    for key, text in re.findall(r'\bdata-i18n="([^"]*)"[^>]*>([^<]*)<', page):
        assert " ".join(text.split()) == html.unescape(key)
