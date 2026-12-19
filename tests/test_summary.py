"""The go/no-go summary of a tender. Every passage here is made up, in the way such
documents are usually worded."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.test_dce import _wait, _zip
from tests.test_dpgf import DPGF
from tests.test_tender_files import CCTP, _client
from zeal.summary import scan_folder, summarise, text_layer

RC = """ARTICLE 1 - OBJET
Lot 02 : Menuiseries extérieures
ARTICLE 2 - LIEU D'EXECUTION
Lieu d'exécution : 4 allée des Pins, 54500 Vandœuvre-lès-Nancy.
ARTICLE 3 - VISITE DU SITE
Une visite des lieux est obligatoire.
ARTICLE 9 - REMISE DES OFFRES
Date et heure limites de réception des offres : 15/01/2027 à 12 h 00.
"""

CCAP = """4.5 Retenue de garantie
Une retenue de garantie de 5 % est appliquée sur chaque acompte.
"""


def _pdf(*pages: str) -> bytes:
    """A PDF whose pages carry these lines; an empty one is a page of images."""
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_font("Helvetica", size=10)
    for text in pages:
        pdf.add_page()
        for line in text.splitlines():
            pdf.cell(0, 5, line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def test_pages_without_text_to_read_are_told_apart() -> None:
    data = _pdf("Le titulaire remet son offre avant la date limite fixée.", "", "12")
    assert text_layer(data, "RC.pdf") == (3, [2, 3])
    assert text_layer(b"not a pdf", "RC.pdf") == (0, [])
    assert text_layer(data, "notes.md") == (0, [])
    found = scan_folder([("RC.pdf", "rc", data), ("plan.pdf", "plan", data)])
    assert found == [{"path": "RC.pdf", "kind": "rc", "pages": 3, "unread": [2, 3]}]


def _summary(**parts: Any) -> dict[str, Any]:
    given: dict[str, Any] = {
        "listing": [],
        "links": {},
        "lot": None,
        "terms": None,
        "asbestos": None,
        "scans": None,
        "sheet": None,
        "recap": None,
        "dpgf": None,
        "cctp": "cctp.pdf",
        "ocr": False,
    }
    return summarise(**{**given, **parts})


def test_the_summary_names_what_the_folder_lacks_and_what_no_document_gives() -> None:
    listing = [
        {"path": "RC.pdf", "kind": "rc"},
        {"path": "CCAP.pdf", "kind": "ccap", "earlier": True},
        {"path": "CCAP indice B.pdf", "kind": "ccap"},
        {"path": "CCTP lot 2.pdf", "kind": "cctp"},
        {"path": "Plan RDC.pdf", "kind": "plan"},
        {"path": "Plomb.pdf", "kind": "lead"},
    ]
    term = {"field": "visit", "quote": "visite obligatoire", "document": "RC.pdf", "page": 2}
    found = _summary(
        listing=listing,
        terms={"fields": {"visit": [term, {**term, "code": "optional"}]}, "read": ["RC.pdf"]},
        asbestos={
            "pages": [
                {"document": "A.pdf", "page": n, "reason": "joinery", "quote": "mastic"}
                for n in range(5)
            ],
            "read": ["A.pdf"],
            "surveys": 1,
        },
        scans=[
            {"path": "RC.pdf", "kind": "rc", "pages": 4, "unread": []},
            {"path": "CCAP indice B.pdf", "kind": "ccap", "pages": 9, "unread": [1, 2]},
        ],
        pending=["cctp"],
    )
    assert found["pending"] == ["cctp"]
    assert found["pieces"]["ccap"] == ["CCAP indice B.pdf"]  # the latest issue only
    assert found["pieces"]["cctp"] == ["CCTP lot 2.pdf"]
    assert found["missing"] == ["ae", "dpgf"]
    assert found["earlier"] == 1 and found["plans"] == 1 and found["lead"] == ["Plomb.pdf"]
    assert found["terms"]["visit"]["others"] == 1
    assert "deadline" in found["missing_terms"] and "visit" not in found["missing_terms"]
    assert found["asbestos"]["joinery_count"] == 5 and len(found["asbestos"]["joinery"]) == 3
    assert [s["path"] for s in found["unread"]] == ["CCAP indice B.pdf"]


def test_a_tender_from_its_cctp_alone_lacks_nothing_it_was_never_given() -> None:
    found = _summary(terms={"fields": {}, "read": [], "folder": False})
    assert found["folder"] is False
    assert found["missing"] == [] and found["missing_terms"] == []
    assert found["pieces"]["cctp"] == ["cctp.pdf"]
    assert found["asbestos"] is None and found["pending"] == []


SPEC = (
    "# 3 Menuiseries extérieures\n\n"
    "## 3.1 Généralités\n\n"
    "Les ouvrages seront conformes au NF DTU 36.5.\n\n"
    "## 3.2 Fenêtres M1\n\n"
    "Fenêtres en PVC blanc, ouvrant à la française, Uw ≤ 1,3 W/m².K.\n\n"
    "## 3.3 Fenêtres M2\n\n"
    "Fenêtres en PVC blanc, oscillo-battantes, Uw ≤ 1,3 W/m².K.\n\n"
    "## 3.4 Porte d'entrée P1\n\n"
    "Porte en aluminium avec serrure 3 points.\n\n"
    "## 3.5 Portes de service acier P2\n\n"
    "Porte pleine, serrure 3 points, ferme-porte.\n\n"
    "## 3.6 Ensembles aluminium\n\n"
    "### 3.6.1 Ensemble vitré E1 du hall\n\n"
    "Châssis fixe et porte vitrée, 2400 x 2500.\n\n"
    "## 3.7 Volets roulants\n\n"
    "Volets roulants à lames en aluminium, manœuvre électrique.\n\n"
    "## 3.8 Dépose des menuiseries existantes\n\n"
    "Les menuiseries existantes en bois seront déposées et évacuées.\n"
)


def test_the_materials_are_those_of_the_joinery_to_supply() -> None:
    from zeal.domain.spec import SpecSheet
    from zeal.extraction.rules import extract_with_rules
    from zeal.ingest.chunking import chunk_document
    from zeal.ingest.parsers import parse_document
    from zeal.recap import draft_for
    from zeal.summary import materials

    document, _ = parse_document(SPEC.encode(), "cctp.md")
    chunks = chunk_document(document)
    reqs = extract_with_rules(chunks)
    sheet = SpecSheet(document_id="d", filename="cctp.md", model="rules", requirements=reqs)
    recap = draft_for(sheet, chunks)
    # the old wooden joinery removed is only cited; the shutters' aluminium is not a frame's;
    # the service doors are steel by their heading
    found = materials(sheet, recap)
    assert [(m["material"], m["items"]) for m in found] == [("pvc", 2), ("alu", 2), ("aci", 1)]
    assert found[0]["page"] is None and "PVC" in found[0]["quote"]
    # with no item, the materials the CCTP names
    assert [m["material"] for m in materials(sheet)] == ["pvc", "alu", "boi"]


def test_an_item_given_two_frame_materials_shows_both() -> None:
    from zeal.domain.spec import SpecSheet
    from zeal.extraction.rules import extract_with_rules
    from zeal.ingest.chunking import chunk_document
    from zeal.ingest.parsers import parse_document
    from zeal.recap import draft_for
    from zeal.summary import materials

    spec = (
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Menuiseries métalliques\n\n"
        "### 5.1.1 Façades vitrées et baies d'accès\n\n"
        "Ensemble aluminium : toutes les menuiseries de ce chapitre comportent :\n"
        "- ossature en profilés acier thermolaqués à rupture de pont thermique ;\n"
        "- un double vitrage 4/16/4.\n\n"
        "#### 5.1.1.1 Ensemble type 1\n\n"
        "Châssis fixe toute hauteur, 2400 x 2600.\n\n"
        "#### 5.1.1.2 Ensemble type 2\n\n"
        "Châssis fixe et ouvrant à la française, 1800 x 2600.\n"
    )
    document, _ = parse_document(spec.encode(), "cctp.md")
    chunks = chunk_document(document)
    reqs = extract_with_rules(chunks)
    sheet = SpecSheet(document_id="d", filename="cctp.md", model="rules", requirements=reqs)
    found = materials(sheet, draft_for(sheet, chunks))
    # a steel frame with aluminium ones in it: the recap asks which holds, both are said
    assert [(m["material"], m["items"]) for m in found] == [("aci", 2), ("alu", 2)]


def test_units_count_assemblies_and_not_a_shutter_s_controls() -> None:
    from zeal.domain.dpgf import DpgfLine
    from zeal.domain.items import ItemKind
    from zeal.recap import DEFAULT_TEMPLATE, Recap, RecapColumn
    from zeal.summary import items

    def line(row: int, designation: str, unit: str, quantity: float) -> DpgfLine:
        return DpgfLine(
            sheet="DPGF", row=row, designation=designation, unit=unit, quantity=quantity
        )

    window = RecapColumn(
        title="2.1 Ensemble menuisé",
        kind=ItemKind.WINDOW,
        lines=[line(4, "Ensemble fenêtre et châssis fixe", "ens", 6)],
    )
    shutter = RecapColumn(
        title="2.4 Volets roulants",
        kind=ItemKind.SHUTTER,
        lines=[
            line(9, "Volet roulant motorisé", "u", 12),
            line(10, "Commande centralisée des volets", "u", 12),
            line(11, "Plus-value pour moteur radio", "u", 12),
        ],
    )
    recap = Recap(filename="cctp.pdf", template=DEFAULT_TEMPLATE, columns=[window, shutter])
    titles = ["2.1 Ensemble menuisé"]
    assert items(recap) == [
        {"kind": "window", "items": 1, "units": 6, "uncounted": 0, "titles": titles},
        {
            "kind": "shutter",
            "items": 1,
            "units": 12,
            "uncounted": 0,
            "titles": ["2.4 Volets roulants"],
        },
    ]
    # a blank quantity is no count: the item is uncounted, never 0 units
    blank = RecapColumn(
        title="2.2 Porte", kind=ItemKind.DOOR, lines=[line(12, "Porte d'entrée", "u", 0)]
    )
    recap = Recap(filename="cctp.pdf", template=DEFAULT_TEMPLATE, columns=[blank])
    assert items(recap) == [{"kind": "door", "items": 1, "uncounted": 1, "titles": ["2.2 Porte"]}]


def _summary_done(client: TestClient, doc: str) -> dict[str, Any]:
    for _ in range(200):
        got = client.get(f"/api/v1/documents/{doc}/summary")
        assert got.status_code == 200, got.text
        if not got.json()["pending"]:
            return dict(got.json())
        time.sleep(0.05)
    raise AssertionError("the summary was still being read")


def test_a_tender_s_summary_gathers_what_each_reader_found(tmp_path: Path) -> None:
    survey = _pdf(
        "Rapport de reperage amiante avant travaux\nConclusions\n"
        "Dans le cadre de la mission, il a ete repere des materiaux et produits contenant de\n"
        "l'amiante sur decision de l'operateur ou apres analyse en laboratoire.\n"
        "Mastic de vitrage des fenetres : presence d'amiante.",
        "",
    )
    folder = _zip(
        {
            "DCE/01 RC.md": RC.encode(),
            "DCE/02 CCAP.md": CCAP.encode(),
            "DCE/CCTP Lot 02 Menuiseries exterieures.md": CCTP.encode(),
            "DCE/DPGF Lot 02 Menuiseries exterieures.xlsx": DPGF,
            "DCE/Diagnostics/Reperage amiante.pdf": survey,
            "DCE/Plans/Facade nord.pdf": _pdf(""),
        }
    )
    with _client(tmp_path) as client:
        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        assert sent.status_code == 202, sent.text
        doc = sent.json()["document_id"]
        _wait(client, sent.json()["job_id"])
        found = _summary_done(client, doc)
        assert found["folder"] is True
        assert found["lot"]["numbers"] == "2"
        assert found["terms"]["place"]["text"] == "4 allée des Pins, 54500 Vandœuvre-lès-Nancy"
        assert found["terms"]["deadline"]["text"] == "2027-01-15 12:00"
        assert found["terms"]["retention"]["document"] == "02 CCAP.md"
        assert {m["material"] for m in found["materials"]} == {"pvc", "alu"}
        assert all(m["quote"] and m["chunk_id"] for m in found["materials"])
        kinds = {i["kind"]: i for i in found["items"]}
        assert kinds["window"]["items"] == 1 and kinds["window"]["units"] == 7
        assert kinds["door"]["units"] == 1
        assert found["dpgf"]["lines"] == 5 and found["dpgf"]["for_memory"] == 1
        assert found["dpgf"]["left"] == 1
        assert found["missing"] == ["ae"]
        assert found["asbestos"]["joinery_count"] == 1
        assert found["asbestos"]["joinery"][0]["page"] == 1
        # the plan of images is no written piece; the survey's page of images is, and
        # shows where the asbestos part lists it
        assert found["asbestos"]["skipped"] == {"Diagnostics/Reperage amiante.pdf": [2]}
        assert found["unread"] == []
        assert found["pieces"]["dpgf"] == ["DPGF Lot 02 Menuiseries exterieures.xlsx"]
        assert found["ocr"] is False
        link = found["links"]["01 RC.md"]
        assert client.get(link).content == RC.encode()
        assert client.get("/api/v1/documents/0123456789abcdef/summary").status_code == 404
