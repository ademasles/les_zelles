"""Joinery items: the spec sheet grouped by the item each value applies to."""

from __future__ import annotations

import pytest

from zeal.domain.documents import Block, BlockKind, Chunk, ParsedDocument, is_price_head
from zeal.domain.items import ItemKind, JoineryItem, build_items, code_of, kind_of
from zeal.domain.spec import SpecField, SpecSheet
from zeal.extraction.rules import extract_with_rules
from zeal.ingest.chunking import chunk_document
from zeal.ingest.parsers import parse_document

F = SpecField


@pytest.mark.parametrize(
    ("heading", "kind"),
    [
        ("3.2.1 Fenêtres PVC des logements", ItemKind.WINDOW),
        ("02.05.01 CHÂSSIS OSCILLO-BATTANT DU PRÉAU", ItemKind.WINDOW),
        ("Porte-fenêtre à 2 vantaux", ItemKind.WINDOW),
        ("3.1.4 M7 - dim. 120x215", ItemKind.WINDOW),
        ("02.01.02 PORTE D'ENTRÉE VITRÉE DU HALL", ItemKind.DOOR),
        ("6.2.1 Bloc-porte plein du local technique", ItemKind.DOOR),
        ("3.3 Façade vitrée du foyer et baies d'accès", ItemKind.FACADE),
        ("02.08 VOLETS ROULANTS DES CHAMBRES", ItemKind.SHUTTER),
        ("4.4 Stores à projection des bureaux", ItemKind.SHUTTER),
        ("2.1 Généralités", None),
        ("Prescriptions communes aux menuiseries", None),
        ("2.9 Spécifications de quincaillerie", None),
        ("6.3 Baies d'accès du garage", ItemKind.DOOR),
        ("3.6 Tablettes intérieures", None),
        ("1.4 CARACTÉRISTIQUES DES PROFILÉS", None),
        ("3.2 Ensemble de menuiserie du préau", ItemKind.WINDOW),
        ("8.2 Ensemble de boîtes aux lettres", None),
        ("8.1 Signalétique du bâtiment", None),
        ("1.4.1 MENUISERIES BOIS", None),
        ("3.7 Calfeutrements des fenêtres et portes", None),
        ("4.3 Fenêtres de toit avec store intérieur", ItemKind.WINDOW),
        ("4.4 Châssis fixes équipés de brise-soleil", ItemKind.WINDOW),
        ("5.2 Store avec coffre", ItemKind.SHUTTER),
        ("5.3 Volets roulants avec moteur radio", ItemKind.SHUTTER),
        ("7.4.2 Ensemble menuisé avec bloc-porte", ItemKind.DOOR),
        # a roller shutter by its initials, unless the heading names the window
        ("6.4.1 VR à manœuvre par sangle", ItemKind.SHUTTER),
        ("6.4.2 Fenêtre 2 vantaux + VR", ItemKind.WINDOW),
        ("6.5 Travaux VRD", None),
        # what a shutter is for is not its kind
        ("6.4.3 VR à treuil pour baie de 120 x 135 cm", ItemKind.SHUTTER),
        ("6.4.4 Volet roulant pour porte-fenêtre", ItemKind.SHUTTER),
        ("6.4.5 Fenêtre pour local technique", ItemKind.WINDOW),
        # a post between frames is a part of them
        ("6.6.2 Poteau intermédiaire des ensembles vitrés", None),
    ],
)
def test_kind_of_a_heading(heading: str, kind: ItemKind | None) -> None:
    assert kind_of(heading) is kind


def test_code_of_a_heading() -> None:
    assert code_of("3.1.4 M7 - dim. 120x215") == "M7"
    assert code_of("Porte PE 3 du hall") == "PE3"
    assert code_of("3.2 Fenêtres PVC") is None
    assert code_of("5.3 Store intérieur SR04ab de l'accueil") == "SR04ab"


def _read(text: str) -> tuple[SpecSheet, list[Chunk]]:
    document, _ = parse_document(text.encode(), "cctp.md")
    chunks = chunk_document(document)
    reqs = extract_with_rules(chunks)
    sheet = SpecSheet(document_id="d", filename="cctp.md", model="rules", requirements=reqs)
    return sheet, chunks


def test_a_sized_entry_takes_the_kind_its_article_names() -> None:
    def heading(text: str, level: int) -> Block:
        return Block(kind=BlockKind.HEADING, text=text, heading_level=level)

    document = ParsedDocument(
        filename="cctp.pdf",
        media_type="application/pdf",
        blocks=[
            heading("8 Menuiseries extérieures", 1),
            heading("8.2 Brise-soleil fixe", 2),
            Block(text="Brise-soleil en aluminium laqué."),
            heading("8.2.1 Lames horizontales - 300 x 40 cm", 3),
            Block(text="Lames en aluminium extrudé."),
            # a part of the article stays none
            heading("8.2.2 Habillage de rive - 300 x 20 cm", 3),
            Block(text="Tôle pliée."),
        ],
    )
    chunks = chunk_document(document)
    sheet = SpecSheet(
        document_id="d", filename="cctp.pdf", model="rules", requirements=extract_with_rules(chunks)
    )
    items = [(i.name, i.kind) for i in build_items(sheet, chunks).items]
    assert items == [("8.2.1 Lames horizontales - 300 x 40 cm", ItemKind.SHUTTER)], items


def test_a_title_with_no_text_names_an_item_only_with_a_mark_or_a_size() -> None:
    sheet, chunks = _read(
        "# LOT 05 - MENUISERIES EXTÉRIEURES\n\n"
        "## 1 Les fenêtres existantes sont déposées\n\n"
        "## 2 Fenêtres PVC des logements\n\nOuvrants à la française, profilés PVC blanc.\n\n"
        "### 2.1 Sans objet\n\n"
        "## 3 Fenêtre F1 de la cuisine\n\n"
        "## 4 Châssis fixe 1200x1350\n"
    )
    assert "1 Les fenêtres existantes sont déposées" in [c.text for c in chunks]
    assert [item.name for item in build_items(sheet, chunks).items] == [
        "2 Fenêtres PVC des logements",  # "2.1 Sans objet" does not make it a parent
        "3 Fenêtre F1 de la cuisine",
        "4 Châssis fixe 1200x1350",
    ]


def test_an_item_whose_heading_gives_only_a_mark_is_what_its_text_says() -> None:
    sheet, chunks = _read(
        "# 4 Menuiseries extérieures\n\n"
        "## 4.2 Fenêtres\n\n"
        "### 4.2.1 ME01\n\nFenêtre deux vantaux oscillo-battante, 1200 x 1350.\n\n"
        "### 4.2.2 ME02\n\nPorte de service vitrée, serrure 3 points, 900 x 2150.\n\n"
        "### 4.2.3 ME03\n\nFourniture et pose d'un bloc-porte plein du local vélos.\n\n"
        "### 4.2.4 ME04\n\nLocalisation : séjour. Ensemble fixe vitré avec porte.\n\n"
        "## 4.3 Porte d'entrée ME05\n\nFenêtre d'imposte au-dessus, vitrage feuilleté.\n"
    )
    kinds = {item.name: item.kind for item in build_items(sheet, chunks).items}
    assert kinds == {
        "4.2.1 ME01": ItemKind.WINDOW,
        "4.2.2 ME02": ItemKind.DOOR,
        "4.2.3 ME03": ItemKind.DOOR,
        "4.2.4 ME04": ItemKind.WINDOW,  # its text opens on where it is: the mark's default
        "4.3 Porte d'entrée ME05": ItemKind.DOOR,  # its heading names it
    }


def test_a_cover_line_read_as_a_title_names_no_item() -> None:
    articles = (
        "## 3 Description des ouvrages\n\n"
        "### 3.1 Fenêtres des chambres\n\nFenêtres en bois oscillo-battantes.\n\n"
        "### 3.2 Volets roulants\n\nVolets roulants en aluminium.\n"
    )
    cover = "# LOT 03 - MENUISERIES EXTÉRIEURES BOIS\n\n## VOLETS ET OCCULTATIONS\n\n"
    names = [item.name for item in build_items(*_read(f"{cover}Indice B\n\n{articles}")).items]
    assert names == ["3.1 Fenêtres des chambres", "3.2 Volets roulants"]
    # a title before the articles that describes something is an article with no number
    described = f"{cover}Volets roulants à lames en aluminium et coffre intérieur isolé.\n\n"
    names = [item.name for item in build_items(*_read(f"{described}{articles}")).items]
    assert names[0] == "VOLETS ET OCCULTATIONS"
    # with no numbered article, no title is a cover line
    unnumbered = f"{cover}Indice B\n\n## FENÊTRES DES CHAMBRES\n\nFenêtres en bois.\n"
    names = [item.name for item in build_items(*_read(unnumbered)).items]
    assert names == ["VOLETS ET OCCULTATIONS", "FENÊTRES DES CHAMBRES"]


def _sheet(text: str) -> SpecSheet:
    return _read(text)[0]


CCTP = (
    "# 2 Menuiseries extérieures\n\n"
    "## 2.1 Généralités\n\n"
    "Toutes les menuiseries auront un coefficient Uw ≤ 1,4 W/m².K.\n\n"
    "Le vitrage sera un double vitrage 4/16/4 à remplissage argon.\n\n"
    "## 2.2 Fenêtres PVC M1\n\n"
    "Fenêtres en PVC blanc, ouvrant à la française, Uw ≤ 1,3 W/m².K.\n\n"
    "## 2.3 Porte d'entrée P1\n\n"
    "Porte en aluminium avec serrure 3 points.\n\n"
    "## 2.4 Volets roulants\n\n"
    "Volets roulants en aluminium à manœuvre électrique.\n"
)


def test_values_of_rules_to_check_are_held_apart_and_offered_where_they_bind() -> None:
    sheet = _sheet(CCTP)
    own_uw = next(r for r in sheet.requirements if r.field == F.UW and r.numeric_value == 1.3)
    glazing = next(r for r in sheet.requirements if r.field == F.GLAZING_COMPOSITION)
    assert glazing.rule
    reqs = [
        r.model_copy(update={"rule": "uw.weak"}) if r is own_uw else r for r in sheet.requirements
    ]
    weak = {"uw.weak", glazing.rule, "hardware.2"}
    book = build_items(sheet.model_copy(update={"requirements": reqs}), check=weak)
    window, door, shutter = book.items
    # the window's own Uw is held: the general clause fills its cell instead
    assert [(v.requirement.numeric_value, v.inherited) for v in window.held[F.UW]] == [(1.3, False)]
    assert [(v.requirement.numeric_value, v.inherited) for v in window.values[F.UW]] == [
        (1.4, True)
    ]
    # a held general clause fills no cell: the book offers it once, and each item it binds
    assert book.held[F.GLAZING_COMPOSITION] and F.GLAZING_COMPOSITION not in book.general
    assert all(F.GLAZING_COMPOSITION not in item.values for item in book.items)
    assert [v.inherited for v in door.held[F.GLAZING_COMPOSITION]] == [True]
    assert F.GLAZING_COMPOSITION not in shutter.held  # a shutter takes no glazing clause
    # the door's own lock is held on the door
    assert [v.requirement.value for v in door.held[F.HARDWARE]] == ["serrure 3 points"]
    assert F.HARDWARE not in door.values


def test_values_are_grouped_by_item_in_reading_order() -> None:
    book = build_items(_sheet(CCTP))
    assert [(i.codes[0] if i.codes else None, i.kind) for i in book.items] == [
        ("M1", ItemKind.WINDOW),
        ("P1", ItemKind.DOOR),
        (None, ItemKind.SHUTTER),
    ]
    window = book.items[0]
    assert [r.numeric_value for r in window.own(F.UW)] == [1.3]
    assert window.own(F.FRAME_MATERIAL)
    assert F.UW in book.general


def test_items_inherit_general_clauses_they_do_not_state() -> None:
    book = build_items(_sheet(CCTP))
    window, door, shutter = book.items
    # the window states its own Uw: the general 1.4 does not override it
    assert all(not v.inherited for v in window.values[F.UW])
    # the door states none: it inherits the general Uw, marked as such
    assert door.values[F.UW] and all(v.inherited for v in door.values[F.UW])
    assert any(v.inherited for v in door.values.get(F.GLAZING_COMPOSITION, []))
    # a shutter has no glazing or Uw of its own
    assert F.UW not in shutter.values and F.GLAZING_COMPOSITION not in shutter.values
    assert shutter.own(F.SHUTTERS)
    # standards bind the whole tender, not each item
    assert all(F.STANDARDS not in i.values or i.own(F.STANDARDS) for i in book.items)


def test_values_follow_the_catalogue_order_within_an_item() -> None:
    book = build_items(_sheet(CCTP))
    order = list(book.items[0].values)
    assert order == sorted(order, key=list(F).index)


TWO_CHAPTERS = (
    "# 4 Menuiseries extérieures\n\n"
    "## 4.0 Généralités\n\n"
    "### 4.0.1 Caractéristiques des matériaux\n\n"
    "#### 4.0.1.1 Menuiseries aluminium\n\n"
    "Profilés en aluminium thermolaqué à rupture de pont thermique.\n\n"
    "#### 4.0.1.2 Menuiseries bois\n\n"
    "Bois de classe d'emploi 3, finition lasurée.\n\n"
    "## 4.1 Portes\n\n"
    "### 4.1.1 Type 1\n\n"
    "#### 4.1.1.1 Porte vitrée\n\n"
    "ME01 - Porte en aluminium avec serrure 3 points.\n\n"
    "### 4.1.2 Type 2\n\n"
    "#### 4.1.2.1 Porte vitrée\n\n"
    "Porte en aluminium avec serrure à larder.\n\n"
    "## 4.2 Tablettes d'appuis\n\n"
    "Tablettes en aluminium laqué RAL 7016.\n\n"
    "# 5 Menuiseries intérieures\n\n"
    "## 5.0 Généralités\n\n"
    "Les blocs-portes seront à âme pleine.\n\n"
    "Les huisseries seront en bois avec affaiblissement acoustique Rw ≥ 35 dB.\n\n"
    "## 5.1 Bloc-porte des bureaux\n\n"
    "Bloc-porte en bois, serrure à condamnation.\n"
)


def test_items_with_their_outline_marks_and_chapter_clauses() -> None:
    sheet, chunks = _read(TWO_CHAPTERS)
    book = build_items(sheet, chunks)
    names = [(i.group, i.name) for i in book.items]
    assert names == [
        ("4.1.1 Type 1", "4.1.1.1 Porte vitrée"),
        ("4.1.2 Type 2", "4.1.2.1 Porte vitrée"),
        ("5 Menuiseries intérieures", "5.1 Bloc-porte des bureaux"),
    ], names
    first, _, office = book.items
    assert first.codes == ["ME01"]
    # the material clauses are general, and an aluminium door takes only the aluminium ones
    assert F.FINISH not in first.values or all(
        "lasur" not in v.requirement.value for v in first.values[F.FINISH]
    )
    # a clause of the interior chapter does not bind an exterior door
    assert F.ACOUSTIC not in first.values
    assert office.values.get(F.ACOUSTIC) and all(v.inherited for v in office.values[F.ACOUSTIC])
    # accessories are kept apart and bind no item
    assert any("Tablettes" in name for name in book.accessories)


PARENT_AND_TRADES = (
    "# 5 Menuiseries extérieures\n\n"
    "## 5.1 Brise-soleil orientable\n\n"
    "Brise-soleil orientable à lames de 80 mm, manœuvre électrique.\n\n"
    "### 5.1.1 Brise-soleil des bureaux\n\n"
    "BSO avec coulisses en aluminium extrudé.\n\n"
    "## 5.2 Signalétique extérieure\n\n"
    "Lettres découpées en aluminium laqué RAL 7016.\n"
)


def test_a_parent_item_describes_its_children_and_other_trades_are_set_aside() -> None:
    sheet, chunks = _read(PARENT_AND_TRADES)
    book = build_items(sheet, chunks)
    assert [i.name for i in book.items] == ["5.1.1 Brise-soleil des bureaux"]
    shutters = book.items[0].values[F.SHUTTERS]
    assert any(not v.inherited for v in shutters)
    assert any(v.inherited and "80 mm" in v.requirement.value for v in shutters), shutters
    assert "5.2 Signalétique extérieure" in book.outside


def test_a_family_heading_is_the_item_when_nothing_is_more_precise() -> None:
    book = build_items(
        _sheet("# 3 Menuiseries PVC\n\nMenuiseries en PVC blanc, Uw ≤ 1,3 W/m².K.\n")
    )
    assert [i.name for i in book.items] == ["3 Menuiseries PVC"]


TYPES = (
    "# 5 Menuiseries extérieures\n\n"
    "## 5.1 Façade vitrée du foyer\n\n"
    "Menuiseries en aluminium à rupture de pont thermique, serrure 3 points.\n\n"
    "### 5.1.1 Châssis repère A\n\n"
    "ME11 - Châssis de 2100 x 1500 mm, localisation foyer.\n\n"
    "### 5.1.2 Châssis repère B\n\n"
    "ME12 - Châssis de 900 x 1500 mm avec imposte, voir aussi ME11.\n"
)


def test_every_item_heading_is_an_item_and_takes_its_parent_description() -> None:
    sheet, chunks = _read(TYPES)
    book = build_items(sheet, chunks)
    assert [(i.name, i.codes) for i in book.items] == [
        ("5.1.1 Châssis repère A", ["ME11"]),
        ("5.1.2 Châssis repère B", ["ME12"]),
    ]
    for item in book.items:
        assert item.values.get(F.FRAME_MATERIAL), item.name
        assert all(v.inherited for v in item.values[F.FRAME_MATERIAL])
    # the parent's values bind its children, not the whole tender
    assert F.FRAME_MATERIAL not in book.general


ANNEXES = (
    "# 5 Menuiseries\n\n"
    "## 5.0 Sommaire\n\n"
    "### 5.2.1 Porte de garage - Bat\n\n"
    "Page 6\n\n"
    "## 5.1 Menuiseries du foyer\n\n"
    "### 5.1.1 Fenêtre type 1\n\n"
    "Fenêtre en aluminium, Uw ≤ 1,4 W/m².K.\n\n"
    "### 5.1.4 Ouvrages annexes\n\n"
    "#### 5.1.4.1 Dispositif anti-pince-doigts\n\n"
    "Joint anti-pince-doigts sur toutes les portes, en PVC noir.\n\n"
    "## 5.2 Garage\n\n"
    "### 5.2.1 Porte de garage - Battante\n\n"
    "Porte en acier, serrure 3 points.\n"
)


def test_annex_clauses_bind_their_chapter_and_contents_lines_make_no_item() -> None:
    sheet, chunks = _read(ANNEXES)
    book = build_items(sheet, chunks)
    names = [i.name for i in book.items]
    assert names == ["5.1.1 Fenêtre type 1", "5.2.1 Porte de garage - Battante"], names
    _, door = book.items
    annex = {
        r.value for r in sheet.requirements if r.scope == "5.1.4.1 Dispositif anti-pince-doigts"
    }
    assert annex, "the annex states something"
    # the annex binds the items of 5.1, not the door of 5.2
    inherited = {v.requirement.value for vs in door.values.values() for v in vs if v.inherited}
    assert not annex & inherited


def test_a_contents_line_worded_unlike_its_article_makes_no_item() -> None:
    sheet, chunks = _read(
        "# Sommaire\n\n## 3.1 Fenêtres 4\n\n## 3.2 Volets roulants manuels 6\n\n"
        "Volets roulants à manivelle 6 3.2.1 Coffres 7\n\n## 3.3 Stores intérieurs 8\n\n"
        "# 3 Menuiseries extérieures\n\n## 3.1 Fenêtres\n\nFenêtres en bois.\n\n"
        "## 3.2 Volets roulants\n\nVolets roulants à lames en aluminium.\n"
    )
    names = [i.name for i in build_items(sheet, chunks).items]
    assert names == ["3.1 Fenêtres", "3.2 Volets roulants"], names


REVISIONS = (
    "# MODIFICATIONS\n\n"
    "Indice B : mise à jour des performances, Uw ≤ 1,7 W/m².K supprimé.\n\n"
    "## 4.0 Généralités\n\n"
    "Les menuiseries auront un Uw ≤ 1,4 W/m².K.\n\n"
    "## 4.1 Fenêtres PVC\n\n"
    "Fenêtres en PVC blanc.\n"
)


def test_a_revision_block_heading_does_not_take_the_lot_clauses_with_it() -> None:
    sheet, chunks = _read(REVISIONS)
    book = build_items(sheet, chunks)
    (window,) = book.items
    uw = [v.requirement.numeric_value for v in window.values.get(F.UW, [])]
    assert 1.4 in uw and 1.7 not in uw, uw
    assert "MODIFICATIONS" in book.outside


KINDS = (
    "# 3 Menuiseries aluminium\n\n"
    "## 3.1 Généralités\n\n"
    "Les fenêtres auront un coefficient Uw ≤ 1,4 W/m².K. Les portes auront un Ud ≤ 1,8 W/m².K.\n\n"
    "Quincaillerie : ferme-porte hydraulique à bras compas.\n\n"
    "Les fenêtres seront équipées de crémones à 2 points.\n\n"
    "Isolement acoustique Ra,tr ≥ 30 dB.\n\n"
    "Les volets roulants auront des lames en aluminium à manœuvre électrique.\n\n"
    "Teinte RAL 7016.\n\n"
    "## 3.2 Fenêtres F1\n\n"
    "Fenêtres oscillo-battantes en aluminium.\n\n"
    "## 3.3 Porte d'entrée P1\n\n"
    "Porte en aluminium vitrée.\n\n"
    "## 3.4 Volets roulants des chambres\n\n"
    "Coffre extérieur.\n"
)


def test_a_door_built_with_fixed_lights_takes_the_windows_uw_beside_the_doors_ud() -> None:
    items = _items(
        "# 3 Menuiseries aluminium\n\n"
        "## 3.1 Généralités\n\n"
        "Les fenêtres auront un coefficient Uw ≤ 1,4 W/m².K. Les portes auront un Ud ≤ 1,8"
        " W/m².K.\n\n"
        "## 3.2 Ensemble menuisé avec bloc-porte du hall\n\n"
        "Ensemble en aluminium : deux châssis fixes et une porte vitrée.\n\n"
        "## 3.3 Porte d'entrée P1\n\n"
        "Porte en aluminium vitrée.\n"
    )
    hall = items["3.2 Ensemble menuisé avec bloc-porte du hall"]
    assert hall.kind is ItemKind.DOOR
    assert _shown(hall, F.UW) == ["Uw ≤ 1,4 W/m2.K", "Ud ≤ 1,8 W/m2.K"]
    assert _shown(items["3.3 Porte d'entrée P1"], F.UW) == ["Ud ≤ 1,8 W/m2.K"]


def test_each_kind_of_item_inherits_only_what_describes_it() -> None:
    sheet, chunks = _read(KINDS)
    window, door, shutter = build_items(sheet, chunks).items

    def inherited(item, field):  # type: ignore[no-untyped-def]
        return [v.requirement.value for v in item.values.get(field, []) if v.inherited]

    assert inherited(window, F.UW) == ["Uw ≤ 1,4 W/m2.K"]
    assert inherited(door, F.UW) == ["Ud ≤ 1,8 W/m2.K"]  # the tender gives doors their own Ud
    assert inherited(window, F.HARDWARE) == ["crémones à 2 points"]
    assert inherited(door, F.HARDWARE) == ["ferme-porte hydraulique à bras compas"]
    # the shutters are items of their own: their clause is not the windows'
    assert inherited(window, F.SHUTTERS) == []
    assert inherited(shutter, F.SHUTTERS) != []
    # a shutter takes colours and its own clauses, not the windows' acoustics or Uw
    assert set(shutter.values) == {F.COLOR, F.SHUTTERS}


@pytest.mark.parametrize(
    ("value", "window", "door"),
    [
        ("crémones à 2 points", True, False),
        ("crémone pompier à 2 points", False, True),
        ("crémone 2 points type pompier", False, True),
        ("crémone à mortaiser", False, True),
        ("Ferme porte coupe-feu", False, True),
        ("paumelles inox", True, True),
    ],
)
def test_hardware_goes_to_the_kind_it_belongs_to(value: str, window: bool, door: bool) -> None:
    from zeal.domain.items import _fits
    from zeal.domain.spec import Requirement

    req = Requirement(field=F.HARDWARE, value=value)
    assert _fits(ItemKind.WINDOW, req, shutters_apart=False, ud_stated=False) is window
    assert _fits(ItemKind.DOOR, req, shutters_apart=False, ud_stated=False) is door


def test_a_chapter_fire_class_binds_its_doors_only() -> None:
    from zeal.domain.items import _fits
    from zeal.domain.spec import Requirement

    req = Requirement(field=F.FIRE_RATING, value="EI 60")
    assert _fits(ItemKind.DOOR, req, shutters_apart=False, ud_stated=False)
    assert not _fits(ItemKind.WINDOW, req, shutters_apart=False, ud_stated=False)


def test_a_shutter_takes_only_the_fitting_clauses_that_name_it() -> None:
    from zeal.domain.items import _fits
    from zeal.domain.spec import Requirement

    trim = Requirement(field=F.INSTALLATION, value="couvre-joints intérieurs en aluminium")
    box = Requirement(field=F.INSTALLATION, value="coffres posés en applique intérieure")
    assert _fits(ItemKind.WINDOW, trim, shutters_apart=False, ud_stated=False)
    assert not _fits(ItemKind.SHUTTER, trim, shutters_apart=False, ud_stated=False)
    assert _fits(ItemKind.SHUTTER, box, shutters_apart=False, ud_stated=False)


def test_an_item_class_replaces_its_parent_class() -> None:
    sheet, chunks = _read(
        "# 5 Portes intérieures\n\n"
        "Les portes seront coupe-feu EI 60 et en bois.\n\n"
        "## 5.1 Porte P1 du local technique\n\n"
        "Porte coupe-feu EI 30 en aluminium.\n\n"
        "## 5.2 Porte P2 des bureaux\n\n"
        "Porte vitrée.\n"
    )
    p1, p2 = build_items(sheet, chunks).items
    assert [(v.requirement.value, v.inherited) for v in p1.values[F.FIRE_RATING]] == [
        ("EI 30", False)
    ]
    assert [v.inherited for v in p2.values[F.FIRE_RATING]] == [True]
    assert [v.requirement.value for v in p1.values[F.FRAME_MATERIAL]] == ["Aluminium"]


def test_an_item_takes_its_heading_s_size_else_those_its_text_gives() -> None:
    sheet, chunks = _read(
        "# 3 Menuiseries aluminium\n\n"
        "## 3.1 Généralités\n\n"
        "Dimensions des baies : 1200 x 1350 au plus.\n\n"
        "## 3.2 Porte d'entrée P1 1800 x 2150\n\n"
        "Porte à deux vantaux de 900 x 2150, imposte vitrée 1800 x 400.\n\n"
        "## 3.3 Fenêtres F1\n\n"
        "Dimensions : 1,20 x 1,35 m. Traverse intermédiaire 70 x 50.\n"
        "Type F1b : 900 x 1350. Rappel : 1,20 x 1,35 m.\n\n"
        "## 3.4 Châssis fixe\n\n"
        "Châssis fixe vitré.\n\n"
        "## 3.5 Volets roulants\n\n"
        "Volets à lames aluminium, dimensions 1200 x 1350.\n"
    )
    door, window, fixed, shutter = build_items(sheet, chunks).items
    # the heading gives the door's size; its leaves' and transom's follow in the text
    assert [(s.size, s.quote) for s in door.sizes] == [
        ("1800 x 2150", "3.2 Porte d'entrée P1 1800 x 2150")
    ]
    # a profile's section is no size, and a size said twice is listed once
    assert [(s.size, s.quote) for s in window.sizes] == [
        ("1200 x 1350", "Dimensions : 1,20 x 1,35 m."),
        ("900 x 1350", "Type F1b : 900 x 1350."),
    ]
    assert all(s.chunk_id for s in [*door.sizes, *window.sizes])
    assert fixed.sizes == []
    # past a comma, the slats' words no longer say whose size it is
    assert [s.size for s in shutter.sizes] == ["1200 x 1350"]


def test_an_item_s_own_size_is_told_from_its_parts_a_limit_and_a_profile_s() -> None:
    sheet, chunks = _read(
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Ensemble vitré E1\n\n"
        "Ensemble de 2600 x 2200 mm composé d'une porte de 1000 x 2200 mm "
        "et d'un châssis fixe de 1600 x 2200 mm. Variante E1b : 1600 x 2200 mm.\n\n"
        "## 4.2 Portail P3\n\n"
        "Portail battant avec poteaux latéraux 3000 x 1800 mm.\n\n"
        "## 4.3 Châssis rampant C2\n\n"
        "Châssis de 1,10 x 2,20/2,55 m, montants de 70 x 50.\n\n"
        "## 4.4 Porte P4\n\n"
        "Porte de 1000 x 2200 mm, passage libre au moins 900 x 2040 mm.\n\n"
        "## 4.5 Châssis d'angle C5 102 / 170+130\n\n"
        "Châssis fixe.\n"
    )
    ensemble, gate, sloped, door, corner = build_items(sheet, chunks).items
    # the sizes a sentence lists after the item's own are its parts'; one the text also
    # gives as the item's own is the item's own
    assert [(s.size, s.note) for s in ensemble.sizes] == [
        ("2600 x 2200", None),
        ("1000 x 2200", "part"),
        ("1600 x 2200", None),
    ]
    # a size that states its unit is no profile's section, even after "poteaux"
    assert [s.size for s in gate.sizes] == ["3000 x 1800"]
    # a sloped bay keeps both heights; its posts' section, with no unit, is left out
    assert [s.size for s in sloped.sizes] == ["1100 x 2200/2550"]
    assert [(s.size, s.note) for s in door.sizes] == [
        ("1000 x 2200", None),
        ("900 x 2040", "minimum"),
    ]
    # sides that add parts up keep their words: a transom, or a sloped bay's two heights
    assert [(s.size, s.written) for s in corner.sizes] == [("1020 x 3000", "102 / 170+130")]


def test_a_solid_door_takes_no_glazing_clause() -> None:
    sheet, chunks = _read(
        "# 3 Menuiseries aluminium\n\n"
        "## 3.1 Généralités\n\n"
        "Le vitrage sera un double vitrage 4/16/4 à remplissage argon.\n\n"
        "Teinte RAL 7016.\n\n"
        "## 3.2 Porte pleine P2 du local technique\n\n"
        "Porte à âme isolante, serrure 3 points.\n\n"
        "## 3.3 Porte vitrée P3 du hall\n\n"
        "Porte en aluminium.\n"
    )
    solid, glazed = build_items(sheet, chunks).items
    assert solid.solid and not glazed.solid
    from zeal.domain.items import _fits
    from zeal.domain.spec import Requirement

    marking = Requirement(field=F.ACCESSIBILITY, value="repérage visuel des portes vitrées")
    assert not _fits(ItemKind.DOOR, marking, shutters_apart=False, ud_stated=False, solid=True)
    assert _fits(ItemKind.DOOR, marking, shutters_apart=False, ud_stated=False)
    assert F.GLAZING_COMPOSITION not in solid.values and F.COLOR in solid.values
    assert F.GLAZING_COMPOSITION in glazed.values


def test_a_frame_of_solid_panels_takes_no_glazing_clause() -> None:
    items = _items(
        "# 3 Menuiseries aluminium\n\n"
        "## 3.1 Généralités\n\n"
        "Le vitrage sera un double vitrage 4/16/4 à remplissage argon.\n\n"
        "## 3.2 Châssis du local de stockage\n\n"
        "Châssis fixe à remplissage par panneaux pleins isolés en laine de verre.\n\n"
        "## 3.3 Châssis de la loge\n\n"
        "Châssis fixe, panneau plein en partie basse et verre clair en partie haute.\n\n"
        "## 3.4 Fenêtres de l'atelier\n\n"
        "Fenêtres à soufflet sur allège en panneau sandwich.\n"
    )
    # glass named in any words (not glass wool), or a window by its name, keeps the glass
    assert {name: item.solid for name, item in items.items()} == {
        "3.2 Châssis du local de stockage": True,
        "3.3 Châssis de la loge": False,
        "3.4 Fenêtres de l'atelier": False,
    }
    assert F.GLAZING_COMPOSITION not in items["3.2 Châssis du local de stockage"].values
    assert F.GLAZING_COMPOSITION in items["3.3 Châssis de la loge"].values
    assert F.GLAZING_COMPOSITION in items["3.4 Fenêtres de l'atelier"].values


def test_an_item_s_own_colour_replaces_its_parent_s_unless_one_is_a_side_s() -> None:
    items = _items(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Fenêtres et volets\n\n"
        "Teinte RAL 7022.\n\n"
        "### 3.1.1 Fenêtres des bureaux\n\nFenêtres en aluminium.\n\n"
        "### 3.1.2 Volets roulants\n\nVolets roulants à lames aluminium, teinte RAL 8004.\n\n"
        "### 3.1.3 Fenêtres de la salle\n\n"
        "Fenêtres en aluminium, teinte RAL 9010 face intérieure.\n"
    )
    assert _shown(items["3.1.1 Fenêtres des bureaux"], F.COLOR) == ["RAL 7022"]
    assert _shown(items["3.1.2 Volets roulants"], F.COLOR) == ["RAL 8004"]
    assert _shown(items["3.1.3 Fenêtres de la salle"], F.COLOR) == ["RAL 9010", "RAL 7022"]


def test_a_standards_reference_is_no_plan_mark() -> None:
    assert code_of("NF P 01-012 Dimensions des garde-corps") is None
    assert kind_of("XP P 20-650 Fixation des menuiseries") is None
    assert code_of("Fenêtre P1 en applique") == "P1"


def test_every_heading_with_a_parent_number_heads_its_children() -> None:
    from zeal.domain.items import _below

    # one of the two used to be picked by set order, so the book changed between runs
    contents, article = "5.2 Menuiseries extérieures 12", "5.2 Menuiseries extérieures"
    scopes = {contents, article, "5.2.1 Fenêtres PVC", "5.3 Porte d'entrée"}
    below = _below(scopes, {}, {})
    assert {s for s, under in below.items() if under} == {contents, article}
    assert below[article] == {"5.2.1 Fenêtres PVC"}


def test_a_heading_heads_none_of_another_lots_headings() -> None:
    from zeal.domain.items import _below

    window, demolition = "2.0040 Fenêtres oscillo-battantes", "2.0040.01 Dépose des cloisons"
    contents, article, child = "3.5 Verrières 14", "3.5 Verrières", "3.5.1 Verrière nord"
    lots = {window: "LOT 05", demolition: "LOT 01", article: "LOT 05", child: "LOT 05"}
    # the contents line sits in no lot: it heads its article's children
    below = _below({window, demolition, contents, article, child}, {}, lots)
    assert {s for s, under in below.items() if under} == {contents, article}


def test_a_lot_is_known_by_its_number() -> None:
    from zeal.domain.items import _lot_key

    assert (
        _lot_key("Lot 5 - Menuiserie extérieure page 14/17")
        == _lot_key("LOT 05 MENUISERIES")
        == "5"
    )
    assert _lot_key(None) is None


def test_the_nearest_heading_that_states_a_material_gives_it() -> None:
    sheet, chunks = _read(
        "# 1 Prescriptions générales\n\n"
        "Les châssis seront en PVC.\n\n"
        "# 2 Menuiseries extérieures\n\n"
        "## 2.1 Fenêtres du bâtiment A\n\n"
        "Les fenêtres de ce chapitre seront en aluminium.\n\n"
        "### 2.1.1 Fenêtre F1\n\n"
        "Fenêtre de 1200 x 1350 mm.\n\n"
        "### 2.1.2 Fenêtre F2\n\n"
        "Fenêtre de 600 x 800 mm.\n"
    )
    book = build_items(sheet, chunks)
    assert [i.name for i in book.items] == ["2.1.1 Fenêtre F1", "2.1.2 Fenêtre F2"]
    for item in book.items:
        assert [v.requirement.value for v in item.values[F.FRAME_MATERIAL]] == ["Aluminium"]


def test_a_heading_that_names_a_material_keeps_out_another_material() -> None:
    sheet, chunks = _read(
        "# 1 Prescriptions générales\n\n"
        "Les châssis seront en PVC. Teinte RAL 7016.\n\n"
        "# 2 Menuiseries aluminium\n\n"
        "## 2.1 Fenêtre F1\n\n"
        "Fenêtre de 1200 x 1350 mm.\n\n"
        "# 3 Menuiseries PVC\n\n"
        "## 3.1 Fenêtre F2\n\n"
        "Fenêtre de 600 x 800 mm.\n"
    )
    f1, f2 = build_items(sheet, chunks).items
    assert F.FRAME_MATERIAL not in f1.values  # the lot's PVC is not its frame
    assert f1.values[F.COLOR]  # the lot's other clauses still bind it
    assert [v.requirement.value for v in f2.values[F.FRAME_MATERIAL]] == ["PVC"]


def _items(text: str) -> dict[str, JoineryItem]:
    sheet, chunks = _read(text)
    return {i.name: i for i in build_items(sheet, chunks).items}


def _shown(item: JoineryItem, field: SpecField) -> list[str]:
    return [v.requirement.value for v in item.values.get(field, [])]


def test_a_location_line_says_how_an_item_opens_only_when_its_text_does_not() -> None:
    where = "Localisation : ensemble des châssis fixes et ouvrants à la française du site.\n\n"
    items = _items(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Fenêtres des chambres\n\n"
        f"Fenêtres en aluminium oscillo-battantes.\n\n{where}"
        "## 3.3 Fenêtres de l'atelier\n\n"
        "Fenêtres en aluminium oscillo-battantes. Dimensions : suivant plans "  # lines joined
        "Localisation : ensemble des châssis fixes et ouvrants à la française du site.\n\n"
        "## 3.2 Fenêtres des bureaux\n\n"
        f"Fenêtres en aluminium laqué.\n\n{where}"
    )
    assert _shown(items["3.1 Fenêtres des chambres"], F.OPENING_TYPE) == ["oscillo-battantes"]
    assert _shown(items["3.3 Fenêtres de l'atelier"], F.OPENING_TYPE) == ["oscillo-battantes"]
    assert sorted(_shown(items["3.2 Fenêtres des bureaux"], F.OPENING_TYPE)) == [
        "châssis fixes",
        "ouvrants à la française",
    ]


def test_a_parent_s_opening_type_adds_nothing_to_a_child_that_says_how_it_opens() -> None:
    items = _items(
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Façade vitrée du hall\n\n"
        "Fourniture et pose de châssis composés en aluminium.\n\n"
        "### 4.1.1 Porte du hall\n\n"
        "Porte vitrée à deux vantaux, ouvrants à la française.\n\n"
        "### 4.1.2 Châssis du hall\n\n"
        "Châssis en aluminium laqué.\n"
    )
    door = items["4.1.1 Porte du hall"].values[F.OPENING_TYPE]
    assert all(v.mine for v in door), door
    frame = items["4.1.2 Châssis du hall"].values[F.OPENING_TYPE]
    assert [(v.requirement.value, v.inherited) for v in frame] == [("châssis composés", True)]


def test_an_item_s_own_paint_keeps_its_chapter_s_wood() -> None:
    items = _items(
        "# 3 Menuiseries bois\n\n"
        "## 3.1 Généralités\n\n"
        "Les menuiseries seront en bois de chêne, finition lasurée incolore.\n\n"
        "## 3.2 Fenêtres de la salle\n\n"
        "Fenêtres en bois : application d'une couche de finition de peinture blanche.\n"
    )
    shown = _shown(items["3.2 Fenêtres de la salle"], F.FINISH)
    assert "couche de finition de peinture blanche" in shown and "chêne" in shown, shown
    assert not any("lasurée" in v for v in shown)  # its own paint replaces the stain


def test_a_child_s_own_finish_replaces_its_parent_s() -> None:
    items = _items(
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Façade vitrée du hall\n\n"
        "Menuiseries en bois, finition lasurée claire.\n\n"
        "### 4.1.1 Porte du hall\n\n"
        "Porte vitrée en bois : application d'une couche de finition de peinture blanche.\n\n"
        "### 4.1.2 Châssis du hall\n\n"
        "Châssis fixes en bois.\n"
    )
    assert _shown(items["4.1.1 Porte du hall"], F.FINISH) == [
        "couche de finition de peinture blanche"
    ]
    frame = items["4.1.2 Châssis du hall"].values[F.FINISH]
    assert [(v.requirement.value, v.inherited) for v in frame] == [
        ("finition lasurée claire", True)
    ]


def test_a_family_chapter_is_the_item_when_nothing_under_or_beside_it_names_one() -> None:
    items = _items(
        "# 2 Menuiseries PVC - Logements\n\n"
        "## 2.1 Description des ouvrages\n\n"
        "Fenêtres en PVC blanc, Uw ≤ 1,3 W/m².K.\n\n"
        "## 2.2 Vitrages\n\n"
        "Double vitrage 4/16/4.\n\n"
        "# 3 Occultations\n\n"
        "## 3.1 Volets roulants\n\n"
        "Volets roulants électriques.\n"
    )
    assert list(items) == ["2 Menuiseries PVC - Logements", "3.1 Volets roulants"]
    windows = items["2 Menuiseries PVC - Logements"]
    assert _shown(windows, F.GLAZING_COMPOSITION) == ["4/16/4"]
    assert windows.own(F.UW)


def test_a_family_article_beside_named_items_holds_the_clauses_they_share() -> None:
    items = _items(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Menuiseries aluminium\n\n"
        "Profilés en aluminium à rupture de pont thermique, teinte RAL 7016.\n\n"
        "## 3.2 Fenêtres\n\n"
        "Fenêtres oscillo-battantes.\n\n"
        "## 3.3 Porte d'entrée\n\n"
        "Porte vitrée, serrure 3 points.\n"
    )
    assert list(items) == ["3.2 Fenêtres", "3.3 Porte d'entrée"]
    for item in items.values():
        assert _shown(item, F.COLOR) == ["RAL 7016"], item.name


def test_removed_kept_and_interior_joinery_bind_no_item() -> None:
    sheet, chunks = _read(
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Dépose des menuiseries existantes\n\n"
        "Les menuiseries existantes seront déposées, pose en applique des menuiseries "
        "neuves après dépose.\n\n"
        "## 4.2 Menuiseries neuves extérieures\n\n"
        "Fenêtres en aluminium, Uw ≤ 1,4 W/m².K.\n\n"
        "## 4.3 Menuiserie intérieure\n\n"
        "Les huisseries seront en bois avec affaiblissement acoustique Rw ≥ 35 dB.\n"
    )
    book = build_items(sheet, chunks)
    assert [i.name for i in book.items] == ["4.2 Menuiseries neuves extérieures"]
    windows = book.items[0]
    assert F.ACOUSTIC not in windows.values and F.INSTALLATION not in windows.values
    assert set(book.other_work) == {
        "4.1 Dépose des menuiseries existantes",
        "4.3 Menuiserie intérieure",
    }


def test_a_gate_takes_only_the_colour_finish_and_hardware_of_its_chapter() -> None:
    items = _items(
        "# 6 Menuiseries extérieures\n\n"
        "## 6.1 Généralités\n\n"
        "Double vitrage 4/16/4, Uw ≤ 1,4 W/m².K. Teinte RAL 7016. "
        "Calfeutrement par compribande.\n\n"
        "Les menuiseries seront en bois.\n\n"
        "## 6.2 Fenêtres\n\n"
        "Fenêtres oscillo-battantes.\n\n"
        "## 6.3 Portail coulissant\n\n"
        "Portail en acier thermolaqué.\n"
    )
    gate = items["6.3 Portail coulissant"]
    assert set(gate.values) == {F.COLOR, F.FINISH}
    windows = items["6.2 Fenêtres"]
    assert {F.GLAZING_COMPOSITION, F.UW, F.INSTALLATION, F.FRAME_MATERIAL} <= set(windows.values)


def test_an_item_with_no_material_stated_takes_none_its_text_rules_out() -> None:
    items = _items(
        "# 6 Menuiseries extérieures\n\n"
        "## 6.1 Généralités\n\n"
        "Les menuiseries seront en bois. Teinte RAL 7016.\n\n"
        "## 6.2 Porte de service\n\n"
        "Vantail vitré en acier galvanisé.\n"
    )
    door = items["6.2 Porte de service"]
    assert F.FRAME_MATERIAL not in door.values  # its text says steel
    assert _shown(door, F.COLOR) == ["RAL 7016"]


@pytest.mark.parametrize(
    ("heading", "text", "solid"),
    [
        ("6.2 Porte du local", "Vantail en tôle d'acier pliée sur les deux faces.", True),
        ("6.3 Porte métallique tôlée", "", True),
        ("6.4 Porte d'entrée", "Porte vitrée avec soubassement tôlé.", False),
    ],
)
def test_a_sheet_steel_door_is_solid(heading: str, text: str, solid: bool) -> None:
    from zeal.domain.items import _is_solid

    assert _is_solid(heading, [text]) is solid


def test_the_windows_keep_their_roller_shutters_beside_a_sun_screen_item() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Façades vitrées\n\n"
        "Les châssis seront équipés de volets roulants en aluminium à lames double paroi.\n\n"
        "### 5.1.1 Ensemble type 1\n\n"
        "Châssis oscillo-battant.\n\n"
        "### 5.1.2 Ensemble type 2\n\n"
        "Châssis fixe.\n\n"
        "## 5.2 Brise-soleil orientables\n\n"
        "BSO à lames orientables de 80 mm.\n"
    )
    for name in ("5.1.1 Ensemble type 1", "5.1.2 Ensemble type 2"):
        assert any("volets roulants" in v for v in _shown(items[name], F.SHUTTERS)), name
    assert not any(
        "volets roulants" in v for v in _shown(items["5.2 Brise-soleil orientables"], F.SHUTTERS)
    )


def test_a_sun_screen_clause_stays_with_its_items() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Façades vitrées\n\n"
        "Les châssis recevront des brise-soleil orientables à lames de 80 mm.\n\n"
        "### 5.1.1 Ensemble type 1\n\n"
        "Châssis oscillo-battant.\n\n"
        "## 5.2 Brise-soleil orientables\n\n"
        "BSO motorisés.\n"
    )
    assert F.SHUTTERS not in items["5.1.1 Ensemble type 1"].values


OPENINGS = (
    "# 5 Menuiseries extérieures\n\n"
    "## 5.1 Façades vitrées\n\n"
    "Dispositions communes\n\n"
    "Les profilés seront en aluminium laqué, ouvrants coulissants ou oscillo-battants "
    "selon les plans.\n\n"
    "Ouvrants coulissants\n\n"
    "Les vantaux coulissants recevront une poignée cuvette et un verrou bas.\n\n"
    "Ouvrants oscillo-battants\n\n"
    "Ferrage oscillo-battant à compas de sécurité et poignée à clé.\n\n"
    "Portes d'accès\n\n"
    "Les portes recevront un ferme-porte à bras à coulisse et un cylindre européen.\n\n"
    "### 5.1.1 Ensemble type A\n\n"
    "Châssis oscillo-battant et partie fixe.\n\n"
    "### 5.1.2 Ensemble type B\n\n"
    "Porte vitrée à deux vantaux.\n\n"
    "### 5.1.3 Ensemble type C\n\n"
    "Châssis de 1200 x 1350 mm.\n"
)


def test_a_clause_under_a_title_of_its_article_binds_that_kind_of_opening() -> None:
    items = _items(OPENINGS)
    tilt, door, unknown = items.values()
    assert _shown(tilt, F.HARDWARE) == ["poignée à clé", "compas de sécurité"]
    assert _shown(tilt, F.OPENING_TYPE) == ["oscillo-battant"]  # its own, not the set's
    # an "ensemble" with a door leaf takes the doors' parts, and no window's
    assert _shown(door, F.HARDWARE) == ["ferme-porte à bras à coulisse", "cylindre européen"]
    assert _shown(door, F.OPENING_TYPE) == ["Porte vitrée à deux vantaux"]  # its own leaves
    # an item that names no kind of opening takes every clause, as before
    assert len(_shown(unknown, F.HARDWARE)) == 4
    assert all(_shown(i, F.FRAME_MATERIAL) == ["Aluminium"] for i in items.values())


def test_a_family_heading_is_an_item_only_when_it_leads_and_describes_joinery() -> None:
    items = _items(
        "# 1 Plan des menuiseries extérieures\n\n"
        "Les menuiseries seront en aluminium.\n\n"
        "# 2 Menuiseries bois\n\n"
        "Les ouvrages seront conformes au NF DTU 36.5.\n\n"
        "# 3 Chapitre B : menuiseries aluminium\n\n"
        "Fenêtres en aluminium, ouvrant à la française.\n\n"
        "## 3.4 Pose dans les menuiseries existantes\n\n"
        "Double vitrage 4/16/4.\n\n"
        "# 4 Occultations\n\n"
        "## 4.1 Volets roulants\n\n"
        "Volets roulants électriques.\n"
    )
    # a drawing's title, a chapter of clauses only and a work done in other joinery are
    # no items
    assert list(items) == ["3 Chapitre B : menuiseries aluminium", "4.1 Volets roulants"]


def test_a_sun_protection_clause_naming_no_kind_takes_the_kind_named_before_it() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Façades vitrées\n\n"
        "Les brise-soleil orientables seront motorisés, commande individuelle par inverseur.\n\n"
        "Les fenêtres recevront des volets roulants en aluminium, manœuvre par treuil.\n\n"
        "### 5.1.1 Ensemble type 1\n\n"
        "Châssis oscillo-battant.\n\n"
        "## 5.2 Brise-soleil orientables\n\n"
        "BSO à lames de 80 mm.\n"
    )
    shown = _shown(items["5.1.1 Ensemble type 1"], F.SHUTTERS)
    assert any("volets roulants" in v for v in shown)
    assert not any("motoris" in v or "commande" in v for v in shown), shown


def test_a_title_the_pdf_ran_into_its_sentence_still_sorts_the_clauses() -> None:
    tilt, door = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Façades vitrées\n\n"
        "Châssis ouvrants oscillo-battants Les ouvrants recevront une poignée à clé.\n\n"
        "Portes vitrées d'accès L'ensemble des portes recevra des paumelles de 140 mm.\n\n"
        "### 5.1.1 Ensemble type A\n\n"
        "Châssis oscillo-battant.\n\n"
        "### 5.1.2 Ensemble type B\n\n"
        "Porte vitrée à deux vantaux.\n"
    ).values()
    assert _shown(tilt, F.HARDWARE) == ["poignée à clé"]
    assert _shown(door, F.HARDWARE) == ["paumelles de 140 mm"]


def test_a_title_holds_over_the_part_of_its_article_in_the_next_chunk() -> None:
    document, _ = parse_document(
        (
            "# 5 Menuiseries extérieures\n\n"
            "## 5.1 Façades vitrées\n\n"
            "Ouvrants coulissants\n\n"
            "Les dimensions des ouvrants sont données sur les plans de l'architecte.\n\n"
            "Les vantaux recevront une crémone encastrée.\n\n"
            "### 5.1.1 Ensemble type A\n\n"
            "Châssis oscillo-battant.\n\n"
            "### 5.1.2 Ensemble type B\n\n"
            "Châssis coulissant.\n"
        ).encode(),
        "cctp.md",
    )
    chunks = chunk_document(document, max_chars=120)  # the article is cut before the clause
    assert [c.section_path[-1] for c in chunks[:2]] == ["5.1 Façades vitrées"] * 2
    sheet = SpecSheet(
        document_id="d", filename="cctp.md", model="rules", requirements=extract_with_rules(chunks)
    )
    tilt, sliding = build_items(sheet, chunks).items
    assert F.HARDWARE not in tilt.values
    assert _shown(sliding, F.HARDWARE) == ["crémone encastrée"]


def test_a_sun_protection_clause_skips_openings_with_none_or_another_kind() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Façades vitrées\n\n"
        "Les coffres de volets roulants seront isolés et munis d'une trappe de visite.\n\n"
        "### 5.1.1 Ensemble type 1\n\n"
        "Châssis oscillo-battant avec brise-soleil orientable.\n\n"
        "### 5.1.2 Ensemble type 2\n\n"
        "Châssis oscillo-battant avec volet roulant.\n\n"
        "### 5.1.3 Ensemble type 3\n\n"
        "Châssis fixe sans occultation.\n\n"
        "### 5.1.4 Ensemble type 4\n\n"
        "Châssis à la française.\n"
    )
    boxed = [
        name
        for name, item in items.items()
        if any("coffres" in v or "isolés" in v for v in _shown(item, F.SHUTTERS))
    ]
    # an opening that names no sun protection takes the clause, as before
    assert boxed == ["5.1.2 Ensemble type 2", "5.1.4 Ensemble type 4"]


def test_an_item_shows_a_colour_once_in_its_fullest_wording() -> None:
    (item,) = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Généralités\n\n"
        "Teinte RAL au choix de l'architecte.\n\n"
        "Les coloris au choix de l'architecte seront présentés sur échantillons.\n\n"
        "## 5.2 Fenêtres aluminium\n\n"
        "Fenêtres oscillo-battantes en aluminium.\n"
    ).values()
    assert _shown(item, F.COLOR) == ["Teinte RAL au choix de l'architecte"]
    # said in other words in two general clauses, it is still said once
    (item,) = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Généralités\n\n"
        "Teinte RAL suivant choix de l'architecte.\n\n"
        "## 5.2 Aspect\n\n"
        "Les coloris au choix de l'architecte seront présentés sur échantillons.\n\n"
        "## 5.3 Fenêtres aluminium\n\n"
        "Fenêtres oscillo-battantes en aluminium.\n"
    ).values()
    assert _shown(item, F.COLOR) == ["Teinte RAL suivant choix de l'architecte"]
    (item,) = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Généralités\n\n"
        "Teinte au choix de l'architecte.\n\n"
        "## 5.2 Aspect\n\n"
        "Les coloris au choix de l'architecte seront présentés sur échantillons.\n\n"
        "## 5.3 Fenêtres aluminium\n\n"
        "Fenêtres oscillo-battantes en aluminium.\n"
    ).values()
    assert _shown(item, F.COLOR) == ["Teinte au choix de l'architecte"]


@pytest.mark.parametrize(
    "parts",
    [
        "Porte à un vantail, ferme-porte en aluminium, seuil en aluminium anodisé.",
        "Porte à un vantail.\n- Fermes-portes à bras compas en aluminium.\n- Profilé de seuil "
        "plat pour fauteuil, en aluminium anodisé à rupture de pont thermique.",
    ],
)
def test_an_article_that_says_where_it_applies_is_offered_not_spread(parts: str) -> None:
    sheet, chunks = _read(
        "# 4 Menuiseries\n\n"
        "## 4.1 Portes\n\n"
        "Les portes seront en bois.\n\n"
        "### 4.1.1 Porte d'entrée principale\n\n"
        "Porte vitrée à deux vantaux.\n\n"
        "### 4.1.2 Porte du bureau\n\n"
        f"{parts}\n\n"
        "### 4.1.3 Porte du local technique\n\n"
        "Porte pleine.\n\n"
        "## 4.2 Contrôle d'accès\n\n"
        "Ventouses électromagnétiques et lecteur de badge, poignées de tirage.\n\n"
        "Localisation : porte d'entrée principale et porte du bureau.\n"
    )
    book = build_items(sheet, chunks)
    assert all(F.HARDWARE not in i.values or i.name.startswith("4.1.2") for i in book.items)
    assert [r.value for r in book.held[F.HARDWARE]] == [
        "poignées de tirage",
        "Ventouses électromagnétiques",
    ]
    # a closer's or a threshold's aluminium is no frame of a wooden door
    assert all(_shown(i, F.FRAME_MATERIAL) == ["Bois"] for i in book.items)
    assert all(F.FINISH not in i.values and F.PROFILE_SYSTEM not in i.values for i in book.items)


def test_a_clause_said_under_two_titles_binds_both_kinds_of_opening() -> None:
    tilt, fixed, door = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Façades vitrées\n\n"
        "Châssis ouvrants oscillo-battants\n\n"
        "Les coffres de volets roulants seront isolés.\n\n"
        "Châssis fixes\n\n"
        "Les coffres de volets roulants seront isolés.\n\n"
        "Portes vitrées\n\n"
        "Les portes recevront des paumelles de 140 mm.\n\n"
        "### 5.1.1 Ensemble type A\n\n"
        "Châssis oscillo-battant.\n\n"
        "### 5.1.2 Ensemble type B\n\n"
        "Châssis fixe.\n\n"
        "### 5.1.3 Ensemble type C\n\n"
        "Porte vitrée à un vantail.\n"
    ).values()
    assert (
        _shown(tilt, F.SHUTTERS) == _shown(fixed, F.SHUTTERS) == ["volets roulants seront isolés"]
    )
    assert F.SHUTTERS not in door.values


def test_a_window_over_its_own_blind_stays_an_item() -> None:
    items = _items(
        "# 6 Menuiseries extérieures\n\n"
        "## 6.1 Fenêtre type A\n\n"
        "Fenêtre en aluminium à un vantail oscillo-battant.\n\n"
        "## 6.2 Fenêtre type B\n\n"
        "Châssis coulissant en aluminium, teinte RAL au choix de l'architecte.\n\n"
        "### 6.2.1 Store extérieur\n\n"
        "Store à lames orientables motorisé.\n\n"
        "## 6.3 Fenêtres\n\n"
        "Les fenêtres seront conformes aux règles de l'art.\n\n"
        "### 6.3.1 Volets roulants\n\n"
        "Volets roulants à lames aluminium.\n"
    )
    assert sorted(items) == [
        "6.1 Fenêtre type A",
        "6.2 Fenêtre type B",
        "6.2.1 Store extérieur",
        "6.3.1 Volets roulants",  # a chapter that describes no window heads its shutters
    ]
    assert _shown(items["6.2 Fenêtre type B"], F.FRAME_MATERIAL) == ["Aluminium"]
    assert F.COLOR not in items["6.2.1 Store extérieur"].values  # the window's colour


def test_a_family_chapter_after_the_items_over_its_blind_is_one_more_item() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Menuiseries aluminium\n\n"
        "Menuiseries en aluminium à rupture de pont thermique, double vitrage.\n\n"
        "## 5.2 Mur-rideau du hall\n\n"
        "Mur-rideau en aluminium, vitrage feuilleté.\n\n"
        "## 5.3 Menuiseries extérieures type B\n\n"
        "Menuiseries en aluminium à ouvrant oscillo-battant, teinte RAL au choix de "
        "l'architecte.\n\n"
        "### 5.3.1 Brise-soleil orientable\n\n"
        "Lames orientables motorisées.\n"
    )
    # the chapter before the items holds their shared clauses; the one after them is an item
    assert sorted(items) == [
        "5.2 Mur-rideau du hall",
        "5.3 Menuiseries extérieures type B",
        "5.3.1 Brise-soleil orientable",
    ]
    assert F.COLOR not in items["5.3.1 Brise-soleil orientable"].values


@pytest.mark.parametrize(
    "shutters",
    [
        "Les volets seront de teinte RAL 9010.",
        "Les occultants extérieurs seront de teinte RAL 9010.",
        "Les protections solaires seront de teinte RAL 9010.",
    ],
)
def test_the_frames_colour_and_lacquer_bind_no_blind_or_gate(shutters: str) -> None:
    items = _items(
        "# 6 Menuiseries extérieures\n\n"
        "## 6.0 Généralités\n\n"
        "Les menuiseries seront thermolaquées, teinte RAL 7016.\n\n"
        f"{shutters}\n\n"
        "## 6.1 Fenêtres du séjour\n\n"
        "Fenêtres en aluminium à un vantail.\n\n"
        "## 6.2 Volets roulants du séjour\n\n"
        "Volets roulants à lames aluminium.\n\n"
        "## 6.3 Portail d'entrée\n\n"
        "Portail coulissant en acier.\n"
    )
    window = items["6.1 Fenêtres du séjour"]
    assert F.FINISH in window.values and _shown(window, F.COLOR) == ["RAL 7016"]
    shutter = items["6.2 Volets roulants du séjour"]
    assert F.FINISH not in shutter.values and _shown(shutter, F.COLOR) == ["RAL 9010"]
    gate = items["6.3 Portail d'entrée"]
    assert F.FINISH not in gate.values and F.COLOR not in gate.values


@pytest.mark.parametrize(
    "head", ["N° DESIGNATION U. Q. P.U. TOTAL", "N° Ouvrages U. Q. P.U. H. T. P.T. H.T."]
)
def test_a_price_list_bound_into_the_cctp_makes_no_item(head: str) -> None:
    sheet, chunks = _read(
        "# Lot 4 - Menuiseries extérieures\n\n"
        "## 4.1 Fenêtre F1\n\n"
        "Fenêtre en aluminium oscillo-battante.\n\n"
        "Les prix unitaires (P.U.) et les quantités (Q) sont portés au cadre de prix.\n\n"
        "## 4.2 Porte P1\n\n"
        "Porte en acier à un vantail.\n\n"
        f"{head}\n\n"
        "4,10 MENUISERIES EXTERIEURES\n\n"
        "BATIMENT NORD\n\n"
        "Châssis fixe en aluminium U 2\n\n"
        "4,20 PSE 1 PORTAIL COULISSANT\n\n"
        "Portail coulissant en acier U 1\n"
    )
    book = build_items(sheet, chunks)
    assert [i.name for i in book.items] == ["4.1 Fenêtre F1", "4.2 Porte P1"]
    assert "4,20 PSE 1 PORTAIL COULISSANT" in book.price_list
    window = book.items[0]
    assert all(
        v.requirement.scope not in book.price_list for vs in window.values.values() for v in vs
    )


def test_each_lot_keeps_its_own_price_list_out_of_the_items() -> None:
    sheet, chunks = _read(
        "# Lot 4 - Menuiseries extérieures\n\n"
        "## 4.1 Fenêtre F1\n\n"
        "Fenêtre en aluminium oscillo-battante.\n\n"
        "N° DESIGNATION U. Q. P.U. TOTAL\n\n"
        "4,10 FENETRES DU BATIMENT NORD\n\n"
        "Fenêtre en aluminium U 4\n\n"
        "# Lot 5 - Occultations\n\n"
        "## 5.1 Volets roulants V1\n\n"
        "Volets roulants à lames aluminium, manoeuvre électrique.\n\n"
        "N° DESIGNATION U. Q. P.U. TOTAL\n\n"
        "5,10 VOLETS ROULANTS DU BATIMENT NORD\n\n"
        "Volet roulant électrique U 4\n"
    )
    book = build_items(sheet, chunks)
    assert [i.name for i in book.items] == ["4.1 Fenêtre F1", "5.1 Volets roulants V1"]
    assert {"4,10 FENETRES DU BATIMENT NORD", "5,10 VOLETS ROULANTS DU BATIMENT NORD"} <= set(
        book.price_list
    )


@pytest.mark.parametrize(
    ("line", "head"),
    [
        ("N° U. Q. P.U. H. T. P.T. H.T.", True),
        ("N° | Désignation | U | Qté | PU HT | Montant HT", True),
        ("Prix unitaire Q U", True),
        ("Les prix unitaires (P.U.) et les quantités (Q) sont portés au cadre de prix.", False),
        ("P.U. et Q. à la charge du titulaire", False),
        ("Q. P.U.", False),
        ("A B C D E F", False),
    ],
)
def test_price_list_column_heads_are_told_from_prose(line: str, head: bool) -> None:
    assert is_price_head(line) is head


def test_a_list_line_binds_its_value_to_the_joinery_it_names() -> None:
    items = _items(
        "# Lot 7 - Menuiseries\n\n"
        "## 7.1 Dispositions communes\n\n"
        "Exigences thermiques :\n\n"
        "- menuiseries hors portes : Uw ≤ 1,7 W/m².K\n\n"
        "- portes d'accès : Uw ≤ 2,1 W/m².K\n\n"
        "Perméabilité :\n\n"
        "- Fenêtres : classement A*4 - E*9A - V*A2\n\n"
        "- Portes-fenêtres : classement A*4 - E*7A - V*A2\n\n"
        "## 7.2 Fenêtres F3\n\nFenêtres en aluminium à un vantail.\n\n"
        "## 7.3 Portes-fenêtres PF3\n\nPortes-fenêtres en aluminium.\n\n"
        "## 7.4 Porte d'accès P3\n\nPorte d'accès en aluminium.\n"
    )
    window, french, door = (
        items["7.2 Fenêtres F3"],
        items["7.3 Portes-fenêtres PF3"],
        items["7.4 Porte d'accès P3"],
    )
    assert _shown(window, F.UW) == _shown(french, F.UW) == ["Uw ≤ 1,7 W/m2.K"]
    assert _shown(door, F.UW) == ["Uw ≤ 2,1 W/m2.K"]
    assert _shown(window, F.AEV) == ["A*4 E*9A V*A2"]
    assert _shown(french, F.AEV) == ["A*4 E*7A V*A2"]
    assert F.AEV not in door.values


def test_a_window_line_binds_the_french_windows_no_other_line_names() -> None:
    items = _items(
        "# Lot 7 - Menuiseries\n\n"
        "## 7.1 Dispositions communes\n\n"
        "- Fenêtres : Uw ≤ 1,6 W/m².K\n\n"
        "- Portes : Uw ≤ 2,0 W/m².K\n\n"
        "## 7.2 Portes-fenêtres PF4\n\nPortes-fenêtres en bois.\n"
    )
    assert _shown(items["7.2 Portes-fenêtres PF4"], F.UW) == ["Uw ≤ 1,6 W/m2.K"]


def test_a_class_several_lines_give_binds_each_kind_and_fire_doors_apart() -> None:
    items = _items(
        "# Lot 7 - Menuiseries\n\n"
        "## 7.1 Dispositions communes\n\n"
        "- Fenêtres Uw ≤ 1,5 W/m².K, classement A*4 - E*9A - V*A2\n\n"
        "- Portes-fenêtres Uw ≤ 1,5 W/m².K, classement A*4 - E*7A - V*A2\n\n"
        "- Portes Uw ≤ 1,5 W/m².K, classement A*4 - E*9A - V*A2\n\n"
        "- Portes pare-flamme ou coupe-feu Uw ≤ 1,9 W/m².K, classement A*4 - E*9A - V*A2\n\n"
        "## 7.2 Fenêtres F5\n\nFenêtres en aluminium.\n\n"
        "## 7.3 Porte d'accès P5\n\nPorte d'accès en aluminium.\n\n"
        "## 7.4 Porte du local technique P6\n\nPorte EI 30 en acier.\n"
    )
    window, door, fire_door = (
        items["7.2 Fenêtres F5"],
        items["7.3 Porte d'accès P5"],
        items["7.4 Porte du local technique P6"],
    )
    assert _shown(window, F.UW) == _shown(door, F.UW) == ["Uw ≤ 1,5 W/m2.K"]
    assert _shown(fire_door, F.UW) == ["Uw ≤ 1,9 W/m2.K"]
    for item in (window, door, fire_door):
        assert _shown(item, F.AEV) == ["A*4 E*9A V*A2"]


def test_a_door_with_no_fire_rating_is_offered_classes_said_for_some_doors() -> None:
    sheet, chunks = _read(
        "# 6 Portes intérieures\n\n"
        "## 6.1 Généralités\n\n"
        "Blocs-portes EI 120 pour les locaux techniques.\n\n"
        "Blocs-portes EI 60 pour les circulations du sous-sol.\n\n"
        "## 6.2 Porte P7 des bureaux\n\n"
        "Porte vitrée à un vantail.\n"
    )
    (door,) = build_items(sheet, chunks).items
    assert F.FIRE_RATING not in door.values
    held = door.held[F.FIRE_RATING]
    assert sorted(v.requirement.value for v in held) == ["EI 120", "EI 60"]
    assert {v.held_for for v in held} == {"the door gives no fire rating of its own"}


@pytest.mark.parametrize("clause", ["- Portes : EI 60", "Les blocs-portes seront EI 60."])
def test_a_door_with_no_fire_rating_takes_the_class_said_for_every_door(clause: str) -> None:
    sheet, chunks = _read(
        f"# 6 Portes intérieures\n\n## 6.1 Généralités\n\n{clause}\n\n"
        "## 6.2 Porte P7 des bureaux\n\nPorte vitrée à un vantail.\n"
    )
    (door,) = build_items(sheet, chunks).items
    assert [v.requirement.value for v in door.values[F.FIRE_RATING]] == ["EI 60"]
    assert not door.held


@pytest.mark.parametrize(
    ("titles", "between"),
    [(1, "\n\n"), (2, "\n\n"), (2, " ")],  # a title on its own line, or run on to its text
)
def test_safety_glass_of_products_listed_by_title_is_offered_to_check(
    titles: int, between: str
) -> None:
    products = ["Vitrage isolant une face feuilletée", "Vitrage isolant deux faces feuilletées"]
    listed = "".join(
        f"{p}{between}Fourniture et pose en feuillure, calage selon le fabricant.\n\n"
        for p in products[:titles]
    )
    sheet, chunks = _read(
        f"# 5 Menuiseries extérieures\n\n## 5.1 Vitrages\n\n{listed}"
        "Les portes vitrées recevront un vitrage feuilleté 2 faces.\n\n"
        "## 5.2 Fenêtres F1\n\nFenêtre aluminium deux vantaux.\n"
    )
    (window,) = build_items(sheet, chunks).items
    shown = [v.requirement.value for v in window.values[F.SAFETY_GLAZING]]
    held = window.held.get(F.SAFETY_GLAZING, [])
    if titles == 1:  # one product: the chapter's glass, as before
        assert shown == ["une face feuilletée", "vitrage feuilleté 2 faces"] and not held
    else:  # several: each item takes one of them, and nothing says which
        assert shown == ["vitrage feuilleté 2 faces"]
        assert [(v.requirement.value, v.held_for) for v in held] == [
            ("une face feuilletée", "one of the products its general chapter lists"),
            ("deux faces feuilletées", "one of the products its general chapter lists"),
        ]


@pytest.mark.parametrize(
    "said", ["Châssis bois, vitrage non feuilleté.", "Le vitrage ne sera pas trempé."]
)
def test_an_item_whose_glass_is_not_laminated_is_offered_the_general_safety_glass(
    said: str,
) -> None:
    sheet, chunks = _read(
        "# 3 Menuiseries extérieures bois\n\n"
        "## 3.1 Généralités\n\n"
        "Les vitrages des châssis seront en vitrage feuilleté 44.2.\n\n"
        f"## 3.2 Châssis des sanitaires\n\n{said}\n\n"
        "## 3.3 Châssis des chambres\n\nChâssis bois à un vantail.\n"
    )
    plain, laminated = build_items(sheet, chunks).items
    assert F.SAFETY_GLAZING not in plain.values
    (held,) = plain.held[F.SAFETY_GLAZING]
    assert held.held_for == "the item's own text says its glass is not laminated"
    assert _shown(laminated, F.SAFETY_GLAZING) == ["vitrage feuilleté 44.2"]


def test_a_steel_door_naming_no_glass_is_offered_the_windows_glazing() -> None:
    sheet, chunks = _read(
        "# 4 Menuiseries extérieures\n\n"
        "## 4.1 Généralités\n\n"
        "Le vitrage sera un double vitrage 4/16/4 à remplissage argon.\n\n"
        "## 4.2 Porte acier du local vélos\n\n"
        "Serrure 3 points, ferme-porte.\n\n"
        "## 4.3 Porte métallique de la chaufferie\n\n"
        "Serrure 3 points.\n\n"
        "## 4.4 Porte acier du hall\n\n"
        "Porte avec oculus.\n\n"
        "## 4.5 Porte aluminium du bureau\n\n"
        "Serrure 3 points.\n"
    )
    bikes, boiler, hall, office = build_items(sheet, chunks).items
    for door in (bikes, boiler):
        assert F.GLAZING_COMPOSITION not in door.values, door.name
        (held,) = door.held[F.GLAZING_COMPOSITION]
        assert held.held_for == "the steel door's own text names no glass"
    for door in (hall, office):
        assert F.GLAZING_COMPOSITION in door.values, door.name


def test_a_door_whose_parent_article_says_steel_is_a_steel_door() -> None:
    sheet, chunks = _read(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Généralités\n\n"
        "Le vitrage sera un double vitrage 4/16/4 à remplissage argon.\n\n"
        "## 5.2 Blocs-portes de service\n\n"
        "Ensembles réalisés en profilés acier renforcé.\n\n"
        "### 5.2.1 Porte du local poubelles\n\n"
        "Serrure 3 points.\n\n"
        "### 5.2.2 Porte du local technique\n\n"
        "Porte vitrée, serrure 3 points.\n\n"
        "## 5.3 Ensembles bloc-porte métalliques\n\n"
        "### 5.3.1 Porte du garage\n\n"
        "Serrure 3 points.\n"
    )
    items = {i.name: i for i in build_items(sheet, chunks).items}
    for name in ("5.2.1 Porte du local poubelles", "5.3.1 Porte du garage"):
        assert F.GLAZING_COMPOSITION not in items[name].values, name
        assert F.GLAZING_COMPOSITION in items[name].held, name
    assert F.GLAZING_COMPOSITION in items["5.2.2 Porte du local technique"].values


def test_a_door_s_nearest_material_says_it_is_of_steel() -> None:
    sheet, chunks = _read(
        "# 6 Menuiseries extérieures\n\n"
        "## 6.1 Généralités\n\n"
        "Les menuiseries seront en PVC blanc.\n\n"
        "Le vitrage sera un double vitrage 4/16/4 à remplissage argon.\n\n"
        "## 6.2 Portes de service\n\n"
        "Blocs-portes en acier galvanisé, finition laquée.\n\n"
        "### 6.2.1 Porte de la chaufferie\n\n"
        "Serrure 3 points.\n"
    )
    door = next(i for i in build_items(sheet, chunks).items if i.name.startswith("6.2.1"))
    assert _shown(door, F.FRAME_MATERIAL) == ["Acier"]  # the lot's PVC is farther
    assert F.GLAZING_COMPOSITION not in door.values
    assert F.GLAZING_COMPOSITION in door.held


def test_a_wood_species_binds_the_wood_items_only() -> None:
    items = _items(
        "# 2 Menuiseries extérieures\n\n"
        "## 2.1 Généralités\n\n"
        "Les bois utilisés seront du mélèze de premier choix.\n\n"
        "Teinte RAL 7016.\n\n"
        "## 2.2 Fenêtres du séjour\n\nFenêtres en bois à deux vantaux.\n\n"
        "## 2.3 Stores des chambres\n\nStores en toile, manœuvre par treuil.\n\n"
        "## 2.4 Fenêtres de la cuisine\n\nFenêtres en aluminium.\n\n"
        "## 2.5 Châssis du hall\n\nChâssis fixe.\n\n"  # its material is not known
        "## 2.6 Volets du rez-de-chaussée\n\nVolets battants en bois.\n"
    )
    finishes = {name: _shown(item, F.FINISH) for name, item in items.items()}
    assert finishes == {
        "2.2 Fenêtres du séjour": ["mélèze"],
        "2.3 Stores des chambres": [],
        "2.4 Fenêtres de la cuisine": [],
        "2.5 Châssis du hall": ["mélèze"],
        "2.6 Volets du rez-de-chaussée": ["mélèze"],
    }
    assert all(_shown(item, F.COLOR) == ["RAL 7016"] for item in items.values())


def test_an_item_priced_as_a_variant_or_an_option_says_so() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.1 Fenêtres des salles\n\n"
        "Fenêtres en aluminium. Les variantes ne sont pas autorisées.\n\n"
        "## 5.2 Châssis fixes du hall\n\n"
        "Châssis fixes en aluminium. Pour mémoire, à chiffrer en variante.\n\n"
        "## 5.3 Porte du local vélos, en option\n\n"
        "Porte en acier.\n\n"
        "## 5.4 Ensemble menuisé de l'accueil\n\n"
        "Ensemble menuisé en aluminium laqué comprenant deux châssis fixes, une porte d'accès et"
        " une imposte vitrée, avec habillages, bavettes et calfeutrements périphériques compris,"
        " le tout à chiffrer en variante suivant les plans et le cadre de décomposition joint\n\n"
        "## 5.5 Fenêtres du réfectoire\n\n"
        "Fenêtres en aluminium. Pour mémoire, les prix comprennent la pose.\n\n"
        "## 5.6 PSE2a Fenêtres de la loge\n\n"
        "Fenêtres en aluminium.\n\n"
        "# 6 Prestations supplémentaires éventuelles\n\n"
        "## 6.1 Fenêtres de la tisanerie\n\n"
        "Fenêtres en aluminium.\n"
    )
    quotes = {name: item.priced_apart and item.priced_apart.quote for name, item in items.items()}
    assert quotes["5.1 Fenêtres des salles"] is None  # variants ruled out
    assert quotes["5.2 Châssis fixes du hall"] == "Pour mémoire, à chiffrer en variante."
    assert quotes["5.3 Porte du local vélos, en option"] == "5.3 Porte du local vélos, en option"
    # a long joined line: the words around the variant
    assert quotes["5.4 Ensemble menuisé de l'accueil"] == (
        "…périphériques compris, le tout à chiffrer en variante suivant les plans et le cadre"
        " de décomposition joint"
    )
    assert quotes["5.5 Fenêtres du réfectoire"] is None  # a reminder, not a price
    assert quotes["5.6 PSE2a Fenêtres de la loge"] == "5.6 PSE2a Fenêtres de la loge"
    assert quotes["6.1 Fenêtres de la tisanerie"] == "6 Prestations supplémentaires éventuelles"


def test_articles_numbered_with_hyphens_are_items_each_priced_its_own_way() -> None:
    items = _items(
        "# LOT 2 - MENUISERIES BOIS\n\n"
        "# CHAPITRE A : FENETRES\n\n"
        "## 2-01 Fenêtre fixe cintrée\n\n"
        "Fenêtre fixe en chêne. Localisation : salle 4 – POUR MEMOIRE A COMPTABILISER EN"
        " VARIANTE\n\n"
        "## 2-02 Habillage des appuis\n\n"
        "Appuis en aluminium laqué RAL 7016.\n\n"
        "## 2-03 Volet roulant électrique\n\n"
        "Volets roulants à lames en aluminium.\n\n"
        "# CHAPITRE C : VARIANTES\n\n"
        "## 2-08 VARIANTE A : OUVERTURE DES COMBLES\n\n"
        "### 2-08-1 Châssis de toit basculant\n\n"
        "Châssis de toit en pin.\n"
    )
    quotes = {name: item.priced_apart and item.priced_apart.quote for name, item in items.items()}
    assert quotes == {
        "2-01 Fenêtre fixe cintrée": "Localisation : salle 4 - POUR MEMOIRE A COMPTABILISER EN"
        " VARIANTE",
        "2-03 Volet roulant électrique": None,  # the shutters are in the base offer
        "2-08-1 Châssis de toit basculant": "2-08 VARIANTE A : OUVERTURE DES COMBLES",
    }
    assert items["2-03 Volet roulant électrique"].kind is ItemKind.SHUTTER
    # the sills' article is an accessory: its colour is no window's
    assert _shown(items["2-01 Fenêtre fixe cintrée"], F.COLOR) == []


def test_a_blind_s_material_in_a_window_s_text_is_the_blind_s() -> None:
    items = _items(
        "# 3 Menuiseries extérieures\n\n"
        "## 3.1 Généralités\n\nLes menuiseries seront en PVC.\n\n"
        "## 3.2 Fenêtres avec volets roulants\n\n"
        "Fenêtres à la française.\n\nLes volets roulants auront un tablier en aluminium.\n\n"
        "## 3.3 Volets roulants des combles\n\nTablier à lames en aluminium.\n"
    )

    def frame(name: str) -> list[tuple[str, bool, str | None]]:
        values = items[name].values.get(F.FRAME_MATERIAL, [])
        return [(v.requirement.value, v.mine, v.label) for v in values]

    # the window keeps the chapter's PVC; its blinds' aluminium is said to be theirs
    assert frame("3.2 Fenêtres avec volets roulants") == [
        ("Aluminium", False, "volets"),
        ("PVC", False, None),
    ]
    assert frame("3.3 Volets roulants des combles") == [("Aluminium", True, None)]


def test_a_chapter_named_option_prices_its_items_apart() -> None:
    items = _items(
        "# LOT 4 - MENUISERIES INTERIEURES\n\n"
        "# CHAPITRE A : BLOCS-PORTES\n\n"
        "## 4-01 Bloc-porte à options de serrure\n\n"
        "Bloc-porte en chêne.\n\n"
        "# CHAPITRE D : OPTION\n\n"
        "## 4-06 Châssis vitré fixe\n\n"
        "Châssis vitré en chêne.\n"
    )
    quotes = {name: item.priced_apart and item.priced_apart.quote for name, item in items.items()}
    assert quotes == {
        "4-01 Bloc-porte à options de serrure": None,  # a choice offered, not a price apart
        "4-06 Châssis vitré fixe": "CHAPITRE D : OPTION",
    }


def test_a_curtain_wall_s_title_gives_its_frame_material() -> None:
    items = _items(
        "# 5 Menuiseries extérieures\n\n"
        "## 5.2.2 MUR-RIDEAU EN ALUMINIUM\n\n"
        "Ossature en profilés à rupture de pont thermique.\n\n"
        "## 5.2.3 Fenêtres du hall\n\n"
        "Fenêtres oscillo-battantes.\n"
    )
    assert _shown(items["5.2.2 MUR-RIDEAU EN ALUMINIUM"], F.FRAME_MATERIAL) == ["Aluminium"]
    assert _shown(items["5.2.3 Fenêtres du hall"], F.FRAME_MATERIAL) == []
