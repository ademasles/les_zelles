"""Layout and wording seen in real Word-exported CCTPs (synthetic text, same patterns)."""

import pytest

from zelles.domain.contents import contents_entries
from zelles.domain.documents import BBox, Block, BlockKind, Chunk, ParsedDocument
from zelles.domain.spec import SpecField
from zelles.extraction.rules import extract_with_rules
from zelles.ingest.chunking import chunk_document
from zelles.ingest.cleaning import clean_text
from zelles.ingest.furniture import is_toc_line, strip_furniture
from zelles.ingest.outline import detect_heading
from zelles.ingest.parsers import _blocks_from_lines, lines_from_chars, parse_document


def test_word_hyphen_codes_and_symbol_bullets_are_kept() -> None:
    raw = "NF EN 14351\x1e1, vitrage 33.1\x1e15\x1e4, oscillo\x1ebattant,  item, −10"
    assert clean_text(raw) == "NF EN 14351-1, vitrage 33.1-15-4, oscillo-battant, - item, -10"


def test_lines_come_from_pdfium_text_with_char_boxes() -> None:
    # pdfium returns "NF EN 14351-1" and "Emissivité" whole in its page text,
    # while per-rectangle extraction split them at the hyphen and the small capital.
    text = "NF EN 14351-1\r\nTrès Basse Emissivité\r\n"
    boxes: list[tuple[float, float, float, float] | None] = []
    for line_index, line in enumerate(text.split("\r\n")):
        top = 800.0 - 20 * line_index
        boxes += [
            None if c.isspace() else (50.0 + 5 * i, top - 10, 55.0 + 5 * i, top)
            for i, c in enumerate(line)
        ]
        boxes += [None, None]
    lines = lines_from_chars(text, boxes[: len(text)], 842.0)
    assert [t for t, _ in lines] == ["NF EN 14351-1", "Très Basse Emissivité"]
    first_box = lines[0][1]
    assert first_box is not None and first_box.y0 == 42.0 and first_box.x1 == 115.0


@pytest.mark.parametrize(
    ("line", "toc"),
    [
        ("1 GENERALITES 3", True),
        ("2.1 OBJET DU MARCHE 4", True),
        ("Article 4 ........ 12", True),
        ("3.2 Vitrages", False),
        ("PORTES FENETRES TYPE 2", False),
        ("Uw ≤ 1,3 W/m².K", False),
    ],
)
def test_toc_lines(line: str, toc: bool) -> None:
    assert is_toc_line(line) is toc


def _line(text: str, y: float) -> tuple[str, BBox]:
    return text, BBox(x0=50, y0=y, x1=400, y1=y + 10)


def test_headers_footers_and_toc_are_removed() -> None:
    height = 842.0
    toc = [
        _line("SOMMAIRE", 120),
        _line("1 GENERALITES 3", 140),
        _line("2 DESCRIPTION DES OUVRAGES 4", 160),
        _line("3 MENUISERIES PVC 5", 180),
    ]
    pages = []
    for number in range(1, 5):
        body = toc if number == 1 else [_line(f"Texte courant de la page {number}.", 300)]
        lines = [
            _line("CABINET EXEMPLE ARCHITECTES - RESIDENCE TEST", 20),
            *body,
            _line(f"Mars 2025 V 1.0 - page {number}/4", 810),
        ]
        pages.append((lines, height))
    cleaned = strip_furniture(pages)
    assert cleaned[0] == []
    assert [t for t, _ in cleaned[2]] == ["Texte courant de la page 3."]


@pytest.mark.parametrize(
    ("line", "label"),
    [
        ("LOT UNIQUE - MENUISERIES EXTERIEURES", "Lot unique MENUISERIES EXTERIEURES"),
        ("5 étapes de traitement du bois sont nécessaires", None),
        ("1 GENERALITES ........ 3", None),
    ],
)
def test_heading_edge_cases(line: str, label: str | None) -> None:
    heading = detect_heading(line)
    assert (heading.label if heading else None) == label


def _extract(text: str) -> dict[SpecField, set[str]]:
    chunk = Chunk(id="c0000", index=0, text=text, section_path=["5 Menuiseries"])
    out: dict[SpecField, set[str]] = {}
    for req in extract_with_rules([chunk]):
        out.setdefault(req.field, set()).add(req.value)
    return out


def test_non_standard_wording_is_extracted() -> None:
    found = _extract(
        "- Etanchéité à l'air : classe A 3\n- Etanchéité à l'eau : classe E 7B\n"
        "- Etanchéité au vent : classe V A3\n"
        "Fenêtre de toit basculante en bois. Classement Air Eau Vent : A*3 E*9 V*A3.\n"
        "Double vitrage type 4.16.4 clair, Très Basse Emissivité (intercalaires noirs).\n"
        "Vitrage feuilleté 33.1-15-4 en allège.\n"
        "Profilés PVC de 70 mm, cinq chambres, renforts acier.\n"
        "Quincaillerie : système Winkhaus ou équivalent.\n"
        "Entrée d'air en traverse haute, module Aldès autoréglable.\n"
        "Persiennes PVC à refoulement latéral.\n"
        "Menuiseries PVC blanc teinté dans la masse.\n"
        "- Coloris blanc\n- Verrouillage automatique\n"
        "Store intérieur occultant, manoeuvre par manivelle. Posées en applique.\n"
        "Isolement acoustique : classement de façade 30 dB(A).\n"
    )
    assert {"A*3 E*7B V*A3", "A*3 E*9 V*A3"} <= found[SpecField.AEV]
    assert any("basculant" in v.lower() for v in found[SpecField.OPENING_TYPE])
    assert {"4.16.4", "33.1-15-4"} <= found[SpecField.GLAZING_COMPOSITION]
    assert any("missivit" in v for v in found[SpecField.GLAZING_TYPE])
    assert any("intercalaires noirs" in v for v in found[SpecField.SPACER])
    assert any("chambres" in v for v in found[SpecField.PROFILE_SYSTEM])
    assert any("Winkhaus" in v for v in found[SpecField.HARDWARE])
    assert any("autoréglable" in v for v in found[SpecField.AIR_INLETS])
    assert any("Persiennes" in v for v in found[SpecField.SHUTTERS])
    assert any("blanc" in v.lower() for v in found[SpecField.COLOR])
    assert not any("Verrouillage" in v for v in found[SpecField.COLOR])
    assert any("teinté dans la masse" in v for v in found[SpecField.FINISH])
    assert any("Store intérieur" in v for v in found[SpecField.SHUTTERS])
    assert any("applique" in v for v in found[SpecField.INSTALLATION])
    assert "30 dB" in found[SpecField.ACOUSTIC]


def test_standard_titles_are_not_requirements() -> None:
    found = _extract(
        "NF EN 13115 : fenêtres - classification des propriétés mécaniques - effort de manœuvre."
    )
    assert SpecField.ACCESSIBILITY not in found
    assert "NF EN 13115" in found[SpecField.STANDARDS]


def test_one_descriptive_value_per_sentence() -> None:
    found = _extract("Persiennes PVC à refoulement latéral, lames persienne fixées par 4 vis.")
    assert len(found[SpecField.SHUTTERS]) == 1


def test_existing_building_sections_are_skipped() -> None:
    existing = Chunk(
        id="c0001",
        index=1,
        text="Les logements sont équipés de persiennes et d'une VMC autoréglable.",
        section_path=["3 Description des installations existantes"],
    )
    works = Chunk(
        id="c0002",
        index=2,
        text="Dépose totale des persiennes existantes.",
        section_path=["4 Dépose des ouvrages existants"],
    )
    reqs = extract_with_rules([existing, works])
    assert {r.citation.chunk_id for r in reqs if r.citation} == {"c0002"}


def test_standards_cited_in_an_existing_building_chapter_still_bind() -> None:
    chunk = Chunk(
        id="c0001",
        index=1,
        text="Fenêtres bois simple vitrage. Les travaux respecteront le NF DTU 36.5.",
        section_path=["2 État des lieux", "LOCALISATION"],
    )
    reqs = extract_with_rules([chunk])
    assert [(r.field, r.value) for r in reqs] == [(SpecField.STANDARDS, "NF DTU 36.5")]


def test_quantities_are_not_headings() -> None:
    assert detect_heading("3 PC 16 A avec terre, fermées par clapet étanche") is None
    assert detect_heading("5.2 Fenêtres de toit") is not None


def test_citation_page_follows_the_match_across_a_page_break() -> None:
    chunk = Chunk(
        id="c0003",
        index=3,
        text="Fenêtre de toit en bois.\nClassement Air Eau Vent : A*3 E*9 V*A3.",
        page_start=17,
        page_end=18,
        page_offsets=[(0, 17), (25, 18)],
        section_path=["Lot unique", "5 DESCRIPTION DES TRAVAUX", "5.2 Fenêtres de toit"],
        lot="Lot unique",
    )
    (aev,) = [r for r in extract_with_rules([chunk]) if r.field == SpecField.AEV]
    assert aev.citation is not None and aev.citation.page == 18
    assert aev.scope == "5.2 Fenêtres de toit"


def test_generic_headings_do_not_set_the_scope() -> None:
    chunk = Chunk(
        id="c0",
        index=0,
        text="x",
        section_path=["Lot 1", "6.3 OCCULTATION", "FABRICATION", "MIROITERIE"],
        lot="Lot 1",
    )
    assert chunk.scope == "6.3 OCCULTATION"


def test_abbreviations_do_not_end_the_quote() -> None:
    found = _extract("Les ouvrages respecteront le D.T.U. N° 36.1/39.1 en vigueur.")
    assert any("36.1" in v for v in found[SpecField.STANDARDS])


def test_xlsx_export_drops_illegal_characters() -> None:
    from zelles.domain.spec import Citation, Requirement, RequirementSource, SpecSheet
    from zelles.exports import to_xlsx

    req = Requirement(
        field=SpecField.HARDWARE,
        value="targettes-arrêts",
        citation=Citation(chunk_id="c0", quote="grâce aux targettes￾arrêts", page=15),
        source=RequirementSource.RULES,
    )
    sheet = SpecSheet(document_id="0" * 16, filename="x.pdf", model="rules", requirements=[req])
    assert to_xlsx(sheet)[:2] == b"PK"


def test_handle_height_is_an_accessibility_requirement() -> None:
    found = _extract("Les poignées seront placées à une hauteur maximale de 1,30 m du sol.")
    assert any("1,30 m" in v for v in found[SpecField.ACCESSIBILITY])


def test_air_inlet_attenuation_is_not_facade_acoustics() -> None:
    found = _extract("Entrée d'air hygro-régulée, affaiblissement acoustique 37 dB.")
    assert SpecField.ACOUSTIC not in found
    assert any("37 dB" in v for v in found[SpecField.AIR_INLETS])


def test_a_deep_item_heading_that_runs_on_into_its_size() -> None:
    heading = detect_heading("3.4.2.1. Châssis repère A de 1800 x 1350 mm environ, comprenant")
    assert heading is not None and heading.label == "3.4.2.1 Châssis repère A"
    assert heading.rest.startswith("de 1800 x 1350 mm")
    # a shallow numbered line with a quantity is still a list item
    assert detect_heading("3 PC 16 A avec terre, fermées par clapet étanche") is None


def test_capital_labels_inside_an_article_are_not_headings() -> None:
    assert detect_heading("LOCALISATION") is None
    assert detect_heading("NOTA :") is None
    assert detect_heading("MENUISERIES EXTERIEURES") is not None


def test_an_article_number_printed_apart_from_its_title() -> None:
    blocks = _blocks_from_lines(
        [
            _line("Localisation : préau.", 600),
            _line("Porte vitrée à deux vantaux - Finition laquée", 614),
            _line("gris clair", 625),
            _line("02.3.4", 614),
            _line("Fourniture et pose de la porte.", 642),
        ],
        6,
    )
    kinds = [(b.kind.value, b.text) for b in blocks]
    assert (
        "heading",
        "02.3.4 Porte vitrée à deux vantaux - Finition laquée gris clair",
    ) in kinds, kinds
    assert kinds[0] == ("paragraph", "Localisation : préau.")
    # the number may also come first on the row
    first = _blocks_from_lines([_line("02.3.5", 300), _line("Bloc-porte plein", 300)], 1)
    assert [(b.kind.value, b.text) for b in first] == [("heading", "02.3.5 Bloc-porte plein")]


def test_a_title_printed_before_its_article_number_is_a_heading() -> None:
    lines = [
        _line("Menuiseries extérieures 8.3", 280),
        _line("Portes d'entrée (bâtiment B) 8.3.1", 311),
        _line("8.3.1 1 Bloc-porte vitré à 2 vantaux - 155 x 210 cm (4 u)", 358),
        _line("Porte en aluminium à rupture de pont thermique.", 372),
        _line("Contact du maître d'œuvre 04.26.73.40.00", 400),
        _line("Largeur de passage 1.50", 420),
    ]
    # "8.3" opens a contents line elsewhere in the document
    kinds = [(b.kind.value, b.text) for b in _blocks_from_lines(lines, 35, {"8.3", "8.3.1"})]
    assert kinds[:2] == [
        ("heading", "8.3 Menuiseries extérieures"),
        ("heading", "8.3.1 Portes d'entrée (bâtiment B)"),
    ], kinds
    # a number that opens no line of the document is a phone number or a measure
    assert not any(kind == "heading" and "04" in text for kind, text in kinds), kinds
    assert not any(kind == "heading" and "1.50" in text for kind, text in kinds), kinds
    # without the contents line, only the article its entries open is a heading
    alone = [b.text for b in _blocks_from_lines(lines, 35) if b.kind.value == "heading"]
    assert alone[0] == "8.3.1 Portes d'entrée (bâtiment B)", alone


def test_an_article_s_ranked_entries_are_headings_under_it() -> None:
    lines = [
        _line("Fenêtres du bâtiment A 6.2.1", 100),
        _line("6.2.1 1 Fenêtre oscillo-battante - 120 x 135 cm", 130),
        _line("Profilés en aluminium à rupture de pont thermique.", 142),
        _line("6.2.1 2 Porte-fenêtre 2 vantaux - 140 x 215 cm (32 dB)", 170),
        # a title that wraps, its number and rank level with its first line
        _line("Châssis fixe de grande largeur avec imposte - 300 x", 200),
        _line("250 cm", 212),
        _line("6.2.1 3", 200),
        _line("Vitrage feuilleté côté intérieur.", 226),
        # a count before a title ranks nothing: its ranks do not run from 1
        _line("6.3 Portes du hall", 260),
        _line("6.3 2 Portes vitrées à ouverture automatique", 280),
    ]
    headings = [b.text for b in _blocks_from_lines(lines, 12) if b.kind.value == "heading"]
    assert headings == [
        "6.2.1 Fenêtres du bâtiment A",
        "6.2.1.1 Fenêtre oscillo-battante - 120 x 135 cm",
        "6.2.1.2 Porte-fenêtre 2 vantaux - 140 x 215 cm (32 dB)",
        "6.2.1.3 Châssis fixe de grande largeur avec imposte - 300 x 250 cm",
        "6.3 Portes du hall",
    ], headings


def test_a_ranked_entry_gives_a_size_wherever_its_title_wraps() -> None:
    lines = [
        _line("Portes du bâtiment B 6.4.1", 100),
        # the number and rank first, the size on the title's next line
        _line("6.4.1 1 Bloc-porte vitré à 2 vantaux égaux - 160 x", 130),
        _line("220 cm", 142),
        _line("Serrure trois points.", 160),
        # the title's last line opens with a dash; its number and rank come after it
        _line("Ensemble menuisé porte et châssis fixe latéral", 190),
        _line("- 280 x 230 cm", 202),
        _line("6.4.1 2", 190),
        _line("Ferme-porte à bras compas.", 220),
        # a line with no size is a part of the article: a sheet's gauge is no size
        _line("6.4.1 3 Bavette en aluminium plié 20/10", 250),
        # an article may price one entry alone
        _line("6.5 Portes de service", 280),
        _line("6.5 1 Porte pleine à âme pleine - 93 x 215 cm", 300),
    ]
    headings = [b.text for b in _blocks_from_lines(lines, 14) if b.kind.value == "heading"]
    assert headings == [
        "6.4.1 Portes du bâtiment B",
        "6.4.1.1 Bloc-porte vitré à 2 vantaux égaux - 160 x 220 cm",
        "6.4.1.2 Ensemble menuisé porte et châssis fixe latéral - 280 x 230 cm",
        "6.5 Portes de service",
        "6.5.1 Porte pleine à âme pleine - 93 x 215 cm",
    ], headings


def test_a_title_cut_over_lines_is_joined() -> None:
    blocks = _blocks_from_lines(
        [
            _line("10 INSTALLATION DE", 100),
            _line("PERSIENNES EN ACIER SUR", 112),
            _line("FENETRES DE L'ETAGE", 124),
            _line("Les persiennes sont en acier.", 140),
        ],
        3,
    )
    assert [(b.kind.value, b.text) for b in blocks] == [
        ("heading", "10 INSTALLATION DE PERSIENNES EN ACIER SUR FENETRES DE L'ETAGE"),
        ("paragraph", "Les persiennes sont en acier."),
    ]
    apart = _blocks_from_lines([_line("3 POSE DE", 100), _line("MENUISERIES", 300)], 3)
    assert [b.text for b in apart] == ["3 POSE DE", "MENUISERIES"]
    numbered = _blocks_from_lines([_line("3 POSE DE", 100), _line("4 MENUISERIES", 112)], 3)
    assert [b.text for b in numbered] == ["3 POSE DE", "4 MENUISERIES"]


def test_a_sentence_cut_in_capitals_is_no_title() -> None:
    blocks = _blocks_from_lines(
        [
            _line("Ensemble fixe vitré de forme trapézoïdale POUR", 100),
            _line("MEMOIRE A CHIFFRER EN OPTION", 112),
            _line("Porte vitrée à deux vantaux A CHIFFRER POUR MEMOIRE A", 124),
            _line("PRIX SEPARE", 136),
            _line("MENUISERIES INTERIEURES", 160),
        ],
        4,
    )
    assert [(b.kind.value, b.text) for b in blocks] == [
        (
            "paragraph",
            "Ensemble fixe vitré de forme trapézoïdale POUR MEMOIRE A CHIFFRER EN OPTION Porte"
            " vitrée à deux vantaux A CHIFFRER POUR MEMOIRE A PRIX SEPARE",
        ),
        ("heading", "MENUISERIES INTERIEURES"),
    ]


def test_articles_numbered_with_hyphens_after_the_lot_are_headings() -> None:
    blocks = _blocks_from_lines(
        [
            _line("LOT 2 - MENUISERIES BOIS", 60),
            _line("CHAPITRE A : FENETRES", 80),
            _line("2-01 Fenêtre fixe cintrée", 100),
            _line("Fenêtre fixe en chêne.", 112),
            _line("2-02 Porte-fenêtre à deux vantaux", 130),
            _line("Porte-fenêtre en chêne.", 142),
            _line("4-01 Escalier en colimaçon", 154),  # another lot's number
            _line("2-03 Ensemble", 166),  # one word: a list line
            _line("CHAPITRE C : VARIANTES", 190),
            _line("2-08 VARIANTE A : OUVERTURE DES COMBLES", 210),
            _line("2-08-1 Châssis de toit basculant", 230),
            _line("Châssis de toit en pin.", 242),
        ],
        3,
    )
    doc = ParsedDocument(filename="cctp.pdf", media_type="application/pdf", blocks=blocks)
    assert [(c.section_path[1:], c.text.splitlines()[-1]) for c in chunk_document(doc)] == [
        (["CHAPITRE A : FENETRES", "2-01 Fenêtre fixe cintrée"], "Fenêtre fixe en chêne."),
        (["CHAPITRE A : FENETRES", "2-02 Porte-fenêtre à deux vantaux"], "2-03 Ensemble"),
        (
            [
                "CHAPITRE C : VARIANTES",
                "2-08 VARIANTE A : OUVERTURE DES COMBLES",
                "2-08-1 Châssis de toit basculant",
            ],
            "Châssis de toit en pin.",
        ),
    ]
    assert detect_heading("12-05-2024 Révision des plans") is None
    assert detect_heading("1-12 Rue des Lilas") is None


def test_a_title_stopping_inside_a_bracket_runs_on_to_the_next_line() -> None:
    first = (
        "4.5.1 REMPLACEMENT DES BLOCS-FENETRES DU BATIMENT SUD ET DU PREAU (CLASSEMENT AEV"
        " A*4 ; E*7B ;"
    )
    assert len(first.split(" ", 1)[1]) > 80
    blocks = _blocks_from_lines(
        [_line(first, 100), _line("V*C3) ET REPOSE", 112), _line("Les châssis sont déposés.", 130)],
        22,
    )
    assert [(b.kind.value, b.text) for b in blocks] == [
        ("heading", f"{first} V*C3) ET REPOSE"),
        ("paragraph", "Les châssis sont déposés."),
    ]
    # a long numbered line that ends its sentence is no title
    said = (
        "4.5.2 Les blocs-fenêtres déposés seront évacués par l'entreprise avec les gravats du"
        " chantier;"
    )
    assert detect_heading(said) is None


def test_run_on_text_stays_with_its_heading() -> None:
    blocks = _blocks_from_lines(
        [_line("6.1.3.2. Porte de service à un vantail de (900+300) x 2100 m environ", 100)], 17
    )
    assert [(b.kind.value, b.text) for b in blocks] == [
        ("heading", "6.1.3.2 Porte de service à un vantail"),
        ("paragraph", "de (900+300) x 2100 m environ"),
    ]


def test_a_long_run_on_item_line_is_still_a_heading() -> None:
    line = (
        "3.4.2.2. Châssis repère B de 2400 x 1600 mm environ, comprenant une partie fixe "
        "en allège et deux ouvrants à la française en partie haute, avec traverse "
        "intermédiaire et vitrage isolant"
    )
    assert len(line) > 160
    heading = detect_heading(line)
    assert heading is not None and heading.label == "3.4.2.2 Châssis repère B"


def test_a_list_line_in_capitals_is_not_a_heading() -> None:
    assert detect_heading('- "SALLE DES FETES"') is None
    assert detect_heading("- ACCUEIL DU PUBLIC") is None


def test_an_unnumbered_title_closes_with_its_numbered_article() -> None:
    from zelles.domain.documents import Block, BlockKind, ParsedDocument
    from zelles.ingest.chunking import chunk_document

    def h(text: str, level: int) -> Block:
        return Block(kind=BlockKind.HEADING, text=text, heading_level=level)

    def para(text: str) -> Block:
        return Block(text=text)

    doc = ParsedDocument(
        filename="cctp.pdf",
        media_type="application/pdf",
        blocks=[
            h("5.1.2 Protections solaires", 3),
            h("BRISE SOLEIL ORIENTABLE", 1),
            para("Lames de 80 mm."),
            h("5.1.2.1 Ensemble BSO", 4),
            para("Manœuvre électrique."),
            h("5.2 Serrurerie", 2),
            para("Portes en acier."),
        ],
    )
    paths = [c.section_path for c in chunk_document(doc)]
    assert paths == [
        ["5.1.2 Protections solaires", "BRISE SOLEIL ORIENTABLE"],
        ["5.1.2 Protections solaires", "BRISE SOLEIL ORIENTABLE", "5.1.2.1 Ensemble BSO"],
        ["5.2 Serrurerie"],
    ], paths


def _heading(text: str, level: int) -> Block:
    return Block(kind=BlockKind.HEADING, text=text, heading_level=level)


def _paragraph(text: str) -> Block:
    return Block(text=text)


def test_a_chapter_title_after_an_article_opens_a_chapter() -> None:
    doc = ParsedDocument(
        filename="cctp.pdf",
        media_type="application/pdf",
        blocks=[
            _heading("3.5 Brise-soleil", 2),
            _paragraph("Lames orientables."),
            _heading("CHAPITRE B : SERRURERIE", 1),
            _paragraph("Ouvrages en acier galvanisé."),
            _heading("3.6 Garde-corps", 2),
            _paragraph("Garde-corps à barreaux."),
        ],
    )
    assert [c.section_path for c in chunk_document(doc)] == [
        ["3.5 Brise-soleil"],
        ["CHAPITRE B : SERRURERIE"],
        ["CHAPITRE B : SERRURERIE", "3.6 Garde-corps"],
    ]


def test_a_title_the_next_heading_closes_keeps_its_text() -> None:
    doc = ParsedDocument(
        filename="cctp.pdf",
        media_type="application/pdf",
        blocks=[
            _heading("3 MENUISERIES", 1),
            _heading("3.1 Fenêtres", 2),
            _paragraph("Ouvrants à la française."),
            _heading("3.2 Sans objet", 2),
            _heading("3.3 Portes", 2),
            _paragraph("Portes vitrées."),
            _heading("3.4 Les volets existants sont déposés", 2),
        ],
    )
    chunks = [(c.section_path, c.text) for c in chunk_document(doc)]
    assert chunks == [
        (["3 MENUISERIES", "3.1 Fenêtres"], "3.1 Fenêtres\nOuvrants à la française."),
        (["3 MENUISERIES", "3.2 Sans objet"], "3.2 Sans objet"),
        (["3 MENUISERIES", "3.3 Portes"], "3.3 Portes\nPortes vitrées."),
        (
            ["3 MENUISERIES", "3.4 Les volets existants sont déposés"],
            "3.4 Les volets existants sont déposés",
        ),
    ], chunks


def test_contents_lines_and_lot_titles_get_no_chunk_of_their_own() -> None:
    doc = ParsedDocument(
        filename="cctp.pdf",
        media_type="application/pdf",
        blocks=[
            _heading("LOT 04 - PLATRERIE", 0),
            _heading("3.1 Fenêtres 4", 2),
            _heading("3.2 Portes 6", 2),
            _heading("LOT 05 - MENUISERIES", 0),
            _heading("3.1 Fenêtres", 2),
            _paragraph("Ouvrants à la française."),
            _heading("3.2 Portes", 2),
            _paragraph("Portes vitrées."),
        ],
    )
    assert [c.text for c in chunk_document(doc)] == [
        "3.1 Fenêtres\nOuvrants à la française.",
        "3.2 Portes\nPortes vitrées.",
    ]


def test_a_contents_line_that_wraps_is_a_contents_entry() -> None:
    doc = ParsedDocument(
        filename="cctp.pdf",
        media_type="application/pdf",
        blocks=[
            _heading("3.1.1 Fenêtre 1 vantail - 60 x 95 cm 4", 3),
            _heading("3.1.2 Porte vitrée 2 vantaux - 180 x 215 cm avec", 3),
            _paragraph("imposte vitrée 6"),
            _heading("3.1.3 Châssis fixe - 120 x 60 cm 7", 3),
            _heading("3.1.1 Fenêtre 1 vantail - 60 x 95 cm", 3),
            _paragraph("Ouvrant à la française."),
            _heading("3.1.2 Porte vitrée 2 vantaux - 180 x 215 cm avec imposte vitrée", 3),
            _paragraph("Porte en aluminium."),
            _heading("3.1.3 Châssis fixe - 120 x 60 cm", 3),
            _paragraph("Vitrage feuilleté."),
        ],
    )
    chunks = chunk_document(doc)
    contents = [chunks[i].heading for i in sorted(contents_entries(chunks))]
    assert contents == ["3.1.2 Porte vitrée 2 vantaux - 180 x 215 cm avec"], contents


@pytest.mark.parametrize(
    "line",
    [
        "A12 RDC NORD BUREAU MEXT FENETRE 2 VANTAUX BA - 1.20 1.35 CLAIR / CLAIR - - -",
        "RDC HAUT P07 MINT LOCAL 0.80 2.10 BM PPX2 BA",
        "FIXE - - - - BAVETTE EXT ALU",
    ],
)
def test_schedule_rows_are_not_headings(line: str) -> None:
    assert detect_heading(line) is None


def test_titles_with_dashes_and_styled_headings_stay_headings() -> None:
    assert detect_heading("MENUISERIES EXTERIEURES - ALUMINIUM - GENERALITES") is not None
    assert detect_heading("3.2 Fenêtres - généralités") is not None
    assert detect_heading("REPERE - - A", style_level=2) is not None


def test_the_rows_of_a_schedule_stay_in_the_text() -> None:
    text = "\n".join(
        [
            "LOT 05 - MENUISERIES EXTERIEURES",
            "",
            "4 TABLEAU DES MENUISERIES",
            "A01 RDC NORD BUREAU MEXT FENETRE 2 VANTAUX BA - 1.20 1.35 CLAIR / CLAIR - - -",
            "A02 RDC SUD SALLE MEXT PORTE VITREE 1 VANTAIL BA IS 0.90 2.10 FEUILLETE - - -",
            "B01 RDC SUD LOCAL MET PORTE PLEINE 1 VANTAIL BA - 0.90 2.10 - EI30 - -",
        ]
    )
    chunks = chunk_document(parse_document(text.encode(), "cctp.txt")[0])
    assert [c.section_path for c in chunks] == [
        ["Lot 05 - MENUISERIES EXTERIEURES", "4 TABLEAU DES MENUISERIES"]
    ]
    assert all(mark in chunks[0].text for mark in ("A01", "A02", "B01"))


@pytest.mark.parametrize(
    "line",
    [
        "12 Rue des Lilas - 12345 BOURGVILLE - contact",
        "3 Avenue des Tilleuls",
        "54321 VALMONT",
        "12345 LE VALBOURG",
        "54321 ST ALBANEUF SUR ORNE",
        "2 MARS 2025 Mise à jour suite avis",
        "98 765 SAINT EXEMPLE SUR LOIRE",
        "10000001-A1-01-XX-PLN_V1 BAT A 01/01/2026",
        "800x1200 // TEINTE",
    ],
)
def test_title_block_lines_are_not_headings(line: str) -> None:
    assert detect_heading(line) is None


def test_headings_with_standards_or_sizes_are_kept() -> None:
    assert detect_heading("3.2 Fenêtres conformes à la NF EN 14351") is not None
    assert detect_heading("CHAPITRE 2 - CLAUSES COMMUNES") is not None
