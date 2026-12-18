"""The pages of an asbestos survey a joinery estimator must read.

Every survey here is made up; the layout follows how such reports are usually built
(conclusions first, a table per room, laboratory results)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_dce import _wait, _zip
from tests.test_tender_files import CCTP, _client
from zeal.asbestos import garbled, read_surveys, survey_pages, survey_reader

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
        lambda data, path: (texts[path], []),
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


def test_a_joint_named_alone_counts_under_a_joinery_heading() -> None:
    table = [
        (
            4,
            "\n".join(
                [
                    "Menuiseries et plafonds",
                    "Localisation | Matériau | Résultat",
                    "Pourtour des baies | Joint noir | Présence d'amiante",
                ]
            ),
        ),
        (5, "Joint de compression gris en tableau | Présence"),
        (6, "Fenêtre séjour | Peinture | Absence\nCuisine | Joint de carrelage | Présence"),
    ]
    pages = survey_pages(table, "Amiante.pdf")
    assert [(p.page, p.reason) for p in pages] == [(4, "joinery"), (5, "joinery")]


def test_the_page_headed_conclusions_is_taken_over_a_cover_that_mentions_them() -> None:
    pages = [
        (1, "Repérage amiante avant travaux\nVoir conclusions en page 7"),
        (2, "Note de synthèse\nConclusion : présence d'amiante : oui"),
        (7, "3. CONCLUSIONS\nIl a été repéré des matériaux contenant de l'amiante."),
    ]
    assert [p.page for p in survey_pages(pages, "Amiante.pdf")] == [7]
    # headed with a section letter, or with the plural in brackets
    for head in (
        "F - CONCLUSIONS",
        "CONCLUSION(S)",
        "4.2. Conclusions du repérage",
        "II CONCLUSIONS",
    ):
        headed = [(1, "Voir conclusions"), (9, f"{head}\nPas d'amiante repéré en façade.")]
        assert [p.page for p in survey_pages(headed, "Amiante.pdf")] == [9]
    # with no page headed so, the first ones that give them
    assert [p.page for p in survey_pages(pages[:2], "Amiante.pdf")] == [1, 2]


def test_a_study_of_the_ground_is_no_survey_and_a_diagnostic_says_so_first() -> None:
    late = [(n, "Diagnostic de l'ouvrage") for n in range(1, 10)]
    texts = {
        "Etude geotechnique G2.pdf": [(1, "Rapport : amiante, voir annexe")],
        "Diagnostic technique.pdf": [*late, (10, "Allège : présence d'amiante")],
        "Diagnostics avant travaux.pdf": [(1, "Amiante et plomb"), (4, "Allège : présence")],
    }
    found = read_surveys(
        [(path, "survey", b"") for path in texts],
        lambda data, path: (texts[path], []),
    )
    assert found.read == ["Diagnostics avant travaux.pdf"]
    assert [(p.document, p.page) for p in found.pages] == [("Diagnostics avant travaux.pdf", 4)]


def test_pages_that_gave_no_text_to_trust_are_told_apart() -> None:
    texts = {
        "Amiante.pdf": [(1, "CONCLUSIONS\nprésence d'amiante"), (2, "#?§"), (3, "")],
        "Amiante labo.pdf": [(1, "x"), (2, "y")],
    }
    skipped = {"Amiante.pdf": [2, 3], "Amiante labo.pdf": [1, 2]}
    found = read_surveys(
        [(path, "asbestos", b"") for path in texts],
        lambda data, path: (texts[path], skipped[path]),
    )
    assert found.read == ["Amiante.pdf"] and found.unread == ["Amiante labo.pdf"]
    assert found.skipped == {"Amiante.pdf": [2, 3]}
    assert found.to_json()["skipped"] == {"Amiante.pdf": [2, 3]}


@pytest.mark.parametrize(
    ("text", "unreadable"),
    [
        ("Les menuiseries extérieures sont déposées avec leur mastic de vitrage. " * 4, False),
        ("Zone | Matériau | Résultat | P001 | P002 | Présence | Absence | Dalle", False),
        (" ".join(["\ue001\ue002\ue003", "#$%&", "\x0b\x0c"] * 12), True),
        (" ".join(["qzrt", "vkpl", "xdfg", "mnbv", "trql", "plmk"] * 12), True),
    ],
)
def test_a_text_layer_with_no_real_words_is_told(text: str, unreadable: bool) -> None:
    assert garbled(text) is unreadable


def test_a_page_of_images_under_a_header_is_read_again_by_ocr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fpdf import FPDF

    from zeal.ingest import parsers

    pdf = FPDF()
    pdf.set_font("Helvetica", size=10)
    pdf.add_page()
    for _ in range(8):
        pdf.cell(
            0,
            5,
            "Le reperage porte sur les menuiseries et leurs joints.",
            new_x="LMARGIN",
            new_y="NEXT",
        )
    for n in (2, 3):
        pdf.add_page()
        pdf.cell(0, 5, f"Rapport 12 - annexe, page {n}")
    data = bytes(pdf.output())
    monkeypatch.setattr(parsers, "_tesseract_available", lambda: True)
    monkeypatch.setattr(
        parsers.PdfiumParser,
        "_ocr",
        lambda self, pdf, index: [("Mastic de vitrage : présence", None)],
    )
    doc, _ = parsers.parse_document(
        data, "amiante.pdf", reread=lambda text: len(text) < 150, ocr_most=1
    )
    assert [p.ocr for p in doc.pages] == [False, True, False]
    assert "Mastic de vitrage" in doc.pages[1].text
    assert doc.warnings == ["page 3 was not read by OCR: over 1 pages"]
    # read as before when nothing asks for more
    plain, _ = parsers.parse_document(data, "amiante.pdf")
    assert [p.ocr for p in plain.pages] == [False, False, False]


def test_a_material_under_the_list_of_those_with_asbestos_holds_some() -> None:
    pages = [
        (
            3,
            "\n".join(
                [
                    "Sommaire",
                    "Liste des matériaux contenant de l'amiante ........ 4",
                    "Menuiseries ........ 9",
                ]
            ),
        ),
        (
            4,
            "\n".join(
                [
                    "Liste des matériaux et produits contenant de l'amiante",
                    "Zone | Matériau | Localisation",
                    "Séjour | Joint noir de compression | Entre maçonnerie et fenêtre bois",
                ]
            ),
        ),
        (
            5,
            "\n".join(
                [
                    "Liste des matériaux et produits contenant de l'amiante",
                    "Cuisine | Dalle de sol | Sol",
                    "Liste des matériaux ne contenant pas d'amiante",
                    "Chambre | Mastic de vitrage | Fenêtre",
                ]
            ),
        ),
    ]
    found = [(p.page, p.reason) for p in survey_pages(pages, "Amiante.pdf")]
    # the contents name the list but are not it
    assert found == [(4, "conclusions"), (5, "conclusions"), (4, "joinery")]


def test_a_first_look_leaves_out_a_ground_study_before_reading_it() -> None:
    first = {
        "R-2041.pdf": "Etude géotechnique de conception, mission G2 AVP. Amiante : non traité",
        "D-17.pdf": "Constat de risque d'exposition au plomb",
        "Amiante.pdf": "Repérage amiante avant travaux",
    }
    read: list[str] = []

    def pages_of(data: bytes, path: str) -> tuple[list[tuple[int | None, str]], list[int]]:
        read.append(path)
        return [(1, "Appui de fenêtre : présence d'amiante")], []

    found = read_surveys(
        [
            ("R-2041.pdf", "asbestos", b""),
            ("D-17.pdf", "lead", b""),
            ("Amiante.pdf", "asbestos", b""),
        ],
        pages_of,
        lambda data, path: first[path],
    )
    assert read == ["Amiante.pdf"] and found.read == ["Amiante.pdf"]


def test_the_ocr_of_a_tender_s_surveys_has_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from zeal.config import Settings
    from zeal.ingest import parsers

    asked: list[int | None] = []

    def parse(data: bytes, filename: str, **options: object) -> tuple[object, None]:
        most = options["ocr_most"]
        assert isinstance(most, int)
        asked.append(most)
        pages = [SimpleNamespace(number=n + 1, text="x", ocr=n < most) for n in range(most + 2)]
        warnings = [f"page {most + 1} was not read by OCR: over {most} pages"]
        return SimpleNamespace(pages=pages, warnings=warnings), None

    monkeypatch.setattr(parsers, "parse_document", parse)
    monkeypatch.setattr(parsers, "ocr_engine", lambda: "tesseract")
    read = survey_reader(Settings(ocr_enabled=True))
    for _ in range(4):
        _, skipped = read(b"%PDF", "Amiante.pdf")
        assert asked[-1] + 1 in skipped
    assert asked == [120, 120, 60, 0]


@pytest.mark.parametrize(
    "page",
    [
        # a laboratory's column header, and the result that clears the sample
        "Échantillon | Matériau | Présence d'amiante\nE3 | Joint de vitrage | Non détecté",
        "Photo 4 : mastic de la fenêtre, fibres d'amiante non détectées",
        "Mastic de vitrage, fenêtre de la cuisine : présence d'amiante : non",
        # the regulatory grid of a material's state, and a mission that names what it seeks
        "Évaluation de l'état de conservation des matériaux contenant de l'amiante\n"
        "Pièce ventilée par ouverture des fenêtres | oui",
        "La mission consiste à identifier et localiser les matériaux et produits contenant "
        "de l'amiante.\nLes fenêtres du séjour ont été visitées.",
    ],
)
def test_a_page_that_clears_or_only_names_what_it_looks_for_is_no_finding(page: str) -> None:
    assert [p for p in survey_pages([(3, page)], "Amiante.pdf") if p.reason == "joinery"] == []


def test_a_report_s_own_title_is_not_its_conclusions() -> None:
    pages = [
        (3, "Rapport de repérage des matériaux et produits contenant de l'amiante\nSommaire"),
        (49, "Fiche récapitulative\nMastic de vitrage : présence d'amiante (après analyse)"),
    ]
    found = survey_pages(pages, "DTA.pdf")
    assert [(p.page, p.reason) for p in found] == [(49, "conclusions"), (49, "joinery")]
