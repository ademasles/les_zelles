"""The pages of an asbestos survey a joinery estimator must read.

Every survey here is made up; the layout follows how such reports are usually built
(conclusions first, a table per room, laboratory results)."""

from __future__ import annotations

from pathlib import Path

from tests.test_dce import _wait, _zip
from tests.test_tender_files import CCTP, _client
from zeal.asbestos import read_surveys, survey_pages

SURVEY = [
    (1, "Rapport de repérage des matériaux contenant de l'amiante avant travaux\nSommaire"),
    (
        2,
        "\n".join(
            [
                "CONCLUSIONS",
                "Dans le cadre de la mission, il a été repéré des matériaux et produits",
                "contenant de l'amiante.",
            ]
        ),
    ),
    (
        5,
        "\n".join(
            [
                "Zone | Matériau | Localisation | Résultat",
                "Séjour | Mastic de vitrage | Fenêtre façade nord | Présence",
                "Séjour | Dalle de sol | Sol | Absence",
            ]
        ),
    ),
    (
        6,
        "\n".join(
            [
                "Chambre | Joint de calfeutrement | Menuiserie extérieure | Absence",
                "Cuisine | Colle de faïence | Mur | Présence",
            ]
        ),
    ),
    (
        7,
        "\n".join(
            [
                "Coffre de volet roulant en fibres-ciment",
                "Amiante détecté (chrysotile)",
            ]
        ),
    ),
]


def test_the_conclusions_and_every_joinery_material_found_with_asbestos() -> None:
    pages = survey_pages(SURVEY, "Amiante.pdf")
    assert [(p.page, p.reason) for p in pages] == [
        (2, "conclusions"),
        (5, "joinery"),
        (7, "joinery"),
    ]
    assert "Mastic de vitrage" in pages[1].quote
    # a row cut in two still says it: the material on one line, the result on the next
    assert "Amiante détecté" in pages[2].quote


def test_a_survey_without_text_is_unread_and_another_survey_counts_if_it_speaks_of_it() -> None:
    texts = {
        "Amiante scan.pdf": [(1, "")],
        "Diagnostics.pdf": [(3, "Appui de fenêtre : présence d'amiante")],
        "Plomb.pdf": [(1, "Peinture des fenêtres : présence de plomb")],
    }
    found = read_surveys(
        [
            ("Amiante scan.pdf", "asbestos", b""),
            ("Diagnostics.pdf", "survey", b""),
            ("Plomb.pdf", "lead", b""),
            ("RC.pdf", "rc", b""),
        ],
        lambda data, path: texts[path],
    )
    assert found.unread == ["Amiante scan.pdf"]
    assert found.read == ["Diagnostics.pdf"]
    assert [(p.document, p.page) for p in found.pages] == [("Diagnostics.pdf", 3)]


def test_a_tender_s_survey_pages_are_served(tmp_path: Path) -> None:
    survey = "\n\n".join(text for _, text in SURVEY)
    folder = _zip(
        {
            "DCE/CCTP Lot 05 Menuiseries exterieures.md": CCTP.encode(),
            "DCE/Diagnostics/Repérage amiante.md": survey.encode(),
        }
    )
    with _client(tmp_path) as client:
        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        assert sent.status_code == 202, sent.text
        doc = sent.json()["document_id"]
        _wait(client, sent.json()["job_id"])
        got = client.get(f"/api/v1/documents/{doc}/asbestos")
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["surveys"] == 1 and body["read"] == ["Diagnostics/Repérage amiante.md"]
        assert {p["reason"] for p in body["pages"]} == {"conclusions", "joinery"}
        link = body["links"]["Diagnostics/Repérage amiante.md"]
        assert client.get(link).content == survey.encode()
        assert client.get("/api/v1/documents/0123456789abcdef/asbestos").status_code == 404
